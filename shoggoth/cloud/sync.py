"""Cloud sync for projects that live in the cloud folder.

A cloud project is a normal project folder under `cloud_cache/<provider>/<id>/`
whose project file carries `meta.celaeno_id` (see shoggoth.cloud.folder).
Opening one is instant and purely local; `CloudSyncController.attach()` then
brings it in step with the server in the background:

* **Pull** (background thread): ask for the cloud copy only if it's newer than
  our `meta.celaeno_version`, then merge it element by element (project, sets,
  cards, guides) using their `meta.modified` timestamps -- see
  shoggoth.cloud.merge for the rules. Conflicts (an element changed on both
  sides since the last sync) are put to the user.
* **Resources**: relative paths inside the project are just files in that
  folder, so sync mirrors the folder -- downloads files the cloud has that we
  don't (or that changed), and uploads files added/changed locally, found by a
  folder monitor (anything that isn't a file sync itself just wrote).
* **Base**: what the cloud held for each element when we last agreed
  (`.celaeno/base.json`, content fingerprints). It lets the merge see local
  changes that carry no new timestamp -- above all, the project file edited
  outside Shoggoth while it was closed -- instead of mistaking them for stale
  copies and replacing them with the cloud's.
* **Guide files**: a guide stored in its own file (shoggoth.guide_file)
  travels inside the project's JSON like any other guide; its file is
  written locally on save and is not synced as a resource. One whose file
  is missing here is left out of the merge (it's taken from the cloud, never
  sent as empty). The project and guide files are watched for outside edits
  like any project's; reloading them pushes what changed (`resync`,
  `element_saved`).
* **Live**: a WebSocket per project delivers other clients' patches, merged
  the same way. Local edits are shared when the project is *saved*, not as they
  are made: until then they exist only in memory (and can be discarded by
  closing without saving, as for any project). The save goes through
  `CloudWriter`, which tells us what it saved; that is pushed as small
  per-element patches.

Everything that touches project data runs on the main thread; background
threads only do network/file I/O and hand results back through Qt Signals
(Signal.emit is thread-safe -- the same pattern PreviewController uses).
"""
import copy
import json
import os
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal, Slot
from PySide6.QtWidgets import QMessageBox
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from shoggoth.cloud import client, folder, merge
from shoggoth.i18n import tr
from shoggoth.project import Project
from shoggoth.project_writer import CloudWriter

_PUSH_DEBOUNCE_MS = 1500
_UPLOAD_DEBOUNCE_MS = 1000
_SAVE_DEBOUNCE_MS = 2000
_RETRY_MS = 15000
_RESOURCE_REFRESH_MS = 300
# snapshot_received's detail when the pull failed (as opposed to None: a 304,
# "the cloud has nothing newer")
_PULL_FAILED = 'failed'


class _Session:
    """Sync state for one attached project."""

    def __init__(self, project, cloud_id):
        self.project = project
        self.id = cloud_id
        self.root = Path(project.file_path).parent
        self.project_file = Path(project.file_path).name
        self.unsaved = set()        # {(kind, element_id)} edited in memory, not saved yet
        self.pending = set()        # {(kind, element_id)} saved, not yet pushed
        self.pushing = False
        self.pulling = False
        self.upload_queue = set()   # rel paths touched on disk, not yet uploaded
        self.manifest = folder.read_manifest(self.root)
        self.base = folder.read_base(self.root)  # see shoggoth.cloud.merge; main thread only
        self.sent_prints = {}       # {(kind, id): fingerprint} of the push in flight
        self.lock = threading.Lock()  # guards manifest (touched from worker threads)
        self.socket = None
        self.observer = None
        self.sent = {}              # {(kind, id): modified we last pushed (-1: deletion)}
        self.remote_floor = 0.0     # newest edit stamp taken from the cloud (see _mark_synced)
        self.push_timer = None
        self.upload_timer = None
        self.save_timer = None
        self.warned = False         # told the user sync is failing (once per session)
        self.prefer_local = False   # the cloud lost data: next pull re-sends ours

    @property
    def meta(self):
        return self.project.data.setdefault('meta', {})

    @property
    def read_only(self) -> bool:
        return self.meta.get('celaeno_role') == 'viewer'

    @property
    def version(self) -> int:
        return int(self.meta.get('celaeno_version', 0) or 0)

    @property
    def synced_at(self) -> float:
        return float(self.meta.get('celaeno_synced_at', 0) or 0)

    @property
    def deleted(self) -> dict:
        return self.meta.setdefault('celaeno_deleted', {})


def _local_data(project):
    """The project's data as the merge should see it: without guides whose
    file is missing here (we don't have them, so they mustn't look emptied)."""
    missing = project.missing_guide_files
    if not missing:
        return project.data
    return {**project.data,
            'guides': [g for g in project.data.get('guides', []) if g.get('id') not in missing]}


class _FolderHandler(FileSystemEventHandler):
    def __init__(self, on_touch):
        self.on_touch = on_touch

    def on_created(self, event):
        if not event.is_directory:
            self.on_touch(event.src_path)

    def on_modified(self, event):
        if not event.is_directory:
            self.on_touch(event.src_path)

    def on_moved(self, event):  # atomic-replace writes arrive as a move
        if not event.is_directory:
            self.on_touch(event.dest_path)


class CloudSyncController(QObject):
    # All emitted from worker threads; Qt queues delivery onto the main thread.
    snapshot_received = Signal(str, object, float)   # cloud id, detail, pull start time
    update_received = Signal(str, object)            # cloud id, websocket message
    reconnected = Signal(str)                        # cloud id: socket (re)opened
    resource_written = Signal(str, str)              # cloud id, absolute path
    file_touched = Signal(str, str)                  # cloud id, absolute path
    push_finished = Signal(str, bool, float, object, int)  # id, ok, flush start, pushed keys, new version
    status = Signal(str)
    sync_failed = Signal(str, str)                   # cloud id, error message

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self._sessions = {}
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.timeout.connect(self._refresh_preview)

        self.snapshot_received.connect(self._apply_snapshot)
        self.update_received.connect(self._apply_patch)
        self.reconnected.connect(self._on_reconnected)
        self.resource_written.connect(self._on_resource_written)
        self.file_touched.connect(self._on_file_touched)
        self.push_finished.connect(self._on_push_finished)
        self.status.connect(self._show_status)
        self.sync_failed.connect(self._on_sync_failed)

        Project.add_change_listener(self._on_project_change)

    # ── Attach / detach ──────────────────────────────────────────────────

    def _credentials(self):
        config = self.window.config
        return config.get('Shoggoth', 'publish_base_url', ''), config.get('Shoggoth', 'publish_token', '')

    def is_attachable(self, project) -> bool:
        return (
            project.is_cloud_project
            and not project.is_modification
            and folder.is_in_cloud_cache(project.file_path)
        )

    def session_for(self, project):
        cloud_id = project.data.get('meta', {}).get('celaeno_id')
        session = self._sessions.get(cloud_id)
        return session if session and session.project is project else None

    def attach(self, project):
        """Starts syncing a just-opened cloud project (no-op for anything
        else, or when not signed in). Returns immediately."""
        if not self.is_attachable(project) or self.session_for(project):
            return
        _, token = self._credentials()
        if not token:
            return
        session = _Session(project, project.data['meta']['celaeno_id'])
        self._sessions[session.id] = session

        for name, slot in (('push_timer', self._flush_push), ('upload_timer', self._flush_uploads),
                           ('save_timer', self._autosave)):
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda s=session, f=slot: f(s))
            setattr(session, name, timer)

        # Edits made before we attached (signing in with the project already
        # open) are just as unsaved as later ones.
        for element_id in project.data.get('meta', {}).get('dirty', []):
            kind, _ = project._locate(element_id)
            if kind is not None:
                session.unsaved.add((kind, element_id))
        if isinstance(project.writer, CloudWriter):
            project.writer.on_saved = self._on_saved

        self._start_monitor(session)
        self._start_socket(session)
        self._start_pull(session)

    def detach(self, project):
        session = self.session_for(project)
        if session is None:
            return
        # Only what was already saved goes out: edits still unsaved at this
        # point are being discarded, so they must not reach the cloud.
        self._flush_push(session, wait=True)
        self._save_if_clean(session)
        if isinstance(project.writer, CloudWriter):
            project.writer.on_saved = None
        self._teardown(session)
        self._sessions.pop(session.id, None)

    def stop_all(self):
        for session in list(self._sessions.values()):
            self.detach(session.project)

    def _teardown(self, session):
        for timer in (session.push_timer, session.upload_timer, session.save_timer):
            if timer:
                timer.stop()
        if session.socket is not None:
            session.socket.close()
            session.socket = None
        if session.observer is not None:
            session.observer.stop()
            session.observer = None

    # ── Pull (background) ────────────────────────────────────────────────

    def _start_pull(self, session):
        if session.pulling:
            return
        session.pulling = True
        base_url, token = self._credentials()
        # A full snapshot (no since_version) when the cloud lost data: the
        # version we know is no longer meaningful there. Also when we have no
        # base yet: the snapshot establishes it.
        since = None if session.prefer_local or not session.base else session.version
        started = time.time()

        def task():
            try:
                detail = client.get_storage_project(base_url, token, session.id, since_version=since)
            except Exception as exc:  # noqa: BLE001 -- whatever it was, `pulling` must be reset
                self.sync_failed.emit(session.id, str(exc))
                detail = _PULL_FAILED
            self.snapshot_received.emit(session.id, detail, started)
            try:
                self._sync_resources(session, base_url, token)
            except client.PublishError as exc:
                self.status.emit(str(exc))

        threading.Thread(target=task, daemon=True).start()

    @Slot(str, object, float)
    def _apply_snapshot(self, cloud_id, detail, started):
        session = self._sessions.get(cloud_id)
        if session is None:
            return
        session.pulling = False
        if isinstance(detail, str) and detail == _PULL_FAILED:
            # We learned nothing about the cloud: local and cloud are *not*
            # known to agree, so the sync marker must not move (it would make
            # unsent local edits look synced, and a later snapshot missing
            # them would then delete them). Everything local stays as it is.
            return
        session.warned = False
        if detail is None:  # 304: the cloud has nothing newer
            # ...but we may still have something newer for it: saves whose
            # push never got through (failed, or Shoggoth closed first).
            if not session.read_only:
                for kind, element_id in merge.local_changes(
                        _local_data(session.project), session.synced_at, session.deleted, session.base):
                    self._queue(session, kind, element_id)
            if session.pending:
                self._flush_push(session)
            elif not session.pushing:
                self._mark_synced(session, started)
            return
        if not isinstance(detail, dict) or not isinstance(detail.get('data'), dict):
            self._on_sync_failed(cloud_id, tr("MSG_CLOUD_BAD_RESPONSE"))
            return

        project = session.project
        prefer_local, session.prefer_local = session.prefer_local, False
        plan = merge.plan_snapshot(_local_data(project), detail['data'], session.synced_at, session.deleted,
                                   prefer_local=prefer_local, base=session.base)
        changed, touched = self._resolve_and_apply(session, plan, snapshot=True)
        # Whatever we keep or push from here on, this is what the cloud holds now.
        self._set_base(session, merge.wire_base(detail['data']))
        version = int(detail.get('version') or 0)
        session.meta['celaeno_version'] = version if prefer_local else max(session.version, version)
        if not session.pending and not session.pushing:
            self._mark_synced(session, started)
        self._after_merge(session, changed, touched)

    # ── Resources (background) ───────────────────────────────────────────

    def _sync_resources(self, session, base_url, token):
        """Mirrors the cloud project's files into the folder and vice versa.
        Runs on the pull thread."""
        remote = {f['path']: f for f in client.list_storage_files(base_url, token, session.id)
                  if not folder.is_ignored(f['path'], session.project_file)}

        for rel, info in remote.items():
            dest = session.root / rel
            with session.lock:
                record = session.manifest.get(rel)
            if dest.exists():
                if record is None:
                    continue  # a local file we've never synced: it wins, uploaded below
                if record.get('etag') == info.get('content_hash'):
                    continue  # already current
                if not folder.is_untouched(session.root, rel, {rel: record}):
                    continue  # changed locally too: keep ours, uploaded below
            self._download(session, base_url, token, rel, info, dest)

        if not session.read_only:
            self._upload_unsynced(session, base_url, token, remote)

    def _download(self, session, base_url, token, rel, info, dest):
        tmp = dest.with_name(dest.name + '.dl.tmp')  # ignored by the monitor
        try:
            client.download_storage_file(base_url, token, session.id, rel, tmp)
            os.replace(tmp, dest)
        except (client.PublishError, OSError):
            tmp.unlink(missing_ok=True)
            return
        with session.lock:
            session.manifest[rel] = folder.observe(session.root, rel, info.get('content_hash'))
            folder.write_manifest(session.root, session.manifest)
        self.resource_written.emit(session.id, str(dest))

    def _upload_unsynced(self, session, base_url, token, remote):
        for rel in folder.local_files(session.root, session.project_file):
            with session.lock:
                known = dict(session.manifest)
            if rel in known and folder.is_untouched(session.root, rel, known):
                continue
            info = remote.get(rel)
            if info is not None and rel not in known:
                # Both sides have a file we've never synced. Same size: assume
                # it's the same file and just remember it; otherwise ours wins.
                if info.get('size_bytes') == (session.root / rel).stat().st_size:
                    with session.lock:
                        session.manifest[rel] = folder.observe(session.root, rel, info.get('content_hash'))
                        folder.write_manifest(session.root, session.manifest)
                    continue
            self._upload(session, base_url, token, rel)

    def _upload(self, session, base_url, token, rel):
        path = session.root / rel
        try:
            result = client.upload_storage_file(base_url, token, session.id, rel, path)
        except (client.PublishError, OSError) as exc:
            self.status.emit(f'Upload of {rel} failed: {exc}')
            return
        with session.lock:
            session.manifest[rel] = folder.observe(session.root, rel, result.get('content_hash'))
            folder.write_manifest(session.root, session.manifest)

    # ── Folder monitor ───────────────────────────────────────────────────

    def _start_monitor(self, session):
        if not session.root.exists():
            return
        observer = Observer()
        handler = _FolderHandler(lambda path, cid=session.id: self.file_touched.emit(cid, path))
        observer.schedule(handler, str(session.root), recursive=True)
        observer.daemon = True
        observer.start()
        session.observer = observer

    @Slot(str, str)
    def _on_file_touched(self, cloud_id, path):
        session = self._sessions.get(cloud_id)
        if session is None or session.read_only:
            return
        rel = folder.rel_posix(session.root, path)
        if rel is None or folder.is_ignored(rel, session.project_file) or not (session.root / rel).is_file():
            return
        with session.lock:
            if folder.is_untouched(session.root, rel, session.manifest):
                return  # a file sync itself just wrote
        session.upload_queue.add(rel)
        session.upload_timer.start(_UPLOAD_DEBOUNCE_MS)

    def add_files(self, project, rels):
        """Queues files just copied into a cloud project's folder for upload,
        without waiting for the folder monitor to notice them. (Not signed in:
        nothing to do -- the next sync after signing in uploads them.)"""
        session = self.session_for(project)
        if session is None or session.read_only:
            return
        for rel in rels:
            if not folder.is_ignored(rel, session.project_file):
                session.upload_queue.add(rel)
        session.upload_timer.start(_UPLOAD_DEBOUNCE_MS)

    def _flush_uploads(self, session):
        queue, session.upload_queue = session.upload_queue, set()
        if not queue:
            return
        base_url, token = self._credentials()

        def task():
            for rel in sorted(queue):
                with session.lock:
                    if folder.is_untouched(session.root, rel, session.manifest):
                        continue
                if (session.root / rel).is_file():
                    self._upload(session, base_url, token, rel)

        threading.Thread(target=task, daemon=True).start()

    @Slot(str, str)
    def _on_resource_written(self, cloud_id, path):
        """A file finished downloading: drop the renderer's cached copy and
        schedule a (debounced) preview refresh so it shows up."""
        self.window.card_renderer.invalidate_cache(path)
        self._refresh_timer.start(_RESOURCE_REFRESH_MS)

    def _refresh_preview(self):
        self.window.preview.schedule_update()

    # ── WebSocket ────────────────────────────────────────────────────────

    def _start_socket(self, session):
        base_url, token = self._credentials()
        import websocket

        ws_url = (
            base_url.replace('https://', 'wss://').replace('http://', 'ws://')
            + f'/storage/projects/{session.id}/live?token={token}'
        )

        def on_message(ws, message):
            try:
                data = json.loads(message)
            except ValueError:
                return
            self.update_received.emit(session.id, data)

        app = websocket.WebSocketApp(
            ws_url, on_message=on_message, on_open=lambda ws: self.reconnected.emit(session.id)
        )
        session.socket = app
        # reconnect=5: best-effort auto-reconnect after a network blip; every
        # (re)open triggers a pull (see _on_reconnected), which fills any gap.
        threading.Thread(target=app.run_forever, kwargs={'reconnect': 5}, daemon=True).start()

    @Slot(str)
    def _on_reconnected(self, cloud_id):
        session = self._sessions.get(cloud_id)
        if session is not None:
            self._start_pull(session)

    @Slot(str, object)
    def _apply_patch(self, cloud_id, message):
        session = self._sessions.get(cloud_id)
        if session is None or message.get('type') != 'project_patched':
            return
        version = int(message.get('version', 0))
        if version <= session.version:
            return  # stale replay
        if version != session.version + 1:
            self._start_pull(session)  # we missed something: resync instead of guessing
            return

        patch = self._without_own_echo(session, message.get('patch', {}))
        plan = merge.plan_patch(_local_data(session.project), patch, session.synced_at, session.deleted,
                                session.base)
        changed, touched = self._resolve_and_apply(session, plan)
        self._update_base_from_patch(session, patch)
        session.meta['celaeno_version'] = version
        if not session.pending and not session.pushing:
            self._mark_synced(session, time.time())
        self._after_merge(session, changed, touched)

    # ── Applying a plan ──────────────────────────────────────────────────

    def _resolve_and_apply(self, session, plan, snapshot=False):
        """Puts conflicts to the user (one question for the whole batch), then
        applies the plan to the project and queues what needs pushing. Returns
        (anything_changed_locally, ids_of_elements_replaced_or_removed).

        `snapshot`: the plan came from a whole cloud snapshot, where "absent
        in the cloud" may mean deleted there -- or that the cloud lost it. Such
        removals are never applied silently: the user decides, and keeping
        them sends them back up."""
        project = session.project
        keep_mine = True
        if session.read_only:
            keep_mine = False  # a viewer never pushes, so the cloud always wins
        elif plan.conflicts:
            keep_mine = self._ask_conflicts(plan.conflicts)

        if snapshot and plan.remove and not session.read_only:
            local = {(kind, e.get('id')): e for kind in merge.ELEMENT_KINDS
                     for e in project.data.get(kind, [])}
            if not self._ask_removals([local.get(key) or {'id': key[1]} for key in plan.remove]):
                for kind, element_id in plan.remove:
                    plan.push_element(kind, element_id, local.get((kind, element_id)))
                plan.remove = []

        for conflict in plan.conflicts:
            if conflict.kind == 'project':
                if keep_mine:
                    plan.push_project = conflict.local
                else:
                    plan.take_project = conflict.remote
            elif keep_mine:
                plan.push_element(conflict.kind, conflict.element_id, conflict.local)
            elif conflict.remote is None:
                plan.remove.append((conflict.kind, conflict.element_id))
            else:
                plan.take.append((conflict.kind, conflict.element_id, conflict.remote))

        for kind, element_id, element in plan.take:
            merge.apply_take(project.data, kind, element_id, element)
            if kind == 'guides':
                project.missing_guide_files.pop(element_id, None)  # its file is written on save
            session.unsaved.discard((kind, element_id))
            session.deleted.pop(element_id, None)
            session.remote_floor = max(session.remote_floor, merge.modified(element))
        for kind, element_id in plan.remove:
            merge.apply_remove(project.data, kind, element_id)
            session.unsaved.discard((kind, element_id))
        if plan.take_project:
            merge.apply_project_fields(project.data, plan.take_project)

        if not session.read_only:
            # Local changes the plan wants to send go out now only if they were
            # saved; ones still unsaved wait for the user's save.
            for kind, elements in plan.push.items():
                for element_id in elements:
                    self._queue(session, kind, element_id)
            if plan.push_project is not None:
                self._queue(session, 'project', project.id)

        changed = bool(plan.take or plan.remove or plan.take_project)
        touched = {i for _, i, _ in plan.take} | {i for _, i in plan.remove}
        return changed, touched

    def _ask_conflicts(self, conflicts) -> bool:
        """True to keep the user's own versions, False to take the cloud's."""
        names = ', '.join(
            merge.element_name(c.local) or merge.element_name(c.remote) or c.element_id
            for c in conflicts
        )
        box = QMessageBox(self.window)
        box.setWindowTitle(tr("DLG_CLOUD_CONFLICT"))
        box.setText(tr("MSG_CLOUD_CONFLICT").format(cards=names))
        keep_btn = box.addButton(tr("BTN_KEEP_MINE"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("BTN_USE_THEIRS"), QMessageBox.ButtonRole.DestructiveRole)
        box.exec()
        return box.clickedButton() is keep_btn

    def _ask_removals(self, elements) -> bool:
        """True to remove elements the cloud copy no longer has, False (the
        default) to keep them here and upload them again."""
        names = ', '.join(merge.element_name(e) for e in elements[:20])
        if len(elements) > 20:
            names += ', …'
        box = QMessageBox(self.window)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr("DLG_CLOUD_MISSING"))
        box.setText(tr("MSG_CLOUD_MISSING").format(count=len(elements), names=names))
        keep_btn = box.addButton(tr("BTN_KEEP_AND_UPLOAD"), QMessageBox.ButtonRole.AcceptRole)
        remove_btn = box.addButton(tr("BTN_REMOVE_HERE"), QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(keep_btn)
        box.setEscapeButton(keep_btn)
        box.exec()
        return box.clickedButton() is remove_btn

    def _after_merge(self, session, changed, touched):
        window = self.window
        if changed and window.active_project is session.project:
            window.refresh_tree()
            current = window.current_card
            if current is not None:
                if any(c.get('id') == current.id for c in session.project.data.get('cards', [])):
                    if current.id in touched:
                        window.show_card(current)
                else:
                    window.clear_editor()
        if session.pending:
            self._flush_push(session)
        session.save_timer.start(_SAVE_DEBOUNCE_MS)

    def _queue(self, session, kind, element_id):
        """Queues a *saved* local change for the next push."""
        if (kind, element_id) not in session.unsaved:
            session.pending.add((kind, element_id))

    # ── Push (local -> cloud) ────────────────────────────────────────────

    def _on_project_change(self, project, kind, element_id, changed):
        """Project change-listener: notes which elements have been edited.
        Nothing is sent yet -- an edit only exists in memory until the project
        is saved (see _on_saved). Runs on the main thread, wherever the edit
        happened."""
        if not changed:
            return
        session = self.session_for(project)
        if session is None or session.read_only:
            return
        session.unsaved.add((kind, element_id))

    def _on_saved(self, project, ids):
        """CloudWriter callback: the project (or, when `ids` is given, just
        those elements) has been written to disk, so what was edited is now
        real and goes to the cloud."""
        session = self.session_for(project)
        if session is None or session.read_only:
            return
        saved = {key for key in session.unsaved if ids is None or key[1] in ids}
        session.unsaved -= saved
        session.pending |= saved
        self._flush_push(session)

    def element_saved(self, project, kind, element_id):
        """An element now holds what's on disk without having been saved by
        us (a guide reloaded from its file): send it, like a save."""
        session = self.session_for(project)
        if session is None or session.read_only:
            return
        session.unsaved.discard((kind, element_id))
        session.pending.add((kind, element_id))
        self._flush_push(session)

    def resync(self, project):
        """The project was reloaded from its file (edited outside Shoggoth):
        nothing in memory is unsaved any more, and a pull finds what changed
        against the base and sends it."""
        session = self.session_for(project)
        if session is None:
            return
        session.unsaved.clear()
        self._start_pull(session)

    def _build_patch(self, session, keys):
        data = session.project.data
        patch = {}
        session.sent_prints = {}
        for kind, element_id in keys:
            if kind == 'project':
                self._stamp_if_unstamped(session, kind, element_id, data)
                fields = merge.project_fields(data)
                patch.update(fields)
                session.sent[('project', element_id)] = merge.modified(fields)
                session.sent_prints[(kind, element_id)] = merge.fingerprint(fields)
                continue
            if kind == 'guides' and element_id in session.project.missing_guide_files:
                continue  # we don't have it: nothing to send
            element = next((e for e in data.get(kind, []) if e.get('id') == element_id), None)
            if element is not None:
                self._stamp_if_unstamped(session, kind, element_id, element)
            patch.setdefault(kind, {})[element_id] = copy.deepcopy(element)  # None = deleted
            session.sent[(kind, element_id)] = merge.modified(element) if element else -1
            session.sent_prints[(kind, element_id)] = merge.fingerprint(element)
        return patch

    def _stamp_if_unstamped(self, session, kind, element_id, element):
        """An element going out whose timestamp doesn't show it changed (it
        was edited outside Shoggoth, found by the base) gets stamped now, so
        collaborators' Shoggoths -- deciding by timestamp where they lack a
        base -- see it as the newer copy."""
        stamped = merge.modified(merge.project_fields(element) if kind == 'project' else element)
        if stamped <= session.synced_at:
            session.project.stamp(element)

    # ── Base bookkeeping ─────────────────────────────────────────────────

    def _set_base(self, session, base):
        session.base = base
        try:
            folder.write_base(session.root, base)
        except OSError as exc:
            self.status.emit(str(exc))

    def _update_base_from_patch(self, session, patch):
        base = dict(session.base)
        for kind in merge.ELEMENT_KINDS:
            for element_id, element in (patch.get(kind) or {}).items():
                key = merge.base_key(kind, element_id)
                if element is None:
                    base.pop(key, None)
                else:
                    base[key] = merge.fingerprint(element)
        if any(k not in merge.ELEMENT_KINDS for k in patch):
            # A patch may carry only some of the project's fields: we no
            # longer know the cloud's whole set, so timestamps decide again.
            base.pop('project', None)
        self._set_base(session, base)

    def _without_own_echo(self, session, patch):
        """Drops elements from an incoming patch that are just the server
        echoing back what this client pushed (same edit timestamp) -- they
        can arrive before our own push's HTTP response does, i.e. before
        synced_at has caught up, and would otherwise look like a competing
        remote edit if the user has typed more since."""
        filtered = {}
        for kind in merge.ELEMENT_KINDS:
            elements = {
                element_id: element
                for element_id, element in (patch.get(kind) or {}).items()
                if session.sent.get((kind, element_id)) != (merge.modified(element) if element else -1)
            }
            if elements:
                filtered[kind] = elements
        rest = {k: v for k, v in patch.items() if k not in merge.ELEMENT_KINDS}
        if rest and session.sent.get(('project', session.project.id)) == merge.modified(rest):
            rest = {}
        filtered.update(rest)
        return filtered

    def _flush_push(self, session, wait=False):
        if not session.pending or session.pushing:
            return
        keys, session.pending = set(session.pending), set()
        patch = self._build_patch(session, keys)
        started = time.time()
        base_url, token = self._credentials()
        session.pushing = True

        def task():
            ok, version = True, 0
            try:
                result = client.patch_storage_project(base_url, token, session.id, patch)
            except Exception as exc:  # noqa: BLE001 -- whatever it was, `pushing` must be reset
                ok = False
                self.sync_failed.emit(session.id, str(exc))
            else:
                try:
                    version = int(result.get('version') or 0)
                except (TypeError, ValueError, AttributeError):
                    pass  # pushed, but the answer was odd: no version to learn from
            self.push_finished.emit(session.id, ok, started, keys, version)

        thread = threading.Thread(target=task, daemon=True)
        thread.start()
        if wait:
            thread.join(timeout=5)

    @Slot(str, bool, float, object, int)
    def _on_push_finished(self, cloud_id, ok, started, keys, version):
        session = self._sessions.get(cloud_id)
        if session is None:
            return
        session.pushing = False
        if not ok:
            # Kept for the retry; nothing local is touched. Should Shoggoth
            # close first, the next open finds them again (merge.local_changes):
            # the sync marker never moved past them.
            session.pending |= keys
            session.push_timer.start(_RETRY_MS)
            return
        session.warned = False
        base = dict(session.base)
        for (kind, element_id), print_ in session.sent_prints.items():
            if print_ is None:
                base.pop(merge.base_key(kind, element_id), None)
            else:
                base[merge.base_key(kind, element_id)] = print_
        self._set_base(session, base)
        if 0 < version < session.version:
            # Our push bumped the cloud's version, yet it's behind one we
            # already had: the cloud copy was reset or restored and has lost
            # data. Re-send everything it doesn't have instead of trusting it.
            # (Equal is normal: our own echo can beat the HTTP response.)
            session.prefer_local = True
            session.meta['celaeno_version'] = 0
            self._start_pull(session)
        for kind, element_id in keys:
            if kind != 'project' and element_id in session.deleted:
                session.deleted.pop(element_id, None)
        # Everything edited before this flush began is now in the cloud.
        self._mark_synced(session, started)
        if session.pending:
            session.push_timer.start(_PUSH_DEBOUNCE_MS)
        session.save_timer.start(_SAVE_DEBOUNCE_MS)

    # ── Bookkeeping ──────────────────────────────────────────────────────

    def _mark_synced(self, session, when):
        """Records "local and cloud agreed as of `when`". Never earlier than
        the newest edit stamp we've taken from the cloud: those stamps come
        from other machines' clocks, and one running ahead of ours would
        otherwise keep looking "changed since the last sync" and cause
        phantom conflicts.

        Edits still unsaved are not in the cloud, so the marker never moves
        past the oldest of them: otherwise they'd look older than the last
        sync and never be sent."""
        # Strictly below them: "changed since the sync" is `modified > synced_at`.
        keys = session.unsaved | session.pending
        when = min([when, *(stamp - 0.001 for stamp in self._stamps(session, keys))])
        session.meta['celaeno_synced_at'] = max(session.synced_at, when, session.remote_floor)

    def _stamps(self, session, keys):
        data = session.project.data
        for kind, element_id in keys:
            if kind == 'project':
                yield merge.modified(merge.project_fields(data))
            elif element_id in session.deleted:
                yield session.deleted[element_id].get('at', 0)
            else:
                element = next((e for e in data.get(kind, []) if e.get('id') == element_id), None)
                if element:
                    yield merge.modified(element)

    def _autosave(self, session):
        self._save_if_clean(session)

    def _save_if_clean(self, session):
        """Keeps the file on disk in step with what's been merged/pushed, so
        reopening never starts from a stale copy -- but only when there are no
        unsaved edits, because saving would persist (and so share) those too.
        With edits pending, the sync bookkeeping is written by their save."""
        project = session.project
        if session.unsaved or project.dirty:
            return
        if project.has_external_changes():
            return  # edited outside Shoggoth, not yet resolved: never overwrite that
        try:
            # Past Project.save_all, which renumbers the cards: cards that sort
            # alike could be numbered differently on each collaborator's
            # computer, and each would keep sending its own numbers.
            project.writer.save_all()
        except OSError as exc:
            self.status.emit(str(exc))

    @Slot(str)
    def _show_status(self, message):
        self.window.status_bar.showMessage(message, 5000)

    @Slot(str, str)
    def _on_sync_failed(self, cloud_id, message):
        """A pull or push failed. The local project is never changed because
        of it; the user hears about it once per session (status bar after
        that), since every retry fails the same way until the cloud is back."""
        self._show_status(message)
        session = self._sessions.get(cloud_id)
        if session is None or session.warned:
            return
        session.warned = True
        QMessageBox.warning(
            self.window, tr("DLG_CLOUD_SYNC_FAILED"),
            tr("MSG_CLOUD_SYNC_FAILED").format(project=session.project.name, error=message),
        )

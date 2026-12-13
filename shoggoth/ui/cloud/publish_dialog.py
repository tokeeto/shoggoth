"""
Progress dialog for uploading a project's exports to Shoggoth Cloud for
review. The desktop no longer publishes projects itself -- an admin marks a
project "Published" (catalogue/frontpage visibility) from the website once
it's been vetted; this dialog only ever submits/syncs content.

Modeled directly on updater_ui.py's UpdateProgressDialog: network I/O runs on
a plain threading.Thread, reporting back to the UI thread purely through Qt
signals (never touching widgets from the background thread). Cancellation
only takes effect between files (uploads themselves aren't interrupted
mid-transfer), matching the cancel semantics export_widgets.run_image_export
already uses elsewhere in this dialog's own call chain.
"""
import json
import logging
import threading

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QProgressBar, QPlainTextEdit, QPushButton,
)

from shoggoth import tts_sync
from shoggoth.cloud import bulk_upload
from shoggoth.cloud import client as publish_client
from shoggoth.i18n import tr

logger = logging.getLogger(__name__)


class PublishProgressDialog(QDialog):
    """`files` is a list of (kind, local_path, remote_name) tuples
    ('images'|'pdf'|'data'|'tts'). `remote_name` is the filename (or, for
    'images', "<encounter-set>/<filename>") the server sees -- see
    export_runner._image_remote_name. `tts_result`, if given, is
    {'image_paths', 'wrapper_path', 'unused_path', 'sync'} from export_runner._run_tts --
    after uploading, the wrapper JSON at wrapper_path is read back, rewritten
    to the uploaded TTS image URLs, re-saved (and re-pushed live if `sync`
    was on), then uploaded itself to the project root as a fixed "tts.json".
    The "unused cards" file at unused_path (cards missing from an updated
    existing file; None if there are none) is rewritten too, but stays local.
    An ABOUT.md (author + description) is always uploaded to the root too,
    regardless of which content types were selected.

    `translation`, if given, is the modification project being published
    (see celaeno.py) -- the same object as `project` (translated card text,
    name, etc., used for ABOUT.md/TTS content), but every upload is routed into that
    translation's own subfolder under the base project instead of the
    project's own root, and the base project itself is never (re)published
    from here: a translation inherits the parent project's visibility for
    free once it's published (see app.storage's module docstring on the
    shoggoth_web side) -- there's nothing to mint per translation, and a
    non-owner translator couldn't publish the base project even if they
    wanted to (only the owner can).

    `card_manifest`, if given, is export_runner._build_card_manifest's
    output: the current run's whole id -> name/encounter-set/image-path
    mapping for the cloud review browser, synced via `publish_client.
    sync_cards`/`sync_translation_cards` (a full replace, not a merge) right
    after the project/translation id is resolved. Only built when the
    Images section actually ran this pass -- see _run_publish."""

    _progress_signal = Signal(int, int, str)  # bytes_done, bytes_total, filename
    _log_signal = Signal(str)
    _complete_signal = Signal(bool, bool, str)  # success, cancelled, message

    def __init__(
        self, project, base_url, token, files, tts_result, parent=None,
        translation=None, card_manifest=None,
    ):
        super().__init__(parent)
        self.project = project
        self.base_url = base_url
        self.token = token
        self.files = files
        self.tts_result = tts_result
        self.translation = translation
        self.card_manifest = card_manifest
        self._cancel_event = threading.Event()
        self._summary = ""
        self.project_id = None  # the cloud project id resolved by _run
        self._skipped = 0       # files that were already up to date

        self._progress_signal.connect(self._on_progress)
        self._log_signal.connect(self._on_log)
        self._complete_signal.connect(self._on_complete)

        self.setWindowTitle(tr("DLG_PUBLISHING"))
        self.setMinimumWidth(520)
        self.setModal(True)

        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        self.status_label = QLabel(tr("MSG_PUBLISH_STARTING"))
        self.status_label.setStyleSheet("font-weight: bold;")
        layout.addWidget(self.status_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)

        self.output_log = QPlainTextEdit()
        self.output_log.setReadOnly(True)
        self.output_log.setMaximumHeight(150)
        layout.addWidget(self.output_log)

        layout.addStretch()

        button_layout = QHBoxLayout()
        button_layout.addStretch()

        self.cancel_btn = QPushButton(tr("BTN_CANCEL"))
        self.cancel_btn.clicked.connect(self._on_cancel)
        button_layout.addWidget(self.cancel_btn)

        self.close_btn = QPushButton(tr("BTN_CLOSE"))
        self.close_btn.clicked.connect(self.accept)
        self.close_btn.setVisible(False)
        button_layout.addWidget(self.close_btn)

        layout.addLayout(button_layout)

    def start(self):
        thread = threading.Thread(target=self._run, daemon=True)
        thread.start()

    def summary(self) -> str:
        return self._summary

    # ------------------------------------------------------------------
    # Background thread
    # ------------------------------------------------------------------

    def _run(self):
        try:
            # Always re-read the base project fresh from disk right before
            # resolving its cloud id -- never trust whatever in-memory copy
            # happens to be attached to this dialog. Two Project objects can
            # easily be open on the same underlying file at once (e.g. the
            # plain project in one tab, and a modification's own load of it
            # as its parent in another) -- saving one stores its cloud_project_id on
            # disk, but does nothing to update the *other* Python object's
            # already-loaded `.data`. Resolving from a fresh read is the only
            # way to see a sibling view's already-saved id, and it's what
            # avoids minting a second, duplicate cloud project out from under
            # the first one. Nothing is saved here: the resolved id goes onto
            # the open project (CelaenoProvider.run) for the user to save.
            from shoggoth.project import Project
            if self.translation is not None:
                # A modification never writes to its parent: the parent has
                # to have been published (by its owner) already
                from shoggoth.modification import ReadOnlyWriter
                base_project = Project.load(self.project.parent_path)
                base_project.writer = ReadOnlyWriter(base_project)
                if not base_project.get_meta("cloud_project_id"):
                    raise publish_client.PublishError(tr("ERR_PUBLISH_PARENT_NOT_PUBLISHED"))
            else:
                base_project = Project.load(self.project.file_path)
                # An id an earlier upload gave the open project, not saved yet
                unsaved_id = self.project.get_meta("cloud_project_id")
                if unsaved_id and not base_project.get_meta("cloud_project_id"):
                    base_project.set_meta("cloud_project_id", unsaved_id)
            self._log_signal.emit(tr("MSG_PUBLISH_ENSURING_PROJECT"))
            project_id, _ = publish_client.ensure_project(
                self.base_url, self.token, base_project
            )
            # Read on the main thread after exec() -- CelaenoProvider.run puts
            # it on the open project (never the parent of a translation)
            self.project_id = project_id

            if self.translation is not None:
                self._log_signal.emit(tr("MSG_PUBLISH_ENSURING_TRANSLATION"))
                translation_id = publish_client.ensure_translation(
                    self.base_url, self.token, project_id, self.translation
                )
            else:
                translation_id = None

            if self.card_manifest is not None:
                self._log_signal.emit(tr("MSG_PUBLISH_SYNCING_CARDS"))
                if translation_id is not None:
                    publish_client.sync_translation_cards(
                        self.base_url, self.token, project_id, translation_id, self.card_manifest
                    )
                else:
                    publish_client.sync_cards(self.base_url, self.token, project_id, self.card_manifest)

            self._upload_about_md(project_id, translation_id)

            uploaded = {}  # local path -> public URL, for uploaded TTS images
            tts_image_paths = set(self.tts_result['image_paths']) if self.tts_result else set()

            # several at once, skipping what hasn't changed since the last
            # upload from here (see shoggoth/cloud/bulk_upload.py)
            try:
                results = bulk_upload.upload_all(
                    self.base_url, self.token, project_id, self.files,
                    translation_id=translation_id,
                    progress=lambda done, total, name: self._progress_signal.emit(done, total, name),
                    log=lambda name, skipped: self._log_signal.emit(
                        tr("{name}: unchanged, not uploaded again").format(name=name) if skipped
                        else tr("MSG_PUBLISH_UPLOADING").format(name=name)),
                    cancel_event=self._cancel_event,
                )
            except bulk_upload.Cancelled:
                self._complete_signal.emit(False, True, tr("MSG_PUBLISH_CANCELLED"))
                return
            self._skipped = sum(1 for result in results.values() if result.get('skipped'))
            for (_kind, path), result in results.items():
                if path in tts_image_paths:
                    uploaded[path] = result.get("url")

            if self._cancel_event.is_set():
                self._complete_signal.emit(False, True, tr("MSG_PUBLISH_CANCELLED"))
                return

            if self.tts_result:
                if uploaded:
                    self._log_signal.emit(tr("MSG_PUBLISH_REWRITING_TTS"))
                    self._rewrite_tts_urls(uploaded)
                self._upload_tts_json(project_id, translation_id)

            count = len(self.files)
            if self._skipped:
                self._log_signal.emit(tr("{count} unchanged files were already uploaded.").format(count=self._skipped))
            if translation_id is not None:
                self._summary = tr("MSG_PUBLISH_TRANSLATION_SUCCESS").format(count=count)
            else:
                self._summary = tr("MSG_PUBLISH_SUCCESS").format(
                    count=count, url=f"{self.base_url}/p/{project_id}"
                )
            self._complete_signal.emit(True, False, self._summary)
        except publish_client.PublishError as exc:
            self._complete_signal.emit(False, False, str(exc))
        except Exception as exc:  # noqa: BLE001
            logger.exception("Publish failed")
            self._complete_signal.emit(False, False, str(exc))

    def _build_about_md(self) -> str:
        author = self.project.get_meta('author')
        description = self.project.get_meta('description')
        lines = [f"# {self.project.name}", ""]
        if author:
            lines += [f"By {author}", ""]
        if description:
            lines += [description, ""]
        return "\n".join(lines)

    def _upload_about_md(self, project_id, translation_id):
        """Uploaded unconditionally, regardless of which content types were
        selected for this publish run -- it's the author/description blurb,
        not a content export. self.project already carries the translated
        name (and, via get_meta, the same author/description as the base
        project -- Translation.apply() never touches those), so this needs
        no separate translation-specific content path."""
        self._log_signal.emit(tr("MSG_PUBLISH_UPLOADING").format(name="ABOUT.md"))
        content = self._build_about_md().encode("utf-8")
        if translation_id is not None:
            publish_client.upload_translation_bytes(
                self.base_url, self.token, project_id, translation_id, "root", "ABOUT.md", content,
            )
        else:
            publish_client.upload_bytes(
                self.base_url, self.token, project_id, "root", "ABOUT.md", content,
            )

    def _upload_tts_json(self, project_id, translation_id):
        """A copy of the TTS wrapper (post URL-rewrite, if that ran) at a
        fixed root-level filename, so the website can offer a direct download
        link independent of any per-image publish selection."""
        self._log_signal.emit(tr("MSG_PUBLISH_UPLOADING").format(name="tts.json"))
        if translation_id is not None:
            publish_client.upload_translation_file(
                self.base_url, self.token, project_id, translation_id, "root", "tts.json",
                self.tts_result["wrapper_path"],
            )
        else:
            publish_client.upload_file(
                self.base_url, self.token, project_id, "root", "tts.json",
                self.tts_result["wrapper_path"],
            )

    def _rewrite_tts_urls(self, uploaded):
        """uploaded: local path -> the public URL the server returned for it,
        for every uploaded TTS image this run."""
        path_to_url = {path: url for path, url in uploaded.items() if url}

        unused_path = self.tts_result.get("unused_path")
        if unused_path:
            self._rewrite_tts_file(unused_path, path_to_url)
        wrapper = self._rewrite_tts_file(self.tts_result["wrapper_path"], path_to_url)
        if wrapper is not None and self.tts_result.get("sync"):
            tts_sync.push_to_tts(wrapper)

    @staticmethod
    def _rewrite_tts_file(path, path_to_url):
        """Rewrite one TTS JSON file in place. Returns its new content, or None
        if nothing in it needed changing."""
        with open(path, encoding="utf-8") as fh:
            wrapper = json.load(fh)
        if not tts_sync.rewrite_urls(wrapper, path_to_url):
            return None
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(wrapper, fh, indent=2)
        return wrapper

    # ------------------------------------------------------------------
    # Slot handlers (main thread)
    # ------------------------------------------------------------------

    def _on_progress(self, downloaded, total, filename):
        if total > 0:
            self.progress_bar.setRange(0, 100)
            percent = min(100, int(downloaded * 100 / total))
            self.progress_bar.setValue(percent)
        else:
            self.progress_bar.setRange(0, 0)
        self.status_label.setText(tr("MSG_PUBLISH_UPLOADING").format(name=filename))

    def _on_log(self, message):
        self.status_label.setText(message)
        self.output_log.appendPlainText(message)

    def _on_complete(self, success, cancelled, message):
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100 if success else self.progress_bar.value())
        self.status_label.setText(message)
        self.output_log.appendPlainText(message)
        self._summary = message
        self.cancel_btn.setVisible(False)
        self.close_btn.setVisible(True)

    def _on_cancel(self):
        self._cancel_event.set()
        self.cancel_btn.setEnabled(False)
        self.status_label.setText(tr("MSG_PUBLISH_CANCELLING"))

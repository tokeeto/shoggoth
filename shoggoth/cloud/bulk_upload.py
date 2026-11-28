"""
Uploading many files to Shoggoth Cloud quickly.

celaeno.cards is in Germany; from far away every request costs round trips,
and the server does a few more of its own per file. Uploading a project's card
images one at a time, each over a fresh connection, spent most of its time
waiting. So `upload_all`:

* uploads `WORKERS` files at once, each worker on its own keep-alive
  connection (see client._session);
* skips files that haven't changed since this computer last uploaded them --
  same content (sha256) as recorded then, and still on the server at the same
  size and etag -- so publishing again only sends what changed. The record lives in
  `<user data>/cloud_cache/publish_state/<cloud project id>.json`. A
  translation's files can't be listed by a translator, so they are always
  uploaded.

No Qt in here.
"""
import hashlib
import json
import logging
import os
import threading
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from pathlib import Path

from shoggoth import files
from shoggoth.cloud import client

logger = logging.getLogger('shoggoth')

WORKERS = 4


class Cancelled(Exception):
    pass


def remote_path(kind, remote_name):
    """ The path the server lists a file under. """
    return remote_name if kind == 'root' else f'{kind}/{remote_name}'


def _state_file(project_id):
    return files.root_dir / 'cloud_cache' / 'publish_state' / f'{project_id}.json'


def _load_state(project_id):
    try:
        return json.loads(_state_file(project_id).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _save_state(project_id, state):
    path = _state_file(project_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(state, indent=1, sort_keys=True), encoding='utf-8')
    os.replace(temp, path)


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as f:
        while chunk := f.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def upload_all(base_url, token, project_id, uploads, *, translation_id=None,
               progress=None, log=None, cancel_event=None, workers=WORKERS, skip_unchanged=True):
    """ Uploads `uploads`, a list of (kind, local_path, remote_name).

        Returns {(kind, local_path): result}: the server's file dict (with
        its public 'url'), plus 'skipped': True for a file that was already
        there. `progress(done_bytes, total_bytes, name)` and `log(name, skipped)` are
        called from worker threads. Raises client.PublishError on the first
        failure (after the uploads already running finish), Cancelled when
        `cancel_event` is set.
    """
    results = {}
    state = _load_state(project_id) if translation_id is None else {}
    on_server = {}
    if skip_unchanged and translation_id is None and state:
        try:
            on_server = {f['path']: f for f in client.list_files(base_url, token, project_id)}
        except client.PublishError as exc:
            logger.info('could not list the cloud files, uploading everything: %s', exc)

    todo = []
    for kind, path, remote_name in uploads:
        key = remote_path(kind, remote_name)
        size = Path(path).stat().st_size
        digest = _sha256(path) if translation_id is None else None
        known = state.get(key)
        server = on_server.get(key)
        if (skip_unchanged and digest and known and known.get('sha256') == digest
                and server and server.get('size_bytes') == size
                # and nobody replaced it since (the server's etag of our upload)
                and known.get('content_hash') == server.get('content_hash')):
            results[(kind, path)] = dict(server, skipped=True)
            if log:
                log(remote_name, True)
            continue
        todo.append((kind, path, remote_name, key, size, digest))

    total = sum(item[4] for item in todo) or 1
    done_by_file = {}
    lock = threading.Lock()

    def report(key, done, name):
        if progress is None:
            return
        with lock:
            done_by_file[key] = done
            current = sum(done_by_file.values())
        progress(current, total, name)

    def upload(kind, path, remote_name, key, size, digest):
        if cancel_event is not None and cancel_event.is_set():
            raise Cancelled()
        if log:
            log(remote_name, False)

        def file_progress(done, _total):
            report(key, done, remote_name)

        if translation_id is not None:
            result = client.upload_translation_file(base_url, token, project_id, translation_id,
                                                    kind, remote_name, path, progress_cb=file_progress)
        else:
            result = client.upload_file(base_url, token, project_id, kind, remote_name, path,
                                        progress_cb=file_progress)
        report(key, size, remote_name)
        if digest:
            with lock:
                state[key] = {'sha256': digest, 'size': size, 'content_hash': result.get('content_hash')}
        return result

    if todo:
        with ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix='cloud-upload') as pool:
            futures = {pool.submit(upload, *item): item for item in todo}
            finished, pending = wait(futures, return_when=FIRST_EXCEPTION)
            error = next((f.exception() for f in finished if f.exception()), None)
            if error is not None:
                for future in pending:
                    future.cancel()
                wait(pending)
            for future, item in futures.items():
                if future.done() and not future.cancelled() and future.exception() is None:
                    results[(item[0], item[1])] = future.result()
        if translation_id is None:
            _save_state(project_id, state)   # what did get up there is recorded
        if error is not None:
            raise error
    return results

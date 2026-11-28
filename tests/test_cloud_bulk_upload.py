"""Publishing many files: in parallel, skipping what's already up there."""
import threading
import time

import pytest

from shoggoth import files
from shoggoth.cloud import bulk_upload, client


class FakeServer:
    def __init__(self):
        self.files = {}      # path -> {'path', 'size_bytes', 'content_hash', 'url'}
        self.uploads = []
        self.running = 0
        self.most_at_once = 0
        self.fail = set()
        self.lock = threading.Lock()

    def upload_file(self, base_url, token, project_id, kind, name, path, progress_cb=None):
        key = bulk_upload.remote_path(kind, name)
        with self.lock:
            self.running += 1
            self.most_at_once = max(self.most_at_once, self.running)
        time.sleep(0.05)
        with self.lock:
            self.running -= 1
            if key in self.fail:
                raise client.PublishError(f'Upload of {name} failed')
            data = open(path, 'rb').read()
            if progress_cb:
                progress_cb(len(data), len(data))
            self.uploads.append(key)
            self.files[key] = {'path': key, 'size_bytes': len(data), 'content_hash': str(hash(data)),
                               'url': f'https://x/{key}'}
            return dict(self.files[key])

    def list_files(self, base_url, token, project_id):
        return [dict(f) for f in self.files.values()]


@pytest.fixture
def server(monkeypatch, tmp_path):
    fake = FakeServer()
    monkeypatch.setattr(files, 'root_dir', tmp_path / 'data')
    monkeypatch.setattr(client, 'upload_file', fake.upload_file)
    monkeypatch.setattr(client, 'list_files', fake.list_files)
    return fake


@pytest.fixture
def images(tmp_path):
    paths = []
    for i in range(8):
        path = tmp_path / f'card{i}.png'
        path.write_bytes(b'image %d' % i)
        paths.append(('images', str(path), f'Set/card{i}.png'))
    return paths


def run(uploads, **kwargs):
    return bulk_upload.upload_all('https://celaeno', 'token', 'p1', uploads, **kwargs)


def test_uploads_several_at_once(server, images):
    results = run(images)
    assert sorted(server.uploads) == sorted(f'images/Set/card{i}.png' for i in range(8))
    assert server.most_at_once > 1
    assert all(results[(k, p)]['url'] for k, p, _ in images)


def test_publishing_again_only_sends_what_changed(server, images):
    run(images)
    server.uploads.clear()
    with open(images[3][1], 'wb') as f:
        f.write(b'redrawn')
    results = run(images)
    assert server.uploads == ['images/Set/card3.png']
    assert results[('images', images[0][1])]['skipped'] is True
    assert results[('images', images[0][1])]['url'] == 'https://x/images/Set/card0.png'


def test_a_file_gone_or_replaced_on_the_server_is_sent_again(server, images):
    run(images)
    server.uploads.clear()
    del server.files['images/Set/card1.png']
    server.files['images/Set/card2.png']['content_hash'] = 'someone else'
    run(images)
    assert sorted(server.uploads) == ['images/Set/card1.png', 'images/Set/card2.png']


def test_a_failure_stops_the_upload_and_keeps_what_got_there(server, images):
    server.fail = {'images/Set/card5.png'}
    with pytest.raises(client.PublishError):
        run(images, workers=1)
    uploaded = set(server.uploads)
    server.fail = set()
    server.uploads.clear()
    run(images)
    assert not uploaded & set(server.uploads), 'what made it the first time is not sent again'


def test_cancel(server, images):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(bulk_upload.Cancelled):
        run(images, cancel_event=cancel)
    assert server.uploads == []


def test_progress_adds_up(server, images):
    seen = []
    run(images, progress=lambda done, total, name: seen.append((done, total)))
    total = seen[-1][1]
    assert max(done for done, _ in seen) == total == sum(len(open(p, 'rb').read()) for _, p, _ in images)


def test_uploads_reuse_one_connection(tmp_path):
    """ No new TCP + TLS handshake per file: that's what made far-away uploads slow. """
    import http.server
    import json as json_module

    connections = []

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def do_PUT(self):
            connections.append(self.client_address)
            self.rfile.read(int(self.headers['Content-Length']))
            body = json_module.dumps({'path': self.path, 'size_bytes': 1, 'content_hash': 'x'}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{httpd.server_address[1]}'
    path = tmp_path / 'a.png'
    path.write_bytes(b'data')
    try:
        for i in range(3):
            client.upload_file(base, 'token', 'p1', 'images', f'a{i}.png', path)
    finally:
        httpd.shutdown()
    assert len(connections) == 3 and len(set(connections)) == 1

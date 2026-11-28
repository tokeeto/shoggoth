"""Images given by URL: downloaded once into the cache, used from there
(also on the next load), fetched again only when refreshed."""
import http.server
import threading
from pathlib import Path

import pytest

from shoggoth import files, url_images

from conftest import card_data, project_data

PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f'
       b'\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d'
       b'\x00\x00\x00\x00IEND\xaeB`\x82')


@pytest.fixture
def server():
    """ A local web server: {'/art.png': bytes}, plus a count of requests. """
    content = {'/art.png': PNG, '/noext': PNG}
    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            body = content.get(self.path)
            if body is None:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', 'image/png')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{httpd.server_address[1]}', content, hits
    httpd.shutdown()


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(files, 'root_dir', tmp_path / 'data')
    monkeypatch.setattr(url_images, '_failed', {})
    monkeypatch.setattr(url_images, 'defer_on_main_thread', False)


def test_recognises_addresses_even_after_pathlib_mangled_them():
    assert url_images.as_url('https://example.com/a.png') == 'https://example.com/a.png'
    assert url_images.as_url(Path('https://example.com/a.png')) == 'https://example.com/a.png'
    assert url_images.as_url('HTTP://x.org/b') == 'http://x.org/b'
    assert url_images.as_url('art/a.png') is None
    assert url_images.as_url('C:/art/a.png') is None


def test_downloads_once_and_reuses_the_copy(server):
    base, _, hits = server
    first = url_images.cached_file(base + '/art.png')
    assert first.read_bytes() == PNG and first.suffix == '.png'
    assert url_images.cached_file(base + '/art.png') == first
    assert hits == ['/art.png']


def test_suffix_from_the_content_type(server):
    base, _, _ = server
    assert url_images.cached_file(base + '/noext').suffix == '.png'


def test_refresh_downloads_again(server):
    base, content, hits = server
    url_images.cached_file(base + '/art.png')
    content['/art.png'] = PNG + b'changed'
    url_images.refresh(base + '/art.png')
    assert url_images.cached_file(base + '/art.png').read_bytes().endswith(b'changed')
    assert hits == ['/art.png', '/art.png']


def test_a_failure_is_not_retried_at_once(server):
    base, content, hits = server
    assert url_images.cached_file(base + '/missing.png') is None
    assert url_images.cached_file(base + '/missing.png') is None
    assert hits == ['/missing.png']
    url_images.refresh(base + '/missing.png')   # the user set the field again
    content['/missing.png'] = PNG
    assert url_images.cached_file(base + '/missing.png') is not None


def test_project_find_file_resolves_addresses(server, load_project):
    base, _, hits = server
    url = base + '/art.png'
    project = load_project(project_data(cards=[card_data('a', front={'type': 'asset', 'illustration': url})]))
    path = project.find_file(url)
    assert path is not None and path.read_bytes() == PNG
    # what the renderer does with an illustration value
    assert project.find_file(Path(url)) == path
    # opening the project again uses the cached copy, without asking the server
    assert load_project(project_data()).find_file(url) == path
    assert hits == ['/art.png']


def test_the_main_thread_never_waits(server, monkeypatch):
    base, _, _ = server
    monkeypatch.setattr(url_images, 'defer_on_main_thread', True)
    done = threading.Event()
    monkeypatch.setattr(url_images, 'on_downloaded', lambda url: done.set())
    assert url_images.cached_file(base + '/art.png') is None
    assert done.wait(10)
    assert url_images.cached_file(base + '/art.png') is not None

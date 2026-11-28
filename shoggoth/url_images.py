"""
Images given by URL: any image field (illustration, masks, icons, templates,
`<image src="...">`) may hold an `http(s)://` address instead of a path.

`Project.find_file` turns such an address into a local copy kept in
`<user data>/url_cache/`, downloading it the first time. After that the copy
is used as it is -- opening a project never re-downloads anything -- until
`refresh(url)` forgets it, which the editor does when the user changes the
field. A failed download is remembered for a short while, so a bad address
doesn't stall every render.

No Qt in here: the renderer (headless `-r` included) uses it directly.
"""
import hashlib
import logging
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from shoggoth import files

logger = logging.getLogger('shoggoth')

# Also matches what pathlib makes of a URL: Path('https://a/b') is 'https:/a/b'
# (and 'https:\\a\\b' on Windows), and many callers wrap values in Path.
_URL_RE = re.compile(r'^(https?):[\\/]+(?P<rest>[^\\/].*)$', flags=re.IGNORECASE)

TIMEOUT = 15                 # seconds
MAX_BYTES = 200 * 1024 ** 2  # larger downloads are refused
RETRY_AFTER = 60             # seconds before a failed address is tried again

_IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.tif', '.tiff',
                   '.svg', '.pdf', '.jxl', '.avif', '.heic'}
_CONTENT_TYPES = {
    'image/png': '.png', 'image/jpeg': '.jpg', 'image/webp': '.webp', 'image/gif': '.gif',
    'image/bmp': '.bmp', 'image/tiff': '.tiff', 'image/svg+xml': '.svg',
    'application/pdf': '.pdf', 'image/jxl': '.jxl', 'image/avif': '.avif',
}

# Set by the UI: a call on the main thread then never waits for a download;
# it gets None, the download runs in the background, and `on_downloaded(url)`
# is called (from that thread) when it's there.
defer_on_main_thread = False
on_downloaded = None

_lock = threading.Lock()
_url_locks: dict[str, threading.Lock] = {}
_failed: dict[str, float] = {}      # url -> time of the failure


def cache_dir() -> Path:
    return files.root_dir / 'url_cache'


def as_url(value):
    """ The http(s) address in value (a str or a Path that mangled one), or
        None when value isn't one. """
    if value is None:
        return None
    match = _URL_RE.match(str(value).strip())
    if not match:
        return None
    rest = match['rest'].replace('\\', '/')
    return f'{match[1].lower()}://{rest}'


def is_url(value) -> bool:
    return as_url(value) is not None


def _key(url):
    return hashlib.sha256(url.encode('utf-8')).hexdigest()[:32]


def _existing(url):
    folder = cache_dir()
    if not folder.is_dir():
        return None
    for path in folder.glob(_key(url) + '.*'):
        if path.suffix != '.part' and path.is_file():
            return path
    return None


def cached_file_if_present(value):
    """ The local copy of the address in value if there is one; never downloads. """
    url = as_url(value)
    return _existing(url) if url else None


def cached_file(value):
    """ The local copy of the image at the address in value, downloading it
        if there is none yet. None when value isn't an address or the
        download failed. Blocks while downloading. """
    url = as_url(value)
    if url is None:
        return None
    if path := _existing(url):
        return path
    if defer_on_main_thread and threading.current_thread() is threading.main_thread():
        _download_in_background(url)
        return None
    return _fetch(url)


_pending = set()


def _download_in_background(url):
    with _lock:
        if url in _pending:
            return
        _pending.add(url)

    def run():
        try:
            path = _fetch(url)
        finally:
            with _lock:
                _pending.discard(url)
        if path is not None and on_downloaded is not None:
            on_downloaded(url)
    threading.Thread(target=run, daemon=True, name='url-image').start()


def _fetch(url):
    with _lock:
        url_lock = _url_locks.setdefault(url, threading.Lock())
    with url_lock:                 # one download per address at a time
        if path := _existing(url):
            return path
        failed_at = _failed.get(url)
        if failed_at is not None and time.monotonic() - failed_at < RETRY_AFTER:
            return None
        try:
            path = _download(url)
        except Exception as e:
            logger.warning('could not download %s: %s', url, e)
            _failed[url] = time.monotonic()
            return None
        _failed.pop(url, None)
        return path


def refresh(value):
    """ Forgets the copy of the address in value (and any failed attempt), so
        the next use downloads it again. For when the user sets the field. """
    url = as_url(value)
    if url is None:
        return
    _failed.pop(url, None)
    folder = cache_dir()
    if folder.is_dir():
        for path in folder.glob(_key(url) + '.*'):
            try:
                path.unlink()
            except OSError:
                pass


def _suffix(url, content_type):
    suffix = Path(urlsplit(url).path).suffix.lower()
    if suffix in _IMAGE_SUFFIXES:
        return suffix
    content_type = (content_type or '').split(';')[0].strip().lower()
    return _CONTENT_TYPES.get(content_type, '.img')


def _download(url):
    import urllib.request
    request = urllib.request.Request(url, headers={'User-Agent': 'Shoggoth card creator'})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        length = response.headers.get('Content-Length')
        if length and length.isdigit() and int(length) > MAX_BYTES:
            raise ValueError(f'{int(length) // 1024 ** 2} MB is too large')
        suffix = _suffix(url, response.headers.get('Content-Type'))
        folder = cache_dir()
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / (_key(url) + suffix)
        fd, temp = tempfile.mkstemp(dir=folder, suffix='.part')
        try:
            size = 0
            with os.fdopen(fd, 'wb') as out:
                while chunk := response.read(1024 * 256):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise ValueError('the image is too large')
                    out.write(chunk)
            os.replace(temp, target)
        except BaseException:
            try:
                os.unlink(temp)
            except OSError:
                pass
            raise
    logger.info('downloaded %s (%d bytes)', url, size)
    return target

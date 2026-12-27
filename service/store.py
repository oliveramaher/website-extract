"""One cache key per normalized URL, separate life cycles for pages and designs."""
from contextlib import contextmanager
import io
import json
import logging
import os
import tempfile
import threading
import time
from urllib.parse import urlsplit
import zipfile

from .cloud import Cloud
from .paths import DATA, WEEK, key
from .runner import local_capture

log = logging.getLogger(__name__)
locks = [threading.Lock() for _ in range(97)]
slots = threading.BoundedSemaphore(2)


@contextmanager
def browser_slot():
    if not slots.acquire(timeout=5):
        raise BlockingIOError('All capture slots are busy')
    try:
        yield
    finally:
        slots.release()


def lock(ident):
    return locks[int(ident[:8],16) % len(locks)]


def path_for(ident,kind):
    if len(ident)!=32 or any(c not in '0123456789abcdef' for c in ident):
        raise ValueError('Invalid capture id')
    return DATA / (ident + ('.zip' if kind=='page' else '.design.zip'))


def metadata(file):
    with zipfile.ZipFile(file) as z:
        return json.loads(z.read('record.json'))


def valid(file,ident,created=None):
    info=metadata(file)
    return (info['id']==ident and key(info['url'])==ident and
            0<=time.time()-info['created']<WEEK and (created is None or info['created']==created))


def download(ident,kind='page',created=None):
    file=path_for(ident,kind)
    if file.exists() and valid(file,ident,created):
        return file,'disk'
    cloud=Cloud()
    if cloud.enabled:
        try:
            raw=cloud.get(kind+'/'+ident)
            if raw and valid(io.BytesIO(raw),ident,created):
                with tempfile.NamedTemporaryFile(dir=DATA,delete=False) as tmp:
                    tmp.write(raw)
                os.replace(tmp.name,file)
                return file,'cloudflare'
        except Exception as exc:
            log.warning('Cloud read failed (%s)',type(exc).__name__)
    return None,'miss'


def publish(file,kind):
    cloud=Cloud()
    info=metadata(file)
    if info['mode']=='source' or not cloud.enabled or urlsplit(info['url']).query or urlsplit(info['final_url']).query:
        return
    try:
        cloud.put(kind+'/'+info['id'],file.read_bytes(),info['created'])
    except Exception as exc:
        log.warning('Cloud write failed for %s (%s)',info['id'],type(exc).__name__)


def extract(url,refresh=False):
    ident=key(url)
    with lock(ident):
        if not refresh:
            file,source=download(ident)
            if file:return file,source
        with browser_slot():
            previous=path_for(ident,'page')
            retain=previous.exists() and valid(previous,ident) and metadata(previous)['mode']!='source'
            file=local_capture(url,allow_source=True,retain_previous=retain)
            return (previous,'retained') if file is None else (file,'capture')

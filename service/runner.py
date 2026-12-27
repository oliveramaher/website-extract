"""Bound each capture in a child process. Do not pass server secrets into the browser."""
import os
import signal
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from .paths import DATA, ROOT, key
from .network import normalize
from .source import salvage


def child(module, args, folder, timeout=100):
    env={k:os.environ[k] for k in ('PATH','HOME','TMPDIR','LANG','PLAYWRIGHT_BROWSERS_PATH','SYSTEMROOT') if k in os.environ}
    env['EXTRACT_DATA']=str(DATA)
    if shutil.disk_usage(DATA).free<550_000_000:
        env['BROWSER_SMALL']='1'
    with (folder/'job.log').open('w+') as log:
        proc=subprocess.Popen([sys.executable,'-Bu','-m',module,*args,str(folder)],cwd=ROOT,
                              env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        try:
            code=proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid,signal.SIGKILL)
            proc.wait()
            raise TimeoutError('Browser deadline exceeded')
        if code:
            log.seek(0)
            lines=log.read().splitlines()
            raise RuntimeError(next((v[:180] for v in reversed(lines) if 'Error:' in v),'Browser job failed'))


def local_capture(url, *, allow_source=False, retain_previous=False):
    url=normalize(url)
    target=DATA/(key(url)+'.zip')
    with tempfile.TemporaryDirectory(dir=DATA) as tmp:
        folder=Path(tmp)
        try:
            child('service.job',[url],folder,140)
        except (RuntimeError, TimeoutError):
            if not allow_source or not salvage(folder,url):
                raise
            if retain_previous:
                return None
        (folder/'page.zip').replace(target)
    return target

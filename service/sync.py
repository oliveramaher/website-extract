"""Upload and independently verify completed pages or section libraries from a running batch."""
from concurrent.futures import ThreadPoolExecutor,wait,FIRST_COMPLETED
import argparse
import hashlib
import json
import time
import zipfile
from urllib.parse import urlsplit
from .paths import DATA
from .cloud import Cloud,verify_upload


def sync(kind, target, jobs):
    cloud=Cloud()
    if not cloud.enabled:raise SystemExit('Cloud cache configuration required')
    log=DATA/f'verified-{kind}.json'
    verified=json.loads(log.read_text()) if log.exists() else {}
    pending={}
    failed=set()
    suffix='.zip' if kind=='page' else '.design.zip'
    checked={}
    def current(file,info):
        stat=file.stat()
        marker=(stat.st_ino,stat.st_size,stat.st_mtime_ns)
        if file not in checked or marker!=checked[file][0]:
            with zipfile.ZipFile(file) as z:
                record=json.loads(z.read('record.json'))
            if record['created']!=info['created'] or record['id']!=info['id']:
                return False
            if any(urlsplit(record[k]).query for k in ('url','final_url')):
                raise ValueError('Cannot publish a URL with query parameters')
            checked[file]=(marker,hashlib.sha256(file.read_bytes()).hexdigest())
        return True

    def upload(info,file):
        return verify_upload(cloud,kind+'/'+info['id'],file.read_bytes(),info['created'])
    start=time.monotonic()
    with ThreadPoolExecutor(jobs) as pool:
        while time.monotonic()-start<3600:
            batch=json.loads((DATA/'batch.json').read_text())
            ready=0
            for info in batch[:target]:
                ident=info['id']
                file=DATA/(ident+suffix)
                if not file.exists() or not current(file,info):continue
                if ident in verified and verified[ident]['sha256']==checked[file][1]:
                    ready+=1
                    continue
                if ident in failed or ident in (v['id'] for v in pending.values()):continue
                if len(pending)<jobs:pending[pool.submit(upload,info,file)]=info
            if ready==target:return
            if not pending:
                if failed:break
                time.sleep(3)
                continue
            for future in wait(pending,return_when=FIRST_COMPLETED)[0]:
                info=pending.pop(future)
                try:
                    digest=future.result()
                    verified[info['id']]=dict(sha256=digest,created=info['created'],url=info['url'])
                    tmp=log.with_suffix('.tmp')
                    tmp.write_text(json.dumps(verified,indent=2))
                    tmp.replace(log)
                    print(kind,len(verified),info['url'],flush=True)
                except Exception as exc:
                    print('Failed',info['url'],str(exc)[:240],flush=True)
                    failed.add(info['id'])
                    if len(failed)>=4:raise
    raise SystemExit('Verification incomplete')


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('kind',choices=['page','design'])
    cli.add_argument('--target',type=int,default=100)
    cli.add_argument('--jobs',type=int,default=3)
    args=cli.parse_args()
    sync(args.kind,args.target,args.jobs)

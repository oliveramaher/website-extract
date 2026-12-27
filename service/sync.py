"""Upload and independently verify completed pages or section libraries from a running batch."""
from concurrent.futures import ThreadPoolExecutor,wait,FIRST_COMPLETED
import argparse
import hashlib
import json
import time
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
                if not file.exists():continue
                if ident in verified and verified[ident]['created']==info['created']:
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

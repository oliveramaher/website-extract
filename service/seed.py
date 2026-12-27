"""Build a fixed size library from a prioritized list with alternate domains."""
import argparse
import concurrent.futures as futures
import json
import shutil
import time
import zipfile
from urllib.parse import urlsplit
from .paths import ROOT,DATA,WEEK,key
from .runner import local_capture


def record(path):
    with zipfile.ZipFile(path) as z:
        return json.loads(z.read('record.json'))


def seed(target,jobs):
    saved=DATA/'batch.json'
    previous=json.loads(saved.read_text()) if saved.exists() else []
    hosts_first=[urlsplit(item['url']).hostname for item in previous]
    queue=iter(dict.fromkeys(hosts_first+(ROOT/'sites.txt').read_text().split()))
    accepted={}
    hosts=set()
    def process(host):
        url='https://'+host+'/'
        file=DATA/(key(url)+'.zip')
        if not file.exists() or time.time()-record(file)['created']>=WEEK or record(file)['mode']=='source':
            while shutil.disk_usage(DATA).free<120_000_000:
                print('Paused for disk reserve',flush=True)
                time.sleep(20)
            file=local_capture(url)
        return record(file),file.stat().st_size
    with futures.ThreadPoolExecutor(jobs) as pool:
        running={}
        while len(accepted)<target:
            while len(running)<min(jobs,target-len(accepted)):
                host=next(queue,None)
                if host is None:break
                running[pool.submit(process,host)]=host
            if not running:break
            completed,_=futures.wait(running,return_when=futures.FIRST_COMPLETED)
            for future in completed:
                host=running.pop(future)
                try:
                    info,size=future.result()
                    final=urlsplit(info['final_url']).hostname.removeprefix('www.')
                    if final in hosts:continue
                    hosts.add(final)
                    accepted[host]=info
                    print(len(accepted),host,size,info['mode'],info['text_coverage'],flush=True)
                    tmp=DATA/'batch.tmp'
                    tmp.write_text(json.dumps(list(accepted.values()),indent=2))
                    tmp.replace(DATA/'batch.json')
                except Exception as exc:
                    print('SKIP',host,str(exc)[:155],flush=True)
    if len(accepted)<target:raise SystemExit('Target not reached')


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--target',type=int,default=100)
    cli.add_argument('--jobs',type=int,default=3)
    args=cli.parse_args()
    seed(args.target,args.jobs)

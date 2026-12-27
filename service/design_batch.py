import concurrent.futures
import json
import sys
import tempfile
import time
from pathlib import Path
from .paths import DATA
from .runner import child
from .store import metadata,valid,path_for


def generate(ident):
    dest=path_for(ident,'design')
    with tempfile.TemporaryDirectory(dir=DATA) as tmp:
        child('service.design',[ident],Path(tmp),100)
        (Path(tmp)/'design.zip').replace(dest)
    return dest


def run(item):
    path=path_for(item['id'],'design')
    if path.exists() and valid(path,item['id'],item['created']):return
    try:
        meta=metadata(generate(item['id']))
        print(meta['url'],len(meta['sections']),meta['skipped'][:2],flush=True)
    except Exception as exc:print('ERROR',item['url'],str(exc)[:150],flush=True)


if __name__=='__main__':
    seen=set()
    target=int(sys.argv[1]) if len(sys.argv)>1 else 100
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        while len(seen)<target:
            items=json.loads((DATA/'batch.json').read_text())[:target]
            batch=[i for i in items if i['id'] not in seen]
            list(pool.map(run,batch))
            seen.update(i['id'] for i in batch)
            if not batch:time.sleep(5)

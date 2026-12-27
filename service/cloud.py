"""Private weekly cache. Write immutable parts first and publish their digest last."""
import hashlib
import json
import os
import time

import httpx
from .paths import ROOT, WEEK

CHUNK = 12 * 1024 * 1024
LIMIT = 128 * 1024 * 1024


def config():
    values = {}
    file = ROOT / '.env'
    if file.exists():
        for line in file.read_text().splitlines():
            if line.startswith('EXTRACT_') and '=' in line:
                key,value=line.split('=',1)
                values[key]=value.strip()
    values.update({k:v for k,v in os.environ.items() if k.startswith('EXTRACT_')})
    return values


class Cloud:
    def __init__(self):
        cfg = config()
        self.base = cfg.get('EXTRACT_CACHE_URL','').rstrip('/')
        self.token = cfg.get('EXTRACT_CACHE_TOKEN','')
        self.enabled = bool(self.token and self.base.startswith('https://'))

    def request(self, method, path, data=None):
        if not self.enabled:
            raise RuntimeError('Cloud cache not configured')
        for attempt in range(4):
            try:
                r = httpx.request(method, self.base+'/v1/'+path, content=data,
                     headers={'Authorization':'Bearer '+self.token, 'Content-Type':'application/octet-stream'},
                     timeout=65,follow_redirects=False)
                if method=='GET' and r.status_code==404:
                    return None
                r.raise_for_status()
                return r.content
            except httpx.HTTPError as error:
                if isinstance(error,httpx.HTTPStatusError) and error.response.status_code in (401,403,413):
                    raise
                if attempt==3:raise
                time.sleep(2**attempt)

    def put(self, path, data, created):
        if not 0 < len(data) <= LIMIT:raise ValueError('Invalid object size')
        digest = hashlib.sha256(data).hexdigest()
        count = (len(data)+CHUNK-1)//CHUNK
        for i in range(count):
            self.request('PUT', f'{path}/{digest}/{i}', data[i*CHUNK:(i+1)*CHUNK])
        meta = dict(size=len(data), sha256=digest, parts=count, created=created)
        self.request('PUT',path,json.dumps(meta).encode())
        return digest

    def get(self, path):
        raw = self.request('GET',path)
        if not raw:return None
        meta = json.loads(raw)
        if time.time()-meta['created']>=WEEK:return None
        digest = meta['sha256']
        if not 0 < meta['size'] <= LIMIT or meta['parts'] != (meta['size']+CHUNK-1)//CHUNK:
            raise ValueError('Invalid cache metadata')
        parts=[]
        for i in range(meta['parts']):
            part=self.request('GET',f'{path}/{digest}/{i}')
            if not part:return None
            parts.append(part)
        data=b''.join(parts)
        if len(data)!=meta['size'] or hashlib.sha256(data).hexdigest()!=digest:
            raise ValueError('Cache integrity check failed')
        return data


def verify_upload(cloud,path,data,created):
    digest=cloud.put(path,data,created)
    for delay in [0,2,5,12,25,30]:
        time.sleep(delay)
        if cloud.get(path)==data:return digest
    raise RuntimeError('Cloud readback mismatch for '+path)

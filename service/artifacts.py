"""Resolve a design's asset references against the full capture on demand."""
import base64
import hashlib
import io
import json
import re
import tempfile
import zipfile
from pathlib import Path
from .design import URI, ASSET, STYLES
from variables import render


def lookup(page,design,tokens):
    values={}
    missing=set(tokens)
    if not missing:return values
    for ident in list(missing):
        name='extra/'+ident
        if name in design.namelist():
            values[ident]=design.read(name).decode()
            missing.remove(ident)
    if missing:
        with zipfile.ZipFile(page) as z:
            for m in URI.finditer(z.read('page.html').decode()):
                ident=hashlib.sha256(m[0].encode()).hexdigest()[:24]
                if ident in missing:
                    values[ident]=m[0]
                    missing.remove(ident)
                    if not missing:break
    if missing:raise ValueError('Asset missing in page')
    return values


def asset(page,design,token):
    with zipfile.ZipFile(design) as z:
        if token not in json.loads(z.read('assets.json')):raise KeyError(token)
        uri=lookup(page,z,[token])[token]
        return base64.b64decode(uri.split(',',1)[1],validate=True)


def reference(page,design,info,output):
    n=info['number']
    with zipfile.ZipFile(design) as z:
        def read(name):
            return z.read(f'{n}/{name}')
        structure=read('structure.html').decode()
        if output=='structure':return structure.encode()
        values=read('values.json')
        if output=='values':return values
        assets=json.loads(z.read('assets.json'))
        if output=='reference':
            return {**info,'structure':structure,'values':json.loads(values),
                    'assets':{i:assets[i] for i in info['assets'] if i in assets},
                    'palette':z.read('palette.css').decode()}
        css=z.read('styles.css').decode()
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)
            for name in ['values.json','structure.html','runtime.html.gz']:
                (directory/name).write_bytes(read(name))
            (directory/'palette.css').write_bytes(z.read('palette.css'))
            markup=render(directory)
        assembled=markup.replace(STYLES,css.replace('</style','<\\/style'),1)
        payloads=lookup(page,z,set(ASSET.findall(assembled)))
        if output=='html':
            return ASSET.sub(lambda m:payloads[m[1]],assembled).encode()

        # Portable source bundle. No cloud credentials, fetches or service required.
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as bundle:
            bundle.writestr('structure.html',structure)
            bundle.writestr('values.json',values)
            bundle.writestr('palette.css',z.read('palette.css'))
            bundle.writestr('styles.css',css)
            bundle.writestr('runtime.html.gz',read('runtime.html.gz'))
            bundle.write(Path(__file__).resolve().parents[1]/'brand-style/pipeline/variables.py','variables.py')
            bundle.writestr('build.py',BUILDER)
            bundle.writestr('index.html',ASSET.sub(lambda m:payloads[m[1]],assembled))
            manifest={}
            for ident,uri in payloads.items():
                manifest[ident]=assets[ident]
                bundle.writestr('assets/'+ident,base64.b64decode(uri.split(',',1)[1]))
            bundle.writestr('assets.json',json.dumps(manifest,indent=2))
        return stream.getvalue()


BUILDER=r'''"""Run python3 build.py after editing the files in this directory."""
import base64,json,re
from pathlib import Path
from variables import render
folder=Path(__file__).resolve().parent
assets=json.loads((folder/'assets.json').read_text())
def insert(m):
    key=m[1]
    data=(folder/'assets'/key).read_bytes()
    return 'data:'+assets[key]['type']+';base64,'+base64.b64encode(data).decode()
css=(folder/'styles.css').read_text().replace('</style',r'<\/style')
doc=render(folder).replace('/* shared stylesheet */',css,1)
(folder/'index.html').write_text(re.sub('data:extract/([a-f0-9]{24})',insert,doc))
'''

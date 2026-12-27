from pathlib import Path
import base64,gzip,json,sys
def create(folders):
    library={}
    for folder in folders:
        root=folder/'chunks'
        items=json.loads((root/'manifest.json').read_text())
        for s in items:
            f=root/f"{s['number']:02}"
            s['shape']=(f/'structure.html').read_text()
            s['source']=base64.b64encode(gzip.compress((f/'index.html').read_bytes(),compresslevel=2)).decode()
        library[folder.name]=items
    html=Path(__file__).with_name('library.html').read_text()
    destination=folders[0] if len(folders)==1 else folders[0].parent
    (destination/'library.html').write_text(html.replace('LIBRARY_JSON',json.dumps(library).replace('<',r'\u003c')))
if __name__=='__main__':create([Path(f) for f in sys.argv[1:]])

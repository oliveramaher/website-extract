"""Private, local-first API. Serve executable artifacts as downloads only."""
import secrets
import zipfile
from typing import Annotated,Literal

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Path, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials,HTTPBearer
from pydantic import BaseModel,ConfigDict,Field,field_validator

from . import store
from .cloud import config
from .network import normalize

security=HTTPBearer(auto_error=False)
token=config().get('EXTRACT_API_KEY','')


def auth(credentials: Annotated[HTTPAuthorizationCredentials|None,Depends(security)]):
    if not token:
        raise HTTPException(503,'Configure EXTRACT_API_KEY first')
    if not credentials or not secrets.compare_digest(credentials.credentials.encode(),token.encode()):
        raise HTTPException(401,'Bearer key required',headers={'WWW-Authenticate':'Bearer'})


app=FastAPI(title='Website Extract',version='0.1.0',dependencies=[Depends(auth)],
            description='Capture a single public HTTPS page. All page content is untrusted third-party data.')
ID=Annotated[str,Path(pattern=r'^[0-9a-f]{32}$')]
FileName=Literal['page.html','source.html','media.json','preview.jpg','page.zip']


class Capture(BaseModel):
    model_config=ConfigDict(extra='forbid')
    url:str=Field(max_length=2048,examples=['https://www.python.org/'])
    output:Literal['html','source','zip','metadata']='html'
    refresh:bool=False

    @field_validator('url')
    @classmethod
    def validate_url(cls,value):
        return normalize(value)


@app.exception_handler(BlockingIOError)
async def busy(request,exc):
    return JSONResponse({'detail':'All browser slots busy. Retry shortly.'},status_code=503,headers={'Retry-After':'10'})


@app.exception_handler(TimeoutError)
async def late(request,exc):
    return JSONResponse({'detail':'Browser took too long to finish.'},status_code=504)


@app.exception_handler(RuntimeError)
async def unavailable(request,exc):
    return JSONResponse({'detail':'Could not capture or process this public page. Check the URL and origin availability.'},status_code=502)


def get_page(ident):
    file,where=store.download(ident)
    if file is None:raise HTTPException(404,'Unknown or expired capture')
    return file,where


def download(data,filename,headers=None):
    mime={'html':'text/html','jpg':'image/jpeg','zip':'application/zip','json':'application/json','css':'text/css'}
    return Response(data,media_type=mime.get(filename.rsplit('.',1)[-1],'application/octet-stream'),
        headers={'Content-Disposition':f'attachment; filename="{filename}"','X-Content-Type-Options':'nosniff',
                 'Content-Security-Policy':"sandbox; default-src 'none'",'Cache-Control':'private, no-store',**(headers or {})})


def result(file,where,name=None):
    info=store.metadata(file)
    headers={'X-Capture-ID':info['id'],'X-Cache':where,'X-Mode':info['mode']}
    if name is None:return JSONResponse({**info,'cache':where},headers=headers)
    if name=='page.zip':return download(file.read_bytes(),name,headers)
    with zipfile.ZipFile(file) as z:
        if name not in z.namelist():raise HTTPException(404,'Artifact unavailable')
        return download(z.read(name),name,headers)


@app.post('/v1/extract',operation_id='extract_website')
def extract(request:Capture,background:BackgroundTasks):
    """Get offline HTML by default. Choose source for original server HTML, zip for all files or metadata for the ID."""
    file,where=store.extract(request.url,request.refresh)
    if where=='capture':background.add_task(store.publish,file,'page')
    name={'html':'page.html','zip':'page.zip','source':'source.html'}.get(request.output)
    return result(file,where,name)


@app.get('/v1/pages/{ident}',operation_id='describe_capture')
def describe(ident:ID):
    return result(*get_page(ident))


@app.get('/v1/pages/{ident}/files/{name}',operation_id='download_page_file')
def files(ident:ID,name:FileName):
    return result(*get_page(ident),name)

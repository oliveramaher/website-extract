"""Private, local-first API. Serve executable artifacts as downloads only."""
import secrets
import zipfile
from typing import Annotated,Literal

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Path, Query, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials,HTTPBearer
from pydantic import BaseModel,ConfigDict,Field,field_validator

from . import artifacts, catalog, store
from .search import search, summary
from .design_batch import generate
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
    if info['mode']=='source' and name=='page.html':
        name='source.html'
        headers['X-Capture-Warning']='Offline replay unavailable. Original source returned.'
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


Number=Annotated[int,Path(ge=1,le=30)]


def design_files(ident,background):
    page,_=get_page(ident)
    with store.lock(ident):
        info=store.metadata(page)
        if info['mode']=='source':
            raise HTTPException(409,'Only source HTML is available. Refresh the capture to retry offline replay.')
        design,where=store.download(ident,'design',info['created'])
        if design is None:
            with store.browser_slot():
                design=generate(ident)
            background.add_task(store.publish,design,'design')
    return page,design


@app.get('/v1/pages/{ident}/sections',operation_id='list_sections')
def sections(ident:ID,background:BackgroundTasks):
    """Analyze the offline DOM on first use. Reports candidate boundaries, styles, counts and skipped regions."""
    _,design=design_files(ident,background)
    return store.metadata(design)


@app.get('/v1/pages/{ident}/sections/{number}',operation_id='section_reference')
def section(ident:ID,number:Number,background:BackgroundTasks,
            output:Literal['reference','structure','values','html','zip']='reference'):
    """Request a JSON reference, separate fields, standalone HTML, or editable ZIP. Scripts may differ from the whole page."""
    page,design=design_files(ident,background)
    info=next((x for x in store.metadata(design)['sections'] if x['number']==number),None)
    if not info:raise HTTPException(404,'Section not found')
    result=artifacts.reference(page,design,info,output)
    if output=='reference':return result
    if output=='values':return Response(result,media_type='application/json')
    return download(result,{'structure':'structure.html','html':'index.html','zip':'section.zip'}[output])


@app.get('/v1/pages/{ident}/design/{name}',operation_id='design_file')
def design_resource(ident:ID,name:Literal['palette.css','styles.css','assets.json'],background:BackgroundTasks):
    """Stylesheets and assets are shared by all sections on a page."""
    _,design=design_files(ident,background)
    with zipfile.ZipFile(design) as z:
        return download(z.read(name),name)


@app.get('/v1/pages/{ident}/assets/{asset_id}',operation_id='asset_bytes')
def get_asset(ident:ID,asset_id:Annotated[str,Path(pattern=r'^[a-f0-9]{24}$')],background:BackgroundTasks):
    page,design=design_files(ident,background)
    try:return download(artifacts.asset(page,design,asset_id),asset_id)
    except KeyError:raise HTTPException(404,'Asset unavailable')


@app.get('/v1/library',operation_id='list_library')
def library():
    """Browse the indexed batch. A new individual capture does not replace a curated example."""
    sites=catalog.load()
    return dict(count=len(sites), sections=sum(len(s['sections']) for s in sites),
                sites=[summary(s) for s in sites])


@app.get('/v1/search',operation_id='find_design_examples')
def find(q:Annotated[str,Query(max_length=280)]='',kind:Literal['section','site']='section',
         mode:Literal['semantic','style']='semantic',
         role:Annotated[str|None,Query(max_length=40)]=None,
         similar_to:Annotated[str|None,Query(pattern=r'^[a-f0-9]{32}$')]=None,
         section:Annotated[int|None,Query(ge=1,le=30)]=None,
         limit:Annotated[int,Query(ge=1,le=30)]=8):
    """Use semantic for subject matter or style for CSS and structure. Provide q or similar_to. Add section to select one example."""
    if bool(q.strip())==bool(similar_to) or (section and not similar_to) or (role and kind=='site'):
        raise HTTPException(422,'Use q or similar_to. Section requires similar_to. Role applies to sections only.')
    try:
        return search(catalog.load(),q.strip(),kind,role,similar_to,section,limit,mode)
    except KeyError as exc:
        raise HTTPException(404,exc.args[0])

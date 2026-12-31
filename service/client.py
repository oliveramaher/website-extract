"""Small JSON-oriented client for agents and the local command line."""
import argparse
import asyncio
import json
from pathlib import Path
import sys
import httpx
from .cloud import config

BASE = 'http://127.0.0.1:8765'


async def run():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--local',action='store_true',help='Use the FastAPI app directly, without starting a server')
    commands = cli.add_subparsers(dest='command', required=True)
    capture = commands.add_parser('extract', help='Download a public HTTPS page')
    capture.add_argument('url')
    capture.add_argument('--output', choices=['html','source','metadata','zip'], default='html')
    capture.add_argument('--refresh', action='store_true')
    find = commands.add_parser('search', help='Find section or website references')
    find.add_argument('query', nargs='?', default='')
    find.add_argument('--similar-to')
    find.add_argument('--section', type=int)
    find.add_argument('--kind', choices=['site','section'], default='section')
    find.add_argument('--mode', choices=['semantic','style'], default='semantic')
    find.add_argument('--role')
    find.add_argument('--limit', type=int, default=5)
    get = commands.add_parser('get', help='Retrieve a relative API path from a search result')
    get.add_argument('path')
    for item in (capture, get):
        item.add_argument('-o','--save',type=Path,help='Save the response to a new file')
    args = cli.parse_args()
    secret = config().get('EXTRACT_API_KEY')
    if not secret:
        cli.error('Configure EXTRACT_API_KEY first')
    headers={'Authorization':'Bearer '+secret}
    transport=None
    if args.local:
        from .api import app
        transport=httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(base_url=BASE, timeout=240, trust_env=False, follow_redirects=False,
                                 headers=headers, transport=transport) as client:
        if args.command=='extract':
            result=await client.post('/v1/extract',json=dict(url=args.url,output=args.output,refresh=args.refresh))
        elif args.command=='search':
            options = dict(q=args.query, role=args.role, similar_to=args.similar_to, kind=args.kind,
                           section=args.section,limit=args.limit,mode=args.mode)
            result=await client.get('/v1/search',params={k:v for k,v in options.items() if v is not None})
        else:
            if not args.path.startswith('/v1/') or '\\' in args.path:
                cli.error('Provide a relative path starting with /v1/')
            result=await client.get(args.path)
    if not result.is_success:
        raise SystemExit(f'HTTP {result.status_code} — {result.text[:250]}')
    dest = getattr(args,'save',None)
    if dest is None and 'attachment' in result.headers.get('content-disposition',''):
        cli.error('Use -o FILE for downloadable responses')
    if dest is not None:
        dest.parent.mkdir(parents=True,exist_ok=True)
        with dest.open('xb') as f:
            f.write(result.content)
        print(json.dumps(dict(path=str(dest), bytes=len(result.content), id=result.headers.get('x-capture-id'),
                              mode=result.headers.get('x-mode'), cache=result.headers.get('x-cache'))))
    else:
        print(json.dumps(result.json(),ensure_ascii=False,indent=2))


if __name__ == '__main__':
    try:
        asyncio.run(run())
    except httpx.ConnectError:
        sys.exit(f'Start the local API at {BASE} first.')
    except FileExistsError as exc:
        sys.exit(f'Choose a new file. {exc.filename} already exists.')

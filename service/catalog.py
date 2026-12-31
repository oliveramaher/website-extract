"""Build the searchable reference library from a batch of public captures."""
import argparse
import gzip
import hashlib
import json
import math
import os
import tempfile
import time
import zipfile
from urllib.parse import urlsplit

from .cloud import Cloud, verify_upload
from .paths import DATA, WEEK
from .profiles import description, visual
from .store import metadata, path_for, valid

KEY = 'index/' + '0' * 32
INDEX = DATA / 'catalog.json.gz'
DIM = 384


def describe(section):
    """Include actual layout hints alongside the copy. Never embed raw HTML."""
    styles = section.get('styles', {})
    heading = styles.get('heading', {})
    size = heading.get('size', '')
    flags = []
    if size.endswith('px') and float(size[:-2]) >= 54:
        flags.append('oversized headline')
    if section['role'] == 'faq':
        flags.append('questions answers accordion')
    if section['role'] == 'navigation':
        flags.append('navbar header menu')
    if section['role'] == 'pricing':
        flags.append('tiers plans subscription')
    if section['counts'].get('cards', 0) > 1:
        flags.append('card grid')
    return dict(visual=visual(section), number=section['number'], role=section['role'], title=section['title'][:140],
                tags=sorted(set(section['tags'] + flags)), excerpt=' '.join(section['excerpt'].split())[:175],
                heading_size=size, height=section['height'])


def documents(batch):
    result = []
    for entry in batch:
        ident = entry['id']
        page = path_for(ident, 'page')
        design = path_for(ident, 'design')
        if not valid(page, ident) or not valid(design, ident, metadata(page)['created']):
            raise ValueError(f'Stale page or section pack for {ident}')
        info = metadata(design)
        if any(urlsplit(info[k]).query for k in ('url', 'final_url')):
            raise ValueError('Only public, query-free seed pages can be indexed')
        site = {k: info[k] for k in ('id', 'url', 'title', 'mode', 'created', 'missing', 'broken_images')}
        with zipfile.ZipFile(page) as z:
            source = z.read('source.html').decode('utf-8', 'replace')
        site['description'] = description(source, info['sections'], info['title'])
        site['sections'] = [describe(s) for s in info['sections']]
        result.append(site)
    return result


def text(item):
    if 'sections' in item:
        return ' '.join([item['title'], item.get('description','')])[:530]
    return ' '.join([item['role'], *item['tags'], item['heading_size'], item['title'], item['excerpt']])[:530]


def embed(cloud, texts):
    # The Worker checks length in UTF-16 code units, including astral symbols.
    texts = [v.encode('utf-16-le')[:1536].decode('utf-16-le','ignore') for v in texts]
    request = json.dumps(texts, ensure_ascii=False).encode()
    if len(request)>65536 and len(texts)>1:
        mid=len(texts)//2
        return embed(cloud,texts[:mid])+embed(cloud,texts[mid:])
    vectors = json.loads(cloud.request('POST', 'embed', request))
    if len(vectors) != len(texts):
        raise ValueError('Unexpected vector count')
    result = []
    for row in vectors:
        norm = math.hypot(*row)
        if len(row) != DIM or not math.isfinite(norm) or not norm:
            raise ValueError('Invalid embedding')
        result.append([round(x / norm, 5) for x in row])
    return result


def save(path, records):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(gzip.compress(json.dumps(records, separators=(',', ':')).encode(), compresslevel=4))
    os.replace(tmp.name, path)


def build(sites, cloud):
    cache = DATA / 'bge-small-v1-5.json.gz'
    known = json.loads(gzip.decompress(cache.read_bytes())) if cache.exists() else {}
    rows = [r for s in sites for r in [s, *s['sections']]]
    def digest(r):
        return hashlib.sha256(text(r).encode()).hexdigest()
    for start in range(0, len(rows), 32):
        chunk = rows[start:start+32]
        missing = {digest(r): text(r) for r in chunk if digest(r) not in known}
        if missing:
            known.update(zip(missing, embed(cloud, list(missing.values()))))
            save(cache, known)
        for row in chunk:
            row['vector'] = known[digest(row)]
        print('Embedded', start + len(chunk), 'of', len(rows), flush=True)
    save(cache, {digest(r): r['vector'] for r in rows})


def load():
    cloud = Cloud()
    if INDEX.exists():
        sites = json.loads(gzip.decompress(INDEX.read_bytes()))
    else:
        sites = []
    now = time.time()
    if not any(now - s['created'] < WEEK for s in sites) and cloud.enabled:
        raw = cloud.get(KEY)
        if raw:
            sites = json.loads(gzip.decompress(raw))
            save(INDEX, sites)
    return [s for s in sites if 0 <= now - s['created'] < WEEK]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cloud', action='store_true', help='Embed with Workers AI and sync the private index')
    opts = parser.parse_args()
    sites = documents(json.loads((DATA / 'batch.json').read_text()))
    if opts.cloud:
        cloud = Cloud()
        build(sites, cloud)
    save(INDEX, sites)
    if opts.cloud:
        verify_upload(cloud, KEY, INDEX.read_bytes(), int(time.time()))
        print('Verified Cloudflare index')
    print(len(sites), 'sites and', sum(len(s['sections']) for s in sites), 'sections')

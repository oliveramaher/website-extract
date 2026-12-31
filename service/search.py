"""Small-library exact search with an offline lexical path."""
import re
from .catalog import embed, text
from .cloud import Cloud
from .profiles import PROFILE, style_similarity


def summary(site):
    return {**{k: v for k, v in site.items() if k not in ('sections', 'vector')},
            'sections': len(site['sections']), 'path': '/v1/pages/' + site['id']}


def words(value):
    return set(re.findall(r'[\w-]+', value.lower()))


def style_terms(value):
    aliases = {'centered':'center', 'minimalist':'minimal', 'grids':'grid','rounded':'rounded',
               'serifed':'serif','monospace':'mono', 'monospaced':'mono', 'headlines':'heading',
               'headline':'heading','headings':'heading','image':'images','imagery':'images',
               'photo':'images','card':'cards','buttons':'button','big':'large'}
    return {aliases.get(w,w) for w in re.findall(r'[a-z]+', value.lower())}


def match_style(item, query):
    # Repeated rows cannot increase a page's score.
    signatures = {tuple(s.get('visual',())) for s in item.get('sections',[item])}
    terms = style_terms(query)
    matches = set()
    for signature in signatures:
        matches.update(terms & style_terms(' '.join(signature)))
    return sorted(matches)


def search(sites, query='', kind='section', role=None, site_id=None, number=None, limit=8, mode='semantic'):
    source = None
    if site_id:
        site = next((s for s in sites if s['id'] == site_id), None)
        if not site:
            raise KeyError('Site absent from library')
        source = site if number is None else next((s for s in site['sections'] if s['number'] == number), None)
        if not source:
            raise KeyError('Section absent from library')

    if mode=='style':
        matches=[]
        for site in sites:
            seen = set()
            for item in [site] if kind=='site' else site['sections']:
                if item is source or (role and item.get('role')!=role):
                    continue
                if kind == 'section':
                    signature = frozenset(item.get('visual', ()))
                    if not signature or signature in seen:
                        continue
                    seen.add(signature)
                terms=match_style(item,query) if query else []
                score=style_similarity(source,item) if source else len(terms)/max(1,len(style_terms(query)))
                if not score:
                    continue
                result=summary(site)
                if kind=='section':
                    result.update({k:v for k,v in item.items() if k!='vector'})
                    result['path']+='/sections/'+str(item['number'])
                else:
                    result['visual']=sorted({t for s in site['sections'] for t in s.get('visual',[])})
                matches.append({**result,'score':round(score,4),'matched':terms})
        matches.sort(key=lambda hit: hit['score'],reverse=True)
        return dict(backend='visual-features',count=min(len(matches),limit),results=matches[:limit])

    vector = source.get('vector') if source else None
    if query and sites and 'vector' in sites[0]:
        cloud = Cloud()
        if cloud.enabled:
            try:
                vector = embed(cloud, [query])[0]
            except Exception:
                # The caller can still search tags and headings without Workers AI.
                vector = None
    terms = words(text(source) if source else query)
    portfolio = (source.get('description', '').startswith(PROFILE) if source
                 else bool({'portfolio', 'portfolios'} & terms))
    matches = []
    for site in sites:
        for item in [site] if kind == 'site' else site['sections']:
            if item is source or (role and item.get('role') != role):
                continue
            description = words(text(item)) | words(site['url'])
            lexical = len(terms & description) / max(len(terms), 1)
            exact_role = item.get('role') in terms or bool(source and source.get('role') == item.get('role') and kind == 'section')
            if vector and item.get('vector'):
                score = sum(a*b for a,b in zip(vector, item['vector'])) + 0.18*lexical
            else:
                if not lexical and not exact_role and terms:
                    continue
                score = lexical
            if kind == 'site' and portfolio and item.get('description', '').startswith(PROFILE):
                score += 0.24
            if exact_role:
                score += 0.22
            result = summary(site)
            if kind == 'section':
                result.update({k:v for k,v in item.items() if k != 'vector'})
                result['path'] += '/sections/' + str(item['number'])
            matches.append({**result, 'score': round(score, 4)})
    matches.sort(key=lambda hit: hit['score'], reverse=True)
    return dict(backend='hybrid' if vector else 'keywords', count=min(len(matches),limit), results=matches[:limit])

"""Public page context and copy-independent visual attributes for retrieval."""
from html.parser import HTMLParser
import colorsys
import json
import re


def clean(value):
    return ' '.join(value.split()) if isinstance(value, str) else ''


PROFILE = 'Personal portfolio and profile'


def excerpt(value, limit):
    if len(value) <= limit:
        return value
    head = value[:limit].rsplit(' ', 1)[0]
    sentences = list(re.finditer(r'[.!?](?= |$)', head))
    return head[:sentences[-1].end()] if sentences and sentences[-1].end() >= 55 else head + '…'


class Metadata(HTMLParser):
    def __init__(self):
        super().__init__()
        self.fields = {}
        self.person = ''
        self.structured = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'meta':
            name = clean(attrs.get('name') or attrs.get('property')).lower()
            if name in ('description','og:description','twitter:description'):
                self.fields[name] = clean(attrs.get('content'))
        self.structured = tag == 'script' and attrs.get('type') == 'application/ld+json'

    def handle_data(self, data):
        if not self.structured or len(data)>100000:
            return
        try:
            item = json.loads(data)
        except (ValueError, RecursionError):
            return
        if not isinstance(item, dict):
            return
        if item.get('@type') == 'ProfilePage':
            item = item.get('mainEntity')
        if not isinstance(item,dict) or item.get('@type') != 'Person':
            return
        company = item.get('worksFor')
        if isinstance(company,dict):
            company = company.get('name')
        self.person = ' '.join(filter(None, (clean(item.get('name')), clean(item.get('jobTitle')),
                                             'at '+clean(company) if clean(company) else '')))


def description(source, sections, title):
    meta = Metadata()
    try:
        meta.feed(source[:500000])
    except (ValueError, AssertionError):
        pass
    parts = []
    def add(value):
        value = clean(value)
        if value and not any(value.casefold() in p.casefold() for p in parts):
            parts.append(value)
    add(next((meta.fields[k] for k in ('description','og:description','twitter:description')
              if meta.fields.get(k)), ''))
    excerpts = [clean(s['excerpt']) for s in sections if s['role'] not in ('navigation','footer','logos','testimonials')]
    # Prefer the author's own wording. Do not assign an employer from client logos.
    intro = ' '.join([title, *parts, *excerpts[:2]])[:950]
    current = next((line for line in excerpts if re.search(
        r'\b(?:\d{4}\s*[–—-]\s*present|currently (?:work|at|employed)|I work (?:at|on|for))\b',line,re.I)), '')
    if meta.person or (re.search(r'\b(engineer|developer|designer|writer|artist|photographer)\b',intro,re.I)
        and (re.search(r"\bI(?:[’']m| am| work| build)\b",intro)
             or re.fullmatch(r"[A-Z][\w.-]+(?: [A-Z][\w.-]+){1,3}", title)
             and re.search(r'\b(is an?|portfolio)\b',intro,re.I))):
        parts.insert(0, PROFILE)
        # Prefer page-visible employment evidence over stale structured profile data.
        add(excerpt(current, 240) or meta.person)
    if excerpts and excerpts[0] != current:
        add(excerpt(excerpts[0], 210))
    if len(' '.join(parts))<125 and len(excerpts)>1:
        add(excerpt(excerpts[1], 165))
    return excerpt(' · '.join(parts), 560) or clean(title)


def size(value):
    m = re.match(r'-?[\d]+(?:\.\d+)?',value or '')
    return float(m[0]) if m else 0


def tone(value):
    channels = [float(x)/255 for x in re.findall(r'\d+(?:\.\d+)?',value or '')[:3]]
    if len(channels)!=3:
        return ''
    hue, light, sat = colorsys.rgb_to_hls(*channels)
    if sat<.17 or light<.08 or light>.96:
        return 'neutral'
    return ('red','orange','yellow','green','green','teal','cyan','blue','blue','purple','pink','red')[int(hue*12)%12]


def visual(section):
    """Use only CSS and structural measurements. Ignore labels, copy, domain and number of repeats."""
    styles = section.get('styles',{})
    heading = styles.get('heading',{})
    body = styles.get('body',{})
    button = styles.get('button',{})
    tags = set(section.get('tags',[]))
    result = set()
    for flag in ('light','dark','animated','rounded','grid','flex'):
        if flag in tags:
            result.add(flag)
    for name in ('images','videos','inputs','tables','cards','questions'):
        if section.get('counts',{}).get(name):
            result.add(name)
    if heading:
        px = size(heading.get('size'))
        result.add('oversized' if px>=54 else 'large' if px>=36 else 'compact')
        result.add('bold' if size(heading.get('weight'))>=600 else 'regular')
        if size(heading.get('tracking'))<0:
            result.add('tight')
    for key, style in [('heading',heading),('body',body),('button',button)]:
        if not style:
            continue
        align = style.get('align','start')
        result.add(key+'-'+('left' if align=='start' else align))
        font = style.get('font','').lower()
        family = 'mono' if 'mono' in font else 'serif' if 'serif' in font.replace('sans-serif','') else 'sans'
        result.add(key+'-'+family)
        color = tone(style.get('color'))
        if color:
            result.add(key+'-'+color)
    if button:
        result.add('pill' if size(button.get('radius'))>=18 else 'soft' if size(button.get('radius'))>2 else 'square')
    return sorted(result)


def style_similarity(a,b):
    # Give each distinct design one vote. Match closest layouts in both directions.
    def signatures(item):
        return {frozenset(s['visual']) for s in item.get('sections',[item]) if s.get('visual')}
    left,right=signatures(a),signatures(b)
    if not left or not right:
        return 0
    def best(xs,ys):
        return sum(max(len(x&y)/len(x|y) for y in ys) for x in xs)/len(xs)
    return (best(left,right)+best(right,left))/2

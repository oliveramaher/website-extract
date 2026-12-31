"""Resolve CSS imports relative to each sheet before combining their declarations."""
import base64
import re
from urllib.parse import urljoin

URL = re.compile(r"""url\(\s*["']?([^"')]+?)["']?\s*\)""", re.I)
IMPORT = re.compile(r"""@import\s+(?:url\(\s*)?["'](data:text/css(?:;charset=[\w-]+)?;base64,[a-z0-9+/=]+)["']\s*\)?\s*([^;{}]*);""", re.I)
QUOTED_IMPORT = re.compile(r"""(@import\s+)["']([^"']+)["']""", re.I)


def local_css(key, resources, data):
    """Bundle imported fonts/images against the URL of their owning file."""
    budget = 32 * 1024 * 1024

    def bundle(url, parents):
        nonlocal budget
        source = resources[url][1].decode('utf-8', 'replace')
        source = QUOTED_IMPORT.sub(r'\1url("\2")', source)
        def resolve(match):
            nonlocal budget
            target = urljoin(url, match[1])
            if target not in resources:
                return match[0]
            if resources[target][0] != 'text/css':
                return 'url("' + data(target) + '")'
            if target in parents or len(parents)>=8 or budget<=0:
                return 'url("data:text/css,")'
            nested = bundle(target, parents | {target})
            budget -= len(nested)
            if budget<0:
                return 'url("data:text/css,")'
            return 'url("data:text/css;base64,' + base64.b64encode(nested.encode()).decode() + '")'
        return URL.sub(resolve, source)

    return bundle(key, {key})


def inline_imports(css, depth=0):
    """A browser drops @import after ordinary rules in a concatenated stylesheet."""
    if depth >= 8:
        return css

    def expand(match):
        try:
            raw = base64.b64decode(match[1].split(',',1)[1], validate=True)
        except ValueError:
            return match[0]
        body = inline_imports(raw.decode('utf-8-sig','replace'),depth+1)
        body = re.sub(r'^\s*@charset\s+[^;]+;', '', body, flags=re.I)
        condition = match[2].strip()
        layer = re.match(r'^layer(?:\(([\w.-]+)\))?(?:\s+|$)',condition)
        if layer:
            condition = condition[layer.end():]
        supports = re.match(r'^supports\(([^()]*)\)\s*',condition)
        if supports:
            condition = condition[supports.end():]
        if condition:
            body = '@media '+condition+' {\n'+body+'\n}'
        if supports:
            body = '@supports ('+supports[1]+') {\n'+body+'\n}'
        if layer:
            body = '@layer '+(layer[1] or '')+' {\n'+body+'\n}'
        return '\n'+body+'\n'

    return IMPORT.sub(expand,css)

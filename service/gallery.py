"""Generate a private, offline page of original viewport previews and section commands."""
import base64
from collections import Counter
import html
import json
from pathlib import Path
from urllib.parse import urlsplit
import zipfile

from . import store
from .paths import DATA


def card(page, sections, preview):
    # Only IDs and numeric positions belong in commands. All site copy is untrusted.
    ident = page['id']
    store.path_for(ident, 'page')
    name = html.escape(urlsplit(page['url']).hostname.removeprefix('www.'))
    command = '.venv/bin/python -m service.client --local get'
    pagecmd = f"{command} '/v1/pages/{ident}/files/page.html' -o output/{ident[:6]}.html"
    rows = []
    for section in sections:
        number = int(section['number'])
        path = f'/v1/pages/{ident}/sections/{number}'
        cmd = f"{command} '{path}?output=zip' -o output/{ident[:6]}-{number}.zip"
        role = html.escape(section['role'])
        title = html.escape(section['title'][:66])
        rows.append(f'<li data-kind="{role}"><button title="Copy download command" data-copy="{html.escape(cmd)}">'
                    f'<b>{number:02d}</b><em>{role}</em><span>{title}</span><i>⧉</i></button></li>')
    flagged = bool(page['missing'] or page['broken_images'])
    hint = f"{page['missing']} missing media requests · {page['broken_images']} broken images"
    warning = f'<span class="warning" title="{html.escape(hint)}">Media flag</span>' if flagged else ''
    mode = html.escape(page['mode'])
    encoded = base64.b64encode(preview).decode('ascii')
    return f"""<article data-warn="{int(flagged)}" data-mode="{mode}">
    <button class="view" aria-label="View {name} screenshot" data-open>
      <img alt="{name} original homepage preview" src="data:image/jpeg;base64,{encoded}" loading="lazy">
    </button>
    <div class="info">
      <header><h2>{name}</h2><button class="copy" data-copy="{html.escape(pagecmd)}">Copy command</button></header>
      <p>{mode.capitalize()} · {len(sections)} section{'s' if len(sections)!=1 else ''} {warning}</p>
      <details><summary>Sections</summary><ul>{''.join(rows)}</ul></details>
    </div></article>"""


def render(batch):
    roles = Counter()
    cards = []
    for page in batch:
        ident = page['id']
        record = store.metadata(store.path_for(ident, 'design'))
        if record['created'] != page['created']:
            raise ValueError(f'Rebuild the section pack for {ident}')
        sections = record['sections']
        roles.update(s['role'] for s in sections)
        with zipfile.ZipFile(store.path_for(ident,'page')) as archive:
            cards.append(card(page, sections, archive.read('preview.jpg')))
    options = []
    for role, count in sorted(roles.items()):
        title = role.upper() if role in ('faq','cta') else role.capitalize()
        options.append(f'<option value="{html.escape(role)}">{html.escape(title)} · {count}</option>')
    template = Path(__file__).with_suffix('.html').read_text()
    return (template.replace('SITE_COUNT', str(len(cards))).replace('SECTION_COUNT', str(sum(roles.values())))
            .replace('OPTIONS', ''.join(options)).replace('CARDS', ''.join(cards)))


if __name__ == '__main__':
    dest = DATA/'Library.html'
    dest.write_text(render(json.loads((DATA/'batch.json').read_text())))
    print(dest)

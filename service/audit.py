"""Reassemble every section locally and compare archive checksums with verified uploads."""
import argparse
import hashlib
import json
import sys
import zipfile
from . import store, artifacts
from .paths import DATA


def audit(batch, cloud=False):
    verified = {}
    if cloud:
        for kind in ('page','design'):
            verified[kind] = json.loads((DATA / f'verified-{kind}.json').read_text())
    total, errors, checks = 0, [], 0
    for entry in batch:
        ident = entry['id']
        page = store.path_for(ident, 'page')
        design = store.path_for(ident, 'design')
        try:
            for kind, file in [('page',page), ('design',design)]:
                if not store.valid(file, ident, entry['created']):
                    raise ValueError(f'Stale {kind}')
                if cloud and verified[kind][ident]['sha256'] != hashlib.sha256(file.read_bytes()).hexdigest():
                    raise ValueError(f'Unverified {kind}')
                with zipfile.ZipFile(file) as z:
                    if z.testzip() is not None:
                        raise ValueError('Bad archive')
                checks += 1
            for section in store.metadata(design)['sections']:
                try:
                    html = artifacts.reference(page, design, section, 'html')
                    if (b'data-export-root' not in html or b'/* shared stylesheet */' in html
                            or artifacts.ASSET.search(html.decode())):
                        raise ValueError('Unresolved export')
                    total += 1
                except Exception as exc:
                    errors.append([ident, section['number'], str(exc)[:100]])
        except Exception as exc:
            errors.append([ident, None, str(exc)[:100]])
    return dict(archives=checks, sections=total, errors=errors)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--check-sync',action='store_true',help='Check the hashes from the last successful cloud readback')
    opts = cli.parse_args()
    report = audit(json.loads((DATA / 'batch.json').read_text()), opts.check_sync)
    print(json.dumps(report,indent=2))
    sys.exit(bool(report['errors']))

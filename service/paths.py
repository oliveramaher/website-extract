import os
import sys
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'brand-style' / 'pipeline'))
DATA = Path(os.getenv('EXTRACT_DATA', ROOT / 'data')).resolve()
DATA.mkdir(exist_ok=True, parents=True)
WEEK = 7 * 86400


def key(url):
    return hashlib.sha256(('v1:' + url).encode()).hexdigest()[:32]

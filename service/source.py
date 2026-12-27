"""Preserve an accepted public HTML response if offline assembly fails."""
import json
import time
import zipfile
from .paths import key


def salvage(folder, url):
    # live.json is only written after HTTP type, challenge and content checks.
    required = ('source.html', 'live.json', 'url.txt')
    if not all((folder / name).is_file() for name in required):
        return False
    try:
        live = json.loads((folder / 'live.json').read_text())
    except (OSError, ValueError):
        return False
    source = folder / 'source.html'
    if not 0 < source.stat().st_size <= 32 * 1024 * 1024:
        return False
    record = dict(id=key(url), url=url, final_url=(folder/'url.txt').read_text(), title=live['title'][:180],
                  created=int(time.time()), mode='source', assets=0, missing=None, broken_images=None,
                  text_coverage=None, live_height=live['height'], offline_height=None,
                  warning='Only the original server response is available. Offline replay failed.')
    with zipfile.ZipFile(folder/'page.zip', 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('record.json', json.dumps(record))
        z.write(source, 'source.html')
        if (folder/'preview.jpg').is_file():
            z.write(folder/'preview.jpg', 'preview.jpg')
    return True

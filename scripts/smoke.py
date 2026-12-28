"""Verify a built/running image serves the exact packaged scanner, not a JSON error."""
import hashlib
import json
from pathlib import Path
import sys
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bank import SCANNER_SHA256, APP_VERSION

base = sys.argv[1].rstrip('/')
for attempt in range(30):
    try:
        with urllib.request.urlopen(base+'/health',timeout=2) as response:
            health=json.load(response)
        assert health['ok'] and health['scanner_ready'] and health['version']==APP_VERSION
        break
    except Exception:
        if attempt==29:
            raise
        time.sleep(1)
with urllib.request.urlopen(base+'/scanner-decoder.js?v='+APP_VERSION,timeout=10) as response:
    assert 'javascript' in response.headers['Content-Type']
    assert hashlib.sha256(response.read()).hexdigest()==SCANNER_SHA256
with urllib.request.urlopen(base+'/',timeout=10) as response:
    page=response.read()
    assert b'/scanner-decoder.js?v=' in page and b'/students.js?v=' in page
with urllib.request.urlopen(base+'/students.js?v='+APP_VERSION,timeout=10) as response:
    assert 'javascript' in response.headers['Content-Type']
    assert b'async function students()' in response.read()
print('Image health, version, scanner JavaScript and checksum verified.')

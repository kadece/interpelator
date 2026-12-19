"""Regression test: build payload dzielnic musi byc deterministyczny miedzy procesami.

Wczesniej parse_radny/_alias_sets iterowaly po setach, wiec kolejnosc pol 'radni'
w docs/dzielnice/<slug>/dane.json zalezała od PYTHONHASHSEED (inny hash przy kazdym
buildzie → szum w diffach automatu). Test porownuje hash payloadu przy roznych seedach.
"""

import hashlib
import os
from pathlib import Path
import subprocess
import sys

REPO = Path(__file__).resolve().parents[1]

SNIPPET = """
import hashlib, json, os, sys
sys.path.insert(0, os.environ['REPO_DIR'])
from pipeline import dzielnice
docs = dzielnice.load_documents('bemowo')[:40]
payload = dzielnice._payload('Bemowo', 'bemowo', docs)
blob = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode('utf-8')
print('HASH=' + hashlib.sha256(blob).hexdigest())
"""


def _payload_hash(seed: int) -> str:
    env = dict(os.environ, PYTHONHASHSEED=str(seed), REPO_DIR=str(REPO))
    result = subprocess.run(
        [sys.executable, "-c", SNIPPET],
        capture_output=True, text=True, env=env, cwd=str(REPO), timeout=120,
    )
    assert result.returncode == 0, result.stderr
    line = [l for l in result.stdout.splitlines() if l.startswith("HASH=")]
    assert line, result.stdout[-500:]
    return line[-1]


def test_payload_deterministyczny_miedzy_seedami():
    hashes = {_payload_hash(seed) for seed in (1, 2, 42)}
    assert len(hashes) == 1, "payload dane.json zalezy od PYTHONHASHSEED: %s" % hashes

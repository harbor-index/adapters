from pathlib import Path
import os,json
ROOT=Path(__file__).resolve().parent
INSTALL=[(ROOT/'artifacts/codex.tgz','/tmp/ads-pinned.tgz'),(ROOT/'common.py','/tmp/ads-common.py'),(ROOT/'configs/codex.toml','/tmp/ads-common.toml'),(ROOT/'install.py','/tmp/ads-install.py')]
SETUP=['python3','-I','-S','/tmp/ads-install.py']
AGENT=['python3','-I','-S','/tmp/ads-common.py']
def record(out):
    path=Path(os.environ['ADS_PROOF'])
    proof=json.loads(out.strip().splitlines()[-1])
    with path.open('x') as f:print(json.dumps(proof,indent=2,sort_keys=True),file=f)
    return proof

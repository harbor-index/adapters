import urllib.request,tarfile,hashlib,base64,shutil,json
from pathlib import Path
url='https://registry.npmjs.org/@openai/codex/-/codex-0.166.0-linux-arm64.tgz'
sri='sha512-w0ScAsBr9aZKtIFrh6HN6KU2yjKKeSCzYfbb7DB0Ccj4BYPzeZtUeQprbycLCwuX3AFQdbdjapmLho2iot74jQ=='
target=Path('artifacts/codex.tgz')
with urllib.request.urlopen(url,timeout=60) as src, target.open('wb') as dst:
 shutil.copyfileobj(src,dst,1024**2)
with target.open('rb') as f:
 assert 'sha512-'+base64.b64encode(hashlib.file_digest(f,'sha512').digest()).decode()==sri
with tarfile.open(target,'r:gz') as t:
 for m in t:
  if m.isfile():print(m.name,m.size)

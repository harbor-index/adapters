"""Install checksum-pinned NLP resources during the image build, never at test time."""
import hashlib
import io
import json
from pathlib import Path
import sys
import urllib.request
import zipfile

manifest = json.loads(Path(sys.argv[1]).read_text())
destination = Path(sys.argv[2])
for resource in manifest:
    with urllib.request.urlopen(resource["url"], timeout=90) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != resource["sha256"]:
        raise ValueError(f"NLTK resource checksum mismatch: {resource['name']}")
    target = destination / resource["category"]
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        archive.extractall(target)

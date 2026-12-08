"""Download this task's signal file from the pinned Hugging Face revision and check it."""

import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path

spec = json.loads(Path(__file__).with_name("signal.json").read_text())
target = Path("/data") / spec["path"]
target.parent.mkdir(parents=True, exist_ok=True)
url = f"https://huggingface.co/datasets/{spec['repo']}/resolve/{spec['revision']}/{spec['path']}"

for attempt in range(5):
    try:
        digest = hashlib.sha256()
        with urllib.request.urlopen(url, timeout=120) as response, target.open("wb") as out:
            while chunk := response.read(1 << 20):
                digest.update(chunk)
                out.write(chunk)
        break
    except Exception as error:
        print(f"download attempt {attempt + 1} failed: {error}", file=sys.stderr)
        time.sleep(10 * (attempt + 1))
else:
    sys.exit(f"could not download {url}")

size = target.stat().st_size
if size != spec["size"] or digest.hexdigest() != spec["sha256"]:
    sys.exit(f"{spec['path']}: got {size} bytes, sha256 {digest.hexdigest()}; "
             f"expected {spec['size']} bytes, sha256 {spec['sha256']}")
print(f"{spec['path']}: {size} bytes, sha256 ok")

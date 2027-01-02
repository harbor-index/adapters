"""Rebuild the request the official MMSI-Bench harness sends to an OpenAI model.

The official harness is the VLMEvalKit copy in openrobotlab/mmsi-bench at
commit 13e58a2b8b30d880d7e8a1e4a6aa1c0feda94cac, run with its config entry
"gpt-4.1-2025-04-14": GPT4V(temperature=0, img_size=-1, img_detail="high",
retry=10). This module needs Pillow and does not import Harbor.
"""

import base64
import io
import os
import os.path as osp
from pathlib import Path
from typing import Sequence

from PIL import Image

RETRY = 10  # config entry retry=10
WAIT = 5  # OpenAIWrapper default wait=5, passed to BaseAPI
DEFAULT_TIMEOUT = 60  # OpenAIWrapper default timeout=60
MAX_TOKENS = 2048  # OpenAIWrapper default max_tokens
TEMPERATURE = 0
IMG_DETAIL = "high"
IMG_SIZE = -1
# OpenAIWrapper sets 'Failed to obtain answer via API. ' and then calls
# BaseAPI.__init__, which replaces it with its own default below.
FAIL_MSG = "Failed to obtain answer via API."


def request_timeout(timeout: float = DEFAULT_TIMEOUT) -> float:
    """The HTTP timeout OpenAIWrapper sends: requests.post(..., timeout=self.timeout * 1.1)."""
    return round(timeout * 1.1, 6)


TIMEOUT = request_timeout()  # 66.0 s with the default timeout


# vlmeval/smp/vlm.py lines 92-103, unchanged.
def encode_image_to_base64(img, target_size=-1, fmt='JPEG'):
    # if target_size == -1, will not do resizing
    # else, will set the max_size ot (target_size, target_size)
    if img.mode in ('RGBA', 'P', 'LA'):
        img = img.convert('RGB')
    if target_size > 0:
        img.thumbnail((target_size, target_size))
    img_buffer = io.BytesIO()
    img.save(img_buffer, format=fmt)
    image_data = img_buffer.getvalue()
    ret = base64.b64encode(image_data).decode('utf-8')
    return ret


# vlmeval/smp/vlm.py lines 111-118, unchanged.
def decode_base64_to_image(base64_string, target_size=-1):
    image_data = base64.b64decode(base64_string)
    image = Image.open(io.BytesIO(image_data))
    if image.mode in ('RGBA', 'P', 'LA'):
        image = image.convert('RGB')
    if target_size > 0:
        image.thumbnail((target_size, target_size))
    return image


# vlmeval/smp/vlm.py lines 121-126, unchanged.
def decode_base64_to_image_file(base64_string, image_path, target_size=-1):
    image = decode_base64_to_image(base64_string, target_size=target_size)
    base_dir = osp.dirname(image_path)
    if not osp.exists(base_dir):
        os.makedirs(base_dir, exist_ok=True)
    image.save(image_path)


def image_url(raw: bytes, workdir: Path, name: str) -> str:
    """Encode one image the way the official harness does.

    dump_image writes the decoded image to a .jpg file (a JPEG re-encode), and
    prepare_itlist opens that file and encodes it as JPEG again.
    """
    path = Path(workdir) / f"{name}.jpg"
    decode_base64_to_image_file(base64.b64encode(raw).decode("utf-8"), str(path))
    with Image.open(path) as img:
        return "data:image/jpeg;base64," + encode_image_to_base64(img, target_size=IMG_SIZE)


def build_payload(model: str, image_urls: Sequence[str], prompt: str, max_tokens: int = MAX_TOKENS) -> dict:
    """The request body of OpenAIWrapper.generate_inner for images then text.

    max_tokens is GPT4V's max_tokens argument (default 2048 in the harness).
    """
    content = [{"type": "image_url", "image_url": {"url": u, "detail": IMG_DETAIL}} for u in image_urls]
    content.append({"type": "text", "text": prompt})
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": content}],
        "n": 1,
        "temperature": TEMPERATURE,
    }
    if "o1" in model or "o3" in model:
        payload["max_completion_tokens"] = max_tokens
        payload.pop("temperature")
    else:
        payload["max_tokens"] = max_tokens
    return payload


def is_success(answer: str | None) -> bool:
    """BaseAPI.generate accepts an attempt when this holds (and the HTTP status is 2xx)."""
    return answer is not None and answer != "" and FAIL_MSG not in answer

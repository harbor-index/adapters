"""Remove non-rendering authoring metadata without changing raster samples."""
import hashlib
import os
import re
import struct
import tempfile
import zlib
from pathlib import Path

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
TEXT_CHUNKS = {b"tEXt", b"zTXt", b"iTXt"}
SVG_AUTHOR_PATHS = re.compile(
    rb"\s+(?:inkscape:export-filename|sodipodi:docbase|sodipodi:docname)\s*=\s*(?:\"[^\"]*\"|'[^']*')"
)


def clean_png(data):
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("Invalid PNG signature")
    result, offset, ended = [PNG_SIGNATURE], len(PNG_SIGNATURE), False
    while offset < len(data):
        length = struct.unpack_from(">I", data, offset)[0]
        end = offset + length + 12
        chunk = data[offset:end]
        if len(chunk) != length + 12:
            raise ValueError("Truncated PNG chunk")
        kind = chunk[4:8]
        if zlib.crc32(chunk[4:-4]) != struct.unpack(">I", chunk[-4:])[0]:
            raise ValueError("PNG checksum mismatch")
        if kind not in TEXT_CHUNKS:
            result.append(chunk)
        offset = end
        if kind == b"IEND":
            ended = True
            break
    if not ended or offset != len(data):
        raise ValueError("Unexpected PNG ending")
    # IDAT, color profiles, gamma, dimensions and all other chunks remain exact.
    return b"".join(result)


def portable_input(source, cache):
    source, cache = Path(source), Path(cache)
    if source.suffix.lower() not in (".png", ".svg"):
        return source
    original = source.read_bytes()
    cleaned = clean_png(original) if source.suffix.lower() == ".png" else SVG_AUTHOR_PATHS.sub(b"", original)
    if original == cleaned:
        return source
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / (hashlib.sha256(cleaned).hexdigest() + source.suffix.lower())
    if not target.exists():
        with tempfile.NamedTemporaryFile(dir=cache, delete=False) as stream:
            stream.write(cleaned)
            temporary = stream.name
        os.chmod(temporary, 0o644)
        os.replace(temporary, target)
    return target

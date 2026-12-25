"""Build small TSV files shaped like the official MMSI-Bench evaluation file."""

import base64
import csv
import hashlib
from pathlib import Path

JPEG = b"\xff\xd8\xff\xe0fake"
PNG = b"\x89PNG\r\n\x1a\nfake"


def write_fixture_tsv(path: Path, rows: list[dict]) -> str:
    """Write rows the way the official TSV stores them and return the file's MD5.

    Each row has index, images (a list of bytes), question, answer and category
    (one of the Chinese labels the official file uses).
    """
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, delimiter="\t", lineterminator="\n")
        writer.writerow(["index", "image", "question", "answer", "category"])
        for row in rows:
            images = repr([base64.b64encode(b).decode("ascii") for b in row["images"]])
            writer.writerow([row["index"], images, row["question"], row["answer"], row["category"]])
    return hashlib.md5(Path(path).read_bytes()).hexdigest()

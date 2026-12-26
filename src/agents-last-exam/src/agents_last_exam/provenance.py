"""Check local reference bytes against the pinned Hugging Face tree metadata."""

import hashlib
from pathlib import Path


def verify_reference(root: Path, name: str, expected: str) -> Path:
    path = root / name
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Invalid verifier file: {name}")
    if not path.is_file():
        raise FileNotFoundError(f"Missing verifier file: {name}")

    # HF reports a SHA-256 for LFS files and a Git object ID for plain blobs.
    # For the latter we compare repository identity, not an invented SHA-256.
    kind, _, digest = expected.partition(":")
    with path.open("rb") as stream:
        if kind == "sha256":
            actual = hashlib.file_digest(stream, "sha256")
        elif kind == "git-blob":
            actual = hashlib.sha1(usedforsecurity=False)
            actual.update(f"blob {path.stat().st_size}\0".encode("ascii"))
            for block in iter(lambda: stream.read(65536), b""):
                actual.update(block)
        else:
            raise ValueError(f"Unknown reference identity: {kind}")
    if actual.hexdigest() != digest:
        raise ValueError(f"Reference revision mismatch: {name}")
    return path

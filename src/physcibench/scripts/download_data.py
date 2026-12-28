"""Download and verify the published benchmark revision for local generation."""

from argparse import ArgumentParser
from pathlib import Path

from huggingface_hub import hf_hub_download

from physcibench.adapter import SCOPE, check_sha256
from physcibench.main import DEFAULT_DATA_DIR


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    args = parser.parse_args()
    for filename, digest in SCOPE["data_sha256"].items():
        path = hf_hub_download(
            repo_id=SCOPE["data_repository"],
            repo_type="dataset",
            revision=SCOPE["data_revision"],
            filename=filename,
            local_dir=args.data_dir,
        )
        check_sha256(Path(path), digest)


if __name__ == "__main__":
    main()

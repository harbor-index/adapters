"""
Main entry point for the OSWorld 2.0 adapter.

Constructs the Adapter class defined in adapter.py and calls run() to generate tasks
in the Harbor format at the configured output directory.
"""

import argparse
from pathlib import Path

from .adapter import OSWorldV2Adapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "osworld-v2"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory to write generated tasks",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Generate only the first N tasks",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing tasks",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these task IDs",
    )
    parser.add_argument(
        "--osworld-root",
        type=Path,
        default=None,
        help="OSWorld-V2 checkout at the pinned release with gated task classes and assets "
        "downloaded. Default: $OSWORLD_V2_ROOT, else ./OSWorld-V2",
    )
    parser.add_argument(
        "--qcow2-path",
        type=Path,
        default=None,
        help="Unpacked VM image. Default: $OSWORLD_V2_QCOW2, else <osworld-root>/docker_vm_data/",
    )
    parser.add_argument(
        "--website-host-suffix",
        default=None,
        help="Host suffix of the mocked-website deployment. Default: $WEBSITE_HOST_SUFFIX",
    )
    parser.add_argument(
        "--build-controller-image",
        action="store_true",
        help="Build the shared controller base image before generating tasks",
    )
    args = parser.parse_args()

    adapter = OSWorldV2Adapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        osworld_root=args.osworld_root,
        qcow2_path=args.qcow2_path,
        website_host_suffix=args.website_host_suffix,
    )
    if args.build_controller_image:
        adapter.build_controller_image()
    for path in adapter.run():
        print(path)


if __name__ == "__main__":
    main()

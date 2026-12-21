"""Prepare pinned public dependencies and host-local settings, without running a model."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from .common import (
    HERE,
    contained,
    pins,
    public_mount_modes,
    read_json,
    sha256,
    verify_file,
    write_json,
)
from .oracles import export_bundle, install_archive
from .specs import materialize_specs


def cached_download(url, target, digest):
    target = Path(target)
    if target.is_file() and sha256(target) == digest:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=target.parent, suffix=".part")
    temporary = Path(name)
    try:
        with (
            os.fdopen(fd, "wb") as stream,
            urllib.request.urlopen(url, timeout=120) as response,
        ):
            shutil.copyfileobj(response, stream)
        verify_file(temporary, digest)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def fetch(args):
    """Fetch replay actions and, optionally, public release metadata and scene archives."""
    lock = pins()
    root = Path(args.output_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    hub = args.hf_endpoint.rstrip("/") + "/datasets"
    oracle = lock["oracles"]
    archive = root / oracle["archive"]
    url = f"{hub}/{oracle['repo']}/resolve/{oracle['revision']}/{oracle['archive']}?download=true"
    cached_download(url, archive, oracle["archive_sha256"])
    install_archive(archive, root / "oracles")
    if args.oracles_only:
        print(f"Verified 90 trajectories in {root / 'oracles'}")
        return
    source = lock["assets"]
    revision = f"{source['revision']}/{source['release']}"
    base = f"{hub}/{source['repo']}"
    for name in ("SHA256SUMS", "INSTANCE-MAP.json"):
        cached_download(
            f"{base}/raw/{revision}/{name}",
            root / name,
            source["metadata_sha256"][name],
        )
    sums = checksum_table(root)
    verify_file(root / "INSTANCE-MAP.json", sums["INSTANCE-MAP.json"])
    catalog = read_json(args.catalog or HERE / "catalog.json")
    selected = selected_records(read_json(root / "INSTANCE-MAP.json"), catalog)
    archives = sorted({r["archive"] for r in selected})
    for name in archives:
        target = contained(root / "archives", name)
        if args.archives:
            cached_download(
                f"{base}/resolve/{revision}/archives/{name}?download=true",
                target,
                sums["archives/" + name],
            )
    write_json(
        root / "DOWNLOAD-RECEIPT.json",
        {
            "repo": source["repo"],
            "revision": source["revision"],
            "release": source["release"],
            "metadata_sha256": sha256(root / "INSTANCE-MAP.json"),
            "archives": archives,
            "archives_downloaded": args.archives,
        },
    )
    print(
        json.dumps(
            {
                "selected": len(selected),
                "required_archives": archives,
                "downloaded": args.archives,
            },
            indent=2,
        )
    )


def checksum_table(release):
    return {
        name.lstrip("*").strip(): digest
        for digest, name in (
            line.split(maxsplit=1)
            for line in (release / "SHA256SUMS").read_text().splitlines()
            if line.strip()
        )
    }


def selected_records(index, catalog):
    records = []
    for entry in catalog["entries"]:
        matches = [
            r
            for r in index
            if r.get("task") == entry["task"]
            and r.get("difficulty") == entry["difficulty"]
            and r.get("instance_id") == entry["instance_id"]
            and r.get("split") == "train"
        ]
        if (
            len(matches) != 1
            or matches[0].get("spec_file_sha256") != entry["spec_sha256"]
        ):
            raise ValueError(
                f"pinned public assets do not match selected instance {entry['cell']}; do not substitute"
            )
        records.append(matches[0])
    return records


def extract_archive(path, output):
    """Validate member paths and internal hard links; reject symlinks and device files."""
    intermediate = None
    try:
        if path.name.endswith((".tar.zst", ".tzst")):
            fd, name = tempfile.mkstemp(suffix=".tar", dir=output.parent)
            intermediate = Path(name)
            with os.fdopen(fd, "wb") as stream:
                subprocess.run(["zstd", "-dc", str(path)], stdout=stream, check=True)
            path = intermediate
        with tarfile.open(path) as archive:
            for member in archive.getmembers():
                contained(output, member.name)
                if member.islnk():
                    contained(output, member.linkname)
                elif not (member.isfile() or member.isdir()):
                    raise ValueError(
                        "public asset archive contains a symlink or special file"
                    )
            archive.extractall(output, filter="data")
    finally:
        if intermediate:
            intermediate.unlink(missing_ok=True)


def prepare_data(args):
    release = Path(args.release_dir).resolve(strict=True)
    output = Path(args.output_dir).resolve()
    if output.exists():
        raise FileExistsError("data output already exists; prepare a fresh directory")
    wheel = Path(args.wheel).resolve(strict=True)
    verify_file(wheel, pins()["evaluator"]["sha256"])
    sums = checksum_table(release)
    for name, expected in pins()["assets"]["metadata_sha256"].items():
        verify_file(release / name, expected)
    verify_file(release / "INSTANCE-MAP.json", sums["INSTANCE-MAP.json"])
    catalog = read_json(args.catalog or HERE / "catalog.json")
    records = selected_records(read_json(release / "INSTANCE-MAP.json"), catalog)
    archives = sorted({r["archive"] for r in records})
    for name in archives:
        verify_file(contained(release / "archives", name), sums["archives/" + name])
    output.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".m2a-data-", dir=output.parent))
    try:
        for name in archives:
            extract_archive(contained(release / "archives", name), stage)
        with zipfile.ZipFile(wheel) as archive:
            members = [
                n
                for n in archive.namelist()
                if n.startswith("mind2act_eval/") and not n.endswith("/")
            ]
            if not members:
                raise ValueError("official wheel contains no mind2act_eval package")
            for name in members:
                dest = contained(stage / "code", name)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(archive.read(name))
        for row in records:
            spec = contained(stage, row["spec"])
            verify_file(spec, row["spec_file_sha256"])
            asset_root = contained(stage, row["asset_root"])
            for relative in read_json(spec)["assets"].values():
                if not contained(asset_root, relative).exists():
                    raise ValueError("public archive missing a referenced asset")
        records = materialize_specs(stage, records)
        write_json(stage / "INSTANCE-MAP.json", records)
        write_json(
            stage / "PUBLIC-SOURCES.json",
            {
                "wheel_sha256": sha256(wheel),
                "evaluator": pins()["evaluator"],
                "assets": pins()["assets"],
                "archive_sha256": {name: sums["archives/" + name] for name in archives},
                "evaluator_files": {
                    p.relative_to(stage).as_posix(): sha256(p)
                    for p in (stage / "code").rglob("*")
                    if p.is_file()
                },
            },
        )
        public_mount_modes(stage)
        stage.rename(output)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    print(f"Prepared {len(records)} public training scenes at {output}")


def specs(args):
    package = Path(args.package).resolve(strict=True)
    receipt = read_json(package / "PUBLIC-SOURCES.json")
    if receipt.get("wheel_sha256") != pins()["evaluator"]["sha256"]:
        raise ValueError("expected the pinned public evaluator package")
    index = package / "INSTANCE-MAP.json"
    records = materialize_specs(package, read_json(index))
    temporary = index.with_suffix(".json.pending")
    write_json(temporary, records)
    temporary.replace(index)
    print(
        json.dumps(
            {
                "instances": len(records),
                "runtime_specs": sum("runtime_spec" in r for r in records),
            }
        )
    )


def runtime(args):
    """Copy the packaged, content-addressed HTTP build context into a new directory."""
    output = Path(args.output_dir).resolve()
    if output.exists():
        raise FileExistsError(
            "runtime destination already exists, choose a fresh directory"
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    source = pins()["http_runtime"]
    stage = Path(tempfile.mkdtemp(prefix=".runtime-stage-", dir=output.parent))
    try:
        for name, digest in source["inventory"].items():
            src = contained(HERE / source["source"], name)
            dest = contained(stage, name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            verify_file(dest, digest)
            dest.chmod(0o755 if name.endswith(".sh") else 0o644)
        verify_file(
            stage / "docker/client/requirements.lock",
            pins()["client_requirements_sha256"],
        )
        template = stage / "harbor/template/instruction.md"
        template.parent.mkdir(parents=True)
        shutil.copyfile(HERE / "task-template/instruction.md", template)
        verify_file(template, source["instruction_sha256"])
        public_mount_modes(stage, scripts=True)
        stage.rename(output)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    print(output)


def host(args):
    package = Path(args.package).resolve(strict=True)
    if not (package / "PUBLIC-SOURCES.json").is_file():
        raise ValueError("expected a prepared public data package")
    if not args.gpu.isdecimal():
        raise ValueError("GPU must be a single non-negative host index")
    volume = (
        args.volume
        or "mind2act-public-" + hashlib.sha256(str(package).encode()).hexdigest()[:16]
    )
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]+", volume):
        raise ValueError("expected a simple local Docker volume name")
    text = f"export M2A_DATA_VOLUME={volume}\nexport M2A_GPU_ID={int(args.gpu)}\n"
    output = Path(args.output_file)
    if output.exists():
        raise FileExistsError("host configuration already exists")
    if args.create_volume:
        options = {"type": "none", "o": "rbind,ro", "device": str(package)}
        cmd = ["docker", "volume", "create", "--driver", "local"]
        for key, value in options.items():
            cmd.extend(["--opt", f"{key}={value}"])
        subprocess.run([*cmd, volume], check=True, stdout=subprocess.DEVNULL)
        (info,) = json.loads(
            subprocess.check_output(["docker", "volume", "inspect", volume])
        )
        if info.get("Driver") != "local" or info.get("Options") != options:
            raise ValueError(
                "volume name already points to different data or mount options"
            )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8", newline="\n")
    print(output)


def job(args):
    dataset = Path(args.dataset).resolve(strict=True)
    oracle = args.agent == "oracle"
    overlay = HERE / "oracle-compose.yaml"
    compose = []
    if oracle:
        compose = [
            "  extra_docker_compose:",
            "    - " + json.dumps(str(overlay.resolve(strict=True))),
        ]
    output = Path(args.output_file)
    if output.exists():
        raise FileExistsError("job configuration already exists")
    text = "\n".join(
        [
            "schema_version: 2",
            "datasets:",
            "  - path: " + json.dumps(str(dataset)),
            "agents:",
            "  - name: " + args.agent,
            "environment:",
            "  type: docker",
            "  delete: true",
            *compose,
            "verifier:",
            "  env:",
            '    ROBOT_EXPECT_JOINTS: "1"'
            if oracle
            else '    ROBOT_EXPECT_JOINTS: "0"',
            "n_concurrent_trials: 1",
            "n_samples: 1",
            "retry:",
            "  max_retries: 0",
            "",
        ]
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8", newline="\n")
    print(output)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Prepare public Mind2Act sources; no parity or publishing."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser(
        "fetch",
        help="fetch public release metadata and optionally selected scene archives",
    )
    p.add_argument("--output-dir", required=True)
    p.add_argument(
        "--hf-endpoint",
        choices=["https://huggingface.co", "https://hf-mirror.com"],
        default="https://huggingface.co",
    )
    p.add_argument("--catalog")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument(
        "--archives",
        action="store_true",
        help="include selected training scene archives",
    )
    mode.add_argument(
        "--oracles-only",
        action="store_true",
        help="verify just the fixed replay bundle",
    )
    p.set_defaults(func=fetch)
    p = commands.add_parser(
        "data", help="verify and assemble public assets and the evaluator wheel"
    )
    p.add_argument("--release-dir", required=True)
    p.add_argument("--wheel", required=True)
    p.add_argument("--output-dir", required=True)
    p.add_argument("--catalog")
    p.set_defaults(func=prepare_data)
    p = commands.add_parser(
        "oracles",
        help="rebuild the fixed rows from the 90 exported tasks, without training media",
    )
    p.add_argument(
        "--dataset",
        required=True,
        help="full 90-task directory containing solution files",
    )
    p.add_argument("--output-dir", required=True)
    p.set_defaults(
        func=lambda args: export_bundle(Path(args.dataset), Path(args.output_dir))
    )
    p = commands.add_parser(
        "specs",
        help="materialize pinned runtime version labels while preserving public source specs",
    )
    p.add_argument("--package", required=True)
    p.set_defaults(func=specs)
    p = commands.add_parser(
        "runtime", help="materialize the bundled HTTP simulator and SDK"
    )
    p.add_argument("--output-dir", required=True)
    p.set_defaults(func=runtime)
    p = commands.add_parser(
        "host",
        help="write shell exports for the task GPU and public data mount",
    )
    p.add_argument("--package", required=True)
    p.add_argument("--gpu", required=True)
    p.add_argument("--output-file", required=True)
    p.add_argument(
        "--volume",
        help="existing or new Docker volume name (default derived from package path)",
    )
    p.add_argument(
        "--create-volume",
        action="store_true",
        help="create or validate the named read-only volume on the local Docker host",
    )
    p.set_defaults(func=host)
    p = commands.add_parser(
        "job",
        help="write a host-local verification job with concrete dataset/config paths",
    )
    p.add_argument("--dataset", required=True)
    p.add_argument("--output-file", required=True)
    p.add_argument("--agent", choices=("oracle", "nop"), required=True)
    p.set_defaults(func=job)
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except (
        ValueError,
        OSError,
        KeyError,
        zipfile.BadZipFile,
        subprocess.CalledProcessError,
    ) as exc:
        parser.exit(2, f"mind2act-prepare: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

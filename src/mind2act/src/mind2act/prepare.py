"""Prepare pinned public dependencies and host-local settings, without running a model."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile

from .common import HERE, contained, pins, read_json, sha256, verify_file, write_json
from .oracles import export_bundle
from .specs import materialize_specs


def download(url, target):
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".part")
    try:
        with urllib.request.urlopen(url, timeout=120) as response, temporary.open("wb") as stream:
            shutil.copyfileobj(response, stream)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def fetch(args):
    """Download pinned release metadata; optionally fetch only the selected scene archives."""
    lock = pins()
    source = lock["assets"]
    root = Path(args.output_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    base = f"{args.hf_endpoint.rstrip('/')}/datasets/{source['repo']}/resolve/{source['revision']}/{source['release']}"
    for name in ("SHA256SUMS", "INSTANCE-MAP.json"):
        download(base + "/" + name, root / name)
        verify_file(root / name, source["metadata_sha256"][name])
    sums = checksum_table(root)
    verify_file(root / "INSTANCE-MAP.json", sums["INSTANCE-MAP.json"])
    catalog = read_json(args.catalog or HERE / "catalog.json")
    selected = selected_records(read_json(root / "INSTANCE-MAP.json"), catalog)
    archives = sorted({r["archive"] for r in selected})
    for name in archives:
        target = contained(root / "archives", name)
        if args.archives:
            if not target.is_file() or sha256(target) != sums["archives/" + name]:
                download(base + "/archives/" + name, target)
            verify_file(target, sums["archives/" + name])
    write_json(root / "DOWNLOAD-RECEIPT.json", {"repo": source["repo"], "revision": source["revision"],
               "release": source["release"], "metadata_sha256": sha256(root / "INSTANCE-MAP.json"),
               "archives": archives, "archives_downloaded": args.archives})
    print(json.dumps({"selected": len(selected), "required_archives": archives, "downloaded": args.archives}, indent=2))


def checksum_table(release):
    return {name.lstrip("*").strip(): digest for digest, name in
            (line.split(maxsplit=1) for line in (release / "SHA256SUMS").read_text().splitlines() if line.strip())}


def selected_records(index, catalog):
    records = []
    for entry in catalog["entries"]:
        matches = [r for r in index if r.get("task") == entry["task"] and r.get("difficulty") == entry["difficulty"]
                   and r.get("instance_id") == entry["instance_id"] and r.get("split") == "train"]
        if len(matches) != 1 or matches[0].get("spec_file_sha256") != entry["spec_sha256"]:
            raise ValueError(f"pinned public assets do not match selected instance {entry['cell']}; do not substitute")
        records.append(matches[0])
    return records


def extract_archive(path, output):
    """Validate member paths and internal hard links; reject symlinks and device files."""
    intermediate = None
    if path.name.endswith((".tar.zst", ".tzst")):
        fd, name = tempfile.mkstemp(suffix=".tar", dir=output.parent)
        os.close(fd)
        intermediate = Path(name)
        with intermediate.open("wb") as stream:
            subprocess.run(["zstd", "-dc", str(path)], stdout=stream, check=True)
        path = intermediate
    try:
        with tarfile.open(path) as archive:
            for member in archive.getmembers():
                contained(output, member.name)
                if member.islnk():
                    contained(output, member.linkname)
                elif not (member.isfile() or member.isdir()):
                    raise ValueError("public asset archive contains a symlink or special file")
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
            members = [n for n in archive.namelist() if n.startswith("mind2act_eval/") and not n.endswith("/")]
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
        write_json(stage / "PUBLIC-SOURCES.json", {
            "wheel_sha256": sha256(wheel), "evaluator": pins()["evaluator"], "assets": pins()["assets"],
            "archive_sha256": {name: sums["archives/" + name] for name in archives},
            "evaluator_files": {p.relative_to(stage).as_posix(): sha256(p) for p in (stage / "code").rglob("*") if p.is_file()},
        })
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
    print(json.dumps({"instances": len(records), "runtime_specs": sum("runtime_spec" in r for r in records)}))


def runtime(args):
    output = Path(args.output_dir).resolve()
    if output.exists():
        raise FileExistsError("runtime checkout already exists; use a fresh directory")
    source = pins()["http_runtime"]
    if args.source_archive:
        archive_path = Path(args.source_archive).resolve(strict=True)
        verify_file(archive_path, source["source_archive_sha256"])
        output.mkdir(parents=True)
        with zipfile.ZipFile(archive_path) as archive:
            for member in archive.infolist():
                destination = contained(output, member.filename)
                if member.is_dir():
                    destination.mkdir(parents=True, exist_ok=True)
                else:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(archive.read(member))
        subprocess.run(["git", "-C", str(output), "init", "--quiet"], check=True)
    else:
        git_env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        subprocess.run(["git", "-c", "credential.helper=", "clone", "--no-checkout", source["url"], str(output)],
                       check=True, env=git_env)
        subprocess.run(["git", "-C", str(output), "config", "core.autocrlf", "false"], check=True)
        subprocess.run(["git", "-C", str(output), "checkout", "--detach", source["commit"]], check=True)
        revision = subprocess.check_output(["git", "-C", str(output), "rev-parse", "HEAD"], text=True).strip()
        if revision != source["commit"]:
            raise ValueError("public runtime revision mismatch")
    patch = HERE / "runtime-fixes.patch"
    verify_file(patch, source["patch_sha256"])
    verify_file(HERE / "client-requirements.lock", pins()["client_requirements_sha256"])
    subprocess.run(["git", "-C", str(output), "apply", "--check", str(patch)], check=True)
    subprocess.run(["git", "-C", str(output), "apply", str(patch)], check=True)
    shutil.copyfile(HERE / "client-requirements.lock", output / "docker/client/requirements.lock")
    write_json(output / "ADAPTER-SOURCE-RECEIPT.json", {"source": source,
               "patch_sha256": sha256(patch)})
    print(output)


def host(args):
    package = Path(args.package).resolve(strict=True)
    if not (package / "PUBLIC-SOURCES.json").is_file():
        raise ValueError("expected a prepared public data package")
    if not args.gpu.isdecimal():
        raise ValueError("GPU must be a single non-negative host index")
    text = "\n".join([
        "services:", "  simulator:", "    shm_size: 4gb", "    deploy:", "      resources:",
        "        reservations:", "          devices:", "            - driver: nvidia",
        "              device_ids: [" + json.dumps(args.gpu) + "]", "              capabilities: [gpu]",
        "    volumes:", "      - type: bind", "        source: " + json.dumps(str(package)),
        "        target: /data", "        read_only: true", "",
        "networks:", "  default:", "    internal: true", "",
    ])
    output = Path(args.output_file)
    if output.exists():
        raise FileExistsError("host configuration already exists")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8", newline="\n")
    print(output)


def job(args):
    dataset = Path(args.dataset).resolve(strict=True)
    host_config = Path(args.host_config).resolve(strict=True)
    output = Path(args.output_file)
    if output.exists():
        raise FileExistsError("job configuration already exists")
    text = "\n".join([
        "datasets:", "  - path: " + json.dumps(str(dataset)), "agents:", "  - name: oracle",
        "environment:", "  type: docker", "  delete: true", "  extra_docker_compose:",
        "    - " + json.dumps(str(host_config)), "orchestrator:", "  type: local",
        "  n_concurrent_trials: 1", "n_attempts: 1", "",
    ])
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8", newline="\n")
    print(output)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Prepare public Mind2Act sources; no parity or publishing.")
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("fetch", help="fetch public release metadata and optionally selected scene archives")
    p.add_argument("--output-dir", required=True)
    p.add_argument("--hf-endpoint", choices=["https://huggingface.co", "https://hf-mirror.com"], default="https://huggingface.co")
    p.add_argument("--catalog")
    p.add_argument("--archives", action="store_true")
    p.set_defaults(func=fetch)
    p = commands.add_parser("data", help="verify and assemble public assets and the evaluator wheel")
    p.add_argument("--release-dir", required=True)
    p.add_argument("--wheel", required=True)
    p.add_argument("--output-dir", required=True)
    p.add_argument("--catalog")
    p.set_defaults(func=prepare_data)
    p = commands.add_parser("oracles", help="rebuild the fixed rows from the 90 exported tasks, without training media")
    p.add_argument("--dataset", required=True, help="full 90-task directory containing solution files")
    p.add_argument("--output-dir", required=True)
    p.set_defaults(func=lambda args: export_bundle(Path(args.dataset), Path(args.output_dir)))
    p = commands.add_parser("specs", help="materialize pinned runtime version labels while preserving public source specs")
    p.add_argument("--package", required=True)
    p.set_defaults(func=specs)
    p = commands.add_parser("runtime", help="checkout the pinned public HTTP runtime and apply documented fixes")
    p.add_argument("--output-dir", required=True)
    p.add_argument("--source-archive", help="use the hash-pinned LF public git archive when anonymous clone is unavailable")
    p.set_defaults(func=runtime)
    p = commands.add_parser("host", help="write a host-local GPU/data mount file, outside the release package")
    p.add_argument("--package", required=True)
    p.add_argument("--gpu", required=True)
    p.add_argument("--output-file", required=True)
    p.set_defaults(func=host)
    p = commands.add_parser("job", help="write a host-local oracle job with concrete dataset/config paths")
    p.add_argument("--dataset", required=True)
    p.add_argument("--host-config", required=True)
    p.add_argument("--output-file", required=True)
    p.set_defaults(func=job)
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"mind2act-prepare: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

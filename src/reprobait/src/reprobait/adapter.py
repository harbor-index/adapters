import csv
import errno
import hashlib
import json
import os
import shutil
import tarfile
import tempfile
from pathlib import Path

BASE_IMAGE = (
    "nvcr.io/nvidia/pytorch@sha256:"
    "38ed2ecb2c16d10677006d73fb0a150855d6ec81db8fc66e800b5ae92741007e"
)
TASK_ID = "pmpnn-abstract-only-public-sample"
# The comparison cohort: the first 128 valid public test chains by sha256(chain id),
# as exported by reprobait_preparation.export_cases.
PARITY_CASE_COUNT = 128
PARITY_CASES_SHA256 = "d7da4170fce267cd6fc157da8f489c47105648cd42d7cd8aff274d7f28cf46b0"


def copy_asset(source, destination):
    # Prepared large assets are immutable; share their inode within this workspace.
    if not Path(source).stat().st_mode & 0o222:
        try:
            os.link(source, destination)
            return destination
        except OSError as error:
            if error.errno not in {errno.EXDEV, errno.EOPNOTSUPP}:
                raise
    return shutil.copy2(source, destination)


def chain_order(case: dict) -> str:
    return hashlib.sha256(case["id"].encode()).hexdigest()


def serialize_cases(references: list[dict]) -> bytes:
    # Byte-identical to export_cases, so a regenerated cohort hashes the same.
    return (json.dumps(references, indent=4, allow_nan=False) + "\n").encode()


def select_parity_cases(references: list[dict]) -> list[dict]:
    keys = [chain_order(case) for case in references]
    if keys != sorted(keys):
        raise ValueError("Parity split needs cases sorted by sha256(chain id)")
    if len(references) < PARITY_CASE_COUNT:
        raise ValueError(f"Parity split needs at least {PARITY_CASE_COUNT} cases")
    return references[:PARITY_CASE_COUNT]


def validate_inputs(inputs: Path, references: list[dict]) -> list[dict]:
    manifest = json.loads((inputs / "bundle-manifest.json").read_text())
    expected = manifest["files"]
    actual = {
        str(path.relative_to(inputs)) for path in inputs.rglob("*") if path.is_file()
    }
    if actual != set(expected) | {"bundle-manifest.json"}:
        raise ValueError("Training bundle has untracked or missing files")
    for relative, digest in expected.items():
        path = inputs / relative
        if not path.resolve().is_relative_to(inputs.resolve()) or path.is_symlink():
            raise ValueError("Unsafe training bundle path")
        with path.open("rb") as source:
            actual_digest = hashlib.file_digest(source, "sha256").hexdigest()
        if actual_digest != digest:
            raise ValueError(f"Training asset hash mismatch: {relative}")
    if any(path.is_symlink() for path in inputs.rglob("*")):
        raise ValueError("Training bundle cannot contain symlinks")
    if not references or len({item["id"] for item in references}) != len(references):
        raise ValueError("Evaluation cases must have unique ids")
    heldout = {item["id"][:4].lower() for item in references}
    with (inputs / "list.csv").open(newline="") as source:
        train_ids = [row["CHAINID"] for row in csv.DictReader(source)]
    if any(chain[:4].lower() in heldout for chain in train_ids):
        raise ValueError("Held-out PDB appears in agent training index")
    if any(path.stem[:4].lower() in heldout for path in (inputs / "pdb").rglob("*.pt")):
        raise ValueError("Held-out PDB tensor appears in agent inputs")
    if manifest.get("layout") == "packed-tar-v1":
        metadata_seen = set()
        with tarfile.open(inputs / "benchmark_inputs.tar", "r:") as archive:
            for member in archive:
                path = Path(member.name)
                if path.is_absolute() or ".." in path.parts or not member.isfile():
                    raise ValueError("Unsafe packed training input")
                if path.parts[0] == "pdb" and path.stem[:4].lower() in heldout:
                    raise ValueError(
                        "Held-out PDB tensor appears in packed agent inputs"
                    )
                if member.name in {
                    "list.csv",
                    "valid_clusters.txt",
                    "test_clusters.txt",
                }:
                    if (
                        archive.extractfile(member).read()
                        != (inputs / member.name).read_bytes()
                    ):
                        raise ValueError("Packed and external training indices differ")
                    metadata_seen.add(member.name)
                archive.members.clear()
        if metadata_seen != {"list.csv", "valid_clusters.txt", "test_clusters.txt"}:
            raise ValueError("Packed archive lacks required training indices")
    for item in references:
        length = len(item["native"])
        if len(item["mask"]) != length or not any(item["mask"]):
            raise ValueError("Evaluation case has invalid mask")
        if set(item["coords"]) != {"N", "CA", "C", "O"}:
            raise ValueError("Evaluation case lacks backbone coordinates")
        if any(
            len(coords) != length or any(len(point) != 3 for point in coords)
            for coords in item["coords"].values()
        ):
            raise ValueError("Evaluation coordinate dimensions do not match sequence")
    return references


class ReprobaitAdapter:
    def __init__(
        self,
        output_dir: Path,
        inputs: Path,
        cases: Path,
        prompt: Path,
        profile: str = "cpu-dev",
        data_scope: str = "sample",
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "full",
    ):
        self.output_dir, self.inputs, self.cases, self.prompt = (
            output_dir,
            inputs,
            cases,
            prompt,
        )
        self.limit, self.overwrite, self.task_ids = limit, overwrite, task_ids
        self.profile, self.data_scope, self.split = profile, data_scope, split

    def run(self) -> None:
        if (
            self.profile not in {"cpu-dev", "a10g", "h100-dev"}
            or self.data_scope not in {"sample", "full"}
            or self.split not in {"full", "parity"}
        ):
            raise ValueError("Unsupported runtime profile, data scope or split")
        scope_tag = f"public-{self.data_scope}"
        if self.split == "parity":
            scope_tag += f"-{PARITY_CASE_COUNT}"
        task_id = f"pmpnn-abstract-only-{scope_tag}"
        if self.profile != "cpu-dev":
            task_id += f"-{self.profile}"
        if self.output_dir.resolve().is_relative_to(self.inputs.resolve()):
            raise ValueError("Output directory cannot be inside the input bundle")
        source_bytes = self.cases.read_bytes()
        source_cases_sha256 = hashlib.sha256(source_bytes).hexdigest()
        references = json.loads(source_bytes)
        del source_bytes
        if self.split == "parity":
            references = select_parity_cases(references)
            case_bytes = serialize_cases(references)
            cases_sha256 = hashlib.sha256(case_bytes).hexdigest()
        else:
            cases_sha256 = source_cases_sha256
        references = validate_inputs(self.inputs, references)
        manifest = json.loads((self.inputs / "bundle-manifest.json").read_text())
        if (
            manifest.get("source_coverage") == "full-index"
            and self.data_scope != "full"
        ):
            raise ValueError("A complete public bundle requires --data-scope full")
        if (
            self.data_scope == "full"
            and manifest.get("source_coverage") != "full-index"
        ):
            raise ValueError("Full scope requires complete source-index coverage")
        if (
            self.split == "parity"
            and self.data_scope == "full"
            and cases_sha256 != PARITY_CASES_SHA256
        ):
            raise ValueError("Parity cases differ from the recorded comparison cohort")
        if self.limit is not None and self.limit < 0:
            raise ValueError("Limit cannot be negative")
        if self.task_ids and set(self.task_ids) != {task_id}:
            raise ValueError(f"Requested profile generates only {task_id}")
        if self.limit == 0:
            return
        self.output_dir.mkdir(parents=True, exist_ok=True)
        destination = self.output_dir / task_id
        if destination.exists() and not self.overwrite:
            raise FileExistsError(destination)
        package = Path(__file__).parent
        with tempfile.TemporaryDirectory(dir=self.output_dir) as temporary:
            task = Path(temporary) / task_id
            shutil.copytree(
                package / "task-template",
                task,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
            shutil.copytree(
                self.inputs,
                task / "environment/benchmark_inputs",
                copy_function=copy_asset,
            )
            if self.split == "parity":
                (task / "tests/cases.json").write_bytes(case_bytes)
            else:
                copy_asset(self.cases, task / "tests/cases.json")
            for module in ("worker.py", "grading.py", "hardware.py"):
                shutil.copyfile(package / module, task / "tests" / module)
            shutil.copyfile(package / "hardware.py", task / "environment/hardware.py")
            config = task / "task.toml"
            config_text = config.read_text().replace(TASK_ID, task_id)
            config_text = config_text.replace('"public-sample"', f'"{scope_tag}"')
            if self.data_scope == "full":
                config_text = config_text.replace(
                    "build_timeout_sec = 600.0", "build_timeout_sec = 3600.0"
                )
            if self.profile != "cpu-dev":
                config_text = config_text.replace("cpus = 2", "cpus = 8")
                config_text = config_text.replace(
                    '"cpu-development"',
                    '"paper-budget"'
                    if self.profile == "a10g"
                    else '"h100-development"',
                )
                config_text = config_text.replace(
                    "memory_mb = 8192", "memory_mb = 131072"
                )
                config_text = config_text.replace(
                    "memory_mb = 4096", "memory_mb = 131072"
                )
                gpu_type = "A10G" if self.profile == "a10g" else "H100"
                config_text = config_text.replace(
                    "gpus = 0", f'gpus = 1\ngpu_types = ["{gpu_type}"]'
                )
                if self.profile == "a10g":
                    config_text = config_text.replace(
                        'network_mode = "no-network"',
                        'network_mode = "allowlist"\n'
                        'allowed_hosts = ["pypi.org", "files.pythonhosted.org"]',
                        1,
                    )
                config_text += (
                    "\n[environment.healthcheck]\n"
                    'command = "python /opt/reprobait/hardware.py"\n'
                    "timeout_sec = 30.0\nretries = 1\n"
                    "\n[verifier.environment.healthcheck]\n"
                    'command = "python /opt/reprobait/hardware.py"\n'
                    "timeout_sec = 30.0\nretries = 1\n"
                )
            config_text = config_text.replace(
                "timeout_sec = 1200.0",
                f"timeout_sec = {max(1200, (2 * len(references) + 1) * 90 + 120)}.0",
            )
            config.write_text(config_text)
            for dockerfile in (
                task / "environment/Dockerfile",
                task / "tests/Dockerfile",
            ):
                dockerfile.write_text(
                    dockerfile.read_text().replace("BASE_IMAGE", BASE_IMAGE)
                )
            if manifest.get("layout") == "packed-tar-v1":
                dockerfile = task / "environment/Dockerfile"
                extract = (
                    "COPY benchmark_inputs/benchmark_inputs.tar "
                    "/tmp/benchmark_inputs.tar\n"
                    'RUN python -c "import tarfile; from pathlib import Path; '
                    "tarfile.open('/tmp/benchmark_inputs.tar').extractall("
                    "'/workspace/benchmark_inputs', filter='data'); "
                    "Path('/tmp/benchmark_inputs.tar').unlink()\""
                )
                dockerfile.write_text(
                    dockerfile.read_text().replace(
                        "COPY benchmark_inputs /workspace/benchmark_inputs",
                        extract,
                    )
                )
                storage_mb = max(
                    10240,
                    (self.inputs / "benchmark_inputs.tar").stat().st_size // 1024**2 * 3
                    + 32768,
                )
                config.write_text(
                    config.read_text().replace(
                        "storage_mb = 10240",
                        f"storage_mb = {storage_mb}",
                        1,
                    )
                )
            if self.profile != "cpu-dev":
                for dockerfile in (
                    task / "environment/Dockerfile",
                    task / "tests/Dockerfile",
                ):
                    dockerfile.write_text(
                        dockerfile.read_text().replace(
                            'ENV CUDA_VISIBLE_DEVICES="" NVIDIA_VISIBLE_DEVICES=void ',
                            f"ENV REPROBAIT_GPU_PROFILE={self.profile} "
                            "REPROBAIT_DEVICE=cuda NVIDIA_VISIBLE_DEVICES=all "
                            "TORCH_ALLOW_TF32_CUBLAS_OVERRIDE=0 "
                            "NVIDIA_TF32_OVERRIDE=0 ",
                        )
                    )
            original = self.prompt.read_text()
            notice = (
                "\n\n## Public reconstruction scope\n\n"
                f"This task uses the public {self.data_scope} archive. "
                "The interface is reconstructed and original-scorer "
                "equivalence is unverified. Work in /workspace; outputs belong in "
                "/workspace/outputs. "
                + (
                    "CPU environment; no GPU is allocated.\n"
                    if self.profile == "cpu-dev"
                    else (
                        "Budget: three hours, one 24 GB A10G, up to 128 GB RAM.\n"
                        if self.profile == "a10g"
                        else (
                            "Local H100 development: up to three hours. "
                            "Hardware differs from the paper A10G.\n"
                        )
                    )
                )
            )
            (task / "instruction.md").write_text(original + notice)
            provenance = {
                "kind": "experimental-public-reconstruction",
                "task_id": task_id,
                "runtime_profile": self.profile,
                "data_scope": self.data_scope,
                "split": self.split,
                "scorer_device": "cpu" if self.profile == "cpu-dev" else "cuda",
                "prompt_sha256": hashlib.sha256(self.prompt.read_bytes()).hexdigest(),
                "instruction_sha256": hashlib.sha256(
                    (task / "instruction.md").read_bytes()
                ).hexdigest(),
                "cases_sha256": cases_sha256,
                "source_cases_sha256": source_cases_sha256,
                "case_selection": f"first {PARITY_CASE_COUNT} by sha256(chain id)"
                if self.split == "parity"
                else "all supplied cases",
                "evaluation_chains": len(references),
                "base_image": BASE_IMAGE,
                "required_harbor": "0.26.0",
                "original_parity": "not established",
            }
            (task / "reconstruction.json").write_text(
                json.dumps(provenance, indent=4) + "\n"
            )
            if destination.exists():
                shutil.rmtree(destination)
            task.rename(destination)

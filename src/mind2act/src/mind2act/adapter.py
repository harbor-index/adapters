"""Generate portable task folders; host mounts stay in a separate host configuration."""

import json
import math
import re
import shutil
import tempfile
from pathlib import Path

from .common import (
    HERE,
    contained,
    evaluator_inventory,
    pins,
    public_mount_modes,
    read_json,
    sha256,
    verify_file,
    write_json,
)
from .specs import checked_runtime_spec

MARKER = ".mind2act-generated.json"
CLIENT_IMAGE = "m2a-client:e259d15-v107-harbor-r3"
SIMULATOR_IMAGE = "m2a-sim:isaac51-v107-harbor-r3"


def ownership(entry):
    return {"task": task_name(entry), "adapter_version": "0.1.0"}


def task_name(entry):
    value = "-".join((entry["task"], entry["difficulty"], entry["instance_id"]))
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    if not slug:
        raise ValueError("empty task identifier")
    return "mind2act/" + slug


def validate_rows(path, expected_rows):
    rows = read_json(path)
    if not isinstance(rows, list) or len(rows) != expected_rows or not rows:
        raise ValueError("oracle action count mismatch")
    if len(rows) > 8192:
        raise ValueError(
            "oracle replay endpoint supports at most 8192 rows; do not silently truncate"
        )
    for row in rows:
        if not isinstance(row, list) or len(row) != 14:
            raise ValueError("oracle requires 14D native-normalized action rows")
        if any(type(v) not in (int, float) or not math.isfinite(v) for v in row):
            raise ValueError("oracle rows contain non-finite/non-numeric values")
        if any(
            not (0 <= v <= 1)
            if i in (6, 13)
            else not (-2 * math.pi <= v <= 2 * math.pi)
            for i, v in enumerate(row)
        ):
            raise ValueError("oracle action exceeds the unchanged public robot bounds")
    if len(json.dumps({"rows": rows}, allow_nan=False).encode()) > 2 * 1024 * 1024:
        raise ValueError("oracle request exceeds the unchanged public HTTP body limit")


class Mind2actAdapter:
    """Keep the public HTTP task protocol and scoring; add deterministic packaging."""

    def __init__(
        self,
        output_dir,
        package,
        oracle_dir,
        *,
        limit=None,
        overwrite=False,
        task_ids=None,
        catalog=None,
        client_image=CLIENT_IMAGE,
        simulator_image=SIMULATOR_IMAGE,
        agent_timeout_s=1800,
    ):
        if Path(output_dir).is_symlink():
            raise ValueError("refusing a symlink output directory")
        self.output_dir = Path(output_dir).resolve()
        self.package = Path(package).resolve(strict=True)
        self.oracle_dir = Path(oracle_dir).resolve(strict=True)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = set(task_ids or [])
        self.catalog = read_json(catalog or HERE / "catalog.json")
        self.manifest_digest = None if catalog else pins()["oracles"]["manifest_sha256"]
        self.client_image = client_image
        self.simulator_image = simulator_image
        self.agent_timeout_s = agent_timeout_s
        for image in (client_image, simulator_image):
            if (
                not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/:@-]*", image)
                or not re.search(
                    r"(?:@sha256:[a-f0-9]{64}|:[a-zA-Z0-9_][a-zA-Z0-9_.-]*)$", image
                )
                or image.endswith(":latest")
                or ("@" in image and not re.search(r"@sha256:[a-f0-9]{64}$", image))
            ):
                raise ValueError("use an explicit image version or digest, not latest")
        if not math.isfinite(agent_timeout_s) or agent_timeout_s <= 0:
            raise ValueError("agent timeout must be positive and finite")
        if limit is not None and limit <= 0:
            raise ValueError("limit must be positive")

    def _inputs(self):
        receipt = read_json(self.package / "PUBLIC-SOURCES.json")
        if receipt.get("wheel_sha256") != pins()["evaluator"]["sha256"]:
            raise ValueError(
                "data package does not contain the pinned public evaluator"
            )
        expected_files = evaluator_inventory()
        if receipt["evaluator_files"] != expected_files:
            raise ValueError("evaluator inventory differs from the pinned public wheel")
        for relative, expected in expected_files.items():
            verify_file(contained(self.package, relative), expected)
        index = read_json(self.package / "INSTANCE-MAP.json")
        manifest = contained(self.oracle_dir, "manifest.json")
        if self.manifest_digest:
            verify_file(manifest, self.manifest_digest)
        oracle = read_json(manifest)
        if oracle.get("action_encoding") != "native-normalized-14d-30hz":
            raise ValueError(
                "oracle bundle must explicitly identify the native action encoding"
            )
        order = [
            *[f"left_arm_{i}" for i in range(6)],
            "left_gripper",
            *[f"right_arm_{i}" for i in range(6)],
            "right_gripper",
        ]
        if oracle.get("column_order") != order:
            raise ValueError(
                "oracle column order must be left6, left gripper, right6, right gripper"
            )
        if oracle.get("evaluator_sha256") != receipt["wheel_sha256"]:
            raise ValueError("oracle/evaluator version mismatch")
        oracles = {row["cell"]: row for row in oracle["entries"]}
        if len(oracles) != len(oracle["entries"]):
            raise ValueError("duplicate oracle cells")
        entries = sorted(
            self.catalog["entries"], key=lambda x: (x["task"], x["difficulty"])
        )
        names = [task_name(e) for e in entries]
        if len(set(names)) != len(names):
            raise ValueError("task names collide")
        known = {e["cell"] for e in entries} | set(names)
        if self.task_ids - known:
            raise ValueError(
                "unknown task IDs: " + ", ".join(sorted(self.task_ids - known))
            )
        if self.task_ids:
            entries = [
                e
                for e in entries
                if e["cell"] in self.task_ids or task_name(e) in self.task_ids
            ]
        if self.limit:
            entries = entries[: self.limit]
        if not entries:
            raise ValueError("no tasks selected")
        plans = []
        for entry in entries:
            if any(
                not re.fullmatch(r"[A-Za-z0-9_.-]+", entry[k])
                for k in ("task", "difficulty", "instance_id")
            ):
                raise ValueError("unsafe task identifier")
            matches = [
                r
                for r in index
                if r.get("task") == entry["task"]
                and r.get("difficulty") == entry["difficulty"]
                and r.get("instance_id") == entry["instance_id"]
                and r.get("split") == "train"
            ]
            if len(matches) != 1:
                raise ValueError(
                    f"expected one public train layout for {entry['cell']}"
                )
            record = matches[0]
            for field in ("spec", "asset_root"):
                if not re.fullmatch(r"[A-Za-z0-9_.+/-]+", record[field]):
                    raise ValueError("unsafe scene path in Compose input")
            layout = contained(self.package, record["spec"])
            verify_file(layout, entry["spec_sha256"])
            layout, runtime_relative, runtime_sha = checked_runtime_spec(
                self.package, record
            )
            if runtime_sha != entry.get("runtime_spec_sha256", entry["spec_sha256"]):
                raise ValueError("runtime spec differs from the pinned catalog")
            record = dict(
                record, runtime_spec=runtime_relative, runtime_spec_sha256=runtime_sha
            )
            spec = read_json(layout)
            if (spec["task_id"], spec["difficulty"], spec["instance_id"]) != (
                entry["task"],
                entry["difficulty"],
                entry["instance_id"],
            ):
                raise ValueError("layout identity mismatch")
            asset_root = contained(self.package, record["asset_root"])
            for relative in spec["assets"].values():
                if not contained(asset_root, relative).exists():
                    raise ValueError("missing public scene asset")
            action = oracles.get(entry["cell"])
            if action is None or action["instance_id"] != entry["instance_id"]:
                raise ValueError(f"missing matching oracle for {entry['cell']}")
            if action["spec_sha256"] != runtime_sha:
                raise ValueError("oracle scene hash mismatch")
            if (
                action.get("source_spec_sha256", action["spec_sha256"])
                != entry["spec_sha256"]
            ):
                raise ValueError("oracle public source scene hash mismatch")
            rows = contained(self.oracle_dir, action["rows_path"])
            verify_file(rows, action["rows_sha256"])
            validate_rows(rows, action["rows"])
            plans.append((entry, record, spec, action, rows))
        return plans

    def run(self):
        plans = self._inputs()
        if not self.output_dir.exists():
            self.output_dir.mkdir(parents=True)
            self.output_dir.chmod(0o755)
        for entry, *_ in plans:
            target = self.output_dir / task_name(entry).split("/")[1]
            if target.is_symlink():
                raise ValueError("refusing to overwrite a symlink task directory")
            if target.exists():
                if not self.overwrite:
                    raise FileExistsError(
                        f"task already exists: {target.name}; use --overwrite"
                    )
                if (
                    (target / MARKER).is_symlink()
                    or not (target / MARKER).is_file()
                    or read_json(target / MARKER) != ownership(entry)
                ):
                    raise ValueError(
                        "refusing to overwrite a directory not generated by this adapter"
                    )
        outputs = []
        for entry, record, spec, action, rows in plans:
            target = self.output_dir / task_name(entry).split("/")[1]
            temporary = Path(
                tempfile.mkdtemp(prefix=".mind2act-stage-", dir=self.output_dir)
            )
            try:
                instruction = str(spec.get("config", {}).get("instruction", "")).strip()
                if not instruction:
                    instruction = "Read the live official task instruction from GET /spec before acting."
                values = {
                    "NAME": task_name(entry),
                    "TASK_ID": entry["task"],
                    "INSTANCE_ID": entry["instance_id"],
                    "DIFFICULTY": entry["difficulty"],
                    "INSTRUCTION": instruction,
                    "LAYOUT": "/data/" + record["runtime_spec"],
                    "ASSET_ROOT": "/data/" + record["asset_root"],
                    "CLIENT_IMAGE": self.client_image,
                    "SIMULATOR_IMAGE": self.simulator_image,
                    "AGENT_TIMEOUT_S": self.agent_timeout_s,
                }
                for source in (HERE / "task-template").rglob("*"):
                    if not source.is_file() or "__pycache__" in source.parts:
                        continue
                    text = source.read_text(encoding="utf-8")
                    for key, value in values.items():
                        text = text.replace("{{" + key + "}}", str(value))
                    if re.search(r"\{\{[A-Z_]+\}\}", text):
                        raise ValueError("unresolved task template field")
                    dest = temporary / source.relative_to(HERE / "task-template")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_text(text, encoding="utf-8", newline="\n")
                shutil.copyfile(rows, temporary / "solution/rows.json")
                write_json(
                    temporary / "solution/provenance.json",
                    {
                        "cell": entry["cell"],
                        "instance_id": entry["instance_id"],
                        "spec_sha256": record["runtime_spec_sha256"],
                        "source_spec_sha256": entry["spec_sha256"],
                        "rows_sha256": action["rows_sha256"],
                        "trajectory_kind": action["trajectory_kind"],
                        "generation_uses_privileged_measurements": action.get(
                            "generation_uses_privileged_measurements", False
                        ),
                        "replay_uses_privileged_measurements": False,
                        "upstream": entry["public_source"],
                    },
                )
                write_json(temporary / MARKER, ownership(entry))
                public_mount_modes(temporary, scripts=True)
                if target.exists():
                    backup = temporary.with_name(temporary.name + "-previous")
                    target.rename(backup)
                    try:
                        temporary.rename(target)
                    except BaseException:
                        backup.rename(target)
                        raise
                    shutil.rmtree(backup)
                else:
                    temporary.rename(target)
            finally:
                if temporary.exists():
                    shutil.rmtree(temporary)
            outputs.append(
                {
                    "name": task_name(entry),
                    "cell": entry["cell"],
                    "path": target.name,
                    "rows_sha256": sha256(target / "solution/rows.json"),
                }
            )
        return outputs

"""Convert complete OpticsLab topics from the authors' fixed Lite200 split."""

import hashlib
import io
import json
import shutil
import tarfile
import tempfile
import tomllib
from pathlib import Path
from urllib.request import urlopen

REVISION = "ef94a411ea5a34fe22cf9639aee6c8acdbd64bc8"
SHA256 = "55a0c9c891626bd3af6ee239c259f13740a5b9d906e2b958bbd57c4b630dc513"
URL = f"https://codeload.github.com/qhjqhj00/OpticsLab/tar.gz/{REVISION}"
ROOT = f"OpticsLab-{REVISION}"
ASSETS = f"{ROOT}/opticslab/assets"
PACKAGE = Path(__file__).resolve().parent
TOPICS = {"T7": 4, "T8": 4, "T10": 16, "T19": 16}


def load_source(archive: Path | None) -> bytes:
    if archive is None:
        with urlopen(URL, timeout=120) as response:
            data = response.read()
    else:
        data = archive.read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError(
            f"OpticsLab archive does not match the pinned digest for {REVISION}"
        )
    return data


def slug(task_id: str) -> str:
    return task_id.lower().replace("_", "-")


def select_tasks(manifest, split, task_ids, limit):
    # Keep all instances of each supported topic. For paired parity sampling
    # take every fourth instance in the published order within each topic.
    selected = {}
    for prefix, count in TOPICS.items():
        group = [t for t in manifest["tasks"] if t["prefix"] == prefix]
        if len(group) != count:
            raise ValueError(f"Unexpected Lite200 size for {prefix}")
        # The upstream ID encodes the simulator seed. Use a stable ordinal
        # in task names and mount paths, assigned before any subsetting.
        for index, task in enumerate(group):
            if split == "parity" and index % 4:
                continue
            selected[f"{prefix.lower()}-{index + 1:02d}"] = task
    if task_ids:
        # Accept both Harbor names and upstream IDs for paired runs.
        aliases = {slug(t["task_id"]): name for name, t in selected.items()}
        requested = {aliases.get(slug(t), slug(t)) for t in task_ids}
        if unknown := requested - selected.keys():
            raise ValueError(f"Unknown task IDs for {split}: {sorted(unknown)}")
        selected = {k: v for k, v in selected.items() if k in requested}
    if limit is not None and limit < 1:
        raise ValueError("--limit must be positive")
    return list(selected.items())[:limit]


def read_member(source, path):
    with source.extractfile(path) as member:
        return member.read()


def write_expert(source, task, directory):
    # Only ship the modules the expert imports. No manifests, answer tables,
    # run records or task-specific data go into the oracle.
    topic = task["prefix"].lower()
    modules = ["v3_physics"]
    local = [f"expert_{topic}", f"env_{topic}"]
    if topic in ("t7", "t8"):
        modules += [
            "score",
            "router",
            "labenv",
            "materials",
            "instruments",
            "inventory",
            "simchain",
        ]
        local.append(f"verify_{topic}")
        for name in ("layout", "disp"):
            path = Path(f"vendor/physics/layout/{name}.py")
            (directory / path).parent.mkdir(parents=True, exist_ok=True)
            (directory / path).write_bytes(read_member(source, f"{ASSETS}/{path}"))
    elif topic == "t10":
        modules.append("materials")
        # Public birefringence data needed by the expert's Sellmeier model.
        (directory / "data/ri").mkdir(parents=True)
        for axis in ("o", "e"):
            path = f"data/ri/main_BaB2O4_nk_Tamosauskas-{axis}.yml"
            (directory / path).write_bytes(read_member(source, f"{ASSETS}/{path}"))
    elif topic == "t19":
        local.append("zscan_tools")
    modules.extend(f"{task['subdir']}/{mod}" for mod in local)
    for name in modules:
        path = Path(f"bench/{name}.py")
        (directory / path).parent.mkdir(parents=True, exist_ok=True)
        (directory / path).write_bytes(read_member(source, f"{ASSETS}/{path}"))
    (directory / "LICENSE").write_bytes(read_member(source, f"{ROOT}/LICENSE"))
    shutil.copyfile(PACKAGE / "solvers" / f"{topic}.py", directory / "protocol.py")


class OpticsLabAdapter:
    def __init__(
        self,
        output_dir: Path,
        *,
        overwrite=False,
        limit=None,
        task_ids=None,
        split="test",
        archive=None,
        wheel_dir=None,
    ):
        self.output_dir = output_dir
        self.overwrite = overwrite
        self.limit = limit
        self.task_ids = task_ids
        self.split = split
        self.archive = archive
        self.wheel_dir = wheel_dir

    def run(self):
        data = load_source(self.archive)
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as source:
            manifest = json.loads(
                read_member(source, f"{ASSETS}/bench/eval1000/manifest_lite200.json")
            )
            tasks = select_tasks(manifest, self.split, self.task_ids, self.limit)
            self.output_dir.mkdir(parents=True, exist_ok=True)
            # Never mix seed-bearing pre-migration tasks into a new dataset.
            for task in manifest["tasks"]:
                old = self.output_dir / slug(task["task_id"])
                if task["prefix"] in TOPICS and (old / "task.toml").exists():
                    raise ValueError(
                        f"Legacy task {old} found. Use a fresh output directory."
                    )
            for name, task in tasks:
                target = self.output_dir / name
                if target.is_symlink():
                    raise ValueError(f"Refusing to write through {target}")
                if target.exists():
                    if not self.overwrite:
                        print(f"Skipping existing {target}")
                        continue
                    config = tomllib.loads((target / "task.toml").read_text())
                    if config["task"]["name"] != f"opticslab/{name}":
                        raise ValueError(f"Refusing to overwrite unrelated {target}")
                with tempfile.TemporaryDirectory(dir=self.output_dir) as tmp:
                    stage = Path(tmp) / name
                    self._generate(stage, task, source, data)
                    if target.exists():
                        shutil.rmtree(target)
                    stage.rename(target)
                print(f"Generated {name}")

    def _generate(self, dest, task, source, data):
        shutil.copytree(
            PACKAGE / "task-template",
            dest,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        values = {
            "TASK_NAME": dest.name,
            "TASK_ID": task["task_id"],
            "DIFFICULTY": task["difficulty"],
            "SUBDIR": task["subdir"],
            "REVISION": REVISION,
        }
        for rel in (
            "task.toml",
            "environment/docker-compose.yaml",
            "tests/verify.py",
            "solution/solve.py",
        ):
            path = dest / rel
            content = path.read_text()
            for key, value in values.items():
                content = content.replace(f"@{key}@", value)
            path.write_text(content)
        env = dest / "environment"
        (env / "upstream.tar.gz").write_bytes(data)
        wheels = env / "wheels"
        wheels.mkdir()
        (wheels / ".keep").touch()
        if self.wheel_dir is not None:
            for package in ("numpy", "scipy"):
                files = sorted(self.wheel_dir.glob(f"{package}-*.whl"))
                if not files:
                    raise ValueError(f"No {package} wheels in {self.wheel_dir}")
                for wheel in files:
                    shutil.copyfile(wheel, wheels / wheel.name)
        write_expert(source, task, dest / "solution")

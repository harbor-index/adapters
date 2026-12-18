"""Generate Harbor tasks from NL2Repo-Bench."""

from __future__ import annotations

import gzip
import io
import json
import logging
import re
import shlex
import shutil
import ssl
import tarfile
import urllib.request
from pathlib import Path, PurePosixPath

import certifi

logger = logging.getLogger(__name__)

UPSTREAM_REPO = "multimodal-art-projection/NL2RepoBench"
UPSTREAM_COMMIT = "781a1da1ee41fb8edb0bed22f586d69111610edf"
IMAGE_REPO_PREFIX = "multimodal-art-projection/nl2repobench"
IMAGE_TAG = "1.0"
# Upstream's OpenHands agent runs in runtime:0.56-nikolaik, which is this base.
AGENT_IMAGE = "nikolaik/python-nodejs:python3.12-nodejs22"
# Skip base-image layers. The eval payload (tests, packaging, gold source)
# lives in the small COPY layers added on top of python:3.11.
MAX_REPLAY_LAYER_BYTES = 2_000_000

# Upstream's fixed OpenHands task. start.md is a file in /workspace, not inlined.
UPSTREAM_INSTRUCTION = (
    "According to the start.md in the workspace, implement the entire project "
    "as per the requirements specified in the document, ensuring that the final "
    "product can be directly run in the current directory. The running "
    "requirements should comply with the <API Usage Guide> section of the "
    "document. Please complete this task step by step.\n"
)

_SKIP_DIR_NAMES = {".git", "venv", ".venv"}
_MAX_ARCHIVE_BYTES = 10_000_000

# The published image's /workspace already contains the reference package.
# Gap-fill then gives a nop agent the oracle. Those tasks are not adapted.
WORKSPACE_REFERENCE_TASKS = {
    "databases",
    "voluptuous",
}

# Not generated. Either the eval image has no reference repository, or that
# repository's own tests do not pass (live services, or an unpinned dependency
# that has since removed an API the tests call), or /workspace contains the
# reference package.
EXCLUDED_TASKS = {
    "autorccar",
    "boto",
    "coverage-shield",
    "decouple",
    "flasky",
    "freezegun",
    "ftfy",
    "gitingest",
    "google-images-download",
    "graphneuralnetwork",
    "icecream",
    "markdownify",
    "mechanicalsoup",
    "more-itertools",
    "mootdx",
    "pandarallel",
    "pyautogui",
    "python-fsutil",
    "pytz",
    "pylama",
    "pytestify",
    "python-pytest-cases",
    "pytorch-grad-cam",
    "sklearn",
    "structlog",
    "synthetic",
    "tablib",
    "tinydb",
    "tqdm",
    "typing-extensions",
    "unittest-parametrize",
    "xlrd",
    "ydata-profiling",
} | WORKSPACE_REFERENCE_TASKS

# Top-level directories that are test trees, not the library under test.
_NOT_REFERENCE_PACKAGES = {"docs", "doc", "test", "testing", "tests"}


def parity_task_ids(names: list[str]) -> list[str]:
    """Evenly spaced 10% sample. Stable for a fixed upstream name list."""
    ordered = sorted(names)
    count = max(1, round(len(ordered) * 0.10))
    if count >= len(ordered):
        return ordered
    step = (len(ordered) - 1) / (count - 1)
    chosen: list[str] = []
    seen: set[int] = set()
    for i in range(count):
        index = round(i * step)
        if index in seen:
            continue
        seen.add(index)
        chosen.append(ordered[index])
    return chosen


def _file_is_null_padding(path: Path) -> bool:
    data = path.read_bytes()
    return bool(data) and data.count(0) == len(data)


def _borrow_missing_tests(hidden: Path, gold: Path, test_files: list[str]) -> None:
    """Copy reference tests into the hidden tree when the image workspace lacks them.

    Some eval images keep the suite only inside the reference repo. The grader
    deletes that path and restores tests/hidden, so the suite has to be there.
    All-null files are a bad layer extract and are never copied over a real file.
    """
    for relative in test_files:
        src = gold / relative
        dest = hidden / relative
        if not src.exists() or dest.exists():
            continue
        if src.is_dir():
            def _ignore(directory: str, names: list[str]) -> set[str]:
                skipped = set()
                for name in names:
                    candidate = Path(directory) / name
                    if candidate.is_file() and _file_is_null_padding(candidate):
                        skipped.add(name)
                return skipped

            shutil.copytree(src, dest, ignore=_ignore)
        elif src.is_file() and not _file_is_null_padding(src):
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)


def _norm_dist(name: str) -> str:
    return name.strip().lower().replace("-", "_")


def _safe_dist_name(name: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9._-]+", name))


def _add_dist_name(names: list[str], name: str) -> None:
    cleaned = name.strip().strip("\"'")
    if not _safe_dist_name(cleaned) or cleaned in names:
        return
    names.append(cleaned)
    aliased = cleaned.replace("-", "_")
    if aliased not in names:
        names.append(aliased)


def package_names(gold: Path) -> list[str]:
    """Distribution and import names for the reference tree."""
    names: list[str] = []
    pyproject = gold / "pyproject.toml"
    if pyproject.is_file():
        match = re.search(
            r"(?m)^name\s*=\s*[\"']([^\"']+)[\"']",
            pyproject.read_text(encoding="utf-8", errors="replace"),
        )
        if match:
            _add_dist_name(names, match.group(1))
    setup_cfg = gold / "setup.cfg"
    if setup_cfg.is_file():
        match = re.search(
            r"(?m)^name\s*=\s*(\S+)",
            setup_cfg.read_text(encoding="utf-8", errors="replace"),
        )
        if match:
            _add_dist_name(names, match.group(1))
    setup_py = gold / "setup.py"
    if setup_py.is_file():
        match = re.search(
            r"name\s*=\s*[\"']([^\"']+)[\"']",
            setup_py.read_text(encoding="utf-8", errors="replace"),
        )
        if match:
            _add_dist_name(names, match.group(1))
    roots = [gold]
    src = gold / "src"
    if src.is_dir():
        roots.append(src)
    for root in roots:
        for child in root.iterdir():
            if child.is_dir() and (child / "__init__.py").is_file():
                _add_dist_name(names, child.name)
    return names


def _pip_install_positionals(created: str) -> list[str]:
    match = re.search(r"\bpip3?\s+install\s+(.+)", created)
    if match is None:
        return []
    tail = match.group(1).split("#", 1)[0].strip()
    try:
        args = shlex.split(tail)
    except ValueError:
        args = tail.split()
    if "-e" in args or "--editable" in args:
        return []
    value_opts = {
        "-r",
        "--requirement",
        "-c",
        "--constraint",
        "-t",
        "--target",
        "-i",
        "--index-url",
        "--extra-index-url",
    }
    positional: list[str] = []
    skip_next = False
    for arg in args:
        if skip_next:
            skip_next = False
            continue
        if arg in value_opts:
            skip_next = True
            continue
        if arg.startswith("-"):
            continue
        positional.append(arg.split("[", 1)[0])
    return positional


def _is_reference_install(created: str, gold_prefixes: list[str]) -> bool:
    """True when a non-editable pip install targets the reference tree."""
    roots = {f"/{prefix}" for prefix in gold_prefixes} | {"/workspace"}
    for spec in _pip_install_positionals(created):
        if spec in {".", "./"}:
            return True
        for root in roots:
            if spec == root or spec.startswith(root + "/"):
                return True
    return False


def reference_install_leaks(history: list[str], gold_prefixes: list[str]) -> bool:
    """A non-editable install of the reference that no later pip uninstall removes."""
    last_install = -1
    last_uninstall = -1
    for index, created in enumerate(history):
        if _is_reference_install(created, gold_prefixes):
            last_install = index
        if re.search(r"\bpip3?\s+uninstall\b", created):
            last_uninstall = index
    return last_install > last_uninstall


def gold_prefixes_from_history(history: list[str]) -> list[str]:
    workdir = "/"
    prefixes: list[str] = []
    for created in history:
        match = re.search(r"WORKDIR\s+(\S+)", created)
        if match:
            workdir = match.group(1)
        kind, prefix = _classify_copy(created, workdir)
        if kind == "gold" and prefix and prefix not in prefixes:
            prefixes.append(prefix)
    return prefixes


def site_package_tops(member_names: list[str]) -> set[str]:
    """Top-level names installed under site-packages in a layer."""
    found: set[str] = set()
    marker = "site-packages/"
    for name in member_names:
        index = name.find(marker)
        if index < 0:
            continue
        rest = name[index + len(marker) :].lstrip("./").strip("/")
        if not rest:
            continue
        top = rest.split("/", 1)[0]
        if top.endswith(".dist-info") or top.endswith(".egg-info"):
            top = top.split("-", 1)[0]
        elif top.endswith(".pth") or top.endswith(".so"):
            continue
        if _safe_dist_name(top):
            found.add(top)
    return found


def reference_package_in_workspace(hidden: Path, gold: Path) -> list[str]:
    """Import packages that the eval image left under /workspace.

    Restoring those paths fills an empty agent workspace with the reference.
    """
    found: list[str] = []
    for name in package_names(gold):
        if name.lower() in _NOT_REFERENCE_PACKAGES or not _safe_dist_name(name):
            continue
        for relative in (Path(name), Path("src") / name):
            if (hidden / relative / "__init__.py").is_file():
                found.append(relative.as_posix())
                break
    return found


def uninstall_names(gold: Path, leaked_modules: set[str]) -> list[str]:
    """Names to pip-uninstall and delete from site-packages."""
    names = package_names(gold)
    known = {_norm_dist(name) for name in names}
    for module in sorted(leaked_modules):
        if not _safe_dist_name(module):
            raise RuntimeError(f"Unsafe site-packages name from the eval image: {module!r}")
        if _norm_dist(module) not in known:
            continue
        _add_dist_name(names, module)
    return names


def site_packages_cleanup(names: list[str]) -> str:
    """Dockerfile RUN that drops a non-editable install of the reference."""
    if not names:
        return ""
    quoted = " ".join(shlex.quote(name) for name in names)
    finds = [f"pip uninstall -y {quoted} || true"]
    for name in names:
        for pattern in (
            f"*/site-packages/{name}",
            f"*/site-packages/{name}-*.dist-info",
            f"*/site-packages/{name}-*.egg-info",
            f"*/site-packages/{name}*.egg-link",
        ):
            finds.append(
                "find /usr/local/lib /usr/lib -path "
                + shlex.quote(pattern)
                + " -prune -exec rm -rf {} + || true"
            )
    return "RUN " + " \\\n && ".join(finds) + "\n"


def ignore_payload(directory: str, names: list[str]) -> set[str]:
    """Skip VCS, virtualenvs, and large archives in the oracle payload."""
    skipped: set[str] = set()
    for name in names:
        if name in _SKIP_DIR_NAMES:
            skipped.add(name)
            continue
        path = Path(directory) / name
        if not path.is_file():
            continue
        lowered = name.lower()
        if (
            lowered.endswith(".tar") or lowered.endswith(".tar.gz") or lowered.endswith(".tgz")
        ) and path.stat().st_size > _MAX_ARCHIVE_BYTES:
            skipped.add(name)
    return skipped


def _registry_slug(name: str) -> str:
    slug = name.strip().lower().replace("_", "-").replace(" ", "-")
    if not slug or any(ch not in "abcdefghijklmnopqrstuvwxyz0123456789.-" for ch in slug):
        raise ValueError(f"Task name is not registry-safe: {name!r}")
    return slug


class NL2RepoAdapter:
    """Build Harbor task directories for NL2Repo-Bench."""

    def __init__(
        self,
        output_dir: Path,
        *,
        overwrite: bool = False,
        commit: str = UPSTREAM_COMMIT,
        cache_dir: Path | None = None,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.overwrite = overwrite
        self.commit = commit
        self.template_dir = Path(__file__).parent / "task-template"
        self.cache_dir = cache_dir or (Path.home() / ".cache" / "nl2repo-adapter")

    def run(
        self,
        task_ids: list[str] | None = None,
        *,
        limit: int | None = None,
        split: str = "full",
    ) -> int:
        names = [
            name
            for name in self.list_task_names()
            if _registry_slug(name) not in EXCLUDED_TASKS
        ]
        if split == "parity":
            allowed = set(parity_task_ids(names))
            names = [name for name in names if name in allowed]
        if task_ids:
            wanted = {_registry_slug(name) for name in task_ids}
            names = [name for name in names if _registry_slug(name) in wanted]
            missing = wanted - {_registry_slug(name) for name in names}
            if missing:
                raise ValueError(f"Unknown task ids: {sorted(missing)}")
        if limit is not None:
            names = names[:limit]

        generated = 0
        for name in names:
            try:
                self.generate_task(name)
            except Exception:
                logger.exception("Failed to generate %s", name)
                continue
            generated += 1
            logger.info("Generated %s", name)
        return generated

    def list_task_names(self) -> list[str]:
        config = json.loads(self._fetch_upstream_text("config.json"))
        names: list[str] = []
        for node in config.get("startPro") or []:
            names.extend(node.get("proNameList") or [])
        if not names:
            raise RuntimeError("Upstream config.json has an empty proNameList")
        return names

    def generate_task(self, name: str) -> None:
        slug = _registry_slug(name)
        task_root = self.output_dir / slug
        if task_root.exists():
            if not self.overwrite:
                raise FileExistsError(f"Task directory already exists: {task_root}")
            shutil.rmtree(task_root)

        spec_dir = f"test_files/{name}"
        instruction = self._fetch_upstream_text(f"{spec_dir}/start.md")
        commands = json.loads(self._fetch_upstream_text(f"{spec_dir}/test_commands.json"))
        test_files = json.loads(self._fetch_upstream_text(f"{spec_dir}/test_files.json"))
        test_case_count = int(
            self._fetch_upstream_text(f"{spec_dir}/test_case_count.txt").strip()
        )

        hidden, gold, gold_prefixes, uninstall, image_digest = self._extract_image_payload(slug)
        if not gold.is_dir() or not any(gold.iterdir()):
            raise RuntimeError(f"No gold source in eval image for {slug}")
        _borrow_missing_tests(hidden, gold, test_files)
        leaked_packages = reference_package_in_workspace(hidden, gold)
        if leaked_packages:
            raise RuntimeError(
                f"{slug}: image /workspace contains the reference package "
                f"({', '.join(leaked_packages)}); exclude the task"
            )

        env_dir = task_root / "environment"
        sol_dir = task_root / "solution"
        tests_dir = task_root / "tests"
        env_dir.mkdir(parents=True)
        sol_dir.mkdir(parents=True)
        tests_dir.mkdir(parents=True)

        (task_root / "task.toml").write_text(self._task_toml(slug), encoding="utf-8")
        instruction_text = (self.template_dir / "instruction.md").read_text(encoding="utf-8")
        if instruction_text != UPSTREAM_INSTRUCTION:
            raise RuntimeError("instruction.md template is not the upstream task string")
        (task_root / "instruction.md").write_text(instruction_text, encoding="utf-8")
        (env_dir / "start.md").write_text(instruction.rstrip() + "\n", encoding="utf-8")
        (env_dir / "Dockerfile").write_text(
            self._agent_dockerfile(), encoding="utf-8"
        )
        self._copy_script("solution/solve.sh", sol_dir / "solve.sh")
        self._copy_script("tests/test.sh", tests_dir / "test.sh")
        self._copy_script("tests/grade.py", tests_dir / "grade.py")
        shutil.copytree(hidden, tests_dir / "hidden")
        shutil.copytree(gold, sol_dir / "gold", ignore=ignore_payload)
        (tests_dir / "meta.json").write_text(
            json.dumps(
                {
                    "task_id": slug,
                    "upstream_commit": self.commit,
                    "image": self._image(slug),
                    "test_files": test_files,
                    "commands": commands,
                    "test_case_count": test_case_count,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        (tests_dir / "Dockerfile").write_text(
            self._verifier_dockerfile(slug, image_digest, gold_prefixes, uninstall),
            encoding="utf-8",
        )

    def _task_toml(self, slug: str) -> str:
        template = (self.template_dir / "task.toml").read_text(encoding="utf-8")
        if "{task_id}" not in template:
            raise RuntimeError("task.toml template is missing {task_id}")
        return template.replace("{task_id}", slug)

    def _agent_dockerfile(self) -> str:
        template = (self.template_dir / "environment" / "Dockerfile").read_text(encoding="utf-8")
        return template.format(image=self._pinned_agent_image())

    def _verifier_dockerfile(
        self,
        slug: str,
        image_digest: str,
        gold_prefixes: list[str],
        uninstall: list[str],
    ) -> str:
        # Grade in the eval image. The agent's /workspace is uploaded after
        # this image's /workspace is emptied, so the reference tree and a
        # non-editable install must already be gone.
        extras = "".join(f" /{name}" for name in gold_prefixes if name != "workspace")
        remove = f"RUN rm -rf{extras}\n" if extras else ""
        template = (self.template_dir / "tests" / "Dockerfile").read_text(encoding="utf-8")
        image = f"ghcr.io/{IMAGE_REPO_PREFIX}/{slug}@{image_digest}"
        return template.format(
            image=image,
            remove=remove,
            cleanup=site_packages_cleanup(uninstall),
        )

    def _image(self, slug: str) -> str:
        return f"ghcr.io/{IMAGE_REPO_PREFIX}/{slug}:{IMAGE_TAG}"

    def _pinned_agent_image(self) -> str:
        cached = getattr(self, "_agent_image_pin", None)
        if cached:
            return cached
        digest = self._manifest_digest(
            "https://registry-1.docker.io",
            "nikolaik/python-nodejs",
            "python3.12-nodejs22",
            token_url=(
                "https://auth.docker.io/token?service=registry.docker.io"
                "&scope=repository:nikolaik/python-nodejs:pull"
            ),
        )
        self._agent_image_pin = f"{AGENT_IMAGE}@{digest}"
        return self._agent_image_pin

    def _manifest_digest(
        self,
        registry: str,
        repo: str,
        tag: str,
        *,
        token_url: str | None = None,
        token: str | None = None,
    ) -> str:
        if token is None and token_url:
            payload = json.loads(self._http_bytes(token_url))
            token = payload.get("token") or payload.get("access_token") or ""
        headers = {
            "Accept": (
                "application/vnd.docker.distribution.manifest.v2+json, "
                "application/vnd.oci.image.manifest.v1+json, "
                "application/vnd.docker.distribution.manifest.list.v2+json, "
                "application/vnd.oci.image.index.v1+json"
            )
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        body, response_headers = self._http_response(
            f"{registry}/v2/{repo}/manifests/{tag}",
            headers=headers,
        )
        digest = response_headers.get("docker-content-digest", "")
        media = response_headers.get("content-type", "")
        if "manifest.list" in media or "image.index" in media:
            listed = json.loads(body)
            for entry in listed.get("manifests") or []:
                platform = entry.get("platform") or {}
                if platform.get("os") == "linux" and platform.get("architecture") == "amd64":
                    digest = entry.get("digest") or ""
                    break
        if not digest.startswith("sha256:"):
            raise RuntimeError(f"No manifest digest for {repo}:{tag}")
        return digest

    def _copy_script(self, relative: str, dest: Path) -> None:
        shutil.copy2(self.template_dir / relative, dest)
        dest.chmod(0o755)

    def _fetch_upstream_text(self, relative: str) -> str:
        url = (
            f"https://raw.githubusercontent.com/{UPSTREAM_REPO}/"
            f"{self.commit}/{relative}"
        )
        return self._http_bytes(url).decode("utf-8")

    def _extract_image_payload(self, slug: str) -> tuple[Path, Path, list[str], list[str], str]:
        """Return hidden workspace, gold source, gold dirs, uninstall names, and image digest."""
        repo = f"{IMAGE_REPO_PREFIX}/{slug}"
        token = self._ghcr_token(repo)
        manifest_body, manifest_headers = self._http_response(
            f"https://ghcr.io/v2/{repo}/manifests/{IMAGE_TAG}",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.docker.distribution.manifest.v2+json",
            },
        )
        image_digest = manifest_headers.get("docker-content-digest", "")
        if not image_digest.startswith("sha256:"):
            raise RuntimeError(f"{slug}: eval image manifest digest is missing")
        manifest = json.loads(manifest_body)
        config_digest = manifest["config"]["digest"]
        config = json.loads(self._blob(repo, token, config_digest))
        layers = manifest["layers"]
        history = config.get("history") or []

        staging = self.cache_dir / "staging" / slug
        if staging.exists():
            shutil.rmtree(staging)
        workspace_root = staging / "workspace_root"
        gold_root = staging / "gold_root"
        workspace_root.mkdir(parents=True)
        gold_root.mkdir(parents=True)

        created_lines = [item.get("created_by") or "" for item in history]
        preview_prefixes = gold_prefixes_from_history(created_lines)
        leak = reference_install_leaks(created_lines, preview_prefixes)
        leaked_modules: set[str] = set()

        workdir = "/"
        layer_index = 0
        used_prefixes: list[str] = []
        for item in history:
            created = item.get("created_by") or ""
            workdir_match = re.search(r"WORKDIR\s+(\S+)", created)
            if workdir_match:
                workdir = workdir_match.group(1)
            if item.get("empty_layer"):
                continue
            layer = layers[layer_index]
            layer_index += 1
            kind, prefix = _classify_copy(created, workdir)
            install_layer = _is_reference_install(created, preview_prefixes)
            replay_workspace = kind == "workspace" or (
                kind is None and layer["size"] <= MAX_REPLAY_LAYER_BYTES
            )
            if kind != "gold" and not replay_workspace and not install_layer:
                continue
            blob = self._blob(repo, token, layer["digest"])
            with tarfile.open(fileobj=io.BytesIO(_gunzip(blob)), mode="r:") as archive:
                if install_layer:
                    leaked_modules.update(
                        site_package_tops(member.name for member in archive.getmembers())
                    )
                if kind == "gold" and prefix:
                    _apply_tar(archive, gold_root, prefix)
                    if prefix not in used_prefixes:
                        used_prefixes.append(prefix)
                if replay_workspace or kind == "workspace":
                    _apply_tar(archive, workspace_root, "workspace")

        hidden = workspace_root / "workspace"
        gold = _only_child_or_self(gold_root, used_prefixes or ["project"])
        if not hidden.exists():
            hidden.mkdir()
        if not gold.exists():
            gold.mkdir()
        uninstall: list[str] = []
        if leak:
            uninstall = uninstall_names(gold, leaked_modules)
            if not uninstall:
                raise RuntimeError(
                    f"{slug}: the eval image installs the reference into site-packages, "
                    "but no distribution name was found to uninstall"
                )
        return hidden, gold, used_prefixes, uninstall, image_digest

    def _ghcr_token(self, repo: str) -> str:
        payload = json.loads(
            self._http_bytes(
                "https://ghcr.io/token?service=ghcr.io&scope="
                f"repository:{repo}:pull"
            )
        )
        token = payload.get("token") or ""
        if not token:
            raise RuntimeError(f"GHCR anonymous pull token missing for {repo}")
        return token

    def _blob(self, repo: str, token: str, digest: str) -> bytes:
        cached = self.cache_dir / "blobs" / digest.replace(":", "_")
        if cached.is_file():
            return cached.read_bytes()
        data = self._http_bytes(
            f"https://ghcr.io/v2/{repo}/blobs/{digest}",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/octet-stream",
            },
        )
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(data)
        return data

    def _http_bytes(self, url: str, headers: dict[str, str] | None = None) -> bytes:
        body, _response_headers = self._http_response(url, headers)
        return body

    def _http_response(
        self, url: str, headers: dict[str, str] | None = None
    ) -> tuple[bytes, dict[str, str]]:
        request = urllib.request.Request(url, headers=headers or {})
        context = ssl.create_default_context(cafile=certifi.where())
        with urllib.request.urlopen(request, timeout=120, context=context) as response:
            header_map = {key.lower(): value for key, value in response.headers.items()}
            return response.read(), header_map


_COPY_CMD = re.compile(r"COPY\s+(?:--\S+\s+)*(\S+)\s+(\S+)\s*(?:#|$)")

# A COPY into these roots is a base-image install (site-packages, user local),
# not the reference repository. Deleting them breaks the image.
_SYSTEM_ROOTS = {
    "bin",
    "boot",
    "dev",
    "etc",
    "home",
    "lib",
    "lib64",
    "media",
    "mnt",
    "opt",
    "proc",
    "root",
    "run",
    "sbin",
    "sys",
    "tmp",
    "usr",
    "var",
}


def _classify_copy(created: str, workdir: str) -> tuple[str | None, str | None]:
    """Return ('gold'|'workspace', tar prefix) for a COPY layer."""
    if "COPY" not in created:
        return None, None
    match = _COPY_CMD.search(created)
    if match is None:
        return None, None
    dest = match.group(2)
    if dest.startswith("/workspace") or (
        dest.startswith(".") and workdir.rstrip("/") == "/workspace"
    ):
        return "workspace", "workspace"
    if dest in {".", "./"}:
        prefix = workdir.strip("/") or "project"
        if prefix == "workspace":
            return "workspace", "workspace"
        return "gold", prefix
    if dest.startswith("/"):
        prefix = dest.strip("/").split("/")[0]
        if prefix == "workspace":
            return "workspace", "workspace"
        if prefix in _SYSTEM_ROOTS:
            return None, None
        return "gold", prefix
    return "workspace", "workspace"


def _only_child_or_self(gold_root: Path, prefixes: list[str]) -> Path:
    for prefix in prefixes:
        candidate = gold_root / prefix
        if candidate.is_dir() and any(candidate.iterdir()):
            return candidate
    return gold_root


def _gunzip(data: bytes) -> bytes:
    if data[:2] == b"\x1f\x8b":
        return gzip.decompress(data)
    return data


def _apply_tar(archive: tarfile.TarFile, root: Path, prefix: str) -> None:
    for member in archive.getmembers():
        name = member.name.lstrip("./")
        if name != prefix and not name.startswith(prefix + "/"):
            continue
        parts = PurePosixPath(name).parts
        if ".." in parts:
            continue
        base = parts[-1]
        dest = root.joinpath(*parts)
        if base.startswith(".wh."):
            _apply_whiteout(dest.parent, base)
            continue
        if member.isdir():
            dest.mkdir(parents=True, exist_ok=True)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        if member.issym() or member.islnk():
            if dest.is_symlink() or dest.exists():
                dest.unlink()
            dest.symlink_to(member.linkname)
            continue
        if not member.isreg():
            continue
        extracted = archive.extractfile(member)
        dest.write_bytes(extracted.read() if extracted is not None else b"")
        dest.chmod(member.mode & 0o777)


def _apply_whiteout(parent: Path, base: str) -> None:
    token = base[len(".wh.") :]
    if token == ".wh..opq":
        if parent.exists():
            for child in parent.iterdir():
                if child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child)
                else:
                    child.unlink()
        return
    victim = parent / token
    if victim.is_dir() and not victim.is_symlink():
        shutil.rmtree(victim)
    elif victim.is_symlink() or victim.exists():
        victim.unlink()

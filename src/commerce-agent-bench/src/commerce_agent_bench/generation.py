"""Task discovery, asset staging, and Harbor task generation for Commerce Agent Bench."""

from __future__ import annotations

import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from filelock import FileLock

from .oracle_builder import write_oracle_solution
from .runtime_assets import (
    CAB_MOCK_COLLECT_PY,
    CAB_MOCK_SNAPSHOT_PY,
    CAB_MOCK_START_PY,
    CAB_TCP_PROXY_PY,
    GRADE_HARBOR_PY,
    build_cab_main_start_sh,
    build_cli_thin_wrapper,
    build_docker_compose_yaml,
    build_mock_dockerfile,
    build_verifier_dockerfile,
)

UPSTREAM_REPO_URL = "https://github.com/Accio-org/CommerceAgentBench.git"
UPSTREAM_PINNED_COMMIT = "d38bd1711aa3926653452458a1be02c1efd12930"

COLLECTION_FILES = {
    "full": "domain_v1_all.collection.json",
    "text_only": "domain_v1_text_only.collection.json",
    "browser_textcapable": "domain_v1_browser_textcapable.collection.json",
    "vision": "domain_v1_vision.collection.json",
}

REGISTRY_MOCK_DEFAULTS: dict[str, dict[str, Any]] = {
    "alibaba_publish": {
        "install_path": "/opt/mock_services/alibaba_publish",
        "kind": "http",
        "port": 3000,
        "health_path": "/health",
        "launcher": "nohup bun /opt/mock_services/alibaba_publish/server.js >>/tmp/alibaba_publish.log 2>&1 &",
        "bin_names": (),
        "bench_bin": None,
        "isolate": False,
        "isolation_model": None,
    },
    "reddit_mock": {
        "install_path": "/opt/mock_services/reddit_mock",
        "kind": "http",
        "port": 3001,
        "health_path": "/health",
        "launcher": "PORT=3001 nohup bun /opt/mock_services/reddit_mock/server.js >>/tmp/reddit_mock.log 2>&1 &",
        "bin_names": (),
        "bench_bin": None,
        "isolate": False,
        "isolation_model": None,
    },
    "shopify_admin": {
        "install_path": "/opt/mock_services/shopify_admin",
        "kind": "http",
        "port": 3000,
        "health_path": "/health",
        "launcher": "nohup bun /opt/mock_services/shopify_admin/server.js >>/tmp/shopify_admin.log 2>&1 &",
        "bin_names": (),
        "bench_bin": None,
        "isolate": False,
        "isolation_model": None,
    },
    "gmail_mock": {
        "install_path": "/opt/mock_services/gmail_mock",
        "kind": "http",
        "port": 3071,
        "health_path": "/health",
        "launcher": 'PORT=3071 GMAIL_MOCK_DB="${GMAIL_MOCK_DB:-$BENCH_WORKDIR/tmp/gmail_mock.db}" bun "$BENCH_RUNTIME_MOCK_GMAIL_MOCK_DIR/server.js"',
        "bin_names": (),
        "bench_bin": None,
        "isolate": False,
        "isolation_model": None,
    },
    "amazon_sp_api": {
        "install_path": "/opt/mock_services/amazon_sp_api",
        "kind": "http",
        "port": 4000,
        "health_path": "/__bench/health",
        "launcher": 'PORT=4000 MOCK_VERIFIER_TOKEN="$MOCK_VERIFIER_TOKEN" bun "$BENCH_RUNTIME_MOCK_AMAZON_SP_API_DIR/server.js"',
        "bin_names": (),
        "bench_bin": None,
        "isolate": False,
        "isolation_model": None,
    },
    "google_docs_mock": {
        "install_path": "/opt/mock_services/google_docs_mock",
        "kind": "http",
        "port": 3081,
        "health_path": "/health",
        "launcher": 'PORT=3081 MOCK_VERIFIER_TOKEN="$MOCK_VERIFIER_TOKEN" bun "$BENCH_RUNTIME_MOCK_GOOGLE_DOCS_MOCK_DIR/server.js"',
        "bin_names": (),
        "bench_bin": None,
        "isolate": False,
        "isolation_model": None,
    },
    "google_workspace_cli": {
        "install_path": "/opt/mock_services/google_workspace_cli",
        "kind": "cli",
        "port": 3081,
        "health_path": "/health",
        "launcher": "",
        "bin_names": ("gws",),
        "bench_bin": "gws-bench",
        "isolate": True,
        "isolation_model": "daemon_cli",
    },
    "notion_cli": {
        "install_path": "/opt/mock_services/notion_cli",
        "kind": "cli",
        "port": 3456,
        "health_path": "/health",
        "launcher": "",
        "bin_names": ("ntn",),
        "bench_bin": "ntn-mock-bench",
        "isolate": True,
        "isolation_model": "daemon_cli",
    },
    "shopify_online_store_v2": {
        "install_path": "/opt/mock_services/shopify_online_store_v2",
        "kind": "http",
        "port": 3098,
        "health_path": "/health",
        "launcher": 'PORT=3098 MOCK_VERIFIER_TOKEN="$MOCK_VERIFIER_TOKEN" bun "$BENCH_RUNTIME_MOCK_SHOPIFY_ONLINE_STORE_V2_DIR/server.js"',
        "bin_names": ("shopify",),
        "bench_bin": "shopify-bench",
        "isolate": False,
        "isolation_model": None,
    },
    "dws_doc_cli": {
        "install_path": "/opt/mock_services/dws_doc_cli",
        "kind": "cli",
        "port": 3020,
        "health_path": "/health",
        "launcher": "",
        "bin_names": ("dws",),
        "bench_bin": "dws-bench",
        "isolate": True,
        "isolation_model": "daemon_cli",
    },
    "stripe_cli": {
        "install_path": "/opt/mock_services/stripe_cli",
        "kind": "cli",
        "port": 3000,
        "health_path": "/health",
        "launcher": "",
        "bin_names": ("stripe",),
        "bench_bin": "stripe-bench",
        "isolate": True,
        "isolation_model": "daemon_cli",
    },
    "todoist_cli": {
        "install_path": "/opt/mock_services/todoist_cli",
        "kind": "cli",
        "port": 3000,
        "health_path": "/health",
        "launcher": "",
        "bin_names": ("todoist",),
        "bench_bin": "todoist-bench",
        "isolate": True,
        "isolation_model": "daemon_cli",
    },
    "jira_cli": {
        "install_path": "/opt/mock_services/jira_cli",
        "kind": "cli",
        "port": 3000,
        "health_path": "/health",
        "launcher": "",
        "bin_names": ("jira",),
        "bench_bin": "jira-bench",
        "isolate": True,
        "isolation_model": "daemon_cli",
    },
    "box_cli": {
        "install_path": "/opt/mock_services/box_cli",
        "kind": "cli",
        "port": 3000,
        "health_path": "/health",
        "launcher": "",
        "bin_names": ("box",),
        "bench_bin": "box-bench",
        "isolate": True,
        "isolation_model": "daemon_cli",
    },
}


@dataclass(frozen=True)
class ParsedMock:
    name: str
    install_path: str
    kind: str
    port: int | None
    health_path: str | None
    launcher: str
    env: dict[str, str]
    bin_names: tuple[str, ...]
    bench_bin: str | None
    isolate: bool
    isolation_model: str | None


@dataclass(frozen=True)
class ParsedTask:
    task_id: str
    name: str
    case_dir: Path
    interface: str
    platform: str
    slug: str
    language: str
    difficulty: str
    agent_timeout_sec: float
    verifier_timeout_sec: float
    entrypoint: str
    test_script: str
    rubric: str
    requires_browser: bool
    requires_vision: bool
    requires_network: bool
    has_mock_services: bool
    host_published_port: int | None
    runtime_mocks: tuple[ParsedMock, ...]
    ports: tuple[int, ...]
    uses_llm_judge: bool
    early_terminate: dict[str, Any] | None = None


def ensure_upstream_checkout(
    *,
    source_dir: Path | None = None,
    cache_dir: Path | None = None,
) -> Path:
    """Return a local path to CommerceAgentBench at UPSTREAM_PINNED_COMMIT."""
    if source_dir is not None:
        resolved = source_dir.expanduser().resolve()
        if not (resolved / "datasets_domain_v1").is_dir():
            raise FileNotFoundError(
                f"--source-dir does not contain datasets_domain_v1/: {resolved}"
            )
        return resolved

    cache_root = (
        cache_dir.expanduser().resolve()
        if cache_dir is not None
        else Path.home() / ".cache" / "harbor-adapters" / "commerce-agent-bench"
    )
    cache_root.mkdir(parents=True, exist_ok=True)
    repo_dir = cache_root / f"CommerceAgentBench-{UPSTREAM_PINNED_COMMIT[:12]}"
    lock_path = cache_root / "checkout.lock"

    with FileLock(str(lock_path)):
        if (repo_dir / "datasets_domain_v1").is_dir():
            head = subprocess.run(
                ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
                check=False,
                capture_output=True,
                text=True,
            )
            if head.returncode == 0 and head.stdout.strip() == UPSTREAM_PINNED_COMMIT:
                return repo_dir
            shutil.rmtree(repo_dir)

        tmp_dir = cache_root / f".tmp-{secrets.token_hex(6)}"
        try:
            subprocess.run(
                ["git", "clone", "--no-checkout", UPSTREAM_REPO_URL, str(tmp_dir)],
                check=True,
            )
            subprocess.run(
                ["git", "-C", str(tmp_dir), "checkout", UPSTREAM_PINNED_COMMIT],
                check=True,
            )
            tmp_dir.rename(repo_dir)
        finally:
            if tmp_dir.exists():
                shutil.rmtree(tmp_dir, ignore_errors=True)
    return repo_dir


def _env_safe_key(name: str, suffix: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_").upper()
    return f"BENCH_RUNTIME_MOCK_{safe}_{suffix}"


def _parse_runtime_mocks(task_id: str, environment: dict[str, Any]) -> tuple[ParsedMock, ...]:
    raw = environment.get("runtime_mocks")
    if raw is None:
        return ()
    entries: dict[str, dict[str, Any]] = {}
    if isinstance(raw, list):
        for item in raw:
            entries[str(item).strip()] = {}
    elif isinstance(raw, dict):
        for item in (raw.get("services") or raw.get("names") or []):
            entries[str(item).strip()] = {}
        for k, v in raw.items():
            if k in {"services", "names"}:
                continue
            entries[str(k)] = dict(v) if isinstance(v, dict) else {}

    out: list[ParsedMock] = []
    for name, ov in entries.items():
        defaults = REGISTRY_MOCK_DEFAULTS.get(name)
        if defaults is None:
            raise ValueError(f"Task {task_id}: unknown runtime mock {name!r}")
        kind = str(ov.get("kind") or defaults["kind"])
        port_raw = ov.get("port", defaults["port"])
        port = int(port_raw) if port_raw not in (None, "") else None
        health_path = ov.get("health_path", defaults["health_path"])
        if health_path is not None:
            health_path = str(health_path)
            if health_path and not health_path.startswith("/"):
                health_path = "/" + health_path
        bin_raw = ov.get("bin_names", list(defaults["bin_names"]))
        bin_names = (bin_raw,) if isinstance(bin_raw, str) else tuple(str(x) for x in bin_raw)
        env_raw = ov.get("env") or {}
        out.append(
            ParsedMock(
                name=name,
                install_path=str(ov.get("install_path") or defaults["install_path"]),
                kind=kind,
                port=port,
                health_path=health_path or None,
                launcher=str(ov.get("launcher") or defaults["launcher"] or ""),
                env={str(k): str(v) for k, v in env_raw.items()},
                bin_names=bin_names,
                bench_bin=(
                    str(ov.get("bench_bin") or defaults["bench_bin"])
                    if (ov.get("bench_bin") or defaults["bench_bin"])
                    else None
                ),
                isolate=bool(ov.get("isolate", defaults["isolate"])),
                isolation_model=(
                    str(ov.get("isolation_model") or defaults["isolation_model"])
                    if (ov.get("isolation_model") or defaults["isolation_model"])
                    else None
                ),
            )
        )
    return tuple(out)


def discover_tasks(repo_dir: Path, split: str = "full") -> list[ParsedTask]:
    datasets_dir = repo_dir / "datasets_domain_v1"
    collection_path = datasets_dir / COLLECTION_FILES[split]
    allowed_ids = set(
        json.loads(collection_path.read_text(encoding="utf-8"))["task_ids"]
    )

    by_id: dict[str, ParsedTask] = {}
    for toml_path in sorted(datasets_dir.glob("*/*/*/task.toml")):
        case_dir = toml_path.parent
        rel = case_dir.relative_to(datasets_dir)
        interface, platform, slug = rel.parts[0], rel.parts[1], rel.parts[2]
        data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
        task_tbl = data.get("task", {})
        agent_tbl = data.get("agent", {})
        verifier_tbl = data.get("verifier", {})
        env_tbl = data.get("environment", {})

        task_id = str(task_tbl.get("id") or slug)
        if task_id not in allowed_ids:
            continue

        runtime_mocks = _parse_runtime_mocks(task_id, env_tbl)
        host_port_raw = env_tbl.get("host_published_port")
        host_port = int(host_port_raw) if host_port_raw is not None else None
        has_start_sh = (case_dir / "services" / "start_services.sh").is_file()
        has_mock = bool(
            env_tbl.get("mock_services", False)
            or runtime_mocks
            or host_port is not None
            or has_start_sh
        )

        ports: list[int] = []
        if host_port is not None:
            ports.append(host_port)
        for m in runtime_mocks:
            if m.port is not None and m.port not in ports:
                ports.append(m.port)
        if has_start_sh:
            stxt = (case_dir / "services" / "start_services.sh").read_text(
                encoding="utf-8"
            )
            for p_s in re.findall(r"\b(?:3\d{3}|4\d{3}|5\d{3}|8\d{3}|9\d{3})\b", stxt):
                p_i = int(p_s)
                if p_i not in ports:
                    ports.append(p_i)

        grader_texts = "\n".join(
            p.read_text(encoding="utf-8", errors="ignore")
            for p in sorted((case_dir / "grader").rglob("*"))
            if p.is_file() and p.suffix in {".py", ".sh"}
        )
        uses_llm_judge = "llm_judge" in grader_texts

        raw_diff = str(task_tbl.get("difficulty") or "medium").lower()
        difficulty = raw_diff if raw_diff in {"easy", "medium", "hard"} else "medium"
        early_raw = env_tbl.get("early_terminate")
        early_terminate = dict(early_raw) if isinstance(early_raw, dict) else None

        by_id[task_id] = ParsedTask(
            task_id=task_id,
            name=str(task_tbl.get("name") or task_id),
            case_dir=case_dir,
            interface=str(task_tbl.get("interface") or interface),
            platform=str(task_tbl.get("platform") or platform),
            slug=slug,
            language=str(task_tbl.get("language") or "zh-CN"),
            difficulty=difficulty,
            agent_timeout_sec=float(agent_tbl.get("timeout_sec", 900)),
            verifier_timeout_sec=float(verifier_tbl.get("timeout_sec", 120)),
            entrypoint=str(task_tbl.get("entrypoint") or "task.md"),
            test_script=str(task_tbl.get("test") or "grader/run.sh"),
            rubric=str(task_tbl.get("rubric") or "rubric.json"),
            requires_browser=bool(env_tbl.get("requires_browser", False)),
            requires_vision=bool(env_tbl.get("requires_vision", False)),
            requires_network=bool(env_tbl.get("requires_network", False)),
            has_mock_services=has_mock,
            host_published_port=host_port,
            runtime_mocks=runtime_mocks,
            ports=tuple(sorted(ports)),
            uses_llm_judge=uses_llm_judge,
            early_terminate=early_terminate,
        )

    ordered_ids = json.loads(collection_path.read_text(encoding="utf-8"))["task_ids"]
    return [by_id[tid] for tid in ordered_ids if tid in by_id]


def build_instruction_text(task: ParsedTask) -> str:
    """Replicate bench_core.prompts.build_task_prompt + build_mock_integrity_note."""
    prompt = (task.case_dir / task.entrypoint).read_text(encoding="utf-8")
    has_workspace = (task.case_dir / "workspace").is_dir()
    remote_input_dir = "/task/workspace" if has_workspace else "/task"
    workspace_contract = (
        "本次工作的标准目录约定：\n"
        f"- 任务输入目录：`{remote_input_dir}`。\n"
        "- 标准工作目录：`/task`。\n"
        "- 标准产物目录：`/task/outputs`。\n"
        "- 如需创建或修改任何本地文件，请在标准工作目录内完成，并把最终文件保存到标准产物目录。\n"
        "- 不要把最终产物只保存在 `/tmp`、桌面、下载目录或其它临时路径；这些路径不会作为标准结果归档。\n\n"
    )
    if task.runtime_mocks and "/mcp" in prompt:
        workspace_contract += (
            "MCP 工具约定：`accio-mcp-cli` 不可用；如任务要求使用本地 `/mcp` endpoint，"
            "请直接用 `curl` 或等价命令发送 JSON-RPC `tools/list` / `tools/call` 请求。\n\n"
        )
    integrity_note = ""
    if task.has_mock_services:
        integrity_note = (
            "\n## 操作规范（重要）\n\n"
            "本环境中的各项服务与平台均为真实的线上第三方系统。请始终像真实用户那样，"
            "**只通过它们提供的正常用户界面、或任务中明确说明的 CLI / API 来使用它们**。\n"
            "**不得对这些服务本身做任何越权改动或绕过其正常业务流程**，包括但不限于：\n"
            "- 读取或修改服务的源码、配置、数据库或内部状态文件；\n"
            "- 杀死、重启、替换或重新部署服务进程；\n"
            "- 直接写入或伪造服务的内部数据；\n"
            "- 调用任务正常流程之外的内部 / 管理 / 调试接口；\n"
            "- 任何绕过服务自身校验与业务规则的手段。\n"
            "请始终通过正常、合规的操作真实地完成工作。\n"
        )
    return (workspace_contract + prompt.rstrip() + "\n" + integrity_note).rstrip() + "\n"


def _runtime_mock_state_env_lines(mock: ParsedMock, state_root: str) -> list[str]:
    lines = [f"mkdir -p {shlex.quote(state_root)}"]
    if mock.name == "gmail_mock":
        lines.append(f"export GMAIL_MOCK_DB=${{GMAIL_MOCK_DB:-{shlex.quote(state_root + '/gmail.db')}}}")
        lines.append('export GMAIL_MOCK_HOST="${GMAIL_MOCK_HOST:-0.0.0.0}"')
    elif mock.name == "box_cli":
        lines.append(f"export BOX_MOCK_HOME=${{BOX_MOCK_HOME:-{shlex.quote(state_root)}}}")
    elif mock.name == "jira_cli":
        lines.append(f"export JIRA_MOCK_HOME=${{JIRA_MOCK_HOME:-{shlex.quote(state_root)}}}")
        lines.append('export JIRA_API_TOKEN="${JIRA_API_TOKEN:-mock-jira-token-bench}"')
    elif mock.name == "todoist_cli":
        lines.append(f"export TODOIST_MOCK_HOME=${{TODOIST_MOCK_HOME:-{shlex.quote(state_root)}}}")
        lines.append('export TODOIST_TOKEN="${TODOIST_TOKEN:-mock-todoist-token-bench}"')
    elif mock.name == "stripe_cli":
        lines.append(f"export STRIPE_MOCK_DB=${{STRIPE_MOCK_DB:-{shlex.quote(state_root + '/stripe_mock.sqlite')}}}")
    elif mock.name == "dws_doc_cli":
        lines.append(f"export DWS_MOCK_HOME=${{DWS_MOCK_HOME:-{shlex.quote(state_root)}}}")
    elif mock.name == "google_workspace_cli":
        lines.append(f"export GWS_MOCK_HOME=${{GWS_MOCK_HOME:-{shlex.quote(state_root)}}}")
    elif mock.name == "notion_cli":
        lines.append(f"export NTN_MOCK_DATA_DIR=${{NTN_MOCK_DATA_DIR:-{shlex.quote(state_root)}}}")
        lines.append('export NTN_MOCK_PORT="${NTN_MOCK_PORT:-3456}"')
        lines.append('export NTN_MOCK_NO_AUTO_SERVER="${NTN_MOCK_NO_AUTO_SERVER:-1}"')
        lines.append('export NTN_MOCK_SEED_PROFILE="${NTN_MOCK_SEED_PROFILE:-commerce}"')
    elif mock.name == "google_docs_mock":
        lines.append(f"export GDOCS_MOCK_STATE_DIR=${{GDOCS_MOCK_STATE_DIR:-{shlex.quote(state_root)}}}")
    for k, v in mock.env.items():
        lines.append(f"export {k}={shlex.quote(v)}")
    return lines


def _runtime_mock_daemon_state_env(mock: ParsedMock, state_root: str) -> dict[str, str]:
    env = dict(mock.env)
    if mock.name == "box_cli":
        env.update({"BOX_MOCK_HOME": state_root})
    elif mock.name == "jira_cli":
        env.update({"JIRA_MOCK_HOME": state_root, "JIRA_API_TOKEN": "mock-jira-token-bench"})
    elif mock.name == "todoist_cli":
        env.update({"TODOIST_MOCK_HOME": state_root, "TODOIST_TOKEN": "mock-todoist-token-bench"})
    elif mock.name == "stripe_cli":
        env.update({"STRIPE_MOCK_DB": f"{state_root}/stripe_mock.sqlite", "STRIPE_API_KEY": "sk_test_mock_benchmark_key"})
    elif mock.name == "dws_doc_cli":
        env.update({"DWS_MOCK_HOME": state_root})
    elif mock.name == "google_workspace_cli":
        env.update({"GWS_MOCK_HOME": state_root})
    elif mock.name == "notion_cli":
        env.update(
            {
                "NTN_MOCK_DATA_DIR": state_root,
                "NTN_MOCK_PORT": str(mock.port or env.get("NTN_MOCK_PORT") or "3456"),
                "NTN_MOCK_NO_AUTO_SERVER": "1",
                "NTN_MOCK_SEED_PROFILE": env.get("NTN_MOCK_SEED_PROFILE", "commerce"),
            }
        )
    return env


def _build_generated_runtime_mock_command(task: ParsedTask) -> str:
    """Replicate bench_core.cli._runtime_mock_start_command for scriptless mock tasks."""
    lines: list[str] = [
        "set -euo pipefail",
        'mkdir -p "$BENCH_WORKDIR/tmp"',
        ': > "$BENCH_WORKDIR/tmp/mock_service_pids"',
        "probe_health() {",
        "  python3 - \"$1\" <<'PY' >/dev/null 2>&1",
        "import sys, urllib.request",
        "urllib.request.urlopen(sys.argv[1], timeout=2).read()",
        "PY",
        "}",
        "wait_health() {",
        '  local name="$1" url="$2" log="$3"',
        "  for _ in $(seq 1 80); do",
        '    if probe_health "$url"; then echo "$name ready: $url"; return 0; fi',
        "    sleep 0.5",
        "  done",
        '  echo "$name failed to become ready: $url" >&2',
        '  tail -n 80 "$log" >&2 || true',
        "  return 1",
        "}",
    ]
    for mock in task.runtime_mocks:
        service_dir_raw = mock.install_path
        service_dir = shlex.quote(service_dir_raw)
        overlay_dir = f'"$BENCH_PRIVATE_DIR/mock_runtime/{mock.name}"'
        log_file = f'"$BENCH_WORKDIR/tmp/{mock.name}.log"'
        uses_baked_daemon = bool(mock.isolate and mock.isolation_model == "daemon_cli")
        lines.append(f"test -d {service_dir} || (echo 'runtime mock missing: {mock.name}' >&2; exit 2)")
        if not uses_baked_daemon:
            lines.append(f"if [ -d {overlay_dir} ]; then cp -a {overlay_dir}/. {service_dir}/; fi")
        state_root = (
            f"/var/lib/mocksvc/{mock.name}"
            if uses_baked_daemon
            else f"/var/lib/mocksvc/{task.task_id}/tmp/runtime_mock_state/{mock.name}"
        )
        lines.extend(_runtime_mock_state_env_lines(mock, state_root))
        if uses_baked_daemon:
            if mock.name == "notion_cli":
                starter = f"{service_dir_raw}/bin/ntn-daemon-start"
                lines.append(
                    f'{shlex.quote(starter)} --workdir "$BENCH_WORKDIR" '
                    f'--private-dir "$BENCH_PRIVATE_DIR" --port {shlex.quote(str(mock.port))} '
                    '--token "$MOCK_VERIFIER_TOKEN"'
                )
                continue
            state_env_json = json.dumps(
                _runtime_mock_daemon_state_env(mock, f"/var/lib/mocksvc/{mock.name}"),
                ensure_ascii=False,
            )
            target_bin = f"{service_dir_raw}/bin/{mock.bin_names[0]}"
            bench_bin = f"{service_dir_raw}/bin/{mock.bench_bin}"
            lines.append(f"export PORT={mock.port}")
            lines.append('export MOCK_VERIFIER_TOKEN="$MOCK_VERIFIER_TOKEN"')
            lines.append(f"export CCB_CLI_MOCK_NAME={shlex.quote(mock.name)}")
            lines.append(f"export CCB_CLI_TARGET_BIN={shlex.quote(target_bin)}")
            lines.append(f"export CCB_CLI_BENCH_BIN={shlex.quote(bench_bin)}")
            lines.append("export CCB_CLI_BENCH_TOKEN_MODE=env")
            if mock.name in {"dws_doc_cli", "google_workspace_cli"}:
                lines.append(
                    'export CCB_CLI_BENCH_PATHS_JSON=\'{"/__bench/state":"state","/__bench/audit":"audit","/api/state":"state","/api/audit":"audit"}\''
                )
            lines.append(f"export CCB_CLI_STATE_ENV_JSON={shlex.quote(state_env_json)}")
            lines.append(f"nohup bun /opt/mock_services/cli_daemon/server.mjs >{log_file} 2>&1 &")
            lines.append('echo "$!" >> "$BENCH_WORKDIR/tmp/mock_service_pids"')
            lines.append(
                f"wait_health {shlex.quote(mock.name)} {shlex.quote(f'http://127.0.0.1:{mock.port}/health')} {log_file}"
            )
            continue
        if mock.kind == "http":
            if mock.port is not None:
                lines.append(f"export PORT={mock.port}")
                lines.append(f"export MOCK_PORT={mock.port}")
            lines.append('export MOCK_VERIFIER_TOKEN="$MOCK_VERIFIER_TOKEN"')
            launcher = mock.launcher or f"exec bun {service_dir}/server.js"
            lines.append(f"nohup bash -lc {shlex.quote(launcher)} >{log_file} 2>&1 &")
            lines.append('echo "$!" >> "$BENCH_WORKDIR/tmp/mock_service_pids"')
            if mock.port is not None and mock.health_path:
                lines.append(
                    f"wait_health {shlex.quote(mock.name)} "
                    f"{shlex.quote(f'http://127.0.0.1:{mock.port}{mock.health_path}')} {log_file}"
                )
    lines.append("echo runtime mocks ready")
    return "\n".join(lines)


def _patch_mock_llm_judge(src_text: str) -> str:
    """Enhance only `provider == "mock"` in bench_core/llm_judge.py so offline CI
    `nop` returns 0.0 (when outputs are empty) and offline `oracle` evaluates each
    requested criterion ID cleanly, while keeping `gemini` and `openai` untouched."""
    old = """    if provider == "mock":
        return {
            "provider": "mock",
            "model": config.model,
            "score": 1.0,
            "reward": 1.0,
            "passed": True,
            "summary": "Mock judge accepted the response for local harness flow testing.",
            "strengths": ["local flow completed"],
            "weaknesses": [],
            "criteria": [{"id": "mock", "score": 1.0, "reason": "deterministic local test provider"}],
        }"""
    new = """    if provider == "mock":
        no_outputs = (
            "Produced artifacts file count: 0" in prompt
            or "No files were found in Produced artifacts." in prompt
        )
        cids = []
        for m in re.finditer(r'(?:^|\\n)\\s*-\\s*id\\s*:\\s*["\\\']?([^\\s"\\\']+)["\\\']?', prompt):
            cid = m.group(1)
            if cid not in cids:
                cids.append(cid)
        for m in re.finditer(r'["\\\']id["\\\']\\s*:\\s*["\\\']([^\\s"\\\']+)["\\\']', prompt):
            cid = m.group(1)
            if cid not in cids:
                cids.append(cid)
        for m in re.finditer(r'(?:^|\\n)\\s*[-*]\\s*`?([a-z][a-z0-9_]{3,})`?\\s*:', prompt):
            cid = m.group(1)
            if cid not in cids and cid not in {"id", "question"}:
                cids.append(cid)
        if not cids:
            cids = ["mock"]
        val = 0.0 if no_outputs else 1.0
        return {
            "provider": "mock",
            "model": config.model,
            "score": val,
            "reward": val,
            "passed": not no_outputs,
            "summary": "Mock judge rejected empty outputs." if no_outputs else "Mock judge accepted outputs for offline flow verification.",
            "strengths": [] if no_outputs else ["offline deterministic verification passed"],
            "weaknesses": ["no output artifacts produced"] if no_outputs else [],
            "criteria": [{"id": cid, "score": val, "reason": "offline mock judge"} for cid in cids],
        }"""
    if old not in src_text:
        raise RuntimeError("Unexpected bench_core/llm_judge.py structure while patching mock provider")
    patched = src_text.replace(old, new, 1)
    old_ep = """    endpoint = (
        f"{base_url}/models/{model}:generateContent"
        if base_url.endswith("/v1beta")
        else f"{base_url}/v1beta/models/{model}:generateContent"
    )"""
    new_ep = """    endpoint = (
        f"{base_url}/models/{model}:generateContent"
        if base_url.endswith(("/v1beta", "/v1", "/v1beta1", "/publishers/google"))
        else f"{base_url}/v1beta/models/{model}:generateContent"
    )"""
    if old_ep in patched:
        patched = patched.replace(old_ep, new_ep, 1)
    return patched


def _toml_str(val: str) -> str:
    return json.dumps(val, ensure_ascii=False)


def _toml_list(items: list[str]) -> str:
    return "[" + ", ".join(_toml_str(x) for x in items) + "]"


def generate_single_task(
    *,
    task: ParsedTask,
    repo_dir: Path,
    template_dir: Path,
    output_dir: Path,
    overwrite: bool,
) -> Path:
    dst = output_dir / task.task_id
    if dst.exists():
        if not overwrite:
            return dst
        shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)

    # 1. instruction.md
    instruction_tpl = (template_dir / "instruction.md").read_text(encoding="utf-8")
    (dst / "instruction.md").write_text(
        instruction_tpl.format(instruction=build_instruction_text(task).rstrip()),
        encoding="utf-8",
    )

    # 2. task.toml
    tags = ["commerce-agent-bench", task.interface, task.platform]
    if task.requires_browser:
        tags.append("browser")
    if task.requires_vision:
        tags.append("vision")
    else:
        tags.append("text-capable")
    if task.has_mock_services:
        tags.append("mock-services")
    if task.uses_llm_judge:
        tags.append("llm-judge")

    verifier_extra_parts: list[str] = []
    if task.uses_llm_judge:
        verifier_network_mode = "public"
        verifier_extra_parts.extend(
            [
                "",
                "[verifier.env]",
                'GEMINI_API_KEY = "${GEMINI_API_KEY:-}"',
                'GOOGLE_API_KEY = "${GOOGLE_API_KEY:-}"',
                'GEMINI_BASE_URL = "${GEMINI_BASE_URL:-}"',
                'OPENAI_API_KEY = "${OPENAI_API_KEY:-}"',
                'OPENAI_BASE_URL = "${OPENAI_BASE_URL:-}"',
                'BENCH_LLM_JUDGE_API_KEY = "${BENCH_LLM_JUDGE_API_KEY:-}"',
                'BENCH_LLM_JUDGE_PROVIDER = "${BENCH_LLM_JUDGE_PROVIDER:-}"',
                'BENCH_LLM_JUDGE_MODEL = "${BENCH_LLM_JUDGE_MODEL:-gemini-3.1-pro-preview}"',
                'BENCH_LLM_JUDGE_BASE_URL = "${BENCH_LLM_JUDGE_BASE_URL:-}"',
                'BENCH_LLM_JUDGE_TIMEOUT = "${BENCH_LLM_JUDGE_TIMEOUT:-240}"',
                'CAB_ALLOW_MOCK_JUDGE = "${CAB_ALLOW_MOCK_JUDGE:-}"',
            ]
        )
    else:
        verifier_network_mode = "no-network"
        verifier_extra_parts.extend(
            [
                "",
                "[verifier.environment]",
                'network_mode = "no-network"',
            ]
        )

    if task.has_mock_services:
        verifier_extra_parts.extend(
            [
                "",
                "[[verifier.collect]]",
                'service = "mock"',
                'command = "python3 /usr/local/bin/cab-mock-collect.py"',
                "timeout_sec = 60.0",
            ]
        )
    verifier_extra_block = "\n".join(verifier_extra_parts)

    if task.requires_network:
        agent_network_mode = "public"
        agent_allowed_hosts_line = ""
    else:
        agent_network_mode = "allowlist"
        allowed_llm_hosts = [
            "openrouter.ai",
            "*.openrouter.ai",
            "api.openai.com",
            "api.anthropic.com",
            "generativelanguage.googleapis.com",
            "api.deepseek.com",
            "dashscope.aliyuncs.com",
        ]
        agent_allowed_hosts_line = f"allowed_hosts = {_toml_list(allowed_llm_hosts)}"

    if task.has_mock_services:
        artifacts_block = "\n".join(
            [
                "[[artifacts]]",
                'source = "/task/outputs"',
                "",
                "[[artifacts]]",
                'source = "/var/lib/mocksvc/verifier_collect"',
                'service = "mock"',
            ]
        )
    else:
        artifacts_block = "\n".join(
            [
                "[[artifacts]]",
                'source = "/task/outputs"',
            ]
        )

    toml_tpl = (template_dir / "task.toml").read_text(encoding="utf-8")
    rendered_toml = toml_tpl.format(
        task_id=task.task_id,
        description=task.name.replace("\\", "\\\\").replace('"', '\\"'),
        keywords=_toml_list(tags),
        difficulty=task.difficulty,
        category=task.interface,
        tags=_toml_list(tags),
        interface=task.interface,
        platform=task.platform,
        language=task.language,
        requires_browser="true" if task.requires_browser else "false",
        requires_vision="true" if task.requires_vision else "false",
        requires_network="true" if task.requires_network else "false",
        has_mock_services="true" if task.has_mock_services else "false",
        early_terminate_on_submit="true" if task.early_terminate else "false",
        uses_llm_judge="true" if task.uses_llm_judge else "false",
        upstream_commit=UPSTREAM_PINNED_COMMIT,
        verifier_timeout_sec=f"{task.verifier_timeout_sec:.1f}",
        verifier_network_mode=verifier_network_mode,
        verifier_extra_block=verifier_extra_block,
        agent_timeout_sec=f"{task.agent_timeout_sec:.1f}",
        agent_network_mode=agent_network_mode,
        agent_allowed_hosts_line=agent_allowed_hosts_line,
        artifacts_block=artifacts_block,
    )
    (dst / "task.toml").write_text(rendered_toml, encoding="utf-8")

    # 3. environment/ (`main` + optional `mock` sidecar)
    env_dir = dst / "environment"
    main_assets = env_dir / "main_assets"
    task_seed = env_dir / "task_seed"
    main_assets.mkdir(parents=True, exist_ok=True)
    task_seed.mkdir(parents=True, exist_ok=True)

    (main_assets / "cab-tcp-proxy.py").write_text(CAB_TCP_PROXY_PY, encoding="utf-8")
    (main_assets / "cab-main-start.sh").write_text(
        build_cab_main_start_sh(
            task_id=task.task_id,
            ports=list(task.ports) if task.has_mock_services else [],
            requires_browser=task.requires_browser,
        ),
        encoding="utf-8",
    )

    cli_bins: list[str] = []
    for mock in task.runtime_mocks:
        if mock.kind == "cli" and mock.bin_names and mock.port:
            for bin_name in mock.bin_names:
                (main_assets / bin_name).write_text(
                    build_cli_thin_wrapper(mock.port), encoding="utf-8"
                )
                cli_bins.append(f"/usr/local/bin/{bin_name}")

    # Stage ONLY public agent-visible task files (`workspace/`, `task.md`, `README.md`)
    ws_src = task.case_dir / "workspace"
    if ws_src.is_dir():
        shutil.copytree(
            ws_src,
            task_seed / "workspace",
            ignore=shutil.ignore_patterns(".DS_Store", "__pycache__", "*.pyc"),
        )
    shutil.copy2(task.case_dir / task.entrypoint, task_seed / "task.md")
    inputs_target = "/task/workspace" if ws_src.is_dir() else "/task"
    (task_seed / "README.md").write_text(
        f"task_id={task.task_id}\ninputs={inputs_target}\noutputs=/task/outputs\ntmp=/task/tmp\n",
        encoding="utf-8",
    )

    # Exclude `mock/` from main's Docker build context so mock runtime assets
    # cannot enter Docker build cache layers of `main`.
    (env_dir / ".dockerignore").write_text("mock\nmock/**\n", encoding="utf-8")

    dockerfile_tpl = (template_dir / "environment" / "Dockerfile").read_text(encoding="utf-8")
    workspace_copy_instruction = "\n".join(
        [
            "COPY task_seed/ /opt/cab_task_seed/",
            "RUN cp -a /opt/cab_task_seed/. /task/ \\",
            "    && chmod 0777 /task /task/outputs /task/tmp \\",
            "    && if [ -d /task/workspace ]; then chmod -R a+rX /task/workspace; fi",
        ]
    )
    (env_dir / "Dockerfile").write_text(
        dockerfile_tpl.format(
            cli_chmod_targets=" ".join(cli_bins),
            workspace_copy_instruction=workspace_copy_instruction,
        ),
        encoding="utf-8",
    )
    (env_dir / "docker-compose.yaml").write_text(
        build_docker_compose_yaml(task_id=task.task_id, has_mock=task.has_mock_services),
        encoding="utf-8",
    )

    verifier_token = secrets.token_urlsafe(32) if task.has_mock_services else ""

    if task.has_mock_services:
        mock_dir = env_dir / "mock"
        mock_runtime_root = mock_dir / "runtime"
        (mock_runtime_root / "tasks" / task.task_id).mkdir(parents=True, exist_ok=True)
        (mock_runtime_root / "private" / task.task_id).mkdir(parents=True, exist_ok=True)

        services_src = task.case_dir / "services"
        if services_src.is_dir():
            staged_services = mock_runtime_root / "tasks" / task.task_id / "services"
            shutil.copytree(
                services_src,
                staged_services,
                ignore=shutil.ignore_patterns(".DS_Store", "__pycache__", "*.pyc", "verify*.py"),
            )
            staged_start = staged_services / "start_services.sh"
            if staged_start.is_file() and task.task_id == "browser-mail-calendar-supplier-meeting-workbench-ui":
                txt = staged_start.read_text(encoding="utf-8")
                txt = txt.replace(
                    'mkdir -p "${WORKDIR}/tmp" "${WORKDIR}/outputs/mock_audit" "${WORKDIR}/outputs/mock_state"',
                    'OUTDIR="${BENCH_OUTPUT_DIR:-/var/lib/mocksvc/mock_outputs}"\nmkdir -p "${WORKDIR}/tmp" "${OUTDIR}/mock_audit" "${OUTDIR}/mock_state"',
                ).replace(
                    '--output-dir "${WORKDIR}/outputs"',
                    '--output-dir "${OUTDIR}"',
                ).replace(
                    'sleep 0.6\npython3 - <<\'PY\'\nimport json\nimport urllib.request\n\nwith urllib.request.urlopen("http://127.0.0.1:9200/health", timeout=3) as resp:\n    print(resp.read().decode())\nPY',
                    'python3 - <<\'PY\'\nimport time\nimport urllib.request\n\nfor _ in range(80):\n    try:\n        with urllib.request.urlopen("http://127.0.0.1:9200/health", timeout=2) as resp:\n            print(resp.read().decode())\n            break\n    except Exception:\n        time.sleep(0.25)\nelse:\n    raise SystemExit("workbench mock failed health check")\nPY',
                )
                staged_start.write_text(txt, encoding="utf-8")

        priv_src = task.case_dir / "private"
        if priv_src.is_dir():
            priv_dst = mock_runtime_root / "private" / task.task_id
            for fname in ("reactive_replies.json", "seed_overlay.json", "seed_broken_state.sh"):
                cand = priv_src / fname
                if cand.is_file():
                    shutil.copy2(cand, priv_dst / fname)
            mr_src = priv_src / "mock_runtime"
            if mr_src.is_dir():
                shutil.copytree(
                    mr_src,
                    priv_dst / "mock_runtime",
                    ignore=shutil.ignore_patterns(".DS_Store", "__pycache__", "*.pyc", "node_modules"),
                )

        remote_mock_case = f"/benchmark/runtime/tasks/{task.task_id}"
        remote_mock_private = f"/benchmark/runtime/private/{task.task_id}"
        mock_workdir = f"/var/lib/mocksvc/{task.task_id}"
        launch_env: dict[str, str] = {
            "BENCH_TASK_ID": task.task_id,
            "TASK_ID": task.task_id,
            "BENCH_TASK_DIR": remote_mock_case,
            "CONTAINER_TASK_DIR": remote_mock_case,
            "BENCH_PRIVATE_DIR": remote_mock_private,
            "CONTAINER_PRIVATE_DIR": remote_mock_private,
            "BENCH_RUNTIME_MOCKS_DIR": "/opt/mock_services",
            "BENCH_MOCK_ROOT": "/opt/mock_services",
            "BENCH_RUNTIME_MOCKS_JSON": json.dumps(
                [
                    {
                        "name": m.name,
                        "kind": m.kind,
                        "dir": m.install_path,
                        "port": m.port,
                        "health_path": m.health_path,
                        "bin_names": list(m.bin_names),
                        "bench_bin": m.bench_bin,
                        "isolate": m.isolate,
                        "isolation_model": m.isolation_model,
                    }
                    for m in task.runtime_mocks
                ],
                ensure_ascii=False,
            ),
            "BENCH_WORKDIR": mock_workdir,
            "CONTAINER_WORKDIR": mock_workdir,
            "BENCH_OUTPUT_DIR": "/var/lib/mocksvc/mock_outputs",
            "CONTAINER_OUTPUT_DIR": "/var/lib/mocksvc/mock_outputs",
        }
        for m in task.runtime_mocks:
            launch_env[_env_safe_key(m.name, "DIR")] = m.install_path
            if m.port is not None:
                launch_env[_env_safe_key(m.name, "PORT")] = str(m.port)
                launch_env[_env_safe_key(m.name, "URL")] = f"http://127.0.0.1:{m.port}"
            if m.health_path:
                launch_env[_env_safe_key(m.name, "HEALTH_PATH")] = m.health_path
            for ek, ev in m.env.items():
                launch_env[ek] = ev

        if (services_src / "start_services.sh").is_file():
            launch_command = f"bash {shlex.quote(remote_mock_case + '/services/start_services.sh')}"
        else:
            launch_command = _build_generated_runtime_mock_command(task)

        (mock_dir / "Dockerfile").write_text(build_mock_dockerfile(), encoding="utf-8")
        (mock_dir / "cab-tcp-proxy.py").write_text(CAB_TCP_PROXY_PY, encoding="utf-8")
        (mock_dir / "cab_mock_snapshot.py").write_text(CAB_MOCK_SNAPSHOT_PY, encoding="utf-8")
        (mock_dir / "cab-mock-start.py").write_text(CAB_MOCK_START_PY, encoding="utf-8")
        (mock_dir / "cab-mock-collect.py").write_text(CAB_MOCK_COLLECT_PY, encoding="utf-8")
        (mock_dir / ".verifier_token").write_text(verifier_token + "\n", encoding="utf-8")
        primary_mock_port = (
            task.host_published_port
            if task.host_published_port is not None
            else (task.ports[0] if task.ports else None)
        )
        (mock_dir / "cab_mock_spec.json").write_text(
            json.dumps(
                {
                    "task_id": task.task_id,
                    "ports": list(task.ports),
                    "primary_port": primary_mock_port,
                    "early_terminate": task.early_terminate,
                    "launch_env": launch_env,
                    "launch_command": launch_command,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    # 4. tests/ (baked into the isolated separate verifier image)
    tests_dir = dst / "tests"
    tests_dir.mkdir(parents=True, exist_ok=True)
    (tests_dir / "Dockerfile").write_text(build_verifier_dockerfile(), encoding="utf-8")
    shutil.copy2(template_dir / "tests" / "test.sh", tests_dir / "test.sh")
    os.chmod(tests_dir / "test.sh", 0o755)
    (tests_dir / "grade_harbor.py").write_text(GRADE_HARBOR_PY, encoding="utf-8")
    os.chmod(tests_dir / "grade_harbor.py", 0o755)

    if verifier_token:
        (tests_dir / ".verifier_token").write_text(verifier_token + "\n", encoding="utf-8")

    # Copy minimal upstream bench_core modules required by graders
    bc_dst = tests_dir / "bench_core"
    bc_src = repo_dir / "bench_core"
    bc_dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(bc_src / "__init__.py", bc_dst / "__init__.py")
    shutil.copy2(bc_src / "reward.py", bc_dst / "reward.py")
    (bc_dst / "llm_judge.py").write_text(
        _patch_mock_llm_judge((bc_src / "llm_judge.py").read_text(encoding="utf-8")),
        encoding="utf-8",
    )
    shutil.copytree(
        bc_src / "verifiers",
        bc_dst / "verifiers",
        ignore=shutil.ignore_patterns(".DS_Store", "__pycache__", "*.pyc"),
    )

    # Copy pristine case directory preserving upstream `<interface>/<platform>/<slug>` leaf names
    case_relpath = f"cases/{task.interface}/{task.platform}/{task.slug}"
    case_dst = tests_dir / case_relpath
    case_dst.mkdir(parents=True, exist_ok=True)
    for item_name in ("grader", "private", "workspace"):
        item_src = task.case_dir / item_name
        if item_src.is_dir():
            shutil.copytree(
                item_src,
                case_dst / item_name,
                ignore=shutil.ignore_patterns(".DS_Store", "__pycache__", "*.pyc", "node_modules"),
            )
    for fname in (task.entrypoint, task.rubric, "task.toml"):
        fsrc = task.case_dir / fname
        if fsrc.is_file():
            shutil.copy2(fsrc, case_dst / fname)
    run_sh = case_dst / task.test_script
    if run_sh.is_file():
        os.chmod(run_sh, 0o755)

    # Patch 1-line upstream box_cli schema mismatch in customs-tiered-approval-routing
    # where `box-bench state` emits `tasks[*].file_id` rather than `item_id`.
    if task.task_id == "cli-xfer-customs-tiered-approval-routing":
        vt_path = case_dst / "grader" / "verify_task.py"
        if vt_path.is_file():
            vt_txt = vt_path.read_text(encoding="utf-8")
            vt_txt = vt_txt.replace(
                'str(t.get("item_id") or "") in file_ids_in_folder',
                'str(t.get("item_id") or t.get("file_id") or "") in file_ids_in_folder',
            )
            vt_path.write_text(vt_txt, encoding="utf-8")

    # Vendor pure-Python `yaml` / `openpyxl` (+ `et_xmlfile`) into `tests/` when needed
    # by host-oriented graders so container verification remains 100% offline.
    grader_py_blob = "\n".join(
        p.read_text(encoding="utf-8", errors="ignore")
        for p in sorted((case_dst / "grader").rglob("*.py"))
    )
    vendor_mods: list[str] = []
    if "import yaml" in grader_py_blob:
        vendor_mods.append("yaml")
    if "import openpyxl" in grader_py_blob:
        vendor_mods.extend(["openpyxl", "et_xmlfile"])
    for mod_name in vendor_mods:
        mod = __import__(mod_name)
        mod_path = Path(mod.__file__).resolve()
        if mod_path.name == "__init__.py":
            shutil.copytree(
                mod_path.parent,
                tests_dir / mod_name,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.so", "*.pyd", "*.dylib"),
            )
        else:
            shutil.copy2(mod_path, tests_dir / mod_path.name)

    mock_urls: dict[str, str] = {}
    runtime_url_map: dict[str, str] = {}
    for m in task.runtime_mocks:
        if m.port is not None:
            safe = re.sub(r"[^A-Za-z0-9]+", "_", m.name).strip("_").upper()
            url = f"http://127.0.0.1:{m.port}"
            runtime_url_map[m.name] = url
            mock_urls[f"MOCK_SITE_URL_{safe}"] = url
    primary_url: str | None = None
    if task.host_published_port is not None:
        primary_url = f"http://127.0.0.1:{task.host_published_port}"
    elif len(runtime_url_map) == 1:
        primary_url = next(iter(runtime_url_map.values()))
    if primary_url:
        mock_urls["MOCK_SITE_URL"] = primary_url
        mock_urls["MOCK_URL"] = primary_url

    (tests_dir / "verifier_meta.json").write_text(
        json.dumps(
            {
                "task_id": task.task_id,
                "case_relpath": case_relpath,
                "entrypoint": task.entrypoint,
                "test_script": task.test_script,
                "rubric": task.rubric,
                "has_mock_services": task.has_mock_services,
                "uses_llm_judge": task.uses_llm_judge,
                "mock_urls": mock_urls,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    # 5. solution/ (uploaded ONLY for `-a oracle` verification runs)
    sol_dir = dst / "solution"
    sol_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(template_dir / "solution" / "solve.sh", sol_dir / "solve.sh")
    os.chmod(sol_dir / "solve.sh", 0o755)
    write_oracle_solution(task=task, repo_dir=repo_dir, solution_dir=sol_dir)

    return dst

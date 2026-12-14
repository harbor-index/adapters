"""Generate Harbor tasks from the AlgoWorlds release.

One Harbor task per playable algorithmic world: 216 of upstream's 240 (10 task
families x 4 workload levels x 3 hidden instances x {direct, mediated} tool
interfaces), without evidence_joined_routing, whose tools are broken in the
public release (see ``EXCLUDED_FAMILIES``).

Each task has two services. ``main`` is the agent's container and holds no
benchmark data. ``world-runtime`` serves the world's upstream tools over MCP
from upstream's own ``WorldSession`` and scores the binding decision with
upstream's ``score_decision``; after the agent phase that score is snapshotted
and graded in a separate verifier container. Agent-visible names (MCP server,
service host, instruction preamble) do not name the benchmark. The oracle
submits a decision reconstructed offline by ``oracle/solvers`` and verified
against the certified optimum.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

UPSTREAM_REPO_URL = "https://github.com/xzx34/AlgoWorlds"
UPSTREAM_COMMIT = "79ecea5c68842fc4f9716e82b94081f87d278aba"
TASK_ORG = "algoworlds"

# Agent-visible names: neutral, so the agent cannot tell which benchmark the
# world comes from (the public upstream release contains every answer).
RUNTIME_SERVICE = "world-runtime"
MCP_SERVER_NAME = "world"
MCP_URL = f"http://{RUNTIME_SERVICE}:8000/mcp"

# Exact model-API hosts only. The public release (instances and certificates)
# is served by github.com and could be republished on a package index, so
# neither code hosts nor package registries are reachable while the agent
# works. Agent installation runs before this policy applies, and Harbor adds
# the inference host of its built-in agents automatically; other endpoints can
# be added per run with --allow-agent-host.
DEFAULT_AGENT_ALLOWED_HOSTS = [
    "api.anthropic.com",
    "api.openai.com",
    "generativelanguage.googleapis.com",
    "openrouter.ai",
]

DIFFICULTY_BY_LEVEL = {"L1": "easy", "L2": "medium", "L3": "hard", "L4": "hard"}

# evidence_joined_routing is excluded from the dataset: at the pinned commit
# (also upstream HEAD) its information tools raise an uncaught ImportError
# (benchmark/cores/case_20_evidence_join/api.py imports
# ``canonical_source_documents``, which the public release's checker.py does not
# define), so no agent can play those 24 worlds; upstream's own
# `algoworlds evaluate` crashes on them. Only submission and scoring work, which
# is why the oracle still passes them. Reported upstream:
# https://github.com/xzx34/AlgoWorlds/issues/20. Per the adapter guide, tasks
# that cannot be reliably fixed are excluded, leaving 216 of 240 worlds.
EXCLUDED_FAMILIES = frozenset({"evidence_joined_routing"})

# Parity subset: for every remaining task family and workload level, hidden
# instance 1, alternating the tool interface by level, so all families, all 4
# levels and both interfaces are covered evenly: 36 worlds.
PARITY_INTERFACE_BY_LEVEL = {"L1": "direct", "L2": "mediated", "L3": "direct", "L4": "mediated"}


def in_dataset(world: dict[str, Any]) -> bool:
    return world["task_family_id"] not in EXCLUDED_FAMILIES


def in_parity_subset(world: dict[str, Any]) -> bool:
    return (
        in_dataset(world)
        and world["instance_index"] == 1
        and PARITY_INTERFACE_BY_LEVEL[world["workload_level"]] == world["tool_interface"]
    )


ADAPTER_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_DIR = Path(__file__).resolve().parent / "task-template"
EXPORT_SCRIPT = Path(__file__).resolve().parent / "upstream_export.py"
DECISIONS_DIR = ADAPTER_ROOT / "oracle" / "decisions"
DEFAULT_CACHE_DIR = Path.home() / ".cache" / "harbor-algoworlds"


def task_id_for(world_id: str) -> str:
    """``algoworlds/fleet_dispatch/L2/instance-3/mediated`` -> ``fleet-dispatch-l2-instance-3-mediated``."""
    _, family, level, instance, interface = world_id.split("/")
    raw = f"{family}-{level}-{instance}-{interface}".lower()
    return re.sub(r"[^a-z0-9]+", "-", raw).strip("-")


def _run(command: list[str], cwd: Path | None = None) -> str:
    """Run a command and return stdout; on failure, exit with its stderr."""
    completed = subprocess.run(command, capture_output=True, text=True, cwd=cwd)
    if completed.returncode != 0:
        raise SystemExit(
            f"command failed ({completed.returncode}): {' '.join(command)}\n{completed.stderr.strip()}"
        )
    return completed.stdout


_PLACEHOLDER = re.compile(r"\{([a-z0-9_]+)\}")

# task.toml values that are not inside a quoted TOML string.
_TOML_BARE_VALUES = {"instance_index", "cost_budget", "agent_timeout_sec", "agent_allowed_hosts"}


def _render(template: str, values: dict[str, str]) -> str:
    """Substitute ``{key}`` placeholders in one pass.

    Inserted values are never re-scanned, and braces that are not a known
    placeholder (e.g. Python f-strings in the template scripts) are left alone.
    """
    return _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), template)


def _toml_string(value: str) -> str:
    return json.dumps(value)[1:-1]


class AlgoworldsAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        *,
        split: str = "full",
        algoworlds_repo: Path | None = None,
        agent_timeout_sec: float = 3600.0,
        agent_network: str = "allowlist",
        agent_allowed_hosts: list[str] | None = None,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = set(task_ids) if task_ids else None
        if split not in ("full", "parity"):
            raise ValueError("split must be 'full' or 'parity'")
        self.split = split
        self.algoworlds_repo = algoworlds_repo
        self.agent_timeout_sec = agent_timeout_sec
        if agent_network not in ("allowlist", "public", "no-network"):
            raise ValueError("agent_network must be 'allowlist', 'public' or 'no-network'")
        # The world runtime is a compose service reached over the network, so
        # "no-network" means an allowlist holding only the runtime.
        self.agent_network = "allowlist" if agent_network == "no-network" else agent_network
        if agent_network == "no-network":
            agent_allowed_hosts = []
        hosts = agent_allowed_hosts if agent_allowed_hosts is not None else DEFAULT_AGENT_ALLOWED_HOSTS
        # The world runtime is another compose service; under an allowlist the
        # agent must still reach it.
        self.agent_allowed_hosts = [RUNTIME_SERVICE, *[h for h in hosts if h != RUNTIME_SERVICE]]

    # ------------------------------------------------------------------ upstream
    def _upstream_checkout(self) -> Path:
        if self.algoworlds_repo is not None:
            repo = Path(self.algoworlds_repo).resolve()
        else:
            repo = DEFAULT_CACHE_DIR / f"AlgoWorlds-{UPSTREAM_COMMIT[:12]}"
            if not (repo / ".git").is_dir():
                repo.parent.mkdir(parents=True, exist_ok=True)
                _run(["git", "clone", "--quiet", UPSTREAM_REPO_URL, str(repo)])
            # Always (re)checkout, so an interrupted clone cannot leave the
            # cache at the wrong revision.
            _run(["git", "-C", str(repo), "checkout", "--quiet", "--force", UPSTREAM_COMMIT])
        head = _run(["git", "-C", str(repo), "rev-parse", "HEAD"]).strip()
        if head != UPSTREAM_COMMIT:
            raise SystemExit(f"{repo} is at {head}, expected pinned commit {UPSTREAM_COMMIT}")
        return repo

    def _export_worlds(self, repo: Path) -> dict[str, Any]:
        output = _run([sys.executable, str(EXPORT_SCRIPT), str(repo)], cwd=repo)
        try:
            exported = json.loads(output)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"upstream export produced invalid JSON: {exc}") from exc
        if not exported.get("worlds"):
            raise SystemExit("upstream export returned no worlds")
        return exported

    @staticmethod
    def _load_decisions() -> dict[str, dict[str, Any]]:
        decisions: dict[str, dict[str, Any]] = {}
        paths = sorted(DECISIONS_DIR.glob("*.json"))
        if not paths:
            raise SystemExit(f"no oracle decisions found in {DECISIONS_DIR}")
        for path in paths:
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise SystemExit(f"cannot read oracle decisions {path}: {exc}") from exc
            if not isinstance(loaded, dict):
                raise SystemExit(f"{path}: expected an object mapping world ids to decisions")
            decisions.update(loaded)
        return decisions

    # ---------------------------------------------------------------- generation
    def _write_task(self, world: dict[str, Any], manifest_sha256: str, decision: dict[str, Any]) -> bool:
        """Write one task; return False if it exists and overwrite is off."""
        world_id = world["algorithmic_world_id"]
        task_id = task_id_for(world_id)
        task_dir = self.output_dir / task_id
        if task_dir.exists():
            if not self.overwrite:
                return False
            shutil.rmtree(task_dir)
        try:
            shutil.copytree(TEMPLATE_DIR, task_dir)
        except OSError as exc:
            raise SystemExit(f"cannot create task directory {task_dir}: {exc}") from exc

        values = {
            "world_id": world_id,
            "task_name": f"{TASK_ORG}/{task_id}",
            "description": (
                f"AlgoWorlds {world['task_family_name']}, {world['workload_level']}, "
                f"instance {world['instance_index']}, {world['tool_interface']} tool interface"
            ),
            "hidden_instance_id": world["hidden_instance_id"],
            "task_family_id": world["task_family_id"],
            "task_family_name": world["task_family_name"],
            "workload_level": world["workload_level"],
            "workload_level_lc": world["workload_level"].lower(),
            "instance_index": str(world["instance_index"]),
            "tool_interface": world["tool_interface"],
            "objective_sense": world["objective_sense"],
            "cost_budget": str(world["cost_budget"]),
            "difficulty": DIFFICULTY_BY_LEVEL[world["workload_level"]],
            "upstream_commit": UPSTREAM_COMMIT,
            "manifest_sha256": manifest_sha256,
            "agent_timeout_sec": f"{self.agent_timeout_sec:.1f}",
            "agent_network_mode": self.agent_network,
            "agent_allowed_hosts": json.dumps(self.agent_allowed_hosts),
            "mcp_url": MCP_URL,
            "mcp_server_name": MCP_SERVER_NAME,
            "runtime_service": RUNTIME_SERVICE,
            "submit_tool": world["submit_tool"],
            "decision_json": json.dumps(decision, sort_keys=True),
        }

        # Prompt text is inserted verbatim in a single pass, so braces inside
        # upstream's prompts are never treated as placeholders.
        instruction = (task_dir / "instruction.md").read_text(encoding="utf-8")
        instruction = _render(
            instruction,
            {
                "environment": world["environment_prompt"].rstrip("\n"),
                "request": world["user_request"].rstrip("\n"),
            },
        )
        (task_dir / "instruction.md").write_text(instruction, encoding="utf-8")

        toml_values = {
            key: value if key in _TOML_BARE_VALUES else _toml_string(value) for key, value in values.items()
        }
        toml_path = task_dir / "task.toml"
        toml_path.write_text(_render(toml_path.read_text(encoding="utf-8"), toml_values), encoding="utf-8")
        for relative in (
            "environment/runtime-server/world.json",
            "tests/verify.py",
            "solution/solve.sh",
        ):
            path = task_dir / relative
            path.write_text(_render(path.read_text(encoding="utf-8"), values), encoding="utf-8")
        if self.agent_network != "allowlist":
            text = toml_path.read_text(encoding="utf-8")
            text = re.sub(r"^allowed_hosts = .*\n", "", text, flags=re.MULTILINE)
            toml_path.write_text(text, encoding="utf-8")
        return True

    def run(self) -> None:
        repo = self._upstream_checkout()
        exported = self._export_worlds(repo)
        decisions = self._load_decisions()
        worlds = sorted(exported["worlds"], key=lambda w: task_id_for(w["algorithmic_world_id"]))
        worlds = [w for w in worlds if in_dataset(w)]
        if self.split == "parity":
            worlds = [w for w in worlds if in_parity_subset(w)]
        if self.task_ids is not None:
            known = {task_id_for(w["algorithmic_world_id"]) for w in worlds}
            unknown = sorted(self.task_ids - known)
            if unknown:
                raise SystemExit(
                    f"unknown task ids: {', '.join(unknown)} "
                    f"(the {', '.join(sorted(EXCLUDED_FAMILIES))} family is not part of the dataset)"
                )
            worlds = [w for w in worlds if task_id_for(w["algorithmic_world_id"]) in self.task_ids]
        if self.limit is not None:
            worlds = worlds[: self.limit]

        missing = [w["algorithmic_world_id"] for w in worlds if w["algorithmic_world_id"] not in decisions]
        if missing:
            raise SystemExit(
                f"{len(missing)} world(s) have no verified oracle decision in {DECISIONS_DIR}; "
                f"first: {missing[0]}. Build them with oracle/build_decisions.py."
            )

        self.output_dir.mkdir(parents=True, exist_ok=True)
        written = sum(
            self._write_task(world, exported["manifest_sha256"], decisions[world["algorithmic_world_id"]])
            for world in worlds
        )
        skipped = len(worlds) - written
        print(
            f"Wrote {written} AlgoWorlds task(s) to {self.output_dir}"
            + (f"; skipped {skipped} existing (use --overwrite to replace)" if skipped else "")
        )

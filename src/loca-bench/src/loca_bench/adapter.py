"""LOCA-bench -> Harbor adapter.

Reads the preset task configurations of a pinned LOCA-bench checkout and emits one
Harbor task per configuration. Prompts and grading code are used unmodified.
"""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

REPO_URL = "https://github.com/hkust-nlp/LOCA-bench.git"
REPO_COMMIT = "8b6fac49d9edd92922593e703b74ea255357c3ec"
CONTEXT_SIZES = ("8k", "16k", "32k", "64k", "96k", "128k", "256k")
TEMPLATE_DIR = Path(__file__).parent / "task-template"
TASK_DIR = "/loca/task"
WORKSPACE = f"{TASK_DIR}/agent_workspace"

# Parity subset: seed 42 of eight types that together use every simulated app and every
# workspace tool. A/B testing is left out because it is by far the slowest to start.
PARITY_SEED = 42
PARITY_TYPES = (
    "AcademicWarningS2LEnv",
    "ApplyPhDEmailS2LEnv",
    "CanvasArrangeExamS2LEnv",
    "FilterLowSellingProductsS2LEnv",
    "NhlB2bAnalysisS2LEnv",
    "PayableInvoiceCheckerS2LEnv",
    "SetConfCrDdlS2LEnv",
    "UpdateMaterialInventoryS2LEnv",
)

# Oracle solution of each task type.
SOLUTIONS = {
    "ABTestingS2LEnv": "ab_testing.py",
    "AcademicWarningS2LEnv": "academic_warning.py",
    "ApplyPhDEmailS2LEnv": "apply_phd_email.py",
    "CanvasArrangeExamS2LEnv": "canvas_arrange_exam.py",
    "CanvasListTestS2LEnv": "canvas_list_test.py",
    "CourseAssistantS2LEnv": "course_assistant.py",
    "ExcelMarketResearchS2LEnv": "excel_market_research.py",
    "FilterLowSellingProductsS2LEnv": "filter_low_selling_products.py",
    "MachineOperatingS2LEnv": "machine_operating.py",
    "NhlB2bAnalysisS2LEnv": "nhl_b2b_analysis.py",
    "PayableInvoiceCheckerS2LEnv": "payable_invoice_checker.py",
    "SetConfCrDdlS2LEnv": "set_conf_cr_ddl.py",
    "UpdateMaterialInventoryS2LEnv": "update_material_inventory.py",
    "WoocommerceNewWelcomeS2LEnv": "woocommerce_new_welcome.py",
    "WoocommerceStockAlertS2LEnv": "woocommerce_stock_alert.py",
}

# Generated files that the grader does not read and that are too large to copy to it.
NOT_GRADED = {"ABTestingS2LEnv": ["files", "bigquery_data.db"]}

# Seconds allowed for building and starting, for types that generate a lot of data.
SLOW_START = {"ABTestingS2LEnv": "5400.0"}

# Simulated apps. They hold the hidden state, so they run in the sidecar.
SERVICE_SERVERS = {
    "calendar",
    "canvas",
    "email",
    "google_cloud",
    "google_sheet",
    "snowflake",
    "woocommerce",
}

# Tools that only touch the agent's workspace. They run next to the agent.
VENV = "/opt/loca-tools/venv"
PYTHON = f"{VENV}/bin/python"
# Upstream's defaults for the terminal tool (gem/tools/mcp_server/config/terminal.yaml).
TERMINAL_COMMANDS = (
    "ls,cat,pwd,echo,cd,mkdir,touch,rm,cp,mv,find,grep,head,tail,wc,sort,uniq,diff,"
    "tree,chmod,stat,file,which,whoami,date,hostname,df,du,ps,env,history,clear,sed,"
    "awk,cut,tr,basename,dirname,realpath,md5sum,sha256sum,tar,gzip,gunzip,zip,unzip,"
    "less,more,python,wget,curl,ping,netstat,ifconfig,nslookup,traceroute,helm,"
    "kubectl,git"
)


def local_server(kind: str, params: dict) -> list[str]:
    """Command line of a workspace tool. Variables go through `env`."""
    match kind:
        case "claim_done":
            return [PYTHON, "/opt/loca-tools/claim_done/server.py"]
        case "excel":
            path = f"EXCEL_FILES_PATH={params['excel_files_path']}"
            return ["env", path, f"{VENV}/bin/excel-mcp-server", "stdio"]
        case "filesystem":
            return ["mcp-server-filesystem", params["workspace_path"]]
        case "memory":
            path = f"MEMORY_FILE_PATH={params['memory_file_path']}"
            return ["env", path, "mcp-server-memory"]
        case "pdf_tools":
            workspace = params["workspace_path"]
            temp = params.get("tempfile_dir", f"{workspace}/.pdf_tools_tempfiles")
            return [
                f"{VENV}/bin/pdf-tools-mcp",
                "--workspace_path",
                workspace,
                "--tempfile_dir",
                temp,
            ]
        case "python_execute":
            server = "/opt/loca-tools/python_execute/server.py"
            workspace = params["workspace_dir"]
            command = [PYTHON, server, "--workspace", workspace]
            return ["env", f"VIRTUAL_ENV={VENV}", *command]
        case "terminal":
            settings = {
                "ALLOWED_DIR": params.get("allowed_dir") or params["agent_workspace"],
                "ALLOWED_COMMANDS": TERMINAL_COMMANDS,
                "ALLOWED_FLAGS": params.get("allowed_flags", "all"),
                "MAX_COMMAND_LENGTH": params.get("max_command_length", "2048"),
                "COMMAND_TIMEOUT": params.get("command_timeout", "60"),
                "ALLOW_SHELL_OPERATORS": params.get("allow_shell_operators", "true"),
                "MAX_OUTPUT_LENGTH": "10240",
                "MAX_STDOUT_LENGTH": "8192",
                "MAX_STDERR_LENGTH": "2048",
            }
            variables = [f"{key}={value}" for key, value in settings.items()]
            return ["env", *variables, f"{VENV}/bin/cli-mcp-server"]
    raise ValueError(f"Unsupported tool server: {kind}")


@dataclass(frozen=True)
class LocaTask:
    env_name: str
    env_class: str
    env_params: dict
    mcp_servers: dict
    context_size: str

    @property
    def slug(self) -> str:
        name = self.env_name.removesuffix("S2LEnv").replace("PhD", "Phd")
        name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "-", name)
        return name.lower()

    @property
    def task_id(self) -> str:
        return f"loca-bench-{self.slug}-{self.context_size}-s{self.env_params['seed']}"

    @property
    def env_file(self) -> str:
        """Source file of the environment; one config names the package instead."""
        module = self.env_class.rsplit(".", 1)[0].split(".")
        if module[-2] == "envs":
            module.append(module[-1])
        return "/".join(module) + ".py"


class LOCABenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        overwrite: bool = False,
        limit: int | None = None,
        task_ids: list[str] | None = None,
        context_size: str = "256k",
        repo_dir: Path | None = None,
        split: str = "full",
    ):
        if context_size not in CONTEXT_SIZES:
            raise ValueError(f"context_size must be one of {CONTEXT_SIZES}")
        self.output_dir = Path(output_dir)
        self.overwrite = overwrite
        self.limit = limit
        self.task_ids = task_ids
        self.context_size = context_size
        self.split = split
        self.repo_dir = Path(repo_dir or Path.home() / ".cache/harbor-loca-bench/repo")

    def _checkout(self) -> None:
        if not (self.repo_dir / ".git").exists():
            self.repo_dir.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "clone", REPO_URL, str(self.repo_dir)], check=True)
        head = subprocess.run(
            ["git", "-C", str(self.repo_dir), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        if head != REPO_COMMIT:
            subprocess.run(
                ["git", "-C", str(self.repo_dir), "checkout", "--quiet", REPO_COMMIT],
                check=True,
            )

    def load_tasks(self) -> list[LocaTask]:
        path = self.repo_dir / f"task-configs/final_{self.context_size}_set_config.json"
        return [
            LocaTask(
                c["name"],
                c["env_class"],
                c["env_params"],
                c["mcp_servers"],
                self.context_size,
            )
            for c in json.loads(path.read_text())["configurations"]
        ]

    def _instruction(self, task: LocaTask) -> str:
        """Read TASK_INSTRUCTION without importing the benchmark."""
        tree = ast.parse((self.repo_dir / task.env_file).read_text())
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                getattr(t, "id", None) == "TASK_INSTRUCTION" for t in node.targets
            ):
                return ast.literal_eval(node.value)
        raise ValueError(f"No TASK_INSTRUCTION in {task.env_file}")

    @staticmethod
    def _mcp_toml(task: LocaTask) -> str:
        blocks = []
        for name, cfg in task.mcp_servers.items():
            if not cfg.get("enabled", True):
                continue
            kind = cfg["type"]
            lines = ["[[environment.mcp_servers]]", f"name = {json.dumps(name)}"]
            if kind in SERVICE_SERVERS:
                lines += [
                    'transport = "streamable-http"',
                    f'url = "http://loca-services:8000/{name}/mcp"',
                ]
            else:
                command, *args = (
                    part.replace("{agent_workspace}", WORKSPACE).replace(
                        "{task_workspace}", TASK_DIR
                    )
                    for part in local_server(kind, cfg.get("params") or {})
                )
                lines += [
                    'transport = "stdio"',
                    f"command = {json.dumps(command)}",
                    f"args = {json.dumps(args)}",
                ]
            blocks.append("\n".join(lines))
        return "\n\n".join(blocks)

    def generate(self, task: LocaTask) -> Path:
        out = self.output_dir / task.task_id
        if out.exists():
            if not self.overwrite:
                return out
            shutil.rmtree(out)
        shutil.copytree(
            TEMPLATE_DIR, out, ignore=shutil.ignore_patterns("__pycache__", "oracles")
        )
        # Byte for byte, so that both sides of the parity experiment send the same prompt.
        (out / "instruction.md").write_text(self._instruction(task))

        toml = (out / "task.toml").read_text()
        for key, value in {
            "@@TASK_ID@@": task.task_id,
            "@@SLUG@@": task.slug,
            "@@CONTEXT_SIZE@@": task.context_size,
            "@@SEED@@": str(task.env_params["seed"]),
            "@@MCP_SERVERS@@": self._mcp_toml(task),
            "@@EXCLUDE@@": json.dumps(NOT_GRADED.get(task.env_name, [])),
            "@@BUILD_TIMEOUT@@": SLOW_START.get(task.env_name, "1200.0"),
        }.items():
            toml = toml.replace(key, value)
        (out / "task.toml").write_text(toml)

        for dockerfile in out.rglob("Dockerfile"):
            text = dockerfile.read_text().replace("@@REPO_COMMIT@@", REPO_COMMIT)
            dockerfile.write_text(text)

        config = {
            "env_class": task.env_class,
            "env_params": task.env_params,
            "services": {
                name: cfg
                for name, cfg in task.mcp_servers.items()
                if cfg.get("enabled", True) and cfg["type"] in SERVICE_SERVERS
            },
        }
        for target in ("environment/loca-services", "tests"):
            path = out / target / "task_config.json"
            path.write_text(json.dumps(config, indent=2) + "\n")

        oracles = TEMPLATE_DIR / "solution" / "oracles"
        shutil.copy(oracles / SOLUTIONS[task.env_name], out / "solution/solve.py")
        for script in (out / "solution/solve.sh", out / "tests/test.sh"):
            script.chmod(0o755)
        return out

    def run(self) -> list[Path]:
        self._checkout()
        tasks = [t for t in self.load_tasks() if t.env_name in SOLUTIONS]
        if self.split == "parity":
            tasks = [
                t
                for t in tasks
                if t.env_name in PARITY_TYPES and t.env_params["seed"] == PARITY_SEED
            ]
        if self.task_ids:
            known = {t.task_id: t for t in tasks}
            missing = [i for i in self.task_ids if i not in known]
            if missing:
                raise ValueError(f"Unknown task ids: {missing}")
            tasks = [known[i] for i in self.task_ids]
        if self.limit is not None:
            tasks = tasks[: self.limit]
        self.output_dir.mkdir(parents=True, exist_ok=True)
        return [self.generate(t) for t in tasks]

import json
import shutil
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from .protocol import CLI_HEADER, HEADER

TEMPLATE = Path(__file__).with_name("task-template")
CONFIG = (TEMPLATE / "task.toml").read_text(encoding="utf8")
REV = "fc24a7a51d4ca2647fd8df70bb7400988f44061c"


@contextmanager
def upstream_modules(src):
    names = {"make_images", "validator", "prompts"}

    def relevant():
        return [name for name in sys.modules if name.split(".")[0] in names]

    saved = {name: sys.modules.pop(name) for name in relevant()}
    sys.path.insert(0, str(src))
    try:
        yield
    finally:
        sys.path.pop(0)
        for name in relevant():
            sys.modules.pop(name)
        sys.modules.update(saved)


@dataclass
class RailboundAdapter:
    source: Path
    output_dir: Path
    task_ids: list[str]
    overwrite: bool = False

    cli: bool = False
    cli_provider: str = "openai"

    def run(self):
        src = self.source.resolve()
        revision = subprocess.check_output(
            ["git", "-C", str(src), "rev-parse", "HEAD"], text=True
        ).strip()
        if revision != REV:
            raise ValueError(f"Expected upstream {REV}, got {revision}")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        with upstream_modules(src):
            for slug in self.task_ids:
                if slug not in {f"eh-{n:04d}" for n in range(1, 201)}:
                    raise ValueError(f"Invalid Hard200 task ID: {slug}")
                out = self.output_dir / slug
                config = CONFIG.replace("{slug}", slug)
                if self.cli:
                    # Only the CLI variant needs agent installation and API access.
                    host = {
                        "openai": "api.openai.com",
                        "bedrock": "bedrock-mantle.us-east-1.api.aws",
                    }[self.cli_provider]
                    config = config.replace(
                        '[environment]\nnetwork_mode = "no-network"',
                        f'[environment]\nnetwork_mode = "allowlist"\nallowed_hosts = ["{host}"]',
                    )
                if out.is_symlink():
                    raise ValueError(f"Refusing symlink: {out}")
                if out.exists():
                    if not self.overwrite:
                        raise FileExistsError(out)
                    manifest = out / "task.toml"
                    if (
                        not manifest.is_file()
                        or manifest.is_symlink()
                        or manifest.read_text() != config
                    ):
                        raise ValueError(f"Not a generated task: {out}")
                with TemporaryDirectory(dir=self.output_dir) as tmp:
                    staged, backup = Path(tmp) / "new", Path(tmp) / "old"
                    generate(src, staged, slug, config, self.cli)
                    if out.exists():
                        out.rename(backup)
                    try:
                        staged.rename(out)
                    except OSError:
                        if backup.exists():
                            backup.rename(out)
                        raise


def write(path, text):
    path.write_text(text, encoding="utf8", newline="\n")
    if path.suffix == ".sh":
        path.chmod(0o755)


def generate(src, out, slug, config, cli, *, split="extended-hard/hard"):
    from make_images.render import render
    from prompts import initial_prompt
    from validator import validate

    rel = Path(split) / (slug.upper() + ".json")
    question = src / "levels" / rel
    answer = src / "solutions" / rel
    level = json.loads(question.read_bytes())
    if not validate(level, answer.read_text(encoding="utf8"))["success"]:
        raise ValueError(f"Invalid oracle: {slug}")
    env, tests, sol = [out / s for s in ("environment", "tests", "solution")]
    for path in (env, tests, sol):
        path.mkdir(parents=True)
    write(out / "task.toml", config)
    prompt = (TEMPLATE / "instruction.md").read_text().strip()
    body = prompt.format(prompt=initial_prompt(level, mode="image_rules"))
    write(
        out / "instruction.md",
        CLI_HEADER + body.split("\n\n", 1)[1] if cli else HEADER + body,
    )
    render(level, env / "board.png")
    dockerfile = (TEMPLATE / "environment" / "Dockerfile").read_text()
    if cli:
        dockerfile = dockerfile.replace(
            "WORKDIR /app",
            """RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates nodejs npm git ripgrep curl && npm install -g @openai/codex@0.118.0 && codex --version
WORKDIR /app""",
        )
    write(env / "Dockerfile", dockerfile)
    shutil.copyfile(answer, sol / "answer.json")
    write(sol / "solve.sh", (TEMPLATE / "solution" / "solve.sh").read_text())
    shutil.copyfile(question, tests / "level.json")
    shutil.copyfile(Path(__file__).with_name("grade.py"), tests / "grade.py")
    shutil.copyfile(src / "LICENSE", tests / "LICENSE")
    shutil.copytree(
        src / "validator",
        tests / "validator",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    write(tests / "test.sh", (TEMPLATE / "tests" / "test.sh").read_text())
    write(tests / "Dockerfile", (TEMPLATE / "tests" / "Dockerfile").read_text())

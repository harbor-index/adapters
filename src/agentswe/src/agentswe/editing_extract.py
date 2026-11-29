import importlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

# Run by editing.py as a script, in a Python without site-packages (python -I -S): an installed `harbor` package
# would hide each task tree's own `harbor` package, as upstream's control_runtime.py notes. Writes the Builder task
# a task's one-stop generates, from its rendered tree and stand-in run inputs, and prints its job config path.
STAND_IN_TOKEN = "@controller-token@"
STAND_IN_SESSION = "@builder-session@"


def submission(run: Path) -> Path:
    workspace = run / "builder_workspace" / "submission"
    workspace.mkdir(parents=True)
    return workspace


def provider(run: Path, name: str) -> Path:
    path = run / name
    path.write_text("", encoding="utf-8")
    return path


def deeptutor(one_stop, run: Path, public: Path, controller, image: str) -> Path:
    return one_stop.write_builder_task(run_dir=run, public=public, workspace=submission(run), controller=controller,
                                       provider_config=provider(run, "builder_broker_provider.toml"))


def aider(one_stop, run: Path, public: Path, controller, image: str) -> Path:
    return one_stop.builder_config(run, public, submission(run), controller,
                                   provider(run, "builder_broker_provider.toml"))


def openwiki(one_stop, run: Path, public: Path, controller, image: str) -> Path:
    """The evaluator's offline dependency tree and Node runtime are stand-ins here; the Builder task mounts them."""
    (public / "input" / "repository" / "package.json").write_text("{}\n", encoding="utf-8")
    modules = run / "stand-in-node-modules"
    (modules / "typescript" / "bin").mkdir(parents=True)
    (modules / "typescript" / "bin" / "tsc").write_text("", encoding="utf-8")
    node = one_stop.ROOT / ".runtime" / "node-v22.12.0-linux-x64" / "bin"
    node.mkdir(parents=True)
    (node / "node").write_text("", encoding="utf-8")
    return one_stop.stage_builder_task(run, public, submission(run), controller,
                                       provider(run, "builder_direct_provider.toml"), image, modules)


def deepcode(one_stop, run: Path, public: Path, controller, image: str) -> Path:
    workspace = submission(run)
    worktree = one_stop.prepare_builder_worktree(public, run / "builder_workspace" / "worktree")
    return one_stop.stage_builder_task(run_dir=run, public=public, workspace=workspace, builder_worktree=worktree,
                                       lifecycle=controller, provider=provider(run, "builder_provider.toml"),
                                       image=image)


WRITERS = {"deeptutor": deeptutor, "aider": aider, "openwiki": openwiki, "deepcode": deepcode}


def main() -> None:
    tree, key, run, max_dev_rounds, image = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), int(sys.argv[4]), \
        sys.argv[5]
    sys.path[:0] = [str(tree / "harbor"), str(tree)]
    one_stop = importlib.import_module("formal_one_stop")
    public = run / "builder_public_package"
    (public / "input" / "repository").mkdir(parents=True)
    (public / "input" / "repository" / "README.md").write_text("stand-in a0\n", encoding="utf-8")
    controller = SimpleNamespace(pilot_not_formal=False, readiness_profile=None, socket_path=run / "controller.sock",
                                 token=STAND_IN_TOKEN, socket_session_id=STAND_IN_SESSION,
                                 max_dev_rounds=max_dev_rounds)
    controller.controller = SimpleNamespace(readiness_profile=None, max_dev_rounds=max_dev_rounds)
    config = WRITERS[key](one_stop, run, public, controller, image)
    print(json.dumps({"config": str(config), "socket": str(controller.socket_path)}))


if __name__ == "__main__":
    main()

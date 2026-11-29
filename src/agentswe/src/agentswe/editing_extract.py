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


def deeptutor(one_stop, run: Path, public: Path, controller) -> Path:
    workspace = run / "builder_workspace" / "submission"
    workspace.mkdir(parents=True)
    provider = run / "builder_broker_provider.toml"
    provider.write_text("", encoding="utf-8")
    return one_stop.write_builder_task(run_dir=run, public=public, workspace=workspace, controller=controller,
                                       provider_config=provider)


WRITERS = {"deeptutor": deeptutor}


def main() -> None:
    tree, key, run = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
    sys.path[:0] = [str(tree / "harbor"), str(tree)]
    one_stop = importlib.import_module("formal_one_stop")
    public = run / "builder_public_package"
    (public / "input" / "repository").mkdir(parents=True)
    (public / "input" / "repository" / "README.md").write_text("stand-in a0\n", encoding="utf-8")
    controller = SimpleNamespace(pilot_not_formal=False, readiness_profile=None, socket_path=run / "controller.sock",
                                 token=STAND_IN_TOKEN, socket_session_id=STAND_IN_SESSION)
    config = WRITERS[key](one_stop, run, public, controller)
    print(json.dumps({"config": str(config), "socket": str(controller.socket_path)}))


if __name__ == "__main__":
    main()

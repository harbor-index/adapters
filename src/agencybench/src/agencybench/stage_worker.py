"""Private grading process. Launched only by the networkless Docker sidecar."""
import base64
import contextlib
import io
import json
import shutil
from pathlib import Path
import sys
import tarfile

from .controller import ScenarioController
from .registry import SCENARIO_BY_TASK_ID
from .sandbox_io import clear_directory
from .verifier import require_container


def pack(root: Path) -> str:
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as archive:
        archive.add(root, arcname=".")
    return base64.b64encode(data.getvalue()).decode("ascii")


def unpack(payload: str, root: Path) -> None:
    clear_directory(root)
    with tarfile.open(fileobj=io.BytesIO(base64.b64decode(payload, validate=True)), mode="r:gz") as archive:
        count = total = 0
        for item in archive:
            count += 1
            total += item.size
            if count > 20000 or total > 128 * 1024**2:
                raise ValueError("Stage workspace exceeds limits")
            if Path(item.name).is_absolute() or ".." in Path(item.name).parts:
                raise ValueError("Unsafe stage entry")
            if item.issym() or item.islnk():
                # Never materialize or follow links across the grading boundary.
                continue
            if not (item.isfile() or item.isdir()):
                raise ValueError("Unsafe stage entry")
            target = root / item.name
            if item.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(item) as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            target.chmod(0o755 if item.mode & 0o111 else 0o644)


class InvalidWorkspace(Exception):
    pass


class Bridge:
    def __init__(self, stages_dir):
        self.stages_dir = stages_dir

    def send(self, *, workspace, **request):
        if request["attempt"] == 1:
            # Publish completed stages before the next agent turn, so an
            # outer Harbor timeout cannot discard them.
            marker = self.stages_dir / "active_stage"
            marker.write_text(request["subtask"])
            print(json.dumps({"checkpoint": pack(self.stages_dir)}), file=sys.__stdout__, flush=True)
            marker.unlink()
        print(json.dumps(dict(request, workspace=pack(workspace))), file=sys.__stdout__, flush=True)
        reply = json.loads(sys.stdin.readline())
        try:
            unpack(reply["workspace"], workspace)
        except (ValueError, tarfile.TarError, EOFError, FileExistsError,
                NotADirectoryError, IsADirectoryError) as exc:
            raise InvalidWorkspace from exc
        return reply["output"]


def main():
    require_container()
    spec = SCENARIO_BY_TASK_ID[sys.argv[1]]
    with contextlib.redirect_stdout(sys.stderr):
        controller = ScenarioController(
            spec=spec, upstream_scenario_dir=Path("/opt/scenario"),
            run_root=Path("/tmp/trial"), max_attempts=int(sys.argv[2]),
        )
        try:
            result = controller.run(Bridge(controller.stages_dir))
        except InvalidWorkspace:
            print(json.dumps({"invalid_workspace": True}), file=sys.__stdout__, flush=True)
            return
    print(json.dumps({"stages": pack(result.stages_dir)}), flush=True)


if __name__ == "__main__":
    main()

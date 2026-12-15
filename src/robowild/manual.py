"""Open a local Python console for a running record session on the GPU host."""

import code
import json
import sys
import time
from pathlib import Path


class Session:
    def __init__(self, root):
        self.root = root
        self.workspace = Path((root / "workspace.txt").read_text())
        self.scene = json.loads((root / "scene.json").read_text())

    def call(self, tool, **kwargs):
        request = self.root / "next.json"
        response = self.root / "response.json"
        if request.exists() or (self.root / "finished").exists():
            raise RuntimeError("Request pending or session ended")
        response.unlink(missing_ok=True)
        data = {
            "tool": tool,
            **({"actions": kwargs["actions"]} if tool == "step" else {"args": kwargs}),
        }
        tmp = self.root / "next.tmp"
        tmp.write_text(json.dumps(data, allow_nan=False))
        tmp.replace(request)
        deadline = time.monotonic() + 180
        while not response.exists():
            if (self.root / "finished").exists():
                return
            if time.monotonic() > deadline:
                raise TimeoutError(
                    "Check the worker logs before issuing another command"
                )
            time.sleep(0.1)
        result = json.loads(response.read_text())
        if tool == "get_scene_state":
            self.scene = result
        elif tool == "step":
            self.scene = result.get("scene_state")
        return result


if __name__ == "__main__":
    session = Session(Path(sys.argv[1]).resolve())
    print("Read", session.workspace / "API.md")
    code.interact(
        banner="Use s.scene, s.workspace and s.call(tool, **args). Finish with s.call('done').",
        local={"s": session},
    )

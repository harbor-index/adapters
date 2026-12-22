"""Open a local Python console for a running record session on the GPU host."""

import code
import json
import sys
import time
from pathlib import Path


def export_prompts(destination, camera_count):
    """Run inside the pinned simulator environment, before starting the coding agent."""
    from robowild_harness.runtime.batch import _attempt_prompt, _developer_instructions

    if camera_count < 1:
        raise ValueError("No initial RGB images")
    images = tuple(Path(f"/workspace/initial-{i}.png") for i in range(camera_count))
    prompts = {
        backend: {
            "developer": _developer_instructions(backend),
            "attempt": _attempt_prompt(1, 1, images, failed=False, backend=backend),
        }
        for backend in ("codex", "claude")
    }
    Path(destination).write_text(json.dumps(prompts))


def public_workspace(workspace):
    """Archive only the three public trees prepared for this embodiment."""
    from io import BytesIO
    import tarfile

    data = BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz", compresslevel=1) as archive:
        for name in ("sdk", "dependencies", "robot"):
            tree = workspace / name
            if not tree.is_dir() or tree.is_symlink():
                raise ValueError(f"Missing public workspace tree: {name}")
            for path in tree.rglob("*"):
                if path.is_symlink() or not (path.is_file() or path.is_dir()):
                    raise ValueError(
                        "Unexpected link or special file in public workspace"
                    )
                if "__pycache__" not in path.parts:
                    archive.add(
                        path, arcname=path.relative_to(workspace), recursive=False
                    )
    return data.getvalue()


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
        if isinstance(result, dict) and "rejection" in result:
            return result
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


def serve(root, call):
    """Expose one ordered stream of public tools to the host-side Harbor agent."""
    request = root / "request.json"
    (root / "ready").touch()
    while True:
        while not request.exists():
            time.sleep(0.1)
        item = json.loads(request.read_text())
        request.unlink()
        tool, args = item["tool"], item["args"]
        result = call(tool, **args)
        if tool in ("done", "agent_exit"):
            # Keep the native result private until after the agent exits.
            return
        tmp = root / "reply.tmp"
        tmp.write_text(json.dumps(result, allow_nan=False))
        tmp.replace(root / "reply.json")


def send_packet(channel, value, files=None):
    """Split RGB-D observations and long action sequences below the 1 MiB item limit."""
    header = json.dumps(value, allow_nan=False).encode()
    files = files or {}
    payload = header + b"".join(files.values())
    size = 512 * 1024
    channel.put((len(header), [(k, len(v)) for k, v in files.items()], len(payload)))
    for offset in range(0, len(payload), size):
        channel.put(payload[offset : offset + size])


def receive_packet(channel, timeout):
    import queue

    header, names, total = channel.get(timeout=timeout)
    buf = bytearray()
    try:
        while len(buf) < total:
            buf.extend(channel.get(timeout=60))
    except queue.Empty as exc:
        raise TimeoutError("Incomplete robot message") from exc
    files = {}
    pos = header
    for name, n in names:
        files[name] = bytes(buf[pos : pos + n])
        pos += n
    if pos != total or len(buf) != total:
        raise ValueError("Inconsistent robot message")
    return json.loads(buf[:header]), files

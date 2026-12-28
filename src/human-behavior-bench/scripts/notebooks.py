"""Access versioned notebooks, verifying their exact raw bytes before loading code."""
import ast
import hashlib
import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from urllib.request import urlopen

from human_behavior_bench.adapter import PACKAGE


def load_pinned(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    for category, source in json.loads((PACKAGE / "sources.json").read_text()).items():
        path = directory / f"{category}.ipynb"
        if path.exists():
            raw = path.read_bytes()
        else:
            with urlopen(source["url"], timeout=90) as response:
                raw = response.read()
        if hashlib.sha256(raw).hexdigest() != source["sha256"]:
            raise ValueError(f"Checksum mismatch for {path}")
        if not path.exists():
            path.write_bytes(raw)
        cells = ["".join(cell["source"]) for cell in json.loads(raw)["cells"]]
        # Evaluate only the pinned pure helper cell and the one-case function.
        # Supply a fresh stateless chat on each attempt. The bridge runs outside Kaggle.
        ns = {"json": json, "kbench": SimpleNamespace(chats=SimpleNamespace(new=lambda _: nullcontext()))}
        exec(compile(cells[2], str(path), "exec"), ns)
        definition = ast.parse(cells[4])
        function = definition.body[0]
        function.decorator_list.clear()
        exec(compile(definition, str(path), "exec"), ns)
        cases = json.loads(ast.parse(cells[3]).body[0].value.args[0].value)
        yield category, cells, cases, ns, ns[function.name]

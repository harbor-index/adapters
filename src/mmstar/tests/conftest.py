import base64
import importlib.util
import io
import sys
from pathlib import Path

from PIL import Image

TEMPLATE_TESTS = Path(__file__).parents[1] / "src" / "mmstar" / "task-template" / "tests"


def jpeg_b64(size=(4, 4), mode="RGB") -> str:
    buf = io.BytesIO()
    Image.new(mode, size).convert("RGB").save(buf, format="JPEG")
    return base64.b64encode(buf.getvalue()).decode()


def write_tsv(path: Path, rows: list[dict]) -> Path:
    cols = ["index", "question", "answer", "category", "l2_category", "bench", "image"]
    lines = ["\t".join(cols)]
    for row in rows:
        q = '"' + row["question"].replace('"', '""') + '"'
        lines.append("\t".join([row["index"], q, row["answer"], row["category"], row["l2_category"], row["bench"], row["image"]]))
    path.write_text("\n".join(lines) + "\n")
    return path


def verifier_module():
    spec = importlib.util.spec_from_file_location("mmstar_verifier", TEMPLATE_TESTS / "evaluate.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["mmstar_verifier"] = module
    spec.loader.exec_module(module)
    return module

"""Integrity of scoring inputs from the recorded git archive, independent of local HEAD."""
import hashlib
from pathlib import Path


def fingerprint(root: Path) -> str:
    digest = hashlib.sha256()
    for name in ("description.json", "eval_task.py",
                 "source/evaluate_equation.py", "source/equation.parquet",
                 "workspace/evaluate_equation.py", "workspace/equation.parquet"):
        base = root / name
        if base.is_symlink():
            raise ValueError("Scoring assets must be regular files")
        if base.is_file():
            digest.update(name.encode() + b"\0")
            digest.update(hashlib.sha256(base.read_bytes()).digest())
    return digest.hexdigest()


def check_sources(scenario: str, root: Path) -> None:
    if fingerprint(root) != PINS[scenario]:
        raise ValueError(f"Upstream scoring inputs differ from the pinned revision: {scenario}")


# GAIR-NLP/AgencyBench ec65324be69e81bd4fe394ef6a86d48b8fa5da56
PINS = {
    "Backend/scenario1": "07224bd6d9c1095d863c4b65eeab545c921b44ca1665287d42aa699b2425349a",
    "Backend/scenario2": "30a27944ce67639ce29f6e301614c3f4727f73b3e0d3815a75b298224b5c1542",
    "Backend/scenario3": "3c166edc451db3d5718b47b24e9626212790ca1f4618e3fb2dac60ad2c6f462f",
    "Code/scenario1": "3b6b29429d3c73347cffc8da5a4e5c5ddd80aa3615f3de509b45db530ffb7ef0",
    "Code/scenario6": "4a882fa85fbcec8622b2a09dee5fecc973cc7ebf450c1c81824342c99ea5f0dc",
    "Code/scenario7": "a55bb9ea0af51ad29bb170a7e818b3170981c5078fea44e5881c848a9c982226",
    "MCP/scenario2": "ac65460c077dd8393723b6241fc6bc72bf39efef652f76c74c6e22cc0c7ae80a",
    "Research/scenario2": "020af30a8267828212e101259bf271449dab688a7e0020b31bfd0feb25c08439",
    "Research/scenario3": "539e0101bbf76b18a2d556685910e4ce7451013ca1dcb2d7455ca324ab1a0ce3"
}

"""
Utilities and dataset indexing for Robust-KBench.
"""

from pathlib import Path
from typing import Any, Dict, List

PACKAGE_ROOT = Path(__file__).parent
RAW_DATA_DIR = PACKAGE_ROOT / "raw_data"
TASKS_DIR = RAW_DATA_DIR / "tasks"
HIGHLIGHTED_DIR = RAW_DATA_DIR / "highlighted"
ORACLES_DIR = PACKAGE_ROOT / "oracles"

# Fixed list of 13 curated operator/pass pairs:
# (task_dir_name, pass_type, oracle_source: "HL" | "SELF")
CURATED_TASKS = [
    ("layernorm", "forward", "HL"),
    ("llama_ffw", "forward", "HL"),
    ("llama_rmsnorm", "forward", "HL"),
    ("mnist_conv_relu_pool", "forward", "HL"),
    ("mnist_cross_entropy", "forward", "HL"),
    ("mnist_cross_entropy", "backward", "HL"),
    ("mnist_linear", "forward", "HL"),
    ("mnist_linear", "backward", "HL"),
    ("mnist_linear_relu", "forward", "HL"),
    ("mnist_linear_relu", "backward", "HL"),
    ("mnist_pool", "forward", "SELF"),
    ("mnist_pool", "backward", "HL"),
    ("resnet_block", "forward", "HL"),
]

MNIST_POOL_FWD_OLD = "    def __init__(self):\n"
MNIST_POOL_FWD_NEW = "    def __init__(self, kernel_size: int = 2):\n"


def get_available_tasks() -> List[Dict[str, Any]]:
    """Return all 13 curated Robust-KBench task specifications."""
    available: List[Dict[str, Any]] = []

    for td, ptype, oracle_src in CURATED_TASKS:
        td_path = TASKS_DIR / td
        func_file = td_path / f"func_{ptype}.py"
        conf_file = td_path / f"config_{ptype}.json"

        if oracle_src == "HL":
            golden_kernel = HIGHLIGHTED_DIR / td / ptype / "kernel.cu"
        else:
            golden_kernel = ORACLES_DIR / td / ptype / "kernel.cu"

        if not func_file.is_file() or not conf_file.is_file() or not golden_kernel.is_file():
            raise FileNotFoundError(
                f"Missing required files for {td}__{ptype}: "
                f"func={func_file.is_file()}, conf={conf_file.is_file()}, oracle={golden_kernel.is_file()}"
            )

        available.append({
            "task_id": f"{td}__{ptype}",
            "task_name": td,
            "pass_type": ptype,
            "oracle_source": oracle_src,
            "func_path": func_file,
            "config_path": conf_file,
            "golden_kernel_path": golden_kernel,
        })

    return available


def patch_func_source(task_id: str, func_text: str) -> str:
    """Apply upstream bug fixes needed for specific tasks (e.g. mnist_pool__forward)."""
    if task_id == "mnist_pool__forward":
        if MNIST_POOL_FWD_NEW in func_text:
            return func_text
        count = func_text.count(MNIST_POOL_FWD_OLD)
        if count != 1:
            raise RuntimeError(
                f"Expected 1 match for mnist_pool__forward patch, found {count}"
            )
        return func_text.replace(MNIST_POOL_FWD_OLD, MNIST_POOL_FWD_NEW)
    return func_text

import ast
import base64
import importlib.util
import random
import re
import sys
from io import BytesIO
from pathlib import Path

import numpy as np
import yaml

UPSTREAM = Path(__file__).parent / "upstream"
TEMPLATE_TESTS = Path(__file__).parents[1] / "src" / "mmmu_pro" / "task-template" / "tests"


def load_functions(path: Path, names: set[str], namespace: dict) -> dict:
    """Exec only the named top-level functions of an upstream file."""
    tree = ast.parse(path.read_text())
    body = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    missing = names - {node.name for node in body}
    assert not missing, f"not found upstream: {missing}"
    exec(compile(ast.Module(body=body, type_ignores=[]), str(path), "exec"), namespace)
    return namespace


def upstream_infer(mode: str) -> dict:
    prompt_config = yaml.safe_load((UPSTREAM / "prompts.yaml").read_text())[mode]
    namespace = {"re": re, "ast": ast, "base64": base64, "BytesIO": BytesIO, "prompt_config": prompt_config}
    return load_functions(
        UPSTREAM / "infer_gpt.py",
        {"replace_images_tokens", "parse_options", "construct_prompt", "mmmu_doc_to_text",
         "origin_mmmu_doc_to_visual", "vision_mmmu_doc_to_visual", "encode_pil_image", "make_interleave_content"},
        namespace,
    )


def upstream_eval() -> dict:
    return load_functions(
        UPSTREAM / "evaluate.py",
        {"parse_multi_choice_response", "get_multi_choice_info"},
        {"random": random, "np": np},
    )


def verifier_module():
    spec = importlib.util.spec_from_file_location("mmmu_pro_verifier", TEMPLATE_TESTS / "evaluate.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["mmmu_pro_verifier"] = module
    spec.loader.exec_module(module)
    return module

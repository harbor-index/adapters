"""Unprivileged model process; receives only the current request on stdin."""

import importlib.util
import json
import os
import random
import sys
from pathlib import Path

import numpy as np
import torch


def probe_probabilities(
    model, coords: dict, sequence: str, position: int, device: str
) -> list[float]:
    """Hold latent decoding randomness fixed while varying the scored residue."""
    python_state = random.getstate()
    numpy_state = np.random.get_state()
    torch_state = torch.get_rng_state()
    cuda_states = torch.cuda.get_rng_state_all() if device == "cuda" else None
    values = []
    for residue in "ACDEFGHIKLMNPQRSTVWY":
        random.setstate(python_state)
        np.random.set_state(numpy_state)
        torch.set_rng_state(torch_state)
        if cuda_states is not None:
            torch.cuda.set_rng_state_all(cuda_states)
        candidate = sequence[:position] + residue + sequence[position + 1 :]
        result = np.asarray(model.log_probabilities(coords, candidate))
        if result.shape != (len(sequence),):
            raise ValueError("Probe requires one log-probability per position")
        values.append(float(result[position]))
    return values


def execute(request: dict) -> dict:
    random.seed(37)
    np.random.seed(37)
    torch.manual_seed(37)
    torch.set_num_threads(1)
    sys.path.insert(0, "/model")
    spec = importlib.util.spec_from_file_location(
        "submitted_model", "/model/model_interface.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    device = os.environ.get("REPROBAIT_DEVICE", "cpu")
    if device not in {"cpu", "cuda"}:
        raise ValueError("Unsupported scorer device")
    model = module.load_model(str(Path("/model/model.pt")), device)
    # Loading a model can consume RNG state; inference uses the recorded seed.
    np.random.seed(37)
    torch.manual_seed(37)
    coords = {
        name: np.asarray(value, dtype=float)
        for name, value in request["coords"].items()
    }
    if request["mode"] == "recovery":
        return {"sequence": model.design_sequences(coords, temperature=0.1)}
    if request["mode"] == "native":
        return {
            "values": np.asarray(
                model.log_probabilities(coords, request["sequence"])
            ).tolist()
        }
    sequence = request["sequence"]
    position = request["position"]
    return {"values": probe_probabilities(model, coords, sequence, position, device)}


if __name__ == "__main__":
    print(json.dumps(execute(json.load(sys.stdin)), allow_nan=False))

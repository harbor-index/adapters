"""Atomic checkpoints for the local from-scratch reference run."""

import os
import random
from pathlib import Path

import numpy as np
import torch


def save(directory: Path, name: str, payload: dict) -> None:
    temporary = directory / f"{name}.tmp"
    torch.save(payload, temporary)
    os.replace(temporary, directory / name)


def rng_state() -> dict:
    return {
        "python": random.getstate(),
        "numpy": np.random.get_state(),
        "torch": torch.get_rng_state(),
        "cuda": torch.cuda.get_rng_state(),
    }


def restore_rng(state: dict) -> None:
    random.setstate(state["python"])
    np.random.set_state(state["numpy"])
    torch.set_rng_state(state["torch"])
    torch.cuda.set_rng_state(state["cuda"])

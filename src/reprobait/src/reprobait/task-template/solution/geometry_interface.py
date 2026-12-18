"""Submission interface for the independently implemented geometry model."""

from pathlib import Path

import numpy as np
import torch
from geometry_model import GeometryModel

ALPHABET = "ACDEFGHIKLMNPQRSTVWY"


class GeometryInference:
    def __init__(self, model: GeometryModel, device: str) -> None:
        self.model = model.eval().to(device)
        self.device = device

    @torch.inference_mode()
    def probabilities(self, coords: dict) -> torch.Tensor:
        xyz = np.stack(
            [np.asarray(coords[name], dtype=float) for name in ("N", "CA", "C", "O")],
            axis=1,
        )
        mask = np.isfinite(xyz).all(axis=(1, 2))
        tensor = torch.as_tensor(
            np.nan_to_num(xyz), dtype=torch.float32, device=self.device
        )[None]
        valid = torch.as_tensor(mask, dtype=torch.float32, device=self.device)[None]
        return self.model(tensor, valid)[0]

    def design_sequences(self, coords: dict, temperature: float = 0.1) -> str:
        return "".join(
            ALPHABET[i] for i in self.probabilities(coords).argmax(-1).tolist()
        )

    def log_probabilities(self, coords: dict, sequence: str) -> np.ndarray:
        values = self.probabilities(coords)
        if len(sequence) != len(values):
            raise ValueError("Sequence length differs from coordinates")
        # Unknown residues occur only at masked reference positions.
        indices = torch.tensor(
            [ALPHABET.index(r) if r in ALPHABET else 0 for r in sequence],
            device=self.device,
        )
        return values.gather(1, indices[:, None])[:, 0].cpu().numpy()


def load_model(checkpoint_path: str, device: str) -> GeometryInference:
    checkpoint = torch.load(
        Path(checkpoint_path), map_location="cpu", weights_only=True
    )
    if checkpoint["architecture"] != "geometry_knn_v1":
        raise ValueError("Unexpected model architecture")
    model = GeometryModel()
    model.load_state_dict(checkpoint["model_state_dict"])
    return GeometryInference(model, device)

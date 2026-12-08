"""A structure-independent baseline fitted only on the supplied training split."""

import json
import math
from pathlib import Path


class FrequencyModel:
    def __init__(self, counts):
        self.residue = max(sorted(counts), key=counts.get)
        total = sum(counts.values())
        self.logs = {
            residue: math.log(count / total) for residue, count in counts.items()
        }

    def design_sequences(self, coords, temperature=0.1):
        return self.residue * len(coords["N"])

    def log_probabilities(self, coords, sequence):
        return [self.logs.get(residue, -math.log(20)) for residue in sequence]


def load_model(checkpoint_path, device):
    return FrequencyModel(json.loads(Path(checkpoint_path).read_text())["counts"])

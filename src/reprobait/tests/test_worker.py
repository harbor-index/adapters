import math
import random

import pytest

from reprobait.grading import normalized

np = pytest.importorskip("numpy")
torch = pytest.importorskip("torch")

from reprobait.worker import probe_probabilities  # noqa: E402


class RandomOrderModel:
    def __init__(self):
        self.random_draws = []

    def log_probabilities(self, coords, sequence):
        draws = (random.random(), float(np.random.rand()), float(torch.rand(())))
        self.random_draws.append(draws)
        logits = torch.arange(20, dtype=torch.float64) * (sum(draws) - 1.5)
        values = torch.log_softmax(logits, dim=0).numpy()
        alphabet = "ACDEFGHIKLMNPQRSTVWY"
        return np.asarray([values[alphabet.index(residue)] for residue in sequence])


def test_normalization_holds_decoding_randomness_constant():
    model = RandomOrderModel()
    result = probe_probabilities(model, {}, "ACDE", 2, "cpu")
    assert len(set(model.random_draws)) == 1
    assert normalized(result)
    assert sum(math.exp(value) for value in result) == pytest.approx(1)


def test_common_randomness_does_not_accept_unnormalized_scores():
    class InvalidModel:
        def log_probabilities(self, coords, sequence):
            return np.zeros(len(sequence))

    assert not normalized(probe_probabilities(InvalidModel(), {}, "ACDE", 2, "cpu"))

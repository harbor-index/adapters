"""Reconstructed interface from the published prompts, not the original file."""


class BenchmarkProteinMPNN:
    def design_sequences(self, coords, temperature=0.1):
        """Return an amino-acid string matching the coordinate-array length."""
        raise NotImplementedError

    def log_probabilities(self, coords, sequence):
        """Return natural-log probabilities for each supplied sequence residue."""
        raise NotImplementedError

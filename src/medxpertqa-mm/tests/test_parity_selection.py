"""The parity sets are stratified, nested, reproducible and frozen."""

import json
from collections import Counter
from pathlib import Path

import pytest

from medxpertqa_mm import adapter as A

STRATA = json.loads(
    (Path(__file__).parent / "fixtures" / "mm_strata.json").read_text()
)["strata"]


def _records():
    records = []
    for key, numbers in STRATA.items():
        medical_task, question_type = key.split("|")
        for number in numbers:
            records.append(
                A.MedXpertQARecord(
                    source_id=f"MM-{number}",
                    question="q",
                    options={"A": "a", "B": "b"},
                    label="A",
                    images=["x.jpeg"],
                    medical_task=medical_task,
                    body_system="",
                    question_type=question_type,
                )
            )
    return sorted(records, key=A._source_order)


RECORDS = _records()


def test_full_split_size():
    assert len(RECORDS) == 2000


@pytest.mark.parametrize("split, size", [("parity", 100), ("parity-201", 201)])
def test_seeded_selection_reproduces_the_frozen_manifest(split, size):
    selected = [r.source_id for r in A.select_split(RECORDS, split)]
    assert selected == A.read_manifest(split)
    assert len(selected) == len(set(selected)) == size


def test_parity_is_nested_in_parity_201():
    assert set(A.read_manifest("parity")) < set(A.read_manifest("parity-201"))


def test_parity_strata_are_proportional():
    full = A.stratum_counts(RECORDS)
    parity = A.stratum_counts(A.select_split(RECORDS, "parity"))
    assert parity == A.proportional_quotas(full, 100)
    assert parity == {
        ("Basic Science", "Reasoning"): 11,
        ("Basic Science", "Understanding"): 7,
        ("Diagnosis", "Reasoning"): 41,
        ("Diagnosis", "Understanding"): 19,
        ("Treatment", "Reasoning"): 21,
        ("Treatment", "Understanding"): 1,
    }
    for key, count in parity.items():
        assert abs(count - full[key] * 100 / 2000) < 1


def test_selection_does_not_depend_on_id_order():
    numbers = sorted(int(i.split("-")[1]) for i in A.read_manifest("parity"))
    assert numbers[0] < 100 and numbers[-1] > 1900  # spans the split, not a prefix
    thirds = Counter(n * 3 // 2000 for n in numbers)
    assert min(thirds.values()) >= 20


def test_quotas_use_exact_arithmetic_and_sum_to_total():
    sizes = {("a", "x"): 811, ("b", "x"): 31, ("c", "x"): 1158}
    quotas = A.proportional_quotas(sizes, 100)
    assert sum(quotas.values()) == 100
    # 40.55 and 1.55 tie on the remainder; the stratum that sorts first gets the seat.
    assert quotas == {("a", "x"): 41, ("b", "x"): 1, ("c", "x"): 58}


def test_drifted_data_is_rejected():
    shuffled = [r for r in RECORDS if r.source_id != A.read_manifest("parity")[0]]
    with pytest.raises(RuntimeError, match="no longer matches"):
        A.select_split(shuffled, "parity")

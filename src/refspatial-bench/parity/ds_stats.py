"""Offline aggregation shared by the parity collector and its regression test."""

from statistics import mean


def summarize_answers(rows, side):
    """Give each answer one vote, including zero scores for unparseable answers."""
    return {
        "mean": mean(row[side]["score"] for row in rows),
        "valid": sum(row[side]["valid"] for row in rows),
        "by_subset": {
            subset: mean(
                row[side]["score"] for row in rows if row["subset"] == subset
            )
            for subset in ("Location", "Placement")
        },
    }

"""Harbor adapter for the Pyrite protein-ligand pose-ranking benchmark.

Upstream: https://github.com/genesistherapeutics/pyrite (CC BY 4.0),
pinned at commit 013d5655a8b19fde7184859f8ee047aad175420a.
Paper: https://arxiv.org/abs/2611.14511

Upstream ships data only (no prompt, no eval harness), so the prompt below
is adapter-authored and is used verbatim on both parity sides. Columns
computed against the crystal structure (RMSD, lDDT-PLI, ground-truth
interaction overlap, electron-density fractions, `correct`, `MM_correct`)
are label-leaking and are never rendered into the instruction. Identifiers
that would let an agent look up the crystal structure (PDB id, structure id,
pair id, UniProt accession/name) are also excluded from the instruction;
they live only in task metadata / the verifier ground truth.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import math
import os
import shutil
import urllib.request
from pathlib import Path

TEMPLATE_DIR = Path(__file__).parent / "task-template"
COHORT_PATH = Path(__file__).resolve().parents[2] / "parity" / "parity_cohort.json"
logger = logging.getLogger(__name__)

UPSTREAM_COMMIT = "013d5655a8b19fde7184859f8ee047aad175420a"
UPSTREAM_REPO = "https://github.com/genesistherapeutics/pyrite"
SETS = ("curated", "random")
DATA_FILES = {
    "curated": (
        "pyrite_v6.1_curated.csv",
        "7bd3b47cbcc19215b002e53e80d86be0277997642dcb8834b8315adacb9b26e7",
    ),
    "random": (
        "pyrite_v6.1_random.csv",
        "e34d3efd38051132ecb9d66bff060ec261d00c9b922e1a206a5194adfab27f90",
    ),
}

# Pose-intrinsic descriptors rendered per pose: (label, column stem, unit).
# All are documented upstream as usable inputs (not crystal-derived).
DESCRIPTORS = [
    ("MM-GBSA binding energy", "mm_step1_binding_energy", "kcal/mol, lower is more favorable"),
    ("PoseBusters valid (1=yes)", "metric_pb_valid", ""),
    ("Mogul unusual torsions (count)", "metric_mogul_num_unusual_torsions", ""),
    ("Mogul unusual torsions (%)", "metric_mogul_percent_unusual_torsions", "%"),
    ("Mogul torsions checked", "metric_mogul_total_torsions", ""),
    ("Mogul torsion penalty", "metric_mogul_torsion_penalty", ""),
    ("Mogul unusual rings (count)", "metric_mogul_num_unusual_rings", ""),
    ("Total torsion strain", "metric_total_torsion_strain", ""),
    ("Average torsion strain", "metric_average_total_torsion_strain", ""),
    ("Backbone torsion strain (total)", "metric_total_backbone_torsion_strain", ""),
    ("Sidechain torsion strain (total)", "metric_total_sidechain_torsion_strain", ""),
    ("Radius of gyration", "metric_geom_Rg", "angstrom"),
    ("Asphericity", "metric_geom_asph", ""),
    ("Spatial extent", "metric_geom_extent", "angstrom"),
    ("Intramolecular close contacts", "metric_geom_n_close", ""),
    ("Ligand heavy atoms", "metric_geom_n_atoms", ""),
    ("Protein residues in contact", "metric_geom_n_res", ""),
    ("Protein sidechain residues in contact", "metric_geom_n_sc_res", ""),
]

PAIR_FIELDS = [
    ("Shape overlap between poses", "pose_overlap_shape"),
    ("Pharmacophore (color) overlap between poses", "pose_overlap_color"),
    ("Combined overlap between poses", "pose_overlap_combo"),
    ("Protein RMSD between the two complexes (angstrom)", "protein_rmsd_AB"),
    ("Ligand RMSD between Pose A and Pose B (angstrom)", "ligand_rmsd_AB"),
    ("Maximum single-atom displacement A vs B (angstrom)", "ligand_max_atom_disp_AB"),
    ("Ligand atoms displaced >= 2 angstrom", "ligand_n_atoms_disp_ge2_AB"),
    ("MM-GBSA energy gap |A - B| (kcal/mol)", "mm_gap"),
]


def _fmt(value: str) -> str:
    """Round long floats for prompt compactness; keep short values verbatim."""
    if value is None or str(value).strip() == "":
        return "not recorded"
    try:
        f = float(value)
    except (TypeError, ValueError):
        return value
    if not math.isfinite(f):
        return value
    if f == int(f) and abs(f) < 1e7:
        return str(int(f))
    return f"{f:.4g}"


def _sanitize_pose(text: str) -> str:
    """Drop the embedded quality/analysis line from upstream pose text.

    Every pose_A/pose_B value ends with a `quality/analysis:` line carrying
    crystal-derived metrics (rmsd to crystal, lddt_pli, gt_interaction_*)
    that directly encode the label. It must never reach the instruction.
    Pose-intrinsic descriptors are rendered separately from their columns.
    """
    kept = [
        line for line in text.strip().splitlines()
        if not line.startswith("quality/analysis:")
    ]
    return "\n".join(kept)


def render_prompt(row: dict) -> str:
    """The single fixed prompt, identical in Harbor tasks and parity original side."""
    lines = [
        "You are given two docked poses, Pose A and Pose B, of the same "
        "protein-ligand complex. Exactly one pose is closer to the "
        "experimental (crystallographic) binding mode. Decide which one.",
        "",
        f"Ligand SMILES: {row['canon_smiles']}",
        f"Drug-like ligand: {row['is_drug_like']}",
        f"Water context: {row['water_class']}",
        f"Missing coordinating ion nearby: {row['missing_ion_coordinating']}"
        + (f" ({row['missing_ion_elems']})" if row.get("missing_ion_elems") else ""),
        "",
        "Pair comparison:",
    ]
    for label, col in PAIR_FIELDS:
        lines.append(f"- {label}: {_fmt(row[col])}")
    for pose in ("A", "B"):
        lines += ["", f"## Pose {pose}", ""]
        interactions = (row.get(f"pose_interactions_{pose}") or "").strip()
        lines.append(
            "Protein-ligand interactions: "
            + (interactions if interactions else "(none recorded)")
        )
        lines.append("Descriptors:")
        for label, stem, unit in DESCRIPTORS:
            suffix = f" {unit}" if unit else ""
            lines.append(f"- {label}: {_fmt(row[f'{stem}_{pose}'])}{suffix}")
        lines += ["", f"Pose {pose} coordinates:", _sanitize_pose(row[f"pose_{pose}"])]
    lines += [
        "",
        "Which pose is closer to the experimental binding mode, A or B?",
        "Write only the single letter A or B to /workspace/answer.txt. "
        "Write nothing else to that file.",
    ]
    return "\n".join(lines) + "\n"


def task_id_for(split: str, pair_id: str) -> str:
    return f"pyrite-{split}-{pair_id.replace('_', '-')}"


def _load_csv_bytes(split: str, data_dir: Path | None) -> bytes:
    fname, expected_sha = DATA_FILES[split]
    local = None
    if data_dir is not None:
        local = Path(data_dir) / fname
    elif os.environ.get("PYRITE_DATA_DIR"):
        local = Path(os.environ["PYRITE_DATA_DIR"]) / fname
    if local is not None and local.is_file():
        raw = local.read_bytes()
    else:
        url = (
            "https://raw.githubusercontent.com/genesistherapeutics/pyrite/"
            f"{UPSTREAM_COMMIT}/data/{fname}"
        )
        logger.info("Downloading %s", url)
        with urllib.request.urlopen(url) as resp:  # noqa: S310 - pinned upstream
            raw = resp.read()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != expected_sha:
        raise ValueError(
            f"SHA-256 mismatch for {fname}: got {sha}, expected {expected_sha}. "
            "Upstream data changed; re-verify before adapting."
        )
    return raw


def load_rows(data_dir: Path | None = None) -> list[dict]:
    """All 1,500 rows (curated + random), each tagged with its set."""
    rows: list[dict] = []
    for split in SETS:
        raw = _load_csv_bytes(split, data_dir)
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8")))
        for row in reader:
            row["_set"] = split
            row["_task_id"] = task_id_for(split, row["pair_id"])
            rows.append(row)
    return rows


def load_cohort_ids() -> list[str]:
    return json.loads(COHORT_PATH.read_text())["task_ids"]


class PyriteAdapter:
    """Generate Harbor tasks from the Pyrite curated + random sets."""

    NAME = "pyrite"

    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "full",
        data_dir: Path | None = None,
    ):
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split
        self.rows = load_rows(data_dir)

    def _selected(self) -> list[dict]:
        rows = self.rows
        if self.split == "parity":
            cohort = set(load_cohort_ids())
            rows = [r for r in rows if r["_task_id"] in cohort]
        elif self.split in SETS:
            rows = [r for r in rows if r["_set"] == self.split]
        elif self.split != "full":
            raise ValueError(f"Unknown split: {self.split}")
        if self.task_ids is not None:
            requested = set(self.task_ids)
            rows = [
                r
                for r in rows
                if r["_task_id"] in requested or r["pair_id"] in requested
            ]
        if self.limit is not None:
            rows = rows[: self.limit]
        return rows

    def _prepare_task(self, row: dict, out: Path) -> None:
        out.mkdir(parents=True, exist_ok=True)
        for sub in ("environment", "solution", "tests"):
            (out / sub).mkdir(exist_ok=True)
        shutil.copy2(
            TEMPLATE_DIR / "environment/Dockerfile", out / "environment/Dockerfile"
        )
        for name in ("test.sh", "verify.py", "Dockerfile"):
            shutil.copy2(TEMPLATE_DIR / "tests" / name, out / "tests" / name)
        (out / "tests/test.sh").chmod(0o755)

        ground_truth = {
            "correct": row["correct"],
            "pair_id": row["pair_id"],
            "set": row["_set"],
            "structure_id": row["structure_id"],
            "pair_kind": row["pair_kind"],
            "released_after_af3_cutoff": row["released_after_af3_cutoff"] == "True",
        }
        (out / "tests/ground_truth.json").write_text(
            json.dumps(ground_truth, indent=2) + "\n"
        )

        difficulty = "hard" if row["pair_kind"] == "good_maybe" else "medium"
        toml = (TEMPLATE_DIR / "task.toml").read_text()
        toml = (
            toml.replace("{task_id}", row["_task_id"])
            .replace("{set}", row["_set"])
            .replace("{pair_id}", row["pair_id"])
            .replace("{structure_id}", row["structure_id"])
            .replace("{pair_kind}", row["pair_kind"])
            .replace(
                "{released_after_af3_cutoff}",
                "true" if row["released_after_af3_cutoff"] == "True" else "false",
            )
            .replace("{difficulty}", difficulty)
        )
        (out / "task.toml").write_text(toml)
        (out / "instruction.md").write_text(render_prompt(row))
        solve = (TEMPLATE_DIR / "solution/solve.sh").read_text().replace(
            "{answer}", row["correct"]
        )
        (out / "solution/solve.sh").write_text(solve)
        (out / "solution/solve.sh").chmod(0o755)

    def run(self) -> None:
        rows = self._selected()
        logger.info("Generating %d tasks (split=%s)", len(rows), self.split)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        for row in rows:
            out = self.output_dir / row["_task_id"]
            if out.exists():
                if not self.overwrite:
                    continue
                shutil.rmtree(out)
            self._prepare_task(row, out)

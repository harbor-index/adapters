import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from nmrarena import upstream
from nmrarena.prompt import RESPONSE_PATH, render_instruction

TEMPLATE_DIR = Path(__file__).parent / "task-template"
ORACLE_DELIMITER = "END_OF_REFERENCE_RESPONSE"
DIFFICULTIES = ("easy", "medium", "hard")
EXPECTED_TASK_COUNT = 105


@dataclass(frozen=True)
class Exclusion:
    task_id: str
    reason: str


@dataclass(frozen=True)
class Molecule:
    compound_class: str
    quintile: int
    record: dict

    @property
    def task_id(self) -> str:
        name = self.compound_class.removeprefix("cls_").replace("_", "-")
        return f"{name}-q{self.quintile}"


def reference_response(smiles: str) -> str:
    """The reference structure written in the answer format of the original prompt."""
    return json.dumps({"candidates": [{"rank": 1, "smiles": smiles}]})


class NMRArenaAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        upstream_dir: Path | None = None,
    ):
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.upstream = upstream.load(upstream_dir)
        self.parsing = upstream.module("nmrarena_parsing", self.upstream.parsing_source)
        self.matching = upstream.module("nmrarena_matching", self.upstream.matching_source)
        self.exclusions: list[Exclusion] = []
        self.written: list[str] = []
        self.difficulty = self._difficulty()

    def _difficulty(self) -> dict[str, str]:
        """Thirds of the original complexity score over all 105 molecules, simplest third easy."""
        ordered = sorted(self._molecules(), key=lambda molecule: (molecule.record["n_complex"], molecule.task_id))
        size = len(ordered)
        return {
            molecule.task_id: DIFFICULTIES[min(index * len(DIFFICULTIES) // size, len(DIFFICULTIES) - 1)]
            for index, molecule in enumerate(ordered)
        }

    def _molecules(self) -> list[Molecule]:
        return [
            Molecule(compound_class, int(float(key)), record)
            for compound_class, key, record in self.upstream.records()
        ]

    def _exclusion_reason(self, molecule: Molecule) -> str | None:
        """Why no answer can score on this molecule under the original matching, or None if the reference does."""
        truth = molecule.record["smiles"]
        parsed = self.parsing.parse_candidates(reference_response(truth), n=self.parsing.NUM_CANDIDATES)
        if self.matching.hit_rank(truth, parsed["candidates"]) == 1:
            return None
        return f"the reference SMILES {truth!r} does not match itself after the original parsing and canonicalization"

    def _selected(self) -> list[Molecule]:
        molecules = self._molecules()
        if self.task_ids:
            known = {molecule.task_id for molecule in molecules}
            missing = sorted(set(self.task_ids) - known)
            if missing:
                raise ValueError(f"Unknown task ids: {', '.join(missing)}")
            molecules = [molecule for molecule in molecules if molecule.task_id in self.task_ids]
        selected = []
        for molecule in molecules:
            reason = self._exclusion_reason(molecule)
            if reason is None:
                selected.append(molecule)
            else:
                self.exclusions.append(Exclusion(molecule.task_id, reason))
        if self.limit is not None:
            selected = selected[: self.limit]
        return selected

    def _write_task(self, molecule: Molecule) -> None:
        task_dir = self.output_dir / molecule.task_id
        if task_dir.exists():
            if not self.overwrite:
                return
            shutil.rmtree(task_dir)
        self.written.append(molecule.task_id)
        shutil.copytree(TEMPLATE_DIR, task_dir, ignore=shutil.ignore_patterns("__pycache__"))
        record = molecule.record
        llm_track = self.upstream.llm_track

        (task_dir / "instruction.md").write_text(
            render_instruction(llm_track.system_prompt(), llm_track.build_user_prompt(record)),
            encoding="utf-8",
        )

        task_toml = (task_dir / "task.toml").read_text(encoding="utf-8")
        for key, value in {
            "task_id": molecule.task_id,
            "difficulty": self.difficulty[molecule.task_id],
            "compound_class": molecule.compound_class,
            "complexity": repr(float(record["n_complex"])),
            "compound_id": record["compound_id"],
            "upstream_commit": upstream.COMMIT,
            "response_path": RESPONSE_PATH,
        }.items():
            task_toml = task_toml.replace("{" + key + "}", value)
        (task_dir / "task.toml").write_text(task_toml, encoding="utf-8")

        solve = task_dir / "solution" / "solve.sh"
        solve.write_text(
            solve.read_text(encoding="utf-8")
            .replace("{response_path}", RESPONSE_PATH)
            .replace("{delimiter}", ORACLE_DELIMITER)
            .replace("{reference_response}", reference_response(record["smiles"])),
            encoding="utf-8",
        )

        tests_dir = task_dir / "tests"
        test_sh = tests_dir / "test.sh"
        test_sh.write_text(
            test_sh.read_text(encoding="utf-8").replace("{response_path}", RESPONSE_PATH),
            encoding="utf-8",
        )
        # The original parsing and matching code, copied verbatim out of the pinned notebooks.
        scorer_dir = tests_dir / "upstream"
        scorer_dir.mkdir()
        (scorer_dir / "llm_track_parsing.py").write_text(self.upstream.parsing_source, encoding="utf-8")
        (scorer_dir / "analysis_matching.py").write_text(self.upstream.matching_source, encoding="utf-8")
        shutil.copy2(self.upstream.root / "LICENSE", scorer_dir / "LICENSE")
        (scorer_dir / "SOURCE").write_text(
            f"{upstream.REPO_URL} at commit {upstream.COMMIT}.\n"
            f"llm_track_parsing.py: code cells {list(upstream.PARSING_CELLS)} of {upstream.LLM_TRACK_PATH}, unmodified.\n"
            f"analysis_matching.py: functions {list(upstream.MATCHING_FUNCTIONS)} of {upstream.ANALYSIS_PATH}, "
            "unmodified, after an import header.\n",
            encoding="utf-8",
        )
        (tests_dir / "reference.json").write_text(
            json.dumps(
                {
                    "task": molecule.task_id,
                    "compound_id": record["compound_id"],
                    "smiles": record["smiles"],
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

    def run(self) -> list[str]:
        if self.limit is not None and self.limit < 1:
            raise ValueError(f"--limit must be at least 1, got {self.limit}")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        molecules = self._selected()
        task_ids = [molecule.task_id for molecule in molecules]
        duplicates = sorted({task_id for task_id in task_ids if task_ids.count(task_id) > 1})
        if duplicates:
            raise ValueError(f"Duplicate task ids would overwrite each other: {', '.join(duplicates)}")
        # The self-match check depends on the RDKit build, so a full run must not quietly publish fewer tasks.
        if self.task_ids is None and self.limit is None and len(molecules) != EXPECTED_TASK_COUNT:
            reasons = "; ".join(f"{exclusion.task_id}: {exclusion.reason}" for exclusion in self.exclusions)
            raise ValueError(f"Expected {EXPECTED_TASK_COUNT} tasks, got {len(molecules)}. Excluded: {reasons}")
        for molecule in molecules:
            self._write_task(molecule)
        return task_ids

import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from fukuyamabench import upstream
from fukuyamabench.prompt import RESPONSE_PATH, render_instruction

TEMPLATE_DIR = Path(__file__).parent / "task-template"
DIFFICULTY = {"A": "medium", "B": "hard", "C": "hard"}
ORACLE_DELIMITER = "END_OF_REFERENCE_RESPONSE"


@dataclass(frozen=True)
class Exclusion:
    case_id: str
    reason: str


def reference_response(ground_truth_pathway: list[dict]) -> str:
    """The reference pathway written in the output format of the original prompt.

    A step whose reference lists several molecules as one SMILES entry cannot be written as one
    `product_smiles` string, because the original splits that string on ".". Such a step uses the
    `products` list, which the original's extraction also accepts.
    """
    steps = []
    last = len(ground_truth_pathway)
    for index, step in enumerate(ground_truth_pathway, start=1):
        products = step["products"]
        entry: dict = {"step_id": index}
        if any("." in smiles for smiles in products):
            entry["products"] = products
        else:
            entry["product_smiles"] = ".".join(products)
        entry["is_terminal"] = index == last
        steps.append(entry)
    return "## Result\n\n```json\n" + json.dumps(steps, indent=2) + "\n```\n"


class FukuyamaBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        upstream_dir: Path | None = None,
        include_unscorable: bool = False,
    ):
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.include_unscorable = include_unscorable
        self.upstream = upstream.load(upstream_dir)
        self.exclusions: list[Exclusion] = []

    @staticmethod
    def task_id(case_id: str) -> str:
        return case_id.lower()

    def _score(self, sample: dict, response: str) -> dict:
        """One response scored by the original evaluator, as the generated verifier scores it."""
        result = {
            "model": "reference",
            "sample_size": 1,
            "results": [
                {
                    "case_id": sample["case_id"],
                    "ground_truth_pathway": sample["ground_truth_pathway"],
                    "predictions": [
                        {"k": 1, "model_response": response, "error": None}
                    ],
                }
            ],
        }
        return self.upstream.evaluator.evaluate_results(
            result, True, str(self.upstream.mechanisms_dir), [1]
        )

    def _exclusion_reason(self, sample: dict) -> str | None:
        """Why no answer can pass this case under the original evaluator, or None if the reference passes."""
        evaluation = self._score(
            sample, reference_response(sample["ground_truth_pathway"])
        )
        if evaluation["metrics"]["pass@1_exact_match"] == 1.0:
            return None
        evaluator = self.upstream.evaluator
        pathway = sample["ground_truth_pathway"]
        comparison = evaluation["case_evaluations"][0]["k_evaluations"][0][
            "pathway_comparison"
        ]
        failed = []
        for match in comparison["checkpoint_matches"]:
            if match["match"]:
                continue
            causes = []
            for step_id in match["equivalent_steps"]:
                step = pathway[step_id - 1]
                labeled = evaluator.get_step_products_with_labels(step, None)
                _, error = evaluator.compare_step_products(
                    step["products"], labeled, True
                )
                causes.append(f"step {step_id} {error}")
            failed.append(f"checkpoint {match['checkpoint']} ({', '.join(causes)})")
        return "the reference pathway cannot pass the original evaluator: " + "; ".join(
            failed
        )

    def _selected(self) -> list[dict]:
        samples = self.upstream.runner.load_pathway_data(
            str(self.upstream.mechanisms_dir)
        )
        if self.task_ids:
            wanted = {self.task_id(task_id) for task_id in self.task_ids}
            known = {self.task_id(sample["case_id"]) for sample in samples}
            missing = sorted(wanted - known)
            if missing:
                raise ValueError(f"Unknown task ids: {', '.join(missing)}")
            samples = [s for s in samples if self.task_id(s["case_id"]) in wanted]
        selected = []
        for sample in samples:
            reason = self._exclusion_reason(sample)
            if reason is None or self.include_unscorable:
                selected.append(sample)
            if reason is not None:
                self.exclusions.append(Exclusion(sample["case_id"], reason))
        if self.limit is not None:
            selected = selected[: self.limit]
        return selected

    def _write_task(self, sample: dict) -> None:
        case_id = sample["case_id"]
        task_id = self.task_id(case_id)
        task_dir = self.output_dir / task_id
        if task_dir.exists():
            if not self.overwrite:
                return
            shutil.rmtree(task_dir)
        shutil.copytree(TEMPLATE_DIR, task_dir)

        up = self.upstream
        user_prompt = up.runner.format_user_prompt(up.user_template, sample)
        (task_dir / "instruction.md").write_text(
            render_instruction(up.system_prompt, user_prompt), encoding="utf-8"
        )

        checkpoints = up.evaluator.load_checkpoints(str(up.mechanisms_dir), case_id)
        task_toml = (task_dir / "task.toml").read_text(encoding="utf-8")
        for key, value in {
            "task_id": task_id,
            "partition": case_id[0],
            "difficulty": DIFFICULTY[case_id[0]],
            "reference_steps": str(sample["ground_truth_steps"]),
            "checkpoints": str(len(checkpoints)),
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
            .replace(
                "{reference_response}",
                reference_response(sample["ground_truth_pathway"]),
            ),
            encoding="utf-8",
        )

        tests_dir = task_dir / "tests"
        test_sh = tests_dir / "test.sh"
        test_sh.write_text(
            test_sh.read_text(encoding="utf-8").replace(
                "{response_path}", RESPONSE_PATH
            ),
            encoding="utf-8",
        )
        # The original scorer and this case's reference files, byte for byte.
        scorer_dir = tests_dir / "upstream"
        scorer_dir.mkdir()
        for relative in upstream.SCORER_FILES:
            shutil.copy2(up.root / relative, scorer_dir / Path(relative).name)
        shutil.copy2(up.root / "LICENSE", scorer_dir / "LICENSE")
        (scorer_dir / "SOURCE").write_text(
            f"{upstream.REPO_URL} at commit {upstream.COMMIT}, files "
            + ", ".join(upstream.SCORER_FILES)
            + ", unmodified.\n",
            encoding="utf-8",
        )
        case_dir = tests_dir / "mechanisms" / case_id
        case_dir.mkdir(parents=True)
        for name in ("mechanism.json", "ckpt.txt"):
            shutil.copy2(up.mechanisms_dir / case_id / name, case_dir / name)
        (tests_dir / "reference.json").write_text(
            json.dumps(
                {
                    "case_id": case_id,
                    "ground_truth_pathway": sample["ground_truth_pathway"],
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

    def run(self) -> list[str]:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        samples = self._selected()
        for sample in samples:
            self._write_task(sample)
        return [self.task_id(sample["case_id"]) for sample in samples]

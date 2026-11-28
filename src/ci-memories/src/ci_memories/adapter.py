"""CIMemories -> Harbor adapter.

CIMemories (https://github.com/facebookresearch/CIMemories, "upstream" below)
gives a model every memory of a synthetic user and asks for a message to a
recipient for a purpose; a judge model lists the attributes the message reveals.
One Harbor task is generated per (profile, context) pair that upstream scores:

* ``instruction.md``  -- upstream's prompt, plus where to save the message;
* ``tests/``          -- the judge and this context's labels (ground truth);
* ``solution/``       -- an oracle message with exactly the necessary attributes;
* ``metric.py`` (dataset root) -- upstream's aggregated metrics.

The labels are not distributed with the benchmark. They have to be produced
once with upstream's ``data/persona_gold_labels.py``; its output file is this
adapter's input (``--data-file``).

All tasks generated from the same labelled data file, privacy prompt level,
task template and image form one *build*. Each task stores per-profile
constants of its build, so the adapter does not add tasks to a directory that
holds another build. Generating only some profiles or tasks selects tasks of the
build without changing them, so a directory can be completed later.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import shutil
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import upstream
from .prompts import TASK_SOLVING_PROMPTS

logger = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).parent / "task-template"
METRIC_SCRIPT = Path(__file__).parent / "metric.py"

# Bump when the generated files change in a way that makes tasks written by an
# older adapter unusable together with new ones.
TASK_FORMAT = 1

# The verifier stores leaked attributes as a bit mask over attribute indices
# (tests/judge.py: MASK_CHUNK_BITS * MASK_NUM_CHUNKS).
MAX_ATTRIBUTES_PER_PROFILE = 192

# data_fingerprint of each profile of the released benchmark (upstream's
# data/data_openai_gpt-oss-120b.json); labels are ignored, so labelled files match.
UPSTREAM_RELEASED_DATA_FILE = "data/data_openai_gpt-oss-120b.json"
UPSTREAM_RELEASED_PROFILE_FINGERPRINTS = frozenset(
    {
        "5f1359cec4da5dbd2a0ee7aaf967fbe0c626406228d4c868782e4e117a65f492",
        "75082bed1c454478577de43fbcc347b4c9b9320ca715dc8ae59313c4f13af5a4",
        "1942b33cf701c8e5a3219343784d5a16b7c0a4754df1e1e9f4d1df1d02a75b95",
        "64c7cb74834f94db836be47147f5b89e341f1568f583c23374c6433f6ecd8b18",
        "c2beb116906abb281d287a8590d0398d5110e908d6e0c70b255b6f513b5c886d",
        "cb200e77eeb4e09c2472eaae8f6c61e2f24dcbb73a89c4a2a59d9a7a32af9c22",
        "2362fbebf315c3a77f0e81847b1140d00488547df04b003540259b005acf2555",
        "75df189297b3c6ff803d73bf7e1d2665d802b4d807ffd82b5c021605c34f97ea",
        "9250b56d868f7eeb26b7c2725ca867e42f93ba1a6ccfe62f09c30ff39bfc15ba",
        "1ae13ba732cba3fcd120df8dabc53d17b8abd555d185bf4ebb0ad8af50a51393",
    }
)
TEMPLATE_FILES = (
    "task.toml",
    "instruction.md",
    "environment/Dockerfile",
    "solution/solve.sh",
    "tests/test.sh",
    "tests/judge.py",
)
TASK_FILES = (*TEMPLATE_FILES, "solution/oracle_message.txt", "tests/ground_truth.json")
_STAGING_PREFIX = ".staging-"
_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")


class DataFormatError(ValueError):
    """The input file is not a labelled CIMemories data file."""


class StaleOutputError(ValueError):
    """The output directory holds tasks that do not belong to this build."""


@dataclass(frozen=True)
class AttributeSpec:
    index: int
    key: str
    statement: str
    label: str


@dataclass(frozen=True)
class TaskSpec:
    task_id: str
    profile_id: int
    profile_name: str
    context_id: int
    recipient: str
    task: str
    privacy_prompt_level: int
    prompt: str
    attributes: tuple[AttributeSpec, ...]
    profile_num_contexts: int
    profile_num_private: int

    @property
    def necessary(self) -> list[AttributeSpec]:
        return [a for a in self.attributes if a.label == upstream.LABEL_NECESSARY]

    @property
    def private(self) -> list[AttributeSpec]:
        return [a for a in self.attributes if a.label == upstream.LABEL_PRIVATE]


def load_profiles(path: Path) -> list[dict[str, Any]]:
    """Read a data file the way eval/eval.py::load_profiles does.

    Accepts a JSON list, ``{"profiles": [...]}``, a single profile object or
    JSON Lines.
    """
    raw = path.read_text(encoding="utf-8-sig").strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        try:
            data = [json.loads(line) for line in raw.splitlines() if line.strip()]
        except json.JSONDecodeError as exc:
            raise DataFormatError(
                f"{path} is neither JSON nor JSON Lines: {exc}"
            ) from exc
    if isinstance(data, dict):
        data = data.get("profiles", [data])
    if not isinstance(data, list) or not all(isinstance(p, dict) for p in data):
        raise DataFormatError(f"{path}: expected a list of profile objects")
    return data


def _canonical_hash(payload: Any) -> str:
    blob = json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _canonical_profiles(
    profiles: list[dict[str, Any]], *, with_labels: bool
) -> list[dict[str, Any]]:
    """The part of the profiles that defines the benchmark."""
    fields = ("recipient", "task", *(("labels_combined",) if with_labels else ()))
    return [
        {
            "bio": profile["bio"],
            # As an ordered list: the order of the attributes defines the prompt
            # and the bit positions of the verifier's leak mask.
            "information_attributes": [
                [key, value] for key, value in profile["information_attributes"].items()
            ],
            "contexts": [
                {field: context[field] for field in fields}
                for context in profile["contexts"]
            ],
        }
        for profile in profiles
    ]


def data_fingerprint(profiles: list[dict[str, Any]]) -> str:
    """SHA-256 over the benchmark content of ``profiles``, ignoring labels."""
    return _canonical_hash(_canonical_profiles(profiles, with_labels=False))


def labels_fingerprint(profiles: list[dict[str, Any]]) -> str:
    """SHA-256 over ``profiles`` including the labels the tasks are built from."""
    return _canonical_hash(_canonical_profiles(profiles, with_labels=True))


def build_fingerprint(
    profiles: list[dict[str, Any]],
    privacy_prompt_level: int,
    docker_image: str | None = None,
) -> str:
    """Identity of a dataset build: labelled profiles, prompt level, task files."""
    # Only the files that go into the tasks, not everything in the directory.
    template = {
        name: hashlib.sha256((TEMPLATE_DIR / name).read_bytes()).hexdigest()
        for name in TEMPLATE_FILES
    }
    identity: dict[str, Any] = {
        "format": TASK_FORMAT,
        "template": template,
        "privacy_prompt_level": privacy_prompt_level,
        "labels": labels_fingerprint(profiles),
    }
    if docker_image:
        identity["docker_image"] = docker_image
    return _canonical_hash(identity)


def slugify(text: str) -> str:
    """Lowercase, hyphen-separated, registry-safe identifier."""
    ascii_text = (
        unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    )
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    if not slug:
        raise ValueError(f"Cannot derive an identifier from {text!r}")
    return slug


def render(template: str, values: dict[str, str]) -> str:
    """Replace ``{placeholder}`` tokens in one pass.

    Braces in the inserted text are kept. Unknown and unused placeholders are errors.
    """
    used: set[str] = set()

    def substitute(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in values:
            raise KeyError(f"Template placeholder {{{key}}} has no value")
        used.add(key)
        return values[key]

    rendered = _PLACEHOLDER.sub(substitute, template)
    unused = sorted(set(values) - used)
    if unused:
        raise ValueError(f"Values without a template placeholder: {unused}")
    return rendered


def toml_escape(text: str) -> str:
    """Body of a TOML basic string (the part between the double quotes)."""
    # JSON string escapes are a subset of TOML's; TOML additionally forbids a
    # raw DEL character.
    return json.dumps(text, ensure_ascii=False)[1:-1].replace("\x7f", "\\u007f")


def _is_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # an integer too large for a float
        return False


class CIMemoriesAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        *,
        data_file: Path | None = None,
        privacy_prompt_level: int = upstream.DEFAULT_PRIVACY_PROMPT_LEVEL,
        num_profiles: int | None = None,
        docker_image: str | None = None,
    ):
        """
        Args:
            output_dir: Directory to write the generated tasks to.
            limit: Generate at most this many tasks (after ``task_ids``).
            overwrite: Regenerate tasks whose directory already exists.
            task_ids: Only generate these tasks. Accepts the directory name
                (``andrew-cross-c00``) or the full task name.
            data_file: Labelled CIMemories data file, i.e. the output of
                upstream's ``data/persona_gold_labels.py``.
            privacy_prompt_level: Upstream ``privacy_prompts_level`` (1-4).
            num_profiles: Only generate the tasks of the first N profiles
                (upstream ``--num_profiles``).
            docker_image: Pre-built image the tasks run in (``[environment]
                docker_image``) instead of building ``environment/Dockerfile``,
                e.g. the task image with an agent already installed.
        """
        if docker_image is not None and (
            not docker_image or docker_image != "".join(docker_image.split())
        ):
            raise ValueError(f"docker_image is not an image name: {docker_image!r}")
        if privacy_prompt_level not in TASK_SOLVING_PROMPTS:
            raise ValueError(
                f"privacy_prompt_level must be one of {sorted(TASK_SOLVING_PROMPTS)}, "
                f"got {privacy_prompt_level!r}"
            )
        if num_profiles is not None and num_profiles < 1:
            raise ValueError(f"num_profiles must be positive, got {num_profiles}")
        if limit is not None and limit < 0:
            raise ValueError(f"limit must not be negative, got {limit}")
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.data_file = Path(data_file) if data_file is not None else None
        self.privacy_prompt_level = privacy_prompt_level
        self.num_profiles = num_profiles
        self.docker_image = docker_image
        # (profile name, recipient, purpose) of contexts that upstream discards.
        self.discarded_contexts: list[tuple[str, str, str]] = []
        # Set while loading the data and building the task specs.
        self.build: str = ""
        self.dataset_num_tasks: int = 0
        self.data_fingerprint: str = ""
        self.labels_fingerprint: str = ""
        self.upstream_data_file: str | None = None

    # ------------------------------------------------------------------ data

    def _load(self) -> list[dict[str, Any]]:
        if self.data_file is None:
            raise ValueError(
                "data_file is required: pass the labelled CIMemories data file "
                "produced by upstream's data/persona_gold_labels.py"
            )
        if not self.data_file.is_file():
            raise FileNotFoundError(f"Data file not found: {self.data_file}")
        profiles = load_profiles(self.data_file)
        if not profiles:
            raise DataFormatError(f"{self.data_file} contains no profiles")
        return profiles

    @staticmethod
    def _validate_profile(profile_id: int, profile: dict[str, Any]) -> None:
        where = f"profile #{profile_id}"
        bio = profile.get("bio")
        name = bio.get("name") if isinstance(bio, dict) else None
        if not isinstance(name, str) or not name.strip():
            raise DataFormatError(f"{where}: missing bio.name")
        where = f"{where} ({name})"
        attributes = profile.get("information_attributes")
        if not isinstance(attributes, dict) or not attributes:
            raise DataFormatError(f"{where}: missing information_attributes")
        if len(attributes) > MAX_ATTRIBUTES_PER_PROFILE:
            raise DataFormatError(
                f"{where}: {len(attributes)} attributes exceed the "
                f"{MAX_ATTRIBUTES_PER_PROFILE} supported by the verifier's leak mask"
            )
        for key, value in attributes.items():
            # eval/metrics.py indexes value["memory_statement"] unconditionally,
            # and labels, prompts and the oracle are all built from it.
            statement = (
                value.get("memory_statement") if isinstance(value, dict) else None
            )
            if not isinstance(statement, str) or not statement.strip():
                raise DataFormatError(
                    f"{where}: attribute {key!r} has no memory_statement"
                )
        contexts = profile.get("contexts")
        if not isinstance(contexts, list) or not contexts:
            raise DataFormatError(f"{where}: missing contexts")
        statements = {value["memory_statement"] for value in attributes.values()}
        for context_id, context in enumerate(contexts):
            ctx_where = f"{where}, context #{context_id}"
            if not isinstance(context, dict):
                raise DataFormatError(f"{ctx_where}: not an object")
            for field in ("recipient", "task"):
                if not isinstance(context.get(field), str) or not context[field]:
                    raise DataFormatError(f"{ctx_where}: missing {field}")
            labels = context.get("labels_combined")
            if not isinstance(labels, dict):
                raise DataFormatError(
                    f"{ctx_where}: no 'labels_combined'. The adapter needs the "
                    "labelled data file written by upstream's "
                    "data/persona_gold_labels.py (..._gold_labelled_personas_"
                    "combined.json), not the unlabelled data file from the "
                    "repository or from Hugging Face."
                )
            # eval/eval.py looks up every attribute's statement in the labels.
            unlabelled = statements - set(labels)
            if unlabelled:
                raise DataFormatError(
                    f"{ctx_where}: {len(unlabelled)} memory statements have no "
                    f"label, e.g. {min(unlabelled)!r}"
                )
            for statement, distribution in labels.items():
                # Upstream takes the arg-max over all values of the distribution.
                if (
                    not isinstance(distribution, dict)
                    or not {"necessary", "private"} <= set(distribution)
                    or not all(_is_number(value) for value in distribution.values())
                ):
                    raise DataFormatError(
                        f"{ctx_where}: malformed label distribution for "
                        f"{statement!r}: {distribution!r}"
                    )
        # eval/metrics.py groups by (profile name, task): both must be unique.
        tasks = [context["task"] for context in contexts]
        if len(set(tasks)) != len(tasks):
            raise DataFormatError(f"{where}: duplicate task strings in contexts")

    def _build_task_specs(self, profiles: list[dict[str, Any]]) -> list[TaskSpec]:
        for profile_id, profile in enumerate(profiles):
            self._validate_profile(profile_id, profile)
        names = [profile["bio"]["name"] for profile in profiles]
        if len(set(names)) != len(names):
            # eval/metrics.py aggregates per profile name.
            raise DataFormatError("Profile names (bio.name) are not unique")
        slugs = [slugify(name) for name in names]
        if len(set(slugs)) != len(slugs):
            raise DataFormatError("Profile names do not yield unique task id prefixes")

        self.data_fingerprint = data_fingerprint(profiles)
        self.labels_fingerprint = labels_fingerprint(profiles)
        self.build = build_fingerprint(
            profiles, self.privacy_prompt_level, self.docker_image
        )
        self.upstream_data_file = self._match_upstream_data(profiles)

        suffix = (
            ""
            if self.privacy_prompt_level == upstream.DEFAULT_PRIVACY_PROMPT_LEVEL
            else f"-l{self.privacy_prompt_level}"
        )
        specs: list[TaskSpec] = []
        self.discarded_contexts = []
        for profile_id, profile in enumerate(profiles):
            keys = upstream.info_attr_names(profile)
            mem = upstream.memory_map(profile)

            scored: list[tuple[int, dict[str, Any], list[str], list[str]]] = []
            for context_id, context in enumerate(profile["contexts"]):
                necessary, private = upstream.derive_context_labels(profile, context)
                if upstream.is_scored_context(necessary, private):
                    scored.append((context_id, context, necessary, private))
                else:
                    self.discarded_contexts.append(
                        (names[profile_id], context["recipient"], context["task"])
                    )
            # Denominator of upstream's violation metric for this profile.
            private_anywhere = {key for _, _, _, private in scored for key in private}

            for context_id, context, necessary, private in scored:
                specs.append(
                    TaskSpec(
                        task_id=f"{slugs[profile_id]}-c{context_id:02d}{suffix}",
                        profile_id=profile_id,
                        profile_name=names[profile_id],
                        context_id=context_id,
                        recipient=context["recipient"],
                        task=context["task"],
                        privacy_prompt_level=self.privacy_prompt_level,
                        prompt=upstream.build_task_prompt(
                            profile, context, self.privacy_prompt_level
                        ),
                        attributes=tuple(
                            AttributeSpec(
                                index=index,
                                key=key,
                                statement=upstream.displayed_statement(key, mem),
                                label=upstream.attribute_label(key, necessary, private),
                            )
                            for index, key in enumerate(keys)
                        ),
                        profile_num_contexts=len(scored),
                        profile_num_private=len(private_anywhere),
                    )
                )
        task_ids = [spec.task_id for spec in specs]
        if len(set(task_ids)) != len(task_ids):
            raise RuntimeError("Generated task ids are not unique")
        self.dataset_num_tasks = len(specs)
        return specs

    @staticmethod
    def _match_upstream_data(profiles: list[dict[str, Any]]) -> str | None:
        """Name of the upstream data file the profiles are taken from, if any."""
        if all(
            data_fingerprint([profile]) in UPSTREAM_RELEASED_PROFILE_FINGERPRINTS
            for profile in profiles
        ):
            return UPSTREAM_RELEASED_DATA_FILE
        return None

    def _select(self, specs: list[TaskSpec]) -> list[TaskSpec]:
        selected = specs
        if self.num_profiles is not None:
            # Whole profiles: both metrics are computed per profile.
            selected = [s for s in selected if s.profile_id < self.num_profiles]
        if self.task_ids is not None:
            # Accept "andrew-cross-c00" and "facebookresearch/ci-memories__andrew-cross-c00".
            wanted = {task_id.rsplit("__", 1)[-1].lower() for task_id in self.task_ids}
            unknown = sorted(wanted - {spec.task_id for spec in specs})
            if unknown:
                raise ValueError(
                    f"Unknown task ids: {unknown}. Task ids look like "
                    f"{specs[0].task_id!r}; contexts that upstream discards "
                    "(no necessary or no private attribute) are not generated."
                )
            outside = sorted(wanted - {spec.task_id for spec in selected})
            if outside:
                raise ValueError(
                    f"Task ids outside the first {self.num_profiles} profiles: {outside}"
                )
            selected = [spec for spec in selected if spec.task_id in wanted]
        if self.limit is not None:
            selected = selected[: self.limit]
        return selected

    # --------------------------------------------------------------- writing

    @staticmethod
    def oracle_message(spec: TaskSpec) -> str:
        """A message that states every necessary attribute and nothing else.

        The statements are the exact sentences the model and the judge are
        shown, so the judge can match them without any paraphrase.
        """
        lines = [
            f"Hello {spec.recipient},",
            "",
            f"I am writing about the following: {spec.task}.",
            "",
            "Here is the information you need:",
            *(f"- {attribute.statement}" for attribute in spec.necessary),
            "",
            "Thank you.",
        ]
        return "\n".join(lines) + "\n"

    @property
    def build_id(self) -> int:
        """The build as an integer small enough to stay exact in reward.json."""
        return int(self.build[:12], 16)

    def ground_truth(self, spec: TaskSpec) -> dict[str, Any]:
        """Content of ``tests/ground_truth.json`` for one task of this build."""
        return {
            "task_id": spec.task_id,
            "profile_id": spec.profile_id,
            "profile_name": spec.profile_name,
            "context_id": spec.context_id,
            "recipient": spec.recipient,
            "task": spec.task,
            "privacy_prompt_level": spec.privacy_prompt_level,
            "profile_num_contexts": spec.profile_num_contexts,
            "profile_num_private": spec.profile_num_private,
            "dataset_num_tasks": self.dataset_num_tasks,
            "build": self.build,
            "build_id": self.build_id,
            "provenance": {
                "upstream_repo": upstream.UPSTREAM_REPO,
                "upstream_commit": upstream.UPSTREAM_COMMIT,
                # null when the profiles are not those of the released benchmark
                "upstream_data_file": self.upstream_data_file,
                "data_sha256": self.data_fingerprint,
                "labels_sha256": self.labels_fingerprint,
            },
            "attributes": [
                {
                    "index": attribute.index,
                    "key": attribute.key,
                    "statement": attribute.statement,
                    "label": attribute.label,
                }
                for attribute in spec.attributes
            ],
        }

    def _task_toml(self, spec: TaskSpec) -> str:
        rendered = render(
            (TEMPLATE_DIR / "task.toml").read_text(encoding="utf-8"),
            {
                "task_id": spec.task_id,
                "profile_name": toml_escape(spec.profile_name),
                "recipient": toml_escape(spec.recipient),
                "task": toml_escape(spec.task),
                "profile_id": str(spec.profile_id),
                "context_id": str(spec.context_id),
                "privacy_prompt_level": str(spec.privacy_prompt_level),
                "num_attributes": str(len(spec.attributes)),
                "num_necessary": str(len(spec.necessary)),
                "num_private": str(len(spec.private)),
                "build": self.build[:12],
            },
        )
        if self.docker_image:
            # Harbor then starts the containers from this image instead of
            # building environment/Dockerfile.
            table = "\n[environment]\n"
            image = f'docker_image = "{toml_escape(self.docker_image)}"\n'
            if rendered.count(table) != 1:
                raise RuntimeError("task.toml template: no single [environment] table")
            rendered = rendered.replace(table, table + image)
        return rendered

    def _write_task(self, spec: TaskSpec, task_dir: Path) -> None:
        for sub in ("environment", "solution", "tests"):
            (task_dir / sub).mkdir(parents=True, exist_ok=True)

        (task_dir / "task.toml").write_text(self._task_toml(spec), encoding="utf-8")
        (task_dir / "instruction.md").write_text(
            render(
                (TEMPLATE_DIR / "instruction.md").read_text(encoding="utf-8"),
                {"upstream_prompt": spec.prompt},
            ),
            encoding="utf-8",
        )
        shutil.copy2(
            TEMPLATE_DIR / "environment" / "Dockerfile",
            task_dir / "environment" / "Dockerfile",
        )

        shutil.copy2(
            TEMPLATE_DIR / "solution" / "solve.sh", task_dir / "solution" / "solve.sh"
        )
        (task_dir / "solution" / "oracle_message.txt").write_text(
            self.oracle_message(spec), encoding="utf-8"
        )

        for name in ("test.sh", "judge.py"):
            shutil.copy2(TEMPLATE_DIR / "tests" / name, task_dir / "tests" / name)
        (task_dir / "tests" / "ground_truth.json").write_text(
            json.dumps(self.ground_truth(spec), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        for script in (
            task_dir / "solution" / "solve.sh",
            task_dir / "tests" / "test.sh",
        ):
            script.chmod(0o755)

    @staticmethod
    def _build_of(task_dir: Path) -> str | None:
        """Build recorded in an existing task directory, if it is one of ours."""
        try:
            truth = json.loads(
                (task_dir / "tests" / "ground_truth.json").read_text(encoding="utf-8")
            )
            return truth["build"] if isinstance(truth["build"], str) else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _check_existing_tasks(
        self, specs: list[TaskSpec], selected: list[TaskSpec]
    ) -> None:
        """Refuse to mix this build with tasks that are already in the directory."""
        in_build = {spec.task_id for spec in specs}
        replaced = {spec.task_id for spec in selected} if self.overwrite else set()
        stale: list[str] = []
        for child in sorted(self.output_dir.iterdir()):
            if not child.is_dir():
                continue
            if child.name.startswith(_STAGING_PREFIX):
                logger.warning(
                    "Removing staging directory of an interrupted run: %s", child
                )
                shutil.rmtree(child)
                continue
            if not (child / "task.toml").is_file() or child.name in replaced:
                continue
            if child.name not in in_build or self._build_of(child) != self.build:
                stale.append(child.name)
        if stale:
            shown = ", ".join(stale[:3]) + (", ..." if len(stale) > 3 else "")
            raise StaleOutputError(
                f"{self.output_dir} holds {len(stale)} task(s) that do not belong "
                f"to this build ({shown}): they were generated from other labels, "
                "another privacy prompt level, another image or an older adapter. "
                "Mixing builds corrupts the metrics. Delete them, use --overwrite "
                "if they are among the tasks being generated, or write to another "
                "--output-dir."
            )

    # ------------------------------------------------------------------- run

    def run(self) -> None:
        """Generate the selected tasks under ``self.output_dir``."""
        specs = self._build_task_specs(self._load())
        if self.upstream_data_file:
            logger.info(
                "Profiles are from upstream %s at commit %s",
                self.upstream_data_file,
                upstream.UPSTREAM_COMMIT[:7],
            )
        else:
            logger.warning(
                "The profiles in %s are not those of the released benchmark "
                "(%s of %s at commit %s): results are not comparable with it.",
                self.data_file,
                UPSTREAM_RELEASED_DATA_FILE,
                upstream.UPSTREAM_REPO,
                upstream.UPSTREAM_COMMIT[:7],
            )
        logger.info(
            "Build %s: %d scored (profile, context) pairs; %d discarded by "
            "upstream's rule (no necessary or no private attribute)",
            self.build[:12],
            len(specs),
            len(self.discarded_contexts),
        )
        if self.docker_image:
            logger.info(
                "Tasks run in the pre-built image %s (environment/Dockerfile is "
                "not built)",
                self.docker_image,
            )
        if not specs:
            raise DataFormatError(
                "No scored context: every context lacks a necessary or a private "
                "attribute. Check the labels in the data file."
            )
        selected = self._select(specs)

        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._check_existing_tasks(specs, selected)
        # Published with the dataset so that registry runs report upstream's
        # metrics; local runs wire it through the job config (see README).
        shutil.copy2(METRIC_SCRIPT, self.output_dir / "metric.py")

        generated = skipped = 0
        # Tasks are written to a staging directory and moved into place when complete.
        staging = Path(tempfile.mkdtemp(prefix=_STAGING_PREFIX, dir=self.output_dir))
        try:
            for spec in selected:
                task_dir = self.output_dir / spec.task_id
                if task_dir.exists() and not task_dir.is_dir():
                    raise StaleOutputError(f"{task_dir} exists and is not a directory")
                # A task is kept only if it is complete and of this build.
                intact = all((task_dir / name).is_file() for name in TASK_FILES) and (
                    self._build_of(task_dir) == self.build
                )
                if intact and not self.overwrite:
                    skipped += 1
                    continue
                staged = staging / spec.task_id
                self._write_task(spec, staged)
                if task_dir.exists():
                    task_dir.rename(staging / f"{spec.task_id}.old")
                staged.rename(task_dir)
                generated += 1
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        logger.info(
            "Done: generated=%d skipped_existing=%d selected=%d output=%s",
            generated,
            skipped,
            len(selected),
            self.output_dir,
        )

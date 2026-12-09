"""Keep of upstream's installed packages only what check-analysis and the parity runner import.

Upstream's participant gets the executor image without its scorer, so everything those two
do not import is deleted when the image is built: the scoring tables and priors, the replay
bank and replay scorer, the graders and every other data file. What stays is computed, not
listed: the modules reachable from the seeds through any import statement (``modulefinder``,
so imports inside functions count). Each distribution keeps its licence and a METADATA of
its name and version, so no link to upstream's project remains. The build fails if a seed
cannot be imported afterwards.

    python -I prune_upstream.py /opt/trialagentbench/lib
"""

import importlib
import modulefinder
import sys
from pathlib import Path

# What check_analysis.py imports.
CHECK_SEEDS = (
    "trialagentbench.ports",
    "trialagentbench.tools.analysis",
    "trialagentbench_verifier.evaluation.numerical",
    "trialagentbench_verifier.runtime.execution_contracts",
    "trialagentbench_verifier.runtime.executor",
)
# What parity/runner.py imports.
PARITY_SEEDS = (
    "trialagentbench.adapters",
    "trialagentbench.contracts.scoring.trialeval_scores",
    "trialagentbench.execution_policy",
    "trialagentbench.release",
    "trialagentbench.tools.run.trialeval",
    "trialagentbench.trialeval.agent",
    "trialagentbench.trialeval.data",
    "trialagentbench.util.experiment_condition",
    "trialagentbench_verifier.artifacts.assets",
    "trialagentbench_verifier.artifacts.io",
    "trialagentbench_verifier.assets",
    "trialagentbench_verifier.run_contracts",
)
# Never kept, even where an import reaches them: the replay bank and its scorer.
NEVER = (
    "trialagentbench_verifier.evaluation.replay_bank",
    "trialagentbench_verifier.evaluation.replay_scoring",
    "trialagentbench_verifier.replay_bank",
    "trialagentbench_verifier.replay_scoring",
    "trialagentbench_verifier.resources",
)
# The two small registries that kept modules read.
DATA = (
    "trialagentbench/contracts/scoring/diagnostic_registry_v1.json",
    "trialagentbench_verifier/identity/modules.json",
)

library = Path(sys.argv[1]).resolve()
finder = modulefinder.ModuleFinder(path=[str(library)], excludes=list(NEVER))
for seed in (*CHECK_SEEDS, *PARITY_SEEDS):
    finder.import_hook(seed)
kept = {Path(m.__file__).resolve() for m in finder.modules.values() if m.__file__}
kept.update(library / name for name in DATA)
# In reverse order, so a folder comes after everything in it.
for path in sorted(library.rglob("*"), reverse=True):
    if path.is_dir():
        if not any(path.iterdir()):
            path.rmdir()
    elif any(part.endswith(".dist-info") for part in path.relative_to(library).parts):
        if path.name == "METADATA":
            header = path.read_text(encoding="utf-8").split("\n\n")[0]
            keep = ("Metadata-Version:", "Name:", "Version:")
            lines = [line for line in header.splitlines() if line.startswith(keep)]
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    elif path not in kept:
        path.unlink()
sys.path.insert(0, str(library))
for seed in (*CHECK_SEEDS, *PARITY_SEEDS):
    importlib.import_module(seed)

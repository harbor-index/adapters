"""Deterministic frozen parity subsets for Foresight-SWE.

1) `PARITY24_INSTANCE_IDS` (24 tasks, 11.32% of 212):
   Selected with seed 20261101 (derived from arXiv:2611.01181) BEFORE any model or
   agent evaluation, stratified proportionally across (runner, language):
     - pytest / python:     10 tasks (41.7% vs 42.5% full)
     - node   / javascript:  6 tasks (25.0% vs 22.6% full)
     - node   / typescript:  3 tasks (12.5% vs 13.2% full)
     - django / python:      3 tasks (12.5% vs 11.8% full)
     - go     / go:          2 tasks ( 8.3% vs  9.9% full)
   Covering 18 unique repositories, all 3 difficulty levels, and 5 security tasks.

2) `PARITY12_INSTANCE_IDS` / `PARITY_INSTANCE_IDS` (12 tasks, 5.66% of 212):
   The exact nested subset used for `--split parity` and `parity_experiment.json`,
   frozen prior to any model/agent evaluation by:
     (a) filtering out from `PARITY24_INSTANCE_IDS` the 3 proven upstream-unsatisfiable
         tasks (`caddy__6232-6429`, `svelte__12810-15446`, `svelte__13568-14229`) and the
         3 tasks requiring outbound network during verification (`axios__10833-11029`,
         `axios__5306-5353`, `numpy__12065-21860`), leaving 18 offline-verified FRR=1.0 tasks;
     (b) selecting 12 tasks proportionally across all 4 runners/languages (5 pytest/python,
         2 django/python, 2 node/typescript, 2 node/javascript, 1 go/go) across 10 unique
         repositories while preserving all 3 difficulty levels (7 easy, 4 medium, 1 hard)
         and 3 security tasks.
"""

PARITY_SUBSET_SEED = 20261101

PARITY12_INSTANCE_IDS: tuple[str, ...] = (
    "aiohttp__8302-8333",
    "argocd__28815-29350",
    "astro__14169-54793",
    "attrs__1401-1417",
    "django__29725-36197",
    "django__35782-36314",
    "hono__1428-39410",
    "httpx__2252-2671",
    "pillow__6444-6817",
    "sklearn__29136-34224",
    "svelte__15000-16021",
    "svelte__17258-17819",
)

PARITY24_INSTANCE_IDS: tuple[str, ...] = (
    "aiohttp__8302-8333",
    "argocd__28815-29350",
    "astro__14169-54793",
    "attrs__1401-1417",
    "axios__10833-11029",
    "axios__5306-5353",
    "caddy__6232-6429",
    "django__29725-36197",
    "django__35782-36314",
    "django__35892-36949",
    "hono__1428-39410",
    "httpx__2252-2671",
    "mypy__16388-16713",
    "n8n__20755-25390",
    "numpy__12065-21860",
    "pillow__6444-6817",
    "sklearn__29136-34224",
    "sqlglot__7467-7491",
    "svelte__12810-15446",
    "svelte__13568-14229",
    "svelte__15000-16021",
    "svelte__17258-17819",
    "tomlkit__151-236",
    "urllib3__2565-3428",
)

# Default `--split parity` matches the exact 12-task subset in parity_experiment.json.
PARITY_INSTANCE_IDS: tuple[str, ...] = PARITY12_INSTANCE_IDS

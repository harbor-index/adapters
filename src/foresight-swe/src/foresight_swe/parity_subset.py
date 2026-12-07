"""Deterministic frozen 24-task stratified parity subset (11.32% of 212).

Selected with seed 20261101 (derived from arXiv:2611.01181) BEFORE any model or
agent evaluation, stratified proportionally across (runner, language):
  - pytest / python:     10 tasks (41.7% vs 42.5% full)
  - node   / javascript:  6 tasks (25.0% vs 22.6% full)
  - node   / typescript:  3 tasks (12.5% vs 13.2% full)
  - django / python:      3 tasks (12.5% vs 11.8% full)
  - go     / go:          2 tasks ( 8.3% vs  9.9% full)
Covering 18 unique repositories, all 3 difficulty levels, and 5 security tasks.
"""

PARITY_SUBSET_SEED = 20261101

PARITY_INSTANCE_IDS: tuple[str, ...] = (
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

"""Mechanical integrity, security-isolation, and prompt-parity tests for commerce-agent-bench."""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import tomllib
import unittest
from collections import Counter
from pathlib import Path

ADAPTER_DIR = Path(__file__).resolve().parents[1]
PKG_SRC = ADAPTER_DIR / "src"
REPO_ROOT = ADAPTER_DIR.parents[1]
if str(PKG_SRC) not in sys.path:
    sys.path.insert(0, str(PKG_SRC))

from commerce_agent_bench.generation import (  # noqa: E402
    COLLECTION_FILES,
    UPSTREAM_PINNED_COMMIT,
    build_instruction_text,
    discover_tasks,
    ensure_upstream_checkout,
    generate_single_task,
)

FORBIDDEN_SOLUTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("MOCK_VERIFIER_TOKEN", re.compile(r"MOCK_VERIFIER_TOKEN")),
    ("/opt/mock_services", re.compile(r"/opt/mock_services")),
    ("/var/lib/mocksvc", re.compile(r"/var/lib/mocksvc")),
    ("/benchmark", re.compile(r"(?<![A-Za-z0-9_-])/benchmark(?:/|\b)")),
    ("mock_audit", re.compile(r"\bmock_audit\b")),
    ("mock_state", re.compile(r"\bmock_state\b")),
    (".verifier_token", re.compile(r"\.verifier_token")),
    ("/__bench/state", re.compile(r"/__bench/state")),
    ("/__bench/audit", re.compile(r"/__bench/audit")),
    ("X-Mock-Verifier-Token", re.compile(r"X-Mock-Verifier-Token", re.I)),
)

FORBIDDEN_MAIN_ASSET_WORDS: tuple[str, ...] = (
    "mocksvc",
    "sidecar",
    "verifier_token",
    "MOCK_VERIFIER_TOKEN",
)

WEB_RESEARCH_TASK_IDS: frozenset[str] = frozenset(
    {
        "browser-alibaba-yushengxm-shop-diagnosis",
        "browser-web-research-electric-cargo-tricycle-market-report",
        "browser-web-research-seamless-tape-seo-title-pack",
        "browser-web-research-unitedenergytech-huayue-comparison",
    }
)

EXPECTED_SCREENSHOT_COUNTS: dict[str, int] = {
    "browser-web-research-electric-cargo-tricycle-market-report": 4,
    "browser-web-research-seamless-tape-seo-title-pack": 7,
    "browser-web-research-unitedenergytech-huayue-comparison": 10,
    "browser-alibaba-yushengxm-shop-diagnosis": 18,
}


def _resolve_upstream_dir() -> Path:
    env_dir = os.environ.get("CAB_UPSTREAM_DIR", "").strip()
    if env_dir:
        cand = Path(env_dir).expanduser().resolve()
        if (cand / "datasets_domain_v1").is_dir():
            return cand
    for cand in (
        REPO_ROOT / ".cache" / "commerce-upstream",
        REPO_ROOT.parent / ".cache" / "commerce-upstream",
    ):
        if (cand / "datasets_domain_v1").is_dir():
            return cand
    return ensure_upstream_checkout(cache_dir=REPO_ROOT / ".cache" / "commerce-agent-bench")


class TestCommerceAgentBenchIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.upstream_dir = _resolve_upstream_dir()
        cls.tasks = discover_tasks(cls.upstream_dir)
        cls._tmpdir = tempfile.TemporaryDirectory(prefix="cab_integrity_")
        cls.generated_root = Path(cls._tmpdir.name)
        for task in cls.tasks:
            generate_single_task(
                task=task,
                repo_dir=cls.upstream_dir,
                output_dir=cls.generated_root,
                template_dir=PKG_SRC / "commerce_agent_bench" / "task-template",
                overwrite=True,
            )

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmpdir.cleanup()

    def test_exact_task_interface_mock_and_platform_counts(self) -> None:
        self.assertEqual(len(self.tasks), 107)

        by_iface = Counter(t.interface for t in self.tasks)
        self.assertEqual(dict(by_iface), {"cli": 53, "browser": 28, "file": 16, "api": 10})

        mock_count = sum(1 for t in self.tasks if t.has_mock_services)
        non_mock_count = sum(1 for t in self.tasks if not t.has_mock_services)
        self.assertEqual((mock_count, non_mock_count), (85, 22))

        by_iface_mock = {
            iface: (
                sum(1 for t in self.tasks if t.interface == iface and t.has_mock_services),
                sum(1 for t in self.tasks if t.interface == iface and not t.has_mock_services),
            )
            for iface in ("cli", "browser", "file", "api")
        }
        self.assertEqual(
            by_iface_mock,
            {"cli": (51, 2), "browser": (24, 4), "file": (0, 16), "api": (10, 0)},
        )

        iface_platform_pairs = {(t.interface, t.platform) for t in self.tasks}
        distinct_platforms = {t.platform for t in self.tasks}
        self.assertEqual(len(iface_platform_pairs), 29)
        self.assertEqual(len(distinct_platforms), 24)

        judge_tasks = [t.task_id for t in self.tasks if t.uses_llm_judge]
        self.assertEqual(len(judge_tasks), 6)

        early_tasks = [t.task_id for t in self.tasks if t.early_terminate]
        self.assertEqual(len(early_tasks), 16)

        for split_name, expected_n in (
            ("full", 107),
            ("text_only", 65),
            ("browser_textcapable", 20),
            ("vision", 22),
        ):
            rel = COLLECTION_FILES[split_name]
            ids = json.loads(
                (self.upstream_dir / "datasets_domain_v1" / rel).read_text(encoding="utf-8")
            )["task_ids"]
            self.assertEqual(len(ids), expected_n, split_name)

    def test_verifier_timeouts_match_upstream_one_to_one(self) -> None:
        short_60 = 0
        short_90 = 0
        for t in self.tasks:
            raw_toml = tomllib.loads((t.case_dir / "task.toml").read_text(encoding="utf-8"))
            upstream_timeout = float(raw_toml.get("verifier", {}).get("timeout_sec", 120))
            gen_toml = tomllib.loads(
                (self.generated_root / t.task_id / "task.toml").read_text(encoding="utf-8")
            )
            harbor_timeout = float(gen_toml["verifier"]["timeout_sec"])
            self.assertEqual(harbor_timeout, upstream_timeout, t.task_id)
            if upstream_timeout == 60.0:
                short_60 += 1
            elif upstream_timeout == 90.0:
                short_90 += 1
        self.assertEqual(short_60, 13)
        self.assertEqual(short_90, 1)

    def test_separate_verifier_network_policies_and_toml_schema(self) -> None:
        for t in self.tasks:
            tdir = self.generated_root / t.task_id
            self.assertTrue((tdir / "tests" / "Dockerfile").is_file(), t.task_id)
            cfg = tomllib.loads((tdir / "task.toml").read_text(encoding="utf-8"))

            # No duplicate author_name / author_email under [metadata]
            meta = cfg["metadata"]
            self.assertNotIn("author_name", meta, t.task_id)
            self.assertNotIn("author_email", meta, t.task_id)
            self.assertEqual(meta["upstream_commit"], UPSTREAM_PINNED_COMMIT)

            # Separate verifier container + network isolation
            ver = cfg["verifier"]
            self.assertEqual(ver["environment_mode"], "separate", t.task_id)
            if t.uses_llm_judge:
                self.assertEqual(ver["network_mode"], "public", t.task_id)
                self.assertIn("GEMINI_API_KEY", ver.get("env", {}), t.task_id)
            else:
                self.assertEqual(ver["network_mode"], "no-network", t.task_id)
                self.assertEqual(ver["environment"]["network_mode"], "no-network", t.task_id)

            # Agent network policy: public ONLY on the 4 live-web tasks; allowlist blocking github.com on the other 103
            agent_cfg = cfg["agent"]
            if t.requires_network:
                self.assertIn(t.task_id, WEB_RESEARCH_TASK_IDS)
                self.assertEqual(agent_cfg["network_mode"], "public", t.task_id)
            else:
                self.assertEqual(agent_cfg["network_mode"], "allowlist", t.task_id)
                hosts = agent_cfg.get("allowed_hosts", [])
                self.assertTrue(len(hosts) > 0, t.task_id)
                for h in hosts:
                    self.assertNotIn("github", h.lower(), t.task_id)

            # Root-level [[artifacts]] and mock sidecar collect hook
            artifacts = cfg.get("artifacts", [])
            self.assertNotIn("artifacts", cfg.get("environment", {}), t.task_id)
            sources = {(a.get("source"), a.get("service")) for a in artifacts}
            self.assertIn(("/task/outputs", None), sources, t.task_id)
            if t.has_mock_services:
                self.assertIn(("/var/lib/mocksvc/verifier_collect", "mock"), sources, t.task_id)
                collect = ver.get("collect", [])
                self.assertEqual(len(collect), 1, t.task_id)
                self.assertEqual(collect[0]["service"], "mock", t.task_id)
            else:
                self.assertNotIn("collect", ver, t.task_id)

    def test_zero_mock_or_verifier_internals_in_solutions_and_main_assets(self) -> None:
        for t in self.tasks:
            sol_dir = self.generated_root / t.task_id / "solution"
            for sol_file in sorted(sol_dir.rglob("*")):
                if not sol_file.is_file():
                    continue
                content = sol_file.read_text(encoding="utf-8")
                for label, pattern in FORBIDDEN_SOLUTION_PATTERNS:
                    self.assertIsNone(
                        pattern.search(content),
                        f"Forbidden pattern {label!r} leaked in {t.task_id}/solution/{sol_file.name}",
                    )

            if t.requires_browser:
                self.assertTrue(
                    (sol_dir / "cab_cdp_driver.mjs").is_file(),
                    f"Browser task {t.task_id} missing real CDP driver cab_cdp_driver.mjs",
                )

            main_assets_dir = self.generated_root / t.task_id / "environment" / "main_assets"
            for asset in sorted(main_assets_dir.iterdir()):
                if not asset.is_file():
                    continue
                txt = asset.read_text(encoding="utf-8")
                for word in FORBIDDEN_MAIN_ASSET_WORDS:
                    self.assertNotIn(
                        word,
                        txt,
                        f"Forbidden word {word!r} in {t.task_id}/environment/main_assets/{asset.name}",
                    )

    def test_web_research_oracles_use_live_cdp_captures_and_real_urls(self) -> None:
        for tid, expected_shots in EXPECTED_SCREENSHOT_COUNTS.items():
            payload = json.loads(
                (self.generated_root / tid / "solution" / "oracle_payload.json").read_text(
                    encoding="utf-8"
                )
            )
            for rel_path in payload["files"]:
                self.assertFalse(
                    rel_path.endswith(".png"),
                    f"{tid} still embeds static PNG {rel_path!r} instead of live CDP capture",
                )
            shots = payload.get("browser_screenshots", [])
            self.assertEqual(len(shots), expected_shots, tid)
            for s in shots:
                self.assertTrue(s["url"].startswith("https://"), f"{tid}: {s}")
                self.assertNotIn("160090010000", s["url"], f"Synthetic URL in {tid}: {s['url']}")

        seo_payload = json.loads(
            (
                self.generated_root
                / "browser-web-research-seamless-tape-seo-title-pack"
                / "solution"
                / "oracle_payload.json"
            ).read_text(encoding="utf-8")
        )
        manifest = json.loads(seo_payload["files"]["evidence_manifest.json"]["content"])
        comp_urls = [c["url"] for c in manifest["competitors"]]
        self.assertEqual(len(set(comp_urls)), 5)
        for u in comp_urls:
            self.assertNotIn("160090010000", u)
            self.assertIn("en.alibaba.com", u)

    def test_openclaw_prompt_template_matches_upstream_runner_structure(self) -> None:
        try:
            from jinja2 import StrictUndefined
            from jinja2.sandbox import SandboxedEnvironment
        except ImportError:
            self.skipTest("jinja2 not installed in current test environment")

        tpl_text = (ADAPTER_DIR / "openclaw_parity_prompt.j2").read_text(encoding="utf-8")
        env = SandboxedEnvironment(undefined=StrictUndefined)
        template = env.from_string(tpl_text)

        for tid in (
            "browser-alibaba-led-bulb-simple-publish",
            "file-commerce-ops-lc-eco-tote-discrepancy-audit",
        ):
            task = next(t for t in self.tasks if t.task_id == tid)
            inst = build_instruction_text(task)
            rendered = template.render(instruction=inst).strip()
            self.assertTrue(rendered.startswith("# 角色：自主任务执行 Agent"))
            self.assertIn("## OpenClaw 工具速查", rendered)
            self.assertIn('driver=openclaw + attachOnly=true', rendered)
            self.assertIn('"/tmp/openclaw/uploads/workspace/', rendered)
            if task.has_mock_services:
                self.assertGreater(
                    rendered.index("## 操作规范（重要）"),
                    rendered.index("## OpenClaw 工具速查"),
                )

    def test_openclaw_parity_runtime_and_docs_alignment(self) -> None:
        # 1. Every generated main Dockerfile patches OpenClaw local-roots for /task
        #    and provides the nvm + setup --baseline compatibility shim.
        sample_df = (
            self.generated_root
            / "file-commerce-ops-lc-eco-tote-discrepancy-audit"
            / "environment"
            / "Dockerfile"
        ).read_text(encoding="utf-8")
        self.assertIn("local-roots-*.js", sample_df)
        self.assertIn('/task', sample_df)
        self.assertIn("/root/.nvm/nvm.sh", sample_df)
        self.assertIn("--baseline", sample_df)

        # 2. README uses unambiguous --openclaw-model for upstream CLI and records
        #    both the upload-path wording difference and failure-accounting rule.
        readme = (ADAPTER_DIR / "README.md").read_text(encoding="utf-8")
        self.assertIn("--openclaw-model", readme)
        self.assertNotIn("commerce-agent-bench run --config configs/openclaw.yaml --model ", readme)
        self.assertIn("/tmp/openclaw/uploads/workspace/", readme)
        self.assertIn("/tmp/openclaw/uploads/<task_id>/", readme)
        self.assertIn("raw_reward.json", readme)

        # 3. Reference job config declares imageModel and browser plugin enablement.
        job_yaml = (ADAPTER_DIR / "run_commerce-agent-bench.yaml").read_text(encoding="utf-8")
        self.assertIn("imageModel:", job_yaml)
        self.assertIn("plugins:", job_yaml)
        self.assertIn('thinking: "medium"', job_yaml)


if __name__ == "__main__":
    unittest.main()

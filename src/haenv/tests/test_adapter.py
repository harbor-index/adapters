"""Unit tests for HAEnv Harbor adapter, verifier fail-closed behavior, EHR CLI, and sidecar."""

from __future__ import annotations

from collections import Counter
import importlib.util
import io
import json
import random
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
TEMPLATE_DIR = SRC_DIR / "haenv" / "task-template"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from haenv.adapter import (  # noqa: E402
    PARITY_SUBSET_SIZE,
    UPSTREAM_PIN,
    HaenvAdapter,
    HealthAgentEnvironmentAdapter,
    select_parity_subset,
)


def _load_module(name: str, path: Path) -> types.ModuleType:
    prev = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.dont_write_bytecode = prev


def _make_synthetic_pool() -> list[dict]:
    """Build a realistic 100-item M2 pool spanning frames F0-F3 and join types."""
    spec = [
        ("F0", "unified", 16),
        ("F0", "comorbidity", 10),
        ("F0", "independent", 9),
        ("F1", "unified", 12),
        ("F1", "comorbidity", 7),
        ("F1", "independent", 6),
        ("F2", "unified", 10),
        ("F2", "comorbidity", 6),
        ("F2", "independent", 4),
        ("F3", "unified", 10),
        ("F3", "comorbidity", 6),
        ("F3", "independent", 4),
    ]
    rows: list[dict] = []
    idx = 0
    for frame, join_gold, count in spec:
        for _ in range(count):
            idx += 1
            rows.append(
                {
                    "case_id": f"jd-{idx:04d}",
                    "frame": frame,
                    "join_gold": join_gold,
                }
            )
    assert len(rows) == 100
    return rows


class HAEnvParitySplitTests(unittest.TestCase):
    def test_upstream_pin_is_full_sha_and_in_ehr_dockerfile(self) -> None:
        self.assertRegex(UPSTREAM_PIN, r"^[0-9a-f]{40}$")
        self.assertTrue(UPSTREAM_PIN.startswith("94761fb"))
        ehr_dockerfile = (TEMPLATE_DIR / "environment" / "ehr" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn(f"@{UPSTREAM_PIN}", ehr_dockerfile)

    def test_haenv_adapter_alias(self) -> None:
        self.assertIs(HaenvAdapter, HealthAgentEnvironmentAdapter)

    def test_template_neutralization_and_fail_closed_test_sh(self) -> None:
        test_sh = (TEMPLATE_DIR / "tests" / "test.sh").read_text(encoding="utf-8")
        self.assertNotIn("if [ ! -f /logs/verifier/reward.txt ]", test_sh)
        self.assertIn("rm -f /logs/verifier/reward.txt /logs/verifier/details.json", test_sh)
        self.assertIn("/usr/local/bin/python3 -I /tests/verify.py", test_sh)
        self.assertNotIn('echo "0.0" > /logs/verifier/reward.txt', test_sh)
        self.assertLess(
            test_sh.index("rm -f /logs/verifier/reward.txt"),
            test_sh.index("/usr/local/bin/python3 -I /tests/verify.py"),
        )

        instruction = (TEMPLATE_DIR / "instruction.md").read_text(encoding="utf-8")
        self.assertIn("ehr-cli", instruction)
        self.assertNotIn("haenv-ehr", instruction)
        self.assertIn("--name", instruction)
        self.assertIn("--topic", instruction)
        self.assertIn("--keyword", instruction)
        self.assertNotIn("--id", instruction)

        compose = (TEMPLATE_DIR / "environment" / "docker-compose.yaml").read_text(encoding="utf-8")
        self.assertIn("EHR_SERVER_URL=http://ehr-server:8000", compose)
        self.assertNotIn("HAENV_EHR_URL", compose)

        # Judge credentials must live ONLY in ehr-server (never in task.toml [verifier.env] or main)
        task_toml = (TEMPLATE_DIR / "task.toml").read_text(encoding="utf-8")
        for key in (
            "[verifier.env]",
            "OPENROUTER_API_KEY",
            "OPENAI_API_KEY",
            "GOOGLE_API_KEY",
            "HAENV_JUDGE_MODEL",
            "HAENV_JUDGE_BASE_URL",
            "HAENV_OFFLINE_JUDGE",
        ):
            self.assertNotIn(key, task_toml, f"{key} must not appear in task.toml")
        self.assertIn('user = "agent"', task_toml)
        self.assertIn('user = "root"', task_toml)
        self.assertNotIn('network_mode = "allowlist"', task_toml)

        main_section, ehr_section = compose.split("ehr-server:", 1)
        for key in (
            "OPENROUTER_API_KEY",
            "OPENAI_API_KEY",
            "GOOGLE_API_KEY",
            "HAENV_JUDGE_MODEL",
            "HAENV_JUDGE_BASE_URL",
            "HAENV_OFFLINE_JUDGE",
        ):
            self.assertNotIn(key, main_section, f"{key} must not be passed to main service")
            self.assertIn(f"{key}=${{{key}:-}}", ehr_section)

        verify_src = (TEMPLATE_DIR / "tests" / "verify.py").read_text(encoding="utf-8")
        for key in ("OPENROUTER_API_KEY", "OPENAI_API_KEY", "GOOGLE_API_KEY", "judge_env"):
            self.assertNotIn(key, verify_src, f"verify.py must not read/forward {key}")

        dockerfile = (TEMPLATE_DIR / "environment" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("COPY ehr_cli.py /usr/local/bin/ehr-cli", dockerfile)
        self.assertIn("useradd -m -s /bin/bash -u 1000 agent", dockerfile)
        self.assertIn("chown -R agent:agent /workspace", dockerfile)
        self.assertNotIn("haenv-ehr", dockerfile)
        self.assertNotIn("haenv_ehr", dockerfile)

    def test_parity_subset_integer_divmod_tiebreak(self) -> None:
        """Regression test: integer divmod avoids float remainder inaccuracy on 0.6 ties."""
        spec = [
            ("F0", "unified", 2),
            ("F0", "comorbidity", 1),
            ("F0", "independent", 1),
            ("F1", "unified", 22),
            ("F1", "comorbidity", 2),
            ("F1", "independent", 15),
            ("F2", "unified", 32),
            ("F2", "comorbidity", 3),
            ("F2", "independent", 3),
            ("F3", "unified", 2),
            ("F3", "comorbidity", 16),
            ("F3", "independent", 1),
        ]
        rows = []
        idx = 0
        for frame, join_gold, count in spec:
            for _ in range(count):
                idx += 1
                rows.append({"case_id": f"c-{idx:03d}", "frame": frame, "join_gold": join_gold})
        self.assertEqual(len(rows), 100)
        subset = select_parity_subset(rows, target_n=30)
        counts = Counter((r["frame"], r["join_gold"]) for r in subset)
        expected_allocation = {
            ("F0", "unified"): 1,
            ("F0", "comorbidity"): 0,
            ("F0", "independent"): 0,
            ("F1", "unified"): 7,
            ("F1", "comorbidity"): 1,
            ("F1", "independent"): 4,
            ("F2", "unified"): 10,
            ("F2", "comorbidity"): 1,
            ("F2", "independent"): 1,
            ("F3", "unified"): 0,
            ("F3", "comorbidity"): 5,
            ("F3", "independent"): 0,
        }
        actual_allocation = {(frame, join_gold): counts[(frame, join_gold)] for frame, join_gold, _ in spec}
        self.assertEqual(actual_allocation, expected_allocation)
        self.assertEqual(sum(counts.values()), 30)

    def test_parity_subset_determinism_and_permutation_invariance(self) -> None:
        pool = _make_synthetic_pool()
        first = [r["case_id"] for r in select_parity_subset(pool)]
        second = [r["case_id"] for r in select_parity_subset(pool)]
        self.assertEqual(len(first), PARITY_SUBSET_SIZE)
        self.assertEqual(first, second)

        shuffled = list(pool)
        random.Random(42).shuffle(shuffled)
        from_shuffled = [r["case_id"] for r in select_parity_subset(shuffled)]
        self.assertEqual(set(first), set(from_shuffled))

    def test_parity_subset_stratification_balance(self) -> None:
        pool = _make_synthetic_pool()
        subset = select_parity_subset(pool, target_n=30)
        self.assertEqual(len(subset), 30)

        full_cells = Counter((r["frame"], r["join_gold"]) for r in pool)
        sub_cells = Counter((r["frame"], r["join_gold"]) for r in subset)
        for key, full_count in full_cells.items():
            expected = 30 * full_count / len(pool)
            self.assertLess(abs(sub_cells[key] - expected), 1.0, f"Stratum {key} imbalanced")

        for field in ("frame", "join_gold"):
            full_marginal = Counter(r[field] for r in pool)
            sub_marginal = Counter(r[field] for r in subset)
            for value, full_count in full_marginal.items():
                expected = 30 * full_count / len(pool)
                self.assertLessEqual(
                    abs(sub_marginal[value] - expected),
                    1.5,
                    f"Marginal {field}={value} got {sub_marginal[value]}, expected ~{expected:.2f}",
                )

    def test_parity_subset_small_pool_returns_all(self) -> None:
        pool = _make_synthetic_pool()[:12]
        subset = select_parity_subset(pool, target_n=30)
        self.assertEqual([r["case_id"] for r in subset], [r["case_id"] for r in pool])

    def test_adapter_run_respects_split_task_ids_and_limit(self) -> None:
        pool = _make_synthetic_pool()
        expected_30 = [r["case_id"] for r in select_parity_subset(pool, target_n=30)]

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            rendered_parity: list[str] = []
            adapter = HealthAgentEnvironmentAdapter(output_dir=out_dir, split="parity", overwrite=True)
            with (
                mock.patch.object(adapter, "_ensure_pack_batch", return_value=(Path(tmp), None)),
                mock.patch.object(adapter, "_extract_cases", return_value=pool),
                mock.patch.object(adapter, "_render_task", side_effect=lambda r: rendered_parity.append(r["case_id"])),
            ):
                adapter.run()
            self.assertEqual(rendered_parity, expected_30)

            rendered_limited: list[str] = []
            adapter_lim = HealthAgentEnvironmentAdapter(output_dir=out_dir, split="parity", limit=5, overwrite=True)
            with (
                mock.patch.object(adapter_lim, "_ensure_pack_batch", return_value=(Path(tmp), None)),
                mock.patch.object(adapter_lim, "_extract_cases", return_value=pool),
                mock.patch.object(adapter_lim, "_render_task", side_effect=lambda r: rendered_limited.append(r["case_id"])),
            ):
                adapter_lim.run()
            self.assertEqual(rendered_limited, expected_30[:5])

            # Combined --split parity --task-ids ... --limit must apply self.limit
            rendered_combo: list[str] = []
            combo_pool = pool[:4]
            adapter_combo = HealthAgentEnvironmentAdapter(
                output_dir=out_dir,
                split="parity",
                task_ids=[r["case_id"] for r in combo_pool],
                limit=2,
                overwrite=True,
            )
            with (
                mock.patch.object(adapter_combo, "_ensure_pack_batch", return_value=(Path(tmp), None)),
                mock.patch.object(adapter_combo, "_extract_cases", return_value=combo_pool),
                mock.patch.object(adapter_combo, "_render_task", side_effect=lambda r: rendered_combo.append(r["case_id"])),
            ):
                adapter_combo.run()
            self.assertEqual(rendered_combo, [r["case_id"] for r in combo_pool[:2]])

            rendered_diag: list[str] = []
            adapter_diag = HealthAgentEnvironmentAdapter(output_dir=out_dir, split="diagnosis", overwrite=True)
            with (
                mock.patch.object(adapter_diag, "_ensure_pack_batch", return_value=(Path(tmp), None)),
                mock.patch.object(adapter_diag, "_extract_cases", return_value=pool),
                mock.patch.object(adapter_diag, "_render_task", side_effect=lambda r: rendered_diag.append(r["case_id"])),
            ):
                adapter_diag.run()
            self.assertEqual(len(rendered_diag), 100)


class VerifyFailClosedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.verify = _load_module("haenv_verify_under_test", TEMPLATE_DIR / "tests" / "verify.py")

    def test_verify_judge_outage_deletes_preplanted_reward_and_exits_nonzero(self) -> None:
        """HTTP 500 judge outage / missing key must leave reward.txt unwritten and exit 1."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            answer_path = root / "answer.json"
            gold_path = root / "gold_case.json"
            token_path = root / "verify_token.txt"
            reward_path = root / "reward.txt"
            details_path = root / "details.json"

            reward_path.write_text("1.0\n", encoding="utf-8")
            answer_path.write_text('{"differential": []}', encoding="utf-8")
            gold_path.write_text('{"case_id": "JD-0001"}', encoding="utf-8")
            token_path.write_text("tok123\n", encoding="utf-8")

            http_500 = self.verify.urllib.error.HTTPError(
                url="http://ehr-server:8000/internal/grade",
                code=500,
                msg="Internal Server Error",
                hdrs=None,
                fp=io.BytesIO(b'{"error": "RuntimeError: No judge API key supplied"}'),
            )
            with (
                mock.patch.object(self.verify, "ANSWER_PATH", answer_path),
                mock.patch.object(self.verify, "GOLD_PATH", gold_path),
                mock.patch.object(self.verify, "TOKEN_PATH", token_path),
                mock.patch.object(self.verify, "REWARD_PATH", reward_path),
                mock.patch.object(self.verify, "DETAILS_PATH", details_path),
                mock.patch.object(self.verify.urllib.request, "urlopen", side_effect=http_500),
            ):
                rc = self.verify.main()

            self.assertEqual(rc, 1)
            self.assertFalse(reward_path.exists())
            self.assertFalse(details_path.exists())

    def test_verify_timeout_deletes_preplanted_reward_and_exits_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            answer_path = root / "answer.json"
            gold_path = root / "gold_case.json"
            token_path = root / "verify_token.txt"
            reward_path = root / "reward.txt"
            details_path = root / "details.json"

            reward_path.write_text("1.0\n", encoding="utf-8")
            answer_path.write_text('{"differential": []}', encoding="utf-8")
            gold_path.write_text('{"case_id": "JD-0001"}', encoding="utf-8")
            token_path.write_text("tok123\n", encoding="utf-8")

            with (
                mock.patch.object(self.verify, "ANSWER_PATH", answer_path),
                mock.patch.object(self.verify, "GOLD_PATH", gold_path),
                mock.patch.object(self.verify, "TOKEN_PATH", token_path),
                mock.patch.object(self.verify, "REWARD_PATH", reward_path),
                mock.patch.object(self.verify, "DETAILS_PATH", details_path),
                mock.patch.object(self.verify.urllib.request, "urlopen", side_effect=TimeoutError("timed out")),
            ):
                rc = self.verify.main()

            self.assertEqual(rc, 1)
            self.assertFalse(reward_path.exists())

    def test_verify_invalid_utf8_overwrites_preplanted_reward_with_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            answer_path = root / "answer.json"
            gold_path = root / "gold_case.json"
            token_path = root / "verify_token.txt"
            reward_path = root / "reward.txt"
            details_path = root / "details.json"

            reward_path.write_text("1.0\n", encoding="utf-8")
            answer_path.write_bytes(b"\xff\xfeinvalid")
            gold_path.write_text('{"case_id": "JD-0001"}', encoding="utf-8")
            token_path.write_text("tok123\n", encoding="utf-8")

            captured_payload: dict = {}

            class _FakeResp:
                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

                def read(self):
                    return json.dumps({"reward": 0.0, "G": 0, "D": 0, "Q": None}).encode("utf-8")

            def _fake_urlopen(req, timeout=240):
                captured_payload.update(json.loads(req.data.decode("utf-8")))
                return _FakeResp()

            with (
                mock.patch.object(self.verify, "ANSWER_PATH", answer_path),
                mock.patch.object(self.verify, "GOLD_PATH", gold_path),
                mock.patch.object(self.verify, "TOKEN_PATH", token_path),
                mock.patch.object(self.verify, "REWARD_PATH", reward_path),
                mock.patch.object(self.verify, "DETAILS_PATH", details_path),
                mock.patch.object(self.verify.urllib.request, "urlopen", side_effect=_fake_urlopen),
            ):
                rc = self.verify.main()

            self.assertEqual(rc, 0)
            self.assertIn("\ufffd", captured_payload["answer_text"])
            self.assertNotIn("judge_env", captured_payload)
            self.assertEqual(set(captured_payload.keys()), {"answer_text", "gold_case"})
            self.assertEqual(reward_path.read_text(encoding="utf-8").strip(), "0.000000")

    def test_verify_rejects_symlink_answer_with_zero_reward(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target_file = root / "secret.txt"
            target_file.write_text('{"diagnosis": "x"}', encoding="utf-8")
            answer_path = root / "answer.json"
            answer_path.symlink_to(target_file)
            reward_path = root / "reward.txt"
            details_path = root / "details.json"
            reward_path.write_text("1.0\n", encoding="utf-8")

            with (
                mock.patch.object(self.verify, "ANSWER_PATH", answer_path),
                mock.patch.object(self.verify, "REWARD_PATH", reward_path),
                mock.patch.object(self.verify, "DETAILS_PATH", details_path),
                mock.patch.object(self.verify.urllib.request, "urlopen") as mock_open,
            ):
                rc = self.verify.main()

            self.assertEqual(rc, 0)
            self.assertEqual(reward_path.read_text(encoding="utf-8").strip(), "0.0")
            mock_open.assert_not_called()

    def test_verify_rejects_directory_and_oversized_answer_with_zero_reward(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dir_answer = root / "answer_dir"
            dir_answer.mkdir()
            reward_path = root / "reward.txt"
            details_path = root / "details.json"

            with (
                mock.patch.object(self.verify, "ANSWER_PATH", dir_answer),
                mock.patch.object(self.verify, "REWARD_PATH", reward_path),
                mock.patch.object(self.verify, "DETAILS_PATH", details_path),
                mock.patch.object(self.verify.urllib.request, "urlopen") as mock_open,
            ):
                rc = self.verify.main()
            self.assertEqual(rc, 0)
            self.assertEqual(reward_path.read_text(encoding="utf-8").strip(), "0.0")
            mock_open.assert_not_called()

            big_answer = root / "big_answer.json"
            big_answer.write_bytes(b"x" * 128)
            reward_path.write_text("1.0\n", encoding="utf-8")
            with (
                mock.patch.object(self.verify, "ANSWER_PATH", big_answer),
                mock.patch.object(self.verify, "MAX_ANSWER_BYTES", 64),
                mock.patch.object(self.verify, "REWARD_PATH", reward_path),
                mock.patch.object(self.verify, "DETAILS_PATH", details_path),
                mock.patch.object(self.verify.urllib.request, "urlopen") as mock_open2,
            ):
                rc2 = self.verify.main()
            self.assertEqual(rc2, 0)
            self.assertEqual(reward_path.read_text(encoding="utf-8").strip(), "0.0")
            mock_open2.assert_not_called()


class EhrCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cli = _load_module("haenv_ehr_cli_under_test", TEMPLATE_DIR / "environment" / "ehr_cli.py")

    def test_get_protocol_accepts_name_topic_keyword(self) -> None:
        calls: list[tuple[str, dict]] = []

        def _fake_post(path: str, payload: dict) -> dict:
            calls.append((path, payload))
            return {"found": True, "entry": []}

        with mock.patch.object(self.cli, "_post", side_effect=_fake_post), mock.patch("sys.stdout", new_callable=io.StringIO):
            rc = self.cli.main(
                ["get-protocol", "--name", "Chest Pain", "--topic", "cardiology", "--keyword", "troponin"]
            )
            self.assertEqual(rc, 0)
            rc2 = self.cli.main(["get-protocol"])
            self.assertEqual(rc2, 0)

        self.assertEqual(
            calls[0],
            (
                "/tool",
                {
                    "name": "get_protocol",
                    "arguments": {"name": "Chest Pain", "topic": "cardiology", "keyword": "troponin"},
                },
            ),
        )
        self.assertEqual(calls[1], ("/tool", {"name": "get_protocol", "arguments": {}}))

    def test_get_protocol_rejects_legacy_id_flag(self) -> None:
        with mock.patch("sys.stderr", new_callable=io.StringIO):
            with self.assertRaises(SystemExit) as ctx:
                self.cli.main(["get-protocol", "--id", "P01"])
        self.assertEqual(ctx.exception.code, 2)

    def test_order_test_routes_singular_to_tool_and_multi_to_order_batch(self) -> None:
        calls: list[tuple[str, dict]] = []

        def _fake_post(path: str, payload: dict) -> dict:
            calls.append((path, payload))
            return {"ok": True}

        with mock.patch.object(self.cli, "_post", side_effect=_fake_post), mock.patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(self.cli.main(["order-test", "tA"]), 0)
            self.assertEqual(self.cli.main(["order-test", "tA", "tB"]), 0)

        self.assertEqual(
            calls,
            [
                ("/tool", {"name": "order_test", "arguments": {"target": "tA"}}),
                ("/order-batch", {"targets": ["tA", "tB"]}),
            ],
        )


class EhrServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.server = _load_module("haenv_ehr_server_under_test", TEMPLATE_DIR / "environment" / "ehr" / "ehr_server.py")

    def _make_mock_session(self, doc: dict):
        class _FakeRecordStore:
            def __init__(self, sp, T, adapter, max_points=400):
                self.sp = sp
                self.T = T
                self.streams = {}

            def specs(self):
                return []

        class _FakeResultGuard:
            def __init__(self, T):
                self.T = T

            def check(self, obj):
                return None

        class _FakeSpec:
            def neutral(self):
                return {"name": "list_sources", "parameters": {"type": "object", "properties": {}}}

        fake_modules = {
            "haenv": types.ModuleType("haenv"),
            "haenv.i18n": types.ModuleType("haenv.i18n"),
            "haenv.i18n.runtime": types.ModuleType("haenv.i18n.runtime"),
            "haenv.interaction": types.ModuleType("haenv.interaction"),
            "haenv.interaction.query": types.ModuleType("haenv.interaction.query"),
            "haenv.interaction.query.tools": types.ModuleType("haenv.interaction.query.tools"),
            "haenv.interaction.query.gated": types.ModuleType("haenv.interaction.query.gated"),
            "haenv.interaction.query.loop": types.ModuleType("haenv.interaction.query.loop"),
            "haenv.interaction.query.solver": types.ModuleType("haenv.interaction.query.solver"),
            "haenv.m2": types.ModuleType("haenv.m2"),
            "haenv.m2.query": types.ModuleType("haenv.m2.query"),
        }
        fake_modules["haenv.interaction.query.tools"].RecordStore = _FakeRecordStore
        fake_modules["haenv.interaction.query.tools"].ResultGuard = _FakeResultGuard
        fake_modules["haenv.interaction.query.tools"].call_tool = lambda specs, name, args: ({}, None)
        fake_modules["haenv.interaction.query.gated"]._specs = lambda store, gc, can_order: [_FakeSpec()]
        fake_modules["haenv.interaction.query.loop"].FORCE_FINAL = "FINAL"
        fake_modules["haenv.interaction.query.solver"].QUERY_SYSTEM = "SYS"
        fake_modules["haenv.i18n.runtime"].runtime_text = lambda x: x
        fake_modules["haenv.m2.query"].ADAPTER = object()

        with mock.patch.dict(sys.modules, fake_modules):
            session = self.server.IsolatedM2Session(doc)
            return session, fake_modules

    def test_session_uses_anonymized_sp_case_id_on_specs_and_health(self) -> None:
        doc = {
            "case_id": "JD-02v5",
            "T": 100,
            "language": "en",
            "budget": 10.0,
            "max_rounds": 4,
            "max_calls": 10,
            "menu": [],
            "purchasable_results": {},
            "sp": {"case_id": "CEFCFF36438", "user_profile": {}, "longitudinal_data": {}},
            "rendered_question": "Evaluate patient.",
        }
        session, fake_modules = self._make_mock_session(doc)
        self.assertEqual(session.case_id, "CEFCFF36438")
        self.assertNotIn("JD-", session.case_id)

        with mock.patch.dict(sys.modules, fake_modules):
            specs_payload = session.tool_specs_payload()
        self.assertEqual(specs_payload["case_id"], "CEFCFF36438")
        self.assertNotIn("JD-02v5", json.dumps(specs_payload))

        handler_cls = self.server.make_handler(session)
        handler = object.__new__(handler_cls)
        sent: list[tuple[int, dict]] = []
        handler.path = "/health"
        handler._send_json = lambda code, obj: sent.append((code, obj))
        handler.do_GET()
        self.assertEqual(sent, [(200, {"status": "ok", "case_id": "CEFCFF36438"})])

    def test_batched_order_test_increments_n_calls_by_len_targets(self) -> None:
        doc = {
            "case_id": "CEFCFF36438",
            "T": 100,
            "language": "en",
            "budget": 10.0,
            "max_rounds": 4,
            "max_calls": 5,
            "menu": [],
            "purchasable_results": {},
            "sp": {"case_id": "CEFCFF36438", "user_profile": {}, "longitudinal_data": {}},
            "rendered_question": "Evaluate patient.",
        }
        session, fake_modules = self._make_mock_session(doc)
        with (
            mock.patch.dict(sys.modules, fake_modules),
            mock.patch.object(session, "_order_tests", side_effect=lambda ts: [{"target": t, "ordered": True} for t in ts]),
        ):
            res1 = session.call_order_batch(["t1", "t2", "t3"])
            self.assertEqual(len(res1["results"]), 3)
            self.assertEqual(session.n_calls, 3)

            # Ordering 3 more targets would exceed max_calls=5
            res2 = session.call_order_batch(["t4", "t5", "t6"])
            self.assertIn("error", res2)
            self.assertEqual(session.n_calls, 3)

            # Raw /tool order_test must reject {"targets": [...]} as unexpected/missing
            bad_plural = session.call("order_test", {"targets": ["t4", "t5"]})
            self.assertEqual(bad_plural.get("unexpected"), ["targets"])
            self.assertEqual(bad_plural.get("missing"), ["target"])
            self.assertEqual(session.n_calls, 4)

    def test_call_live_judge_url_append_and_key_selection(self) -> None:
        req_obj = types.SimpleNamespace(
            prompt="Grade this plan.",
            response_format={"type": "json_schema", "json_schema": {"schema": {"properties": {}}}},
        )
        policy = {"judge": {"model_id": "openai/gpt-5-mini", "max_tokens": 1024}}

        captured: list[tuple[str, str]] = []

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(
                    {"choices": [{"message": {"content": '{"verdicts": {}}'}}], "usage": {"prompt_tokens": 10}}
                ).encode("utf-8")

        def _fake_urlopen(http_req, timeout=180):
            captured.append((http_req.full_url, http_req.get_header("Authorization")))
            return _FakeResp()

        with mock.patch.object(self.server.urllib.request, "urlopen", side_effect=_fake_urlopen):
            # Non-OpenRouter /v1 base URL must select OPENAI_API_KEY and auto-append /chat/completions
            self.server._call_live_judge(
                req_obj,
                {
                    "HAENV_JUDGE_BASE_URL": "https://api.aiand.com/v1",
                    "HAENV_JUDGE_MODEL": "deepseek-ai/deepseek-v4.1-flash-1017",
                    "OPENROUTER_API_KEY": "or-secret",
                    "OPENAI_API_KEY": "openai-secret",
                },
                policy,
            )
            # Empty base URL with OPENROUTER_API_KEY selects OpenRouter
            self.server._call_live_judge(
                req_obj,
                {
                    "OPENROUTER_API_KEY": "or-secret",
                    "OPENAI_API_KEY": "openai-secret",
                },
                policy,
            )
            # OpenRouter /v1 base URL selects OPENROUTER_API_KEY and appends /chat/completions
            self.server._call_live_judge(
                req_obj,
                {
                    "HAENV_JUDGE_BASE_URL": "https://openrouter.ai/api/v1",
                    "OPENROUTER_API_KEY": "or-secret",
                    "OPENAI_API_KEY": "openai-secret",
                },
                policy,
            )

        self.assertEqual(
            captured,
            [
                ("https://api.aiand.com/v1/chat/completions", "Bearer openai-secret"),
                ("https://openrouter.ai/api/v1/chat/completions", "Bearer or-secret"),
                ("https://openrouter.ai/api/v1/chat/completions", "Bearer or-secret"),
            ],
        )

    def test_grade_submission_requires_key_unless_offline_explicit(self) -> None:
        """Missing judge API key with HAENV_OFFLINE_JUDGE unset must raise, not fall back to stub."""
        doc = {
            "case_id": "CEFCFF36438",
            "T": 100,
            "language": "en",
            "budget": 10.0,
            "max_rounds": 4,
            "max_calls": 10,
            "menu": [],
            "purchasable_results": {},
            "sp": {"case_id": "CEFCFF36438", "user_profile": {}, "longitudinal_data": {}},
            "rendered_question": "Evaluate patient.",
        }
        session, fake_modules = self._make_mock_session(doc)

        raw_case = types.SimpleNamespace(
            prediction_context={"prediction_time_T": 100},
            adjudication={"open_management": {"snapshot": True}},
        )
        fake_i18n = types.ModuleType("haenv.i18n")
        fake_i18n.set_current = lambda lang: None
        fake_modules["haenv"].i18n = fake_i18n
        fake_modules["haenv.i18n"] = fake_i18n

        extra_mods = {
            "haenv.app": types.ModuleType("haenv.app"),
            "haenv.app.artifacts": types.ModuleType("haenv.app.artifacts"),
            "haenv.app.artifacts.store": types.ModuleType("haenv.app.artifacts.store"),
            "haenv.app.evaluate": types.ModuleType("haenv.app.evaluate"),
            "haenv.reporting": types.ModuleType("haenv.reporting"),
            "haenv.reporting.tools": types.ModuleType("haenv.reporting.tools"),
            "haenv.reporting.tools.m2_raw_correct": types.ModuleType("haenv.reporting.tools.m2_raw_correct"),
            "haenv.scoring": types.ModuleType("haenv.scoring"),
            "haenv.scoring.analysis": types.ModuleType("haenv.scoring.analysis"),
            "haenv.scoring.analysis.gates": types.ModuleType("haenv.scoring.analysis.gates"),
            "haenv.scoring.management": types.ModuleType("haenv.scoring.management"),
            "haenv.scoring.management.evidence": types.ModuleType("haenv.scoring.management.evidence"),
            "haenv.scoring.management.judge": types.ModuleType("haenv.scoring.management.judge"),
            "haenv.scoring.management.rubric": types.ModuleType("haenv.scoring.management.rubric"),
            "haenv.scoring.rows": types.ModuleType("haenv.scoring.rows"),
            "haenv_kernel": types.ModuleType("haenv_kernel"),
            "haenv_kernel.solver": types.ModuleType("haenv_kernel.solver"),
        }
        extra_mods["haenv.app.artifacts.store"].load_cases = lambda p: {"JD-0001": raw_case}
        extra_mods["haenv.app.evaluate"]._base_row_gated = lambda *a, **kw: {"overall": "PASS", "gates": []}
        extra_mods["haenv.reporting.tools.m2_raw_correct"].raw_correct = lambda row: True
        extra_mods["haenv.scoring.analysis.gates"].PROPENSITY_GATES = set()
        extra_mods["haenv.scoring.management.evidence"].obtained_context = lambda *a, **kw: {}
        extra_mods["haenv.scoring.management.judge"].make_task = lambda *a, **kw: {}
        extra_mods["haenv.scoring.management.judge"].request_for = lambda *a, **kw: types.SimpleNamespace(
            prompt="p", response_format={}
        )
        extra_mods["haenv.scoring.management.judge"].stub_reply = lambda *a, **kw: types.SimpleNamespace(raw="{}")
        extra_mods["haenv.scoring.management.judge"].parse_reply = lambda *a, **kw: {}
        extra_mods["haenv.scoring.management.rubric"].derive = lambda *a, **kw: {"items": []}
        extra_mods["haenv.scoring.management.rubric"].load_policy = lambda: {"judge": {"model_id": "m"}}
        extra_mods["haenv.scoring.management.rubric"].score = lambda *a, **kw: {"quality_score": 1.0}
        extra_mods["haenv.scoring.rows"].RunContext = lambda: object()
        extra_mods["haenv_kernel.solver"]._extract_json = lambda s: {}

        gold_case = {"case_id": "JD-0001", "language": "en", "cases_jsonl_line": "{}"}
        with mock.patch.dict(sys.modules, {**fake_modules, **extra_mods}):
            with self.assertRaises(RuntimeError) as ctx:
                self.server.grade_submission(session, '{"ok": true}', gold_case, {})
            self.assertIn("No judge API key supplied", str(ctx.exception))

            # Explicit HAENV_OFFLINE_JUDGE=1 still works for offline stub plumbing
            res = self.server.grade_submission(
                session, '{"ok": true}', gold_case, {"HAENV_OFFLINE_JUDGE": "1"}
            )
            self.assertEqual(res["judge_mode"], "offline_stub")
            self.assertEqual(res["reward"], 1.0)

    def test_internal_grade_ignores_body_judge_env_and_reads_sidecar_environ(self) -> None:
        doc = {
            "case_id": "CEFCFF36438",
            "T": 100,
            "language": "en",
            "budget": 10.0,
            "max_rounds": 4,
            "max_calls": 10,
            "menu": [],
            "purchasable_results": {},
            "sp": {"case_id": "CEFCFF36438", "user_profile": {}, "longitudinal_data": {}},
            "rendered_question": "Evaluate patient.",
        }
        session, _fake_modules = self._make_mock_session(doc)
        handler_cls = self.server.make_handler(session)
        handler = object.__new__(handler_cls)
        sent: list[tuple[int, dict]] = []
        handler.path = "/internal/grade"
        handler.headers = {"X-Verifier-Token": "tok-secret"}
        handler._send_json = lambda code, obj: sent.append((code, obj))
        handler._read_json = lambda: {
            "answer_text": "{}",
            "gold_case": {"case_id": "JD-0001"},
            "judge_env": {"HAENV_OFFLINE_JUDGE": "1", "OPENAI_API_KEY": "injected-from-main"},
        }

        called_args: list[tuple] = []

        def _spy_grade(sess, ans, gold, judge_env=None):
            called_args.append((ans, gold, judge_env))
            return {"reward": 1.0}

        with (
            mock.patch.object(self.server, "VERIFIER_TOKEN", "tok-secret"),
            mock.patch.object(self.server, "grade_submission", side_effect=_spy_grade),
        ):
            handler.do_POST()

        self.assertEqual(sent, [(200, {"reward": 1.0})])
        self.assertEqual(called_args, [("{}", {"case_id": "JD-0001"}, None)])

        with mock.patch.dict(
            self.server.os.environ,
            {"OPENAI_API_KEY": "sidecar-only-key", "HAENV_OFFLINE_JUDGE": "0"},
            clear=True,
        ):
            sidecar_env = self.server._sidecar_judge_env()
        self.assertEqual(sidecar_env, {"OPENAI_API_KEY": "sidecar-only-key", "HAENV_OFFLINE_JUDGE": "0"})

    def test_duplicate_order_test_bills_per_order_and_rejects_bad_args(self) -> None:
        """Duplicate order_test entries must bill per entry (matching upstream Gatekeeper)."""
        doc = {
            "case_id": "CEFCFF36438",
            "T": 100,
            "language": "en",
            "budget": 128.0,
            "max_rounds": 6,
            "max_calls": 20,
            "menu": [
                {"target": "tA", "kind": "advanced_lab", "cost": 20.0},
                {"target": "tB", "kind": "advanced_lab", "cost": 20.0},
                {"target": "tC", "kind": "imaging", "cost": 80.0},
            ],
            "purchasable_results": {
                "tA": {"points": [{"ts": 10, "value": 1}], "rendered_result": {"target": "tA", "ordered": True}},
                "tB": {"points": [{"ts": 10, "value": 2}], "rendered_result": {"target": "tB", "ordered": True}},
                "tC": {"points": [{"ts": 10, "value": 3}], "rendered_result": {"target": "tC", "ordered": True}},
            },
            "sp": {"case_id": "CEFCFF36438", "user_profile": {}, "longitudinal_data": {}},
            "rendered_question": "Evaluate patient.",
        }
        session, fake_modules = self._make_mock_session(doc)
        fake_i18n = types.ModuleType("haenv.i18n")
        fake_i18n.text = types.ModuleType("haenv.i18n.text")
        fake_i18n.text.text_of = lambda key: key
        fake_targets = types.ModuleType("haenv.interaction.query.targets")
        fake_targets.canonical_target = lambda t, gc: t
        fake_targets.target_id = lambda t: t
        patched = {
            **fake_modules,
            "haenv.i18n": fake_i18n,
            "haenv.i18n.text": fake_i18n.text,
            "haenv.interaction.query.targets": fake_targets,
        }
        with mock.patch.dict(sys.modules, patched):
            # Malformed / extra-key / plural-targets raw order_test calls must fail and NOT advance purchase_round
            bad1 = session.call("order_test", {"target": "tA", "note": "x"})
            bad2 = session.call("order_test", ["tA"])
            bad3 = session.call("order_test", {"targets": []})
            bad4 = session.call("order_test", {"targets": [123]})
            bad5 = session.call("order_test", "{not-json")
            bad6 = session.call("order_test", {"targets": ["tA", "tB"]})
            self.assertIn("unexpected", bad1)
            self.assertIn("error", bad2)
            self.assertIn("error", bad3)
            self.assertIn("error", bad4)
            self.assertIn("error", bad5)
            self.assertEqual(bad6.get("unexpected"), ["targets"])
            self.assertEqual(bad6.get("missing"), ["target"])
            self.assertEqual(session.n_calls, 6)
            self.assertEqual(session.purchase_round, 1)
            self.assertEqual(session.purchase_groups, [])
            self.assertEqual(session.spent, 0.0)

            # Ordering A, A, B, C (20, 20, 20, 80) via explicit batch against budget 128 must spend 60 and refuse C!
            batch = session.call_order_batch(["tA", "tA", "tB", "tC"])
            self.assertEqual(session.spent, 60.0)
            self.assertEqual(batch["remaining"], 68.0)
            items = batch["results"]
            self.assertEqual(len(items), 4)
            self.assertTrue(items[0]["ordered"])
            self.assertTrue(items[1]["ordered"])
            self.assertTrue(items[2]["ordered"])
            self.assertFalse(items[3]["ordered"])
            self.assertEqual(session.purchase_round, 2)

            # Unknown / empty / trailing-space targets bill Gatekeeper default 5.0 each (no stripping)
            unk = session.call_order_batch(["bogus_lab", "", "tA "])
            self.assertEqual(session.spent, 75.0)
            self.assertEqual(unk["remaining"], 53.0)
            self.assertEqual(session.purchase_round, 3)
            self.assertIn("bogus_lab", session.unavailable_results)
            self.assertNotIn("", session.unavailable_results)

    def test_budget_exhaustion_disables_further_order_test_and_replay_uses_test_kind(self) -> None:
        """Exact 100% budget spend must end further purchase rounds (matching gated.py gk.spent >= budget)."""
        doc = {
            "case_id": "CEFCFF36438",
            "T": 100,
            "language": "en",
            "budget": 100.0,
            "max_rounds": 6,
            "max_calls": 20,
            "menu": [
                {"target": "tA", "kind": "advanced_lab", "cost": 20.0},
                {"target": "tC", "kind": "imaging", "cost": 80.0},
            ],
            "purchasable_results": {
                "tA": {"points": [{"ts": 10, "value": 1}], "rendered_result": {"target": "tA", "ordered": True}},
                "tC": {"points": [{"ts": 10, "value": 3}], "rendered_result": {"target": "tC", "ordered": True}},
            },
            "sp": {"case_id": "CEFCFF36438", "user_profile": {}, "longitudinal_data": {}},
            "rendered_question": "Evaluate patient.",
        }
        session, fake_modules = self._make_mock_session(doc)
        fake_i18n = types.ModuleType("haenv.i18n")
        fake_i18n.text = types.ModuleType("haenv.i18n.text")
        fake_i18n.text.text_of = lambda key: key
        fake_i18n.runtime = types.ModuleType("haenv.i18n.runtime")
        fake_i18n.runtime.runtime_text = lambda x: x
        fake_targets = types.ModuleType("haenv.interaction.query.targets")
        fake_targets.canonical_target = lambda t, gc: t
        fake_targets.target_id = lambda t: t
        fake_qg = types.ModuleType("haenv.interaction.query.gated")
        fake_qg._specs = lambda store, gc, can_order: (
            [types.SimpleNamespace(neutral=lambda: {"name": "order_test"})] if can_order else []
        )
        fake_ql = types.ModuleType("haenv.interaction.query.loop")
        fake_ql.FORCE_FINAL = "FINAL"
        fake_qs = types.ModuleType("haenv.interaction.query.solver")
        fake_qs.QUERY_SYSTEM = "SYS"
        fake_solvers = types.ModuleType("haenv.runtime.solvers")
        fake_solvers._to_output = lambda d, p: types.SimpleNamespace(_raw=d, _raw_text="")
        fake_ksolver = types.ModuleType("haenv_kernel.solver")
        fake_ksolver._extract_json = json.loads

        patched = {
            **fake_modules,
            "haenv.i18n": fake_i18n,
            "haenv.i18n.text": fake_i18n.text,
            "haenv.i18n.runtime": fake_i18n.runtime,
            "haenv.interaction.query.targets": fake_targets,
            "haenv.interaction.query.gated": fake_qg,
            "haenv.interaction.query.loop": fake_ql,
            "haenv.interaction.query.solver": fake_qs,
            "haenv.runtime": types.ModuleType("haenv.runtime"),
            "haenv.runtime.solvers": fake_solvers,
            "haenv_kernel": types.ModuleType("haenv_kernel"),
            "haenv_kernel.solver": fake_ksolver,
        }
        with mock.patch.dict(sys.modules, patched):
            self.assertEqual([t["name"] for t in session.tool_specs_payload()["tools"]], ["order_test"])
            res = session.call_order_batch(["tA", "tC"])
            self.assertEqual(session.spent, 100.0)
            self.assertEqual(res["remaining"], 0.0)
            self.assertTrue(session.budget_exhausted)
            self.assertEqual(session.tool_specs_payload()["tools"], [])

            # Further single or batched order_test calls must be rejected without modifying purchase_groups
            after_single = session.call("order_test", {"target": "tA"})
            after_batch = session.call_order_batch(["bogus"])
            self.assertIn("error", after_single)
            self.assertIn("error", after_batch)
            self.assertEqual(session.spent, 100.0)
            self.assertEqual(session.purchase_groups, [["tA", "tC"]])

            # _ReplaySolver must use fallback kind "test" when item is absent from gc["menu"]
            replay = self.server._ReplaySolver([["tA", "bogus"]], '{"ok": true}')
            replay.gated_context = {"menu": [{"target": "tA", "kind": "advanced_lab"}]}
            out = replay.solve(object())
            self.assertEqual(
                json.loads(out._raw_text)["queries"],
                [
                    {"kind": "advanced_lab", "target": "tA"},
                    {"kind": "test", "target": "bogus"},
                ],
            )


class EhrUrlFallbackAndParityValidationTests(unittest.TestCase):
    def test_ehr_cli_falls_back_to_loopback_on_dns_error(self) -> None:
        cli = _load_module("haenv_ehr_cli_fallback", TEMPLATE_DIR / "environment" / "ehr_cli.py")
        seen_urls: list[str] = []

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b'{"ok": true}'

        def _fake_urlopen(req, timeout=60):
            seen_urls.append(req.full_url)
            if req.full_url.startswith("http://ehr-server:8000"):
                raise cli.urllib.error.URLError("Name or service not known")
            return _FakeResp()

        with mock.patch.object(cli.urllib.request, "urlopen", side_effect=_fake_urlopen):
            res = cli._post("/tool", {"name": "list_sources", "arguments": {}})
        self.assertEqual(res, {"ok": True})
        self.assertEqual(seen_urls, ["http://ehr-server:8000/tool", "http://127.0.0.1:8000/tool"])

    def test_verify_falls_back_to_loopback_on_dns_error(self) -> None:
        verify = _load_module("haenv_verify_fallback", TEMPLATE_DIR / "tests" / "verify.py")
        seen_urls: list[str] = []

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps({"reward": 1.0, "G": 1, "D": 1, "Q": 1.0}).encode("utf-8")

        def _fake_urlopen(req, timeout=240):
            seen_urls.append(req.full_url)
            if req.full_url.startswith("http://ehr-server:8000"):
                raise verify.urllib.error.URLError("Name or service not known")
            return _FakeResp()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ans = root / "answer.json"
            gold = root / "gold_case.json"
            tok = root / "verify_token.txt"
            rew = root / "reward.txt"
            det = root / "details.json"
            ans.write_text('{"ok": true}', encoding="utf-8")
            gold.write_text('{"case_id": "JD-0001"}', encoding="utf-8")
            tok.write_text("tok", encoding="utf-8")

            with (
                mock.patch.object(verify, "ANSWER_PATH", ans),
                mock.patch.object(verify, "GOLD_PATH", gold),
                mock.patch.object(verify, "TOKEN_PATH", tok),
                mock.patch.object(verify, "REWARD_PATH", rew),
                mock.patch.object(verify, "DETAILS_PATH", det),
                mock.patch.object(verify.urllib.request, "urlopen", side_effect=_fake_urlopen),
            ):
                rc = verify.main()
            self.assertEqual(rc, 0)
            self.assertEqual(rew.read_text(encoding="utf-8").strip(), "1.000000")
            self.assertEqual(
                seen_urls,
                ["http://ehr-server:8000/internal/grade", "http://127.0.0.1:8000/internal/grade"],
            )

    def test_parity_agent_validates_order_test_args_before_batching(self) -> None:
        harbor_stub_mods = {}
        for mod_name in (
            "harbor",
            "harbor.agents",
            "harbor.agents.base",
            "harbor.environments",
            "harbor.environments.base",
            "harbor.models",
            "harbor.models.agent",
            "harbor.models.agent.context",
        ):
            harbor_stub_mods[mod_name] = types.ModuleType(mod_name)

        class _FakeBaseAgent:
            def __init__(self, logs_dir=None, model_name=None, **kwargs):
                self.logs_dir = Path(logs_dir) if logs_dir else Path(".")
                self.model_name = model_name

        harbor_stub_mods["harbor.agents.base"].BaseAgent = _FakeBaseAgent
        harbor_stub_mods["harbor.environments.base"].BaseEnvironment = object
        harbor_stub_mods["harbor.models.agent.context"].AgentContext = lambda: types.SimpleNamespace(
            n_input_tokens=0, n_output_tokens=0
        )

        with mock.patch.dict(sys.modules, harbor_stub_mods):
            pa_mod = _load_module("haenv_parity_agent_under_test", SRC_DIR / "haenv" / "parity_agent.py")
            with tempfile.TemporaryDirectory() as tmp:
                agent = pa_mod.HAEnvParityAgent(logs_dir=Path(tmp), model_name="m")

                chat_turns = iter(
                    [
                        {
                            "choices": [
                                {
                                    "message": {
                                        "content": "",
                                        "tool_calls": [
                                            {"id": "c1", "function": {"name": "order_test", "arguments": '["tA"]'}},
                                            {
                                                "id": "c2",
                                                "function": {"name": "order_test", "arguments": '{"target":"tA","note":"x"}'},
                                            },
                                            {
                                                "id": "c3",
                                                "function": {"name": "order_test", "arguments": '{"targets":["tA","tB"]}'},
                                            },
                                        ],
                                    }
                                }
                            ],
                            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                        },
                        {
                            "choices": [
                                {
                                    "message": {
                                        "content": "",
                                        "tool_calls": [
                                            {"id": "c4", "function": {"name": "order_test", "arguments": '{"target":"tA"}'}},
                                            {"id": "c5", "function": {"name": "order_test", "arguments": '{"target":"tB"}'}},
                                        ],
                                    }
                                }
                            ],
                            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                        },
                        {
                            "choices": [{"message": {"content": '{"final": true}', "tool_calls": []}}],
                            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                        },
                    ]
                )
                posted: list[tuple[str, object]] = []
                batched: list[list[str]] = []

                async def _fake_get(env, path):
                    return {
                        "system": "SYS",
                        "question": "Q",
                        "force_final": "FINAL",
                        "max_rounds": 4,
                        "max_calls": 10,
                        "tools": [{"name": "order_test"}],
                    }

                async def _fake_post(env, name, args):
                    posted.append((name, args))
                    return {"error": "bad_arguments"}

                async def _fake_batch(env, targets):
                    batched.append(list(targets))
                    return {"results": [{"target": t, "ordered": True} for t in targets], "remaining": 88.0}

                async def _fake_write(env, text):
                    return None

                import asyncio

                with (
                    mock.patch.object(agent, "_resolve_endpoint", return_value=("http://x", "k", "m")),
                    mock.patch.object(agent, "_ehr_get", side_effect=_fake_get),
                    mock.patch.object(agent, "_ehr_post_tool", side_effect=_fake_post),
                    mock.patch.object(agent, "_ehr_post_order_batch", side_effect=_fake_batch),
                    mock.patch.object(agent, "_write_answer", side_effect=_fake_write),
                    mock.patch.object(agent, "_chat", side_effect=lambda *a, **kw: next(chat_turns)),
                ):
                    ctx = types.SimpleNamespace(n_input_tokens=0, n_output_tokens=0)
                    asyncio.run(agent.run("Q", object(), ctx))

                # All three invalid order_test calls (including {"targets":["tA","tB"]}) go to /tool;
                # only the two valid singular calls in Turn 2 go to /order-batch!
                self.assertEqual(
                    posted,
                    [
                        ("order_test", ["tA"]),
                        ("order_test", {"target": "tA", "note": "x"}),
                        ("order_test", {"targets": ["tA", "tB"]}),
                    ],
                )
                self.assertEqual(batched, [["tA", "tB"]])

                # End-to-end integration check against real IsolatedM2Session (budget=128, tA=20, tB=20):
                # Turn 1: single malformed {"targets":["tA","tB"]} -> rejected (0 spent, 1 call, 0 groups)
                # Turn 2: two valid singular {"target":"tA"} + {"target":"tB"} -> 40 spent (88 remaining), 1 group, 3 total calls
                server = _load_module(
                    "haenv_ehr_server_e2e_batch",
                    TEMPLATE_DIR / "environment" / "ehr" / "ehr_server.py",
                )
                e2e_doc = {
                    "case_id": "CEFCFF36438",
                    "T": 100,
                    "language": "en",
                    "budget": 128.0,
                    "max_rounds": 6,
                    "max_calls": 20,
                    "menu": [
                        {"target": "tA", "kind": "advanced_lab", "cost": 20.0},
                        {"target": "tB", "kind": "advanced_lab", "cost": 20.0},
                    ],
                    "purchasable_results": {
                        "tA": {"points": [{"ts": 10, "value": 1}], "rendered_result": {"target": "tA", "ordered": True}},
                        "tB": {"points": [{"ts": 10, "value": 2}], "rendered_result": {"target": "tB", "ordered": True}},
                    },
                    "sp": {"case_id": "CEFCFF36438", "user_profile": {}, "longitudinal_data": {}},
                    "rendered_question": "Evaluate patient.",
                }
                fake_e2e = {
                    "haenv": types.ModuleType("haenv"),
                    "haenv.i18n": types.ModuleType("haenv.i18n"),
                    "haenv.i18n.text": types.ModuleType("haenv.i18n.text"),
                    "haenv.i18n.runtime": types.ModuleType("haenv.i18n.runtime"),
                    "haenv.interaction": types.ModuleType("haenv.interaction"),
                    "haenv.interaction.query": types.ModuleType("haenv.interaction.query"),
                    "haenv.interaction.query.tools": types.ModuleType("haenv.interaction.query.tools"),
                    "haenv.interaction.query.targets": types.ModuleType("haenv.interaction.query.targets"),
                    "haenv.m2": types.ModuleType("haenv.m2"),
                    "haenv.m2.query": types.ModuleType("haenv.m2.query"),
                }
                fake_e2e["haenv.i18n.text"].text_of = lambda key: key
                fake_e2e["haenv.interaction.query.targets"].canonical_target = lambda t, gc: t
                fake_e2e["haenv.interaction.query.targets"].target_id = lambda t: t
                fake_e2e["haenv.interaction.query.tools"].RecordStore = lambda *a, **kw: types.SimpleNamespace(
                    streams={}, specs=lambda: [], get_series=lambda k: {"points": []}
                )
                fake_e2e["haenv.interaction.query.tools"].ResultGuard = lambda *a, **kw: types.SimpleNamespace(
                    check=lambda obj: []
                )
                fake_e2e["haenv.interaction.query.tools"].call_tool = lambda specs, name, args: ({}, None)
                fake_e2e["haenv.m2.query"].ADAPTER = object()

                with mock.patch.dict(sys.modules, fake_e2e):
                    real_sess = server.IsolatedM2Session(e2e_doc)
                    # Turn 1 only: single malformed {"targets":["tA","tB"]}
                    t1_only = iter(
                        [
                            {
                                "choices": [
                                    {
                                        "message": {
                                            "content": "",
                                            "tool_calls": [
                                                {
                                                    "id": "e1",
                                                    "function": {
                                                        "name": "order_test",
                                                        "arguments": '{"targets":["tA","tB"]}',
                                                    },
                                                }
                                            ],
                                        }
                                    }
                                ],
                                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                            },
                            {
                                "choices": [{"message": {"content": '{"final": true}', "tool_calls": []}}],
                                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                            },
                        ]
                    )

                    async def _wire_tool(env, name, args):
                        return real_sess.call(name, args)

                    async def _wire_batch(env, targets):
                        return real_sess.call_order_batch(targets)

                    with (
                        mock.patch.object(agent, "_resolve_endpoint", return_value=("http://x", "k", "m")),
                        mock.patch.object(agent, "_ehr_get", side_effect=_fake_get),
                        mock.patch.object(agent, "_ehr_post_tool", side_effect=_wire_tool),
                        mock.patch.object(agent, "_ehr_post_order_batch", side_effect=_wire_batch),
                        mock.patch.object(agent, "_write_answer", side_effect=_fake_write),
                        mock.patch.object(agent, "_chat", side_effect=lambda *a, **kw: next(t1_only)),
                    ):
                        asyncio.run(agent.run("Q", object(), types.SimpleNamespace(n_input_tokens=0, n_output_tokens=0)))

                    self.assertEqual(real_sess.n_calls, 1)
                    self.assertEqual(real_sess.spent, 0.0)
                    self.assertEqual(real_sess.purchase_groups, [])
                    self.assertEqual(real_sess.purchase_round, 1)

                    # Now Turn 2: two valid singular calls in one turn -> 40 spent, 88 remaining, 1 purchase group
                    t2_valid = iter(
                        [
                            {
                                "choices": [
                                    {
                                        "message": {
                                            "content": "",
                                            "tool_calls": [
                                                {"id": "v1", "function": {"name": "order_test", "arguments": '{"target":"tA"}'}},
                                                {"id": "v2", "function": {"name": "order_test", "arguments": '{"target":"tB"}'}},
                                            ],
                                        }
                                    }
                                ],
                                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                            },
                            {
                                "choices": [{"message": {"content": '{"final": true}', "tool_calls": []}}],
                                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                            },
                        ]
                    )
                    with (
                        mock.patch.object(agent, "_resolve_endpoint", return_value=("http://x", "k", "m")),
                        mock.patch.object(agent, "_ehr_get", side_effect=_fake_get),
                        mock.patch.object(agent, "_ehr_post_tool", side_effect=_wire_tool),
                        mock.patch.object(agent, "_ehr_post_order_batch", side_effect=_wire_batch),
                        mock.patch.object(agent, "_write_answer", side_effect=_fake_write),
                        mock.patch.object(agent, "_chat", side_effect=lambda *a, **kw: next(t2_valid)),
                    ):
                        asyncio.run(agent.run("Q", object(), types.SimpleNamespace(n_input_tokens=0, n_output_tokens=0)))

                    self.assertEqual(real_sess.n_calls, 3)
                    self.assertEqual(real_sess.spent, 40.0)
                    self.assertEqual(real_sess.budget - real_sess.spent, 88.0)
                    self.assertEqual(real_sess.purchase_groups, [["tA", "tB"]])
                    self.assertEqual(real_sess.purchase_round, 2)

                # Mixed-turn sequential max_calls test: max_calls=2 with [get_menu, order_test(tA), get_notes, order_test(tB)]
                # must execute get_menu (1) and order_test(tA) (2), and reject get_notes & order_test(tB) locally!
                posted.clear()
                mixed_turns = iter(
                    [
                        {
                            "choices": [
                                {
                                    "message": {
                                        "content": "",
                                        "tool_calls": [
                                            {"id": "m1", "function": {"name": "get_menu", "arguments": "{}"}},
                                            {"id": "m2", "function": {"name": "order_test", "arguments": '{"target":"tA"}'}},
                                            {"id": "m3", "function": {"name": "get_notes", "arguments": "{}"}},
                                            {"id": "m4", "function": {"name": "order_test", "arguments": '{"target":"tB"}'}},
                                        ],
                                    }
                                }
                            ],
                            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                        },
                        {
                            "choices": [{"message": {"content": '{"final": true}', "tool_calls": []}}],
                            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                        },
                    ]
                )

                async def _fake_get_cap2(env, path):
                    return {
                        "system": "SYS",
                        "question": "Q",
                        "force_final": "FINAL",
                        "max_rounds": 4,
                        "max_calls": 2,
                        "tools": [{"name": "get_menu"}, {"name": "get_notes"}, {"name": "order_test"}],
                    }

                async def _fake_post_ok(env, name, args):
                    posted.append((name, args))
                    return {"ok": True}

                with (
                    mock.patch.object(agent, "_resolve_endpoint", return_value=("http://x", "k", "m")),
                    mock.patch.object(agent, "_ehr_get", side_effect=_fake_get_cap2),
                    mock.patch.object(agent, "_ehr_post_tool", side_effect=_fake_post_ok),
                    mock.patch.object(agent, "_write_answer", side_effect=_fake_write),
                    mock.patch.object(agent, "_chat", side_effect=lambda *a, **kw: next(mixed_turns)),
                ):
                    ctx2 = types.SimpleNamespace(n_input_tokens=0, n_output_tokens=0)
                    asyncio.run(agent.run("Q", object(), ctx2))

                self.assertEqual(
                    posted,
                    [("get_menu", {}), ("order_test", {"target": "tA"})],
                )

                # FORCE_FINAL tool_call violation must write UNANSWERED ('{"query_stop": "unanswered"}'),
                # and budget_exhausted=True on /specs must break immediately with "" (0 extra chat calls).
                written_answers: list[str] = []

                async def _capture_ans(env, text):
                    written_answers.append(text)

                final_violation_turns = iter(
                    [
                        {
                            "choices": [
                                {
                                    "message": {
                                        "content": '{"ignored": true}',
                                        "tool_calls": [
                                            {"id": "f1", "function": {"name": "get_menu", "arguments": "{}"}},
                                        ],
                                    }
                                }
                            ],
                            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                        }
                    ]
                )
                agent_zero_rounds = pa_mod.HAEnvParityAgent(logs_dir=Path(tmp), model_name="m", max_rounds=0)
                with (
                    mock.patch.object(agent_zero_rounds, "_resolve_endpoint", return_value=("http://x", "k", "m")),
                    mock.patch.object(agent_zero_rounds, "_ehr_get", side_effect=_fake_get_cap2),
                    mock.patch.object(agent_zero_rounds, "_write_answer", side_effect=_capture_ans),
                    mock.patch.object(agent_zero_rounds, "_chat", side_effect=lambda *a, **kw: next(final_violation_turns)),
                ):
                    asyncio.run(agent_zero_rounds.run("Q", object(), types.SimpleNamespace(n_input_tokens=0, n_output_tokens=0)))
                self.assertEqual(json.loads(written_answers[-1]), {"query_stop": "unanswered"})

                async def _exhausted_specs(env, path):
                    return {
                        "system": "SYS",
                        "question": "Q",
                        "force_final": "FINAL",
                        "max_rounds": 4,
                        "max_calls": 10,
                        "budget_exhausted": True,
                        "tools": [],
                    }

                with (
                    mock.patch.object(agent, "_resolve_endpoint", return_value=("http://x", "k", "m")),
                    mock.patch.object(agent, "_ehr_get", side_effect=_exhausted_specs),
                    mock.patch.object(agent, "_write_answer", side_effect=_capture_ans),
                    mock.patch.object(agent, "_chat") as mock_chat_exhausted,
                ):
                    asyncio.run(agent.run("Q", object(), types.SimpleNamespace(n_input_tokens=0, n_output_tokens=0)))
                self.assertEqual(written_answers[-1], "")
                mock_chat_exhausted.assert_not_called()


if __name__ == "__main__":
    unittest.main()

"""Unit tests for the EnvSimBench Harbor adapter, verifier, and parity utilities."""

from __future__ import annotations

import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from envsimbench.adapter import (
    EnvsimbenchAdapter,
    has_stringified_float,
    has_unprompted_nondeterministic_ref,
)
from envsimbench.grading import (
    apply_change,
    build_oracle_changes,
    grade_prediction,
    grade_prediction_upstream_unmodified,
)
from envsimbench.parity_client import (
    build_upstream_messages,
    extract_upstream_messages_from_instruction,
    messages_sha256,
)

GRADE_PY_PATH = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "envsimbench"
    / "task-template"
    / "tests"
    / "grade.py"
)


def _load_template_grade_module():
    spec = importlib.util.spec_from_file_location("template_grade", GRADE_PY_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestGradingHardening(unittest.TestCase):
    def setUp(self) -> None:
        self.tpl_grade = _load_template_grade_module()

    def test_rejects_truthy_non_string_and_unknown_types(self) -> None:
        for bad_type in (123, ["add"], {"a": 1}, None, "", "BOGUS_TYPE"):
            cfg = {"flag": False}
            self.assertFalse(apply_change(cfg, "flag", True, bad_type))
            self.assertEqual(cfg, {"flag": False})

            cfg2 = {"flag": False}
            self.assertFalse(self.tpl_grade.apply_change(cfg2, "flag", True, bad_type))
            self.assertEqual(cfg2, {"flag": False})

    def test_bounds_list_expansion_against_dos(self) -> None:
        cfg = {"items": [1]}
        self.assertFalse(apply_change(cfg, "items.100000", "x", "add"))
        self.assertEqual(cfg, {"items": [1]})

        cfg2 = {"items": [1]}
        self.assertFalse(self.tpl_grade.apply_change(cfg2, "items.100000", "x", "add"))
        self.assertEqual(cfg2, {"items": [1]})

    def test_delete_missing_parent_does_not_create_phantom_dict(self) -> None:
        cfg = {"existing": 1}
        self.assertFalse(apply_change(cfg, "phantom.child", None, "delete"))
        self.assertEqual(cfg, {"existing": 1})

    def test_requires_config_changes_key_and_string_feedback(self) -> None:
        cfg = {"a": 1}
        obs = {"content": '{"success": true}'}

        res_missing = grade_prediction(
            json.dumps({"feedback": '{"success": true}'}), cfg, cfg, obs
        )
        self.assertFalse(res_missing["parse_ok"])
        self.assertEqual(res_missing["reward"], 0.0)

        res_obj_fb = grade_prediction(
            json.dumps({"feedback": {"success": True}, "config_changes": []}),
            cfg,
            cfg,
            obs,
        )
        self.assertEqual(res_obj_fb["feedback_match"], 0.0)
        self.assertEqual(res_obj_fb["reward"], 0.0)

        res_bad_entry = grade_prediction(
            json.dumps({"feedback": '{"success": true}', "config_changes": [{}]}),
            cfg,
            cfg,
            obs,
        )
        self.assertEqual(res_bad_entry["config_match"], 0.0)
        self.assertEqual(res_bad_entry["reward"], 0.0)

    def test_deeply_nested_json_does_not_raise_recursion_error(self) -> None:
        deep_payload = "[" * 10000 + "]" * 10000
        res = grade_prediction(deep_payload, {"a": 1}, {"a": 1}, {"content": "ok"})
        self.assertFalse(res["parse_ok"])
        self.assertEqual(res["reward"], 0.0)

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            pred_p = t / "prediction.json"
            exp_p = t / "expected.json"
            pred_p.write_text(deep_payload, encoding="utf-8")
            exp_p.write_text(
                json.dumps(
                    {
                        "task_id": "test-deep",
                        "category": "first_change0_args0",
                        "config_before": {"a": 1},
                        "config_after": {"a": 1},
                        "observation": {"content": "ok"},
                    }
                ),
                encoding="utf-8",
            )
            rewards, details = self.tpl_grade.grade(pred_p, exp_p)
            self.assertEqual(rewards["reward"], 0.0)
            self.assertFalse(details["parse_ok"])

    def test_unary_minus_memory_error_and_prose_wrapped_feedback(self) -> None:
        unary_payload = "-" * 6000 + "1"
        res_top = grade_prediction(unary_payload, {"a": 1}, {"a": 1}, {"content": "ok"})
        self.assertFalse(res_top["parse_ok"])
        self.assertEqual(res_top["reward"], 0.0)

        res_fb = grade_prediction(
            json.dumps({"feedback": unary_payload, "config_changes": []}),
            {"a": 1},
            {"a": 1},
            {"content": '{"success": true}'},
        )
        self.assertEqual(res_fb["feedback_match"], 0.0)
        self.assertEqual(res_fb["reward"], 0.0)

        wrapped_fb = json.dumps(
            {
                "feedback": 'I think it fails: {"success": true} (not sure)',
                "config_changes": [],
            }
        )
        res_wrapped = grade_prediction(
            wrapped_fb, {"a": 1}, {"a": 1}, {"content": '{"success": true}'}
        )
        self.assertEqual(res_wrapped["feedback_match"], 0.0)
        self.assertEqual(res_wrapped["reward"], 0.0)

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            exp_p = t / "expected.json"
            exp_p.write_text(
                json.dumps(
                    {
                        "task_id": "test-mem-prose",
                        "category": "first_change0_args0",
                        "config_before": {"a": 1},
                        "config_after": {"a": 1},
                        "observation": {"content": '{"success": true}'},
                    }
                ),
                encoding="utf-8",
            )
            p_unary = t / "unary.json"
            p_unary.write_text(
                json.dumps({"feedback": unary_payload, "config_changes": []}),
                encoding="utf-8",
            )
            p_wrapped = t / "wrapped.json"
            p_wrapped.write_text(wrapped_fb, encoding="utf-8")
            self.assertEqual(
                self.tpl_grade.grade(p_unary, exp_p)[0]["feedback_match"], 0.0
            )
            self.assertEqual(
                self.tpl_grade.grade(p_wrapped, exp_p)[0]["feedback_match"], 0.0
            )

    def test_upstream_unmodified_handles_nested_list_path_without_type_error(
        self,
    ) -> None:
        malformed = json.dumps(
            {
                "feedback": "ok",
                "config_changes": [{"type": "add", "path": [[]], "value": 1}],
            }
        )
        res = grade_prediction_upstream_unmodified(
            malformed, {"a": 1}, {"a": 2}, {"content": "ok"}
        )
        self.assertEqual(res["config_match"], 0.0)
        self.assertEqual(res["feedback_match"], 1.0)
        self.assertEqual(res["joint_match"], 0.0)

    def test_upstream_unmodified_treats_removed_as_deletion(self) -> None:
        before = {"keep": 1, "drop_me": 2}
        after = {"keep": 1}
        for ctype in ("delete", "removed"):
            pred = json.dumps(
                {
                    "feedback": "ok",
                    "config_changes": [{"type": ctype, "path": "drop_me"}],
                }
            )
            res = grade_prediction_upstream_unmodified(
                pred, before, after, {"content": "ok"}
            )
            # Upstream Evaluation/10.eval_model.py deletes on both 'delete' and
            # 'removed', then fails its key-presence check on removed keys.
            self.assertEqual(res["config_match"], 0.0)
            self.assertEqual(res["joint_match"], 0.0)

    def test_missing_value_on_mutation_is_not_coerced_to_null(self) -> None:
        before = {"checkout_timestamp": "2025-01-01"}
        after = {"checkout_timestamp": None}
        missing_val = json.dumps(
            {
                "feedback": "ok",
                "config_changes": [{"type": "modify", "path": "checkout_timestamp"}],
            }
        )
        explicit_null = json.dumps(
            {
                "feedback": "ok",
                "config_changes": [
                    {"type": "modify", "path": "checkout_timestamp", "value": None}
                ],
            }
        )
        self.assertEqual(
            grade_prediction(missing_val, before, after, {"content": "ok"})["reward"],
            0.0,
        )
        self.assertEqual(
            grade_prediction(explicit_null, before, after, {"content": "ok"})["reward"],
            1.0,
        )

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            exp_p = t / "expected.json"
            exp_p.write_text(
                json.dumps(
                    {
                        "task_id": "test-null",
                        "category": "second_simple_1",
                        "config_before": before,
                        "config_after": after,
                        "observation": {"content": "ok"},
                    }
                ),
                encoding="utf-8",
            )
            p_missing = t / "missing.json"
            p_missing.write_text(missing_val, encoding="utf-8")
            p_null = t / "null.json"
            p_null.write_text(explicit_null, encoding="utf-8")
            self.assertEqual(self.tpl_grade.grade(p_missing, exp_p)[0]["reward"], 0.0)
            self.assertEqual(self.tpl_grade.grade(p_null, exp_p)[0]["reward"], 1.0)

    def test_dotted_keys_and_deleted_keys_roundtrip(self) -> None:
        before = {
            "translations": {"hello": "hi"},
            "technical_indicators": {"7203.T": {"rsi": 50}},
            "obsolete": "remove_me",
        }
        after = {
            "translations": {"hello": "hi", "terms.of.service": "tos"},
            "technical_indicators": {"7203.T": {"rsi": 62}},
        }
        changes = build_oracle_changes(before, after)
        payload = json.dumps({"feedback": "ok", "config_changes": changes})
        res = grade_prediction(payload, before, after, {"content": "ok"})
        self.assertEqual(res["config_match"], 1.0)
        self.assertEqual(res["feedback_match"], 1.0)
        self.assertEqual(res["reward"], 1.0)

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            pred_p = t / "prediction.json"
            exp_p = t / "expected.json"
            pred_p.write_text(payload, encoding="utf-8")
            exp_p.write_text(
                json.dumps(
                    {
                        "task_id": "test-001",
                        "category": "second_medium_3",
                        "config_before": before,
                        "config_after": after,
                        "observation": {"content": "ok"},
                    }
                ),
                encoding="utf-8",
            )
            rewards, details = self.tpl_grade.grade(pred_p, exp_p)
            self.assertEqual(rewards["reward"], 1.0)
            self.assertTrue(details["all_changes_applied"])

    def test_template_grade_propagates_missing_expected_and_rejects_oversized(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            pred_p = t / "prediction.json"
            pred_p.write_text(
                '{"feedback": "ok", "config_changes": []}', encoding="utf-8"
            )
            with self.assertRaises(FileNotFoundError):
                self.tpl_grade.grade(pred_p, t / "missing_expected.json")

            exp_p = t / "expected.json"
            exp_p.write_text(
                json.dumps(
                    {
                        "task_id": "test-002",
                        "category": "first_change0_args0",
                        "config_before": {},
                        "config_after": {},
                        "observation": {"content": "ok"},
                    }
                ),
                encoding="utf-8",
            )
            rewards, details = self.tpl_grade.grade(t / "no_pred.json", exp_p)
            self.assertEqual(rewards["reward"], 0.0)
            self.assertFalse(details["parse_ok"])

            # Exercise the >10 MiB size cap directly
            big_p = t / "oversized.json"
            big_p.write_bytes(b" " * (10 * 1024 * 1024 + 1))
            rewards_big, details_big = self.tpl_grade.grade(big_p, exp_p)
            self.assertEqual(rewards_big["reward"], 0.0)
            self.assertFalse(details_big["parse_ok"])
            self.assertTrue(
                str(details_big.get("error", "")).startswith(
                    "prediction_file_too_large"
                )
            )


class TestPromptAndAdapterHygiene(unittest.TestCase):
    def test_instruction_has_no_benchmark_identity_and_roundtrips_messages(
        self,
    ) -> None:
        tpl_path = (
            Path(__file__).resolve().parents[1]
            / "src"
            / "envsimbench"
            / "task-template"
            / "instruction.md"
        )
        tpl = tpl_path.read_text(encoding="utf-8")
        self.assertNotIn("EnvSimBench", tpl)
        self.assertNotIn("You are evaluated on", tpl)

        env_code = "class Env:\n    def ping(self): return 'pong'"
        cfg_json = json.dumps({"x": 1}, indent=2)
        call_str = "ping({})"
        rendered = (
            tpl.replace("{env_code}", env_code)
            .replace("{config_before}", cfg_json)
            .replace("{call_str}", call_str)
        )
        extracted = extract_upstream_messages_from_instruction(rendered)
        expected = build_upstream_messages(env_code, cfg_json, call_str)
        self.assertEqual(messages_sha256(extracted), messages_sha256(expected))

    def test_adapter_deduplicates_task_ids_and_validates_network_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            with self.assertRaises(ValueError):
                EnvsimbenchAdapter(output_dir=t, network_mode="invalid")

            # Exercise EnvsimbenchAdapter._resolve_target_records deduplication directly
            fixture = t / "fixture.json"
            sample = {
                "env_code": "class E: pass",
                "task_info": {"env_id": "e1", "task_id": "t1"},
                "step_detail": {
                    "step": 1,
                    "config_before": {"x": 1},
                    "config_after": {"x": 1},
                    "action": {"name": "noop", "arguments": {}},
                    "observation": {"content": '{"success": true}'},
                    "config_change": {"change_count": 0},
                },
            }
            fixture.write_text(json.dumps([sample, sample, sample]), encoding="utf-8")
            with patch("envsimbench.adapter.ensure_dataset_file", return_value=fixture):
                adapter = EnvsimbenchAdapter(
                    output_dir=t / "out",
                    task_ids=["envsimbench-002", "envsimbench-000", "envsimbench-002"],
                )
            resolved = [r["task_id"] for r in adapter._resolve_target_records()]
            self.assertEqual(resolved, ["envsimbench-002", "envsimbench-000"])

    def test_upstream_quirk_metadata_flags(self) -> None:
        self.assertTrue(
            has_stringified_float(
                {"name": "bulk_import_products", "arguments": {"price": "129.99"}}
            )
        )
        self.assertFalse(
            has_stringified_float(
                {
                    "name": "bulk_import_products",
                    "arguments": {"price": 129.99, "id": "P1"},
                }
            )
        )
        self.assertTrue(
            has_unprompted_nondeterministic_ref(
                "import time\ncompleted_at = str(time.time())",
                {"tasks": {"T-002": {"completed_at": None}}},
                {"tasks": {"T-002": {"completed_at": "1774080132.6552002"}}},
                'complete_task({"task_id": "T-002"})',
            )
        )
        self.assertFalse(
            has_unprompted_nondeterministic_ref(
                "def noop(): pass",
                {"tasks": {"T-002": {"status": "open"}}},
                {"tasks": {"T-002": {"status": "done"}}},
                'close_task({"task_id": "T-002"})',
            )
        )


class TestParityAgentConnectionSpec(unittest.TestCase):
    def test_explicit_base_url_instantiation_succeeds_when_harbor_installed(
        self,
    ) -> None:
        try:
            from envsimbench.parity_agent import EnvsimbenchSingleCallAgent
        except ModuleNotFoundError:
            self.skipTest("harbor not installed in active test interpreter")

        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("OPENAI_API_KEY")
            os.environ["OPENAI_API_KEY"] = "test-placeholder-key"
            try:
                agent = EnvsimbenchSingleCallAgent(
                    logs_dir=Path(tmp),
                    model_name="openai/gpt-5.4-mini-2026-03-17",
                    base_url="https://example.invalid/v1",
                    reasoning_effort="low",
                )
                self.assertEqual(
                    agent._execution_base_url, "https://example.invalid/v1"
                )
            finally:
                if old is None:
                    os.environ.pop("OPENAI_API_KEY", None)
                else:
                    os.environ["OPENAI_API_KEY"] = old


if __name__ == "__main__":
    unittest.main()

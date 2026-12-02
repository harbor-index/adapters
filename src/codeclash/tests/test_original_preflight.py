"""Offline controls for the original harness's explicit model mode."""

from copy import deepcopy
import importlib.util
from pathlib import Path
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/original_preflight.py"
SPEC = importlib.util.spec_from_file_location("original_preflight", SCRIPT)
original = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(original)


def native_config(arena="CoreWar"):
    return {
        "game": {"name": arena, "sims_per_round": 2},
        "prompts": {},
        "tournament": {"rounds": 1},
        "players": [
            {
                "name": name,
                "agent": "mini",
                "config": {
                    "model": {
                        "model_name": name,
                        "model_class": "codeclash.agents.mini_anthropic_model.AnthropicModel",
                    }
                },
            }
            for name in ("left", "right")
        ],
    }


class OriginalPreflightTests(unittest.TestCase):
    def test_explicit_models_use_identical_harbor_effective_settings(self):
        pkg = original.load_packaging()
        for arena in ("BattleSnake", "CoreWar"):
            with self.subTest(arena=arena):
                config = native_config(arena)
                with self.assertRaisesRegex(ValueError, "Offline preflight"):
                    original.prepare_config(pkg, config, real_models=False)
                expected, _ = pkg.build_config(
                    {
                        "task_config": {
                            "profile": "benchmark",
                            "resolved_native_config": config,
                        }
                    }
                )
                actual = original.prepare_config(pkg, config, real_models=True)
                self.assertEqual(expected, actual)
                self.assertIs(actual["players"][0]["no_internet"], False)
        with self.assertRaisesRegex(ValueError, "BattleSnake or CoreWar"):
            original.prepare_config(pkg, native_config("Chess"), real_models=True)

    def test_real_models_reject_mixed_and_deterministic_rosters(self):
        pkg = original.load_packaging()
        for player in (
            {"name": "right", "agent": "dummy", "config": None},
            {
                "name": "right",
                "agent": "mini",
                "config": {"model": {"model_class": "deterministic"}},
            },
        ):
            with self.subTest(player=player):
                config = native_config()
                config["players"][1] = player
                with self.assertRaisesRegex(ValueError, "two explicitly configured"):
                    original.prepare_config(pkg, config, real_models=True)
                config["players"][0]["config"]["model"]["model_class"] = "deterministic"
                original.prepare_config(pkg, config, real_models=False)

    def test_native_forfeit_preserved_with_arena_specific_receipts(self):
        valid = {name: {"valid_submit": True} for name in ("left", "right")}
        rounds = {str(i): {"player_stats": deepcopy(valid)} for i in range(2)}
        for arena, receipts in (("CoreWar", [{}]), ("BattleSnake", [{}, {}])):
            config = native_config(arena)
            for right_valid in (True, False):
                with self.subTest(arena=arena, right_valid=right_valid):
                    rounds["1"]["player_stats"]["left"]["valid_submit"] = False
                    rounds["1"]["player_stats"]["right"]["valid_submit"] = right_valid
                    original.check_competition(
                        config, rounds, receipts, real_models=True
                    )
                    with self.assertRaisesRegex(RuntimeError, "invalid player"):
                        original.check_competition(
                            config, rounds, receipts, real_models=False
                        )
                    with self.assertRaisesRegex(RuntimeError, "evidence is incomplete"):
                        original.check_competition(config, rounds, [], real_models=True)

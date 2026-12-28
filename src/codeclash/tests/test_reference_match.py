"""Regressions for competitive wins, native evidence, and trusted bundle selection."""

import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from codeclash.adapter import CodeClashAdapter
from codeclash.contract import config_digest
from codeclash.handoff import HOST_RECEIPT, evidence_digest
from codeclash.oracle_verifier import (
    BUILTIN_ORACLE,
    CodeClashOracleVerifier,
    is_builtin_oracle,
)
from codeclash.runtime.reference_runner import (
    ReferenceMatch,
    checked_games,
    chess_games,
    validate_bundle,
)
from codeclash.runtime.native_runner import halite2_build_product


def reference(arena="gomoku", names=("red", "blue")):
    return ReferenceMatch(
        {
            "arena": arena,
            "resolved_native_config": {"players": [{"name": n} for n in names]},
        },
        {"schema_version": 1, "files": {"main.py": "sample program"}},
    )


class ReferenceTests(unittest.TestCase):
    def test_chess_requires_genuine_wins_in_both_scoring_methods(self):
        def pgn(white, result, illegal=None):
            black = "blue" if white == "red" else "red"
            reason = "illegal move" if illegal else "normal"
            annotation = f"{{{illegal} makes an illegal move: a8a8}}" if illegal else ""
            return (
                f'[Event "Fastchess"]\n[White "{white}"]\n[Black "{black}"]\n'
                f'[Result "{result}"]\n[Termination "{reason}"]\n\n'
                f"1. d4 {annotation} {result}\n\n"
            )

        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            first, second = directory / "match_0.pgn", directory / "match_1.pgn"
            first.write_text(pgn("red", "1-0", "Black") + pgn("blue", "1/2-1/2"))
            second.write_text(pgn("blue", "1/2-1/2") + pgn("red", "1/2-1/2"))
            names = ["red", "blue"]
            winner, report = chess_games(directory, 2, names, "red", "red")
            self.assertEqual(
                (winner, report["normal_games"], len(report["forfeits"])), ("Tie", 3, 1)
            )
            second.write_text(pgn("blue", "0-1") + pgn("red", "1/2-1/2"))
            self.assertEqual(chess_games(directory, 2, names, "red", "red")[0], "red")
            self.assertEqual(chess_games(directory, 2, names, "blue", "red")[0], "Tie")
            with self.assertRaisesRegex(ValueError, "forfeited"):
                chess_games(directory, 2, names, "red", "blue")
            self.assertEqual(chess_games(directory, 2, names, "red", None)[0], "red")
            second.write_text(pgn("blue", "0-1", "White") + pgn("red", "1/2-1/2"))
            with self.assertRaisesRegex(ValueError, "Insufficient"):
                chess_games(directory, 2, names, "red", "red")
            second.write_text(pgn("blue", "0-1") + pgn("blue", "0-1"))
            with self.assertRaisesRegex(ValueError, "switch colors"):
                chess_games(directory, 2, names, "red", "red")

    def test_cyborg_requires_each_reference_decision_to_reach_the_defensive_mapping(
        self,
    ):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            report = {"translated_selections": 2, "unsupported_selections": {}}
            row = {
                "steps_completed": 1,
                "decisions": 2,
                "policy_errors": 0,
                "status": "ok",
                "invalid_actions": 0,
                "blue_action_mapping": report,
            }

            def check_games():
                path = directory / "cyborg_results.json"
                path.write_text(
                    json.dumps({"episodes": 1, "details": [json.dumps(row)] * 2})
                )
                return checked_games(
                    "cyborg", directory, 1, {"winner": "Tie"}, ["a", "b"]
                )

            self.assertEqual(check_games(), "Tie")
            report["translated_selections"] = 1
            with self.assertRaisesRegex(ValueError, "errored native"):
                check_games()
            report.update(translated_selections=2, unsupported_selections={"18": 1})
            with self.assertRaisesRegex(ValueError, "errored native"):
                check_games()

    def test_cyborg_seed_overrides_require_the_corrected_native_referee(self):
        match = reference("cyborg")
        with (
            patch("subprocess.check_output", return_value=b"unpatched"),
            self.assertRaisesRegex(ValueError, "corrected native source"),
        ):
            match.prepare_cyborg_round(0, SimpleNamespace(container_id="cid"), "other")

    def test_cyborg_requires_identical_baseline_for_each_verified_seed(self):
        ref = reference("cyborg")
        ref.sims = 2
        ref.cyborg_referee_sha256 = "referee digest"
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            rows = [
                {"player": p, "episode": i, "seed": 4100 + i, "score": i}
                for p in ref.players
                for i in range(2)
            ]

            def save():
                (path / "cyborg_results.json").write_text(
                    json.dumps({"details": [json.dumps(r) for r in rows]})
                )

            save()
            self.assertEqual(
                ref.cyborg_seed_audit(0, path)["paired_episode_seeds"], [4100, 4101]
            )
            rows[0]["score"] += 1
            save()
            with self.assertRaisesRegex(ValueError, "diverged"):
                ref.cyborg_seed_audit(0, path)
            with self.assertRaisesRegex(ValueError, "Mismatched"):
                ref.cyborg_seed_audit(1, path)

    def test_battlecode25_broken_turn_entrypoint_cannot_win(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            log = path / "sim_0.log"
            complete = "[server] red (A) wins (round 2000)\n[server] Match Finished\n"
            stats = {"winner": "red"}
            for failure in (
                "Couldn't find turn function.",
                "Traceback (most recent call last):",
            ):
                log.write_text(failure + "\n" + complete)
                with self.assertRaisesRegex(ValueError, "invalid or errored"):
                    checked_games("battlecode25", path, 1, stats, ["red", "blue"])
            log.write_text("Failed to fetch server version\n" + complete)
            self.assertEqual(
                checked_games("battlecode25", path, 1, stats, ["red", "blue"]), "red"
            )

    def test_halite2_invalidates_only_generated_ocaml_target(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            source = path / "submission"
            source.mkdir()
            product = source / "main.native"
            product.write_bytes(b"compiled starter")

            def shell(command, **_):
                result = subprocess.run(
                    ["sh", "-ec", command], cwd=path, capture_output=True, text=True
                )
                return {"returncode": result.returncode, "output": result.stdout}

            player = SimpleNamespace(environment=SimpleNamespace(execute=shell))
            self.assertIsNone(halite2_build_product(player, invalidate=True))
            self.assertTrue(product.exists())
            (source / "main.ml").write_bytes(b"edited OCaml")
            expected = hashlib.sha256(product.read_bytes()).hexdigest()
            self.assertEqual(halite2_build_product(player, invalidate=True), expected)
            self.assertFalse(product.exists())
            product.write_bytes(b"rebuilt candidate")
            new = halite2_build_product(player, invalidate=False)
            self.assertNotEqual(new, expected)
            self.assertEqual((source / "main.ml").read_bytes(), b"edited OCaml")

    def test_win_loss_draw_exclude_baseline(self):
        ref = reference()
        ref.sims = 10
        for winners, expected in [
            (["blue", "red", "blue", "red"], 1),
            (["red", "blue", "Tie", "red"], 0),
            (["red", "Tie", "Tie", "Tie"], 0),
            (["red", "blue", "blue", "red"], 0),
        ]:
            with self.subTest(winners=winners):
                ref.rounds = [{"round": i, "winner": w} for i, w in enumerate(winners)]
                self.assertEqual(ref.result()["reward"], expected)

    def test_missing_round_and_forfeit_cannot_receive_credit(self):
        ref = reference()
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            ref.result()
        with self.assertRaisesRegex(ValueError, "forfeit"):
            ref.record_round(1, {}, {"execution_kind": "validation_forfeit"}, Path("."))

    def test_rotating_seats_keep_bridge_teams_and_check_actual_winner(self):
        names = ["north", "east", "south", "west"]
        ref = reference("bridge", names)
        ref.sims = 1
        seats = [SimpleNamespace(name=n) for n in reversed(names)]
        for number in range(4):
            ref.seating(number).shuffle(seats)
            self.assertEqual(
                {p.name for p in seats[::2]} in (set(names[::2]), set(names[1::2])),
                True,
            )
        event = {
            "execution_kind": "scored",
            "native_replay_verified": True,
            "valid_players": names,
            "scorer_players": names,
        }
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "sim_0.json").write_text(
                json.dumps(
                    {
                        "contract": "1NT",
                        "normalized_score": {"NS": 0.4, "EW": 0.6},
                        "played_tricks": [None] * 13,
                        "tricks_won": {"ns": 6, "ew": 7},
                    }
                )
            )
            with self.assertRaisesRegex(ValueError, "Unknown winner"):
                ref.record_round(
                    0, {"winner": "north/east", "scores": {}}, event, directory
                )

    def test_halite2_uses_engine_zero_based_player_ids_and_requires_every_result(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "sim_0.log").write_text(
                "Player #0, starter, came in rank #2\nPlayer #1, reference, came in rank #1\n"
            )
            self.assertEqual(
                checked_games(
                    "halite2", path, 1, {"winner": "starter"}, ["starter", "reference"]
                ),
                "reference",
            )
            with self.assertRaises(FileNotFoundError):
                checked_games("halite2", path, 2, {}, ["starter", "reference"])

    def test_incomplete_native_games_are_errors(self):
        ref = reference()
        with (
            TemporaryDirectory() as tmp,
            self.assertRaisesRegex(ValueError, "Expected"),
        ):
            checked_games("gomoku", Path(tmp), 3, {"winner": "red"}, ref.players)

    def test_bundle_paths_stay_inside_workspace_and_require_content(self):
        for name in (
            "../outside",
            ".git/config",
            "/etc/passwd",
            "a//b",
            "a/./b",
            "a;b",
            "",
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate_bundle({"schema_version": 1, "files": {name: "x"}})
        with self.assertRaises(ValueError):
            validate_bundle({"schema_version": 1, "files": {}})


class HandoffTests(unittest.IsolatedAsyncioTestCase):
    def test_builtin_oracle_identity_comes_from_trusted_harbor_config(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            cases = [
                (None, True),
                ({}, True),
                ({"name": "oracle"}, True),
                ({"name": BUILTIN_ORACLE}, True),
                ({"import_path": BUILTIN_ORACLE}, True),
                ({"name": "nop"}, False),
                ({"name": "claude-code"}, False),
                ({"name": "my.agent:OracleAgent"}, False),
                ({"import_path": "my.agent:OracleAgent"}, False),
                ({"name": "oracle", "import_path": "my.agent:OracleAgent"}, False),
                ({"name": "nop", "import_path": BUILTIN_ORACLE}, False),
            ]
            for agent, expected in cases:
                with self.subTest(agent=agent):
                    config = {"task": {"path": "."}}
                    if agent is not None:
                        config["agent"] = agent
                    path.write_text(json.dumps(config))
                    self.assertEqual(is_builtin_oracle(path), expected)
            path.write_text("{}")
            with self.assertRaises(ValueError):
                is_builtin_oracle(path)

    async def test_custom_agent_cannot_claim_packaged_reference(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                json.dumps({"task": {"path": "."}, "agent": {"name": "nop"}})
            )
            verifier = object.__new__(CodeClashOracleVerifier)
            verifier.trial_paths = SimpleNamespace(config_path=path)
            verifier.environment = SimpleNamespace(
                exec=AsyncMock(
                    return_value=SimpleNamespace(
                        return_code=0, stdout=f"{'a' * 64}  reference-submission.json\n"
                    )
                )
            )
            with self.assertRaisesRegex(ValueError, "Only Harbor's built-in Oracle"):
                await verifier.verify()

    async def test_unsubmitted_handoff_uses_existing_marker_verifier(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                json.dumps({"agent": {"name": "nop"}, "task": {"path": "."}})
            )
            verifier = object.__new__(CodeClashOracleVerifier)
            verifier.trial_paths = SimpleNamespace(config_path=path)
            verifier.environment = SimpleNamespace(
                exec=AsyncMock(
                    return_value=SimpleNamespace(return_code=0, stdout="unsubmitted\n")
                )
            )
            with patch(
                "harbor.verifier.verifier.Verifier.verify", new_callable=AsyncMock
            ) as delegate:
                delegate.return_value = SimpleNamespace(rewards={"reward": 0})
                await verifier.verify()
                delegate.assert_awaited_once()
                delegate.return_value = SimpleNamespace(rewards={"reward": 1})
                with self.assertRaisesRegex(ValueError, "must receive zero"):
                    await verifier.verify()

    async def test_completed_handoff_requires_exact_host_receipt(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "config.json"
            config.write_text(json.dumps({"task": {"path": "."}}))
            (root / "tests").mkdir()
            (root / "tests/task-config.json").write_text("{}")
            verifier = object.__new__(CodeClashOracleVerifier)
            verifier.trial_paths = SimpleNamespace(config_path=config)
            verifier.task = SimpleNamespace(paths=SimpleNamespace(task_dir=root))
            evidence = root / "handoff"
            evidence.mkdir()
            (evidence / "runner-summary.json").write_text('{"run_id":"fixture"}')
            return_standard = SimpleNamespace(return_code=0, stdout="standard\n")
            verifier.environment = SimpleNamespace(
                exec=AsyncMock(return_value=return_standard)
            )
            receipt = {
                "trial_config_sha256": hashlib.sha256(config.read_bytes()).hexdigest(),
                "task_config_sha256": config_digest({}),
                "run_id": "fixture",
                "evidence_sha256": evidence_digest(evidence),
            }
            with patch(
                "harbor.verifier.verifier.Verifier.verify", new_callable=AsyncMock
            ) as delegate:
                with self.assertRaisesRegex(
                    ValueError, "no trusted coordinator receipt"
                ):
                    await verifier.verify()
                (root / HOST_RECEIPT).write_text(json.dumps(receipt))
                (evidence / "summary-note.txt").write_text("fixture content")

                def observed():
                    return SimpleNamespace(
                        return_code=0,
                        stdout=json.dumps(
                            {
                                "run_id": "fixture",
                                "evidence_sha256": evidence_digest(evidence),
                            }
                        ),
                    )

                verifier.environment.exec.side_effect = [return_standard, observed()]
                with self.assertRaisesRegex(ValueError, "differs"):
                    await verifier.verify()
                (evidence / "summary-note.txt").unlink()
                verifier.environment.exec.side_effect = [return_standard, observed()]
                await verifier.verify()
                delegate.assert_awaited_once()
                regrade_config = root / "regrade/config.json"
                regrade_config.parent.mkdir()
                regrade_config.write_text(
                    json.dumps(
                        {
                            "task": {"path": "."},
                            "source_trial": {
                                "type": "local",
                                "action": "regrade",
                                "path": str(root),
                            },
                        }
                    )
                )
                verifier.trial_paths = SimpleNamespace(config_path=regrade_config)
                verifier.environment.exec.side_effect = [return_standard, observed()]
                await verifier.verify()
                self.assertEqual(delegate.await_count, 2)
                config.write_text(json.dumps({"task": {"path": "elsewhere"}}))
                verifier.environment.exec.side_effect = [return_standard]
                with self.assertRaisesRegex(ValueError, "does not belong"):
                    await verifier.verify()

    async def test_mismatched_bundle_errors_before_native_execution(self):
        with TemporaryDirectory() as tmp:
            (task,) = CodeClashAdapter(Path(tmp) / "dataset", task_ids=["gomoku"]).run()
            bundle = task / "solution/reference-submission.json"
            bundle.write_text(
                '{"schema_version":1,"files":{"main.py":"sample program"}}'
            )
            wrong = hashlib.sha256(b"other source").hexdigest()
            verifier = object.__new__(CodeClashOracleVerifier)
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"task": {"path": str(task)}}))
            verifier.trial_paths = SimpleNamespace(config_path=path)
            verifier.task = SimpleNamespace(paths=SimpleNamespace(task_dir=task))
            verifier.environment = SimpleNamespace(
                exec=AsyncMock(
                    return_value=SimpleNamespace(
                        return_code=0, stdout=f"{wrong}  reference-submission.json\n"
                    )
                )
            )
            with self.assertRaisesRegex(ValueError, "differs"):
                await verifier.verify()

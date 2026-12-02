"""Run an offline competitive reference with pinned native games and starter opponents."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shlex
import subprocess
from types import SimpleNamespace
import uuid


def check(condition, message):
    if not condition:
        raise ValueError(message)


def validate_bundle(bundle):
    check(
        isinstance(bundle, dict)
        and set(bundle) == {"schema_version", "files"}
        and type(bundle["schema_version"]) is int
        and bundle["schema_version"] == 1,
        "Unsupported reference submission",
    )
    files = bundle["files"]
    check(
        isinstance(files, dict) and 0 < len(files) <= 256,
        "Empty or oversized reference file list",
    )
    total = 0
    for name, content in files.items():
        path = PurePosixPath(name)
        check(
            str(path) == name
            and not path.is_absolute()
            and path.parts
            and all(
                re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*", p) for p in path.parts
            ),
            f"Unsafe reference path {name!r}",
        )
        check(isinstance(content, str), "Reference files must be UTF-8 text")
        total += len(content.encode())
    check(total <= 8 * 1024 * 1024, "Oversized reference source")
    return files


def halite_ranks(arena, directory, order, sims, bot_names=None):
    # Keep the upstream scorer output in raw evidence. Its inherited ID-1
    # mapping is incorrect on Halite2/3, where engine IDs are zero-based.
    pattern = (
        r"Player #(\d+), (.+?), came in rank #(\d+)"
        if arena != "halite3"
        else r"Player (\d+), '([^']+)', was rank (\d+)"
    )
    offset = 1 if arena == "halite" else 0
    wins = Counter()
    for i in range(sims):
        rows = re.findall(
            pattern, (directory / f"sim_{i}.log").read_text(errors="replace")
        )
        ranks = {int(player) - offset: int(rank) for player, _name, rank in rows}
        check(
            set(ranks) == set(range(len(order)))
            and len(rows) == len(order)
            and sorted(ranks.values()) == list(range(1, len(order) + 1)),
            "Incomplete engine ranks",
        )
        if bot_names is not None:
            for player, name, _rank in rows:
                entry = order[int(player) - offset]
                check(
                    bot_names.setdefault(entry, name) == name,
                    "Halite engine bot changed within round",
                )
        wins[order[next(p for p, rank in ranks.items() if rank == 1)]] += 1
    best = max(wins.values())
    winners = [p for p, n in wins.items() if n == best]
    return winners[0] if len(winners) == 1 else "Tie"


def chess_games(directory, sims, order, native_winner, designated):
    """Require results both with native scoring and after dropping every forfeit."""
    check(
        len(order) == 2 and native_winner in {*order, "Tie"},
        "Invalid native chess winner",
    )
    clean_wins = Counter()
    forfeits = []
    clean_colors = set()
    normal = 0
    for index in range(sims):
        log = (directory / f"match_{index}.pgn").read_text()
        games = re.split(r'(?=^\[Event ")', log, flags=re.M)
        check(len(games) == 3 and not games[0].strip(), "Expected two Fastchess PGNs")
        orientations = set()
        for block in games[1:]:

            def header(key):
                values = re.findall(rf'^\[{key} "([^"]+)"\]$', block, re.M)
                check(len(values) == 1, f"Missing or repeated PGN {key}")
                return values[0]

            white, black = header("White"), header("Black")
            check({white, black} == set(order), "Invalid PGN players")
            orientations.add(white)
            result, reason = header("Result"), header("Termination")
            check(
                result in {"1-0", "0-1", "1/2-1/2"} and block.split()[-1] == result,
                "Incomplete or inconsistent PGN result",
            )
            winner = {"1-0": white, "0-1": black, "1/2-1/2": "Tie"}[result]
            if reason == "normal":
                normal += 1
                clean_colors.add(white)
                if winner != "Tie":
                    clean_wins[winner] += 1
                continue
            # Kojiro's pristine engine occasionally returns a8a8. Fastchess
            # includes the offending color and move in the terminal annotation.
            illegal = re.findall(
                r"\b(White|Black) makes an illegal move: [^}\s]+", block
            )
            check(
                reason == "illegal move" and len(illegal) == 1,
                "Unknown Fastchess failure",
            )
            offender, other = (
                (white, black) if illegal[0] == "White" else (black, white)
            )
            check(winner == other, "Inconsistent illegal-move result")
            check(
                offender != designated,
                "Designated chess reference forfeited a scored game",
            )
            forfeits.append(
                {"match": index, "white": white, "offender": offender, "reason": reason}
            )
        check(orientations == set(order), "Fastchess pairing did not switch colors")
    check(
        normal > sims and clean_colors == set(order),
        "Insufficient normally completed color-balanced chess games",
    )
    left, right = order
    clean_winner = "Tie"
    if clean_wins[left] != clean_wins[right]:
        clean_winner = max(order, key=lambda player: clean_wins[player])
    winner = native_winner if native_winner == clean_winner else "Tie"
    return winner, {
        "normal_games": normal,
        "forfeits": forfeits,
        "clean_wins": dict(clean_wins),
        "clean_winner": clean_winner,
    }


def checked_games(arena, directory, sims, stats, order):
    """Require real terminal evidence; native scorers sometimes default to ties on missing logs."""

    def json_rows(pattern, count):
        paths = list(directory.glob(pattern))
        check(
            len(paths) == count,
            f"Expected {count} native {pattern} files, found {len(paths)}",
        )
        return [json.loads(p.read_bytes()) for p in paths]

    def text_rows(pattern, count):
        paths = list(directory.glob(pattern))
        check(
            len(paths) == count,
            f"Expected {count} native {pattern} files, found {len(paths)}",
        )
        return [p.read_text(errors="replace") for p in paths]

    if arena in {"halite", "halite2", "halite3"}:
        return halite_ranks(arena, directory, order, sims)
    if arena == "gomoku":
        good = all(
            r.get("moves") and not r.get("error") and r.get("winner")
            for r in json_rows("log-*.json", sims)
        )
    elif arena in {"ants", "lightcycles"}:
        good = all(
            "winner" in r and r["frames"][-1]["t"] > 0
            for r in json_rows("sim_*.json", sims)
        )
    elif arena == "bridge":

        def complete_hand(hand):
            if "error" in hand or set(hand.get("normalized_score", {})) != {"NS", "EW"}:
                return False
            if hand["contract"] is not None:
                return (
                    len(hand["played_tricks"]) == sum(hand["tricks_won"].values()) == 13
                )
            # Four opening passes finish a legal, scoreless hand immediately.
            bids = hand["bids"]
            return (
                len(bids) == 4
                and {b["position"] for b in bids} == set(range(4))
                and all(b["bid"] == "PASS" for b in bids)
                and not hand["played_tricks"]
                and sum(hand["tricks_won"].values()) == 0
                and hand["normalized_score"] == {"NS": 0.5, "EW": 0.5}
            )

        good = all(complete_hand(hand) for hand in json_rows("sim_*.json", sims))
    elif arena == "paintvolley":
        good = all(
            "winner" in r
            and r["frames"][-1]["tick"] >= r["max_ticks"] - 1
            and len(r["final_scores"]) == len(order)
            for r in json_rows("sim_*.json", sims)
        )
    elif arena == "robotrumble":
        good = all(
            not r.get("errors") and len(r["turns"]) > 1 and "winner" in r
            for r in json_rows("sim_*.json", sims)
        )
    elif arena == "battlesnake":
        good = all(
            "winnerName" in outcome and "isDraw" in outcome
            for outcome in [
                json.loads(log.splitlines()[-1])
                for log in text_rows("sim_*.jsonl", sims)
            ]
        )
    elif arena.startswith("battlecode"):
        good = all(
            "Match Finished" in r
            and "wins (round " in r
            and (
                arena != "battlecode25"
                or not re.search(
                    r"Couldn't find turn function|Traceback \(most recent call last\)",
                    r,
                    re.I,
                )
            )
            for r in text_rows("sim_*.log", sims)
        )
    elif arena == "bomberland":
        details = [json.loads(d) for d in stats["details"]]
        good = (
            len(details) == sims
            and all(r["frames"] for r in json_rows("sim_*.json", sims))
            and all(
                not (p["agent_errors"] or p["invalid_actions"])
                for r in details
                for p in r["stats"].values()
            )
        )
    elif arena == "corewar":
        blocks = [
            list(map(int, line.split()))
            for r in text_rows("sim_*.log", len(order))
            for line in re.findall(r"^Results:\s*(.*)$", r, re.M)
        ]
        good = sum(sum(b) for b in blocks) == sims * len(order)
    elif arena == "figgie":
        good = all(
            r["events"] and len(r["scores"]) == len(r["final_money"]) == len(order)
            for r in json_rows("round_*.json", sims)
        )
    elif arena == "cyborg":
        (raw,) = json_rows("cyborg_results.json", 1)
        details = [json.loads(d) for d in raw["details"]]
        good = (
            raw["episodes"] == sims
            and len(details) == sims * len(order)
            and all(
                r["status"] == "ok"
                and r["steps_completed"] > 0
                and not r["policy_errors"]
                and not r["invalid_actions"]
                and not r["blue_action_mapping"]["unsupported_selections"]
                and 0
                < r["blue_action_mapping"]["translated_selections"]
                == r["decisions"]
                for r in details
            )
        )
    elif arena == "scml":
        (raw,) = json_rows("scml_results.json", 1)
        details = [json.loads(d) for d in raw["details"]]
        good = (
            raw["sims"] == sims
            and {r["sim"] for r in details} == set(range(sims))
            and {r["player"] for r in details} == set(order)
            and all(
                not (
                    r["policy_errors"]
                    or r["invalid_decisions"]
                    or r["disabled_policies"]
                )
                for r in details
            )
        )
    elif arena == "huskybench":
        # Terminal engine records do not depend on text printed by the bot.
        hands = json_rows("game_log_*.json", sims)
        filenames = [
            re.fullmatch(r"game_log_(\d+)_.+\.json", f.name)
            for f in directory.glob("game_log_*.json")
        ]
        player_ids = {
            re.search(
                r"Connected with player ID: (\d+)", (directory / f"{p}.log").read_text()
            ).group(1)
            for p in order
        }
        good = (
            (directory / "sim_result.log").read_text().strip() == "DONE"
            and all(filenames)
            and {int(m[1]) for m in filenames} == set(range(1, sims + 1))
            and len(player_ids) == len(order)
            and len({hand["gameId"] for hand in hands}) == 1
            and all(
                hand["rounds"] and set(hand["playerMoney"]["finalMoney"]) == player_ids
                for hand in hands
            )
        )
    elif arena == "robocode":
        good = sum(
            int(n)
            for rs in text_rows("results_*.txt", sims // 10)
            for n in re.findall(r"Results for (\d+) rounds", rs)
        ) == sims and all(
            "winner" in json.loads(r.splitlines()[-1])
            for r in text_rows("sim_*.jsonl", sims)
        )
    else:
        raise ValueError(f"Unknown native game evidence for {arena}")
    check(good, f"Missing, invalid or errored native game outcomes for {arena}")
    return stats["winner"]


class ReferenceMatch:
    def __init__(self, manifest, bundle):
        self.arena = manifest["arena"]
        self.files = validate_bundle(bundle)
        self.players = [
            p["name"] for p in manifest["resolved_native_config"]["players"]
        ]
        if self.arena == "bridge":
            self.competitors = [tuple(sorted(self.players[i::2])) for i in (0, 1)]
        else:
            self.competitors = [(name,) for name in self.players]
        self.designated = self.competitors[0]
        self.rounds = []

    def configure(self, config):
        config["tournament"]["rounds"] = 3
        # One HuskyBench simulation is a poker hand. Preserve the published
        # 100-hand sample to avoid judging a strategy on ten random deals.
        # BattleCode stores a complete Java match per simulation. Bound match
        # count and schedule both seats across competition rounds.
        limit = {"huskybench": 100, "battlecode24": 4, "battlecode25": 2}.get(
            self.arena, 10
        )
        if self.arena in {"battlecode24", "battlecode25"}:
            config["game"]["sim_concurrency"] = 1
        self.sims = min(config["game"]["sims_per_round"], limit)
        config["game"]["sims_per_round"] = self.sims
        for key in ("sims_per_round", "episodes_per_round"):
            if key in config["game"].get("args", {}):
                config["game"]["args"][key] = self.sims
        for p in config["players"]:
            p["agent"] = "scripted"
            p.pop("config", None)

    def seating(self, round_num):
        # Advance a seat each scored round. In Bridge this preserves both partnerships.
        offset = max(round_num - 1, 0) % len(self.players)
        order = self.players[offset:] + self.players[:offset]

        def rotate(players):
            players.sort(key=lambda p: order.index(p.name))

        return SimpleNamespace(shuffle=rotate)

    def prepare_cyborg_round(self, number, environment, referee_sha256):
        # Native CodeClash and Harbor use the same repaired referee. The
        # reference tournament adds disjoint paired seeds across its rounds.
        if number == 0:
            self.cyborg_referee_source = subprocess.check_output(
                [
                    "docker",
                    "exec",
                    environment.container_id,
                    "cat",
                    "/workspace/run_cyborg.py",
                ],
                timeout=15,
            )
            check(
                hashlib.sha256(self.cyborg_referee_source).hexdigest()
                == referee_sha256,
                "The CybORG referee does not match the corrected native source",
            )
        source = self.cyborg_referee_source
        seed_line = b"seed = 4100 + episode_idx"
        check(source.count(seed_line) == 1, "Unexpected native CybORG episode seed")
        source = source.replace(
            seed_line, f"seed = {4100 + number * self.sims} + episode_idx".encode()
        )
        prior = referee_sha256 if number == 0 else self.cyborg_referee_sha256
        command = (
            "test ! -L /workspace/run_cyborg.py && "
            f'echo "{prior}  /workspace/run_cyborg.py" | sha256sum -c - >/dev/null && '
            "cat > /workspace/run_cyborg.py && sha256sum /workspace/run_cyborg.py"
        )
        receipt = subprocess.run(
            ["docker", "exec", "-i", environment.container_id, "sh", "-ec", command],
            input=source,
            capture_output=True,
            check=True,
            timeout=15,
        )
        self.cyborg_referee_sha256 = hashlib.sha256(source).hexdigest()
        check(
            receipt.stdout.decode().split()[0] == self.cyborg_referee_sha256,
            "Reference CybORG referee digest mismatch",
        )

    def cyborg_seed_audit(self, number, directory):
        native = json.loads((directory / "cyborg_results.json").read_bytes())
        rows = [json.loads(d) for d in native["details"]]
        start = 4100 + number * self.sims
        expected = {(p, i, start + i) for p in self.players for i in range(self.sims)}
        observed = {(r["player"], r["episode"], r["seed"]) for r in rows}
        check(
            observed == expected and len(rows) == len(expected),
            "Mismatched CybORG seeded episodes",
        )
        if number == 0:
            for i in range(self.sims):
                check(
                    len({r["score"] for r in rows if r["episode"] == i}) == 1,
                    "Identical CybORG starter policies diverged on a paired baseline episode",
                )
        return {
            "paired_episode_seeds": list(range(start, start + self.sims)),
            "referee_sha256": self.cyborg_referee_sha256,
        }

    def edit(self, player):
        number = player.game_context.round
        receipt = {"player": player.name, "round": number, "files_written": {}}
        if number != 1 or player.name not in self.designated:
            return receipt
        for name, source in self.files.items():
            path = PurePosixPath("/workspace") / name
            # Bundle contents come from the reviewed source in the trusted task
            # package. Preserve modes of existing files when replacing their bytes.
            q = shlex.quote(str(path))
            parent = shlex.quote(str(path.parent))
            cmd = f'test ! -L {q} && test "$(realpath -m {q})" = {q} && mkdir -p {parent} && cat > {q} && sha256sum {q}'
            result = subprocess.run(
                [
                    "docker",
                    "exec",
                    "-i",
                    player.environment.container_id,
                    "sh",
                    "-c",
                    cmd,
                ],
                input=source.encode(),
                capture_output=True,
                check=True,
                timeout=30,
            )
            digest = hashlib.sha256(source.encode()).hexdigest()
            check(
                result.stdout.decode().split()[0] == digest,
                "Reference edit digest mismatch",
            )
            receipt["files_written"][name] = digest
        return receipt

    def record_round(self, number, stats, execution, directory):
        check(
            execution["execution_kind"] == "scored"
            and execution["native_replay_verified"]
            and set(execution["valid_players"]) == set(self.players),
            "A forfeit or invalid submission cannot establish an oracle win",
        )
        order = execution["scorer_players"]
        audit = {}
        if self.arena == "chess":
            winner, audit = chess_games(
                directory,
                self.sims,
                order,
                stats["winner"],
                self.designated[0] if number else None,
            )
        elif self.arena in {"halite2", "halite3"}:
            names = {}
            winner = halite_ranks(self.arena, directory, order, self.sims, names)
            audit["engine_bot_names"] = names
            if number:
                baseline = self.rounds[0]["engine_bot_names"]
                for player in self.players:
                    check(
                        (names[player] != baseline[player])
                        == (player in self.designated),
                        "Halite engine did not play the submitted reference and pristine opponent in the expected seats",
                    )
        else:
            winner = checked_games(self.arena, directory, self.sims, stats, order)
        if self.arena == "cyborg":
            audit = self.cyborg_seed_audit(number, directory)
        if winner != "Tie":
            check(
                isinstance(winner, str)
                and tuple(sorted(winner.split("/"))) in self.competitors,
                "Unknown winner in game outcomes",
            )
        self.rounds.append(
            {
                "round": number,
                "winner": winner,
                "native_winner": stats["winner"],
                "ordered_players": execution["scorer_players"],
                "native_scores": stats["scores"],
                **audit,
            }
        )

    def result(self):
        check(
            [r["round"] for r in self.rounds] == list(range(4)),
            "Incomplete competitive reference tournament",
        )
        counts = Counter(
            tuple(sorted(r["winner"].split("/")))
            for r in self.rounds[1:]
            if r["winner"] != "Tie"
        )
        candidate = counts[self.designated]
        return {
            "status": "completed",
            "arena": self.arena,
            "designated": list(self.designated),
            "score_rounds": [1, 2, 3],
            "baseline_excluded": True,
            "games_per_round_setting": self.sims,
            "rounds": self.rounds,
            "round_wins": {"/".join(k): v for k, v in counts.items()},
            "reward": int(
                candidate
                > max((v for k, v in counts.items() if k != self.designated), default=0)
            ),
            "model_api_calls": 0,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-repo", type=Path, required=True)
    parser.add_argument("--task-config", type=Path, required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--run-id", type=uuid.UUID, default=uuid.uuid4())
    args = parser.parse_args()
    import native_runner  # Standalone script in the upstream Python environment.

    manifest = json.loads(args.task_config.read_bytes())
    match = ReferenceMatch(manifest, json.loads(args.bundle.read_bytes()))
    request = {
        "upstream_repo": str(args.upstream_repo.resolve()),
        "native_image": f"codeclash-adapter/{manifest['arena']}:{manifest['upstream_commit'][:12]}",
        "task_config": manifest,
        "output_dir": str(args.output_dir.resolve()),
        "run_id": args.run_id.hex,
    }
    code = native_runner.run(request, reference=match)
    if code == 0:
        result = match.result()
        native_runner.atomic_json(args.output_dir / "reference-result.json", result)
        print(json.dumps({"reward": result["reward"], "arena": result["arena"]}))
    return code


if __name__ == "__main__":
    raise SystemExit(main())

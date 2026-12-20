#!/usr/bin/env python3
"""Run original CodeClash PvP with the parity arenas' isolation. Defaults to offline."""

import argparse
import hashlib
import importlib
import importlib.util
import json
from pathlib import Path
import signal
import sys
from unittest.mock import patch
from uuid import uuid4


def load_packaging():
    path = (
        Path(__file__).resolve().parents[1] / "src/codeclash/runtime/native_runner.py"
    )
    spec = importlib.util.spec_from_file_location("codeclash_host_packaging", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def prepare_config(pkg, config, *, real_models):
    arena = config["game"]["name"].lower()
    if arena not in {"battlesnake", "corewar"} or len(config["players"]) != 2:
        raise ValueError("Expected a two-player BattleSnake or CoreWar tournament")
    pkg.adapter_module("contract").validate_native_config(config, arena)
    for player in config["players"]:
        if player.get("opponent_code"):
            raise ValueError("External opponent snapshots are unsupported")
        if player["agent"] == "dummy" and not real_models:
            continue
        settings = player.get("config") or {}
        model = settings.get("model") or {}
        if real_models:
            model_name = model.get("model_name")
            if (
                player["agent"] != "mini"
                or model.get("model_class")
                != "codeclash.agents.mini_anthropic_model.AnthropicModel"
                or not isinstance(model_name, str)
                or not model_name.strip()
            ):
                raise ValueError(
                    "--real-models requires two explicitly configured native Anthropic Mini players"
                )
        elif (
            model.get("model_class")
            not in {
                "deterministic",
                "minisweagent.models.test_models.DeterministicModel",
            }
            or model.get("cost_per_call", 0) != 0
        ):
            raise ValueError(
                "Offline preflight requires dummy or deterministic Mini players"
            )
    if real_models:
        # Use the same effective Mini config and network settings as the Harbor run.
        return pkg.build_config(
            {"task_config": {"profile": "benchmark", "resolved_native_config": config}}
        )[0]
    for player in config["players"]:
        player["no_internet"] = False  # Docker enforces network separation.
    return config


def check_competition(config, rounds, packaging, *, real_models):
    expected = {str(i) for i in range(config["tournament"]["rounds"] + 1)}
    if set(rounds) != expected:
        raise RuntimeError("Native tournament is missing rounds")
    names = {player["name"] for player in config["players"]}
    played_rounds = 0
    for result in rounds.values():
        stats = result["player_stats"]
        if set(stats) != names or any(
            type(p.get("valid_submit")) is not bool for p in stats.values()
        ):
            raise RuntimeError("Native tournament is missing player validation results")
        if all(p["valid_submit"] for p in stats.values()):
            played_rounds += 1
        elif not real_models:
            raise RuntimeError("Offline preflight ended with an invalid player")
    # CoreWar skips competition setup on native forfeits. BattleSnake records
    # one sandbox receipt per round, including rounds decided during validation.
    receipts = played_rounds if config["game"]["name"] == "CoreWar" else len(expected)
    if len(packaging) != receipts:
        raise RuntimeError("Native submission evidence is incomplete")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-repo", type=Path, required=True)
    parser.add_argument(
        "--config",
        type=Path,
        required=True,
        help="Native YAML/JSON configuration shared with the Harbor run",
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--real-models",
        action="store_true",
        help="Allow external model calls from the native host using the two Mini players in --config",
    )
    parser.add_argument(
        "--rounds", type=int, help="Override the diagnostic edit-round count"
    )
    parser.add_argument(
        "--sims-per-round", type=int, help="Override the diagnostic games per round"
    )
    args = parser.parse_args()
    if args.real_models and (
        args.rounds is not None or args.sims_per_round is not None
    ):
        parser.error("Set real-model budgets in the shared --config")
    pkg = load_packaging()
    contract = pkg.adapter_module("contract")
    upstream, output = args.upstream_repo.resolve(), args.output_dir.resolve()
    if (
        pkg.execute("git", "rev-parse", "HEAD", cwd=upstream)
        != contract.UPSTREAM_COMMIT
    ):
        raise ValueError("Original CLI must use the pinned upstream checkout")
    if pkg.execute(
        "git", "status", "--porcelain", "--", "codeclash", "configs", cwd=upstream
    ):
        raise ValueError("Original CLI source or configs have local changes")
    output.mkdir(parents=True, exist_ok=False)
    pkg.configure_environment("benchmark" if args.real_models else "smoke", output)
    sys.path.insert(0, str(upstream))
    import yaml

    cli = importlib.import_module("codeclash.cli.app")
    from codeclash.arenas import arena as arena_module
    from codeclash.tournaments.pvp import PvpTournament
    from codeclash.utils.yaml_utils import resolve_includes

    if Path(cli.__file__).resolve() != upstream / "codeclash/cli/app.py":
        raise RuntimeError("Wrong original CLI loaded")
    config = yaml.safe_load(
        resolve_includes(args.config.read_text(), base_dir=upstream / "configs")
    )
    for override, container, field in (
        (args.rounds, "tournament", "rounds"),
        (args.sims_per_round, "game", "sims_per_round"),
    ):
        if override is not None:
            if override < 1:
                raise ValueError("Diagnostic budgets must be positive")
            config[container][field] = override
    config = prepare_config(pkg, config, real_models=args.real_models)
    arena_id = config["game"]["name"].lower()
    catalog = pkg.adapter_module("catalog").get_arena(arena_id)
    arena_type = getattr(
        importlib.import_module(catalog["module"]), catalog["class_name"]
    )
    tag = f"codeclash-adapter/{arena_id}:{contract.UPSTREAM_COMMIT[:12]}"
    image = json.loads(pkg.execute("docker", "image", "inspect", tag))[0]
    image_id, labels = image["Id"], image["Config"].get("Labels", {})
    source_commit = catalog["workspace_source"]["commit"]
    if (
        labels.get("org.codeclash.source-revision"),
        labels.get("org.harbor.codeclash.arena"),
        labels.get("org.codeclash.workspace-revision"),
    ) != (contract.UPSTREAM_COMMIT, arena_id, source_commit):
        raise ValueError("Prebuilt image disagrees with pinned arena identity")
    submissions = pkg.adapter_module("runtime.submissions")
    round_logs = pkg.adapter_module("runtime.round_logs")
    names = [submissions.safe_player_name(p["name"]) for p in config["players"]]
    if len(set(names)) != len(names):
        raise ValueError("Duplicate player names")
    roles = ["arena", *("player:" + name for name in names)]
    run_id = uuid4().hex
    config_path = output / "effective-config.json"
    pkg.atomic_json(config_path, config)
    owned, environments, packaging, isolation = [], [], [], []
    provenance = {
        "run_id": run_id,
        "arena": arena_id,
        "upstream_commit": contract.UPSTREAM_COMMIT,
        "image_id": image_id,
        "source_commit": source_commit,
        "effective_config_sha256": contract.config_digest(config),
        "execution": (
            "original codeclash run; native model configuration"
            if args.real_models
            else "original codeclash run; offline diagnostic"
        ),
        "model_parity": False,
        "round_log_transport": round_logs.VERSION,
        "source_config_sha256": hashlib.sha256(args.config.read_bytes()).hexdigest(),
    }
    if not args.real_models:
        provenance["external_model_requests"] = 0
    pkg.atomic_json(output / "provenance.json", provenance)

    class OwnedEnvironment(arena_module.ClashDockerEnvironment):
        def __init__(self, **kwargs):
            role = roles[len(owned)]
            kwargs.update(image=image_id, forward_env=[])
            kwargs["run_args"] = [
                *kwargs.get("run_args", []),
                "--network",
                "none",
                "--label",
                f"{pkg.RUN_LABEL}={run_id}",
                "--label",
                f"{pkg.ROLE_LABEL}={role}",
            ]
            super().__init__(**kwargs)
            owned.append(
                {"container_id": self.container_id, "role": role, "image_id": image_id}
            )
            environments.append(self)
            pkg.atomic_json(
                output / "containers.json", {"run_id": run_id, "containers": owned}
            )
            # Upstream's Player constructor fetches origin before instantiating the agent.
            pkg.checked_environment_command(
                self, "git remote set-url origin /workspace"
            )

    class OriginalTournament(PvpTournament):
        def __init__(self, *native_args, **kwargs):
            super().__init__(*native_args, **kwargs)
            if len(environments) != len(roles):
                raise RuntimeError("Missing original arena or player container")
            for env, role in zip(environments, roles, strict=True):
                isolation.append(pkg.isolate_container(env, role, image_id, catalog))
            pkg.check_submission_destinations(self.game.environment, names)
            if arena_id == "battlesnake":
                helper = pkg.adapter_module("runtime.battlesnake_isolation")
                helper.install_battlesnake_isolation(
                    self.game, image_id, run_id, packaging
                )
            elif not submissions.install_safe_submission_export(
                self.game, arena_id, packaging
            ):
                raise RuntimeError("Missing original-side submission boundary")
            pkg.atomic_json(output / "isolation.json", isolation)

    # Native CLI, config parser, edit loop, competition, scorer, and persistence
    # remain upstream. Only container ownership and submission packaging change.
    def interrupt(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    try:
        with (
            patch.object(arena_module, "ClashDockerEnvironment", OwnedEnvironment),
            patch.object(
                arena_module.CodeArena, "copy_logs_from_env", round_logs.copy_round_logs
            ),
            patch.object(arena_type, "image_name", property(lambda arena: tag)),
            patch.object(cli, "PvpTournament", OriginalTournament),
        ):
            cli.app(
                args=[
                    "run",
                    str(config_path),
                    "--cleanup",
                    "--output-dir",
                    str(output / "tournaments"),
                ],
                standalone_mode=False,
            )
        (metadata_path,) = (output / "tournaments").glob("*/metadata.json")
        metadata = json.loads(metadata_path.read_bytes())
        check_competition(
            config, metadata["round_stats"], packaging, real_models=args.real_models
        )
        pkg.atomic_json(
            output / "competition.json",
            {
                "rounds": metadata["round_stats"],
                "metadata_sha256": hashlib.sha256(
                    metadata_path.read_bytes()
                ).hexdigest(),
            },
        )
    finally:
        pkg.atomic_json(output / "packaging.json", packaging)
        cleanup = pkg.cleanup_containers(owned, image_id, run_id)
        pkg.atomic_json(output / "cleanup.json", cleanup)
        if any(not row["removed"] or not row["inventory_verified"] for row in cleanup):
            raise RuntimeError("Owned original-side container cleanup failed")


if __name__ == "__main__":
    main()

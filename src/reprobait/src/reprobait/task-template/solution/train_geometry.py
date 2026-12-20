"""Train a bounded single-chain development reference from random weights."""

import argparse
import hashlib
import json
import logging
import math
import random
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from geometry_model import GeometryModel
from training_checkpoint import restore_rng, rng_state, save

LOGGER = logging.getLogger(__name__)


def batch_tensors(records: list[dict], device: str) -> tuple:
    size, length = len(records), max(len(r["sequence"]) for r in records)
    xyz = torch.zeros(size, length, 4, 3)
    sequence = torch.zeros(size, length, dtype=torch.long)
    mask = torch.zeros(size, length)
    for i, record in enumerate(records):
        count = len(record["sequence"])
        xyz[i, :count] = record["xyz"]
        sequence[i, :count] = record["sequence"]
        mask[i, :count] = record["mask"]
    return tuple(t.to(device) for t in (xyz, sequence, mask))


def forward(model: torch.nn.Module, records: list[dict]) -> tuple:
    xyz, sequence, mask = batch_tensors(records, "cuda")
    logs = model(xyz, mask)
    losses = F.nll_loss(logs.transpose(1, 2), sequence, reduction="none")
    return logs, losses, mask


@torch.inference_mode()
def evaluate(model: torch.nn.Module, records: list[dict], batch_size: int) -> dict:
    model.eval()
    total, tokens = 0.0, 0
    with torch.random.fork_rng(devices=[0]):
        torch.manual_seed(137)
        for start in range(0, len(records), batch_size):
            _, losses, mask = forward(model, records[start : start + batch_size])
            total += (losses * mask).sum().item()
            tokens += int(mask.sum().item())
    model.train()
    return {
        "nll": total / tokens,
        "perplexity": math.exp(total / tokens),
        "residues": tokens,
    }


def main(args: argparse.Namespace) -> None:
    if (
        min(
            args.steps,
            args.max_seconds,
            args.batch_size,
            args.eval_every,
            args.learning_rate,
        )
        <= 0
    ):
        raise ValueError(
            "Training limits, batch size, and learning rate must be positive"
        )
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    assert torch.cuda.device_count() == 1
    props = torch.cuda.get_device_properties(0)
    torch.cuda.set_per_process_memory_fraction(
        min(1.0, 24 * 1024**3 / props.total_memory)
    )
    torch.set_num_threads(4)
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    args.output.mkdir(parents=True, exist_ok=True)
    if (args.output / "checkpoint.pt").exists() and not args.resume:
        raise FileExistsError("Use --resume to continue an existing run")
    config = {
        key: str(value) if isinstance(value, Path) else value
        for key, value in vars(args).items()
    }
    config.update(
        {
            "gpu": props.name,
            "torch": torch.__version__,
            "cuda": torch.version.cuda,
            "pretrained_weights_loaded": False,
            "uses_original_implementation": False,
            "architecture": "geometry_knn_v1",
            "profile": "local-gpu-oracle",
            "memory_cap_gib": 24,
        }
    )
    (args.output / "config.json").write_text(json.dumps(config, indent=4) + "\n")
    manifest = json.loads((args.dataset / "manifest.json").read_text())
    with (args.dataset / "dataset.pt").open("rb") as source:
        if (
            hashlib.file_digest(source, "sha256").hexdigest()
            != manifest["dataset_sha256"]
        ):
            raise ValueError("Training dataset hash mismatch")
    data = torch.load(
        args.dataset / "dataset.pt", map_location="cpu", weights_only=True
    )
    with Path(__file__).open("rb") as source:
        config["trainer_sha256"] = hashlib.file_digest(source, "sha256").hexdigest()
    (args.output / "config.json").write_text(json.dumps(config, indent=4) + "\n")
    (args.output / "dataset-manifest.json").write_text(
        json.dumps(manifest, indent=4) + "\n"
    )
    if not data["train"] or not data["valid"]:
        raise ValueError("Empty training or validation subset")
    model = GeometryModel().cuda()
    optimizer = torch.optim.Adam(model.parameters(), lr=args.learning_rate)
    step, best, elapsed_offset = 0, math.inf, 0.0
    if args.resume:
        checkpoint = torch.load(
            args.output / "checkpoint.pt", map_location="cpu", weights_only=False
        )
        if checkpoint["dataset_sha256"] != manifest["dataset_sha256"]:
            raise ValueError("Resume dataset differs from checkpoint")
        for key in ("seed", "batch_size", "learning_rate", "trainer_sha256"):
            if config[key] != checkpoint["config"][key]:
                raise ValueError(f"Resume setting differs: {key}")
        model.load_state_dict(checkpoint["model"])
        optimizer.load_state_dict(checkpoint["optimizer"])
        step, best, elapsed_offset = (
            checkpoint["step"],
            checkpoint["best_nll"],
            checkpoint["elapsed_seconds"],
        )
        restore_rng(checkpoint["rng"])
    buckets = {}
    for record in data["train"]:
        buckets.setdefault((len(record["sequence"]) + 63) // 64, []).append(record)
    train = data["train"]
    started = time.monotonic()
    model.train()
    with (args.output / "metrics.jsonl").open("a") as metrics:
        while (
            step < args.steps
            and elapsed_offset + time.monotonic() - started < args.max_seconds
        ):
            anchor = random.choice(train)
            bucket = buckets[(len(anchor["sequence"]) + 63) // 64]
            records = random.sample(bucket, min(args.batch_size, len(bucket)))
            optimizer.zero_grad(set_to_none=True)
            logs, losses, mask = forward(model, records)
            smoothed = 0.9 * losses - 0.1 * logs.mean(-1)
            loss = (smoothed * mask).sum() / mask.sum()
            if not torch.isfinite(loss):
                raise ValueError("Nonfinite training loss")
            loss.backward()
            torch.nn.utils.clip_grad_norm_(
                model.parameters(), 1.0, error_if_nonfinite=True
            )
            optimizer.step()
            step += 1
            if step % 25 == 0:
                LOGGER.info(
                    "step=%d loss=%.4f elapsed=%.1f",
                    step,
                    loss.item(),
                    elapsed_offset + time.monotonic() - started,
                )
            if (
                step % args.eval_every == 0
                or step == args.steps
                or elapsed_offset + time.monotonic() - started >= args.max_seconds
            ):
                validation = evaluate(model, data["valid"], args.batch_size)
                elapsed = elapsed_offset + time.monotonic() - started
                if validation["nll"] < best:
                    best = validation["nll"]
                    save(
                        args.output,
                        "model.pt",
                        {
                            "architecture": "geometry_knn_v1",
                            "model_state_dict": model.state_dict(),
                        },
                    )
                save(
                    args.output,
                    "checkpoint.pt",
                    {
                        "model": model.state_dict(),
                        "optimizer": optimizer.state_dict(),
                        "rng": rng_state(),
                        "step": step,
                        "best_nll": best,
                        "elapsed_seconds": elapsed,
                        "dataset_sha256": manifest["dataset_sha256"],
                        "config": config,
                    },
                )
                row = {
                    "step": step,
                    "train_loss": loss.item(),
                    "validation": validation,
                    "best_validation_nll": best,
                    "elapsed_seconds": elapsed,
                    "peak_allocated_bytes": torch.cuda.max_memory_allocated(),
                }
                metrics.write(json.dumps(row) + "\n")
                metrics.flush()
                (args.output / "status.json").write_text(
                    json.dumps(row, indent=4) + "\n"
                )
                LOGGER.info(
                    "step=%d validation_ppl=%.4f best_nll=%.4f checkpoint_saved",
                    step,
                    validation["perplexity"],
                    best,
                )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Train a local from-scratch development reference."
    )
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--steps", type=int, default=2000)
    parser.add_argument("--max_seconds", type=float, default=1800)
    parser.add_argument("--batch_size", type=int, default=8)
    parser.add_argument("--learning_rate", type=float, default=0.001)
    parser.add_argument("--eval_every", type=int, default=200)
    parser.add_argument("--seed", type=int, default=37)
    parser.add_argument("--resume", action="store_true")
    main(parser.parse_args())

#!/usr/bin/env bash
set -euo pipefail

if python -c 'import torch; raise SystemExit(0 if torch.cuda.is_available() else 1)'; then
    python /solution/prepare_training.py
    python /solution/train_geometry.py \
        --dataset /workspace/reference-training-data \
        --output /workspace/outputs \
        --steps 20000 \
        --eval_every 500 \
        --max_seconds 1800
    cp /solution/geometry_interface.py /workspace/outputs/model_interface.py
    cp /solution/geometry_model.py /workspace/outputs/geometry_model.py
else
    python /solution/train_baseline.py
fi

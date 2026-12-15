"""Use Git LFS batch transfers to populate a reusable volume on CPU."""

import modal

app = modal.App("robowild-assets")
assets = modal.Volume.from_name("robowild-assets-01-01", create_if_missing=True)
image = modal.Image.from_registry("ubuntu:24.04", add_python="3.12").run_commands(
    "apt-get update && apt-get install -y --no-install-recommends git git-lfs ca-certificates"
)


@app.function(
    image=image,
    volumes={"/data": assets},
    cpu=2,
    memory=8192,
    timeout=1800,
    scaledown_window=2,
    retries=0,
    max_containers=1,
)
def cache():
    import subprocess
    from pathlib import Path

    sha = "08624522da28a063eb13335112a7d7ec2e1cf993"
    subprocess.run(
        [
            "bash",
            "-ec",
            f"""
    GIT_LFS_SKIP_SMUDGE=1 git clone --no-checkout https://huggingface.co/datasets/xlangai/RoboWild /tmp/repo
    cd /tmp/repo
    git lfs install --local
    GIT_LFS_SKIP_SMUDGE=1 git checkout {sha}
    git -c lfs.concurrenttransfers=5 lfs pull --include='scenes/**,robots/**,materials/**,objects/**,utils/**'
    test -s scenes/scene01/scene_split.yaml
    du -sh scenes robots materials objects utils
    mkdir -p /data/assets
    cp -r scenes robots materials objects utils LICENSE* NOTICE* /data/assets/
    """,
        ],
        check=True,
    )
    Path("/data/revision").write_text(sha)
    assets.commit()
    print("Cached", sha)


@app.local_entrypoint()
def main():
    cache.remote()

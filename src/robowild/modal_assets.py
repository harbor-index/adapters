"""Use Git LFS batch transfers to populate a reusable volume on CPU."""

from pathlib import Path
import modal

app = modal.App("robowild-assets")
assets = modal.Volume.from_name("robowild-assets-01-01", create_if_missing=True)
image = (
    modal.Image.from_registry("ubuntu:24.04", add_python="3.12")
    .run_commands(
        "apt-get update && apt-get install -y --no-install-recommends git git-lfs ca-certificates"
    )
    .add_local_file(
        Path(__file__).parent / "src/robowild/task-template/tests/asset-revision",
        "/asset-revision",
    )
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

    sha = Path("/asset-revision").read_text().strip()
    subprocess.run(
        [
            "bash",
            "-ec",
            f"""
    GIT_LFS_SKIP_SMUDGE=1 git clone --no-checkout https://huggingface.co/datasets/xlangai/RoboWild /tmp/repo
    cd /tmp/repo
    git lfs install --local
    GIT_LFS_SKIP_SMUDGE=1 git checkout {sha}
    test "$(git rev-parse HEAD)" = "{sha}"
    git -c lfs.concurrenttransfers=5 lfs pull --include='scenes/**,robots/**,materials/**,objects/**,utils/**'
    test -s scenes/scene01/scene_split.yaml
    du -sh scenes robots materials objects utils
    if test -d /data/assets; then test "$(cat /data/revision)" = "{sha}"; fi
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

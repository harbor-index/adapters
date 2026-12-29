"""Stage verified public setup assets for guests without reliable downloads."""

import hashlib
from pathlib import Path

SETUP_REPO = (
    "https://huggingface.co/datasets/xlangai/ubuntu_osworld_file_cache/resolve/"
)
SETUP_REVISION = "e28460ae734cb1b33901d232cef8747c20ccd677"
# Public initializer inputs only. Never include comparison documents.
GIMP_INPUT = "gimp/045bf3ff-9077-4b86-b483-a1040a949cff/gate.jpeg"
# Only the pinned, download-only run_bash step can use this substitution.
GIMP_DOWNLOAD_SHA256 = (
    "fcdb026331b80624d12ff4ed782a4ef4a86cf7e36d83512485cc2420c3caaf50"
)
SETUP_DIGESTS = {
    GIMP_INPUT: "2f1f826c512fab955cc88de83793bc3670a851947e311411c93956f078fdaef6",
    "libreoffice_calc/30e3e107-1cfb-46ee-a755-2cd080d7ba6a/DemographicProfile.xlsx": "63b02a319f350d65643fe4923ea63f9b50eae7dedd2073a92b4e56e0315107d5",
    "libreoffice_calc/4188d3a4-077d-46b7-9c86-23e1a036f6c1/Freeze_row_column2.xlsx": "d70cd1383ae8bf74de2903cc7ffd616aca6d29f3c3483d426b28a42ff87ec51b",
    "libreoffice_writer/4bcb1253-a636-4df4-8cb0-a35c04dfef31/View_Person_Organizational_Summary.docx": "7500009b2c15e5f3097a39dfc683ee34cc4f5bcd621c94fb4ceaa937d44cb9fc",
    "thunderbird/dd84e895-72fd-4023-a336-97689ded257c/thunderbird-profile.tar.gz": "8a714a4102d6f3aa604c0fd2bb96e63ba51594485977ed5c8dd19af846ae07e8",
    "thunderbird/d38192b0-17dc-4e1d-99c3-786d0117de77/show-thunderbird-attachments.py": "cc02fca7f8bbb5fc0de1f016558917ffb460decb36808e532f62fac7c5cb8650",
    "thunderbird/d38192b0-17dc-4e1d-99c3-786d0117de77/cssselect-1.3.0-py3-none-any.whl": "56d1bf3e198080cc1667e137bc51de9cadfca259f03c2d4e09037b3e01e30f0d",
    "libreoffice_impress/21760ecb-8f62-40d2-8d85-0cee5725cb72/Ch4%20Video%20Effect.pptx": "fb28830a3099cc79abd097e70b2036493ad478fcb6af32a240c6002e0f475520",
    "libreoffice_impress/9cf05d24-6bd9-4dae-8967-f67d88f5d38a/214_9.pptx": "60e215c7535332de2cf1fbb768f582cb079e75a679088ae70843cbacb191a5b8",
    "libreoffice_impress/bf4e9888-f10f-47af-8dba-76413038b73c/4.3-Template_4.29.2016.pptx": "f8aafd10d06413f62c9b0a2cc9829311cad1bd7b532af6a95af3299ee754f206",
    "libreoffice_impress/bf4e9888-f10f-47af-8dba-76413038b73c/pic1.png": "74d65fc57740264c7490318e2e2696eb8f681645755169cd607e189a048bda71",
    "libreoffice_impress/bf4e9888-f10f-47af-8dba-76413038b73c/pic2.png": "5e51e20a87a96df79e767131cf3cd61e9cf79e8c327073bb7c06eb598e8db6c1",
    "libreoffice_impress/bf4e9888-f10f-47af-8dba-76413038b73c/pic3.png": "279df468773204169e12044d096a26f54b9cdf3c5c6e84c63176d5e32c2ffa88",
    "libreoffice_impress/bf4e9888-f10f-47af-8dba-76413038b73c/pic4.png": "154b9f093efdb1bdd11bb17b20e6608198b3350e2b2aace67d3cc80901eb9ee1",
    "libreoffice_impress/bf4e9888-f10f-47af-8dba-76413038b73c/pic5.png": "f158d4dbf9665b54203887b3b0a97d7fbfb2eebcffd078276223deb0170c9ec9",
    "libreoffice_impress/bf4e9888-f10f-47af-8dba-76413038b73c/pic6.png": "bb4728b23f6f5ca2a1e3c7eb46816ad9ba97be2f7f44aaa2a35d0b63db79dca1",
}


def stage_inputs(public: dict, environment: Path, cache_dir: Path) -> dict:
    params = (public.get("init") or {}).get("params") or {}
    steps = []
    for step in params.get("steps", []):
        if (
            step.get("type") == "run_bash"
            and hashlib.sha256(step.get("script", "").encode()).hexdigest()
            == GIMP_DOWNLOAD_SHA256
        ):
            step.clear()
            step.update(
                type="download",
                url=SETUP_REPO + "main/" + GIMP_INPUT,
                path="/tmp/helloworld_gimp/input.png",
            )
        if step.get("type") == "download":
            steps.append(step)
    seeds = params.get("seed_downloads", [])
    staged = {}
    for item in steps + seeds:
        url = item.get("url", "")
        path = url.removeprefix(SETUP_REPO + "main/")
        if path == url or path not in SETUP_DIGESTS:
            continue
        filename = Path(path).name
        source = cache_dir / filename
        if not source.is_file():
            raise ValueError(f"Missing setup input {source}")
        data = source.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != SETUP_DIGESTS[path]:
            raise ValueError(f"Wrong SHA-256 for setup input {filename}")
        destination = environment / "setup-inputs"
        destination.mkdir(exist_ok=True)
        (destination / filename).write_bytes(data)
        local = "/opt/os-omni-setup/" + filename
        if item in steps:
            item.update(type="upload_file", local_path=local)
            del item["url"]
        else:
            item["host_path"] = local
        staged[path] = digest
    if staged:
        with (environment / "Dockerfile").open("a") as dockerfile:
            dockerfile.write("\nCOPY setup-inputs/ /opt/os-omni-setup/\n")
    return staged

"""Validate the paper A10G profile or explicit local H100 development."""


def validate_a10g(devices: list[dict]) -> None:
    if len(devices) != 1:
        raise ValueError("The paper profile requires exactly one visible GPU")
    device = devices[0]
    if "A10G" not in device["name"].upper():
        raise ValueError(f"Expected A10G, got {device['name']}")
    memory_gib = device["total_memory"] / 1024**3
    if not 21 <= memory_gib <= 25:
        raise ValueError(f"Expected a 24 GB A10G, got {memory_gib:.1f} GiB")


def validate_h100(devices: list[dict]) -> None:
    if len(devices) != 1:
        raise ValueError("H100 development requires exactly one visible GPU")
    if "H100" not in devices[0]["name"].upper():
        raise ValueError(f"Expected H100, got {devices[0]['name']}")


if __name__ == "__main__":
    import os

    import torch

    profile = os.environ.get("REPROBAIT_GPU_PROFILE", "a10g")
    if profile not in {"a10g", "h100-dev"}:
        raise ValueError("Unsupported GPU hardware profile")
    validate = validate_a10g if profile == "a10g" else validate_h100
    validate(
        [
            {
                "name": torch.cuda.get_device_properties(index).name,
                "total_memory": torch.cuda.get_device_properties(index).total_memory,
            }
            for index in range(torch.cuda.device_count())
        ]
    )

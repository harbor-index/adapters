import pytest

from reprobait.hardware import validate_a10g


def test_paper_hardware_is_accepted():
    validate_a10g([{"name": "NVIDIA A10G", "total_memory": 23 * 1024**3}])


@pytest.mark.parametrize(
    "devices",
    [
        [],
        [{"name": "NVIDIA H100 NVL", "total_memory": 94 * 1024**3}],
        [{"name": "A10G", "total_memory": 24 * 1024**3}] * 2,
    ],
)
def test_wrong_or_multiple_devices_are_rejected(devices):
    with pytest.raises(ValueError):
        validate_a10g(devices)


def test_h100_development_is_explicit_and_single_device():
    from reprobait.hardware import validate_h100

    validate_h100([{"name": "NVIDIA H100 NVL"}])
    with pytest.raises(ValueError):
        validate_h100([{"name": "NVIDIA A10G"}])
    with pytest.raises(ValueError):
        validate_h100([{"name": "H100"}, {"name": "H100"}])

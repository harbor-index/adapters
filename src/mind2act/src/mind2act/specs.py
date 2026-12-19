"""Validate the exact public-source to runtime version-label migration."""

import copy
import hashlib

from .common import HERE, contained, read_json, verify_file


def compatibility(cell):
    return next(
        (
            e
            for e in read_json(HERE / "spec-compatibility.json")["entries"]
            if e["cell"] == cell
        ),
        None,
    )


def checked_runtime_spec(package, record):
    source = contained(package, record["spec"])
    verify_file(source, record["spec_file_sha256"])
    rule = compatibility(record["task"] + "/" + record["difficulty"])
    if rule is None:
        if record.get("runtime_spec"):
            raise ValueError("unexpected runtime spec override")
        return source, record["spec"], record["spec_file_sha256"]
    if record["spec_file_sha256"] != rule["source_spec_sha256"]:
        raise ValueError("runtime migration source is not the pinned public scene")
    original = read_json(source)
    if original["config"]["scoring_version"] != rule["before"]:
        raise ValueError("unexpected source scoring version")
    expected = copy.deepcopy(original)
    expected["config"]["scoring_version"] = rule["after"]
    relative = record.get("runtime_spec")
    if not relative:
        raise ValueError(
            "runtime spec missing; run mind2act-prepare specs on the prepared public package"
        )
    if relative != rule["resource"]:
        raise ValueError("unexpected runtime spec path")
    runtime = contained(package, relative)
    verify_file(runtime, rule["runtime_spec_sha256"])
    if read_json(runtime) != expected:
        raise ValueError("runtime migration changes more than the version label")
    if record.get("runtime_spec_sha256") != rule["runtime_spec_sha256"]:
        raise ValueError("runtime spec receipt mismatch")
    return runtime, relative, rule["runtime_spec_sha256"]


def materialize_specs(package, records):
    """Retain original public specs and write only the nine canonical derived files."""
    result = []
    for record in records:
        row = dict(record)
        rule = compatibility(row["task"] + "/" + row["difficulty"])
        if rule:
            source = contained(package, row["spec"])
            verify_file(source, rule["source_spec_sha256"])
            relative = rule["resource"]
            target = contained(package, relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                verify_file(target, rule["runtime_spec_sha256"])
            else:
                original = source.read_bytes()
                old, new = rule["before"].encode(), rule["after"].encode()
                updated = original.replace(old, new, 1)
                if (
                    original.count(old) != 1
                    or hashlib.sha256(updated).hexdigest()
                    != rule["runtime_spec_sha256"]
                ):
                    raise ValueError("unexpected version migration bytes")
                target.write_bytes(updated)
            row.update(
                runtime_spec=relative, runtime_spec_sha256=rule["runtime_spec_sha256"]
            )
        checked_runtime_spec(package, row)
        result.append(row)
    return result

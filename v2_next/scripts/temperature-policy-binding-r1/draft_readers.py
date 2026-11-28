"""Test source-policy rollover with isolated readers before changing any runner."""
import importlib.util
import json
from pathlib import Path
import sys

from verify_binding import (
    ACTIVE_POLICY_SHA,
    HISTORICAL_POLICY_SHA,
    PAIR,
    PAIR_SHA,
    REPO,
    checked_bytes,
    require,
    sha,
    split_policy,
)


BINDING = REPO / "artifacts/temperature-policy-binding/20261122/binding-26be159d"
OUTPUT = BINDING / "reader-draft"
PROFILE = Path(r"C:\Users\user\Desktop\SmartFactory\IDXPROFILE_20261118_98e4b56c_r2\code\profile.py")
SCRIPTS = REPO / "scripts/temperature-pair-verification"
FULL = SCRIPTS / "full_contract.py"
HEAP = SCRIPTS / "heap_profile_r1/code/profile.py"
K = SCRIPTS / "candidate_checkpoint_r1/rehash_contract.py"


def edited(source, expected, changes):
    original = checked_bytes(source, expected)
    current = original.decode("utf-8").replace("\r\n", "\n")
    for before, after in changes:
        require(current.count(before) == 1, f"Replacement point ambiguous: {source}: {before}")
        current = current.replace(before, after, 1)
    return current


def main():
    require(not OUTPUT.exists(), "A fresh reader draft directory is required")
    frozen = json.loads(checked_bytes(PAIR, PAIR_SHA))
    dependencies = frozen["dependency_pins"]
    historical = BINDING / "AGENTS.historical.md"
    live = REPO / "AGENTS.md"
    previous, _ = split_policy(checked_bytes(live, ACTIVE_POLICY_SHA))
    require(checked_bytes(historical, HISTORICAL_POLICY_SHA) == previous, "Historical policy differs")

    policy_code = f'''"""Resolve the declared historical policy pin with a separately checked active policy."""
import hashlib
from pathlib import Path

ACTIVE = Path({str(live)!r})
HISTORICAL = Path({str(historical)!r})
ACTIVE_SHA = {ACTIVE_POLICY_SHA!r}
HISTORICAL_SHA = {HISTORICAL_POLICY_SHA!r}


def expected_source_sha(path, expected):
    candidate = Path(path)
    current = hashlib.sha256(candidate.read_bytes()).hexdigest()
    if candidate != ACTIVE or expected != HISTORICAL_SHA:
        return current
    if current != ACTIVE_SHA:
        raise ValueError("Active repository policy changed")
    old = hashlib.sha256(HISTORICAL.read_bytes()).hexdigest()
    if old != HISTORICAL_SHA:
        raise ValueError("Archived policy bytes changed")
    return old
'''
    generated = {"draft_policy_paths.py": policy_code}
    transform = {}
    transform["draft_original_contract.py"] = (FULL, dependencies[str(FULL)], [
        ("import projection_contract as projection",
         "import projection_contract as projection\nfrom draft_policy_paths import expected_source_sha"),
        ("require(sha(REPO/name) == digest, 'Current source changed: '+name)",
         "require(expected_source_sha(REPO/name, digest) == digest, 'Bound source changed: '+name)"),
    ])
    transform["draft_reference_profile.py"] = (PROFILE, dependencies[str(PROFILE)], [
        ("CODE = Path(__file__).resolve().parent", f"CODE = Path({str(PROFILE.parent)!r})"),
        ("import full_contract as c", "import draft_original_contract as c\nfrom draft_policy_paths import expected_source_sha"),
        ("c.require(c.sha(name) == digest_value, 'Pinned profile dependency changed: '+name)",
         "c.require(expected_source_sha(name, digest_value) == digest_value, 'Pinned profile dependency changed: '+name)"),
        ("        location = str(Path(module.__file__).resolve())",
         "        # The original module remains part of the historical receipt.\n"
         f"        location = {str(FULL)!r} if module is c else str(Path(module.__file__).resolve())"),
    ])
    transform["draft_capped_profile.py"] = (HEAP, dependencies[str(HEAP)], [
        ("CODE = Path(__file__).resolve().parent",
         f"CODE = Path({str(HEAP.parent)!r})\nfrom draft_policy_paths import expected_source_sha"),
        ("'heap4_immutable_reference_profile', REFERENCE_ROOT/'code/profile.py'",
         "'heap4_draft_reference_profile', Path(__file__).with_name('draft_reference_profile.py')"),
        ("c.require(sha(filename) == expected, 'Capped profile dependency changed: '+filename)",
         "c.require(expected_source_sha(filename, expected) == expected, 'Capped profile dependency changed: '+filename)"),
    ])
    transform["draft_pair_contract.py"] = (K, frozen["source_pins"][str(K)], [
        ("CODE = Path(__file__).resolve().parent",
         f"CODE = Path({str(K.parent)!r})\nfrom draft_policy_paths import expected_source_sha"),
        ("'rehash_qualified_full_profile', CODE.parent/'heap_profile_r1/code/profile.py'",
         "'rehash_draft_capped_profile', Path(__file__).with_name('draft_capped_profile.py')"),
    ] + [
        (f"require(sha({name}) == expected, '{label}'+{name})",
         f"require(expected_source_sha({name}, expected) == expected, '{label}'+{name})")
        for name, label in (
            ("filename", "Selected repository source changed: "),
            ("name", "Checkpoint input/source changed: "),
            ("name", "Experimental input changed: "),
        )
    ])
    for name, (source, digest, changes) in transform.items():
        generated[name] = edited(source, digest, changes)
    for name, body in generated.items():
        compile(body, name, "exec")
    OUTPUT.mkdir()
    draft_hashes = {}
    for name, body in generated.items():
        path = OUTPUT / name
        raw = body.encode("utf-8")
        with path.open("xb") as stream:
            stream.write(raw)
        draft_hashes[name] = sha(raw)
    sys.path.insert(0, str(SCRIPTS))
    sys.path.insert(0, str(OUTPUT))
    entry = OUTPUT / "draft_pair_contract.py"
    spec = importlib.util.spec_from_file_location("draft_pair_contract", entry)
    forward = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(forward)
    check, _ = forward.check(PAIR, PAIR_SHA)
    forward.check_qualification_evidence(check)
    record = dict(
        status="ISOLATED_READERS_PASSED_NATIVE_ADMISSION_NOT_CHANGED",
        original_pair_sha256=PAIR_SHA,
        historical_policy_sha256=HISTORICAL_POLICY_SHA,
        active_policy_sha256=ACTIVE_POLICY_SHA,
        derived_sources=draft_hashes,
        immutable_source_bindings={str(s): original for s, original, _ in transform.values()},
    )
    for name, digest in draft_hashes.items():
        checked_bytes(OUTPUT / name, digest)
    checked_bytes(live, ACTIVE_POLICY_SHA)
    checked_bytes(historical, HISTORICAL_POLICY_SHA)
    result = OUTPUT / "readback.json"
    with result.open("x", encoding="utf-8") as out:
        json.dump(record, out, ensure_ascii=False, indent=2)
        out.write("\n")
    print(json.dumps(dict(result=str(result),result_sha256=sha(result.read_bytes()),**record)))


if __name__ == "__main__":
    main()


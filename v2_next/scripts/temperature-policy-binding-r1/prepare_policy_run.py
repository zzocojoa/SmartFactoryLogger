"""Prepare a fresh checkpoint run while preserving both versions of the policy."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import sys
from uuid import uuid4

from materialize_runner import BINDING, BINDING_READBACK, BINDING_SHA, RUNNER as OUTPUT
from verify_binding import DESKTOP, PAIR, PAIR_SHA, checked_bytes, require


BASE_REQUEST = DESKTOP / "SHELLLAUNCH_49d52f680842/launch.json"
BASE_REQUEST_SHA = "66c3221008da0d3865b7b5aa45c0b617ed43d7043ebe4e16ad5246b2bfdb3af8"
RUNNER = {
    "audit_rehash.py": "03af46130b19f3e3cf11da293f05aa6b3f5035123b7ba46a34fe755df80485af",
    "capped_profile.py": "d310005d7397884886bddb3932051f9163f8149e4eca1b8143697f8caa7d4c20",
    "historical_contract.py": "ed8b349e2c5cc118ae042aa32d1b7653c573b62e89eafc67c03ea2bad295fc5e",
    "invoke-rehash.ps1": "7daee109464585e20a8bcdf6b89416df6a8cf1a3858f0ae660395aac00fa77b1",
    "invoke-shell-launch.ps1": "7fe8046133f293023e185675314a3c846cab0048cf45c2ad1c49f5ac6489bc3d",
    "policy_paths.py": "f513fdf92d033158db4aec9664ad0d9dc56e693de6cedeaf16493eda20658a82",
    "reference_profile.py": "95bb222c97d104acd5f02a40d832bee8001545b0f6ce06acd7f3e2a538ee3e9b",
    "rehash_contract.py": "fe24738461557022edc6e278af24f3cd4ca4ca11fa64d19e42fb557add7432e1",
    "rehash_memory_capture.py": "7a59b314014858c90cb9f628c5b8e8fd444507f69803f215b304b70a9e3f2d32",
    "run_rehash.py": "2ac86c622aedd39f4b1b802ff2a588d57ba6997c85083e2f3659693c83ec6331",
}
CURRENT_RUNNER = OUTPUT.with_name("candidate_checkpoint_policy_r2")
CURRENT_PINS = {
    **RUNNER,
    "historical_contract.py": "e48d3a3456ac50ad99bef163612c012d065e1af6f3b3e7c11a0fc0ebe6086b5e",
    "invoke-rehash.ps1": "f3a93559ae89ffc9ba0b8051394ae1c4ed86441aceb33e45806f7f4b10a657cb",
    "invoke-shell-launch.ps1": "3cfef8b9e55ed01a3d52b4bfe57288af9573770fd0241650ddcc65b0495ac18a",
    "rehash_contract.py": "b02ae49f062bb7951e23f24ac8bba36ce400953d44becef7540e4e7b6be0f781",
    "runtime_readback.py": "16df82962d560e1c835669912109266cb549ee07540f6f3d2f75e861677ed71a",
}


def fresh_directory(prefix):
    path = DESKTOP / (prefix + uuid4().hex[:12])
    path.mkdir()
    return path


def write_new(path, data):
    with path.open("xb") as stream:
        stream.write(data)


def save(path, value):
    raw = (json.dumps(value, indent=2) + "\n").encode()
    write_new(path, raw)
    return sha256(raw).hexdigest()


def load_runner(directory=CURRENT_RUNNER, pins=CURRENT_PINS):
    require({path.name for path in directory.iterdir()} == set(pins), "Runner file set differs")
    source = {name: checked_bytes(directory / name, digest) for name, digest in pins.items()}
    sys.path.insert(0, str(directory))
    import rehash_contract

    require(rehash_contract.CODE == directory, "Unexpected loaded runner")
    return rehash_contract, source


def prepare_contract(runner, sources, schema="sfl-experimental-checkpoint-policy-bound-v2"):
    plan = json.loads(checked_bytes(PAIR, PAIR_SHA))
    inputs = {
        Path(name).name: checked_bytes(Path(name), digest) for name, digest in plan["input_pins"].items()
    }
    checked_bytes(BINDING_READBACK, BINDING_SHA)
    runner.c.check_runtime_qualification()
    root = fresh_directory("IDXFULL_")
    for folder, data in ((root / "source-snapshots", sources), (root / "inputs", inputs)):
        folder.mkdir()
        for name, raw in data.items():
            write_new(folder / name, raw)
    source_hashes = {name: sha256(raw).hexdigest() for name, raw in sources.items()}
    plan.update(
        schema=schema,
        policy_binding=BINDING,
        source_pins={str(runner.CODE / name): digest for name, digest in source_hashes.items()},
        source_snapshots={str(root / "source-snapshots" / name): digest for name, digest in source_hashes.items()},
        input_pins={str(root / "inputs" / name): sha256(raw).hexdigest() for name, raw in inputs.items()},
        input_directory=str(root / "inputs"),
        works={action: str(fresh_directory(value["prefix"])) for action, value in runner.ACTIONS.items()},
        lifecycle_work=str(fresh_directory("TPAIR_LIFE_")),
    )
    plan["closed_trees"]["code"] = runner.pin_tree(runner.CODE)
    plan["closed_trees"]["inputs"] = runner.pin_tree(root / "inputs")
    plan["evidence_pins"][str(BINDING_READBACK)] = BINDING_SHA
    contract = root / "contract.json"
    digest = save(contract, plan)
    runner.check(contract, digest)
    runner.check_qualification_evidence(plan)
    return contract, digest


def prepare_request(runner, contract, digest, action):
    plan, _ = runner.check(contract, digest)
    request = json.loads(checked_bytes(BASE_REQUEST, BASE_REQUEST_SHA))
    if action == "pair":
        fixture = contract.parent / "fixture-readback.json"
        qualification = runner.sha(fixture)
        runner.admission(contract, digest, plan, qualification)
    else:
        qualification = ""
    lifecycle = action == "lifecycle"
    if not lifecycle:
        runner.check_lifecycle(plan, digest)
    work = Path(plan["lifecycle_work"] if lifecycle else plan["works"][action])
    require(work.is_dir() and not any(work.iterdir()), "Expected a fresh execution directory")
    wrapper = str(runner.CODE / "invoke-rehash.ps1")
    launcher = str(runner.CODE / "invoke-shell-launch.ps1")
    request.update(
        launcher_sha256=plan["source_pins"][launcher],
        wrapper=wrapper,
        wrapper_sha256=plan["source_pins"][wrapper],
        contract=str(contract),
        contract_sha256=digest,
        work=str(work),
        native_mode="Lifecycle" if lifecycle else "Run",
        action="fixture" if lifecycle else action,
        qualification_sha256=qualification,
    )
    path = fresh_directory("SHELLLAUNCH_") / "launch.json"
    return path, save(path, request), work


def main():
    parser = ArgumentParser()
    parser.add_argument("action", choices=("lifecycle", "fixture", "pair"))
    parser.add_argument("--contract", type=Path)
    parser.add_argument("--contract-sha256")
    args = parser.parse_args()
    runner, sources = load_runner()
    if args.action == "lifecycle":
        require(args.contract is None and args.contract_sha256 is None, "Lifecycle requires a new contract")
        contract, digest = prepare_contract(runner, sources)
    else:
        require(args.contract is not None and args.contract_sha256 is not None, "Exact prepared contract required")
        contract, digest = args.contract, args.contract_sha256
    manifest, manifest_sha, work = prepare_request(runner, contract, digest, args.action)
    print(json.dumps(dict(status="PREPARED_NO_DISPATCH", contract=str(contract), contract_sha256=digest,
                          manifest=str(manifest), manifest_sha256=manifest_sha, work=str(work))))


if __name__ == "__main__":
    main()

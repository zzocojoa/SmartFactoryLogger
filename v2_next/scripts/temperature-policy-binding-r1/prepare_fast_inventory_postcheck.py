"""Bind the source postcheck to the qualified inventory-only runner."""
from copy import deepcopy
import importlib.util
from pathlib import Path

from materialize_fast_inventory import NEW_SCHEMA
from materialize_runner import replace_one
from prepare_fast_inventory_fixture import PINS
from prepare_policy_run import CURRENT_PINS
from verify_binding import DESKTOP, REPO, checked_bytes, require, sha


BASE = REPO / "scripts/temperature-checkpoint-postcheck-r3/postcheck.py"
BASE_SHA = "c4fa029c10d15f92525e68af4cdf87fd85254b9d8347effc8f17f8eb25af0cf2"
OUTPUT = REPO / "scripts/temperature-checkpoint-postcheck-r4/postcheck.py"
CONTRACT = DESKTOP / "IDXFULL_f9f203386222/contract.json"
CONTRACT_SHA = "75394443dc708db5e910060be6c7ab8d987b0e62d753deaaf78007f72b0e0589"
FIXTURE_SHA = "ffc965afdc54d51f629e8a4d98bb3f5e3706aa68d1164d814dc5dad4a3d2eda2"


def build():
    body = checked_bytes(BASE, BASE_SHA).decode().replace("\r\n", "\n")
    body = replace_one(body, "IDXFULL_4f34524d1a29", CONTRACT.parent.name)
    body = replace_one(body, "c411c139c3f79487e0d02558492d485d30c3735e691c56be5ba986509ebb7de3", CONTRACT_SHA)
    body = replace_one(body, "candidate_checkpoint_policy_r2/", "candidate_checkpoint_policy_r3/")
    previous_schema = "sfl-experimental-checkpoint-policy-bound-v2"
    require(body.count(previous_schema) == 2, "Postcheck schema anchors changed")
    body = body.replace(previous_schema, NEW_SCHEMA)
    body = replace_one(body, "('audit_rehash.py', 'rehash_memory_capture.py', 'run_rehash.py')",
                       "('audit_rehash.py', 'run_rehash.py')")
    module = "rehash_memory_capture.py"
    scanner = "artifact_inventory_scan.py"
    allowance = (
        f"    require(old['closed_trees']['code']['files']['{module}'] == '{CURRENT_PINS[module]}'\n"
        f"            and new['closed_trees']['code']['files']['{module}'] == '{PINS[module]}'\n"
        f"            and new['closed_trees']['code']['files']['{scanner}'] == '{PINS[scanner]}',\n"
        "            'Unqualified storage lookup implementation')\n"
    )
    return replace_one(body, "    for plan in (old, new):", allowance + "    for plan in (old, new):")


def preflight(body):
    spec = importlib.util.spec_from_file_location("fast_inventory_postcheck", OUTPUT)
    module = importlib.util.module_from_spec(spec)
    exec(compile(body, str(OUTPUT), "exec"), vars(module))
    readers = module.bound_readers(FIXTURE_SHA)
    for reader in readers.values():
        reader.win_path = Path
    plans = module.read_contracts(readers)
    pair = readers["pair"]
    original = pair.read_verified_json(Path(pair.MANIFEST), pair.MANIFEST_SHA)
    for action, reader in readers.items():
        reader.closed_trees(plans[action])
        reader.fixture_admission(plans[action], original)
    shipped = readers["shipped"]
    receipt = shipped.read_verified_json(Path(module.SHIPPED_ROOT / "shipped-readback.json"), module.SHIPPED_RECEIPT_SHA)
    shipped.terminal_receipt(receipt, "shipped", plans["shipped"], module.SHIPPED_CONTRACT_SHA)
    for mutation in ("scanner", "bounds"):
        changed = deepcopy(plans["pair"])
        if mutation == "scanner":
            changed["closed_trees"]["code"]["files"]["artifact_inventory_scan.py"] = "0" * 64
        else:
            changed["policy"]["disk_floor_bytes"] = 0
        try:
            module.equivalent_search(plans["shipped"], changed)
        except ValueError:
            continue
        raise ValueError(f"Postcheck accepted a changed {mutation}")


def main():
    require(not OUTPUT.exists(), "New source postcheck destination required")
    body = build()
    preflight(body)
    OUTPUT.parent.mkdir()
    with OUTPUT.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(body)
    print(f"POSTCHECK_INPUTS_VALIDATED_ONLY {OUTPUT} SHA256={sha(OUTPUT.read_bytes())}")


if __name__ == "__main__":
    main()

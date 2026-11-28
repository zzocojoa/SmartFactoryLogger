"""Prepare only the bounded qualification for the faster inventory."""
from argparse import ArgumentParser
import json
from pathlib import Path

from materialize_fast_inventory import NEW_SCHEMA, OUTPUT
from prepare_policy_run import CURRENT_PINS, load_runner, prepare_contract, prepare_request
from verify_binding import require


PINS = {
    **CURRENT_PINS,
    "artifact_inventory_scan.py": "7f084a8ac5719781c735682337a3fe0e9276f093f65806749e2f3aa0983fbc1d",
    "invoke-rehash.ps1": "7f678fe9369e1bd7c0aeb2bbd748628116c54647426639c3eeaf9c0d104e83ab",
    "invoke-shell-launch.ps1": "6232fa0773706c6d0501437a8948b6c8f2a086b88cf62ded6c67bb776fb151e5",
    "rehash_contract.py": "39ab5a02914b6fa1ad9a7ed017d0f1966467ffb2c632ff69161113d4397e5a57",
    "rehash_memory_capture.py": "9a5bb971bad043eed012bcfd2f47248be21e4f01ccb5c12ea26af1f9a3fbda0a",
}


def main():
    parser = ArgumentParser()
    parser.add_argument("action", choices=("lifecycle", "fixture"))
    parser.add_argument("--contract", type=Path)
    parser.add_argument("--contract-sha256")
    args = parser.parse_args()
    runner, source = load_runner(OUTPUT, PINS)
    if args.action == "lifecycle":
        require(args.contract is None and args.contract_sha256 is None, "New qualification contract required")
        contract, digest = prepare_contract(runner, source, NEW_SCHEMA)
    else:
        require(args.contract is not None and args.contract_sha256 is not None, "Exact prepared contract required")
        contract, digest = args.contract, args.contract_sha256
    manifest, manifest_sha, work = prepare_request(runner, contract, digest, args.action)
    print(json.dumps(dict(status="PREPARED_NO_DISPATCH", contract=str(contract), contract_sha256=digest,
                          manifest=str(manifest), manifest_sha256=manifest_sha, work=str(work))))


if __name__ == "__main__":
    main()

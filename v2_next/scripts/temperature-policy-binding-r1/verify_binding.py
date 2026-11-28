"""Preserve the historical policy bytes and bind the current repository policy."""
import argparse
import hashlib
import json
from pathlib import Path


REPO = Path(__file__).resolve().parents[2]
DESKTOP = Path(r"C:\Users\user\Desktop\SmartFactory")
ORIGINAL = (
    DESKTOP
    / "U01_20261028_ed706747"
    / "8.3-required-output-state-r1"
    / "native-windows-preparation-r5"
    / "full-pins.json"
)
PAIR = DESKTOP / "IDXFULL_b5a26e1390b6/contract.json"
ORIGINAL_SHA = "157b2a5e77f7a039a28e0dbb7db93b85c98700843e3460b73364096197bb0ef6"
PAIR_SHA = "804c70abb41a5af3c75494374986a0f391e2dfcce63a06f670a2b293b38c141e"
HISTORICAL_POLICY_SHA = "3ef503f6fd1907c59a97ad238d0f8021f4584eeec43901a1fd7edc0f785d24e2"
ACTIVE_POLICY_SHA = "fadf9ed76e0d84c714d34df4b9d3afadee9f85a01d0e9e922a0971fdbbe4bae3"
SECTION = "## 검증 산출물 최종 보관\r\n".encode()
NEXT_SECTION = "## 운영본과 롤백 기준의 갱신\r\n".encode()
PIN_ROLES = ("source_pins", "dependency_pins", "input_pins", "evidence_pins", "qualification_raw_pins")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def checked_bytes(path, expected):
    raw = path.read_bytes()
    require(sha(raw) == expected, f"Unexpected bytes: {path}")
    return raw


def split_policy(current):
    require(sha(current) == ACTIVE_POLICY_SHA, "Active policy digest differs")
    require(current.count(SECTION) == current.count(NEXT_SECTION) == 1, "Policy headings are ambiguous")
    first = current.index(SECTION)
    last = current.index(NEXT_SECTION)
    require(first < last, "Policy section order differs")
    addition = current[first:last]
    historical = current[:first] + current[last:]
    require(sha(historical) == HISTORICAL_POLICY_SHA, "Historical policy cannot be reconstructed exactly")
    return historical, addition


def check_pins(original, candidate, historical, active):
    policy = REPO / "AGENTS.md"
    original_sources = original["current_source_pins"]
    require(len(original_sources) == 32 and original_sources["AGENTS.md"] == HISTORICAL_POLICY_SHA,
            "Unexpected original source closure")
    require(candidate["dependency_pins"][str(policy)] == HISTORICAL_POLICY_SHA,
            "Expected historical policy dependency missing")
    for relative, digest in original_sources.items():
        path = REPO / relative
        if path == policy:
            require(sha(historical) == digest, "Historical policy pin differs")
        else:
            checked_bytes(path, digest)

    counts = {}
    for role in PIN_ROLES:
        for name, digest in candidate[role].items():
            path = Path(name)
            if path == policy:
                require(role == "dependency_pins" and sha(historical) == digest,
                        "Policy pin occurs outside the expected historical dependency")
                require(sha(active) == ACTIVE_POLICY_SHA, "Active policy pin differs")
            else:
                checked_bytes(path, digest)
        counts[role] = len(candidate[role])
    return counts


def self_check(active, historical, addition):
    require(active != historical and sha(historical) == HISTORICAL_POLICY_SHA,
            "Positive policy reconstruction failed")
    # A policy with a changed archive rule, a missing rule or a change elsewhere
    # must fail. The archive heading alone never establishes compatibility.
    alternatives = (
        historical,
        active.replace(addition, addition.replace(b"SHA256", b"SHA512", 1), 1),
        active + b"\r\nunreviewed change\r\n",
    )
    require(all(candidate != active for candidate in alternatives), "Negative controls were not changed")
    for candidate in alternatives:
        try:
            split_policy(candidate)
        except ValueError:
            continue
        raise ValueError("Unexpected policy was accepted")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    # Open the prepared output only after the input closure has been checked.
    policy_path = REPO / "AGENTS.md"
    active = checked_bytes(policy_path, ACTIVE_POLICY_SHA)
    historical, addition = split_policy(active)
    self_check(active, historical, addition)
    original = json.loads(checked_bytes(ORIGINAL, ORIGINAL_SHA))
    candidate = json.loads(checked_bytes(PAIR, PAIR_SHA))
    counts = check_pins(original, candidate, historical, active)
    checked_bytes(policy_path, ACTIVE_POLICY_SHA)
    output = args.output.resolve()
    require(output.is_relative_to(REPO / "artifacts") and not output.exists(),
            "A fresh output under project artifacts is required")
    output.mkdir(parents=True)
    historical_copy = output / "AGENTS.historical.md"
    active_copy = output / "AGENTS.active.md"
    report = output / "binding-readback.json"
    historical_copy.write_bytes(historical)
    active_copy.write_bytes(active)
    checked_bytes(historical_copy, HISTORICAL_POLICY_SHA)
    checked_bytes(active_copy, ACTIVE_POLICY_SHA)
    payload = dict(
        status="POLICY_BYTES_IDENTIFIED_REQUIRES_NEW_RUN_CONTRACT",
        original_contract_sha256=ORIGINAL_SHA,
        pair_contract_sha256=PAIR_SHA,
        historical_policy_sha256=HISTORICAL_POLICY_SHA,
        active_policy_sha256=ACTIVE_POLICY_SHA,
        added_section_sha256=sha(addition),
        added_section_bytes=len(addition),
        original_source_pins=len(original["current_source_pins"]),
        pair_pin_counts=counts,
        negative_policy_cases_rejected=3,
        actual_model_run="NOT_STARTED",
    )
    report.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    require(json.loads(report.read_bytes()) == payload, "Written readback differs")
    print(json.dumps(dict(readback=str(report), sha256=sha(report.read_bytes()), **payload)))


if __name__ == "__main__":
    main()


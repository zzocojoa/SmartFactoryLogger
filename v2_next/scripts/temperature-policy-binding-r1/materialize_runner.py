"""Build a separate native runner with explicit original and active policy pins."""
from __future__ import annotations

import json
from pathlib import Path

from verify_binding import ACTIVE_POLICY_SHA, HISTORICAL_POLICY_SHA, PAIR, PAIR_SHA, REPO, checked_bytes, require, sha


BINDING_ROOT = REPO / "artifacts/temperature-policy-binding/20261122/binding-26be159d"
DRAFT = BINDING_ROOT / "reader-draft"
DRAFT_SHA = "ea28802a597352b6070cb0ad8f23035c8b6b6c8d937bb73b77253e3f5d1a5980"
BINDING_READBACK = BINDING_ROOT / "binding-readback.json"
BINDING_SHA = "93cd1871e102b5a5bce67a0d227e5245fc25bdddab4f4ccc5f5ddebce6e003fd"
BASE_CODE = REPO / "scripts/temperature-pair-verification/candidate_checkpoint_r1"
RUNNER = BASE_CODE.with_name("candidate_checkpoint_policy_r1")
BASE_LAUNCH = REPO / "scripts/temperature-shell-launch-r1/invoke-shell-launch.ps1"
BASE_LAUNCH_SHA = "1daff8d3080121e144a126f4c650cc9fd47f1da6003531a37b2469bd70484439"
BASE_SCHEMA = "sfl-experimental-checkpoint-full-v1"
SCHEMA = "sfl-experimental-checkpoint-policy-bound-v1"
ACTIVE = REPO / "AGENTS.md"
HISTORICAL = BINDING_ROOT / "AGENTS.historical.md"
BINDING = dict(active_path=str(ACTIVE), active_sha256=ACTIVE_POLICY_SHA,
               historical_path=str(HISTORICAL), historical_sha256=HISTORICAL_POLICY_SHA,
               evidence_path=str(BINDING_READBACK), evidence_sha256=BINDING_SHA)
COPY_FILES = ("run_rehash.py", "audit_rehash.py", "rehash_memory_capture.py")
NAMES = {
    "draft_policy_paths.py": "policy_paths.py",
    "draft_original_contract.py": "historical_contract.py",
    "draft_reference_profile.py": "reference_profile.py",
    "draft_capped_profile.py": "capped_profile.py",
    "draft_pair_contract.py": "rehash_contract.py",
}


def replace_one(text, target, replacement):
    require(text.count(target) == 1, f"Expected exactly one source location for {target!r}")
    return text.replace(target, replacement, 1)


def read_text(source, pin):
    return checked_bytes(source, pin).decode("utf-8").replace("\r\n", "\n")


def instruction_binding():
    return (
        "if($pins.policy_binding.active_path -cne $activePolicy -or "
        f"$pins.policy_binding.active_sha256 -cne '{ACTIVE_POLICY_SHA}' -or "
        "$pins.policy_binding.historical_path -cne $historicalPolicy -or "
        f"$pins.policy_binding.historical_sha256 -cne '{HISTORICAL_POLICY_SHA}' -or "
        f"$pins.policy_binding.evidence_path -cne '{BINDING_READBACK}' -or "
        f"$pins.policy_binding.evidence_sha256 -cne '{BINDING_SHA}'){{throw 'POLICY_BINDING_CHANGED'}}\n"
        "    $locks.Add([IO.File]::Open($activePolicy,'Open','Read','Read'))\n"
        "    $locks.Add([IO.File]::Open($historicalPolicy,'Open','Read','Read'))\n"
        f"    Assert-PairHash $activePolicy '{ACTIVE_POLICY_SHA}'\n"
        f"    Assert-PairHash $historicalPolicy '{HISTORICAL_POLICY_SHA}'\n"
        f"    Assert-PairHash '{BINDING_READBACK}' '{BINDING_SHA}'\n"
        "    "
    )


def native_wrapper(original):
    exact = ("    if((Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant() "
             "-cne $Expected){throw ('PAIR_PIN_CHANGED: '+$Path)}")
    policy_paths = (
        f"$activePolicy='{ACTIVE}'\n"
        f"$historicalPolicy='{HISTORICAL}'\n"
        "function Assert-PairHash([string]$Path,[string]$Expected){"
    )
    original = replace_one(original, "function Assert-PairHash([string]$Path,[string]$Expected){", policy_paths)
    block = (
        f"    if($Path -ieq $activePolicy -and $Expected -ceq '{HISTORICAL_POLICY_SHA}'){{\n"
        f"        Assert-PairHash $activePolicy '{ACTIVE_POLICY_SHA}'\n"
        "        Assert-PairHash $historicalPolicy $Expected\n"
        "        return\n"
        "    }\n"
    )
    original = replace_one(original, exact, block + exact)
    before = "$pinSets=@($old.files,$pins.source_pins,$pins.input_pins,$pins.evidence_pins,$pins.dependency_pins)"
    original = replace_one(original, before, instruction_binding() + before)
    return replace_one(original, BASE_SCHEMA, SCHEMA)


def main():
    require(not RUNNER.exists(), "A fresh runner directory is required")
    original = json.loads(checked_bytes(PAIR, PAIR_SHA))
    draft = json.loads(checked_bytes(DRAFT / "readback.json", DRAFT_SHA))
    checked_bytes(BINDING_READBACK, BINDING_SHA)
    checked_bytes(ACTIVE, ACTIVE_POLICY_SHA)
    checked_bytes(HISTORICAL, HISTORICAL_POLICY_SHA)
    require(draft["status"] == "ISOLATED_READERS_PASSED_NATIVE_ADMISSION_NOT_CHANGED"
            and draft["original_pair_sha256"] == PAIR_SHA,
            "Accepted isolated reader proof missing")
    content = {
        name: checked_bytes(BASE_CODE / name, original["source_pins"][str(BASE_CODE / name)])
        for name in COPY_FILES
    }
    for derived, emitted in NAMES.items():
        text = read_text(DRAFT / derived, draft["derived_sources"][derived])
        for source, destination in NAMES.items():
            text = text.replace(Path(source).stem, Path(destination).stem)
        content[emitted] = text.encode("utf-8")
    wrapper = BASE_CODE / "invoke-rehash.ps1"
    original_wrapper_pin = original["source_pins"][str(wrapper)]
    content[wrapper.name] = native_wrapper(read_text(wrapper, original_wrapper_pin)).encode("utf-8")
    launcher = read_text(BASE_LAUNCH, BASE_LAUNCH_SHA)
    launcher = replace_one(launcher, r"candidate_checkpoint_r1\invoke-rehash.ps1",
                           r"candidate_checkpoint_policy_r1\invoke-rehash.ps1")
    launcher = replace_one(launcher, original_wrapper_pin, sha(content[wrapper.name]))
    content["invoke-shell-launch.ps1"] = replace_one(launcher, BASE_SCHEMA, SCHEMA).encode("utf-8")

    main_file = "rehash_contract.py"
    text = content[main_file].decode("utf-8")
    text = replace_one(text, f"CODE = Path({str(BASE_CODE)!r})", "CODE = Path(__file__).resolve().parent")
    begin = text.index("SOURCES = ")
    end = text.index("\nSMALL =", begin)
    text = text[:begin] + f"SOURCES = {tuple(sorted(content))!r}\nPOLICY_BINDING = {BINDING!r}" + text[end:]
    text = replace_one(text, "    profile_plan, old, _ = p.check(PROFILE/'contract.json', PROFILE_SHA)",
                       "    require(typed_equal(plan['policy_binding'], POLICY_BINDING), 'Policy binding changed')\n"
                       "    profile_plan, old, _ = p.check(PROFILE/'contract.json', PROFILE_SHA)")
    content[main_file] = replace_one(text, BASE_SCHEMA, SCHEMA).encode("utf-8")

    for name, raw in content.items():
        if name.endswith(".py"):
            compile(raw, name, "exec")
    RUNNER.mkdir()
    for name, raw in content.items():
        path = RUNNER / name
        with path.open("xb") as stream:
            stream.write(raw)
        checked_bytes(path, sha(raw))
    print(json.dumps(dict(status="NEW_RUNNER_SOURCES_MATERIALIZED",
                          runner=str(RUNNER),
                          sources={name: sha(raw) for name, raw in content.items()},
                          runtime_started=False)))


if __name__ == "__main__":
    main()


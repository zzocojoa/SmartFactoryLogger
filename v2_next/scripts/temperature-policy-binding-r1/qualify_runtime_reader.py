"""Recheck the old JVM qualification with both policy versions pinned."""
from hashlib import sha256
import json
import sys

from materialize_runner import BASE_CODE, replace_one
from prepare_policy_run import OUTPUT as ORIGINAL_RUNNER, RUNNER
from verify_binding import checked_bytes, require


RUNTIME_SOURCE = BASE_CODE.parent / "runtime_probe.py"
RUNTIME_SHA = "ea91464d3ef10143f95cf21ad8d591c115eb70fc84dfeabfa49a10e2cf79a9e7"
OUTPUT = BASE_CODE.with_name("candidate_checkpoint_policy_r2")
SCHEMA_R1 = "sfl-experimental-checkpoint-policy-bound-v1"
SCHEMA_R2 = "sfl-experimental-checkpoint-policy-bound-v2"


def runtime_reader():
    raw = checked_bytes(RUNTIME_SOURCE, RUNTIME_SHA).decode()
    text = raw.replace("\r\n", "\n")
    text = replace_one(text, "import full_contract as c", "import historical_contract as c")
    replaced = "    c.load_native().check_pins(old)"
    require(text.count(replaced) == 2, "Original native pin checks differ")
    text = text.replace(replaced, "    c.check_native_pins(old)")
    return replace_one(text, "collector_sha256=c.sha(Path(__file__))",
                       "collector_sha256=c.sha(SOURCE_ROOT/'runtime_probe.py')")


def check_materialization():
    require(not OUTPUT.exists(), "A fresh runtime-reader revision is required")
    content = {name: checked_bytes(ORIGINAL_RUNNER / name, digest) for name, digest in RUNNER.items()}
    content["runtime_readback.py"] = runtime_reader().encode()
    name = "historical_contract.py"
    original = content[name].decode()
    updated = replace_one(original, "    import runtime_probe\n    return runtime_probe.validate_receipt(",
                          "    import runtime_readback\n    return runtime_readback.validate_receipt(")
    new_check = '''def check_native_pins(pins):
    for name, expected in pins['files'].items():
        path = Path(name)
        require(not path.is_symlink() and path.is_file() and sha(path) == expected,
                'Historical native input changed: '+name)
    for name, expected in pins['current_source_pins'].items():
        require(expected_source_sha(REPO/name, expected) == expected, 'Bound source changed: '+name)
    require(not (NATIVE/'tools/CommunityModules.jar').exists(), 'Unreviewed module override')
    require(not any(os.environ.get(name) for name in ('JAVA_TOOL_OPTIONS', '_JAVA_OPTIONS',
                'JDK_JAVA_OPTIONS', 'TLA_LIBRARY')), 'Unreviewed JVM/module override')


'''
    content[name] = replace_one(updated, "def load_native():", new_check + "def load_native():").encode()
    name = "rehash_contract.py"
    updated = replace_one(content[name].decode(), str(tuple(sorted(RUNNER))), str(tuple(sorted(content))))
    content[name] = replace_one(updated, SCHEMA_R1, SCHEMA_R2).encode()
    wrapper_name = "invoke-rehash.ps1"
    content[wrapper_name] = replace_one(content[wrapper_name].decode(), SCHEMA_R1, SCHEMA_R2).encode()
    launcher_name = "invoke-shell-launch.ps1"
    updated = replace_one(content[launcher_name].decode(), SCHEMA_R1, SCHEMA_R2)
    updated = replace_one(updated, r"candidate_checkpoint_policy_r1\invoke-rehash.ps1",
                          r"candidate_checkpoint_policy_r2\invoke-rehash.ps1")
    content[launcher_name] = replace_one(updated, RUNNER[wrapper_name],
                                         sha256(content[wrapper_name]).hexdigest()).encode()
    for name, raw in content.items():
        if name.endswith(".py"):
            compile(raw, name, "exec")
    OUTPUT.mkdir()
    for name, raw in content.items():
        with (OUTPUT / name).open("xb") as stream:
            stream.write(raw)
    return {name: sha256(raw).hexdigest() for name, raw in content.items()}


def main():
    digests = check_materialization()
    sys.path.insert(0, str(OUTPUT))
    import rehash_contract

    qualified = rehash_contract.c.check_runtime_qualification()
    print(json.dumps(dict(status="HISTORICAL_RUNTIME_EVIDENCE_RECHECKED",
                          path=str(OUTPUT), sources=digests, checked_files=len(qualified),
                          full_conditions_completed=0)))


if __name__ == "__main__":
    main()

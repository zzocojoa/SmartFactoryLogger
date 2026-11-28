"""Build a separate runner for qualification of the faster artifact lookup."""
from hashlib import sha256
import json
from pathlib import Path

from materialize_runner import replace_one
from prepare_policy_run import CURRENT_PINS, CURRENT_RUNNER
from verify_binding import checked_bytes, require


OUTPUT = CURRENT_RUNNER.with_name("candidate_checkpoint_policy_r3")
SOURCE = Path(__file__).with_name("artifact_inventory_scan.py")
OLD_SCHEMA = "sfl-experimental-checkpoint-policy-bound-v2"
NEW_SCHEMA = "sfl-experimental-checkpoint-policy-bound-v3"


def main():
    require(not OUTPUT.exists(), "A fresh runner directory is required")
    source = SOURCE.read_bytes()
    content = {name: checked_bytes(CURRENT_RUNNER / name, digest) for name, digest in CURRENT_PINS.items()}
    content[SOURCE.name] = source
    name = "rehash_memory_capture.py"
    capture = replace_one(content[name].decode("utf-8"), "import rehash_contract as k",
                          "from artifact_inventory_scan import use_candidate_inventory\nimport rehash_contract as k")
    capture = replace_one(capture, "        with MemoryCapture(native, work/name):",
                          "        with use_candidate_inventory(native), MemoryCapture(native, work/name):")
    content[name] = capture.encode("utf-8")
    name = "rehash_contract.py"
    contract = replace_one(content[name].decode("utf-8"), str(tuple(sorted(CURRENT_PINS))), str(tuple(sorted(content))))
    content[name] = replace_one(contract, OLD_SCHEMA, NEW_SCHEMA).encode("utf-8")
    wrapper = "invoke-rehash.ps1"
    launcher = "invoke-shell-launch.ps1"
    content[wrapper] = replace_one(content[wrapper].decode("utf-8"), OLD_SCHEMA, NEW_SCHEMA).encode("utf-8")
    launch_text = replace_one(content[launcher].decode("utf-8"), OLD_SCHEMA, NEW_SCHEMA)
    launch_text = replace_one(launch_text, CURRENT_RUNNER.name, OUTPUT.name)
    content[launcher] = replace_one(launch_text, CURRENT_PINS[wrapper],
                                   sha256(content[wrapper]).hexdigest()).encode("utf-8")
    for name, body in content.items():
        if name.endswith(".py"):
            compile(body, name, "exec")
    OUTPUT.mkdir()
    for name, body in content.items():
        with (OUTPUT / name).open("xb") as stream:
            stream.write(body)
    digests = {name: sha256(body).hexdigest() for name, body in content.items()}
    for name, digest in digests.items():
        checked_bytes(OUTPUT / name, digest)
    print(json.dumps(dict(status="SOURCES_READY_FOR_BOUNDED_QUALIFICATION", runner=str(OUTPUT),
                          sources=digests, native_run_started=False)))


if __name__ == "__main__":
    main()

"""Count staged TLC artifacts with fewer filesystem calls for sealed observations."""
import argparse
import json
from pathlib import Path
import time

from artifact_inventory_scan import artifact_inventory
from prepare_policy_run import load_runner


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--finished-work", type=Path, required=True)
    parser.add_argument("--repeats", type=int, choices=(1, 2, 3), default=1)
    args = parser.parse_args()
    root = args.finished_work.resolve(strict=True)
    k, _ = load_runner()
    if (root.parent != k.c.DESKTOP or not (root / "outer-owned-job-result.json").is_file()
            or not (root / "candidate-result.json").is_file()
            or k.c.read(root / "outer-owned-job-result.json")["job_after_cleanup"][1] != 0):
        raise ValueError("Present a finished and drained candidate work directory")
    k.p.active_checker_zero()
    original = k.c.load_native()
    timings = []
    for _ in range(args.repeats):
        start = time.perf_counter()
        before = original.artifact_size(root)
        old_seconds = time.perf_counter() - start
        start = time.perf_counter()
        after = artifact_inventory(root)
        new_seconds = time.perf_counter() - start
        if before != after["bytes"]:
            raise ValueError("Independent logical size counts differ")
        timings.append(dict(legacy_seconds=old_seconds, candidate_seconds=new_seconds, **after))
    print(json.dumps(dict(status="READ_ONLY_TERMINAL_INVENTORY_COMPARISON", work=str(root),
                          timings=timings, live_guard_qualification="NOT_EVALUATED")))


if __name__ == "__main__":
    main()

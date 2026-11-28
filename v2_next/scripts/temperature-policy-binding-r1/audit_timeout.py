"""Verify the time-limited 8.3 execution and its retained memory observations."""
import json
from pathlib import Path
import re
import shutil
import time

from prepare_policy_run import CURRENT_RUNNER, load_runner
from verify_binding import DESKTOP, REPO


CONTRACT = DESKTOP / "IDXFULL_4f34524d1a29/contract.json"
CONTRACT_SHA = "c411c139c3f79487e0d02558492d485d30c3735e691c56be5ba986509ebb7de3"
OUT = REPO / "artifacts/temperature-policy-binding/20261122/binding-26be159d/timeout-readback.json"
TIMEOUT = "TimeoutError('Native checker stage time budget exhausted')"


def main():
    started = time.monotonic()
    k, _ = load_runner()
    from audit_rehash import audit_requeries

    plan, _ = k.check(CONTRACT, CONTRACT_SHA)
    k.p.active_checker_zero()
    k.check_lifecycle(plan, CONTRACT_SHA)
    k.check_qualification_evidence(plan)
    work = Path(plan["works"]["pair"])
    stage = work / "DrainTerminates"
    paths = {
        "controller": work / "candidate-result.json",
        "owned_job": work / "outer-owned-job-result.json",
        "stage": stage / "execution-result.json",
        "child": stage / "owned-process.json",
        "held_memory": stage / "final-held-memory.json",
        "progress": stage / "stdout-stderr.log",
        "memory_ledger": stage / "memory-observation-ledger.jsonl",
        "before": work / "DrainTerminates-closure-before.json",
        "after": work / "DrainTerminates-closure-after.json",
    }
    require = k.require
    sha = k.sha
    pinned = {role: sha(path) for role, path in paths.items()}
    load = k.c.read
    controller, owned, execution, child, held = (
        load(paths[role]) for role in ("controller", "owned_job", "stage", "child", "held_memory")
    )
    require(controller["status"] == controller["model_result"] == "NOT_VERIFIED"
            and controller["contract_sha256"] == CONTRACT_SHA and controller["action"] == "pair"
            and controller["cases"] == [] and not (work / "CallerReturns").exists(),
            "Unexpected model or second stage result")
    require(controller["errors"] == [f'ValueError("Native execution NOT VERIFIED: {TIMEOUT}")']
            and execution["reason"] == TIMEOUT and execution["actual_java_exit"] == held["actual_exit"] == 1,
            "Unexpected termination reason or exit")
    require(owned["actual_exit_code"] == 1 and owned["job_after_cleanup"][1] == 0,
            "Outer controller left a running process")
    require(child["pid"] == held["pid"] and child["created_filetime"] == held["times"]["created"]
            and held["times"]["created"] < held["times"]["exited"] and held["available"] is True,
            "Held Java identity differs")
    require(pinned["progress"] == execution["log_sha256"], "Partial model log differs")
    raw = paths["progress"].read_text(encoding="utf-8")
    rows = re.findall(r"^Progress\(\d+\) at (.+?): ([\d,]+) states generated.*?, ([\d,]+) distinct states found.*?, ([\d,]+) states left on queue\.$",
                      raw, re.MULTILINE)
    require(rows and "Model checking completed" not in raw
            and "Checking temporal properties for the complete state space" not in raw,
            "Expected a partial, unfinished search")
    timestamp, *counts = rows[-1]
    counts = [int(value.replace(",", "")) for value in counts]
    require(counts[0] >= counts[1] > 0 and counts[2] > 0, "Partial search counts differ")
    closure = k.closure(plan, CONTRACT_SHA)["trees"]
    for role in ("before", "after"):
        value = load(paths[role])
        require(value["contract_sha256"] == CONTRACT_SHA and value["trees"] == closure,
                "Input closure differs during terminated execution")
    native = k.c.load_native()
    samples = execution["memory_samples"]
    memories = []
    for number in range(1, samples):
        observation = load(stage / f"owned-memory-{number}.json")
        require(observation["resource_sample_path"] == str(stage / "resource-samples" / f"{number-1}.json")
                and observation["created_filetime"] == child["created_filetime"] and observation["pid"] == child["pid"],
                "Partial memory capture associated with a different process or sample")
        memories.append(observation)
    retries = audit_requeries(stage, native, child, memories, held)
    peak = held["memory"]
    for key in ("peak_resident_bytes", "peak_commit_bytes"):
        require(peak[key] >= max(row[key] for row in memories), "Held peak regressed")
    require(all(sha(paths[role]) == digest for role, digest in pinned.items()), "Terminal evidence changed during readback")
    result = dict(
        status="TERMINATED_TIME_BUDGET_EVIDENCE_VERIFIED",
        work=str(work), contract_sha256=CONTRACT_SHA, reason=TIMEOUT, java_exit=1, controller_exit=1,
        owned_after_cleanup=0, java_pid=child["pid"], created_filetime=child["created_filetime"],
        exited_filetime=held["times"]["exited"], stage_elapsed_seconds=execution["elapsed_seconds"],
        last_progress_local=timestamp, counts=dict(zip(("generated", "distinct", "queued"), counts)),
        memory_ledger_rows=len(memories), memory_requery_count=retries, java_peak_memory=peak,
        disk_free_at_readback_bytes=shutil.disk_usage(work).free, disk_floor_bytes=k.POLICY["disk_floor_bytes"],
        caller_started=False, model_result="NOT_VERIFIED", full_conditions_completed=0, minimum_ram="NOT_VERIFIED",
        evidence_sha256={str(paths[role]): digest for role, digest in pinned.items()},
        checked_reader_path=str(CURRENT_RUNNER / "audit_rehash.py"), elapsed_seconds=time.monotonic()-started,
    )
    with OUT.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(json.dumps(dict(result=str(OUT), sha256=sha(OUT), counts=result["counts"],
                          memory_ledger_rows=len(memories), java_peak_memory=peak,
                          elapsed_seconds=result["elapsed_seconds"])))


if __name__ == "__main__":
    main()

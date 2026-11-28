# Checkpoint revision: independent native/Linux postcheck preparation

This separate consumer binds the21-class candidate. Prior R9 receipts and the
previous consumer remain unchanged. Preparation is not a full-model result.

- Contract: `C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/contract.json`
- Contract SHA256: `a49c816059457d5193a66bc56c74a08e5841db75a9b5364215ee2063eddf5f4f`
- Actual small fixture SHA256: `12ec7abcf6f51f4e4d076f3677e54b0a5ee07d4850cd08da1815136d87671b83`
- Regression and real Linux source/FD gates: **NOT_RUN** at preparation.

The consumer independently validates unchanged20 plus the qualified checkpoint
class, conditional reuse of historical non-checkpoint cases, native/formal/raw
qualification, the exact new contract and actual small-fixture admission. It
requires actual candidate ModelChecker/tableau/LiveWorker origins and original
TLC/TLCGlobals/GraphNode origins in completed model logs.

Run regressions serially after the current native Java ends. Do not run WSL,
Lean, TLC or another Java while that checker is active.

```powershell
& '<repo>/backend/.venv/Scripts/python.exe' -X utf8 -B -m unittest discover -s '<repo>/scripts/temperature-checkpoint-postcheck-r1' -p test_rehash_postcheck.py -v
```

Only after BOTH original shipped and fresh-singleton pair results have completed
and independent native readers have passed may the unchanged Linux gates run:

```text
python3 -B rehash_postcheck.py --run --contract <exact-contract> --contract-sha256 <above-SHA>
 --shipped-receipt <completed-shipped-readback> --shipped-sha256 <its-SHA>
 --pair-receipt <completed-pair-readback> --pair-sha256 <its-SHA> --output <fresh-result>
```

Keep the original4-stage/120-second Linux body,1800-second preflight/seal bounds,
model/CFG/properties and memory/disk protections. The new qualification does not
authorize checkpoint recovery, modified original inputs, minimum-RAM claims or
completion of U04/8.3. Current source/model/actual-commit binding remains required.

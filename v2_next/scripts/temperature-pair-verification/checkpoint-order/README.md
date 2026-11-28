# Pinned TLC checkpoint ordering backport

The pinned verifier resumes workers before the intern table and liveness graph
have completed `beginChkpt`. A resumed graph writer can publish its pointer and
only part of its node before the checkpoint records both positions.

`build_checkpoint.py` moves the existing resume block after those begin calls
and before commits. It accepts one exact original JAR/class, retains Java 8 class
version, constant pool, all other methods, the checkpoint Code length and branch
instruction bytes, and updates the affected line PCs and stack-map deltas.
It creates a separate, **unadopted** overlay and never modifies the original JAR.
The current upstream `ModelChecker.checkpoint` uses this begin-before-resume
order; this tool backports that order without replacing the rest of the verifier.

The ordering model is [VerifierCheckpointOrder](../../../tla/VerifierCheckpointOrder.tla).
The arithmetic model is [CheckpointBlockRotation](../../../lean/Model/CheckpointBlockRotation.lean).
The latter proves the adjacent-block offset permutation under its stated bounds;
it does not prove the parser or the JVM. The former assumes a successful initial
worker suspension barrier and finite IO, and does not prove filesystem durability,
exception handling, or original R9 failure attribution. Keep native regression,
existing verifier qualification and both full native conditions.

## Build and Python guards

Use absolute paths for the pinned JAR and a fresh output directory. The Python
tests require the real pinned JAR; they do not skip when it is unavailable.

```powershell
& '<repo>\backend\.venv\Scripts\python.exe' -X utf8 -B '<repo>\scripts\temperature-pair-verification\checkpoint-order\test_build_checkpoint.py' --jar '<pinned-tla2tools.jar>' --output '<fresh-test-folder>'
& '<repo>\backend\.venv\Scripts\python.exe' -X utf8 -B '<repo>\scripts\temperature-pair-verification\checkpoint-order\build_checkpoint.py' --jar '<pinned-tla2tools.jar>' --output '<fresh-overlay-folder>'
```

The first command already creates a candidate under its output. Do not overwrite
that candidate with the second command. A wrong JAR, changed/already-patched class,
unexpected structure, or existing output is rejected. Confirm the produced class
hash against `candidate.json`, compare the original JAR again, and keep all other
selected verifier classes unchanged when composing a later overlay.

## Native reproducer

`CheckpointOrderProbe.java` calls the actual pinned `ModelChecker.checkpoint`.
Only queue/trace/FP metadata are test stubs. A latch splits the primitive write
sequence of a graph node after its first integer. Before the ordering test, the
complete split sequence must produce exactly the bytes of the original
`GraphNode.write`. Stub constructors are bypassed to avoid opening RMI or trace
workers; the use of `Unsafe` is confined to this diagnostic and emits compiler
warnings. The test writes only to its fresh fixture directory.

Compile with the pinned JDK and JAR into a fresh class directory, then run:

```text
java -Xverify:all -Xmx128m -cp <probe-classes>;<candidate-overlay>;<original-jar> tlc2.tool.liveness.CheckpointOrderProbe <fresh-result-folder> live
```

`live` and `no-live` exercise the two actual bytecode branches. Exit41 means the
test detected a partial checkpoint; it is never a model PASS. Exit0 means this
small fixture completed without that violation. Validate the recorded class
origin so the stock class cannot be confused with the candidate. A deliberately
stale stack-map copy must fail JVM verification before a result can be accepted.

## Real engine integration diagnostic

`PeriodicCheckpointProbe.java` runs the unchanged original small TLC model. A
daemon requests checkpoints for at most30 seconds at5ms intervals by calling
`forceChkpt()` and `notifyAll()` while holding the checker's monitor. It never
calls `checkpoint` or changes the queue itself; the existing coordinator does
the real work. Requests can coalesce and are not completed-checkpoint counts.
This is a diagnostic entry point, never the full-search entry point.

Compile it with the pinned JDK/JAR and run `PeriodicCheckpointProbe` in place of
`tlc2.TLC`, retaining the model arguments. Use fresh directories, the reviewed
owned-process wrapper and resource limits recorded in the report. Require the
actual `ModelChecker` origin at the candidate and `TLCGlobals`/`GraphNode` at the
original JAR. Require complete BFS/final temporal checks, actual checkpoint
START/END, a nonempty committed graph prefix and independent framing of that
prefix and the final graph. Java exit0 alone is insufficient: the stock engine
can finish successfully while retaining an inconsistent checkpoint.

The immutable actual command, wrapper and raw files are under
`C:/Users/user/Desktop/SmartFactory/CHKPT_20261121_70b7c2a1/periodic-r3`.
Its plan and wrapper are in the parent folder. Do not rerun them into completed
folders. The report links the independent readback, initial preparation failures
and exact limits. Old20 plus this class is a new21-class composition; old20's
receipts must remain unchanged and cannot stand in for full21 qualification.

## Formal checks and evidence

Prepare tools and run the named matrix/proofs/mutations using the installed
`formal-verify` skill. Java, TLC, Lean and WSL checks share resources and run
serially under the project's guards. The general proof emits124 byte PCs,
16 line PCs and3 branch/frame/region rows for comparison with actual candidate
bytes. A proof result alone is insufficient without that differential check.

The single record of actual runs, initial failures, hashes, source correspondence
and unfinished adoption/full-model work is
[the verification report](../../../docs/04-report/verification-index-gates-20261118.report.md).
Old graph files and failure evidence remain unchanged; the backport cannot repair
already inconsistent graphs. It does not establish minimum RAM or complete U04/8.3.

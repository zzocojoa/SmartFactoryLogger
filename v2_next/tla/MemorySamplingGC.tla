------------------------ MODULE MemorySamplingGC ------------------------
EXTENDS Naturals, Sequences

(* One serialized, process-local sampler; no mutex, queue, competing sampler,
   foreign GC writer, or condition-variable wait exists in this target.

   Source correspondence (read in full; frozen caller SHA256 below):
   scripts/temperature-pair-verification/candidate_checkpoint_r1/
     rehash_memory_capture.py:18-45 (_timed_memory_read), 60-86 (callbacks/call)
     SHA256 7a59b314014858c90cb9f628c5b8e8fd444507f69803f215b304b70a9e3f2d32
   C:/Users/user/Desktop/SmartFactory/IDXGATE_20261118_3f7a80c2/r2/
     consistent_memory.py:44-154 (qualified reader, unchanged)
     SHA256 692d0fbadade99b3c287793a66d6f761485b5218f430e1a55659a3d22e73043e
   scripts/temperature-pair-verification/candidate_checkpoint_r1/
     test_rehash.py:337-477 (native GC regression/fault-test context).

   The single pc follows the nested call stack: capture ownership, disable,
   reader setup, timed callbacks, reader finally snapshot, inner restoration,
   persistence, outer finally fallback restoration, return/raise. A read error
   still executes identity-after and a clock check. Every reader-body error
   executes its error-handler clock and then reader finally. Setup allocation
   failure precedes the reader try; snapshot-copy failure precedes persist.
   No failure is swallowed by the caller, including first restore failure when
   outer finally later repairs the GC state. The enable log observes ownership
   immediately before each actual primitive call; it does not control actions.

   Assumptions/bounds: InitialEnabled is the caller's prior GC state; gc.disable
   and gc.isenabled complete normally. One callback invocation is one finite
   step. Record persistence does not reconfigure GC. Normal gc.enable completes;
   RestoreMode=first/always are injected pre-state-change primitive faults, not
   assertions about CPython/Windows internals. At most two restore calls exist.
   First means the first actual enable call fails, including when the only call
   is outer cleanup after setup/snapshot failure; always means every call fails.
   An outer-only failure has no further retry and may leave GC disabled, but
   must never return success. An inner first failure has an outer cleanup retry.
   Weak fairness of Next means the sole finite call stack keeps executing.

   ReadLimit=1,2,3 covers the qualified maximum of three actual reads; accepted,
   retryable-small-skew, and rejected classifications abstract unchanged raw,
   cap, identity, 4KiB skew and 50ms/5ms arithmetic. Each tick may fail; its numeric
   value and the fixed high-resolution clock binding are native-test concerns.
   The retry loop bounds and callback order are retained. Faults permits finite
   setup/read/identity/classifier/clock/sleep/snapshot/persistence failures.
   Callback internals, allocation sizes, error text/precedence, repeated async
   interruption, hanging OS callbacks, automatic collection timing, memory
   ordering, RSS, the Windows scheduler and production-app state are omitted.
   No arithmetic was changed and this boolean ownership target adds no Lean
   target. A pass is neither the TemperatureOutputHandover full run nor minimum
   RAM, full U04 or whole 8.3 verification. The old 94ms cause is UNCONFIRMED.
*)

CONSTANTS InitialEnabled, ReadLimit, Faults, RestoreMode

AllowedFaults == {"setup", "read", "identity-before", "identity-after",
                  "classify", "clock", "sleep", "snapshot", "persist"}
RecordedFaults == AllowedFaults \cup {"reject", "read-limit", "restore"}
Verdicts == {"unseen", "selected", "retry", "reject"}
CallbackPCs == {"clock-start", "identity-before", "clock-before-read", "read",
               "identity-after", "clock-after-read", "classify",
               "clock-after-classify", "retry-sleep", "clock-after-sleep",
               "error-clock"}
PCs == CallbackPCs \cup {"disable", "setup", "decision", "snapshot",
                        "inner-restore", "persist", "outer-restore",
                        "complete", "done"}

ASSUME /\ InitialEnabled \in BOOLEAN
       /\ ReadLimit \in 1..3
       /\ Faults \subseteq AllowedFaults
       /\ RestoreMode \in {"none", "first", "always"}

VARIABLE c
vars == <<c>>

Init == c = [pc |-> "disable", gc |-> InitialEnabled,
             pending |-> InitialEnabled, enables |-> <<>>, attempt |-> 1,
             verdict |-> "unseen", faults |-> {}, selected |-> FALSE,
             persistCalls |-> 0, persisted |-> FALSE, outerDone |-> FALSE,
             innerTried |-> FALSE, returned |-> FALSE]

Go(from, to) == /\ c.pc = from
                /\ c' = [c EXCEPT !.pc = to]

Fault(from, kind, to) ==
    /\ c.pc = from /\ kind \in Faults
    /\ c' = [c EXCEPT !.faults = @ \cup {kind}, !.pc = to]

Tick(from, to) == Go(from, to) \/ Fault(from, "clock", "error-clock")

Disable ==
    /\ c.pc = "disable"
    /\ c' = [c EXCEPT !.gc = IF c.pending THEN FALSE ELSE c.gc, !.pc = "setup"]

Setup == Go("setup", "clock-start") \/ Fault("setup", "setup", "outer-restore")
IdentityBefore == Go("identity-before", "clock-before-read")
                  \/ Fault("identity-before", "identity-before", "error-clock")
Read == Go("read", "identity-after") \/ Fault("read", "read", "identity-after")
IdentityAfter == Go("identity-after", "clock-after-read")
                 \/ Fault("identity-after", "identity-after", "clock-after-read")
AfterRead == Tick("clock-after-read",
                 IF c.faults \cap {"read", "identity-after"} # {}
                 THEN "error-clock" ELSE "classify")

Classify ==
    \/ /\ c.pc = "classify"
       /\ \E value \in Verdicts \ {"unseen"}:
           c' = [c EXCEPT !.verdict = value, !.pc = "clock-after-classify"]
    \/ Fault("classify", "classify", "error-clock")

Decision ==
    /\ c.pc = "decision"
    /\ CASE c.verdict = "selected" ->
                c' = [c EXCEPT !.selected = TRUE, !.pc = "snapshot"]
         [] c.verdict = "retry" /\ c.attempt < ReadLimit ->
                c' = [c EXCEPT !.pc = "retry-sleep"]
         [] OTHER -> c' = [c EXCEPT
              !.faults = @ \cup {IF c.verdict = "retry" THEN "read-limit" ELSE "reject"},
              !.pc = "error-clock"]

RetrySleep ==
    \/ /\ c.pc = "retry-sleep"
       /\ c' = [c EXCEPT !.attempt = @ + 1, !.pc = "clock-after-sleep"]
    \/ Fault("retry-sleep", "sleep", "error-clock")

(* The error-handler tick may itself fail, but it retains an existing error
   and proceeds into finally in either case. No GC state changes there. *)
ErrorClock == Go("error-clock", "snapshot")
Snapshot == Go("snapshot", "inner-restore")
            \/ Fault("snapshot", "snapshot", "outer-restore")

InnerRestoreNeeded == c.pending
OuterRestoreNeeded == c.pending
EnableFails == RestoreMode = "always"
               \/ (RestoreMode = "first" /\ Len(c.enables) = 0)

InnerRestore ==
    /\ c.pc = "inner-restore"
    /\ IF InnerRestoreNeeded
       THEN IF EnableFails
            THEN c' = [c EXCEPT !.enables = Append(@, c.pending),
                       !.innerTried = TRUE, !.faults = @ \cup {"restore"},
                       !.pc = "outer-restore"]
            ELSE c' = [c EXCEPT !.enables = Append(@, c.pending),
                       !.innerTried = TRUE, !.gc = TRUE, !.pending = FALSE,
                       !.pc = "persist"]
       ELSE c' = [c EXCEPT !.pc = "persist"]

Persist ==
    /\ c.pc = "persist"
    /\ \/ c' = [c EXCEPT !.persistCalls = @ + 1, !.persisted = TRUE,
                 !.pc = "outer-restore"]
       \/ /\ "persist" \in Faults
          /\ c' = [c EXCEPT !.persistCalls = @ + 1,
                   !.faults = @ \cup {"persist"}, !.pc = "outer-restore"]

OuterRestore ==
    /\ c.pc = "outer-restore"
    /\ IF OuterRestoreNeeded
       THEN IF EnableFails
            THEN c' = [c EXCEPT !.enables = Append(@, c.pending),
                       !.faults = @ \cup {"restore"},
                       !.outerDone = TRUE, !.pc = "complete"]
            ELSE c' = [c EXCEPT !.enables = Append(@, c.pending),
                       !.gc = TRUE, !.pending = FALSE,
                       !.outerDone = TRUE, !.pc = "complete"]
       ELSE c' = [c EXCEPT !.outerDone = TRUE, !.pc = "complete"]

Finish == /\ c.pc = "complete"
          /\ c' = [c EXCEPT !.returned = (c.faults = {}), !.pc = "done"]

Next == \/ Disable \/ Setup
        \/ Tick("clock-start", "identity-before") \/ IdentityBefore
        \/ Tick("clock-before-read", "read") \/ Read \/ IdentityAfter \/ AfterRead
        \/ Classify \/ Tick("clock-after-classify", "decision") \/ Decision
        \/ RetrySleep \/ Tick("clock-after-sleep", "identity-before")
        \/ ErrorClock \/ Snapshot \/ InnerRestore \/ Persist \/ OuterRestore \/ Finish
        \/ /\ c.pc = "done" /\ UNCHANGED vars

Spec == Init /\ [][Next]_vars /\ WF_vars(Next)

TypeOK == /\ c \in [pc : PCs, gc : BOOLEAN, pending : BOOLEAN,
                       enables : Seq(BOOLEAN), attempt : 1..ReadLimit,
                       verdict : Verdicts, faults : SUBSET RecordedFaults,
                       selected : BOOLEAN, persistCalls : 0..1,
                       persisted : BOOLEAN, outerDone : BOOLEAN,
                       innerTried : BOOLEAN, returned : BOOLEAN]
          /\ Len(c.enables) <= 2
AcquisitionGCOff == c.pc \in CallbackPCs => ~c.gc
DisabledPriorPreserved == ~InitialEnabled => ~c.gc
PersistenceAfterRestore == c.pc = "persist" =>
                          (c.gc = InitialEnabled /\ ~c.pending)
OwnedRestoration == \A i \in DOMAIN c.enables: c.enables[i] /\ InitialEnabled
CleanupOnExit == (c.pc = "done" /\ (RestoreMode = "none"
                 \/ (RestoreMode = "first" /\ c.innerTried))) =>
                 (c.gc = InitialEnabled /\ ~c.pending)
NoSuccessAfterError == c.returned => c.faults = {}
ReturnAfterSave == c.returned => c.selected /\ c.persisted /\ c.outerDone
Progress == <> (c.pc = "done")

SuccessfulEnabled == c.pc = "done" /\ InitialEnabled /\ c.returned /\ c.gc
SuccessfulDisabled == c.pc = "done" /\ ~InitialEnabled /\ c.returned
                      /\ ~c.gc /\ c.enables = <<>>
ThirdRead == c.pc = "read" /\ c.attempt = 3
RestoredForPersistence == c.pc = "persist" /\ c.selected
                         /\ InitialEnabled /\ c.gc /\ ~c.pending
EarlySetupRepaired == c.pc = "done" /\ "setup" \in c.faults
                     /\ c.gc = InitialEnabled /\ c.persistCalls = 0 /\ ~c.returned
SnapshotFailureRepaired == c.pc = "done" /\ "snapshot" \in c.faults
                          /\ c.gc = InitialEnabled /\ c.persistCalls = 0 /\ ~c.returned
FaultSaved(kind) == c.pc = "done" /\ kind \in c.faults /\ c.persisted /\ ~c.returned
ReadFailureSaved == FaultSaved("read")
IdentityBeforeFailureSaved == FaultSaved("identity-before")
IdentityAfterFailureSaved == FaultSaved("identity-after")
ClassifyFailureSaved == FaultSaved("classify")
ClockFailureSaved == FaultSaved("clock")
SleepFailureSaved == FaultSaved("sleep")
PersistenceFailureRejected == c.pc = "done" /\ c.selected
                              /\ "persist" \in c.faults /\ ~c.returned
FirstRestoreFailed == c.pc = "outer-restore" /\ "restore" \in c.faults
                      /\ c.selected /\ Len(c.enables) = 1
                      /\ c.pending /\ ~c.gc /\ c.persistCalls = 0
FirstRestoreRetried == c.pc = "done" /\ "restore" \in c.faults
                      /\ c.selected /\ Len(c.enables) = 2 /\ ~c.pending /\ c.gc
                      /\ c.persistCalls = 0 /\ ~c.returned
PermanentRestoreRejected == c.pc = "done" /\ "restore" \in c.faults
                           /\ c.selected /\ Len(c.enables) = 2
                           /\ c.pending /\ ~c.gc /\ ~c.returned
OuterOnlyRestoreRejected == c.pc = "done" /\ RestoreMode = "first"
                           /\ ~c.innerTried /\ "restore" \in c.faults
                           /\ Len(c.enables) = 1 /\ c.pending /\ ~c.gc /\ ~c.returned
=============================================================================

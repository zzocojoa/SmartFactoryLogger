----------------------- MODULE InitialFactBudgetRetry -----------------------
EXTENDS Naturals, TLC

(* Callback-bound initialization of an existing, nonempty, current-schema CSV.
   Source: backend/FacilityData/spot_observation_fact.py
   __post_init__/ensure_initialized 317-353; identity/reader 1072-1096;
   _load_manifest_state_from_output 1098-1146; digest 1192-1215;
   reset 1238-1254. Original full-file review: cd1120a6 parent/source evidence.
   This models an entered attempt after clearing initial_read_pending, not the
   deferred factory/binding lifecycle (see QueueFactInitialization).

   One caller; no concurrent initializers. Retry is an explicit caller action,
   never assumed fair. Internal steps are weakly fair: enabled work eventually
   runs. OS operations terminate; this is not an I/O timeout guarantee.
   RetryLimit bounds additional attempts; Denials counts actual budget refusals.
   Runtime hash grants now use positive remaining space; zero-space or an exact
   external callback can still refuse. Grant sizing belongs to FactDigestScratch
   and QueueFactInitialization, not this error-classification abstraction.
   Identity: 1 original, 2 replacement, 3 deleted; 0 no remembered identity.
   Metadata tuple comparison, regular-file check, parser and hash correctness
   are abstracted as trusted operations; metadata-preserving edits are excluded.
   External replacement/deletion is possible during a denied hash or between
   attempts. There is no post-read identity check after a yielded exception:
   a closed denial stays retryable and the next entry checks remembered identity.
   Stable successful reads are assumed; other during-success identity races,
   initial missing/empty files, schema archival and arbitrary OSError positions
   are excluded. Malformed means current-schema CSV with invalid content.
   CloseFault 1/2 means first hash/CSV close is uncertain; this overrides the
   original exception. An uncertain handle is NOT claimed closed or leak-free.
   remembered retains the first-attempt identity as a ghost after ready; actual
   code clears identity_known then, and this model does not restart ready writers.
   hashOK/parseOK are finite completion flags, not cryptographic/CSV proofs.
   writerWrites counts only initialization writes, not external file changes.
   Excludes queue constructor callback binding, queue pressure,
   post-append denial, byte accounting, unbounded retries and whole application.
*)
CONSTANTS RetryLimit, Denials, Change, CloseFault, Malformed
ASSUME /\ RetryLimit \in 0..3 /\ Denials \in 0..4
       /\ Change \in 0..2 /\ CloseFault \in 0..2 /\ Malformed \in BOOLEAN

VARIABLE r
vars == <<r>>
PCs == {"preflight", "openHash", "hash", "closeHash", "openCSV",
        "parse", "closeCSV", "classify", "returned"}
Unsafe == {"identity", "close", "malformed"}
Init == r = [pc |-> "preflight", attempt |-> 1, current |-> 1,
             remembered |-> 0, changed |-> FALSE, owner |-> "closed",
             cause |-> "none", result |-> "none", hashOK |-> FALSE,
             parseOK |-> FALSE, writerWrites |-> 0]

Preflight == /\ r.pc = "preflight"
             /\ IF r.remembered # 0 /\ r.current # r.remembered
                THEN r' = [r EXCEPT !.cause = "identity", !.pc = "classify"]
                ELSE r' = [r EXCEPT !.remembered = r.current, !.pc = "openHash"]
OpenHash == /\ r.pc = "openHash"
            /\ r' = [r EXCEPT !.owner = "hash", !.pc = "hash"]
Hash == /\ r.pc = "hash"
        /\ r' = [r EXCEPT !.cause = IF r.attempt <= Denials THEN "budget" ELSE "none",
                         !.hashOK = r.attempt > Denials, !.pc = "closeHash"]
CloseHash == /\ r.pc = "closeHash"
             /\ IF CloseFault = 1 /\ r.attempt = 1
                THEN r' = [r EXCEPT !.owner = "uncertain", !.cause = "close", !.pc = "classify"]
                ELSE r' = [r EXCEPT !.owner = "closed",
                    !.pc = IF r.cause = "budget" THEN "classify" ELSE "openCSV"]
OpenCSV == /\ r.pc = "openCSV"
           /\ r' = [r EXCEPT !.owner = "csv", !.pc = "parse"]
Parse == /\ r.pc = "parse"
         /\ r' = [r EXCEPT !.cause = IF Malformed THEN "malformed" ELSE "none",
                          !.parseOK = ~Malformed, !.pc = "closeCSV"]
CloseCSV == /\ r.pc = "closeCSV"
            /\ IF CloseFault = 2 /\ r.attempt = 1
               THEN r' = [r EXCEPT !.owner = "uncertain", !.cause = "close", !.pc = "classify"]
               ELSE r' = [r EXCEPT !.owner = "closed", !.pc = "classify"]
Classify == /\ r.pc = "classify"
            /\ r' = [r EXCEPT !.result = CASE r.cause = "budget" -> "retryable"
                                           [] r.cause = "none" -> "ready"
                                           [] OTHER -> "manual",
                              !.pc = "returned"]
Retry == /\ r.pc = "returned" /\ r.result = "retryable"
         /\ r.attempt <= RetryLimit
         /\ r' = [r EXCEPT !.attempt = @ + 1, !.pc = "preflight",
                           !.cause = "none", !.result = "none",
                           !.hashOK = FALSE, !.parseOK = FALSE]
ExternalChange == /\ Change # 0 /\ ~r.changed
                  /\ ((r.pc = "returned" /\ r.result = "retryable")
                      \/ (r.pc = "closeHash" /\ r.cause = "budget"))
                  /\ r' = [r EXCEPT !.current = IF Change = 1 THEN 2 ELSE 3,
                                    !.changed = TRUE]
Internal == Preflight \/ OpenHash \/ Hash \/ CloseHash \/ OpenCSV \/ Parse \/ CloseCSV \/ Classify
Terminal == /\ r.pc = "returned" /\ UNCHANGED vars
Next == Internal \/ Retry \/ ExternalChange \/ Terminal
Spec == Init /\ [][Next]_vars /\ WF_vars(Internal)

TypeOK == /\ r.pc \in PCs /\ r.attempt \in 1..(RetryLimit + 1)
          /\ r.current \in 1..3 /\ r.remembered \in 0..3
          /\ r.changed \in BOOLEAN /\ r.owner \in {"closed", "hash", "csv", "uncertain"}
          /\ r.cause \in {"none", "budget"} \cup Unsafe
          /\ r.result \in {"none", "retryable", "manual", "ready"}
          /\ r.hashOK \in BOOLEAN /\ r.parseOK \in BOOLEAN /\ r.writerWrites \in Nat
BudgetIsRetryable == (r.pc = "returned" /\ r.cause = "budget") => r.result = "retryable"
UnsafeIsManual == (r.pc = "returned" /\ r.cause \in Unsafe) => r.result = "manual"
ReaderSettled == (r.pc = "returned" /\ r.result \in {"ready", "retryable"}) => r.owner = "closed"
OriginalRemembered == r.remembered \in {0, 1}
ReadySafe == (r.pc = "returned" /\ r.result = "ready") =>
             (r.current = 1 /\ r.hashOK /\ r.parseOK /\ r.owner = "closed")
HistoryUntouched == r.writerWrites = 0
AttemptReturns == (r.pc # "returned") ~> (r.pc = "returned")
EligibleAttempt == r.pc = "preflight" /\ r.current = 1 /\ r.attempt > Denials
                   /\ (CloseFault = 0 \/ r.attempt > 1) /\ ~Malformed
ConditionalRecovery == EligibleAttempt ~> (r.pc = "returned" /\ r.result = "ready")

Recovered == r.result = "ready" /\ r.attempt > 1
RepeatedDenial == r.result = "retryable" /\ r.attempt = 3
ChangedDenied == r.result = "retryable" /\ r.changed
ChangedHeld == r.result = "manual" /\ r.cause = "identity"
CloseHeld == r.result = "manual" /\ r.owner = "uncertain"
MalformedHeld == r.result = "manual" /\ r.cause = "malformed"
ReadyFirst == r.result = "ready" /\ r.attempt = 1
=============================================================================

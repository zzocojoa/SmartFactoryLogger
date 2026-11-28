-------------------------- MODULE CsvFinalFlushRetry --------------------------
EXTENDS Integers

\* One final batch on one CSV writer. Candidate SHA256:
\* 17bf30c5a8c8313bc1e44490dcc293a66de3e2f19067f44f3bd463d3cd0a5949.
\* repository-candidate.py:4476-4505 guards one attempt on the same open
\* descriptor and flushes buffered data before readback. :4176-4204 and
\* :4226-4287 check identity, immutable receipt, byte interval and digest.
\* :4291-4317 marks row I/O failures; :4339-4402 reports retained evidence.
\* The batch callers at :5746-5765 keep failed shutdown sticky, even if saved.
\* One admitted failure row represents the first unsettled append. Rows before
\* it are an already verified prefix; later rows and evidence publication are
\* abstracted as a single successful suffix step after the representative row.
\* The model assumes independently reliable equality of byte intervals and
\* receipt fields (rather than modelling SHA256), a pinned descriptor, no
\* competing appender, and terminating system calls. Replacement and changed
\* content are sampled fault inputs. There is no condition wait or new worker.

CONSTANTS Cases, PrefixRows, SuffixRows
ASSUME /\ Cases \subseteq 0..17 /\ Cases # {}
       /\ PrefixRows \in Nat /\ SuffixRows \in Nat

\* 0 clean, 1 missing, 2 exact, 3 partial, 4 wrong digest, 5 replaced path,
\* 6 persistent I/O error, 7 initial uncertainty, 8 uncounted error,
\* 9 no extent, 10 preflight flush fails, 11 closed descriptor,
\* 12 receipt fields changed, 13 previously completed row missing,
\* 14 path changed after preflight, 15 manual recovery already set,
\* 16 wrong row failure reason, 17 wrong descriptor identity.
VARIABLES mode, pc, stream, outcome
vars == <<mode, pc, stream, outcome>>

Recoverable == mode \in {1, 2}
BadFirstError == mode \in {7, 8, 15, 16}
OwnerPinned == mode \notin {5, 9, 11, 17}
RetryEligible == ~BadFirstError /\ OwnerPinned
InitialShape == CASE mode \in {0, 2} -> "exact"
                  [] mode = 3 -> "partial"
                  [] mode = 4 -> "changed"
                  [] OTHER -> "missing"
InitiallyComplete == mode \in {0, 2, 4}
StableReadback == mode \notin {12, 14}
ExactReadback == StableReadback /\ stream.shape = "exact"
AbsentReadback == StableReadback /\ stream.shape = "missing" /\ mode # 13
Finished == pc = "done"

Init == /\ mode \in Cases /\ pc = "initial"
        /\ stream = [prefix |-> PrefixRows, suffix |-> 0, shape |-> "missing",
                     copies |-> 0, handle |-> "original"]
        /\ outcome = [failed |-> FALSE, retries |-> 0, evidence |-> "none",
                      manual |-> FALSE, verdict |-> "pending"]

FirstAttempt ==
    /\ pc = "initial"
    /\ stream' = [stream EXCEPT !.shape = InitialShape,
                                 !.copies = IF InitiallyComplete THEN 1 ELSE 0]
    /\ outcome' = [outcome EXCEPT !.failed = mode # 0, !.manual = mode \in {7, 15}]
    /\ pc' = IF mode = 0 THEN "publish" ELSE "inspect"
    /\ UNCHANGED mode

Inspect == /\ pc = "inspect"
           /\ pc' = IF RetryEligible THEN "preflight" ELSE "seal"
           /\ UNCHANGED <<mode, stream, outcome>>

Preflight == /\ pc = "preflight"
             /\ pc' = IF mode = 10 THEN "seal" ELSE "readback"
             /\ outcome' = IF mode = 10 THEN outcome ELSE [outcome EXCEPT !.retries = @ + 1]
             /\ UNCHANGED <<mode, stream>>

ReadExact == /\ pc = "readback" /\ ExactReadback
             /\ pc' = "publish"
             /\ UNCHANGED <<mode, stream, outcome>>

ReadAbsent == /\ pc = "readback" /\ AbsentReadback
              /\ pc' = "append"
              /\ UNCHANGED <<mode, stream, outcome>>

ReadUncertain == /\ pc = "readback" /\ ~(ExactReadback \/ AbsentReadback)
                 /\ pc' = "seal"
                 /\ outcome' = [outcome EXCEPT !.manual = TRUE]
                 /\ UNCHANGED <<mode, stream>>

AppendMissing == /\ pc = "append"
                 /\ IF mode = 6
                    THEN /\ pc' = "seal" /\ UNCHANGED stream
                    ELSE /\ pc' = "publish"
                         /\ stream' = [stream EXCEPT !.shape = "exact", !.copies = @ + 1]
                 /\ UNCHANGED <<mode, outcome>>

Publish == /\ pc = "publish" /\ pc' = "seal"
           /\ stream' = [stream EXCEPT !.suffix = SuffixRows]
           /\ outcome' = [outcome EXCEPT !.evidence = "original receipt"]
           /\ UNCHANGED mode

Seal == /\ pc = "seal" /\ pc' = "done"
        /\ outcome' = [outcome EXCEPT !.verdict = IF outcome.failed THEN "failed" ELSE "clean"]
        /\ UNCHANGED <<mode, stream>>

Next == FirstAttempt \/ Inspect \/ Preflight \/ ReadExact \/ ReadAbsent \/ ReadUncertain
        \/ AppendMissing \/ Publish \/ Seal \/ (Finished /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)

TypeOK == /\ mode \in Cases
          /\ pc \in {"initial", "inspect", "preflight", "readback", "append", "publish", "seal", "done"}
          /\ stream \in [prefix: Nat, suffix: Nat, shape: {"missing", "exact", "partial", "changed"},
                         copies: Nat, handle: {"original", "replacement"}]
          /\ outcome \in [failed: BOOLEAN, retries: Nat, evidence: {"none", "original receipt", "altered"},
                          manual: BOOLEAN, verdict: {"pending", "clean", "failed"}]

OneGuardedRetry == /\ outcome.retries <= 1
                   /\ outcome.retries > 0 => (RetryEligible /\ mode # 10 /\ outcome.failed)

NoDuplicateOrForeignWrite == /\ stream.copies <= 1 /\ stream.handle = "original"
                              /\ stream.prefix = PrefixRows

ReceiptAndTailAreSafe ==
    /\ outcome.evidence # "none" =>
       (outcome.evidence = "original receipt" /\ stream.shape = "exact" /\ stream.copies = 1
        /\ (mode = 0 \/ Recoverable) /\ ~outcome.manual /\ stream.suffix = SuffixRows)
    /\ (mode # 0 /\ ~Recoverable /\ pc # "initial") => stream.shape = InitialShape

FailedRemainsFailed == /\ (mode # 0 /\ pc # "initial") => outcome.failed
                       /\ (Finished /\ outcome.failed) => outcome.verdict = "failed"

Terminates == <>Finished
RecoveredWhenSafe == (mode = 0 \/ Recoverable) ~> (Finished /\ outcome.evidence = "original receipt")

Clean == Finished /\ outcome.verdict = "clean"
RetriedAbsent == Finished /\ mode = 1 /\ outcome.evidence # "none" /\ outcome.retries = 1
KeptWhole == Finished /\ mode = 2 /\ outcome.evidence # "none" /\ stream.copies = 1
BlockedPartial == Finished /\ mode = 3 /\ outcome.manual /\ stream.shape = "partial"
BlockedBadDigest == Finished /\ mode = 4 /\ outcome.manual /\ outcome.evidence = "none"
BlockedReplaced == Finished /\ mode = 5 /\ outcome.retries = 0
StoppedAfterSecondFault == Finished /\ mode = 6 /\ outcome.retries = 1 /\ stream.shape = "missing"
BlockedUncertainFirst == Finished /\ mode = 7 /\ outcome.retries = 0 /\ outcome.manual
BlockedDuringPreflight == Finished /\ mode = 10 /\ outcome.retries = 0 /\ outcome.evidence = "none"
BlockedChangedReceipt == Finished /\ mode = 12 /\ outcome.manual /\ outcome.evidence = "none"
BlockedRemovedCompleted == Finished /\ mode = 13 /\ outcome.manual /\ outcome.evidence = "none"
BlockedLateChange == Finished /\ mode = 14 /\ outcome.retries = 1 /\ outcome.manual

=============================================================================

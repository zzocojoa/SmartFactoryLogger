--------------------------- MODULE CsvRetryFileExtent ---------------------------
EXTENDS Integers

\* RV06 single CSV worker. repository.py:4176-4277 verifies the original
\* identity, digest and append position, then retries the frozen serialized row.
\* repository.py:4340-4372 publishes evidence; :4543-4579 opens/closes an extent;
\* :5654-5684 closes the failed handle before the next flush reopens it.
\* persistence_validation.py:514-557 checks the closed extent and row interval.
\* No other worker appends to the physical file. Header and older admitted rows
\* are one immutable prefix. An extent begins at the then-current EOF. The
\* retry has no second I/O fault. Model digest equality is exact byte equality.
\* Corruption, replacement and removal are abstract inputs between attempts.
\* No memory reservations, clocks, metadata I/O, cross-sink scheduling or
\* service shutdown verdict are modelled. A failed run can still have valid
\* row evidence. The finite retry sequence assumes fairness of the one worker.

CONSTANTS RowOffset, RowLength, Cases
ASSUME /\ RowOffset \in Nat /\ RowLength \in Nat \ {0}
       /\ Cases \subseteq 0..7 /\ Cases # {}

VARIABLES mode, pc, file, location, bounds, evidence
vars == <<mode, pc, file, location, bounds, evidence>>

\* 0 normal, 1 failure before append, 2 after append, 3 incomplete append,
\* 4 corrupted content, 5 replaced file, 6 changed retry bytes, 7 removal
\* after a completed write but before evidence was committed.
FirstExact == mode \in {0, 2, 4, 7}
MustReject == mode \in 3..7
RowEnd == RowOffset + RowLength
Done == pc \in {"done", "recovery"}

Init == /\ mode \in Cases
        /\ pc = "initial"
        /\ file = [identity |-> "original", eof |-> RowOffset, bytes |-> "missing", writes |-> 0]
        /\ location = [extent |-> 1, completed |-> FALSE]
        /\ bounds = [firstEnd |-> -1, secondStart |-> -1, secondEnd |-> -1]
        /\ evidence = [extent |-> 0, offset |-> RowOffset, length |-> RowLength, digest |-> "frozen"]

Append(rowFile) == [rowFile EXCEPT !.eof = @ + RowLength,
                                  !.bytes = "exact", !.writes = @ + 1]

FirstAttempt ==
    /\ pc = "initial"
    /\ file' = IF FirstExact THEN Append(file)
               ELSE IF mode = 3 THEN [file EXCEPT !.eof = RowOffset + (RowLength \div 2), !.bytes = "partial"]
               ELSE file
    /\ location' = [location EXCEPT !.completed = mode \in {0, 7}]
    /\ pc' = IF mode = 0 THEN "publish" ELSE "close-first"
    /\ UNCHANGED <<mode, bounds, evidence>>

CloseFirst == /\ pc = "close-first"
              /\ bounds' = [bounds EXCEPT !.firstEnd = file.eof]
              /\ pc' = "reopen"
              /\ UNCHANGED <<mode, file, location, evidence>>

ReopenedFile == CASE mode = 4 -> [file EXCEPT !.bytes = "corrupt"]
                  [] mode = 5 -> [file EXCEPT !.identity = "replacement"]
                  [] mode = 7 -> [file EXCEPT !.eof = RowOffset, !.bytes = "missing"]
                  [] OTHER -> file

Reopen == /\ pc = "reopen"
          /\ file' = ReopenedFile
          /\ bounds' = [bounds EXCEPT !.secondStart = ReopenedFile.eof]
          /\ pc' = "readback"
          /\ UNCHANGED <<mode, location, evidence>>

ExactReadback == /\ file.eof = RowEnd /\ file.bytes = "exact"
AbsentReadback == /\ file.eof = RowOffset /\ file.bytes = "missing" /\ ~location.completed
CanUseReadback == /\ file.identity = "original" /\ mode # 6

ReadExisting == /\ pc = "readback" /\ CanUseReadback /\ ExactReadback
                /\ pc' = "publish"
                /\ UNCHANGED <<mode, file, location, bounds, evidence>>

RetryAbsent == /\ pc = "readback" /\ CanUseReadback /\ AbsentReadback
               /\ location' = [location EXCEPT !.extent = 2]
               /\ pc' = "append-retry"
               /\ UNCHANGED <<mode, file, bounds, evidence>>

RejectUncertain == /\ pc = "readback"
                   /\ ~(CanUseReadback /\ (ExactReadback \/ AbsentReadback))
                   /\ pc' = "recovery"
                   /\ UNCHANGED <<mode, file, location, bounds, evidence>>

AppendRetry == /\ pc = "append-retry"
               /\ file' = Append(file)
               /\ pc' = "publish"
               /\ UNCHANGED <<mode, location, bounds, evidence>>

Publish == /\ pc = "publish"
           /\ evidence' = [evidence EXCEPT !.extent = location.extent]
           /\ pc' = "close-final"
           /\ UNCHANGED <<mode, file, location, bounds>>

CloseFinal == /\ pc = "close-final"
              /\ bounds' = IF bounds.secondStart = -1 THEN [bounds EXCEPT !.firstEnd = file.eof]
                            ELSE [bounds EXCEPT !.secondEnd = file.eof]
              /\ pc' = "done"
              /\ UNCHANGED <<mode, file, location, evidence>>

Next == FirstAttempt \/ CloseFirst \/ Reopen \/ ReadExisting \/ RetryAbsent
        \/ RejectUncertain \/ AppendRetry \/ Publish \/ CloseFinal \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)

TypeOK == /\ mode \in Cases
          /\ pc \in {"initial", "close-first", "reopen", "readback", "append-retry", "publish",
                     "close-final", "done", "recovery"}
          /\ file \in [identity: {"original", "replacement"}, eof: RowOffset..(RowEnd + RowLength),
                       bytes: {"missing", "exact", "partial", "corrupt"}, writes: 0..2]
          /\ location \in [extent: 1..2, completed: BOOLEAN]
          /\ bounds \in [firstEnd: -1..(RowEnd + RowLength), secondStart: -1..(RowEnd + RowLength),
                         secondEnd: -1..(RowEnd + RowLength)]
          /\ evidence \in [extent: 0..2, offset: Nat, length: Nat, digest: {"frozen", "changed"}]

NoDuplicateAppend == file.writes <= 1

EvidenceInsideExtent ==
    evidence.extent # 0 =>
        LET starts == <<RowOffset, bounds.secondStart>>
            ends == <<IF bounds.firstEnd = -1 THEN file.eof ELSE bounds.firstEnd,
                      IF bounds.secondEnd = -1 THEN file.eof ELSE bounds.secondEnd>>
        IN /\ starts[evidence.extent] # -1
           /\ starts[evidence.extent] <= evidence.offset
           /\ evidence.offset + evidence.length <= ends[evidence.extent]

FrozenReceipt == evidence.extent # 0 =>
    /\ evidence.offset = RowOffset /\ evidence.length = RowLength /\ evidence.digest = "frozen"

NoUncertainEvidence == MustReject => /\ evidence.extent = 0 /\ pc # "done"
Terminates == <>Done

NormalWritten == pc = "done" /\ mode = 0 /\ evidence.extent = 1
AbsentRetried == pc = "done" /\ mode = 1 /\ bounds.firstEnd = RowOffset /\ evidence.extent = 2
ExistingRetained == pc = "done" /\ mode = 2 /\ bounds.secondStart = RowEnd /\ evidence.extent = 1
PartialBlocked == pc = "recovery" /\ mode = 3
CorruptionBlocked == pc = "recovery" /\ mode = 4
ReplacementBlocked == pc = "recovery" /\ mode = 5
ChangedInputBlocked == pc = "recovery" /\ mode = 6
RemovedCompletedBlocked == pc = "recovery" /\ mode = 7
===============================================================================

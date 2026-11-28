---- MODULE FactAppendDigest ----
(* Bounded confirmed-append / postappend-digest protocol, 2026-10-29.
   Source: backend/FacilityData/spot_observation_fact.py 355-401 (call/dedup),
   62-72 (CSV reservation includes 8192-byte I/O allowance), 403-477 (CSV
   reservation, file lock, encoder release and confirmed close), 556-562
   (finish borrows min(4096,8192)), 997-1013 (manifest unavailable),
   1211-1259 (borrowed nullcontext / buffer cleanup / catch / invalidation).
   backend/FacilityData/spot_observation_queue.py 478-505 (shared reservation),
   591-638 (refresh), 938-967 (manifest failure and event completion),
   388-396,507-542,544-556 (public drain/summary/close).
   One initialized writer, no pending spool, valid IDs with identical retry
   content. File close, identity/extent checks and append bytes are confirmed;
   uncertain append, replacement, restart, reinitialization, spool, probes,
   decode/CSV failure and OOM are excluded. A fresh writer is a separate run.
   Calls are finite already-admitted work, IDs 1,1,2,1,1; Noop is a startup-pending
   snapshot admitted/decoded successfully: fact359 excludes it from invalid-ID
   failure, fact365-366 returns on its empty key. Ordinary invalid IDs excluded.
   Capacity is residual room normalized into whole CSV workspace units, not
   the product's literal 16MiB cap. The CSV charge includes I/O credit sufficient
   for one digest window. scratch denotes a borrowed subcredit, NOT an additional
   reservation; extraCharge denotes an independent charge (zero in this path).
   Other occupancy is sampled atomically at pre-write grant and at one peer
   admission phase after CSV acquire. Any intervening peer occupancy has the
   same effect on this protocol. No fairness of capacity release is assumed.
   0 refuses CSV; 1 fits CSV and its borrowed digest even at full shared usage.
   csvLive abstracts the union of live CSV encoder/file buffers; both are gone
   before borrowing. Allocating a hash window requires the still-owned credit.
   Hash views/buffer and borrowed credit end before CSV reservation return.
   One file-lock owner has no competitor. fileHeld records its scope. Each
   reserve/release is one shared-budget mutex critical section; sampling other
   occupancy abstracts any preceding admissions, with no held mutex interval.
   Python returning operations and context-manager cleanup are assumed. No
   longjmp/panic/cancellation bypass is modeled. No condition waits here: grants
   fail immediately. One owner is required; 2/3 writers to this file are invalid.
   Weak fairness of Worker only; Stop is optional at any state. Finite admitted
   work drains even after stop; no claim about close timeout or whole-app stop.
   All success/read-error outcomes are explored at each digest. A peer filling
   shared capacity cannot deny the already-reserved CSV subcredit. Initial and
   idle hash reads still reserve independently and are NOT this append model.
   Failure invalidates this writer permanently; later new IDs can append but
   public success is unavailable. Queue event completion is not stored-success.
   The historical PostDenied reach is replaced by BorrowedAtFull because the
   source no longer requests a second reservation for confirmed append. The
   old double-reservation behavior is a negative mutation, never a current
   normal branch. Historical raw FAIL evidence is unchanged. Neither that old
   failure nor this bounded model proves an actual duplicate: the full uncertain
   pending-append recovery protocol (479-554) is outside this model. *)
EXTENDS Naturals, Sequences, FiniteSets
CONSTANTS Calls, Capacity, Noop
VARIABLES s, stopped
vars == <<s, stopped>>
Ids == {0, 1, 2}
Key(i) == IF Noop THEN 0 ELSE IF i % 3 = 0 THEN 2 ELSE 1
Rows == {s.disk[i] : i \in 1..Len(s.disk)}
Init == /\ s = [pc |-> "idle", i |-> 1, disk |-> <<>>, seen |-> {},
                pending |-> 0, csv |-> 0, scratch |-> 0, buffer |-> 0,
                extraCharge |-> 0, csvLive |-> FALSE, peerFilled |-> FALSE,
                readErrorEver |-> FALSE,
                other |-> 0, fileHeld |-> FALSE, hashValid |-> TRUE,
                everInvalid |-> FALSE, queueFailed |-> FALSE,
                public |-> Calls = 0, outcome |-> "none", confirmed |-> FALSE,
                returned |-> FALSE, before |-> 0]
        /\ stopped = FALSE
Start == /\ s.pc = "idle" /\ s.i <= Calls
         /\ s' = [s EXCEPT !.pc = "pre", !.returned = FALSE,
                    !.outcome = "none", !.confirmed = FALSE,
                    !.before = Len(s.disk), !.public = FALSE]
         /\ UNCHANGED stopped
Pre == /\ s.pc = "pre"
       /\ \E occupied \in 0..Capacity:
           s' = IF Key(s.i) = 0
                THEN [s EXCEPT !.pc = "return", !.outcome = "noop"]
                ELSE IF occupied = Capacity
                THEN [s EXCEPT !.pc = "return", !.outcome = "pre-denied",
                               !.other = occupied]
                ELSE [s EXCEPT !.pc = IF Key(s.i) \in s.seen THEN "return" ELSE "append",
                               !.csv = 1, !.other = occupied,
                               !.outcome = IF Key(s.i) \in s.seen THEN "dedup" ELSE "none"]
       /\ UNCHANGED stopped
OpenCsv == /\ s.pc = "append"
           /\ s' = [s EXCEPT !.pc = "writing", !.fileHeld = TRUE, !.csvLive = TRUE]
           /\ UNCHANGED stopped
ConfirmAppend == /\ s.pc = "writing"
          /\ s' = [s EXCEPT !.pc = "peer", !.csvLive = FALSE,
                     !.disk = Append(s.disk, Key(s.i)), !.pending = Key(s.i),
                     !.confirmed = TRUE]
          /\ UNCHANGED stopped
PeerOccupancy == /\ s.pc = "peer"
                 /\ \E occupied \in 0..(Capacity-s.csv):
                      s' = [s EXCEPT !.pc = "borrow", !.other = occupied,
                                     !.peerFilled = occupied > s.other]
                 /\ UNCHANGED stopped
Borrow ==
    /\ s.pc = "borrow"
    /\ s' = (IF ~s.hashValid
                    THEN [s EXCEPT !.pc = "register"]
                    ELSE [s EXCEPT !.pc = "allocate", !.scratch = 1])
    /\ UNCHANGED stopped
Allocate == /\ s.pc = "allocate"
            /\ s' = [s EXCEPT !.pc = "read", !.buffer = 1]
            /\ UNCHANGED stopped
Read == /\ s.pc = "read"
        /\ \E ok \in BOOLEAN:
             s' = [s EXCEPT !.pc = "release", !.buffer = 0,
                            !.hashValid = s.hashValid /\ ok,
                            !.everInvalid = s.everInvalid \/ ~ok,
                            !.readErrorEver = s.readErrorEver \/ ~ok]
        /\ UNCHANGED stopped
Release == /\ s.pc = "release"
           /\ s' = [s EXCEPT !.pc = "register", !.scratch = 0, !.extraCharge = 0]
           /\ UNCHANGED stopped
Register == /\ s.pc = "register"
            /\ s' = [s EXCEPT !.pc = "return", !.seen = s.seen \cup {Key(s.i)},
                             !.pending = 0, !.outcome = "stored"]
            /\ UNCHANGED stopped
Return == /\ s.pc = "return"
          /\ LET failed == s.queueFailed \/ ~s.hashValid \/ s.outcome \in {"pre-denied", "escape"}
             IN s' = [s EXCEPT !.pc = "idle", !.i = s.i + 1,
                        !.csv = 0, !.fileHeld = FALSE, !.returned = TRUE,
                        !.queueFailed = failed,
                        !.public = s.hashValid /\ ~failed /\ s.i = Calls]
          /\ UNCHANGED stopped
Close == /\ s.pc = "idle" /\ s.i > Calls /\ stopped
         /\ s' = [s EXCEPT !.pc = "closed"] /\ UNCHANGED stopped
Stop == /\ ~stopped /\ stopped' = TRUE /\ UNCHANGED s
Worker == Start \/ Pre \/ OpenCsv \/ ConfirmAppend \/ PeerOccupancy \/ Borrow \/ Allocate \/ Read \/ Release \/ Register \/ Return \/ Close
Done == s.pc = "closed" /\ UNCHANGED vars
Next == Worker \/ Stop \/ Done
Spec == Init /\ [][Next]_vars /\ WF_vars(Worker)

TypeOK == /\ s.pc \in {"idle","pre","append","writing","peer","borrow","allocate","read","release","register","return","closed"}
          /\ s.i \in 1..(Calls+1) /\ s.disk \in Seq({1,2})
          /\ s.seen \subseteq {1,2} /\ s.pending \in Ids
          /\ s.csv \in 0..1 /\ s.scratch \in 0..1 /\ s.buffer \in 0..1
          /\ s.extraCharge \in 0..1
          /\ s.other \in 0..Capacity /\ s.before \in 0..Calls
          /\ s.outcome \in {"none","noop","dedup","pre-denied","stored","escape"}
          /\ \A v \in {s.fileHeld,s.hashValid,s.everInvalid,s.queueFailed,s.public,s.confirmed,s.returned,s.csvLive,s.peerFilled,s.readErrorEver,stopped}: v \in BOOLEAN
ConfirmedRegistered == s.returned /\ s.confirmed => s.pending = 0 /\ Rows \subseteq s.seen /\ s.outcome # "escape"
NoDuplicateRows == Cardinality(Rows) = Len(s.disk)
ManifestHonest == s.public => s.hashValid /\ ~s.queueFailed /\ s.pending = 0 /\ s.i > Calls
StickyInvalid == s.everInvalid => ~s.hashValid
PrewriteSafe == s.outcome = "pre-denied" => Len(s.disk) = s.before
\* Same resource-safety contract, accounting for the source's borrowed subcredit:
\* scratch is not added again to shared charges, but must be owned by live csv.
ResourceSafety == /\ s.csv + s.extraCharge + s.other <= Capacity
                  /\ s.buffer <= s.scratch
                  /\ (s.pc \in {"idle","closed"} => s.csv = 0 /\ s.scratch = 0 /\ s.buffer = 0 /\ s.extraCharge = 0 /\ ~s.fileHeld /\ ~s.csvLive)
BorrowOwnership == s.scratch > 0 => s.csv = 1 /\ ~s.csvLive /\ s.fileHeld
NoDoubleCharge == s.extraCharge = 0
NoCapacityOnlyDigestFailure == s.everInvalid => s.readErrorEver
QueueFailureHonest == s.returned /\ ~s.hashValid => s.queueFailed /\ ~s.public
Progress == (<>(s.i > Calls)) /\ (stopped ~> (s.pc = "closed"))
EmptyClosed == Calls = 0 /\ s.pc = "closed"
PreDenied == s.outcome = "pre-denied"
BorrowedAtFull == s.pc = "allocate" /\ s.scratch = 1 /\ s.other + s.csv = Capacity
PeerFilledBeforeBorrow == BorrowedAtFull /\ s.peerFilled
ReadAtFull == s.pc = "read" /\ s.buffer = 1 /\ s.other + s.csv = Capacity
ReadFailed == s.pc = "release" /\ s.everInvalid
SameIdNoAppend == s.returned /\ s.outcome = "dedup" /\ Len(s.disk) = 1 /\ ~s.hashValid
NewIdAfterInvalid == s.returned /\ s.outcome = "stored" /\ Len(s.disk) = 2 /\ ~s.hashValid
StoppedDuringDigest == stopped /\ s.pc = "read"
NoopReturned == s.returned /\ s.outcome = "noop" /\ s.disk = <<>>
====

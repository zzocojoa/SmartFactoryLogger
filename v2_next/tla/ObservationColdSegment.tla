-------------------------- MODULE ObservationColdSegment --------------------------
EXTENDS Naturals, FiniteSets, Sequences

(* Cold-start selection and same-process destination binding.
   Sources: backend/FacilityData/spot_observation_fact.py:362,668,1372,2275,
   ensure_initialized, _flush_spool, build_spot_observation_fact_manifest and
   select_spot_observation_fact_segment; backend/FacilityData/drivers/
   spot_api.py:278-365,4556-4601,5358-5445, _observation_owner_for_path,
   _get_spot_observation_queue, get_spot_observation_fact_manifest_summary
   and _start_spot_poll_loop; backend/FacilityData/spot_observation_queue.py:
   __init__, close and _run_owned; backend/FacilityData/repository.py:1933,
   refresh_spot_observation_fact_manifest_for_csv.

   A single application process owns a logical directory. Selection and
   binding exclude a competing application writer. Rows, regular-file
   identity and current-schema header/trailing-LF checks are abstract. A
   boundary check authorizes partitioning. It does not validate the prior
   segment's interior, or model a concurrent external filesystem change.
   Each array position represents a path identity. Sparse ordinal numbers,
   sizes in bytes, filesystem permissions, checksums, and the details of
   failed or partial writes are covered by implementation checks, not TLC.

   Reservation creates an empty file before its writer initializes. After a
   process crash that empty latest file is reused. A conventional initialize
   can recover a known active spool, or refuse an unsafe or unknown boundary.
   A structurally unsafe latest entry or a retained earlier spool prevents
   selection. A journal entry remains until a verified append or replay.
   A crash discards only volatile admitted rows, recorded here as ghost loss.
   The next process has a new admission epoch. Durable rows and journals stay.
   Reports of clean termination concern this process, never an earlier crash.
   A closed manifest names the selected path and its verified row prefix.
   Cross-directory handoff uses the existing destination-owner protocol.
   Reentry models reuse of this directory's stored binding across that handoff.
   Start after a close represents a new process. Reopen represents a cleanly
   drained same-process restart with unchanged configuration: it preserves
   the stored path before any accepted work. A selection fault publishes a
   failed owner that cannot admit or open a file, while application startup
   can continue. Serving the health request itself is outside the model.

   Attempts, Slots, Items and MaxParts bound this experiment only. Initial
   kinds abstract missing and normal files plus unsafe, unknown and malformed
   files. Close and creation failures are explicit bounded outcomes. OS calls
   are assumed to return, and enabled lifecycle/worker work is weakly fair.
   Start, offer, close request and crash are external choices, not fair steps.
*)
CONSTANTS Threshold, Slots, Items, Attempts, MaxParts, Legacy, RetiredSpool, CreateFault, CloseFault
VARIABLE p
vars == <<p>>

Kind == {"missing", "empty", "valid", "nonregular", "unknown", "bad-tail"}
Phase == {"off", "select", "chosen", "bound", "ready", "manual", "closed"}
CrashPoint == {"none", "before-create", "after-create", "after-spool", "after-write", "other"}
Ids == 1..Items
File == [kind : Kind, rows : Seq(Ids \cup {0}), spool : Seq(Ids), size : Nat]
EmptyFile == [kind |-> "empty", rows |-> <<>>, spool |-> <<>>, size |-> 0]
ExistingFile == [kind |-> Legacy,
                 rows |-> IF Legacy \in {"missing", "empty"} THEN <<>> ELSE <<0>>,
                 spool |-> <<>>,
                 size |-> IF Legacy \in {"missing", "empty"} THEN 0 ELSE Threshold]
InitialDisk == IF RetiredSpool
               THEN <<[ExistingFile EXCEPT !.spool = <<1>>], [EmptyFile EXCEPT !.kind = "valid"]>>
               ELSE <<ExistingFile>>
Init == p = [pc |-> "off", disk |-> InitialDisk,
             frozen |-> IF RetiredSpool THEN <<InitialDisk[1]>> ELSE <<>>,
             manifests |-> <<>>, attempt |-> 0, bound |-> 0, target |-> 0,
             queue |-> <<>>, nextId |-> IF RetiredSpool THEN 2 ELSE 1,
             lost |-> {}, closing |-> FALSE, reentered |-> FALSE,
             crash |-> "none", crashPath |-> 0, reopenedFrom |-> 0,
             selectionFailed |-> FALSE, appStartable |-> FALSE]

Indices == 1..Len(p.disk)
Last == Len(p.disk)
OlderSpool == \E id \in 1..(Last - 1) : Len(p.disk[id].spool) > 0
CanRotate == /\ Last < MaxParts
             /\ p.disk[Last].kind = "valid"
             /\ p.disk[Last].size >= Threshold
             /\ Len(p.disk[Last].spool) = 0
ActivePhase == p.pc \in {"select", "chosen", "bound", "ready"}
Ready == p.pc = "ready"

Start == /\ p.pc \in {"off", "closed"}
         /\ p.attempt < Attempts
         /\ p' = [p EXCEPT !.pc = "select", !.attempt = @ + 1, !.closing = FALSE,
                           !.bound = 0, !.target = 0, !.reentered = FALSE,
                           !.reopenedFrom = 0, !.selectionFailed = FALSE, !.appStartable = FALSE,
                           !.crash = IF p.pc = "closed" THEN "none" ELSE @,
                           !.crashPath = IF p.pc = "closed" THEN 0 ELSE @]
Reopen == /\ p.pc = "closed" /\ p.attempt < Attempts
          /\ p' = [p EXCEPT !.pc = "bound", !.attempt = @ + 1, !.closing = FALSE,
                            !.bound = p.bound, !.target = p.bound, !.reopenedFrom = p.bound,
                            !.reentered = FALSE, !.crash = "none", !.crashPath = 0]
RefuseSelection == [p EXCEPT !.pc = "manual", !.selectionFailed = TRUE, !.appStartable = TRUE]
Inspect == /\ p.pc = "select"
           /\ IF OlderSpool \/ p.disk[Last].kind = "nonregular"
              THEN p' = RefuseSelection
              ELSE p' = [p EXCEPT !.target = IF CanRotate THEN Last + 1 ELSE Last,
                                  !.pc = "chosen"]
SelectExisting == /\ p.pc = "chosen" /\ p.target = Last
                  /\ p' = [p EXCEPT !.bound = p.target, !.pc = "bound", !.appStartable = TRUE]
Create == /\ p.pc = "chosen" /\ p.target = Last + 1
          /\ p' = [p EXCEPT !.disk = Append(@, EmptyFile),
                            !.frozen = Append(@, p.disk[Last]),
                            !.bound = p.target, !.pc = "bound", !.appStartable = TRUE]
FailCreate == /\ p.pc = "chosen" /\ p.target = Last + 1 /\ CreateFault
              /\ p' = RefuseSelection
Initialize == /\ p.pc = "bound"
              /\ IF p.disk[p.bound].kind \in {"missing", "empty", "valid"}
                 THEN p' = [p EXCEPT !.disk[p.bound].kind = "valid", !.pc = "ready"]
                 ELSE p' = [p EXCEPT !.pc = "manual"]
Reenter == /\ Ready /\ ~p.closing /\ ~p.reentered
           /\ p' = [p EXCEPT !.reentered = TRUE]

Offer == /\ p.pc \in {"bound", "ready"} /\ ~p.closing
         /\ p.nextId <= Items /\ Len(p.queue) < Slots
         /\ p' = [p EXCEPT !.queue = Append(@, p.nextId), !.nextId = @ + 1]
Spool == /\ Ready /\ Len(p.queue) > 0
         /\ p' = [p EXCEPT !.disk[p.bound].spool = Append(@, Head(p.queue)),
                           !.queue = Tail(@)]
DirectWrite == /\ Ready /\ Len(p.queue) > 0 /\ Len(p.disk[p.bound].spool) = 0
               /\ p' = [p EXCEPT !.disk[p.bound].rows = Append(@, Head(p.queue)),
                                 !.disk[p.bound].size = @ + 1, !.queue = Tail(@)]
Replaying == Ready /\ Len(p.disk[p.bound].spool) > 0
ReplayWrote == Replaying /\ Head(p.disk[p.bound].spool) \in
                           {p.disk[p.bound].rows[i] : i \in 1..Len(p.disk[p.bound].rows)}
ReplayWrite == /\ Replaying /\ ~ReplayWrote
               /\ p' = [p EXCEPT !.disk[p.bound].rows = Append(@, Head(p.disk[p.bound].spool)),
                                 !.disk[p.bound].size = @ + 1]
ReplayRelease == /\ ReplayWrote
                 /\ p' = [p EXCEPT !.disk[p.bound].spool = Tail(@)]

RequestClose == /\ ActivePhase /\ ~p.closing
                /\ p' = [p EXCEPT !.closing = TRUE]
CloseVerify == /\ Ready /\ p.closing
               /\ Len(p.queue) = 0 /\ Len(p.disk[p.bound].spool) = 0
               /\ IF CloseFault
                  THEN p' = [p EXCEPT !.pc = "manual"]
                  ELSE p' = [p EXCEPT !.pc = "closed",
                                      !.manifests = Append(@, <<p.bound, p.disk[p.bound].rows>>)]
Crash == /\ (ActivePhase \/ p.pc = "manual")
         /\ p' = [p EXCEPT !.pc = "off", !.queue = <<>>,
                           !.reopenedFrom = 0, !.selectionFailed = FALSE, !.appStartable = FALSE,
                           !.lost = @ \cup {p.queue[i] : i \in 1..Len(p.queue)},
                           !.crashPath = p.bound,
                           !.crash = CASE p.pc = "chosen" /\ p.target = Last + 1 -> "before-create"
                                        [] p.pc = "bound" /\ p.bound > 1 /\
                                           p.disk[p.bound].kind = "empty" -> "after-create"
                                        [] ReplayWrote -> "after-write"
                                        [] Replaying -> "after-spool"
                                        [] OTHER -> "other"]
Lifecycle == Inspect \/ SelectExisting \/ Create \/ FailCreate \/ Initialize \/ CloseVerify
Worker == Spool \/ DirectWrite \/ ReplayWrite \/ ReplayRelease
Done == p.pc \in {"off", "manual", "closed"} /\ UNCHANGED vars
Next == Start \/ Reopen \/ Lifecycle \/ Worker \/ Reenter \/ Offer \/ RequestClose \/ Crash \/ Done
Spec == Init /\ [][Next]_vars /\ WF_vars(Lifecycle) /\ WF_vars(Worker)

TypeOK == /\ p.pc \in Phase /\ p.disk \in Seq(File) /\ Len(p.disk) \in 1..MaxParts
          /\ p.frozen \in Seq(File) /\ Len(p.frozen) = Last - 1
          /\ p.manifests \in Seq(Indices \X Seq(Ids \cup {0}))
          /\ p.attempt \in 0..Attempts /\ p.bound \in 0..Last /\ p.target \in 0..(Last + 1)
          /\ p.queue \in Seq(Ids) /\ Len(p.queue) <= Slots /\ p.nextId \in 1..(Items + 1)
          /\ p.lost \subseteq Ids /\ p.closing \in BOOLEAN /\ p.reentered \in BOOLEAN
          /\ p.crash \in CrashPoint /\ p.crashPath \in 0..Last
          /\ p.reopenedFrom \in 0..Last /\ p.selectionFailed \in BOOLEAN /\ p.appStartable \in BOOLEAN
HistoryPreserved ==
    /\ \A id \in 1..Len(p.frozen) : p.disk[id] = p.frozen[id]
    /\ \A i \in 1..Len(p.manifests) :
          LET manifest == p.manifests[i] IN
          manifest[2] = SubSeq(p.disk[manifest[1]].rows, 1, Len(manifest[2]))
NoStrandedRecovery == (p.pc \in {"chosen", "bound", "ready", "closed"}) => ~OlderSpool
ActiveBindingSafe == (Ready \/ p.pc = "closed") =>
                     (p.bound = Last /\ p.disk[p.bound].kind = "valid")
ReusesReservedFile == (Ready /\ p.crash = "after-create") => p.bound = p.crashPath
Volatile == {p.queue[i] : i \in 1..Len(p.queue)}
Rows(id) == {p.disk[id].rows[i] : i \in 1..Len(p.disk[id].rows)} \ {0}
SpoolIds(id) == {p.disk[id].spool[i] : i \in 1..Len(p.disk[id].spool)}
Durable == UNION {Rows(id) \cup SpoolIds(id) : id \in Indices}
RecordsConserved ==
    /\ (Volatile \cup Durable \cup p.lost) = 1..(p.nextId - 1)
    /\ Cardinality(Volatile) = Len(p.queue)
    /\ Volatile \cap Durable = {} /\ p.lost \cap (Volatile \cup Durable) = {}
    /\ \A id \in Indices :
          /\ Cardinality(SpoolIds(id)) = Len(p.disk[id].spool)
          /\ Cardinality(Rows(id)) = Len(p.disk[id].rows) -
                                    (IF 0 \in {p.disk[id].rows[i] : i \in 1..Len(p.disk[id].rows)}
                                     THEN 1 ELSE 0)
          /\ \A other \in (Indices \ {id}) :
                (Rows(id) \cup SpoolIds(id)) \cap (Rows(other) \cup SpoolIds(other)) = {}
CloseoutHonest == p.pc = "closed" =>
    /\ p.closing /\ Len(p.queue) = 0 /\ Len(p.disk[p.bound].spool) = 0
    /\ Len(p.manifests) > 0 /\ p.manifests[Len(p.manifests)] = <<p.bound, p.disk[p.bound].rows>>
RestartKeepsBinding == p.reopenedFrom > 0 => p.bound = p.reopenedFrom
SelectionFailureContained == p.selectionFailed =>
    /\ p.appStartable /\ p.pc = "manual" /\ p.bound = 0 /\ Len(p.queue) = 0
BeginSettles == (p.pc \in {"select", "chosen", "bound"}) ~>
                (p.pc \in {"ready", "manual", "off", "closed"})
CloseSettles == (p.closing /\ ActivePhase) ~> (p.pc \in {"closed", "manual", "off"})

NewReady == Ready /\ p.bound > Len(InitialDisk)
ExistingReady == Ready /\ p.bound = Len(InitialDisk)
RotatedReentry == NewReady /\ p.reentered
ReusedEmpty == Ready /\ p.crash = "after-create" /\ p.bound = p.crashPath
BeforeCreateCrash == p.pc = "off" /\ p.crash = "before-create"
AfterSpoolCrash == p.pc = "off" /\ p.crash = "after-spool"
AfterWriteCrash == p.pc = "off" /\ p.crash = "after-write"
ReusesActiveSpool == Ready /\ p.crash = "after-write" /\ p.bound = p.crashPath /\
                     p.disk[Last].size >= Threshold /\ Len(p.disk[Last].spool) > 0
RecoveredWritten == Ready /\ p.attempt = 2 /\ Len(p.disk[Last].spool) = 0
                    /\ p.crash = "after-write" /\ 1 \in Rows(Last)
ClosedAfterWork == p.pc = "closed" /\ p.nextId > 1 /\ Durable # {}
FullDuringInitialize == p.pc = "bound" /\ Len(p.queue) = Slots
HeldForRetiredSpool == p.pc = "manual" /\ OlderSpool
HeldForActiveBoundary == p.pc = "manual" /\ p.disk[Last].kind = "bad-tail"
HeldForStructuralPath == p.pc = "manual" /\ p.disk[Last].kind = "nonregular"
FailedExclusiveCreate == p.pc = "manual" /\ p.target = Last + 1
FailedClose == p.pc = "manual" /\ p.closing /\ p.bound > 0 /\ p.disk[p.bound].kind = "valid"
RestartWritesOnSegment == Ready /\ p.reopenedFrom > 1 /\
    Len(p.disk[p.bound].rows) > Len(p.manifests[Len(p.manifests)][2])
CreateFaultKeepsAppStartable == FailedExclusiveCreate /\ p.selectionFailed /\ p.appStartable
=============================================================================

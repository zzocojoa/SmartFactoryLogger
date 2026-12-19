---- MODULE ImageLedgerRotation ----
(* Live rollover, one native image worker. Source correspondence:
   spot_image_segments.py:355-416 (_begin/reconcile_image_segments),
   512-628 (write_capture/rollover/finish), 692-775 (QueuedImageWriter).
   spot_image_fact.py:472-590 builds the exact encoded row, checks existing
   ID, selects the physical destination before JPEG/CSV output.
   drivers/spot_api.py:909-984 settles one owner on destination change;
   1360-1545 publishes compact results after native output and retains a
   failed original event. image_output_evidence.py:226-267 transfers an
   output result, then separately acknowledges a durable trace segment;
   269-300 wait_for_committed checks both sinks and a bounded deadline,
   image_production_trace.py:109-119 services the immediate commit request.

   One OS-exclusive owner over one logical destination; its sequential input
   event includes both sink obligations. Each success has one FIFO trace
   result whose durable commit and matching two-sink ACK are separate steps.
   An exact replay uses a previous fact without adding a CSV row or rotating.
   Header is represented by HeaderBytes; row.cost includes encoding/quoting.
   The bounded per-part row list represents its exact verified bytes. The
   already adopted legacy file may exceed Limit and then starts sealed;
   initialization abstracts successful startup (no interrupted old catalog).
   New day uses UTC admission date, clamped to the last stored day. Inputs
   intentionally include a late capture ID, replay and clock reversal.

   Atomic catalog replacement, header fsync, file identity and verified
   receipt are abstract actions. Crashes can occur between actions; an
   interrupted registered active file can only be reconciled with a verified
   receipt and settled output obligations. A new unregistered, empty
   reservation can be recovered without a receipt. An interrupted append,
   uncertain JPEG or non-ACKed result is deliberately left unresolved.
   No actual filesystem power-loss atomicity, compression, hash arithmetic,
   OS lock implementation, multi-destination queue, NTFS identity mutation,
   wall-clock duration, byte encoding or memory bounds are proved here.
   Existing production owner and trace queue models cover separate protocols.
   Waiting requests a force-flush by the existing trace owner and uses
   condition notification or bounded timeout. The model abstracts wakeups.
   Weak fairness assumes that either ACK or expiry/worker progress is
   scheduled. Submit, close request, crash and offline recovery are optional.
*)
EXTENDS Naturals, Sequences, FiniteSets
CONSTANTS Items, Limit, HeaderBytes, StartUsed, Profile, FailAt
Max(a,b) == IF a > b THEN a ELSE b

InputRows ==
    IF Profile = "oversize" THEN
        <<[id |-> 2, cost |-> Limit, day |-> 1]>>
    ELSE IF Profile = "empty-date" THEN
        <<[id |-> 2, cost |-> 1, day |-> 1]>>
    ELSE IF Profile = "physical" THEN
        <<[id |-> 2, cost |-> 512, day |-> 0],
          [id |-> 1, cost |-> 512, day |-> 0],
          [id |-> 3, cost |-> 512, day |-> 1],
          [id |-> 1, cost |-> 512, day |-> 2],
          [id |-> 4, cost |-> 512, day |-> 0]>>
    ELSE
        <<[id |-> 2, cost |-> 2, day |-> 0],
          [id |-> 1, cost |-> 1, day |-> 0],
          [id |-> 3, cost |-> 1, day |-> 1],
          [id |-> 1, cost |-> 1, day |-> 2],
          [id |-> 4, cost |-> IF Profile = "backward-size" THEN 2 ELSE 1, day |-> 0]>>
Inputs == SubSeq(InputRows, 1, Items)
Keys == {0,1,2,3,4}
EmptyPart(day) == [rows |-> <<>>, used |-> HeaderBytes, day |-> day]
StartPart ==
    IF StartUsed = HeaderBytes THEN EmptyPart(0)
    ELSE [rows |-> <<0>>, used |-> StartUsed, day |-> 0]
InitialPrefix == IF StartUsed >= Limit THEN <<StartPart>> ELSE <<>>
InitialParts == IF StartUsed >= Limit THEN Append(InitialPrefix, EmptyPart(0)) ELSE <<StartPart>>
IDs(part) == {part.rows[j] : j \in 1..Len(part.rows)}
AllIDs(parts) == UNION {IDs(parts[j]) : j \in 1..Len(parts)}
PriorIDs(done) == IDs(StartPart) \cup {Inputs[j].id : j \in 1..done}

VARIABLES w, disk, evidence
vars == <<w, disk, evidence>>
Stages == {"idle", "admitted", "wait", "seal", "reserved", "header",
           "jpeg", "fact", "publish", "closewait", "closing",
           "failed", "crashed", "recovered", "closed"}
Terminal == w.pc \in {"failed", "crashed", "recovered", "closed"}
EventStages == {"admitted","wait","seal","reserved","header","jpeg","fact","publish"}
Active == disk.parts[Len(disk.parts)]
Current == Inputs[w.done + 1]
NextDay == Max(Active.day, Current.day)
Replay == Current.id \in PriorIDs(w.done)
Oversized == Current.cost + HeaderBytes > Limit
NeedsRotate == Len(Active.rows) > 0 /\
               (Active.used + Current.cost > Limit \/ NextDay > Active.day)

Init ==
    /\ w = [pc |-> "idle", done |-> 0, held |-> 0, before |-> Len(InitialParts),
             close |-> FALSE, failed |-> FALSE, interrupted |-> "idle"]
    /\ disk = [parts |-> InitialParts, prefix |-> InitialPrefix,
                required |-> 0, catalog |-> "active", uncertain |-> FALSE]
    /\ evidence = [transferred |-> 0, durable |-> 0, ack |-> 0]

Submit ==
    /\ w.pc = "idle" /\ w.done < Items
    /\ w' = [w EXCEPT !.pc = "admitted", !.held = w.done + 1, !.before = Len(disk.parts)]
    /\ UNCHANGED <<disk, evidence>>

RejectOversize ==
    /\ w.pc = "admitted" /\ ~Replay /\ Oversized
    /\ w' = [w EXCEPT !.pc = "failed", !.interrupted = w.pc, !.failed = TRUE]
    /\ UNCHANGED <<disk, evidence>>

Dispatch ==
    /\ w.pc = "admitted" /\ (Replay \/ ~Oversized)
    /\ w' = [w EXCEPT !.pc =
          IF ~Replay /\ NeedsRotate THEN "wait" ELSE "jpeg"]
    /\ disk' = IF ~Replay /\ ~NeedsRotate /\ Len(Active.rows) = 0
          THEN [disk EXCEPT !.parts[Len(disk.parts)].day = NextDay]
          ELSE disk
    /\ UNCHANGED evidence

\* Results are handed over by the previous event before this event can start.
\* Both original sinks must be committed before the old physical file seals.
SealOld ==
    /\ w.pc = "wait" /\ evidence.ack = w.done
    /\ w' = [w EXCEPT !.pc = "seal"]
    /\ disk' = [disk EXCEPT !.required = w.done]
    /\ UNCHANGED evidence

ReserveSuccessor ==
    /\ w.pc = "seal"
    /\ w' = [w EXCEPT !.pc = "reserved"]
    /\ disk' = [disk EXCEPT !.prefix = disk.parts, !.catalog = "reserved"]
    /\ UNCHANGED evidence

CreateHeader ==
    /\ w.pc = "reserved"
    /\ w' = [w EXCEPT !.pc = "header"]
    /\ disk' = [disk EXCEPT !.parts = Append(@, EmptyPart(NextDay))]
    /\ UNCHANGED evidence

RegisterHeader ==
    /\ w.pc = "header"
    /\ w' = [w EXCEPT !.pc = "jpeg"]
    /\ disk' = [disk EXCEPT !.catalog = "active"]
    /\ UNCHANGED evidence

\* Same ID may be safely reconciled; a fresh ID must select its part first.
BeginOutputs ==
    /\ w.pc = "jpeg"
    /\ w' = [w EXCEPT !.pc = "fact"]
    /\ disk' = [disk EXCEPT !.uncertain = ~Replay]
    /\ UNCHANGED evidence

PartialWrite ==
    /\ w.pc = "fact" /\ w.done + 1 \in FailAt /\ ~Replay
    /\ w' = [w EXCEPT !.pc = "failed", !.interrupted = w.pc, !.failed = TRUE]
    /\ disk' = [disk EXCEPT !.uncertain = TRUE]
    /\ UNCHANGED evidence

AppendFact ==
    /\ w.pc = "fact"
    /\ w' = [w EXCEPT !.pc = "publish"]
    /\ disk' = IF Replay THEN disk ELSE
          [disk EXCEPT !.parts[Len(disk.parts)].rows = Append(@, Current.id),
                       !.parts[Len(disk.parts)].used = @ + Current.cost]
    /\ UNCHANGED evidence

PublishResult ==
    /\ w.pc = "publish"
    /\ w' = [w EXCEPT !.pc = "idle", !.held = 0, !.done = @ + 1]
    /\ disk' = [disk EXCEPT !.uncertain = FALSE]
    /\ evidence' = [evidence EXCEPT !.transferred = @ + 1]

CommitTrace ==
    /\ ~Terminal /\ evidence.durable < evidence.transferred
    /\ evidence' = [evidence EXCEPT !.durable = @ + 1]
    /\ UNCHANGED <<w,disk>>

Acknowledge ==
    /\ ~Terminal /\ evidence.ack < evidence.durable
    /\ evidence' = [evidence EXCEPT !.ack = @ + 1]
    /\ UNCHANGED <<w,disk>>

\* The polling timeout represents bounded elapsed time. It can win a race
\* with the ACK; the current original event must remain retained on failure.
Timeout ==
    /\ w.pc \in {"wait", "closewait"} /\ evidence.ack < w.done
    /\ w' = [w EXCEPT !.pc = "failed", !.interrupted = w.pc, !.failed = TRUE]
    /\ UNCHANGED <<disk, evidence>>

RequestClose ==
    /\ w.pc = "idle"
    /\ w' = [w EXCEPT !.pc = "closewait", !.close = TRUE]
    /\ UNCHANGED <<disk, evidence>>

CloseReady ==
    /\ w.pc = "closewait" /\ evidence.ack = w.done
    /\ w' = [w EXCEPT !.pc = "closing"]
    /\ disk' = [disk EXCEPT !.required = w.done]
    /\ UNCHANGED evidence

NormalClose ==
    /\ w.pc = "closing"
    /\ w' = [w EXCEPT !.pc = "closed"]
    /\ disk' = [disk EXCEPT !.catalog = "closed", !.prefix = disk.parts]
    /\ UNCHANGED evidence

Crash ==
    /\ ~Terminal
    /\ w' = [w EXCEPT !.pc = "crashed", !.interrupted = w.pc]
    /\ UNCHANGED <<disk,evidence>>

\* No registered new active file, no payload, no prior outstanding output:
\* the reservation can be safely materialized or recognized as an empty file.
RecoverReservation ==
    /\ w.pc = "crashed" /\ disk.catalog = "reserved"
    /\ ~disk.uncertain /\ evidence.ack = w.done
    /\ w' = [w EXCEPT !.pc = "recovered"]
    /\ LET parts == IF Len(disk.parts) = Len(disk.prefix)
                       THEN Append(disk.parts, EmptyPart(Active.day))
                       ELSE disk.parts
       IN disk' = [disk EXCEPT !.parts = parts, !.prefix = parts,
                               !.catalog = "closed"]
    /\ UNCHANGED evidence

\* External verification of the registered active file and outstanding
\* obligations. This represents only a valid receipt, not its construction.
RecoverConfirmed ==
    /\ w.pc = "crashed" /\ disk.catalog = "active"
    /\ ~disk.uncertain /\ evidence.ack = w.done
    /\ w.interrupted \notin {"fact","publish"}
    /\ w' = [w EXCEPT !.pc = "recovered"]
    /\ disk' = [disk EXCEPT !.catalog = "closed", !.prefix = disk.parts]
    /\ UNCHANGED evidence

WorkerStep == RejectOversize \/ Dispatch \/ SealOld \/ ReserveSuccessor
    \/ CreateHeader \/ RegisterHeader \/ BeginOutputs \/ PartialWrite
    \/ AppendFact \/ PublishResult \/ Timeout \/ CloseReady \/ NormalClose
Next == Submit \/ RequestClose \/ WorkerStep \/ CommitTrace \/ Acknowledge
    \/ Crash \/ RecoverReservation \/ RecoverConfirmed \/ UNCHANGED vars

Spec == Init /\ [][Next]_vars /\ WF_vars(WorkerStep)
             /\ WF_vars(CommitTrace) /\ WF_vars(Acknowledge)

TypeOK ==
    /\ w.pc \in Stages /\ w.interrupted \in Stages
    /\ w.done \in 0..Items /\ w.before \in 1..(Items+2) /\ w.held \in 0..Items
    /\ w.close \in BOOLEAN /\ w.failed \in BOOLEAN
    /\ disk.catalog \in {"active","reserved","closed"}
    /\ disk.uncertain \in BOOLEAN /\ disk.required \in 0..Items
    /\ Len(disk.parts) \in 1..(Items+2)
    /\ Len(disk.prefix) \in 0..Len(disk.parts)
    /\ \A p \in 1..Len(disk.parts):
         /\ disk.parts[p].day \in 0..2
         /\ disk.parts[p].used \in Nat
         /\ \A i \in 1..Len(disk.parts[p].rows): disk.parts[p].rows[i] \in Keys
    /\ evidence.ack \in 0..Items /\ evidence.durable \in 0..Items
    /\ evidence.transferred \in 0..Items

UniqueRows ==
    /\ \A p \in 1..Len(disk.parts):
            Cardinality(IDs(disk.parts[p])) = Len(disk.parts[p].rows)
    /\ \A p,q \in 1..Len(disk.parts): p # q =>
            IDs(disk.parts[p]) \cap IDs(disk.parts[q]) = {}

SealedUnchanged ==
    disk.prefix = SubSeq(disk.parts, 1, Len(disk.prefix))

NoUnaccountedRows ==
    /\ PriorIDs(w.done) \subseteq AllIDs(disk.parts)
    /\ AllIDs(disk.parts) \subseteq
        (PriorIDs(w.done) \cup
         IF w.done < Items THEN {Current.id} ELSE {})

Capacity ==
    \A p \in 1..Len(disk.parts):
       /\ disk.parts[p].used >= HeaderBytes
       /\ (disk.parts[p].used <= Limit \/
            (p = 1 /\ StartUsed > Limit /\ disk.parts[p] = StartPart))

CatalogConsistent ==
    IF disk.catalog = "closed" THEN Len(disk.prefix) = Len(disk.parts)
    ELSE IF disk.catalog = "active" THEN Len(disk.parts) = Len(disk.prefix) + 1
    ELSE Len(disk.parts) \in {Len(disk.prefix), Len(disk.prefix) + 1}

AckIsDurable ==
    evidence.ack <= evidence.durable /\ evidence.durable <= evidence.transferred
    /\ evidence.transferred = w.done

SealAfterAck == evidence.ack >= disk.required

NoEmptyRotation ==
    \A i \in 1..Len(disk.parts)-1: Len(disk.parts[i].rows) > 0

DatesMonotonic ==
    \A i \in 1..Len(disk.parts)-1: disk.parts[i].day <= disk.parts[i+1].day

ReplayNeverRotates ==
    (w.pc \in {"admitted","wait","seal","reserved","header","jpeg","fact","publish"}
     /\ w.done < Items /\ Replay) => Len(disk.parts) = w.before

RejectOversizeBeforeWrites ==
    (w.pc \in {"wait","seal","reserved","header","jpeg","fact","publish"}
     /\ w.done < Items /\ ~Replay) => ~Oversized

OriginalRetained ==
    IF w.pc \in EventStages \/ (Terminal /\ w.interrupted \in EventStages)
        THEN w.held = w.done + 1 ELSE w.held = 0

NoFalseClose ==
    /\ (w.pc = "closed" =>
          /\ w.close /\ ~w.failed /\ ~disk.uncertain /\ w.held = 0
          /\ evidence.ack = w.done /\ disk.catalog = "closed")
    /\ (w.pc = "recovered" =>
          /\ ~disk.uncertain /\ evidence.ack = w.done
          /\ disk.catalog = "closed")

Waiting == w.pc \in {"wait","closewait"}
InFlight == ~Terminal /\ w.pc # "idle"
WaitReturns == Waiting ~> ~Waiting
OwnerReturns == InFlight ~> (Terminal \/ w.pc = "idle")

\* Reachable cases, named for each dependent boundary.
EmptyClose == w.pc = "closed" /\ w.done = 0
OutputTransferredNotAcked == evidence.transferred > evidence.ack
WaitForAck == w.pc = "wait" /\ evidence.ack < w.done
TimeoutBeforeSeal == w.pc = "failed" /\ w.interrupted = "wait" /\ ~disk.uncertain /\ evidence.ack < w.done
ExactFull == Active.used = Limit
BothBoundaries == w.pc = "wait" /\ Active.used + Current.cost > Limit /\ NextDay > Active.day
DateOnly == w.pc = "wait" /\ Active.used + Current.cost <= Limit /\ NextDay > Active.day
SizeOnly == w.pc = "wait" /\ Active.used + Current.cost > Limit /\ NextDay = Active.day
RetagEmpty == w.pc = "fact" /\ Len(disk.parts) = 1 /\ Len(Active.rows) = 0 /\ Active.day = 1
ReplayBoundary == w.pc = "jpeg" /\ Replay /\ Current.day > Active.day
ClockReversal == w.pc = "publish" /\ ~Replay /\ Current.day < Active.day
CrashBeforeHeader == w.pc = "crashed" /\ disk.catalog = "reserved" /\ Len(disk.parts) = Len(disk.prefix)
CrashAfterHeader == w.pc = "crashed" /\ disk.catalog = "reserved" /\ Len(disk.parts) > Len(disk.prefix)
CrashAfterRegistration == w.pc = "crashed" /\ w.interrupted = "jpeg" /\ Len(disk.parts) > w.before
RecoveryWithoutHeader == w.pc = "recovered" /\ w.interrupted = "reserved"
RecoveryWithHeader == w.pc = "recovered" /\ w.interrupted = "header"
RecoveryWithReceipt == w.pc = "recovered" /\ w.interrupted = "jpeg" /\ Len(disk.parts) > w.before
UncertainFailure == w.pc = "failed" /\ disk.uncertain
OversizeRejected == w.pc = "failed" /\ w.done = 0 /\ ~disk.uncertain
====

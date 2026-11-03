---------------- MODULE FactAdmissionPipeline ----------------
(* Adapted from agent-formal-verify/examples/tla-template/BoundedQueue.
   Target candidate (2026-11-04), read before modelling:
   backend/FacilityData/spot_observation_queue.py, full lines1-1230 read;
   SHA256 3b8940a81854eaf15a5c8c80b6990d025601de21f3cf178724edac7749c058b3.
   Protocol: exception-frame cleanup100-113; shared service199-257;
   generations260-370; registration388-451; preparation453-544;
   snapshots555-600; file scratch680-708; close751-771;
   physical release786-810; native file loop1079-1230.
   backend/FacilityData/persistence_payload.py, full file read; detach215-264,
   preflight267-end, encoding92-104. SHA256
   39be7ae8c1133f094ffff25478c6f96a4b8fa15eef9b1aa3fb3be033646dd3f4.
   backend/FacilityData/drivers/spot_api.py integration inspected:
   owner254-304, submit3311-3339, drain3342-3401, refresh3853-3914,
   start4852-4902 and stop4962-onward. SHA256
   f451eca1fc802b75f371913726be6408674272c2f80aaa340e00dc24b8fba69a.

   FROZEN INTENT before first TLC: ownership/count/source-character/byte
   conservation, reservation before encode/decode/file scratch, release of
   source refs before publication, FIFO shared admission and per-owner writes,
   original owner/key retention, registered work after seal, pending/active
   drain and physical-release barriers, native-future cancellation isolation,
   timeout/failure retention and restart gate. Safety and liveness are separate
   matrix sections; healthy, tight, rejected and service-fatal paths are distinct.
   No property may be weakened to turn a real counterexample into a pass.
   Historical-state correction: the model-only46-state FailureRetention failure
   in pipeline-root-r1/safety-small_sealed-close_items_2.log (SHA256
   f7ed8b15a862f3ad7e9abc084e0560169419cd1108e69ab35a0172c00d8422d1)
   conflated an old live owner's rejection counters with _RetiredFactGeneration's
   immutable public snapshot. PublicErrors below projects archived errors; the
   live ledger can still record a late sealed refusal on a previously held owner.
   Archive preservation compares public evidence to its call-time capture and
   mutations restore the conflation. Current resource/close/release gates remain.
   Stale-quota extension: NoStalePreflightRejection was frozen before changing
   PreflightLimit to the actual whole-limit argument471-472. It forbids a limit
   refusal in the unlocked preflight when the input's own dimensions fit the
   global limit and the live encoding workspace also fits after credits return.
   The old cached-quota model failed in39states/38transitions, with the full-return
   preflight witness reachable in46states and the corresponding accepted state
   unreachable. Immutable root evidence: 7.4-fact-preflight-snapshot-r1/
   pipeline-red-root-r1/matrix.log SHA256
   77f35ec259b9ae5bddaf43263768cbc135eeca4c3deb7a5da6d5b24ba16ac95f.
   The same old2920 source was reproduced by the native2Mi-character/12MiB
   returned-writer-lease regression. The existing live workspace guard remains
   unchanged at479-482 and in ReserveEncoding. No quota/capacity was increased.

   Bounds/assumptions: Items0..5; Generations1..2; exactly ONE shared admission
   service and one file worker per created owner (not a configurable worker pool).
   Capacity1/2/256 and scaled byte/character dimensions exercise independent
   count/source/workspace/decode boundaries; a shipped16MiB run is also present.
   Generation switch is offered after SwitchAt registrations/attempts; old-owner
   close targets owner1, all-owner close targets every currently created owner.
   CloseAt selects the earliest offered close boundary, not a forced instant.
   Callers cease new destination creation after all-owner close. One finite
   producer detaches before register; unregistered caller-owned temporaries are
   OUTSIDE the shared ledger. Detach is assumed to preserve immutable contents;
   exact JSON sizing/Unicode/containers are verified elsewhere, not by this model.
   Minimum, text, payload and decoded sizes are fixed per item and source-free
   encoding returns exactly preflight bytes. Identity is symbolic item index.
   One file scratch call abstracts potentially nested finite writer reservations;
   all use the SAME ledger. File initialization/identity/spool recovery are healthy
   and finite here; existing separate models/native checks cover their internals.
   Failed writes are explicit completed failures, not successful delivery.
   Submit's temporary source alias is deleted before registration scheduling428;
   admission event/byte aliases are cleared under publication lock496-499; returned
   fact-row/decoded aliases clear before file refund1215. These symbolic reference
   owners are also challenged by mutations; exact CPython lifetimes are native
   weak-reference evidence, not a general theorem of the language/allocator.
   FailMode1 preflight/2 encode/3 write injects an ordinary failure at FailAt;
   FailMode4 simulates a BaseException in Future result callback: the outer
   service records failure and retains unprocessed sources, never restarts.
   FailMode5 is an UNEXPECTED nested encoder exception; the candidate now clears
   owned traceback chains inside _complete_admission and leaves handlers before
   refund. The af296f predecessor's refund-before-outer-catch-exit17-state failure
   was reproduced natively and is retained as a mutation of this repair.
   FailMode6 injects queue.Full before publication; equal shipped queue/budget
   capacities otherwise make this impossible. It checks failure cleanup only.
   Liveness for registered work is deliberately conditional on no fatal service
   failure; no clean drain/release/restart is allowed after that service failure.
   Only the cancellation of a waiter is modelled: native Future is RUNNING before
   submit returns, so cancel cannot stop it (async callers additionally shield).
   A close timeout is an arbitrary finite deadline expiry, not elapsed time;
   caller evidence is retained separately from later native completion/reaping.

   Each state-changing shared RLock section has explicit acquire and release;
   unlocked detach/preflight/encode/ref-drop/notification/decode/write are separate
   phases. queue.Queue's internal get/put/notify are atomic abstractions. Wait pcs
   are left only by timed wake/signal or an unfair spurious wake, then a poll
   rereads state. Since real gets use .05s timeouts, lost notification alone does
   not imply permanent sleep; suppressing all wakeups does violate liveness.
   Read-only status/probe polling is collapsed; scheduler fairness covers finite
   native calls and acquiring short locks, not Python wall time/GIL/RSS limits.
   No fairness on user cancel/restart/release choices or spurious wakeups.
   No lock-owner/frame split is needed in the ordinary Python with-RLock subset:
   context-manager unwind releases it. Allocations under locks include Thread,
   tuple/dict/queue nodes, Future state, bookkeeping integers and event/result
   records; ordinary exceptions are assumed to unwind correctly. OOM, failed
   Thread.start, asynchronous process termination, hostile foreign callbacks
   other than the explicit FailMode4, arbitrary objects carried in exception args,
   and failure inside ledger cleanup/logging
   are excluded. There is no exit()/longjmp under the target mutex.
   These assumptions bound a protocol model, not an implementation proof. *)
EXTENDS Naturals, Integers, Sequences, FiniteSets, TLC

CONSTANTS Items, Generations, Capacity, Limit, SizeMode, SwitchAt,
          CloseKind, CloseAt, Cancel, FailMode, FailAt
ASSUME /\ Items \in 0..5 /\ Generations \in 1..2 /\ Capacity \in Nat \ {0}
       /\ Limit \in Nat \ {0} /\ SizeMode \in 0..3 /\ SwitchAt \in 0..Items
       /\ CloseKind \in 0..2 /\ CloseAt \in 0..Items /\ Cancel \in BOOLEAN
       /\ FailMode \in 0..6 /\ FailAt \subseteq 1..Items

Ids == 1..Items
Gens == 1..Generations
Minimum(i) == IF SizeMode=3 THEN 2 ELSE 1
Payload(i) == CASE SizeMode=0 -> 1 [] SizeMode=2 -> 3 [] OTHER -> 2
Text(i) == IF SizeMode=0 THEN 1 ELSE 2
Decoded(i) == 1
Workspace(i) == IF 2*Text(i)>Payload(i)+Text(i) THEN 2*Text(i) ELSE Payload(i)+Text(i)
OwnPreflightSize(i) == Payload(i)+Text(i)
Scratch == 1
RECURSIVE Sum(_, _)
Sum(S,f) == IF S={} THEN 0 ELSE LET x == CHOOSE y \in S: TRUE IN f[x]+Sum(S\{x},f)
Elements(q) == {q[n]: n \in 1..Len(q)}
Increasing(q) == \A a,b \in 1..Len(q): a<b => q[a]<q[b]
TakeAdmission(q) == [item |-> Head(q), rest |-> Tail(q)]

VARIABLES producer, admission, files, control, events, ledger,
          rawQ, fileQ, published, delivered, lock
workers == <<admission,files>>
queues == <<rawQ,fileQ,published,delivered>>
accounting == <<events,ledger>>
vars == <<producer,workers,control,accounting,queues,lock>>

Init ==
 /\ producer=[pc |-> "begin", next |-> 1, owner |-> 1, valid |-> TRUE]
 /\ admission=[pc |-> "stopped", item |-> 0, active |-> FALSE, alive |-> FALSE,
                failed |-> FALSE, stop |-> FALSE, available |-> 0,
                reason |-> "none", fatal |-> FALSE, latePublication |-> FALSE, logRemaining |-> {}]
 /\ files=[g \in Gens |-> [pc |-> IF g=1 THEN "poll" ELSE "unborn",
                            item |-> 0, alive |-> g=1, extra |-> 0, bad |-> FALSE]]
 /\ control=[current |-> 1, sealed |-> [g \in Gens |-> FALSE],
               stop |-> [g \in Gens |-> FALSE], released |-> [g \in Gens |-> FALSE],
               releaseFailedAt |-> [g \in Gens |-> FALSE], releaseErrorAt |-> [g \in Gens |-> FALSE],
               archivedErrors |-> [g \in Gens |-> FALSE],
               closeFailureKnown |-> FALSE,
               op |-> "none", target |-> 0, closeTarget |-> 0, close |-> "idle", response |-> "none",
               timeoutRecord |-> FALSE, everTimeout |-> FALSE,
               allClosing |-> FALSE, restarted |-> FALSE, restartTried |-> FALSE,
               restartDenied |-> FALSE]
 /\ events=[i \in Ids |-> [stage |-> "new", registered |-> FALSE,
                            owner |-> 0, boundOwner |-> 0, key |-> i,
                            source |-> FALSE, sourceLease |-> FALSE,
                            count |-> FALSE, bytes |-> 0, payload |-> FALSE,
                            native |-> "none", future |-> "new",
                            cancelled |-> FALSE, bad |-> FALSE, traceback |-> FALSE,
                            admissionRef |-> FALSE, storedRef |-> FALSE]]
 /\ ledger=[count |-> 0, chars |-> 0, bytes |-> 0,
              preparing |-> [g \in Gens |-> 0], accepted |-> [g \in Gens |-> 0],
              completed |-> [g \in Gens |-> 0], errors |-> [g \in Gens |-> FALSE]]
 /\ rawQ = <<>> /\ fileQ=[g \in Gens |-> <<>>]
 /\ published = <<>> /\ delivered=[g \in Gens |-> <<>>] /\ lock=0

Created == 1..control.current
\* available is an observer-only free-space snapshot used by the regression
\* witnesses/mutation. The current source does not cache it or size against it.
PreflightLimit == Limit
RefuseSealed(i,checkSeal) == checkSeal /\ control.sealed[events[i].owner]
Pending(g) == ledger.preparing[g]+ledger.accepted[g]-ledger.completed[g]
Active(g) == admission.active /\ admission.item#0 /\ events[admission.item].boundOwner=g
Owned(g) == {i \in Ids: events[i].boundOwner=g /\ events[i].count}
SourceOwned(g) == {i \in Ids: events[i].boundOwner=g /\ events[i].sourceLease}
BytesOf(g) == Sum({i \in Ids: events[i].boundOwner=g},[i \in Ids |-> events[i].bytes])+files[g].extra
PublicErrors(g) == IF control.released[g] THEN control.archivedErrors[g] ELSE ledger.errors[g]
CleanDrain(g) == Pending(g)=0 /\ ~PublicErrors(g) /\ ~Active(g) /\ (~admission.failed \/ control.released[g])
ReleaseReady(g) == Pending(g)=0 /\ ~Active(g) /\ ~admission.failed /\ BytesOf(g)=0
FileCanStop(g) == IF control.stop[g] THEN Pending(g)=0 /\ ~Active(g)
                 ELSE control.sealed[g] /\ ReleaseReady(g)
AllStopRequested == control.allClosing
NativeStopped == ~admission.alive /\ \A g \in Created: ~files[g].alive
CloseClean == NativeStopped /\ \A g \in Created: CleanDrain(g)
CanRegister == /\ ~control.sealed[producer.owner] /\ ~admission.failed /\ ~admission.stop
               /\ producer.valid /\ ledger.count<Capacity
               /\ ledger.chars+Minimum(producer.next)<=Limit

ProducerBegin == /\ producer.pc="begin"
                 /\ producer'=IF producer.next>Items THEN [producer EXCEPT !.pc="done"]
                     ELSE [producer EXCEPT !.pc="detach", !.owner=control.current]
                 /\ UNCHANGED <<workers,control,accounting,queues,lock>>
Detach == /\ producer.pc="detach"
          /\ producer'=[producer EXCEPT !.pc="acquire", !.valid=(2*Minimum(producer.next)<=Limit)]
          /\ UNCHANGED <<workers,control,accounting,queues,lock>>
ProducerAcquire == /\ producer.pc="acquire" /\ lock=0 /\ lock'=2
                   /\ producer'=[producer EXCEPT !.pc="register"]
                   /\ UNCHANGED <<workers,control,accounting,queues>>
Register ==
 /\ producer.pc="register" /\ lock=2 /\ lock'=0
 /\ LET i==producer.next g==producer.owner IN
    /\ IF CanRegister
       THEN /\ events'=[events EXCEPT ![i].stage="raw", ![i].registered=TRUE,
                         ![i].owner=g, ![i].boundOwner=g, ![i].source=TRUE,
                         ![i].sourceLease=TRUE, ![i].count=TRUE, ![i].future="running"]
            /\ ledger'=[ledger EXCEPT !.count=@+1, !.chars=@+Minimum(i), !.preparing[g]=@+1]
            /\ rawQ'=Append(rawQ,i)
            /\ admission'=IF admission.alive THEN admission ELSE
                  [admission EXCEPT !.alive=TRUE, !.pc="poll", !.stop=FALSE]
       ELSE /\ events'=[events EXCEPT ![i].stage="terminal", ![i].owner=g,
                         ![i].boundOwner=g, ![i].future="done", ![i].native="refused", ![i].bad=TRUE]
            /\ ledger'=[ledger EXCEPT !.errors[g]=TRUE]
            /\ UNCHANGED <<rawQ,admission>>
 /\ producer'=[producer EXCEPT !.next=@+1, !.pc="begin"]
 /\ UNCHANGED <<files,control,fileQ,published,delivered>>

AdmissionWake == /\ admission.pc="wait" /\ admission'=[admission EXCEPT !.pc="poll"]
                 /\ UNCHANGED <<producer,files,control,accounting,queues,lock>>
SpuriousAdmissionWake == AdmissionWake
AdmissionPoll ==
 /\ admission.pc="poll"
 /\ IF Len(rawQ)>0
    THEN /\ admission'=[admission EXCEPT !.item=TakeAdmission(rawQ).item, !.pc="startAcquire", !.fatal=FALSE]
         /\ rawQ'=TakeAdmission(rawQ).rest
    ELSE /\ admission'=[admission EXCEPT !.pc=IF admission.stop THEN "stopped" ELSE "wait",
                                         !.alive=~admission.stop]
         /\ UNCHANGED rawQ
 /\ UNCHANGED <<producer,files,control,accounting,fileQ,published,delivered,lock>>
AdmissionAcquire ==
 /\ admission.pc \in {"startAcquire","snapshotAcquire","reserveAcquire","publishAcquire",
                       "recordAcquire","rejectAcquire","unexpectedAcquire","clearAcquire","failureAcquire",
                       "logFailureAcquire"}
 /\ lock=0 /\ lock'=1
 /\ admission'=[admission EXCEPT !.pc=CASE @="startAcquire" -> "start"
     [] @="snapshotAcquire" -> "snapshot" [] @="reserveAcquire" -> "reserve"
     [] @="publishAcquire" -> "publish" [] @="recordAcquire" -> "record"
     [] @="rejectAcquire" -> "reject" [] @="unexpectedAcquire" -> "unexpected"
     [] @="clearAcquire" -> "clear" [] @="logFailureAcquire" -> "logFailure" [] OTHER -> "failure"]
 /\ UNCHANGED <<producer,files,control,accounting,queues>>
AdmissionStart == /\ admission.pc="start" /\ lock=1 /\ lock'=0
                  /\ admission'=[admission EXCEPT !.active=TRUE, !.pc="snapshotAcquire"]
                  /\ events'=[events EXCEPT ![admission.item].stage="preflight"]
                  /\ UNCHANGED <<producer,files,control,ledger,queues>>
AdmissionSnapshot ==
 /\ admission.pc="snapshot" /\ lock=1 /\ lock'=0
 /\ LET refusal==RefuseSealed(admission.item,FALSE) i==admission.item IN
    /\ admission'=[admission EXCEPT !.available=Limit-ledger.bytes,
           !.pc=IF refusal THEN "dropRejected" ELSE "preflight",
           !.reason=IF refusal THEN "closed" ELSE "none"]
    /\ IF refusal
       THEN /\ events'=[events EXCEPT ![i].native="closed", ![i].bad=TRUE]
            /\ ledger'=[ledger EXCEPT !.errors[events[i].owner]=TRUE]
       ELSE UNCHANGED accounting
 /\ UNCHANGED <<producer,files,control,queues>>
Preflight ==
 /\ admission.pc="preflight"
 /\ LET i==admission.item failed==(FailMode=1 /\ i \in FailAt) \/ OwnPreflightSize(i)>PreflightLimit IN
    /\ admission'=[admission EXCEPT
       !.reason=IF FailMode=1 /\ i \in FailAt THEN "invalid"
                 ELSE IF OwnPreflightSize(i)>PreflightLimit THEN "limit" ELSE "none",
       !.pc=IF failed THEN "catchFailure" ELSE "reserveAcquire"]
    /\ events'=[events EXCEPT ![i].traceback=failed]
 /\ UNCHANGED <<producer,files,control,ledger,queues,lock>>
ReserveEncoding ==
 /\ admission.pc="reserve" /\ lock=1 /\ lock'=0
 /\ LET i==admission.item IN
    IF ledger.bytes+Workspace(i)<=Limit
    THEN /\ ledger'=[ledger EXCEPT !.bytes=@+Workspace(i)]
         /\ events'=[events EXCEPT ![i].bytes=Workspace(i), ![i].stage="reserved"]
         /\ admission'=[admission EXCEPT !.pc="encode"]
    ELSE /\ admission'=[admission EXCEPT !.reason="limit", !.pc="dropRejected"]
         /\ events'=[events EXCEPT ![i].native="limit", ![i].bad=TRUE]
         /\ ledger'=[ledger EXCEPT !.errors[events[i].owner]=TRUE]
 /\ UNCHANGED <<producer,files,control,queues>>
Encode ==
 /\ admission.pc="encode"
 /\ LET i==admission.item IN
    /\ admission'=[admission EXCEPT !.pc=IF FailMode \in {2,5} /\ i \in FailAt THEN "catchFailure" ELSE "dropSource",
                     !.reason=IF FailMode \in {2,5} /\ i \in FailAt THEN "invalid" ELSE "none"]
    /\ events'=[events EXCEPT ![i].payload=TRUE, ![i].admissionRef=TRUE, ![i].stage="encoded",
                              ![i].traceback=(FailMode \in {2,5} /\ i \in FailAt)]
 /\ UNCHANGED <<producer,files,control,ledger,queues,lock>>
DropSource == /\ admission.pc="dropSource"
              /\ events'=[events EXCEPT ![admission.item].source=FALSE, ![admission.item].stage="sourceReleased"]
              /\ admission'=[admission EXCEPT !.pc="publishAcquire"]
              /\ UNCHANGED <<producer,files,control,ledger,queues,lock>>
Publish ==
 /\ admission.pc="publish" /\ lock=1 /\ lock'=0
 /\ LET i==admission.item g==events[i].owner IN
    IF FailMode=6 /\ i \in FailAt
    THEN /\ events'=[events EXCEPT ![i].traceback=TRUE]
         /\ admission'=[admission EXCEPT !.reason="queuefull", !.pc="catchFailure"]
         /\ UNCHANGED <<ledger,fileQ,published>>
    ELSE /\ fileQ'=[fileQ EXCEPT ![g]=Append(@,i)] /\ published'=Append(published,i)
         /\ events'=[events EXCEPT ![i].stage="queued", ![i].sourceLease=FALSE, ![i].admissionRef=FALSE,
                              ![i].bytes=Payload(i), ![i].native="accepted", ![i].owner=events[i].owner]
         /\ ledger'=[ledger EXCEPT !.chars=@-Minimum(i), !.preparing[g]=@-1,
                              !.accepted[g]=@+1, !.bytes=@+Payload(i)-Workspace(i)]
         /\ admission'=[admission EXCEPT !.pc="returnPrepared", !.latePublication=control.sealed[events[admission.item].owner]]
 /\ UNCHANGED <<producer,files,control,rawQ,delivered>>
CatchFailure == /\ admission.pc="catchFailure"
                 /\ events'=[events EXCEPT ![admission.item].traceback=FALSE]
                 /\ admission'=[admission EXCEPT !.pc="recordAcquire"]
                 /\ UNCHANGED <<producer,files,control,ledger,queues,lock>>
RecordRejection ==
 /\ admission.pc="record" /\ lock=1 /\ lock'=0
 /\ LET i==admission.item g==events[i].owner IN
    /\ events'=[events EXCEPT ![i].native=admission.reason, ![i].bad=TRUE]
    /\ ledger'=[ledger EXCEPT !.errors[g]=TRUE]
 /\ admission'=[admission EXCEPT !.pc="dropRejected"]
 /\ UNCHANGED <<producer,files,control,queues>>
DropRejected == /\ admission.pc="dropRejected"
                /\ events'=[events EXCEPT ![admission.item].source=FALSE,
                              ![admission.item].payload=FALSE, ![admission.item].admissionRef=FALSE,
                              ![admission.item].stage="rejectCleanup"]
                /\ admission'=[admission EXCEPT !.pc="rejectAcquire"]
                /\ UNCHANGED <<producer,files,control,ledger,queues,lock>>
Reject ==
 /\ admission.pc="reject" /\ lock=1 /\ lock'=0
 /\ LET i==admission.item g==events[i].owner IN
    /\ ledger'=[ledger EXCEPT !.count=@-1, !.chars=@-Minimum(i), !.bytes=@-events[i].bytes,
                              !.preparing[g]=@-1]
    /\ events'=[events EXCEPT ![i].stage="terminal", ![i].sourceLease=FALSE,
                              ![i].count=FALSE, ![i].bytes=0]
 /\ admission'=[admission EXCEPT !.pc=IF FailMode=5 /\ admission.item \in FailAt
                                                THEN "unexpectedAcquire" ELSE "returnPrepared"]
 /\ UNCHANGED <<producer,files,control,queues>>
RecordUnexpected == /\ admission.pc="unexpected" /\ lock=1 /\ lock'=0
                     /\ ledger'=[ledger EXCEPT !.errors[events[admission.item].owner]=TRUE]
                     /\ admission'=[admission EXCEPT !.pc="returnPrepared"]
                     /\ UNCHANGED <<producer,files,control,events,queues>>
ReturnPrepared == /\ admission.pc="returnPrepared"
                  /\ events'=[events EXCEPT ![admission.item].admissionRef=FALSE]
                  /\ admission'=[admission EXCEPT !.pc="notify"]
                  /\ UNCHANGED <<producer,files,control,ledger,queues,lock>>
Notify ==
 /\ admission.pc="notify"
 /\ events'=[events EXCEPT ![admission.item].future="done", ![admission.item].traceback=FALSE]
 /\ admission'=[admission EXCEPT !.pc="clearAcquire", !.fatal=(FailMode=4 /\ admission.item \in FailAt)]
 /\ UNCHANGED <<producer,files,control,ledger,queues,lock>>
ClearActive == /\ admission.pc="clear" /\ lock=1 /\ lock'=0
               /\ admission'=[admission EXCEPT !.active=FALSE, !.item=0, !.latePublication=FALSE,
                                !.pc=IF admission.fatal THEN "failureAcquire" ELSE "poll"]
               /\ UNCHANGED <<producer,files,control,accounting,queues>>
ServiceFailure == /\ admission.pc="failure" /\ lock=1 /\ lock'=0
                  /\ admission'=[admission EXCEPT !.failed=TRUE, !.pc="failureLog",
                                   !.logRemaining={g \in Created: ~control.released[g]}]
                  /\ UNCHANGED <<producer,files,control,accounting,queues>>
SelectFailureLog ==
 /\ admission.pc="failureLog"
 /\ admission'=[admission EXCEPT !.pc=IF admission.logRemaining={} THEN "stopped" ELSE "logFailureAcquire",
                                  !.alive=admission.logRemaining#{}]
 /\ UNCHANGED <<producer,files,control,accounting,queues,lock>>
LogServiceFailure ==
 /\ admission.pc="logFailure" /\ lock=1 /\ lock'=0
 /\ LET g==CHOOSE h \in admission.logRemaining: \A other \in admission.logRemaining: h<=other IN
    /\ ledger'=[ledger EXCEPT !.errors[g]=TRUE]
    /\ admission'=[admission EXCEPT !.logRemaining=@\{g}, !.pc="failureLogging"]
 /\ UNCHANGED <<producer,files,control,events,queues>>
AfterFailureLog == /\ admission.pc="failureLogging"
                   /\ admission'=[admission EXCEPT !.pc="failureLog"]
                   /\ UNCHANGED <<producer,files,control,accounting,queues,lock>>

FileWake(g) == /\ files[g].pc="wait" /\ files'=[files EXCEPT ![g].pc="poll"]
               /\ UNCHANGED <<producer,admission,control,accounting,queues,lock>>
SpuriousFileWake(g) == FileWake(g)
FilePoll(g) ==
 /\ files[g].pc="poll"
 /\ IF Len(fileQ[g])>0
    THEN /\ files'=[files EXCEPT ![g].item=Head(fileQ[g]), ![g].pc="startAcquire", ![g].bad=FALSE]
         /\ fileQ'=[fileQ EXCEPT ![g]=Tail(@)]
    ELSE /\ files'=[files EXCEPT ![g].pc=IF FileCanStop(g)
                                              THEN "stopped" ELSE "wait",
                                  ![g].alive=~FileCanStop(g)]
         /\ UNCHANGED fileQ
 /\ UNCHANGED <<producer,admission,control,accounting,rawQ,published,delivered,lock>>
FileAcquire(g) ==
 /\ files[g].pc \in {"startAcquire","decodeAcquire","resizeAcquire","scratchAcquire","refundAcquire","finishAcquire"}
 /\ lock=0 /\ lock'=g+3
 /\ files'=[files EXCEPT ![g].pc=CASE @="startAcquire" -> "start"
     [] @="decodeAcquire" -> "decodeReserve" [] @="resizeAcquire" -> "resize"
     [] @="scratchAcquire" -> "scratch" [] @="refundAcquire" -> "refund" [] OTHER -> "finish"]
 /\ UNCHANGED <<producer,admission,control,accounting,queues>>
FileStart(g) == /\ files[g].pc="start" /\ lock=g+3 /\ lock'=0
                /\ files'=[files EXCEPT ![g].pc="decodeAcquire"]
                /\ events'=[events EXCEPT ![files[g].item].stage="fileHeld"]
                /\ UNCHANGED <<producer,admission,control,ledger,queues>>
ReserveDecode(g) ==
 /\ files[g].pc="decodeReserve" /\ lock=g+3 /\ lock'=0
 /\ LET i==files[g].item IN
    IF ledger.bytes+2*Text(i)<=Limit
    THEN /\ ledger'=[ledger EXCEPT !.bytes=@+2*Text(i)]
         /\ events'=[events EXCEPT ![i].bytes=@+2*Text(i), ![i].stage="decoding"]
         /\ files'=[files EXCEPT ![g].pc="decode"]
    ELSE /\ ledger'=[ledger EXCEPT !.errors[g]=TRUE]
         /\ events'=[events EXCEPT ![i].bad=TRUE, ![i].stage="fileError"]
         /\ files'=[files EXCEPT ![g].bad=TRUE, ![g].pc="drop"]
 /\ UNCHANGED <<producer,admission,control,queues>>
Decode(g) == /\ files[g].pc="decode" /\ files'=[files EXCEPT ![g].pc="resizeAcquire"]
             /\ UNCHANGED <<producer,admission,control,accounting,queues,lock>>
ResizeDecoded(g) ==
 /\ files[g].pc="resize" /\ lock=g+3 /\ lock'=0
 /\ LET i==files[g].item IN
    /\ ledger'=[ledger EXCEPT !.bytes=@+Decoded(i)-2*Text(i)]
    /\ events'=[events EXCEPT ![i].bytes=@+Decoded(i)-2*Text(i), ![i].stage="decoded"]
 /\ files'=[files EXCEPT ![g].pc="scratchAcquire"]
 /\ UNCHANGED <<producer,admission,control,queues>>
ReserveScratch(g) ==
 /\ files[g].pc="scratch" /\ lock=g+3 /\ lock'=0
 /\ LET i==files[g].item IN
    IF ledger.bytes+Scratch<=Limit
    THEN /\ ledger'=[ledger EXCEPT !.bytes=@+Scratch]
         /\ files'=[files EXCEPT ![g].extra=Scratch, ![g].pc="io"]
         /\ events'=[events EXCEPT ![i].stage="writing"]
    ELSE /\ ledger'=[ledger EXCEPT !.errors[g]=TRUE]
         /\ events'=[events EXCEPT ![i].bad=TRUE, ![i].stage="fileError"]
         /\ files'=[files EXCEPT ![g].bad=TRUE, ![g].pc="drop"]
 /\ UNCHANGED <<producer,admission,control,queues>>
FileIO(g) == /\ files[g].pc="io"
             /\ files'=[files EXCEPT ![g].pc="refundAcquire", ![g].bad=(FailMode=3 /\ files[g].item \in FailAt)]
             /\ events'=[events EXCEPT ![files[g].item].storedRef=~(FailMode=3 /\ files[g].item \in FailAt)]
             /\ UNCHANGED <<producer,admission,control,ledger,queues,lock>>
RefundScratch(g) ==
 /\ files[g].pc="refund" /\ lock=g+3 /\ lock'=0
 /\ ledger'=[ledger EXCEPT !.bytes=@-files[g].extra, !.errors[g]=@ \/ files[g].bad]
 /\ events'=[events EXCEPT ![files[g].item].bad=@ \/ files[g].bad]
 /\ files'=[files EXCEPT ![g].extra=0, ![g].pc="drop"]
 /\ UNCHANGED <<producer,admission,control,queues>>
DropFile(g) == /\ files[g].pc="drop"
               /\ events'=[events EXCEPT ![files[g].item].payload=FALSE, ![files[g].item].storedRef=FALSE,
                                         ![files[g].item].stage="fileCleanup"]
               /\ files'=[files EXCEPT ![g].pc="finishAcquire"]
               /\ UNCHANGED <<producer,admission,control,ledger,queues,lock>>
FinishFile(g) ==
 /\ files[g].pc="finish" /\ lock=g+3 /\ lock'=0
 /\ LET i==files[g].item IN
    /\ ledger'=[ledger EXCEPT !.count=@-1, !.bytes=@-events[i].bytes, !.completed[g]=@+1]
    /\ events'=[events EXCEPT ![i].count=FALSE, ![i].bytes=0, ![i].stage="terminal"]
    /\ delivered'=[delivered EXCEPT ![g]=Append(@,i)]
 /\ files'=[files EXCEPT ![g].item=0, ![g].pc="poll"]
 /\ UNCHANGED <<producer,admission,control,rawQ,fileQ,published>>

SwitchAcquire ==
 /\ Generations=2 /\ control.current=1 /\ ~control.allClosing
 /\ producer.next=SwitchAt+1 /\ producer.pc="begin"
 /\ control.op="none" /\ lock=0 /\ lock'=3
 /\ control'=[control EXCEPT !.op="switch"]
 /\ UNCHANGED <<producer,workers,accounting,queues>>
SwitchGeneration == /\ control.op="switch" /\ lock=3 /\ lock'=0
                    /\ control'=[control EXCEPT !.current=2, !.sealed[1]=TRUE, !.op="none"]
                    /\ files'=[files EXCEPT ![2].pc="poll", ![2].alive=TRUE]
                    /\ UNCHANGED <<producer,admission,accounting,queues>>
CloseEligible == CloseKind#0 /\ control.close="idle" /\ producer.next>CloseAt
                 /\ (CloseKind=2 \/ control.current=Generations)
CloseAcquire == /\ CloseEligible /\ control.op="none" /\ lock=0 /\ lock'=3
                 /\ control'=[control EXCEPT !.op="close", !.close="locking",
                                  !.target=IF CloseKind=1 THEN 1 ELSE control.current,
                                  !.closeTarget=IF CloseKind=1 THEN 1 ELSE control.current]
                 /\ UNCHANGED <<producer,workers,accounting,queues>>
CloseSet ==
 /\ control.op="close" /\ lock=3 /\ lock'=0
 /\ control'=[control EXCEPT !.sealed=[g \in Gens |-> @ [g] \/ g<=control.target],
                !.stop=[g \in Gens |-> @ [g] \/ g<=control.target],
                !.allClosing=(control.target=control.current), !.op="none", !.close="join"]
 /\ admission'=[admission EXCEPT !.stop=IF control.target=control.current THEN TRUE ELSE @]
 /\ UNCHANGED <<producer,files,accounting,queues>>
CloseReturn ==
 /\ control.close="join"
 /\ LET outstanding==(\E g \in 1..control.closeTarget: files[g].alive)
                     \/ (control.closeTarget=control.current /\ admission.alive)
        clean==~outstanding /\ (\A g \in 1..control.closeTarget: CleanDrain(g)) IN
    control'=[control EXCEPT !.close="done", !.response=IF clean THEN "true" ELSE "false",
                 !.closeFailureKnown=admission.failed /\ (\E g \in 1..control.closeTarget: ~control.released[g]),
                 !.timeoutRecord=@ \/ outstanding, !.everTimeout=@ \/ outstanding]
 /\ UNCHANGED <<producer,workers,accounting,queues,lock>>
ReleaseAcquire(g) == /\ g \in Created /\ control.sealed[g] /\ ~control.released[g]
                     /\ ~files[g].alive /\ ReleaseReady(g)
                     /\ control.op="none" /\ lock=0 /\ lock'=3
                     /\ control'=[control EXCEPT !.op="release", !.target=g]
                     /\ UNCHANGED <<producer,workers,accounting,queues>>
ReleaseOwner == /\ control.op="release" /\ lock=3 /\ lock'=0
                /\ control'=[control EXCEPT !.released[control.target]=TRUE,
                                 !.releaseFailedAt[control.target]=admission.failed,
                                 !.archivedErrors[control.target]=ledger.errors[control.target],
                                 !.releaseErrorAt[control.target]=ledger.errors[control.target], !.op="none"]
                /\ UNCHANGED <<producer,workers,accounting,queues>>
RestartAcquire == /\ control.allClosing /\ control.close="done" /\ ~control.restartTried
                   /\ control.op="none" /\ lock=0 /\ lock'=3
                   /\ control'=[control EXCEPT !.op="restart"]
                   /\ UNCHANGED <<producer,workers,accounting,queues>>
RestartGate == /\ control.op="restart" /\ lock=3 /\ lock'=0
               /\ control'=[control EXCEPT !.restartTried=TRUE, !.restarted=CloseClean,
                                !.restartDenied=~CloseClean, !.op="none"]
               /\ UNCHANGED <<producer,workers,accounting,queues>>
CancelWaiter(i) == /\ Cancel /\ events[i].registered /\ ~events[i].cancelled
                   /\ events'=[events EXCEPT ![i].cancelled=TRUE]
                   /\ UNCHANGED <<producer,workers,control,ledger,queues,lock>>

ProducerStep == ProducerBegin \/ Detach \/ ProducerAcquire \/ Register
AdmissionStep == AdmissionWake \/ AdmissionPoll \/ AdmissionAcquire \/ AdmissionStart
                 \/ AdmissionSnapshot \/ Preflight \/ ReserveEncoding \/ Encode \/ DropSource
                 \/ Publish \/ CatchFailure \/ RecordRejection \/ DropRejected \/ Reject
                 \/ RecordUnexpected \/ ReturnPrepared \/ Notify \/ ClearActive \/ ServiceFailure
                 \/ SelectFailureLog \/ LogServiceFailure \/ AfterFailureLog
FileStep(g) == FileWake(g) \/ FilePoll(g) \/ FileAcquire(g) \/ FileStart(g) \/ ReserveDecode(g)
               \/ Decode(g) \/ ResizeDecoded(g) \/ ReserveScratch(g) \/ FileIO(g)
               \/ RefundScratch(g) \/ DropFile(g) \/ FinishFile(g)
ControlFinish == SwitchGeneration \/ CloseSet \/ ReleaseOwner \/ RestartGate
TerminalIdle == producer.pc="done" /\ NativeStopped /\ control.op="none"
                /\ control.close \in {"idle","done"} /\ UNCHANGED vars
Next == ProducerStep \/ AdmissionStep \/ (\E g \in Gens: FileStep(g))
        \/ SwitchAcquire \/ CloseAcquire \/ ControlFinish \/ CloseReturn
        \/ (\E g \in Gens: ReleaseAcquire(g)) \/ RestartAcquire
        \/ (\E i \in Ids: CancelWaiter(i))
        \/ SpuriousAdmissionWake \/ (\E g \in Gens: SpuriousFileWake(g)) \/ TerminalIdle
Spec == Init /\ [][Next]_vars /\ WF_vars(ProducerStep) /\ WF_vars(AdmissionStep)
        /\ (\A g \in Gens: WF_vars(FileStep(g))) /\ WF_vars(ControlFinish)
        /\ WF_vars(CloseAcquire) /\ WF_vars(CloseReturn)
        /\ (Generations=2 => WF_vars(SwitchAcquire))

TypeOK == /\ lock \in 0..(Generations+3) /\ producer.next \in 1..(Items+1)
          /\ control.current \in Gens /\ ledger.count \in 0..Items
          /\ ledger.chars \in Nat /\ ledger.bytes \in Nat
          /\ admission.item \in 0..Items /\ rawQ \in Seq(Ids)
          /\ \A g \in Gens: /\ files[g].item \in 0..Items /\ files[g].extra \in Nat
                              /\ fileQ[g] \in Seq(Ids) /\ delivered[g] \in Seq(Ids)
                              /\ ledger.preparing[g] \in 0..Items
                              /\ ledger.accepted[g] \in 0..Items
                              /\ ledger.completed[g] \in 0..Items
          /\ \A i \in Ids: /\ events[i].owner \in 0..Generations
                            /\ events[i].boundOwner \in 0..Generations /\ events[i].bytes \in Nat
                            /\ events[i].future \in {"new","running","done","cancelled"}
                            /\ events[i].stage \in {"new","raw","preflight","reserved","encoded",
                                "sourceReleased","queued","rejectCleanup","fileHeld","decoding",
                                "decoded","writing","fileError","fileCleanup","terminal"}
LeaseAccounting ==
 /\ ledger.count=Cardinality({i \in Ids: events[i].count})
 /\ ledger.chars=Sum({i \in Ids: events[i].sourceLease},[i \in Ids |-> Minimum(i)])
 /\ ledger.bytes=Sum(Ids,[i \in Ids |-> events[i].bytes])+Sum(Gens,[g \in Gens |-> files[g].extra])
 /\ \A g \in Gens:
       /\ ledger.preparing[g]=Cardinality(SourceOwned(g))
       /\ Pending(g)=Cardinality(Owned(g))
       /\ ledger.accepted[g]=Cardinality({i \in Ids: events[i].boundOwner=g /\ events[i].native="accepted"})
       /\ ledger.completed[g]=Cardinality({i \in Ids: events[i].boundOwner=g /\ events[i].native="accepted"
                                                               /\ events[i].stage="terminal"})
AdmissionOwned == IF admission.item#0 /\ events[admission.item].sourceLease THEN {admission.item} ELSE {}
FileOwned == {files[g].item: g \in {h \in Gens: files[h].item#0}}
QueuedFiles == UNION {Elements(fileQ[g]): g \in Gens}
ResourceOwnership ==
 /\ {i \in Ids: events[i].count}=Elements(rawQ) \cup AdmissionOwned \cup QueuedFiles \cup FileOwned
 /\ ledger.count=Len(rawQ)+Cardinality(AdmissionOwned)
                     +Sum(Gens,[g \in Gens |-> Len(fileQ[g])])+Cardinality(FileOwned)
 /\ \A i \in Ids:
       /\ (events[i].source => events[i].sourceLease /\ events[i].count)
       /\ (events[i].traceback => events[i].sourceLease /\ events[i].count)
       /\ (events[i].admissionRef => events[i].count /\ events[i].bytes>=Payload(i))
       /\ (events[i].storedRef => events[i].count /\ events[i].bytes>=Decoded(i))
       /\ (events[i].payload => events[i].count /\ events[i].bytes>=Payload(i))
       /\ (events[i].stage="terminal" => ~events[i].source /\ ~events[i].payload /\ ~events[i].count
                    /\ ~events[i].sourceLease /\ events[i].bytes=0 /\ ~events[i].admissionRef /\ ~events[i].storedRef)
BudgetBounds == ledger.count<=Capacity /\ ledger.chars<=Limit /\ ledger.bytes<=Limit
NoStalePreflightRejection ==
 admission.item=0 \/ admission.pc#"catchFailure" \/ admission.reason#"limit"
 \/ events[admission.item].stage#"preflight"
 \/ OwnPreflightSize(admission.item)>Limit
 \/ ledger.bytes+Workspace(admission.item)>Limit
SourceRelease == \A i \in Ids: events[i].native="accepted" => ~events[i].source /\ ~events[i].sourceLease
SealedAdmission == \A i \in Ids: events[i].registered => events[i].native#"closed"
OwnerIdentity == \A i \in Ids: events[i].registered => events[i].owner=events[i].boundOwner /\ events[i].key=i
FIFOPublication == /\ Increasing(published) /\ Len(published)=Cardinality(Elements(published))
                   /\ \A g \in Gens: /\ Increasing(delivered[g])
                     /\ Elements(delivered[g]) \subseteq {i \in Elements(published): events[i].boundOwner=g}
DrainSafety == \A g \in Created: CleanDrain(g) => Owned(g)={} /\ SourceOwned(g)={}
                                            /\ BytesOf(g)=0 /\ ~Active(g)
                                            /\ (~admission.failed \/ control.released[g])
CloseResultSafety == control.response="true" =>
                       /\ \A g \in 1..control.closeTarget:
                              Owned(g)={} /\ SourceOwned(g)={} /\ BytesOf(g)=0
                              /\ ~Active(g) /\ ~files[g].alive /\ ~control.closeFailureKnown
                       /\ (control.closeTarget=control.current => ~admission.alive)
PhysicalReleaseSafety == \A g \in Created: control.released[g] => Owned(g)={} /\ SourceOwned(g)={}
                                  /\ BytesOf(g)=0 /\ ~Active(g) /\ ~files[g].alive /\ ~control.releaseFailedAt[g]
FutureIsolation == \A i \in Ids: events[i].registered =>
                     events[i].future \in {"running","done"}
                     /\ (events[i].native="none" => events[i].future="running")
FailureRetention == /\ control.everTimeout => control.timeoutRecord
                    /\ admission.failed /\ admission.pc="stopped" =>
                           \A g \in Created: ~control.released[g] => ledger.errors[g]
                    /\ \A g \in Created: control.released[g] => PublicErrors(g)=control.releaseErrorAt[g]
                    /\ \A i \in Ids: events[i].bad => ledger.errors[events[i].boundOwner]
RestartSafety == control.restarted => NativeStopped /\ ledger.count=0 /\ ledger.chars=0
                                      /\ ledger.bytes=0 /\ ~admission.failed
Progress == FailMode#4 => \A i \in Ids:
              [](events[i].registered => <>(events[i].future="done" /\ events[i].stage="terminal"))
CloseReturns == [](control.close="join" => <>(control.close="done"))
ServiceStops == FailMode#4 => [](AllStopRequested => <>NativeStopped)

RawRegistered == Len(rawQ)>0 /\ ledger.chars>0 /\ ledger.count>0
ReturnedWorkspacePreflight == admission.item#0 /\ admission.pc="preflight"
 /\ admission.available<OwnPreflightSize(admission.item) /\ ledger.bytes=0
 /\ Workspace(admission.item)<=Limit
ReturnedWorkspaceAccepted == admission.item#0 /\ admission.pc="returnPrepared"
 /\ admission.available<OwnPreflightSize(admission.item)
 /\ events[admission.item].native="accepted"
CountFull == ledger.count=Capacity /\ Capacity<=Items
SourceFull == ledger.chars=Limit /\ Len(rawQ)>0
EncodingReserved == admission.pc="encode" /\ ledger.bytes>0
SourceDropped == admission.pc="publishAcquire" /\ ~events[admission.item].source
DecodeReserved == \E g \in Created: files[g].pc="decode"
ByteRejected == \E i \in Ids: events[i].native="limit"
DecodeRejected == \E g \in Created: files[g].pc="drop" /\ files[g].bad
ScratchFull == \E g \in Created: files[g].pc="scratch" /\ ledger.bytes=Limit
LateAfterSeal == admission.latePublication
ActiveDrainBarrier == \E g \in Created: Pending(g)=0 /\ Active(g) /\ ~CleanDrain(g)
CrossGeneration == control.current=2 /\ \E i \in Ids: events[i].boundOwner=1 /\ events[i].count
CancelledNative == \E i \in Ids: events[i].cancelled /\ events[i].future="running" /\ events[i].count
TimedOutOwned == control.timeoutRecord /\ ledger.count>0
ReapedAfterTimeout == control.timeoutRecord /\ NativeStopped /\ ledger.count=0
OlderCloseSharedAlive == control.current=2 /\ control.stop[1] /\ ~control.stop[2] /\ admission.alive
FatalBacklogOwned == admission.failed /\ ledger.count>0 /\ Len(rawQ)>0
ArchivedBeforeServiceFailure == admission.failed /\ (\E g \in Created: control.released[g] /\ ~control.releaseFailedAt[g])
UnexpectedTraceback == \E i \in Ids: events[i].traceback
RestartDenied == control.restartDenied
RestartGranted == control.restarted
Released == \E g \in Created: control.released[g]
AdmissionParked == admission.pc="wait"
FileParked == \E g \in Created: files[g].pc="wait"
====================================================================

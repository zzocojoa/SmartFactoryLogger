-------------------- MODULE TemperatureProductionStream --------------------
EXTENDS Naturals, Integers, Sequences, FiniteSets, TLC
CONSTANTS Items, Slots, RangeCap, InitialConfig, Changes, Pattern, Fault, Lost
(* Cross-component integration, not the already-proved helper alone.
   Sources: temperature_production.py1-129, persistence_trace.py1-533,
   spot_observation_queue.py1-1328, drivers/spot_api.py1-5712,
   temperature_production_trace.py1-283. Full baseline files were read before
   freezing; the final new recorder and all changed integration regions were
   reread against the unchanged baseline. Final source hashes are in the
   external model-r1/source-mapping.json evidence record.
   Driver: raw3251, immutable selected owner/binding3334, response/cache and
   ContextVar refresh3914-3940, install/start4947, freeze/drain5064, shutdown
   truth5283, pressure328. Queue frozen binding90, constructor374, property390.
   Recorder: memory-only init32/start59, raw79, ticket/binding/credit87,
   callback133, unbound cancellation139, freeze151, timed close158, status166,
   exact claim/token199-237, final stop/summary238-263, owned loop265.
   The actual refresh ContextVar freezes the original recorder+pollseq before
   awaiting HTTP; completion captures that plan, never a newer global scope.
   Legacy calls outside the installed scope do not create a recorder. Trace
   writer1 has one fixed run anchor (trace-generation0), distinct from per-ID
   fact generations1/2; pressure policy and source scalar fingerprints are
   native integration checks, not modelled strings or arithmetic here.
   Python callback-closure garbage collection is a native retention check,
   not a TLA+ memory model. Async cancellation is enabled only at the HTTP
   await: response/cache publication through binding/submit has no await.
   Configuration may still change on its native thread in every phase.
   Unexpected source/binding exits after observation are represented by the
   unknown binding/rejection path, never normalized to a DISABLED outcome.
   failureEvidence means immutable committed terminal failure evidence, not
   merely _writer_failed in memory. The actual terminal_evidence_committed
   flag is set only after its own summary token commits; the restart guard
   requires both physical release and that terminal publication. A failed
   worker with no payload may physically release without this evidence and
   must still block replacement. ReleaseFailedOwner samples that physical
   state at a frozen/stopped lifecycle boundary. Before freeze, actual
   released can change when new raw production arrives; the live-poll and
   lifecycle mutex guards prevent replacement, so no monotonic release claim
   is made for those runtime snapshots.
   Threads: one serial poll producer (HTTP/cache/selection/prepare/submit),
   configuration actor, two asynchronous callbacks, one trace publisher,
   lifecycle controller. Recorder state and append/gate mutexes are separate.
   Native mutex sections are atomic actions; stateLock explicitly separates
   callback acquisition from settlement; gate separates competing appends.
   Writer I/O is an unlocked pc phase; unrelated threads may hold their own
   locks while it runs. Event waits use phase-normalized due/retry/deadline;
   no condition variable lost-wakeup guarantee is inferred from this model.
   Existing helper accounting/range compression and TraceWriter byte sizing,
   two-segment capacity, file identity/readback, retry/backoff are lower-level
   assumptions, not re-proved. One abstract slot is a sealed trace segment
   containing one integration record; it can be obtained by padding to a
   segment boundary. No new byte arithmetic or Lean target is introduced.
   Range identities are individual nonaccepted IDs: fixed representative
   reasons differ by ID, so no adjacent compression is possible in this
   subspace. Native tests cover actual4097 pressure; Cap4096 with small IDs
   checks integration domain independence only. Ghost events/evidence sets
   describe history, not an implementation registry or receipt queue.
   Helper FIFO/compression is a lower-level assumption. This integration
   model canonicalizes the next range by producer ID because its checked
   claim/token handoff properties are independent of range publication order;
   it does not re-prove FIFO order of the helper's range queue.
   ownerA/gen1/pathA and ownerB/gen2/pathB are distinct immutable bindings;
   disabled and unknown have no verified generation/path. HTTP errors share
   response publication handoff with successful classification. Raw sensor
   values, URLs, encoding, arbitrary OS failure, lock memory ordering, actual
   durations and externally corrupted private state are outside this model.
   One injected recoverable publication failure is sufficient to exercise
   exact retry identity; w.failedOnce preserves that failure history even
   after recovery. r.historic means permanent evidence uncertainty/incomplete,
   not the recoverable failure counter. Evidence success evaluates producer
   and admission evidence only; data integrity is NOT_EVALUATED, and rejected
   data can independently fail the application's shutdown result.
   Start/task failure and a lost callback are separate
   runs. Weak fairness means an enabled owned thread phase eventually runs;
   it assumes HTTP/preparation and nonlost callbacks eventually return.
   Deadline expiry is independently fair, so close returns even with retained
   work. No eventual success is claimed with missing writer/lost callback.
   Exploration reduction: seen records only the cancellation observation used
   by its frozen predicate; other last-event strings are not protocol state.
   For Items>1 callback lock acquisition/body/release is linearized as one
   mutex critical section. Independent unlocked peer work commutes with that
   section; explicit held-lock scheduling remains exhaustive at Items0/1.
   Startup's memory-only boundary append precedes task creation, as the actual
   synchronous start() does. Restart observations are sampled at initial,
   timeout and released boundaries; the guard itself is unchanged.
   Fairness is grouped as one OwnedStep, a weaker fairness assumption than
   fairness on each actor. ControlStep includes initialization, helper
   freeze, deadline, due/retry ticks. Each control event can change only a
   finite number of times at these finite item bounds (one injected retry),
   so an infinite sequence of other owned events cannot starve an enabled
   owned event. CallbackStep already includes its acquired call's return.
   The writer flushes a full buffer before retrying its retained range; thus
   it has no infinite memory-append loop that can starve its I/O phase. Every
   failed append after observing free capacity requires another producer
   append; those are finite. Consumer choices and all observation/stuttering
   restart attempts are excluded from OwnedStep. The lifecycle mutex prevents
   external stop during the synchronous task-creation section; task failure
   itself freezes and closes its newly registered owner.
   Trace payload normalization erases unread generic start/producer/stop tags
   and their payload IDs. Their once flags and the retained producer evidence
   ID set remain explicit; exact range ID, summary tag, writer and segment
   token remain in the buffer. No checked expression reads an erased value.
   Budget:120s/checker, initial modeling15min; timeouts are NOT VERIFIED. *)
Ids == 1..Items
Actors == {"c1","c2"}
Known == {"A","B"}
Binding(k) == CASE k%4=0 -> [owner|->"A",gen|->1,path|->"pathA"]
 [] k%4=1 -> [owner|->"B",gen|->2,path|->"pathB"]
 [] k%4=2 -> [owner|->"disabled",gen|->0,path|->"none"]
 [] OTHER -> [owner|->"unknown",gen|->0,path|->"none"]
NoneBinding == [owner|->"none",gen|->0,path|->"none"]
VARIABLES r,p,e,w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb,seen
vars == <<r,p,e,w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb,seen>>
Raw == 1..r.raw
Bound == {i \in Raw : e[i].status#"U"}
Pending == {i \in Bound : e[i].status="P"}
Outcome(s) == {i \in Bound : e[i].status=s}
Nonaccepted == Outcome("D") \cup Outcome("R")
Unbound == Raw\Bound
NoResources == ~r.alive /\ Pending={} /\ Unbound={} /\ tr = <<>> /\ ranges={} /\ w.claim=0 /\ w.token=0
CanFinalize == r.frozen /\ r.bound=r.raw /\ Pending={} /\ ranges={} /\ tr = <<>> /\ w.claim=0 /\ w.token=0
Summary == [produced|->r.raw,accepted|->Cardinality(Outcome("A")),
 excluded|->Cardinality(Outcome("D")),rejected|->Cardinality(Outcome("R")),
 unresolved|->Cardinality(Pending)+Cardinality(Unbound),omitted|->Cardinality(omitted),boundary|->r.raw]
EmptyEvent == [status|->"U",binding|->NoneBinding,captured|->NoneBinding,submitted|->FALSE,
 observation|->FALSE,rawIdentity|->0,count|->0]
Entry(kind,id) == [seq|->w.next,writer|->"writer1",
 kind|->IF kind \in {"range","summary"} THEN kind ELSE "ordinary",
 id|->IF kind="range" THEN id ELSE 0]
Remember(i,s) == IF s="A" THEN <<ranges,omitted>> ELSE
 IF Cardinality(ranges)<RangeCap THEN <<ranges\cup{i},omitted>> ELSE <<ranges,omitted\cup{i}>>
AppendRecord(kind,id) == /\ tr'=Append(tr,Entry(kind,id))
 /\ w'=[w EXCEPT !.next=@+1]
Init ==
 /\ r=[raw|->0,bound|->0,frozen|->FALSE,freezeBoundary|->0,helperFrozen|->FALSE,
     registered|->TRUE,alive|->FALSE,released|->FALSE,failed|->FALSE,historic|->FALSE,
     failureEvidence|->FALSE,task|->"init",close|->"idle",closeResult|->FALSE,
     summaryWritten|->FALSE,summaryCommitted|->FALSE,summary|->[produced|->0,accepted|->0,
     excluded|->0,rejected|->0,unresolved|->0,omitted|->0,boundary|->0],
     success|->FALSE,replacement|->FALSE,timeout|->FALSE]
 /\ p=[pc|->"idle",id|->0,binding|->NoneBinding,cancelAfter|->FALSE]
 /\ e=[i \in Ids |-> EmptyEvent]
 /\ w=[pc|->"idle",claim|->0,token|->0,tokenWriter|->"none",next|->1,committed|->0,
     due|->FALSE,retryDue|->TRUE,failedOnce|->FALSE,startWritten|->FALSE,finalStage|->0]
 /\ tr = <<>> /\ ranges={} /\ omitted={} /\ acked={} /\ published={} /\ evidence={}
 /\ config=InitialConfig /\ stateLock="none" /\ gate="none"
 /\ cb=[a \in Actors |-> 0] /\ seen="initial"
StartNative ==
 /\ r.task="init" /\ w.startWritten
 /\ r'=IF Fault="start" THEN [r EXCEPT !.failed=TRUE,!.task="create"]
       ELSE [r EXCEPT !.alive=TRUE,!.task="create"]
 /\ seen'="ordinary"
 /\ UNCHANGED <<p,e,w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
CreateTask ==
 /\ r.task="create" /\ w.startWritten
 /\ r'=IF Fault="task" THEN [r EXCEPT !.failed=TRUE,!.task="failed",
           !.frozen=TRUE,!.freezeBoundary=r.raw,!.close="waiting"]
       ELSE [r EXCEPT !.task="running"]
 /\ seen'="ordinary"
 /\ UNCHANGED <<p,e,w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
ConfigChange ==
 /\ config<InitialConfig+Changes /\ config'=config+1 /\ seen'="ordinary"
 /\ UNCHANGED <<r,p,e,w,tr,ranges,omitted,acked,published,evidence,stateLock,gate,cb>>
NoteRaw ==
 /\ r.task="running" /\ ~r.frozen /\ p.pc="idle" /\ r.raw<Items /\ stateLock="none"
 /\ r'=[r EXCEPT !.raw=@+1]
 /\ p'=[p EXCEPT !.pc="http",!.id=r.raw+1,!.cancelAfter=FALSE,!.binding=NoneBinding]
 /\ e'=[e EXCEPT ![r.raw+1].rawIdentity=r.raw+1]
 /\ seen'="ordinary"
 /\ UNCHANGED <<w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
ResponsePublished ==
 /\ p.pc="http"
 /\ e'=[e EXCEPT ![p.id].observation=TRUE]
 /\ p'=[p EXCEPT !.pc="select"] /\ seen'="ordinary"
 /\ UNCHANGED <<r,w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
CancelBefore ==
 /\ p.pc="http"
 /\ p'=[p EXCEPT !.pc="prepare",!.binding=Binding(2)] /\ seen'="ordinary"
 /\ UNCHANGED <<r,e,w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
SelectBinding ==
 /\ p.pc="select"
 /\ p'=[p EXCEPT !.pc="prepare",!.binding=Binding(config)] /\ seen'="ordinary"
 /\ UNCHANGED <<r,e,w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
Prepare ==
 /\ p.pc="prepare" /\ stateLock="none" /\ p.id=r.bound+1
 /\ r'=[r EXCEPT !.bound=@+1]
 /\ e'=[e EXCEPT ![p.id].status="P",![p.id].binding=p.binding,![p.id].captured=p.binding]
 /\ p'=[p EXCEPT !.pc="gate"] /\ seen'="ordinary"
 /\ UNCHANGED <<w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
ProducerGate ==
 /\ p.pc="gate" /\ gate="none"
 /\ gate'="producer" /\ p'=[p EXCEPT !.pc="append"]
 /\ UNCHANGED <<r,e,w,tr,ranges,omitted,acked,published,evidence,config,stateLock,cb,seen>>
ProducerAppend ==
 /\ p.pc="append" /\ gate="producer"
 /\ LET retained==r.alive /\ w.retryDue /\ Len(tr)<Slots /\ w.startWritten /\ p.binding.owner \in Known
    IN /\ tr'=IF retained THEN Append(tr,Entry("producer",p.id)) ELSE tr
       /\ w'=IF retained THEN [w EXCEPT !.next=@+1] ELSE w
       /\ evidence'=IF retained THEN evidence\cup{p.id} ELSE evidence
       /\ p'=[p EXCEPT !.pc=IF p.binding.owner="disabled" THEN "local-disabled"
                       ELSE IF retained /\ p.binding.owner \in Known THEN "submit" ELSE "local-rejected"]
       /\ seen'="ordinary"
 /\ gate'="none"
 /\ UNCHANGED <<r,e,ranges,omitted,acked,published,config,stateLock,cb>>
Submit ==
 /\ p.pc="submit" /\ gate#"producer"
 /\ e'=[e EXCEPT ![p.id].submitted=TRUE]
 /\ p'=[p EXCEPT !.pc="submitted"] /\ seen'="ordinary"
 /\ UNCHANGED <<r,w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
CancelAfter ==
 /\ p.pc="submitted" /\ ~p.cancelAfter
 /\ p'=[p EXCEPT !.cancelAfter=TRUE] /\ seen'="cancel-after"
 /\ UNCHANGED <<r,e,w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
ProducerDone ==
 /\ p.pc="submitted"
 /\ p'=[p EXCEPT !.pc="idle"]
 /\ UNCHANGED <<r,e,w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb,seen>>
LocalResolve ==
 /\ p.pc \in {"local-disabled","local-rejected"} /\ stateLock="none"
 /\ LET s==IF p.pc="local-disabled" THEN "D" ELSE "R"
        parts==Remember(p.id,s)
    IN /\ e'=[e EXCEPT ![p.id].status=s,![p.id].count=@+1]
       /\ ranges'=parts[1] /\ omitted'=parts[2]
 /\ p'=[p EXCEPT !.pc="idle"] /\ seen'="ordinary"
 /\ UNCHANGED <<r,w,tr,acked,published,evidence,config,stateLock,gate,cb>>
CallbackAcquire(a,i) ==
 /\ stateLock="none" /\ cb[a]=0 /\ i \in Pending /\ e[i].submitted /\ i#Lost
 /\ stateLock'=a /\ cb'=[cb EXCEPT ![a]=i]
 /\ UNCHANGED <<r,p,e,w,tr,ranges,omitted,acked,published,evidence,config,gate,seen>>
CallbackResolve(a) ==
 /\ stateLock=a /\ cb[a]#0
 /\ LET i==cb[a] s==IF Pattern="accepted" \/ i%2=0 THEN "A" ELSE "R"
        valid==e[i].status="P" parts==Remember(i,s)
    IN /\ e'=IF valid THEN [e EXCEPT ![i].status=s,![i].count=@+1] ELSE e
       /\ ranges'=IF valid THEN parts[1] ELSE ranges
       /\ omitted'=IF valid THEN parts[2] ELSE omitted
       /\ seen'="ordinary"
 /\ stateLock'="none" /\ cb'=[cb EXCEPT ![a]=0]
 /\ UNCHANGED <<r,p,w,tr,acked,published,evidence,config,gate>>
Freeze ==
 /\ r.close="idle" /\ r.task \in {"running","failed"}
 /\ r'=[r EXCEPT !.frozen=TRUE,!.freezeBoundary=r.raw,!.close="waiting"] /\ seen'="ordinary"
 /\ UNCHANGED <<p,e,w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
FreezeHelper ==
 /\ r.frozen /\ ~r.helperFrozen /\ r.bound=r.raw /\ stateLock="none"
 /\ r'=[r EXCEPT !.helperFrozen=TRUE] /\ seen'="ordinary"
 /\ UNCHANGED <<p,e,w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
CloseTimeout ==
 /\ r.close="waiting" /\ ~r.success
 /\ r'=[r EXCEPT !.close="returned",!.closeResult=FALSE,!.timeout=TRUE] /\ seen'="ordinary"
 /\ UNCHANGED <<p,e,w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
CloseFailedStart ==
 /\ r.frozen /\ Fault="start" /\ ~r.released /\ NoResources
 /\ r'=[r EXCEPT !.released=TRUE,!.close="returned",!.closeResult=FALSE]
 /\ seen'="ordinary"
 /\ UNCHANGED <<p,e,w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
RestartAttempt ==
 /\ ~r.replacement /\ (r.released \/ r.task="init" \/ r.timeout)
 /\ r'=IF r.released /\ NoResources /\ (r.summaryCommitted \/ r.failureEvidence)
       THEN [r EXCEPT !.replacement=TRUE] ELSE r
 /\ seen'="ordinary"
 /\ UNCHANGED <<p,e,w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
StartRecord ==
 /\ r.task="init" /\ ~w.startWritten /\ gate="none" /\ w.pc="idle" /\ Len(tr)<Slots
 /\ tr'=Append(tr,Entry("start",0)) /\ w'=[w EXCEPT !.next=@+1,!.startWritten=TRUE]
 /\ seen'="ordinary"
 /\ UNCHANGED <<r,p,e,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
Claim ==
 /\ r.alive /\ w.startWritten /\ w.pc="idle" /\ w.claim=0 /\ ranges#{} /\ stateLock="none"
 /\ w'=[w EXCEPT !.claim=CHOOSE i \in ranges : \A j \in ranges : i<=j,!.pc="range-gate"]
 /\ seen'="ordinary"
 /\ UNCHANGED <<r,p,e,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
RetryClaim ==
 /\ r.alive /\ w.pc="idle" /\ w.claim#0 /\ w.token=0 /\ Len(tr)<Slots /\ w.retryDue
 /\ w'=[w EXCEPT !.pc="range-gate"] /\ seen'="ordinary"
 /\ UNCHANGED <<r,p,e,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
WriterGate ==
 /\ r.alive /\ w.pc="range-gate" /\ gate="none"
 /\ gate'="writer" /\ w'=[w EXCEPT !.pc="range-append"]
 /\ UNCHANGED <<r,p,e,tr,ranges,omitted,acked,published,evidence,config,stateLock,cb,seen>>
RangeAppend ==
 /\ w.pc="range-append" /\ gate="writer"
 /\ LET room==Len(tr)<Slots /\ w.retryDue
    IN /\ tr'=IF room THEN Append(tr,Entry("range",w.claim)) ELSE tr
       /\ w'=IF room THEN [w EXCEPT !.next=@+1,!.token=w.next,!.tokenWriter="writer1",!.pc="idle"]
             ELSE [w EXCEPT !.pc="idle"]
       /\ seen'="ordinary"
 /\ gate'="none"
 /\ UNCHANGED <<r,p,e,ranges,omitted,acked,published,evidence,config,stateLock,cb>>
TickDue ==
 /\ r.alive /\ tr#<<>> /\ ~w.due
 /\ w'=[w EXCEPT !.due=TRUE]
 /\ UNCHANGED <<r,p,e,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb,seen>>
TickRetry ==
 /\ r.alive /\ ~w.retryDue
 /\ w'=[w EXCEPT !.retryDue=TRUE] /\ seen'="ordinary"
 /\ UNCHANGED <<r,p,e,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
FlushBegin ==
 /\ r.alive /\ w.pc="idle" /\ gate#"writer" /\ tr#<<>> /\ w.retryDue
 /\ w.due \/ r.frozen \/ Len(tr)=Slots
 /\ w'=[w EXCEPT !.pc="io"] /\ seen'="ordinary"
 /\ UNCHANGED <<r,p,e,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
FlushFail ==
 /\ w.pc="io" /\ Fault="publish" /\ ~w.failedOnce
 /\ w'=[w EXCEPT !.failedOnce=TRUE,!.retryDue=FALSE,!.pc="idle",!.due=TRUE]
 /\ seen'="ordinary"
 /\ UNCHANGED <<r,p,e,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
FlushCommit ==
 /\ w.pc="io"
 /\ LET h==Head(tr)
    IN /\ w'=[w EXCEPT !.committed=h.seq,!.pc="idle",!.due=IF Len(tr)>1 THEN @ ELSE FALSE]
       /\ published'=IF h.kind="range" THEN published\cup{h.id} ELSE published
       /\ r'=IF h.kind="summary" THEN [r EXCEPT !.summaryCommitted=TRUE,
               !.failureEvidence=r.failed \/ r.historic \/ omitted#{}] ELSE r
 /\ tr'=Tail(tr) /\ seen'="ordinary"
 /\ UNCHANGED <<p,e,ranges,omitted,acked,evidence,config,stateLock,gate,cb>>
AckClaim ==
 /\ r.alive /\ w.pc="idle" /\ stateLock="none" /\ w.claim#0 /\ w.token#0
 /\ w.tokenWriter="writer1" /\ w.token<=w.committed
 /\ acked'=acked\cup{w.claim} /\ ranges'=ranges\{w.claim}
 /\ w'=[w EXCEPT !.claim=0,!.token=0,!.tokenWriter="none"] /\ seen'="ordinary"
 /\ UNCHANGED <<r,p,e,tr,omitted,published,evidence,config,stateLock,gate,cb>>
StopRecord ==
 /\ r.alive /\ w.startWritten /\ r.helperFrozen /\ CanFinalize /\ w.finalStage=0 /\ w.pc="idle" /\ gate="none"
 /\ tr'=Append(tr,Entry("stop",0)) /\ w'=[w EXCEPT !.next=@+1,!.finalStage=1]
 /\ seen'="ordinary"
 /\ UNCHANGED <<r,p,e,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
SummaryRecord ==
 /\ r.alive /\ r.helperFrozen /\ CanFinalize /\ w.finalStage=1 /\ w.pc="idle" /\ gate="none"
 /\ tr'=Append(tr,Entry("summary",0)) /\ w'=[w EXCEPT !.next=@+1,!.finalStage=2]
 /\ r'=[r EXCEPT !.summaryWritten=TRUE,!.summary=Summary] /\ seen'="ordinary"
 /\ UNCHANGED <<p,e,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
Release ==
 /\ r.alive /\ r.summaryCommitted /\ CanFinalize /\ w.pc="idle"
 /\ LET good==~r.failed /\ ~r.historic /\ omitted={}
    IN r'=[r EXCEPT !.alive=FALSE,!.released=TRUE,!.success=good,!.close="returned",
           !.closeResult=good,!.failureEvidence=r.failed \/ r.historic \/ omitted#{}]
 /\ seen'="ordinary"
 /\ UNCHANGED <<p,e,w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
WriterCrash ==
 /\ Fault="writer" /\ r.alive /\ w.pc="idle" /\ gate#"writer"
 /\ r'=[r EXCEPT !.alive=FALSE,!.failed=TRUE]
 /\ seen'="ordinary"
 /\ UNCHANGED <<p,e,w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb>>
ReleaseFailedOwner ==
 /\ r.frozen /\ r.failed /\ ~r.alive /\ ~r.released /\ NoResources
 /\ r'=[r EXCEPT !.released=TRUE,!.close="returned",!.closeResult=FALSE]
 /\ UNCHANGED <<p,e,w,tr,ranges,omitted,acked,published,evidence,config,stateLock,gate,cb,seen>>
ProducerStep == NoteRaw \/ ResponsePublished \/ SelectBinding \/ Prepare \/ ProducerGate \/ ProducerAppend \/ Submit \/ ProducerDone \/ LocalResolve
CallbackAtomic(a,i) ==
 /\ stateLock="none" /\ i \in Pending /\ e[i].submitted /\ i#Lost
 /\ LET s==IF Pattern="accepted" \/ i%2=0 THEN "A" ELSE "R"
        parts==Remember(i,s)
    IN /\ e'=[e EXCEPT ![i].status=s,![i].count=@+1]
       /\ ranges'=parts[1] /\ omitted'=parts[2]
 /\ seen'="ordinary"
 /\ UNCHANGED <<r,p,w,tr,acked,published,evidence,config,stateLock,gate,cb>>
CallbackStep(a) == IF Items<=1 THEN (\E i \in Ids : CallbackAcquire(a,i)) \/ CallbackResolve(a)
                   ELSE (\E i \in Ids : CallbackAtomic(a,i))
WriterStep == StartRecord \/ Claim \/ RetryClaim \/ WriterGate \/ RangeAppend \/ FlushBegin \/ FlushCommit \/ AckClaim \/ StopRecord \/ SummaryRecord \/ Release
TerminalStutter == /\ (r.released \/ (r.failed /\ ~r.alive /\ r.close#"waiting")) /\ UNCHANGED vars
Next == StartNative \/ CreateTask \/ ConfigChange \/ ProducerStep \/ CancelBefore \/ CancelAfter
 \/ (\E a \in Actors : CallbackStep(a)) \/ Freeze \/ FreezeHelper \/ CloseTimeout
 \/ CloseFailedStart \/ ReleaseFailedOwner \/ RestartAttempt \/ WriterStep \/ TickDue \/ TickRetry \/ FlushFail \/ WriterCrash \/ TerminalStutter
ControlStep == StartNative \/ CreateTask \/ FreezeHelper \/ CloseTimeout \/ CloseFailedStart \/ ReleaseFailedOwner \/ TickDue \/ TickRetry
OwnedStep == ProducerStep \/ WriterStep \/ ControlStep \/ (\E a \in Actors : CallbackStep(a))
Spec == Init /\ [][Next]_vars /\ WF_vars(OwnedStep)
(* FROZEN-PROPERTIES-BEGIN: literal acceptance conditions, frozen before product edits. *)
TypeOK == /\ r.raw \in 0..Items /\ r.bound \in 0..Items /\ r.frozen \in BOOLEAN
 /\ r.alive \in BOOLEAN /\ r.released \in BOOLEAN /\ config \in InitialConfig..(InitialConfig+Changes)
 /\ gate \in {"none","producer","writer"} /\ stateLock \in Actors\cup{"none"}
 /\ cb \in [Actors -> 0..Items] /\ Len(tr)<=Slots /\ ranges \subseteq Ids
 /\ omitted \subseteq Ids /\ acked \subseteq Ids /\ published \subseteq Ids /\ evidence \subseteq Ids
RawAndDispositionConserved == /\ Bound=1..r.bound /\ r.raw=r.bound+Cardinality(Unbound)
 /\ r.bound=Cardinality(Pending)+Cardinality(Outcome("A"))+Cardinality(Outcome("D"))+Cardinality(Outcome("R"))
 /\ \A i \in Ids : e[i].count=IF e[i].status \in {"A","D","R"} THEN 1 ELSE 0
ImmutableBinding == \A i \in Bound : e[i].binding=e[i].captured
 /\ (e[i].binding.owner \in Known => e[i].binding=Binding(IF e[i].binding.owner="A" THEN 0 ELSE 1))
 /\ (e[i].binding.owner \in {"disabled","unknown"} => e[i].binding.gen=0 /\ e[i].binding.path="none")
AcceptedHasProducerEvidence == \A i \in Raw : e[i].submitted \/ e[i].status="A" =>
 i \in evidence /\ e[i].binding.owner \in Known /\ e[i].observation /\ e[i].rawIdentity=i
BoundedOutcomeEvidence == /\ Cardinality(ranges)<=RangeCap
 /\ ranges\cup omitted\cup acked=Nonaccepted
 /\ ranges\cap omitted={} /\ ranges\cap acked={} /\ omitted\cap acked={}
ExactClaimCommit == /\ acked \subseteq published
 /\ (w.token#0 => w.claim#0 /\ w.tokenWriter="writer1")
 /\ (w.claim#0 => w.claim \in ranges)
FinalBoundaryTruth == /\ (r.frozen => r.raw=r.freezeBoundary)
 /\ (r.helperFrozen => r.frozen /\ r.bound=r.raw)
 /\ (r.summaryWritten => r.frozen /\ r.summary=Summary /\ r.summary.unresolved=0)
 /\ (r.success => r.summaryCommitted /\ r.released /\ NoResources /\ ~r.failed /\ ~r.historic /\ omitted={})
RetainedOwnershipAndRestart == /\ (~r.released => r.registered)
 /\ (r.replacement => r.released /\ NoResources /\ (r.summaryCommitted \/ r.failureEvidence))
 /\ (r.closeResult => r.success)
UnlockedFileIO == w.pc="io" => gate#"writer" /\ stateLock#"writer"
OneShotDisposition == [][(\A i \in Bound : e[i].status \in {"A","D","R"} =>
 e'[i].status=e[i].status /\ e'[i].count=e[i].count)]_vars
ClaimStableThroughRetry == [][(w.claim#0 /\ w.claim \notin acked') => w'.claim=w.claim]_vars
ExistingDueNotPostponed == [][(tr#<<>> /\ tr'#<<>> /\ w.due /\ tr'[1].seq=tr[1].seq) => w'.due]_vars
CancelAfterBindingPreservesAdmission == [][(seen'="cancel-after" /\ seen#"cancel-after") =>
 e'[p.id].status=e[p.id].status]_vars
CloseReturns == [](r.close="waiting" => <>(r.close#"waiting"))
HealthyFrozenEventuallyReleases == (Lost=0 /\ Fault \notin {"start","writer"}) => [](r.frozen /\ r.alive => <>r.released)
(* FROZEN-PROPERTIES-END *)
RawBeforeBound == r.raw>r.bound /\ p.pc="http"
OldBindingAfterConfig == \E i \in Bound : e[i].binding.owner \in Known /\ e[i].binding#Binding(config)
UnknownBinding == \E i \in Bound : e[i].binding.owner="unknown"
DisabledOutcome == Outcome("D")#{}
OutOfOrderCallbacks == Items>=3 /\ e[3].status="A" /\ e[1].status="P"
GateRejectedMonitoringContinues == p.pc="local-rejected" /\ p.binding.owner \in Known /\ p.id \notin evidence /\ e[p.id].observation
CancelBeforeObservation == \E i \in Outcome("D") : ~e[i].observation
CancelledAcceptedPending == p.cancelAfter /\ e[p.id].submitted /\ e[p.id].status="P"
FrozenUnbound == r.frozen /\ Unbound#{}
LateBinding == r.frozen /\ r.bound>0 /\ e[r.bound].status="P" /\ p.pc="gate"
LateCallback == r.frozen /\ Outcome("A")#{}
FullTrace == Len(tr)=Slots
RangeOverflowExplicit == omitted#{}
RetriedExactClaim == w.claim#0 /\ w.token=0 /\ w.committed>0 /\ w.pc="range-gate"
FailureRetainsClaim == w.failedOnce /\ w.claim#0
TimeoutRetainsOwner == r.timeout /\ ~r.released /\ r.registered
RecoveredAfterTimeout == r.timeout /\ r.released /\ r.summaryCommitted
StartFailureRetained == Fault="start" /\ r.failed /\ r.registered /\ ~r.released
FailedStartMonitoringContinues == Fault="start" /\ ~r.alive /\ \E i \in Outcome("R") : e[i].observation
FailedExitWithoutTerminalRetained == Fault="writer" /\ r.frozen /\ r.failed /\ r.released
 /\ NoResources /\ ~r.summaryCommitted /\ ~r.failureEvidence /\ ~r.replacement
TaskFailureClosesWorker == Fault="task" /\ r.released /\ r.summaryCommitted /\ ~r.success
RestartBlocked == r.task="init" /\ ~r.replacement /\ ~r.released
RestartAllowed == r.replacement
EmptyFinal == r.summaryCommitted /\ r.raw=0
=============================================================================

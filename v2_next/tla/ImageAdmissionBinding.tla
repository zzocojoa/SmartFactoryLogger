---------------------- MODULE ImageAdmissionBinding ----------------------
EXTENDS Integers, Sequences, FiniteSets
(* Source: backend/FacilityData/drivers/spot_api.py, read in full; selected
   _ImageCaptureAdmissionBinding 397+, _maybe_enqueue...1831+, eligibility1860+,
   binding1890+, unlocked preparation1942+, publication1983+, refund2035+,
   producer token441+, writer stop1214+, writes_drained1297+, start4777+.
   Two finite sequential callers (odd/even attempt IDs), one actual writer,
   one A->B settings publisher and one optional shutdown. Config then account
   locks have explicit acquisitions. Snapshot/setting read is a separate step
   before binding's account lock; observation publication may overlap it.
   No condition-variable wait, notification or spurious wakeup is used here.

   Binding reserves one of the EXISTING Slots for a preparing capture, initially
   zero logical bytes. Preflight is finite and unlocked; actual byte reservation
   is rechecked under account mutex. Encoding is finite and unlocked. Publication
   rechecks closure, unfinished count, min interval and actual byte+decode delta,
   transfers its original binding and slot, then drops serialized frame aliases
   before unlock. Rejection returns bytes before outer finally removes its
   preparation token, so zero-byte unfinished preparation still blocks clean.

   Base/Scratch/Decode are abstract logical byte credits. Scratch>=Base and the
   separately checked JSON/decode bounds are assumptions, not proved here.
   The max decode pool follows unfinished registered events. Its internal
   borrow/retry protocol is in ImageDecodeHeadroom, not this target. Writer
   terminal result is abstracted to finite retirement: no filesystem success,
   retention/probe, durable content or native writes_drained QA is proved.
   Only one writer is supported; 2/3-writer instances would be invalid callers.
   Actual queue.get can overlap the account mutex; Take models that separately.
   Uniform Base/Scratch/Decode credits here isolate the binding protocol;
   heterogeneous peak demands and borrow/retry are checked by the older model.
   All race configurations use up to three attempts. The five-attempt boundary
   fixes settings/observation (ChangeConfig=ChangeObservation=FALSE); this is
   explicit finite coverage, not every cross product at five attempts. Gap0
   fixes its irrelevant tick at zero; Gap1 advances at most Attempts-1 times.
   The clock is a threshold quotient: first admission defines zero; after each
   admission only one tick can make elapsed>=Gap. Further idle elapsed ticks
   are stutters until the next admission. This preserves all gate outcomes
   and up to three admissions at ticks0/1/2, but no absolute timing claim.

   IDs, copied snapshot contents and writer signatures are immutable labels.
   Published source snapshots' reachable containers are not externally mutated;
   arbitrary private-state mutation is excluded. Generation1/2 stand for one
   A/B signature+generation transition, not an unbounded off/on history. Current
   activation must never revert to A merely because old A finishes preparation.
   ActivationMonotone checks this step-to-step even after closure; its numeric
   labels denote old/new signatures, not the native incrementing counter alone.
   Ordinary Python with/finally unwind and eventual completion of local CPU
   phases are assumed. MemoryError in set/dict/dataclass/queue publication,
   interpreter death, externally injected queue events, mutex failure and
   arbitrary executor cancellation are excluded. NO async offload is modelled.
   Fairness is finite thread scheduling, not an OS timing, GIL or I/O guarantee.
   Shutdown may inspect at any point and report false; success implies no
   preparer/queued/writer credit. Explicit retry of that report is not automatic.
   Fresh-start and already-running idempotence guards are native-test concerns
   outside this selected admission protocol; no fresh async lifetime is modelled.
*)
CONSTANTS Attempts, Slots, Capacity, Base, Scratch, Decode, Gap,
          FailAt, FailMode, InitiallyClosed, EnabledB, ChangeConfig, ChangeObservation
ASSUME /\ Attempts \in Nat /\ Slots \in Nat \ {0}
       /\ Capacity \in Nat /\ Base \in Nat \ {0}
       /\ Scratch \in Nat /\ Scratch >= Base /\ Decode \in Nat
       /\ Gap \in {0,1} /\ FailAt \subseteq 1..Attempts
       /\ FailMode \in {"none","preflight","encode"}
       /\ InitiallyClosed \in BOOLEAN /\ EnabledB \in BOOLEAN
       /\ ChangeConfig \in BOOLEAN /\ ChangeObservation \in BOOLEAN
Callers == {1,2}
Items == 1..Attempts
Members(s) == {s[k]:k \in 1..Len(s)}
Max(a,b) == IF a>=b THEN a ELSE b
PoolFor(s) == IF s={} THEN 0 ELSE Decode
RECURSIVE SumCredit(_,_)
SumCredit(s,f) == IF s={} THEN 0 ELSE LET i==CHOOSE x \in s:TRUE
                                        IN f[i]+SumCredit(s\{i},f)
VARIABLES p, prep, credit, live, bound, events, q, current, wpc,
          accepted, finished, charged, pool, lastTick, acceptTicks,
          configured, observation, active, tick, cfgpc, cfgOwner, mutex,
          closed, inspectDone, clean, lateAccepted
producers == <<p,prep,credit,live,bound>>
book == <<events,q,current,wpc,accepted,finished,charged,pool,lastTick,acceptTicks>>
settings == <<configured,observation,active,tick,cfgpc>>
ending == <<closed,inspectDone,clean,lateAccepted>>
vars == <<producers,book,settings,cfgOwner,mutex,ending>>
Pending == Members(q) \cup (IF current=0 THEN {} ELSE {current})
Enabled(g) == g=1 \/ EnabledB
IntervalOK == lastTick=-1 \/ tick-lastTick>=Gap
TickCap == IF Gap=0 THEN 0 ELSE Max(Attempts-1,0)
EmptyBinding == [id|->0,generation|->0,observation|->0]
Init == /\ p=[t \in Callers |-> [id|->t,pc|->IF t<=Attempts THEN "ready" ELSE "done",
                                 gen|->0,obs|->0,status|->"new"]]
        /\ prep={} /\ credit=[i \in Items |->0] /\ live={}
        /\ bound=[i \in Items |->EmptyBinding] /\ events=bound
        /\ q= <<>> /\ current=0 /\ wpc="idle" /\ accepted= <<>> /\ finished= <<>>
        /\ charged=0 /\ pool=0 /\ lastTick=-1 /\ acceptTicks= <<>>
        /\ configured=1 /\ active=1 /\ observation=0 /\ tick=0
        /\ cfgpc=(IF ChangeConfig THEN "ready" ELSE "done")
        /\ cfgOwner=0 /\ mutex=0 /\ closed=InitiallyClosed
        /\ inspectDone=FALSE /\ clean=FALSE /\ lateAccepted=FALSE

AcquireConfig(t) == /\ p[t].pc="ready" /\ cfgOwner=0
                    /\ cfgOwner'=t /\ p'=[p EXCEPT ![t].pc="snapshot"]
                    /\ UNCHANGED <<prep,credit,live,bound,book,settings,mutex,ending>>
Snapshot(t) == /\ p[t].pc="snapshot" /\ cfgOwner=t
               /\ p'=[p EXCEPT ![t].pc="bindWait",![t].gen=configured,![t].obs=observation]
               /\ UNCHANGED <<prep,credit,live,bound,book,settings,cfgOwner,mutex,ending>>
AcquireBind(t) == /\ p[t].pc="bindWait" /\ cfgOwner=t /\ mutex=0
                  /\ mutex'=t /\ p'=[p EXCEPT ![t].pc="bindLocked"]
                  /\ UNCHANGED <<prep,credit,live,bound,book,settings,cfgOwner,ending>>
Bind(t) == /\ p[t].pc="bindLocked" /\ cfgOwner=t /\ mutex=t
           /\ LET i==p[t].id
                  eligible==~closed /\ Enabled(p[t].gen) /\ IntervalOK
                            /\ Cardinality(Pending)+Cardinality(prep)<Slots
              IN /\ IF eligible
                    THEN /\ prep'=prep\cup{i}
                         /\ bound'=[bound EXCEPT ![i]=[id|->i,generation|->p[t].gen,observation|->p[t].obs]]
                         /\ p'=[p EXCEPT ![t].pc="preflight",![t].status="preparing"]
                         /\ active'=configured
                    ELSE /\ p'=[p EXCEPT ![t].pc="finish",![t].status="rejected"]
                         /\ UNCHANGED <<prep,bound,active>>
           /\ mutex'=0 /\ cfgOwner'=0
           /\ UNCHANGED <<credit,live,book,configured,observation,tick,cfgpc,ending>>
Preflight(t) == /\ p[t].pc="preflight"
                /\ p'=[p EXCEPT ![t].pc=IF p[t].id\in FailAt /\ FailMode="preflight"
                                        THEN "abort" ELSE "reserve"]
                /\ UNCHANGED <<prep,credit,live,bound,book,settings,cfgOwner,mutex,ending>>
AcquireReserve(t) == /\ p[t].pc="reserve" /\ mutex=0
                     /\ mutex'=t /\ p'=[p EXCEPT ![t].pc="reserveLocked"]
                     /\ UNCHANGED <<prep,credit,live,bound,book,settings,cfgOwner,ending>>
Reserve(t) == /\ p[t].pc="reserveLocked" /\ mutex=t
              /\ LET i==p[t].id IN
                 /\ IF charged+Scratch<=Capacity
                    THEN /\ credit'=[credit EXCEPT ![i]=Scratch] /\ charged'=charged+Scratch
                         /\ p'=[p EXCEPT ![t].pc="encode"]
                    ELSE /\ p'=[p EXCEPT ![t].pc="abort"] /\ UNCHANGED <<credit,charged>>
              /\ mutex'=0
              /\ UNCHANGED <<prep,live,bound,events,q,current,wpc,accepted,finished,pool,lastTick,acceptTicks,
                             settings,cfgOwner,ending>>
Encode(t) == /\ p[t].pc="encode"
             /\ live'=live\cup{p[t].id}
             /\ p'=[p EXCEPT ![t].pc=IF p[t].id\in FailAt /\ FailMode="encode"
                                     THEN "abort" ELSE "publish"]
             /\ UNCHANGED <<prep,credit,bound,book,settings,cfgOwner,mutex,ending>>
AcquirePublish(t) == /\ p[t].pc="publish" /\ mutex=0
                     /\ mutex'=t /\ p'=[p EXCEPT ![t].pc="publishLocked"]
                     /\ UNCHANGED <<prep,credit,live,bound,book,settings,cfgOwner,ending>>
Publish(t) == /\ p[t].pc="publishLocked" /\ mutex=t
              /\ LET i==p[t].id
                     nextPool==PoolFor(Pending\cup{i})
                     eligible==~closed /\ IntervalOK /\ Cardinality(Pending)<Slots
                     affordable==charged-credit[i]+Base+nextPool-pool<=Capacity
                 IN /\ IF eligible /\ affordable
                       THEN /\ events'=[events EXCEPT ![i]=bound[i]]
                            /\ prep'=prep\{i} /\ credit'=[credit EXCEPT ![i]=0] /\ live'=live\{i}
                            /\ q'=Append(q,i) /\ accepted'=Append(accepted,i)
                            /\ charged'=charged-credit[i]+Base+nextPool-pool /\ pool'=nextPool
                            /\ acceptTicks'=Append(acceptTicks,tick) /\ lastTick'=tick
                            /\ lateAccepted'=(lateAccepted \/ closed)
                            /\ p'=[p EXCEPT ![t].pc="finish",![t].status="accepted"]
                       ELSE /\ p'=[p EXCEPT ![t].pc="abort"]
                            /\ UNCHANGED <<events,prep,credit,live,q,accepted,charged,pool,
                                           acceptTicks,lastTick,lateAccepted>>
              /\ mutex'=0
              /\ UNCHANGED <<bound,current,wpc,finished,settings,cfgOwner,closed,inspectDone,clean>>
AcquireAbort(t) == /\ p[t].pc="abort" /\ mutex=0
                   /\ mutex'=t /\ p'=[p EXCEPT ![t].pc="abortLocked"]
                   /\ UNCHANGED <<prep,credit,live,bound,book,settings,cfgOwner,ending>>
Refund(t) == /\ p[t].pc="abortLocked" /\ mutex=t
             /\ LET i==p[t].id IN
                /\ charged'=charged-credit[i] /\ credit'=[credit EXCEPT ![i]=0]
                /\ live'=live\{i} /\ p'=[p EXCEPT ![t].pc="drop",![t].status="rejected"]
             /\ mutex'=0
             /\ UNCHANGED <<prep,bound,events,q,current,wpc,accepted,finished,pool,lastTick,acceptTicks,
                            settings,cfgOwner,ending>>
AcquireDrop(t) == /\ p[t].pc="drop" /\ mutex=0
                  /\ mutex'=t /\ p'=[p EXCEPT ![t].pc="dropLocked"]
                  /\ UNCHANGED <<prep,credit,live,bound,book,settings,cfgOwner,ending>>
Drop(t) == /\ p[t].pc="dropLocked" /\ mutex=t
           /\ prep'=prep\{p[t].id} /\ p'=[p EXCEPT ![t].pc="finish"] /\ mutex'=0
           /\ UNCHANGED <<credit,live,bound,book,settings,cfgOwner,ending>>
Finish(t) == /\ p[t].pc="finish"
             /\ p'=[p EXCEPT ![t].id=@+2,![t].pc=IF p[t].id+2<=Attempts THEN "ready" ELSE "done",
                              ![t].gen=0,![t].obs=0,![t].status="new"]
             /\ UNCHANGED <<prep,credit,live,bound,book,settings,cfgOwner,mutex,ending>>
Caller(t) == AcquireConfig(t) \/ Snapshot(t) \/ AcquireBind(t) \/ Bind(t) \/ Preflight(t)
             \/ AcquireReserve(t) \/ Reserve(t) \/ Encode(t) \/ AcquirePublish(t) \/ Publish(t)
             \/ AcquireAbort(t) \/ Refund(t) \/ AcquireDrop(t) \/ Drop(t) \/ Finish(t)

Take == /\ current=0 /\ q# <<>> /\ wpc="idle"
        /\ current'=Head(q) /\ q'=Tail(q) /\ wpc'="writing"
        /\ UNCHANGED <<producers,events,accepted,finished,charged,pool,lastTick,acceptTicks,
                       settings,cfgOwner,mutex,ending>>
AcquireComplete == /\ current#0 /\ wpc="writing" /\ mutex=0
                    /\ mutex'=5 /\ wpc'="completeLocked"
                    /\ UNCHANGED <<producers,events,q,current,accepted,finished,charged,pool,lastTick,acceptTicks,
                                   settings,cfgOwner,ending>>
Complete == /\ current#0 /\ wpc="completeLocked" /\ mutex=5
            /\ charged'=charged-Base+PoolFor(Pending\{current})-pool
            /\ pool'=PoolFor(Pending\{current}) /\ finished'=Append(finished,current)
            /\ current'=0 /\ wpc'="idle" /\ mutex'=0
            /\ UNCHANGED <<producers,events,q,accepted,lastTick,acceptTicks,settings,cfgOwner,ending>>
Writer == Take \/ AcquireComplete \/ Complete
ConfigAcquire == /\ cfgpc="ready" /\ cfgOwner=0
                  /\ cfgOwner'=3 /\ cfgpc'="account"
                  /\ UNCHANGED <<producers,book,configured,observation,active,tick,mutex,ending>>
ConfigAccount == /\ cfgpc="account" /\ cfgOwner=3 /\ mutex=0
                  /\ mutex'=3 /\ cfgpc'="locked"
                  /\ UNCHANGED <<producers,book,configured,observation,active,tick,cfgOwner,ending>>
ConfigPublish == /\ cfgpc="locked" /\ cfgOwner=3 /\ mutex=3
                  /\ configured'=2 /\ active'=(IF closed THEN active ELSE 2)
                  /\ cfgpc'="done" /\ cfgOwner'=0 /\ mutex'=0
                  /\ UNCHANGED <<producers,book,observation,tick,ending>>
ConfigPublisher == ConfigAcquire \/ ConfigAccount \/ ConfigPublish
NewObservation == /\ ChangeObservation /\ observation=0 /\ observation'=1
                  /\ UNCHANGED <<producers,book,configured,active,tick,cfgpc,cfgOwner,mutex,ending>>
Tick == /\ tick<TickCap /\ lastTick=tick /\ tick'=tick+1
        /\ UNCHANGED <<producers,book,configured,observation,active,cfgpc,cfgOwner,mutex,ending>>
Close == /\ ~closed /\ mutex=0 /\ closed'=TRUE
         /\ UNCHANGED <<producers,book,settings,cfgOwner,mutex,inspectDone,clean,lateAccepted>>
Inspect == /\ closed /\ ~inspectDone /\ mutex=0
           /\ inspectDone'=TRUE
           /\ clean'=(prep={} /\ Pending={} /\ charged=0)
           /\ UNCHANGED <<producers,book,settings,cfgOwner,mutex,closed,lateAccepted>>
Done == /\ (\A t\in Callers:p[t].pc="done") /\ Pending={} /\ mutex=0 /\ cfgOwner=0
        /\ UNCHANGED vars
Next == (\E t\in Callers:Caller(t)) \/ Writer \/ ConfigPublisher \/ NewObservation \/ Tick \/ Close \/ Inspect \/ Done
Spec == Init /\ [][Next]_vars /\ (\A t\in Callers:WF_vars(Caller(t))) /\ WF_vars(Writer)
        /\ WF_vars(ConfigPublisher)

TypeOK == /\ p\in[Callers->[id:1..Attempts+2,
                 pc:{"ready","snapshot","bindWait","bindLocked","preflight","reserve","reserveLocked",
                     "encode","publish","publishLocked","abort","abortLocked","drop","dropLocked","finish","done"},
                 gen:0..2,obs:0..1,status:{"new","preparing","rejected","accepted"}]]
          /\ prep\subseteq Items /\ live\subseteq Items /\ credit\in[Items->0..Capacity]
          /\ bound\in[Items->[id:0..Attempts,generation:0..2,observation:0..1]]
          /\ events\in[Items->[id:0..Attempts,generation:0..2,observation:0..1]]
          /\ q\in Seq(Items) /\ current\in 0..Attempts /\ wpc\in {"idle","writing","completeLocked"}
          /\ accepted\in Seq(Items) /\ finished\in Seq(Items) /\ charged\in Nat /\ pool\in Nat
          /\ lastTick\in {-1}\cup 0..TickCap /\ acceptTicks\in Seq(0..TickCap)
          /\ configured\in {1,2} /\ active\in {1,2} /\ observation\in 0..1 /\ tick\in 0..TickCap
          /\ cfgpc\in {"ready","account","locked","done"} /\ cfgOwner\in 0..3 /\ mutex\in {0,1,2,3,5}
          /\ closed\in BOOLEAN /\ clean\in BOOLEAN /\ inspectDone\in BOOLEAN /\ lateAccepted\in BOOLEAN
Ownership == /\ Cardinality(prep\cap Pending)=0 /\ prep\cap Members(finished)={}
             /\ Cardinality(Members(accepted))=Len(accepted)
             /\ Cardinality(Members(finished))=Len(finished)
             /\ Cardinality(Members(q))=Len(q) /\ current\notin Members(q)
             /\ Members(accepted)=Pending\cup Members(finished)
SlotsBound == Cardinality(prep)+Cardinality(Pending)<=Slots
Conservation == charged=SumCredit(Items,credit)+Base*Cardinality(Pending)+pool
BudgetBound == charged<=Capacity
PoolShared == pool=PoolFor(Pending)
BindingPreserved == \A i\in Members(accepted):events[i]=bound[i] /\ events[i].id=i
ActivationPreserved == active<=configured /\ (configured=2 /\ ~closed /\ cfgpc="done" => active=2)
ActivationMonotone == [][active' >= active]_vars
FIFO == accepted=finished\o(IF current=0 THEN q ELSE <<current>>\o q)
NoLateAdmission == ~lateAccepted
FailureNotAdmitted == FailMode\in{"preflight","encode"} => Members(accepted)\cap FailAt={}
Spacing == /\ Len(acceptTicks)=Len(accepted)
           /\ \A k\in 2..Len(acceptTicks):acceptTicks[k]-acceptTicks[k-1]>=Gap
ProducerCopiesOwned == live\subseteq prep /\ (\A i\in live:credit[i]>=Base)
UnlockedPreparation == \A t\in Callers:p[t].pc\in{"preflight","reserve","reserveLocked","encode","publish","publishLocked","abort","abortLocked","drop","dropLocked"}=>cfgOwner#t
CleanHonest == clean => closed /\ prep={} /\ Pending={} /\ charged=0
Progress == <>((\A t\in Callers:p[t].pc="done") /\ Pending={} /\ charged=0 /\ prep={})

PreparingBeforeBytes == \E i\in prep:credit[i]=0
ConfigOvertakesPreparation == active=2 /\ \E i\in prep:bound[i].generation=1
OldBindingPublished == active=2 /\ \E i\in Members(accepted):events[i].generation=1
ObservationOvertakesPreparation == observation=1 /\ \E i\in prep:bound[i].observation=0
SlotsFull == Cardinality(prep)+Cardinality(Pending)=Slots
TwoPreparing == Cardinality(prep)=2
ClosedBeforeReserve == closed /\ \E i\in prep:credit[i]=0
ClosedWithEncoding == closed /\ \E i\in prep:credit[i]>0
IntervalRejected == Gap=1 /\ \E t\in Callers:p[t].status="rejected" /\ bound[p[t].id].id#0
RefundBeforeDrop == \E t\in Callers:p[t].pc="drop" /\ p[t].id\in prep /\ credit[p[t].id]=0
PreflightFailure == FailMode="preflight" /\ \E t\in Callers:p[t].pc="abort" /\ p[t].id\in FailAt
EncodingFailure == FailMode="encode" /\ \E t\in Callers:p[t].pc="abort" /\ p[t].id\in FailAt /\ p[t].id\in live
BudgetRejected == ~closed /\ Gap=0 /\ FailMode="none"
                  /\ \E t\in Callers:p[t].status="rejected" /\ bound[p[t].id].id#0
CleanReleased == clean
====

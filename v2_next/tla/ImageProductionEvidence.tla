-------------------- MODULE ImageProductionEvidence --------------------
EXTENDS Naturals, Integers, Sequences, FiniteSets, TLC
CONSTANTS Items, Slots, Cap, Pattern, Fault, Lost
(* Component protocol only. Read full sources: image_production_trace.py1-149,
   temperature_production_trace.py1-287, temperature_production.py1-129 and
   persistence_trace.py1-533, plus the component native tests. Source identity
   is recorded in the parent's source-hash receipt. Actual driver wiring is
   outside this component model and requires its own integration evidence.
   acquire holds state then append locks; bind holds the same nested locks;
   settle/freeze hold state. Each is one atomic critical section here. Writer
   append is a separate atomic append-lock section. Publication has a separate
   unlocked I/O phase and retains the exact head segment/token on one retry.
   Python with/finally releases both locks on ordinary exceptions. Arbitrary
   interpreter/OOM/process termination, Python Task-context/GC lifetime,
   private-field tampering, filesystem
   identity/readback, JSON byte arithmetic and mutex memory ordering are not
   modelled. Append performs bounded encoding under locks, no file I/O.
   The caller supplies unique opaque capture IDs: ordinal i stands for its
   original random UUID, never a content hash. All captures may have equal
   content/time. No cache hit/HTTP failure/storage retry invokes acquire.
   Native tests must establish those caller facts and actual ID strings.
   A binding generation1/2 stands for two immutable fact/JPEG destinations;
   no lazily-created physical image-writer identity is invented here.
   One abstract slot holds one representative record. This conservatively
   exposes full-segment contention sooner than real1000-record/two-segment
   storage; it is a capacity-boundary overapproximation, not proof that five
   real small records fill concrete segments. Native shipped-limit checks
   cover the actual byte/record arithmetic and real pressure boundary.
   Nonaccepted IDs have distinct representative reasons, so each uses one
   range; compression/FIFO and actual4097 overflow have native/helper checks.
   Runtime plans contain scalar capability metadata; sets/maps here also
   contain ghost history and are NOT an implementation ID registry.
   Publication waits use explicit due/retry readiness, unchanged by later
   appends. The source Event is cleared before work and has a timeout fallback;
   no condition-variable wait or invented wakeup guarantee is modelled.
   Weak fairness is on finite owned progress steps. Consumer close choices,
   invalid calls and configuration changes are excluded. Deadline expiry is
   owned and eventually returns a close call even with Lost settlement.
   Invalid requests are exactly the original finite Cartesian input domain.
   The image set of ValidSettlement values eliminates duplicate successors,
   preserving both FALSE/TRUE successors when a mutation breaks a guard:
   exists request in InvalidRequests:bad'=ValidSettlement(request) is exactly
   bad' in {ValidSettlement(request):request in InvalidRequests}. No request
   identity was stored in vars and no fairness applies to these choices, so
   this changes neither the state graph nor its fair behaviors.
   Lost means the first outstanding settlement never returns; startup/worker
   failure cases have no eventual-evidence-success claim. Physical release
   after a failed worker can occur without terminal evidence; these facts are
   separate. Only complete AND released may return successful close. A worker
   can fail after a committed ordinary segment with no remaining resources.
   Recovery failure may occur at any publication, not only the first one.
   A refused bind may be retried while its ticket is unresolved; a retained
   binding is immutable. Worker PCs cover append/IO/retry/failure/exit; each
   producer or callback critical section is atomic with per-ticket state.
   Modulo in Policy merely selects representative test outcomes, not a new
   production arithmetic assumption requiring a separate arithmetic proof.
   Binding observes current blocked trace availability, unlike acquisition
   identity retention, which still attempts bounded append while blocked.
   Completion only
   proves producer/admission evidence; data integrity stays NOT_EVALUATED.
   Actual driver/cache/preparation/lifecycle wiring is NOT covered here. *)
ASSUME /\ Items \in Nat /\ Slots \in 1..2 /\ Cap \in Nat
       /\ Pattern \in {"accepted","mixed","disabled","rejectedAfterBind"}
       /\ Fault \in {"none","retry","start","identity","binding","worker"}
       /\ Lost \in BOOLEAN
Ids == 1..Items
NoRecord == [token|->0,kind|->"none",id|->0,generation|->0]
Record(token,kind,id,generation) == [token|->token,kind|->kind,id|->id,generation|->generation]
Policy(i) == IF Pattern\in{"accepted","rejectedAfterBind"} THEN "A" ELSE IF Pattern="disabled" THEN "E"
             ELSE IF i%3=2 THEN "A" ELSE IF i%3=1 THEN "E" ELSE "R"
VARIABLES r,t,w,q,ranges,committed,history,config,c,bad
core == <<r,t,w,q,ranges,committed>>
audit == <<history,config,c,bad>>
vars == <<core,audit>>
Born == 1..r.produced
Open == {i\in Born:t[i].outcome="N"}
ValidSettlement(i,owner,keymatch,wanted) ==
    /\ i\in Open /\ owner /\ keymatch
    /\ wanted#"A" \/ (t[i].identity /\ t[i].binding#0)
PendingDetails == Len(ranges)+IF w.claim=0 THEN 0 ELSE 1
Closing == r.frozen /\ Open={} /\ ranges= <<>> /\ w.claim=0
CanAppend == Len(q)<Slots /\ ~w.failed
NewToken == w.lastToken+1
Init == /\ r=[produced|->0,frozen|->FALSE,final|->0,missing|->{},omitted|->{},a|->0,e|->0,x|->0]
        /\ t=[i\in Ids|->[identity|->FALSE,binding|->0,outcome|->"N",termCount|->0,bindAttempted|->FALSE]]
        /\ w=[pc|->IF Fault="start" THEN "failed" ELSE "idle",failed|->Fault="start",
               claim|->0,claimToken|->0,lastToken|->1,committedToken|->0,io|->NoRecord,
               due|->FALSE,retryReady|->FALSE,retried|->FALSE,stopToken|->0,
               summaryToken|->0,terminal|->FALSE,blocked|->FALSE,complete|->FALSE,released|->FALSE]
        /\ q= <<Record(1,"start",0,0)>> /\ ranges= <<>>
        /\ committed=[ids|->{},bindings|->{},ranges|->{},summary|->FALSE]
        /\ history=[ids|->{},bindings|->{},acked|->{},refused|->{}]
        /\ config=1 /\ c=[pc|->"idle",calls|->0,expired|->FALSE,success|->FALSE]
        /\ bad=FALSE

Acquire == /\ ~r.frozen /\ r.produced<Items
           /\ LET i==r.produced+1
                  credit==CanAppend /\ ~(Fault="identity" /\ i=1)
              IN /\ r'=[r EXCEPT !.produced=i,!.missing=IF credit THEN @ ELSE @\cup{i}]
                 /\ t'=[t EXCEPT ![i].identity=credit]
                 /\ q'=IF credit THEN Append(q,Record(NewToken,"identity",i,0)) ELSE q
                 /\ w'=IF credit THEN [w EXCEPT !.lastToken=NewToken] ELSE w
                 /\ history'=IF credit THEN [history EXCEPT !.ids=@\cup{i}] ELSE history
           /\ UNCHANGED <<ranges,committed,config,c,bad>>

Bind(i) == /\ i\in Open /\ Policy(i)="A" /\ t[i].binding=0
           /\ LET credit==t[i].identity /\ CanAppend /\ ~w.blocked /\ ~(Fault="binding" /\ i=1)
              IN /\ t'=[t EXCEPT ![i].bindAttempted=TRUE,![i].binding=IF credit THEN config ELSE 0]
                 /\ q'=IF credit THEN Append(q,Record(NewToken,"binding",i,config)) ELSE q
                 /\ w'=IF credit THEN [w EXCEPT !.lastToken=NewToken] ELSE w
                 /\ history'=IF credit THEN [history EXCEPT !.bindings=@\cup{i}]
                              ELSE [history EXCEPT !.refused=@\cup{i}]
           /\ UNCHANGED <<r,ranges,committed,config,c,bad>>

Settle(i) == /\ i\in Open /\ ~(Lost /\ i=1)
             /\ Policy(i)#"A" \/ t[i].bindAttempted
             /\ LET status==IF Policy(i)="A" /\ (t[i].binding=0 \/ Pattern="rejectedAfterBind") THEN "R" ELSE Policy(i)
                    detail==status#"A"
                    room==PendingDetails<Cap
                IN /\ t'=[t EXCEPT ![i].outcome=status,![i].termCount=@+1]
                   /\ r'=[r EXCEPT !.a=@+IF status="A" THEN 1 ELSE 0,
                          !.e=@+IF status="E" THEN 1 ELSE 0,
                          !.x=@+IF status="R" THEN 1 ELSE 0,
                          !.omitted=IF detail /\ ~room THEN @\cup{i} ELSE @]
                   /\ ranges'=IF detail /\ room THEN Append(ranges,i) ELSE ranges
             /\ UNCHANGED <<w,q,committed,audit>>

ChangeConfig == /\ config=1 /\ config'=2 /\ UNCHANGED <<core,history,c,bad>>
InvalidRequests == {req\in (0..Items) \X BOOLEAN \X BOOLEAN \X {"A","E","R"}:
                    req[1]\notin Open \/ ~req[2] \/ ~req[3] \/
                    (req[1]\in Open /\ req[4]="A" /\ (~t[req[1]].identity \/ t[req[1]].binding=0))}
InvalidAttempt == /\ bad'\in {ValidSettlement(req[1],req[2],req[3],req[4]):req\in InvalidRequests}
                  /\ UNCHANGED <<core,history,config,c>>
Freeze == /\ ~r.frozen
          /\ r'=[r EXCEPT !.frozen=TRUE,!.final=r.produced]
          /\ UNCHANGED <<t,w,q,ranges,committed,audit>>
AutoFreeze == /\ r.produced=Items /\ Freeze
RequestClose == /\ c.pc\in{"idle","returned"} /\ c.calls<2
                /\ c'=[pc|->"waiting",calls|->c.calls+1,expired|->FALSE,success|->FALSE]
                /\ r'=IF r.frozen THEN r ELSE [r EXCEPT !.frozen=TRUE,!.final=r.produced]
                /\ UNCHANGED <<t,w,q,ranges,committed,history,config,bad>>
Deadline == /\ c.pc="waiting" /\ ~c.expired
            /\ c'=[c EXCEPT !.expired=TRUE] /\ UNCHANGED <<core,history,config,bad>>
ReturnClose == /\ c.pc="waiting" /\ (c.expired \/ (w.complete /\ w.released))
               /\ c'=[c EXCEPT !.pc="returned",!.success=w.complete /\ w.released]
               /\ UNCHANGED <<core,history,config,bad>>

Claim == /\ w.pc="idle" /\ w.claim=0 /\ ranges# <<>>
         /\ w'=[w EXCEPT !.claim=Head(ranges)] /\ ranges'=Tail(ranges)
         /\ UNCHANGED <<r,t,q,committed,audit>>
AppendClaim == /\ w.pc="idle" /\ w.claim#0 /\ w.claimToken=0 /\ CanAppend
               /\ q'=Append(q,Record(NewToken,"range",w.claim,0))
               /\ w'=[w EXCEPT !.claimToken=NewToken,!.lastToken=NewToken]
               /\ UNCHANGED <<r,t,ranges,committed,audit>>
Due == /\ w.pc="idle" /\ q# <<>> /\ ~w.due
       /\ w'=[w EXCEPT !.due=TRUE] /\ UNCHANGED <<r,t,q,ranges,committed,audit>>
BeginIO == /\ w.pc="idle" /\ q# <<>> /\ (w.due \/ w.claim#0 \/ Closing)
           /\ w'=[w EXCEPT !.pc="io",!.io=Head(q)]
           /\ UNCHANGED <<r,t,q,ranges,committed,audit>>
FailIO == /\ w.pc="io" /\ Fault="retry" /\ ~w.retried
          /\ w'=[w EXCEPT !.pc="retry",!.retried=TRUE,!.retryReady=FALSE,!.io=NoRecord,!.blocked=TRUE]
          /\ UNCHANGED <<r,t,q,ranges,committed,audit>>
FatalIO == /\ w.pc="io" /\ Fault="worker"
           /\ w'=[w EXCEPT !.pc="failed",!.failed=TRUE,!.io=NoRecord]
           /\ UNCHANGED <<r,t,q,ranges,committed,audit>>
FatalIdle == /\ w.pc="idle" /\ Fault="worker" /\ q= <<>>
             /\ w'=[w EXCEPT !.pc="failed",!.failed=TRUE]
             /\ UNCHANGED <<r,t,q,ranges,committed,audit>>
FailedRelease == /\ w.pc="failed" /\ ~w.released /\ Closing /\ q= <<>>
                 /\ w'=[w EXCEPT !.released=TRUE]
                 /\ UNCHANGED <<r,t,q,ranges,committed,audit>>
RetryDue == /\ w.pc="retry" /\ ~w.retryReady
            /\ w'=[w EXCEPT !.retryReady=TRUE] /\ UNCHANGED <<r,t,q,ranges,committed,audit>>
Retry == /\ w.pc="retry" /\ w.retryReady
         /\ w'=[w EXCEPT !.pc="idle"] /\ UNCHANGED <<r,t,q,ranges,committed,audit>>
CommitIO == /\ w.pc="io"
            /\ LET record==w.io IN
               /\ committed'=[committed EXCEPT
                    !.ids=IF record.kind="identity" THEN @\cup{record.id} ELSE @,
                    !.bindings=IF record.kind="binding" THEN @\cup{record.id} ELSE @,
                    !.ranges=IF record.kind="range" THEN @\cup{record.id} ELSE @,
                    !.summary=@ \/ record.kind="summary"]
               /\ w'=[w EXCEPT !.pc="idle",!.committedToken=record.token,!.io=NoRecord,!.due=FALSE,!.blocked=FALSE]
            /\ q'=Tail(q) /\ UNCHANGED <<r,t,ranges,audit>>
Ack == /\ w.pc="idle" /\ w.claim#0 /\ w.claimToken#0
       /\ w.committedToken>=w.claimToken
       /\ history'=[history EXCEPT !.acked=@\cup{w.claim}]
       /\ w'=[w EXCEPT !.claim=0,!.claimToken=0]
       /\ UNCHANGED <<r,t,q,ranges,committed,config,c,bad>>
AppendStop == /\ w.pc="idle" /\ Closing /\ q= <<>> /\ w.stopToken=0
              /\ q'=Append(q,Record(NewToken,"stop",r.final,0))
              /\ w'=[w EXCEPT !.stopToken=NewToken,!.lastToken=NewToken]
              /\ UNCHANGED <<r,t,ranges,committed,audit>>
AppendSummary == /\ w.pc="idle" /\ Closing /\ w.stopToken#0 /\ w.summaryToken=0 /\ CanAppend
                 /\ q'=Append(q,Record(NewToken,"summary",r.final,0))
                 /\ w'=[w EXCEPT !.summaryToken=NewToken,!.lastToken=NewToken]
                 /\ UNCHANGED <<r,t,ranges,committed,audit>>
Finish == /\ w.pc="idle" /\ Closing /\ w.summaryToken#0
          /\ w.committedToken>=w.summaryToken
          /\ w'=[w EXCEPT !.pc="exit",!.terminal=TRUE,!.complete=r.missing={} /\ r.omitted={}]
          /\ UNCHANGED <<r,t,q,ranges,committed,audit>>
Exit == /\ w.pc="exit"
        /\ w'=[w EXCEPT !.pc="done",!.released=q= <<>> /\ Open={} /\ ranges= <<>> /\ w.claim=0]
        /\ UNCHANGED <<r,t,q,ranges,committed,audit>>

ProducerStep == Acquire \/ (\E i\in Ids:Bind(i))
SettlementStep == \E i\in Ids:Settle(i)
WriterStep == Claim \/ AppendClaim \/ Due \/ BeginIO \/ FailIO \/ FatalIO \/ FatalIdle \/ FailedRelease
              \/ RetryDue \/ Retry \/ CommitIO \/ Ack \/ AppendStop \/ AppendSummary \/ Finish \/ Exit
OwnedStep == ProducerStep \/ SettlementStep \/ WriterStep \/ AutoFreeze \/ Deadline \/ ReturnClose
Next == OwnedStep \/ RequestClose \/ ChangeConfig \/ InvalidAttempt
Spec == Init /\ [][Next]_vars /\ WF_vars(OwnedStep)

TypeOK == /\ r.produced\in 0..Items /\ r.final\in 0..Items /\ r.frozen\in BOOLEAN
          /\ r.missing\subseteq Born /\ r.omitted\subseteq Born
          /\ r.a\in Nat /\ r.e\in Nat /\ r.x\in Nat
          /\ \A i\in Ids:t[i].outcome\in{"N","A","E","R"} /\ t[i].termCount\in 0..1
          /\ w.pc\in{"idle","io","retry","failed","exit","done"}
          /\ config\in 1..2 /\ c.success\in BOOLEAN
DispositionConservation == r.produced=r.a+r.e+r.x+Cardinality(Open)
AcceptedHasCredit == \A i\in Born:t[i].outcome="A" =>
                       t[i].identity /\ t[i].binding#0 /\ i\in history.ids /\ i\in history.bindings
IdentityDetailTruth == /\ r.missing={i\in Born:~t[i].identity}
                       /\ history.ids=Born\r.missing
RangePartition == {i\in Born:t[i].outcome\in{"E","R"}}=
                  {ranges[k]:k\in 1..Len(ranges)} \cup (IF w.claim=0 THEN {} ELSE {w.claim})
                   \cup history.acked \cup r.omitted
BoundedOwnership == /\ Len(q)<=Slots /\ PendingDetails<=Cap
                    /\ w.pc="io" => q# <<>> /\ w.io=Head(q)
ClaimPublicationTruth == history.acked\subseteq committed.ranges
TerminalTruth == /\ w.terminal => committed.summary /\ w.summaryToken#0 /\ w.committedToken>=w.summaryToken
                 /\ w.complete => (w.terminal /\ Closing /\ r.missing={} /\ r.omitted={}
                     /\ committed.ids=Born /\ committed.bindings={i\in Born:t[i].binding#0})
                 /\ w.released => w.pc\in{"done","failed"} /\ q= <<>> /\ Closing
                 /\ c.success => w.complete /\ w.released
InvalidRequestsHonest == ~bad
BindingPinned == [][(\A i\in Born:t[i].binding#0 => t'[i].binding=t[i].binding)]_vars
FrozenBoundary == [][(r.frozen => r'.produced=r.final /\ r'.final=r.final)]_vars
ClaimTokenStable == [][((w.claim#0 /\ w.claimToken#0 /\ w'.claim=w.claim) => w'.claimToken=w.claimToken)]_vars
DueNotPostponed == [][((q# <<>> /\ q'# <<>> /\ w.due /\ q'[1].token=q[1].token) => w'.due)]_vars
CloseReturns == c.pc="waiting" ~> c.pc="returned"
HealthyCompletes == (Fault\notin{"start","worker"} /\ ~Lost) => <> (w.pc="done")

IdentityOmitted == r.missing#{}
BindingRefused == history.refused#{}
AcquiredBeforeSettlement == Open#{}
LateBound == r.frozen /\ \E i\in Open:t[i].binding#0
OutOfOrder == \E i,j\in Born:i<j /\ t[i].outcome="N" /\ t[j].outcome#"N"
FrozenPending == r.frozen /\ Open#{}
TraceFull == Len(q)=Slots
RangeOmitted == r.omitted#{}
RetryOwned == w.pc="retry" /\ q# <<>>
ExactClaimAcked == history.acked#{}
IncompleteReleased == w.released /\ ~w.complete
SummaryBeforeExit == w.pc="exit" /\ committed.summary /\ ~w.released
TimeoutRetained == c.pc="returned" /\ ~c.success /\ (Open#{} \/ q# <<>>)
ConfigChangedOldBinding == config=2 /\ \E i\in Born:t[i].binding=1
EmptyDone == r.produced=0 /\ w.pc="done"
FailedReleasedWithoutTerminal == w.pc="failed" /\ w.released /\ ~w.terminal
BoundThenRejected == \E i\in Born:t[i].binding#0 /\ t[i].outcome="R"
=============================================================================

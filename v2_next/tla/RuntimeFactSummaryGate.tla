-------------------- MODULE RuntimeFactSummaryGate --------------------
EXTENDS Naturals
CONSTANTS Query, Offline, Cached, InitialRoot, InitialState, PathMode,
          Closed, AllClosed, Race, WorkerOutcome
VARIABLES c, root, count, state, worker, lock, changed
vars == <<c, root, count, state, worker, lock, changed>>
(***************************************************************************
Source spot_api.py 7253cf98e7e9c035c1d6477d2f9f414ac9fa098d544a422729c3b72b3fb5654d
5354 lines. Reused actual full-read 5355-line basis e42ba9de (CRLF SHA
ffd7ec122a3dbdbb5f1b5d471daaf152a2a14e90f86e0c68f70e872ab3ef104d), verified
LF blob47cd5152...; read COMPLETE base-to-current diff and current functions.
252-303 creation lock/adoption,3086-3094 legacy getter,3854-3913 query,
3913-3933 closeout token guard,3935-3960 ensure. Queue7fea5d98...906-910
binds callback BEFORE initialization;813-842 retries abstracted to finite result.
One synchronous call; existing owner readiness is an input. Cached does not
confer runtime authority. Root=0 absent,1 captured generation,2 replacement.
PathMode=0 current,1 existing historical,2 missing; existence/identity itself
is abstract (no Path/CSV/hash correctness proof). Worker finite ready/failed;
IO returns assumed. Snapshot reads are atomic abstraction of queue locks.
Creation/final guard and replacement serialize on real transition lock; summary
and ensure do not hold it. Race1 replacement or2 accepted-count change at sampled
query boundary, Race3 replacement AFTER successful query before final guard; Race4 clear after bootstrap.
SummaryStability applies at actual after-check only: NOT everlasting currentness.
Ensure intentionally has NO post-snapshot root check. Worker/queue construction
failure beyond selected outcome is excluded; strict query never creates a queue.
Runtime selected summary may perform owner-budgeted IO; no claim of no IO for
all runtime queries. ONLY no ownerless strict fallback is established.
Closed/AllClosed aggregate finite owners and drained/alive flags; token guard
compares ID/config/count plus all-closed and zero destination rejects (assumed
zero input here). Offline absent-owner guard compatibility is not runtime proof.
AllClosed represents the sampled aggregate closure state, independently of the earlier Closed snapshot.
Only the enumerated race points are explored, not every Python global read interleaving.
Fair finite Next scheduling and returning IO are assumptions, not Python lock guarantees.
No application shutdown/queue drain/actual allocator/RSS/lifetime theorem.
***************************************************************************)
Init == /\ root=InitialRoot /\ count=0 /\ state=InitialState
 /\ worker=[pc |-> "idle", bound |-> InitialRoot=1, read |-> FALSE, adopted |-> FALSE]
 /\ lock=0 /\ changed=FALSE
 /\ c=[pc |-> "entry", captured |-> 0, before |-> 0, token |-> 0,
        tokenCount |-> 0, created |-> FALSE, standalone |-> FALSE,
        result |-> "none", checked |-> FALSE, guard |-> FALSE,
        guardRoot |-> 0, guardCount |-> 0]
Entry == /\ c.pc="entry"
 /\ c'=[c EXCEPT !.pc=IF root=0 THEN
        (IF ~Offline THEN (IF Query THEN "missing" ELSE "createLock") ELSE "offline")
        ELSE "capture"]
 /\ UNCHANGED <<root,count,state,worker,lock,changed>>
Missing == /\ c.pc="missing" /\ c'=[c EXCEPT !.pc="done", !.result="pending"]
 /\ UNCHANGED <<root,count,state,worker,lock,changed>>
CreateLock == /\ c.pc="createLock" /\ lock=0 /\ lock'=1
 /\ c'=[c EXCEPT !.pc="create"] /\ UNCHANGED <<root,count,state,worker,changed>>
Create == /\ c.pc="create" /\ lock=1 /\ root'=1 /\ state'=0 /\ lock'=0
 /\ worker'=[worker EXCEPT !.pc="bind", !.adopted=Cached]
 /\ c'=[c EXCEPT !.pc="reread", !.created=TRUE]
 /\ UNCHANGED <<count,changed>>
Bind == /\ worker.pc="bind" /\ worker'=[worker EXCEPT !.pc="read", !.bound=TRUE]
 /\ UNCHANGED <<c,root,count,state,lock,changed>>
WorkerRead == /\ worker.pc="read" /\ worker'=[worker EXCEPT !.pc="done", !.read=TRUE]
 /\ state'=WorkerOutcome /\ UNCHANGED <<c,root,count,lock,changed>>
Reread == /\ c.pc="reread" /\ c'=[c EXCEPT !.pc=IF root=0 THEN "missing" ELSE "capture"]
 /\ UNCHANGED <<root,count,state,worker,lock,changed>>
Capture == /\ c.pc="capture" /\ c'=[c EXCEPT !.pc="select", !.captured=root, !.before=count]
 /\ UNCHANGED <<root,count,state,worker,lock,changed>>
Select == /\ c.pc="select"
 /\ c'=[c EXCEPT !.pc=IF PathMode=2 THEN "done" ELSE "sample",
                  !.result=IF PathMode=2 THEN "error" ELSE @]
 /\ UNCHANGED <<root,count,state,worker,lock,changed>>
Sample == /\ c.pc="sample"
 /\ c'=[c EXCEPT !.pc=IF state=0 THEN "done" ELSE IF Query /\ state=1 THEN "after" ELSE "done",
       !.result=IF state=0 THEN "pending" ELSE IF Query /\ state=1 THEN "none"
                    ELSE IF state=1 THEN "ready" ELSE "failed"]
 /\ UNCHANGED <<root,count,state,worker,lock,changed>>
After == /\ c.pc="after"
 /\ c'=[c EXCEPT !.pc=IF root=c.captured /\ count=c.before /\ (~Closed \/ AllClosed) THEN "guardLock" ELSE "done",
       !.checked=(root=c.captured /\ count=c.before),
       !.result=IF root=c.captured /\ count=c.before /\ (~Closed \/ AllClosed) THEN "summary" ELSE "pending",
       !.token=c.captured, !.tokenCount=c.before]
 /\ UNCHANGED <<root,count,state,worker,lock,changed>>
OfflineCall == /\ c.pc="offline"
 /\ c'=[c EXCEPT !.pc="done", !.standalone=TRUE, !.result="offline"]
 /\ UNCHANGED <<root,count,state,worker,lock,changed>>
ChangeLock == /\ ~changed /\ Race>0 /\ lock=0
 /\ ((Race<3 /\ c.pc\in{"sample","after"}) \/ (Race=3 /\ c.pc="guardLock") \/ (Race=4 /\ c.pc="reread"))
 /\ lock'=2 /\ UNCHANGED <<c,root,count,state,worker,changed>>
Change == /\ lock=2 /\ changed'=TRUE /\ lock'=0
 /\ root'=(IF Race=4 THEN 0 ELSE IF Race=2 THEN root ELSE 2) /\ count'=(IF Race=2 THEN 1 ELSE count)
 /\ UNCHANGED <<c,state,worker>>
GuardLock == /\ c.pc="guardLock" /\ lock=0 /\ lock'=1
 /\ c'=[c EXCEPT !.pc="guard"] /\ UNCHANGED <<root,count,state,worker,changed>>
Guard == /\ c.pc="guard" /\ lock=1 /\ lock'=0
 /\ c'=[c EXCEPT !.pc="done", !.guard=(root=c.token /\ count=c.tokenCount /\ AllClosed),
       !.guardRoot=root, !.guardCount=count]
 /\ UNCHANGED <<root,count,state,worker,changed>>
Done == /\ c.pc="done" /\ UNCHANGED vars
Next == Done \/ Entry \/ Missing \/ CreateLock \/ Create \/ Bind \/ WorkerRead \/ Reread \/ Capture
 \/ Select \/ Sample \/ After \/ OfflineCall \/ ChangeLock \/ Change \/ GuardLock \/ Guard
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
TypeOK == /\ root\in0..2 /\ count\in0..1 /\ lock\in0..2 /\ state\in0..2
 /\ c.pc\in{"entry","missing","createLock","create","reread","capture","select","sample","after","offline","guardLock","guard","done"}
RuntimeAuthority == ~Offline => ~c.standalone
QueryNoBootstrap == Query => ~c.created
EnsureBootstrap == (~Query /\ ~Offline /\ InitialRoot=0 /\ c.result\in{"ready","pending","failed"}) => c.created
WorkerBudget == worker.read => worker.bound
PathSafe == c.result\in{"summary","ready"} => PathMode#2
SummaryStable == c.result="summary" => c.checked
ClosedGate == (c.result="summary" /\ Closed) => AllClosed
Tokens == c.result="summary" => (c.token=c.captured /\ c.tokenCount=c.before)
GuardSafe == c.guard => (c.guardRoot=c.token /\ c.guardCount=c.tokenCount /\ AllClosed)
Progress == <> (c.pc="done")
MissingPending == c.result="pending" /\ InitialRoot=0 /\ ~c.created
LazyReady == c.result="ready" /\ c.created
LazyPending == c.result="pending" /\ c.created
LazyFailed == c.result="failed" /\ c.created
Adopted == worker.adopted /\ worker.bound
OfflineReached == c.result="offline"
Historical == PathMode=1 /\ c.result="summary"
Mismatch == c.result="error"
ChangedRejected == changed /\ c.result="pending"
GuardRejected == c.pc="done" /\ c.result="summary" /\ ~c.guard
ClearedPending == changed /\ root=0 /\ c.created /\ c.result="pending"
ClosedSuccess == c.guard
======================================================================

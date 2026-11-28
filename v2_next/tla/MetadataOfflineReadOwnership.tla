---------------- MODULE MetadataOfflineReadOwnership ----------------
EXTENDS Naturals, Sequences, TLC
(* repository.py SHA256 1f8be34608110ffb6ad4075b8469e0e32fcbe718bc8e4341ed6d99326f77379f.
   Offline maps 536-537; aggregate Lock 592/reserve 960-976;
   manual guard 1623-1627; ExitStack callers 1638-1749,1781-1810;
   offline branch 1819-1841; raw read/close 1889-1912;
   start/stop guards 671-672,755-758; unresolved reporting 4874-4876.
   This finite protocol has no producer receipt, generation, queue/CV or
   budget wait. Callers=0/1/2, one peer admission, optionally same path
   and ordered retry. Update RLock serializes raw readers; separate runtime
   Lock protects charge/maps. The outer caller precheck is conservatively
   represented by the authoritative inner check after obtaining update lock.
   Mode at FailAt:0 success,1 read I/O error,2 decode error,3 close fails
   with handle open,4 close raises after handle closed. Others succeed.
   Supported dictionary payload only. Source credit normalizes conservative
   9*(TRACE_SEGMENT_BYTE_LIMIT+1)+8192; no byte-formula/allocator/RSS proof.
   No arbitrary external exception/traceback/nested-string retention;
   ordinary catch/log cleanup finishes before ExitStack callbacks.
   Context managers unwind normally; no asynchronous OOM/interruption,
   callback-registration failure or callback failure. Thus actual/frame lock
   ownership cannot diverge in scope. Allocating file open/read/decode and
   map/callback creation can fail in Python; only selected ordinary outcomes
   here, not all allocation exits. Normal finite consumer outcomes include
   normal, early and caught consumer error, all with identical source unwind.
   Map owner IDs denote separate handle and reservation maps, not producer
   receipts. A closed uncertain marker blocks retry but owns no open handle.
   Unclosed handle/reservation is terminal manual recovery, never clean done.
   No manual recovery or later map deletion is modeled. One peer's credit
   remains owned; source cleanup cannot free it. Weak fairness per finite
   caller/peer; no time bound or guaranteed completion of blocking real I/O.
   Whole filesystem publication, unbounded calls, nesting, GC and rest of7.2
   excluded. Start/stop interpretation is source mapping, not full lifecycle. *)
CONSTANTS Callers, Capacity, Base, Credit, Peer, Mode, FailAt, SamePath, Ordered, Outcome
VARIABLES c, charged, runtimeLock, readLock, peerHeld, peerPC, failures, handles, reservations
Ids == 1..Callers
Paths == 1..Callers
PathOf(i) == IF SamePath THEN 1 ELSE i
Failure(i) == IF i = FailAt THEN Mode ELSE 0
vars == <<c,charged,runtimeLock,readLock,peerHeld,peerPC,failures,handles,reservations>>
maps == <<failures,handles,reservations>>
RECURSIVE Total(_)
Total(n) == IF n=0 THEN 0 ELSE c[n].held+Total(n-1)
Terminal(i) == c[i].pc \in {"done","retained"}
Init == /\ c = [i \in Ids |-> [pc |-> "new", held |-> 0, owner |-> "free",
             root |-> FALSE, raw |-> FALSE, error |-> FALSE, handle |-> FALSE,
             admitted |-> FALSE, marked |-> FALSE, seen |-> 0, releases |-> 0,
             callbacks |-> <<>>, result |-> "none"]]
        /\ charged=Base /\ runtimeLock=0 /\ readLock=0 /\ peerHeld=0 /\ peerPC="new"
        /\ failures=[p \in Paths |-> 0] /\ handles=failures /\ reservations=failures
TakeRead(i) == /\ c[i].pc="new" /\ readLock=0
               /\ (IF ~Ordered \/ i=1 THEN TRUE ELSE Terminal(i-1))
               /\ readLock'=i /\ c'=[c EXCEPT ![i].pc="guard"]
               /\ UNCHANGED <<charged,runtimeLock,peerHeld,peerPC,maps>>
TakeRuntime(i) == /\ c[i].pc \in {"guard","reserve","mark","handoff","release"} /\ runtimeLock=0
                  /\ runtimeLock'=i /\ c'=[c EXCEPT ![i].pc=CASE @="guard"->"guardLocked" [] @="reserve"->"reserveLocked" [] @="mark"->"markLocked" [] @="handoff"->"handoffLocked" [] OTHER->"releaseLocked"]
                  /\ UNCHANGED <<charged,readLock,peerHeld,peerPC,maps>>
CheckPath(i) == /\ c[i].pc="guardLocked" /\ runtimeLock=i
                /\ c'=[c EXCEPT ![i].seen=failures[PathOf(i)],
                       ![i].pc=IF failures[PathOf(i)]#0 THEN "blocked" ELSE "reserve",
                       ![i].result=IF failures[PathOf(i)]#0 THEN "blocked" ELSE @]
                /\ runtimeLock'=0 /\ UNCHANGED <<charged,readLock,peerHeld,peerPC,maps>>
Reserve(i) == /\ c[i].pc="reserveLocked" /\ runtimeLock=i
              /\ IF charged+Credit<=Capacity
                 THEN /\ charged'=charged+Credit
                      /\ c'=[c EXCEPT ![i].pc="open", ![i].held=Credit, ![i].owner="reader", ![i].admitted=TRUE]
                 ELSE /\ UNCHANGED charged
                      /\ c'=[c EXCEPT ![i].pc="blocked", ![i].result="denied"]
              /\ runtimeLock'=0 /\ UNCHANGED <<readLock,peerHeld,peerPC,maps>>
BlockedReturn(i) == /\ c[i].pc="blocked" /\ readLock=i
                    /\ c'=[c EXCEPT ![i].pc="done"] /\ readLock'=0
                    /\ UNCHANGED <<charged,runtimeLock,peerHeld,peerPC,maps>>
Open(i) == /\ c[i].pc="open" /\ c'=[c EXCEPT ![i].pc="read", ![i].handle=TRUE]
           /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
Read(i) == /\ c[i].pc="read"
           /\ c'=[c EXCEPT ![i].pc="closeHandle", ![i].raw=TRUE, ![i].error=(Failure(i)=1)]
           /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
CloseHandle(i) == /\ c[i].pc="closeHandle"
                  /\ c'=[c EXCEPT ![i].handle=(Failure(i)=3),
                         ![i].error=(@ \/ Failure(i) \in {3,4}),
                         ![i].pc=IF Failure(i) \in {3,4} THEN "mark" ELSE IF c[i].error THEN "handoff" ELSE "parse"]
                  /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
MarkFailure(i) == /\ c[i].pc="markLocked" /\ runtimeLock=i
                  /\ failures'=[failures EXCEPT ![PathOf(i)]=i]
                  /\ handles'=[handles EXCEPT ![PathOf(i)]=IF c[i].handle THEN i ELSE 0]
                  /\ c'=[c EXCEPT ![i].pc="handoff", ![i].marked=TRUE]
                  /\ runtimeLock'=0 /\ UNCHANGED <<charged,readLock,peerHeld,peerPC,reservations>>
Parse(i) == /\ c[i].pc="parse"
            /\ c'=[c EXCEPT ![i].pc="handoff", ![i].error=(Failure(i)=2),
                   ![i].root=(Failure(i)#2), ![i].raw=(Failure(i)=2)]
            /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
Handoff(i) == /\ c[i].pc="handoffLocked" /\ runtimeLock=i
              /\ reservations'=[reservations EXCEPT ![PathOf(i)]=IF handles[PathOf(i)]#0 THEN i ELSE @]
              /\ c'=[c EXCEPT ![i].owner=IF handles[PathOf(i)]#0 THEN "retained" ELSE "caller",
                     ![i].callbacks=IF handles[PathOf(i)]#0 THEN <<>> ELSE <<"release">>,
                     ![i].pc=IF c[i].root THEN "registerClear" ELSE "return"]
              /\ runtimeLock'=0 /\ UNCHANGED <<charged,readLock,peerHeld,peerPC,failures,handles>>
RegisterClear(i) == /\ c[i].pc="registerClear"
                    /\ c'=[c EXCEPT ![i].pc="return", ![i].callbacks=Append(@,"clear")]
                    /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
ReturnRead(i) == /\ c[i].pc="return" /\ readLock=i
                 /\ c'=[c EXCEPT ![i].pc=IF c[i].error THEN "catch" ELSE "use"] /\ charged'=charged
                 /\ readLock'=0 /\ UNCHANGED <<runtimeLock,peerHeld,peerPC,maps>>
Use(i) == /\ c[i].pc="use"
          /\ c'=[c EXCEPT ![i].pc="close", ![i].result=CASE Outcome=1->"early" [] Outcome=2->"consumerError" [] OTHER->"normal"]
          /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
CatchDone(i) == /\ c[i].pc="catch"
                /\ c'=[c EXCEPT ![i].error=FALSE, ![i].raw=FALSE, ![i].result="readError",
                       ![i].pc=IF c[i].owner="retained" THEN "retained" ELSE "close"]
                /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
Top(i) == c[i].callbacks[Len(c[i].callbacks)]
Pop(i) == SubSeq(c[i].callbacks,1,Len(c[i].callbacks)-1)
Clear(i) == /\ c[i].pc="close" /\ Top(i)="clear"
            /\ c'=[c EXCEPT ![i].root=FALSE, ![i].callbacks=Pop(i)]
            /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
PrepareRelease(i) == /\ c[i].pc="close" /\ Top(i)="release"
                     /\ c'=[c EXCEPT ![i].pc="release"]
                     /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
Release(i) == /\ c[i].pc="releaseLocked" /\ runtimeLock=i
              /\ charged'=charged-c[i].held
              /\ c'=[c EXCEPT ![i].pc="done", ![i].held=0, ![i].owner="free", ![i].callbacks=Pop(i), ![i].releases=@+1]
              /\ runtimeLock'=0 /\ UNCHANGED <<readLock,peerHeld,peerPC,maps>>
PeerTake == /\ peerPC="new" /\ runtimeLock=0
            /\ runtimeLock'=Callers+1 /\ peerPC'="locked"
            /\ UNCHANGED <<c,charged,readLock,peerHeld,maps>>
PeerAdmit == /\ peerPC="locked" /\ runtimeLock=Callers+1
             /\ peerHeld'=IF charged+Peer<=Capacity THEN Peer ELSE 0
             /\ charged'=charged+peerHeld' /\ peerPC'="done" /\ runtimeLock'=0
             /\ UNCHANGED <<c,readLock,maps>>
Caller(i) == TakeRead(i) \/ TakeRuntime(i) \/ CheckPath(i) \/ Reserve(i) \/ BlockedReturn(i)
             \/ Open(i) \/ Read(i) \/ CloseHandle(i) \/ MarkFailure(i) \/ Parse(i) \/ Handoff(i)
             \/ RegisterClear(i) \/ ReturnRead(i) \/ Use(i) \/ CatchDone(i) \/ Clear(i) \/ PrepareRelease(i) \/ Release(i)
AllReturned == \A i \in Ids: Terminal(i)
Next == (\E i \in Ids: Caller(i)) \/ PeerTake \/ PeerAdmit \/ (AllReturned /\ peerPC="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ (\A i \in Ids: WF_vars(Caller(i))) /\ WF_vars(PeerTake) /\ WF_vars(PeerAdmit)
TypeOK == /\ DOMAIN c=Ids /\ DOMAIN failures=Paths /\ DOMAIN handles=Paths /\ DOMAIN reservations=Paths
          /\ charged \in Nat /\ peerHeld \in {0,Peer} /\ runtimeLock \in 0..(Callers+1) /\ readLock \in 0..Callers
          /\ peerPC \in {"new","locked","done"}
          /\ \A p \in Paths: /\ failures[p] \in 0..Callers /\ handles[p] \in 0..Callers /\ reservations[p] \in 0..Callers
          /\ \A i \in Ids:
             /\ c[i].pc \in {"new","guard","guardLocked","reserve","reserveLocked","blocked","open","read","closeHandle","mark","markLocked","parse","handoff","handoffLocked","registerClear","return","use","catch","close","release","releaseLocked","done","retained"}
             /\ c[i].held \in {0,Credit} /\ c[i].owner \in {"free","reader","caller","retained"}
             /\ c[i].root \in BOOLEAN /\ c[i].raw \in BOOLEAN /\ c[i].error \in BOOLEAN /\ c[i].handle \in BOOLEAN
             /\ c[i].admitted \in BOOLEAN /\ c[i].marked \in BOOLEAN /\ c[i].seen \in 0..Callers /\ c[i].releases \in Nat
             /\ c[i].callbacks \in {<<>>,<<"release">>,<<"release","clear">>}
             /\ c[i].result \in {"none","blocked","denied","normal","early","consumerError","readError"}
BudgetBound == charged<=Capacity
Conservation == charged=Base+peerHeld+Total(Callers)
LiveOwned == \A i \in Ids: (c[i].root \/ c[i].raw \/ c[i].error \/ c[i].handle) =>
             (c[i].held=Credit /\ c[i].owner \in {"reader","caller","retained"})
UseIntact == \A i \in Ids: c[i].pc="use" => (c[i].root /\ ~c[i].error /\ c[i].owner="caller")
ReleaseOnce == \A i \in Ids: c[i].releases <= (IF c[i].admitted THEN 1 ELSE 0)
CleanDone == \A i \in Ids: c[i].pc="done" =>
             (~c[i].root /\ ~c[i].raw /\ ~c[i].error /\ ~c[i].handle /\ c[i].held=0 /\ c[i].callbacks = <<>>)
RetainedOwned == \A i \in Ids: c[i].pc="retained" =>
                 (c[i].handle /\ c[i].held=Credit /\ c[i].owner="retained" /\ c[i].releases=0 /\
                  handles[PathOf(i)]=i /\ reservations[PathOf(i)]=i /\ c[i].callbacks = <<>>)
RetryGuard == \A i \in Ids: c[i].seen#0 => ~c[i].admitted
MarkerStable == \A i \in Ids: c[i].marked =>
                (failures[PathOf(i)]=i /\ (Failure(i)=4 => (handles[PathOf(i)]=0 /\ reservations[PathOf(i)]=0)))
NoFailedDelivery == \A i \in Ids: c[i].error => ~c[i].root
CleanupOrder == \A i \in Ids: c[i].pc \in {"release","releaseLocked"} =>
                (~c[i].root /\ ~c[i].raw /\ ~c[i].error /\ ~c[i].handle)
Progress == <>(AllReturned /\ peerPC="done")
Idle == Callers=0 /\ AllReturned
Denied == \E i \in Ids: c[i].result="denied"
Used == \E i \in Ids: c[i].pc="use"
Clean == \E i \in Ids: c[i].pc="done" /\ c[i].admitted
ErrorCatch == \E i \in Ids: c[i].pc="catch" /\ c[i].error
Retained == \E i \in Ids: c[i].pc="retained"
ClosedMarker == \E i \in Ids: c[i].pc="done" /\ c[i].marked /\ Failure(i)=4
BlockedRetry == \E i \in Ids: c[i].pc="done" /\ c[i].result="blocked"
Overlap == Callers=2 /\ c[1].held=Credit /\ c[2].held=Credit
PeerFull == peerHeld>0 /\ charged=Capacity
==============================================================

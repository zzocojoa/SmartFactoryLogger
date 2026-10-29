---------------- MODULE MetadataReadOwnership ----------------
EXTENDS Naturals, Sequences, TLC
(* Source repository.py SHA256
   e45a49450ff9e5b75f7272245e9ea3edc0861069fddf3d1364512a57326fe3f6.
   refresh ExitStack 1637-1748; suppression 1780-1809;
   registered read 1811-1863; reserve/release 959-975.
   One/two caller frames; optional one-level nested refresh->suppression
   at 1658 or 1741. Read lock is released before caller use. Nested case
   represents the pre-stage 1658 call (no outer stage RLock held).
   Runtime mutex and read/update RLock are separate. No condition variable,
   budget wait, queue slots or infinite stream exists in this protocol.
   Credit is a positive conservative normalized source-workspace bound,
   not an arithmetic proof of 9*(bytes+1)+8192 or container/RSS accounting.
   Successful identity/hash/schema read only: decode/read-phase errors and
   traceback lifetime, uncertain read handles, offline/unregistered reads,
   OOM/async interruption during callback registration/cleanup excluded.
   Root clear invalidates shared references to that same dictionary; no
   caller/callee retains nested source strings independently after use.
   Stage/peer credit is separate, not released by source ExitStack.
   Consumer paths are finite normal/early/caught-error and selected nested
   call. Error callbacks do not raise; standard ExitStack LIFO semantics.
   Weak fairness per caller and peer is sufficient for finite contenders;
   no claim of arbitrary scheduler fairness, unbounded reentrancy, actual
   filesystem publication or progress of permanently blocked real I/O. *)
CONSTANTS Callers, Capacity, Base, Credit, Peer, Outcome, Nested
VARIABLES c, charged, runtimeLock, readLock, peerHeld, peerPC
Ids == 1..Callers
vars == <<c,charged,runtimeLock,readLock,peerHeld,peerPC>>
RECURSIVE Total(_)
Total(n) == IF n = 0 THEN 0 ELSE c[n].held + Total(n-1)
Init == /\ c = [i \in Ids |-> [pc |-> "new", held |-> 0, root |-> FALSE,
              owner |-> "free", callbacks |-> <<>>, admitted |-> FALSE,
              releases |-> 0, result |-> "none"]]
        /\ charged = Base /\ runtimeLock = 0 /\ readLock = 0
        /\ peerHeld = 0 /\ peerPC = "new"
CanStart(i) == ~Nested \/ i = 1 \/ c[1].pc = "child"
TakeRead(i) == /\ c[i].pc = "new" /\ CanStart(i) /\ readLock = 0
               /\ readLock' = i /\ c' = [c EXCEPT ![i].pc = "reserve"]
               /\ UNCHANGED <<charged,runtimeLock,peerHeld,peerPC>>
TakeRuntime(i) == /\ c[i].pc \in {"reserve","release"} /\ runtimeLock = 0
                  /\ runtimeLock' = i
                  /\ c' = [c EXCEPT ![i].pc = IF @ = "reserve" THEN "locked" ELSE "releaseLocked"]
                  /\ UNCHANGED <<charged,readLock,peerHeld,peerPC>>
Reserve(i) == /\ c[i].pc = "locked" /\ runtimeLock = i
              /\ IF charged + Credit <= Capacity
                 THEN /\ charged' = charged + Credit
                      /\ c' = [c EXCEPT ![i].pc = "read", ![i].held = Credit,
                                   ![i].owner = "reader", ![i].admitted = TRUE]
                      /\ UNCHANGED readLock
                 ELSE /\ c' = [c EXCEPT ![i].pc = "done", ![i].result = "denied"]
                      /\ readLock' = 0 /\ UNCHANGED charged
              /\ runtimeLock' = 0 /\ UNCHANGED <<peerHeld,peerPC>>
Read(i) == /\ c[i].pc = "read" /\ readLock = i
           /\ c' = [c EXCEPT ![i].pc = "registerRelease", ![i].root = TRUE]
           /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC>>
RegisterRelease(i) == /\ c[i].pc = "registerRelease"
                      /\ c' = [c EXCEPT ![i].pc = "registerClear", ![i].callbacks = <<"release">>]
                      /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC>>
RegisterClear(i) == /\ c[i].pc = "registerClear"
                    /\ c' = [c EXCEPT ![i].pc = "transfer", ![i].callbacks = Append(@,"clear")]
                    /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC>>
Transfer(i) == /\ c[i].pc = "transfer"
               /\ c' = [c EXCEPT ![i].pc = "return", ![i].owner = "caller"]
               /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC>>
ReturnRead(i) == /\ c[i].pc = "return" /\ readLock = i
                 /\ c' = [c EXCEPT ![i].pc = "use"] /\ charged' = charged
                 /\ readLock' = 0 /\ UNCHANGED <<runtimeLock,peerHeld,peerPC>>
Use(i) == /\ c[i].pc = "use"
          /\ c' = [c EXCEPT ![i].pc = IF Nested /\ i = 1 THEN "child" ELSE "close",
                      ![i].result = CASE Outcome = 1 -> "early" [] Outcome = 2 -> "error" [] OTHER -> "normal"]
          /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC>>
ChildDone(i) == /\ Nested /\ i = 1 /\ c[i].pc = "child" /\ c[2].pc = "done"
                /\ c' = [c EXCEPT ![i].pc = "close"]
                /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC>>
SkipChild(i) == /\ Nested /\ i = 2 /\ c[i].pc = "new" /\ c[1].result = "denied"
                /\ c' = [c EXCEPT ![i].pc = "done"]
                /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC>>
Top(i) == c[i].callbacks[Len(c[i].callbacks)]
Popped(i) == SubSeq(c[i].callbacks,1,Len(c[i].callbacks)-1)
Clear(i) == /\ c[i].pc = "close" /\ Top(i) = "clear"
            /\ c' = [c EXCEPT ![i].root = FALSE, ![i].callbacks = Popped(i)]
            /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC>>
PrepareRelease(i) == /\ c[i].pc = "close" /\ Top(i) = "release"
                     /\ c' = [c EXCEPT ![i].pc = "release"]
                     /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC>>
Release(i) == /\ c[i].pc = "releaseLocked" /\ runtimeLock = i
              /\ charged' = charged - c[i].held
              /\ c' = [c EXCEPT ![i].pc = "done", ![i].held = 0, ![i].owner = "free",
                                  ![i].callbacks = Popped(i), ![i].releases = @+1]
              /\ runtimeLock' = 0 /\ UNCHANGED <<readLock,peerHeld,peerPC>>
PeerTake == /\ peerPC = "new" /\ runtimeLock = 0
            /\ peerPC' = "locked" /\ runtimeLock' = Callers+1
            /\ UNCHANGED <<c,charged,readLock,peerHeld>>
PeerAdmit == /\ peerPC = "locked" /\ runtimeLock = Callers+1
             /\ peerHeld' = IF charged + Peer <= Capacity THEN Peer ELSE 0
             /\ charged' = charged + peerHeld' /\ peerPC' = "done" /\ runtimeLock' = 0
             /\ UNCHANGED <<c,readLock>>
Caller(i) == TakeRead(i) \/ TakeRuntime(i) \/ Reserve(i) \/ Read(i)
             \/ RegisterRelease(i) \/ RegisterClear(i) \/ Transfer(i) \/ ReturnRead(i)
             \/ Use(i) \/ ChildDone(i) \/ SkipChild(i) \/ Clear(i) \/ PrepareRelease(i) \/ Release(i)
AllDone == \A i \in Ids: c[i].pc = "done"
Next == (\E i \in Ids: Caller(i)) \/ PeerTake \/ PeerAdmit
        \/ (AllDone /\ peerPC = "done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ (\A i \in Ids: WF_vars(Caller(i)))
        /\ WF_vars(PeerTake) /\ WF_vars(PeerAdmit)
TypeOK == /\ DOMAIN c = Ids /\ charged \in Nat /\ peerHeld \in {0,Peer}
          /\ runtimeLock \in 0..(Callers+1) /\ readLock \in 0..Callers
          /\ peerPC \in {"new","locked","done"}
          /\ \A i \in Ids:
               /\ c[i].pc \in {"new","reserve","locked","read","registerRelease",
                   "registerClear","transfer","return","use","child","close","release","releaseLocked","done"}
               /\ c[i].held \in {0,Credit} /\ c[i].root \in BOOLEAN
               /\ c[i].owner \in {"free","reader","caller"}
               /\ c[i].admitted \in BOOLEAN /\ c[i].releases \in Nat
               /\ c[i].callbacks \in {<<>>,<<"release">>,<<"release","clear">>}
               /\ c[i].result \in {"none","denied","normal","early","error"}
BudgetBound == charged <= Capacity
Conservation == charged = Base + peerHeld + Total(Callers)
LiveOwned == \A i \in Ids: c[i].root => (c[i].held = Credit /\ c[i].owner \in {"reader","caller"})
UseIntact == \A i \in Ids: c[i].pc \in {"use","child"} => (c[i].root /\ c[i].owner = "caller")
ReleaseOnce == \A i \in Ids: c[i].releases <= (IF c[i].admitted THEN 1 ELSE 0)
ClosedClean == \A i \in Ids: c[i].pc = "done" => (~c[i].root /\ c[i].held = 0 /\ c[i].callbacks = <<>>)
Progress == <>(AllDone /\ peerPC = "done")
Idle == Callers = 0 /\ AllDone
Denied == \E i \in Ids: c[i].result = "denied"
Normal == \E i \in Ids: c[i].pc = "done" /\ c[i].result = "normal"
Early == \E i \in Ids: c[i].pc = "done" /\ c[i].result = "early"
Error == \E i \in Ids: c[i].pc = "done" /\ c[i].result = "error"
Overlap == Callers = 2 /\ c[1].root /\ c[2].root
NestedHeld == Nested /\ c[1].pc = "child" /\ c[2].root
ChildDenied == Nested /\ c[1].root /\ c[2].result = "denied"
PeerFull == peerHeld > 0 /\ charged = Capacity
==============================================================

---- MODULE MetadataCompatibilityRead ----
(* Baseline repository.py SHA380e73874916d917fbb45a9a431111a4123d3479d80fa290b5ccbe80190f9bb1.
 Whole unchanged source knowledge plus exact previous diffs is reused; hash,
 compatibility1422ff, reserve990ff, raw reader2009ff, maps566-567,
 start701/stop785-787 and status5030ff were reread. Existing
 MetadataOfflineReadOwnership was read in full. This models candidate SHA
 7c19cbe001cba0152a3306966cb83378e5f502c76751478f330f413e04ae7f02,
 read as unchanged whole-source knowledge plus its complete candidate diff.
 _v2_metadata_matches_current_schema1421-1462: update/runtime guard1425-1428,
 stat/reserve1429-1431, read/scalar1437-1445, catch/rootclear1446-1450,
 retained maps/refund1452-1457, canonical raise/return1460-1462.
 Raw expected-stamp check/read/close/path/parse2054-2083; maps566-567,
 lifecycle701/785/787 and status5079-5081 retain the same contracts.
 The baseline no-credit projection is preserved in
 an external copy, not a Mutation constant in this final model.

 One/two finite calls, optionally ordered and on the same path, serialize
 under update RLock. Explicit runtime Lock protects budget/maps. A finite
 peer may retain one charge throughout the scope. Guard precedes lstat;
 lstat precedes reservation; opened stamp precedes allocation/read; remaining
 extent/stamp checks precede scalar success. Credit=9*(extent+1)+buffer is
 the existing source-read contract, NOT a proof of JSON arithmetic or RSS.
 Model flags denote potentially large raw/payload/schema/error/frame roots.
 Catch models handler-body completed-frame cleanup while error/doc stays
 live; ExitCatch drops the exception/doc; Clear is finally payload/schema
 cleanup. All precede refund and scalar/canonical-error export. Return
 derives escaped from actual remaining source roots/except scope when
 raising, rather than assuming it FALSE. This assumes the listed roots
 exhaust helper-owned aliases; native weakref/context tests are the bridge,
 not a proof about all possible external traceback aliases.
 Canonical error is raised outside the old
 catch, with no old exception/doc/frame context. Before-close uncertainty
 retains handle+credit maps; after-close uncertainty retains a None marker
 with no open handle/credit. Neither marker is cleared automatically.

 Fault at FailAt: ok/mismatch, stat/open/opened/read/afterRead/closeBefore/
 closeAfter/path/parse/schema. schema is an ordinary failure after decoded
 payload/schema roots exist (candidate's object/schema shape checks).
 Other call succeeds: Ordered models a later explicit
 call after a transient fault, not automatic retry. Identity outcomes are
 abstract check results; no full filesystem/JSON/parser/traceback proof.
 Normal context-manager/mutex unwinding and ordinary callback/map allocation
 success assumed; arbitrary OOM, async interruption, arbitrary exported
 aliases, blocking OS I/O completion and unbounded calls are excluded.
 This is METADATA ONLY. Actual CSV header/first-row prefix read remains OPEN.
 No producer receipt/generation, delivery queue, CV or spurious wake exists.
 Weak fairness is only for these finite steps, not a real I/O time bound.
 Lifecycle permit models only the existing metadata failure-map guard.
*)
EXTENDS Naturals
CONSTANTS Callers, Expected, Buffer, Capacity, Base, Peer, Mode, FailAt, SamePath, Ordered
VARIABLES c, charged, runtimeLock, readLock, peerHeld, peerPC, failures, handles, reservations, cleanPermit
Ids == 1..Callers
Paths == 1..Callers
Credit == 9*(Expected+1)+Buffer
PathOf(i) == IF SamePath THEN 1 ELSE i
Fault(i) == IF i=FailAt THEN Mode ELSE "ok"
Modes == {"ok","mismatch","stat","open","opened","read","afterRead","closeBefore","closeAfter","path","parse","schema"}
vars == <<c,charged,runtimeLock,readLock,peerHeld,peerPC,failures,handles,reservations,cleanPermit>>
maps == <<failures,handles,reservations,cleanPermit>>
RECURSIVE Total(_)
Total(n) == IF n=0 THEN 0 ELSE c[n].held+Total(n-1)
Terminal(i) == c[i].pc \in {"done","retained"}
Init ==
 /\ c=[i \in Ids |-> [pc |-> "new", held |-> 0, owner |-> "free", admitted |-> FALSE,
       raw |-> FALSE, payload |-> FALSE, schema |-> FALSE, frames |-> FALSE,
       errorRoot |-> FALSE, exceptActive |-> FALSE, error |-> FALSE,
       handle |-> FALSE, uncertain |-> FALSE, marked |-> FALSE, seen |-> 0,
       request |-> 0, openedOK |-> FALSE, extentOK |-> FALSE, pathOK |-> FALSE,
       result |-> "none", escaped |-> FALSE, releases |-> 0]]
 /\ charged=Base /\ runtimeLock=0 /\ readLock=0 /\ peerHeld=0 /\ peerPC="new"
 /\ failures=[p \in Paths |-> 0] /\ handles=failures /\ reservations=failures /\ cleanPermit=TRUE
TakeRead(i) ==
 /\ c[i].pc="new" /\ readLock=0
 /\ (IF ~Ordered \/ i=1 THEN TRUE ELSE Terminal(i-1))
 /\ c'=[c EXCEPT ![i].pc="guard"] /\ readLock'=i
 /\ UNCHANGED <<charged,runtimeLock,peerHeld,peerPC,maps>>
TakeRuntime(i) ==
 /\ c[i].pc \in {"guard","reserve","mark","decide","refund"} /\ runtimeLock=0
 /\ runtimeLock'=i
 /\ c'=[c EXCEPT ![i].pc=CASE @="guard"->"guardLocked" [] @="reserve"->"reserveLocked"
           [] @="mark"->"markLocked" [] @="decide"->"decideLocked" [] OTHER->"refundLocked"]
 /\ UNCHANGED <<charged,readLock,peerHeld,peerPC,maps>>
Guard(i) ==
 /\ c[i].pc="guardLocked" /\ runtimeLock=i
 /\ c'=[c EXCEPT ![i].seen=failures[PathOf(i)],
       ![i].pc=IF failures[PathOf(i)]#0 THEN "returnBlocked" ELSE "stat",
       ![i].result=IF failures[PathOf(i)]#0 THEN "blocked" ELSE @]
 /\ runtimeLock'=0 /\ UNCHANGED <<charged,readLock,peerHeld,peerPC,maps>>
Stat(i) ==
 /\ c[i].pc="stat"
 /\ c'=[c EXCEPT ![i].pc=IF Fault(i)="stat" THEN "catch" ELSE "reserve",
                  ![i].error=(Fault(i)="stat")]
 /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
Reserve(i) ==
 /\ c[i].pc="reserveLocked" /\ runtimeLock=i
 /\ IF charged+Credit<=Capacity
       THEN /\ charged'=charged+Credit
            /\ c'=[c EXCEPT ![i].pc="open", ![i].held=Credit, ![i].owner="local", ![i].admitted=TRUE]
       ELSE /\ UNCHANGED charged
            /\ c'=[c EXCEPT ![i].pc="returnBlocked", ![i].result="denied"]
 /\ runtimeLock'=0 /\ UNCHANGED <<readLock,peerHeld,peerPC,maps>>
Open(i) ==
 /\ c[i].pc="open"
 /\ c'=[c EXCEPT ![i].pc=IF Fault(i)="open" THEN "catch" ELSE "opened",
                  ![i].handle=(Fault(i)#"open"), ![i].error=(Fault(i)="open")]
 /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
Opened(i) ==
 /\ c[i].pc="opened"
 /\ c'=[c EXCEPT ![i].openedOK=(Fault(i)#"opened"),
       ![i].pc=IF Fault(i)="opened" THEN "close" ELSE "read", ![i].error=(Fault(i)="opened")]
 /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
Read(i) ==
 /\ c[i].pc="read"
 /\ c'=[c EXCEPT ![i].pc="validate", ![i].raw=TRUE, ![i].frames=TRUE,
                  ![i].request=Expected+1, ![i].error=(Fault(i)="read")]
 /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
Validate(i) ==
 /\ c[i].pc="validate"
 /\ c'=[c EXCEPT ![i].pc="close", ![i].extentOK=(Fault(i) \notin {"read","afterRead"}),
                  ![i].error=@ \/ Fault(i)="afterRead"]
 /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
Close(i) ==
 /\ c[i].pc="close"
 /\ c'=[c EXCEPT ![i].handle=(Fault(i)="closeBefore"),
       ![i].uncertain=(Fault(i) \in {"closeBefore","closeAfter"}),
       ![i].error=@ \/ Fault(i) \in {"closeBefore","closeAfter"},
       ![i].pc=IF Fault(i) \in {"closeBefore","closeAfter"} THEN "mark"
                     ELSE IF c[i].error THEN "catch" ELSE "path"]
 /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
Mark(i) ==
 /\ c[i].pc="markLocked" /\ runtimeLock=i
 /\ failures'=[failures EXCEPT ![PathOf(i)]=i]
 /\ handles'=[handles EXCEPT ![PathOf(i)]=IF c[i].handle THEN i ELSE 0]
 /\ cleanPermit'=FALSE
 /\ c'=[c EXCEPT ![i].marked=TRUE, ![i].pc="catch"] /\ runtimeLock'=0
 /\ UNCHANGED <<charged,readLock,peerHeld,peerPC,reservations>>
PathCheck(i) ==
 /\ c[i].pc="path"
 /\ c'=[c EXCEPT ![i].pathOK=(Fault(i)#"path"),
       ![i].pc=IF Fault(i)="path" THEN "catch" ELSE "parse", ![i].error=(Fault(i)="path")]
 /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
Parse(i) ==
 /\ c[i].pc="parse"
 /\ c'=[c EXCEPT ![i].pc=IF Fault(i) \in {"parse","schema"} THEN "catch" ELSE "scalar",
       ![i].error=(Fault(i) \in {"parse","schema"}), ![i].payload=(Fault(i)#"parse"),
       ![i].schema=(Fault(i)#"parse"), ![i].frames=TRUE]
 /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
Scalar(i) ==
 /\ c[i].pc="scalar"
 /\ c'=[c EXCEPT ![i].pc="clear", ![i].result=IF Fault(i)="mismatch" THEN "false" ELSE "true"]
 /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
Catch(i) ==
 /\ c[i].pc="catch"
 /\ c'=[c EXCEPT ![i].pc="exitCatch", ![i].exceptActive=TRUE,
       ![i].errorRoot=(c[i].raw \/ c[i].payload \/ c[i].frames),
       ![i].raw=FALSE, ![i].frames=FALSE, ![i].result="error"]
 /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
Clear(i) ==
 /\ c[i].pc="clear"
 /\ c'=[c EXCEPT ![i].pc="decide", ![i].raw=FALSE, ![i].payload=FALSE,
       ![i].schema=FALSE, ![i].frames=FALSE]
 /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
ExitCatch(i) ==
 /\ c[i].pc="exitCatch"
 /\ c'=[c EXCEPT ![i].pc="clear", ![i].exceptActive=FALSE, ![i].errorRoot=FALSE]
 /\ UNCHANGED <<charged,runtimeLock,readLock,peerHeld,peerPC,maps>>
Decide(i) ==
 /\ c[i].pc="decideLocked" /\ runtimeLock=i
 /\ reservations'=[reservations EXCEPT ![PathOf(i)]=IF c[i].handle THEN i ELSE @]
 /\ c'=[c EXCEPT ![i].pc=IF c[i].handle THEN "returnRetained" ELSE "refund",
                  ![i].owner=IF c[i].handle THEN "map" ELSE @]
 /\ runtimeLock'=0 /\ UNCHANGED <<charged,readLock,peerHeld,peerPC,failures,handles,cleanPermit>>
Refund(i) ==
 /\ c[i].pc="refundLocked" /\ runtimeLock=i
 /\ charged'=charged-c[i].held
 /\ c'=[c EXCEPT ![i].pc="return", ![i].held=0, ![i].owner="free",
                  ![i].releases=@ + (IF c[i].admitted THEN 1 ELSE 0)]
 /\ runtimeLock'=0 /\ UNCHANGED <<readLock,peerHeld,peerPC,maps>>
Return(i) ==
 /\ c[i].pc \in {"return","returnBlocked","returnRetained"} /\ readLock=i
 /\ c'=[c EXCEPT ![i].pc=IF @="returnRetained" THEN "retained" ELSE "done",
       ![i].escaped=c[i].error /\ (c[i].exceptActive \/ c[i].errorRoot \/ c[i].frames
                                      \/ c[i].raw \/ c[i].payload \/ c[i].schema)]
 /\ readLock'=0 /\ UNCHANGED <<charged,runtimeLock,peerHeld,peerPC,maps>>
PeerTake ==
 /\ peerPC="new" /\ runtimeLock=0 /\ runtimeLock'=Callers+1 /\ peerPC'="locked"
 /\ UNCHANGED <<c,charged,readLock,peerHeld,maps>>
PeerAdmit ==
 /\ peerPC="locked" /\ runtimeLock=Callers+1
 /\ peerHeld'=IF charged+Peer<=Capacity THEN Peer ELSE 0
 /\ charged'=charged+peerHeld' /\ peerPC'="done" /\ runtimeLock'=0
 /\ UNCHANGED <<c,readLock,maps>>
Caller(i) == TakeRead(i) \/ TakeRuntime(i) \/ Guard(i) \/ Stat(i) \/ Reserve(i) \/ Open(i)
 \/ Opened(i) \/ Read(i) \/ Validate(i) \/ Close(i) \/ Mark(i) \/ PathCheck(i) \/ Parse(i)
 \/ Scalar(i) \/ Catch(i) \/ Clear(i) \/ ExitCatch(i) \/ Decide(i) \/ Refund(i) \/ Return(i)
AllReturned == \A i \in Ids: Terminal(i)
Next == (\E i \in Ids: Caller(i)) \/ PeerTake \/ PeerAdmit
     \/ (AllReturned /\ peerPC="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ (\A i \in Ids: WF_vars(Caller(i))) /\ WF_vars(PeerTake) /\ WF_vars(PeerAdmit)
TypeOK == /\ Callers \in {1,2} /\ DOMAIN c=Ids /\ DOMAIN failures=Paths
 /\ DOMAIN handles=Paths /\ DOMAIN reservations=Paths
 /\ charged \in Nat /\ runtimeLock \in 0..(Callers+1) /\ readLock \in 0..Callers
 /\ peerPC \in {"new","locked","done"} /\ peerHeld \in {0,Peer} /\ cleanPermit \in BOOLEAN
 /\ \A p \in Paths: failures[p] \in 0..Callers /\ handles[p] \in 0..Callers /\ reservations[p] \in 0..Callers
 /\ \A i \in Ids: /\ c[i].held \in {0,Credit} /\ c[i].owner \in {"free","local","map"}
      /\ c[i].seen \in 0..Callers /\ c[i].releases \in 0..1
      /\ c[i].pc \in {"new","guard","guardLocked","stat","reserve","reserveLocked","returnBlocked",
        "open","opened","read","validate","close","mark","markLocked","catch","path","parse","scalar",
        "clear","exitCatch","decide","decideLocked","refund","refundLocked","return","returnRetained","done","retained"}
BudgetSafe == charged<=Capacity /\ charged=Base+peerHeld+Total(Callers)
ReadSafety == \A i \in Ids: (c[i].handle \/ c[i].raw \/ c[i].payload \/ c[i].schema \/ c[i].frames \/ c[i].errorRoot)
           => c[i].admitted /\ c[i].held=Credit /\ c[i].owner \in {"local","map"}
CleanupOrder == \A i \in Ids: c[i].pc \in {"refund","refundLocked","return","returnRetained","done","retained"}
           => ~c[i].raw /\ ~c[i].payload /\ ~c[i].schema /\ ~c[i].frames /\ ~c[i].errorRoot /\ ~c[i].exceptActive
RetainedOwned == \A i \in Ids: c[i].pc="retained" => c[i].handle /\ c[i].held=Credit /\ c[i].owner="map"
           /\ handles[PathOf(i)]=i /\ reservations[PathOf(i)]=i /\ failures[PathOf(i)]=i /\ c[i].releases=0
RetrySafe == \A i \in Ids: c[i].seen#0 => ~c[i].admitted /\ c[i].request=0
ScalarTruthful == \A i \in Ids: c[i].result \in {"true","false"} =>
           c[i].openedOK /\ c[i].extentOK /\ c[i].pathOK /\ ~c[i].error
           /\ (c[i].result="false" <=> Fault(i)="mismatch")
CloseTruthful == \A i \in Ids: Terminal(i) /\ c[i].uncertain =>
           failures[PathOf(i)]=i /\ ~cleanPermit
           /\ (Fault(i)="closeAfter" => handles[PathOf(i)]=0 /\ reservations[PathOf(i)]=0 /\ c[i].held=0)
NoEscape == \A i \in Ids: Terminal(i) => ~c[i].escaped
TerminalClean == \A i \in Ids: c[i].pc="done" => c[i].held=0 /\ ~c[i].handle
Progress == <>(AllReturned /\ peerPC="done")
Denied == \E i \in Ids: c[i].pc="done" /\ c[i].result="denied" /\ c[i].request=0
TrueReturned == \E i \in Ids: c[i].pc="done" /\ c[i].result="true"
FalseReturned == \E i \in Ids: c[i].pc="done" /\ c[i].result="false"
Retained == \E i \in Ids: c[i].pc="retained"
ClosedUncertain == \E i \in Ids: c[i].pc="done" /\ Fault(i)="closeAfter" /\ c[i].uncertain
LaterBlocked == Callers=2 /\ c[2].pc="done" /\ c[2].result="blocked"
LaterRecovered == Callers=2 /\ c[1].error /\ c[2].pc="done" /\ c[2].result="true"
CaughtRoot == \E i \in Ids: c[i].exceptActive /\ c[i].errorRoot
ReadAtFull == \E i \in Ids: c[i].request>0 /\ charged=Capacity
PeerPresent == peerHeld>0
ReadExtent == \A i \in Ids: c[i].request>0 => c[i].openedOK /\ c[i].request=Expected+1
====

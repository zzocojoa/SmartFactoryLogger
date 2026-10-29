-------------------- MODULE ConfigFingerprintWorkspace --------------------
EXTENDS Naturals
CONSTANTS Capacity, Base, Peer, Measured, Actual, Mode
ASSUME /\ Capacity \in Nat /\ Base \in 0..Capacity /\ Peer \in Nat
       /\ Measured \in 1..5 /\ Actual \in 1..Measured /\ Mode \in 0..4
(* Source: spot_config_provenance.py 159-189; repository.py 592,959-976,
   1482-1489,2217-2597; persistence_payload.py prepare_json_payload.
   One registered callback caller; one finite peer admission; explicit
   runtime mutex check/add and decrement. Mode0 normal,1 render exception,
   2 encode exception,3 SHA/hexdigest exception,4 preflight exception.
   Measured/Actual normalize ASCII content units. Actual<=Measured and
   Request=2*Measured are assumptions: arithmetic/JSON correctness is NOT
   proved here. Immutable input strings are shared, not changed by actions.
   Excludes source construction/parsing, containers/scalars, encoder/hash
   internal allocations, returned hex, arbitrary callbacks, OOM/BaseException,
   hostile callees retaining arguments and whole metadata publication.
   Ordinary exceptions reach finally; explicit locals clear before release.
   Weak fairness plus finite operations/mutex holders gives termination.
   No FIFO, condition variable, background recovery or OS/RSS claims. *)
VARIABLES c, peer, charged, lock
vars == <<c,peer,charged,lock>>
Request == 2*Measured
Init ==
 /\ c=[pc |-> "preflight", held |-> 0, text |-> 0, bytes |-> 0,
        leases |-> 0, releases |-> 0, renders |-> 0, encoded |-> FALSE,
        hashDone |-> FALSE, error |-> FALSE, denied |-> FALSE, success |-> FALSE]
 /\ peer=[pc |-> "acquire", held |-> 0]
 /\ charged=Base /\ lock=0
Preflight ==
 /\ c.pc="preflight"
 /\ c'=[c EXCEPT !.pc=IF Mode=4 THEN "done" ELSE "acquire", !.error=(Mode=4)]
 /\ UNCHANGED <<peer,charged,lock>>
Acquire ==
 /\ c.pc="acquire" /\ lock=0
 /\ lock'=1 /\ c'=[c EXCEPT !.pc="reserve"]
 /\ UNCHANGED <<peer,charged>>
Reserve ==
 /\ c.pc="reserve" /\ lock=1 /\ lock'=0
 /\ IF charged+Request<=Capacity
       THEN /\ charged'=charged+Request
            /\ c'=[c EXCEPT !.pc="render", !.held=Request, !.leases=1]
       ELSE /\ charged'=charged
            /\ c'=[c EXCEPT !.pc="done", !.denied=TRUE, !.error=TRUE]
 /\ UNCHANGED peer
Render ==
 /\ c.pc="render"
 /\ c'=[c EXCEPT !.pc=IF Mode=1 THEN "clearText" ELSE "encode",
          !.renders=@+1, !.text=IF Mode=1 THEN 0 ELSE Actual, !.error=(Mode=1)]
 /\ UNCHANGED <<peer,charged,lock>>
Encode ==
 /\ c.pc="encode"
 /\ c'=[c EXCEPT !.pc=IF Mode=2 THEN "clearText" ELSE "hash",
          !.bytes=IF Mode=2 THEN 0 ELSE Actual, !.encoded=(Mode#2), !.error=(Mode=2)]
 /\ UNCHANGED <<peer,charged,lock>>
Hash ==
 /\ c.pc="hash"
 /\ c'=[c EXCEPT !.pc="clearText", !.hashDone=(Mode#3), !.error=(Mode=3)]
 /\ UNCHANGED <<peer,charged,lock>>
ClearText ==
 /\ c.pc="clearText"
 /\ c'=[c EXCEPT !.pc="clearBytes", !.text=0]
 /\ UNCHANGED <<peer,charged,lock>>
ClearBytes ==
 /\ c.pc="clearBytes"
 /\ c'=[c EXCEPT !.pc="acquireRelease", !.bytes=0]
 /\ UNCHANGED <<peer,charged,lock>>
AcquireRelease ==
 /\ c.pc="acquireRelease" /\ lock=0
 /\ lock'=1 /\ c'=[c EXCEPT !.pc="release"]
 /\ UNCHANGED <<peer,charged>>
Release ==
 /\ c.pc="release" /\ lock=1 /\ lock'=0
 /\ charged'=charged-c.held
 /\ c'=[c EXCEPT !.pc="done", !.held=0, !.releases=@+1, !.success=c.hashDone /\ ~c.error]
 /\ UNCHANGED peer
PeerAcquire ==
 /\ peer.pc="acquire" /\ lock=0 /\ lock'=2
 /\ peer'=[peer EXCEPT !.pc="reserve"] /\ UNCHANGED <<c,charged>>
PeerReserve ==
 /\ peer.pc="reserve" /\ lock=2 /\ lock'=0
 /\ IF charged+Peer<=Capacity
       THEN /\ charged'=charged+Peer /\ peer'=[pc |-> "done",held |-> Peer]
       ELSE /\ charged'=charged /\ peer'=[pc |-> "done",held |-> 0]
 /\ UNCHANGED c
Caller == Preflight \/ Acquire \/ Reserve \/ Render \/ Encode \/ Hash \/ ClearText \/ ClearBytes \/ AcquireRelease \/ Release
PeerStep == PeerAcquire \/ PeerReserve
Next == Caller \/ PeerStep \/ (c.pc="done" /\ peer.pc="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Caller) /\ WF_vars(PeerStep)
TypeOK == /\ lock \in 0..2 /\ charged \in Nat
          /\ c.text \in 0..Actual /\ c.bytes \in 0..Actual
          /\ c.held \in {0,Request} /\ peer.held \in {0,Peer}
BudgetBound == charged<=Capacity
Conservation == charged=Base+c.held+peer.held
LiveOwned == c.text+c.bytes<=c.held
RenderReserved == c.renders>0 => c.leases=1
DeniedNoRender == c.denied => c.renders=0
ReleaseOnce == /\ c.releases<=c.leases /\ c.leases<=1
               /\ (c.pc="done" => c.releases=c.leases)
CleanDone == c.pc="done" => c.text=0 /\ c.bytes=0 /\ c.held=0
SuccessSafe == c.success => c.hashDone /\ c.encoded /\ c.renders=1 /\ ~c.error
Progress == <>(c.pc="done" /\ peer.pc="done")
Successful == c.success
Denied == c.denied
FaultClean == c.pc="done" /\ c.error /\ c.leases=1 /\ c.releases=1
PreflightFailed == c.pc="done" /\ c.error /\ ~c.denied /\ c.leases=0
PeakExact == c.text+c.bytes=Request /\ c.text>0
PeerOverlap == c.text>0 /\ peer.held>0
=============================================================================

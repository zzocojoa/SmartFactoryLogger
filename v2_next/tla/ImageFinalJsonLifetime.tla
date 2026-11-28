------------------------ MODULE ImageFinalJsonLifetime ------------------------
EXTENDS Naturals
CONSTANTS Capacity, Base, Request, PeerRequest, Mode
ASSUME /\ Capacity \in Nat /\ Base \in 0..Capacity /\ Request \in 1..3
 /\ PeerRequest \in 0..2 /\ Mode \in 0..4
(* repository.py1537-1573 final image manifest writer:1543-1547 detached JSON
   preflight,1550 workspace formula,1551 shared admission,1554 aggregate render,
   1555 unlocked write phase abstraction of Path.write_text (actual buffering
   and newline expansion covered by Request assumption),1556 replace response,
   1557-1569 ordinary chained completed-frame clear/rethrow,1570-1572 local
   content/prepared cleanup before context exit.967-983 mutex check/add/refund.
   Source SHA256 f33402127a841e8aca0a11da32218f73f807a7a81c4d40e59bbb9f120f6a4ea6.
   prepare_json_payload in persistence_payload.py111-135 rejects lone surrogate
   at128-130, including recursive keys/values155-164. Valid detached immutable
   strings and standard UTF-8 prevent ordinary surrogate encoding errors that
   would retain text in UnicodeEncodeError.object; hostile encoders/exception
   attributes retaining payload and arbitrary aliases are excluded explicitly.
   One synchronous owner, one finite competing shared-budget owner, fixed Base.
   Explicit lock acquisition plus atomic check/add/refund critical sections;
   ordinary budget throw unlocks. Integer/record allocations under the real
   mutex may OOM; OOM/BaseException/unwind leaving locks held are excluded, not
   verified safe. No condition waits, queues, producer counts or FIFO protocol.
   Request1..3 normalized aggregate workspace; partial render chunks, local
   text, write copies and completed frame roots fit this reservation by
   assumption. No proof of byte formula, source manifest/preflight scalar or
   container allocations, Path/OS objects, Python allocator overhead or RSS.
   Mode0 normal,1 renderer error before local assignment with frame-held chunks,
   2 write error,3 replace error,4 preflight rejection before output admission.
   The published flag means replace returned successfully, NOT disk durability
   or a proof failed I/O did not change disk. Actual file effects are native
   test scope. Ordinary cleanup finite, no exception while clearing/refunding.
   Peer attempts one admission and one refund, no retry; fair finite steps
   guarantee termination but not successful admission under pressure. No
   recovery transfer: every granted output lease is refunded before return. *)
VARIABLES c,p,charged,lock
vars == <<c,p,charged,lock>>
Init == /\ charged=Base /\ lock=0
 /\ c=[pc |-> "preflight",held |-> 0,grants |-> 0,refunds |-> 0,
        rendered |-> FALSE,writeStarted |-> FALSE,written |-> FALSE,
        replaceTried |-> FALSE,published |-> FALSE,content |-> FALSE,
        frames |-> FALSE,workspace |-> FALSE,denied |-> FALSE,error |-> 0,result |-> "pending"]
 /\ p=[pc |-> IF PeerRequest=0 THEN "done" ELSE "admitLock",held |-> 0,grants |-> 0,refunds |-> 0]
Preflight == /\ c.pc="preflight"
 /\ c'=[c EXCEPT !.pc=IF Mode=4 THEN "done" ELSE "admitLock",
       !.error=IF Mode=4 THEN 4 ELSE 0,!.result=IF Mode=4 THEN "error" ELSE @]
 /\ UNCHANGED <<p,charged,lock>>
OwnerAcquire == /\ c.pc \in {"admitLock","refundLock"} /\ lock=0
 /\ lock'=1 /\ c'=[c EXCEPT !.pc=IF c.pc="admitLock" THEN "admit" ELSE "refund"]
 /\ UNCHANGED <<p,charged>>
OwnerAdmit == /\ c.pc="admit" /\ lock=1
 /\ lock'=0 /\ UNCHANGED p
 /\ IF charged+Request<=Capacity
    THEN /\ charged'=charged+Request
         /\ c'=[c EXCEPT !.held=Request,!.grants=1,!.pc="render"]
    ELSE /\ UNCHANGED charged
         /\ c'=[c EXCEPT !.denied=TRUE,!.result="error",!.pc="done"]
Render == /\ c.pc="render"
 /\ c'=[c EXCEPT !.rendered=TRUE,!.content=Mode#1,!.frames=Mode=1,
       !.error=IF Mode=1 THEN 1 ELSE @,!.result=IF Mode=1 THEN "error" ELSE @,
       !.pc=IF Mode=1 THEN "frames" ELSE "writeBegin"]
 /\ UNCHANGED <<p,charged,lock>>
WriteBegin == /\ c.pc="writeBegin"
 /\ c'=[c EXCEPT !.writeStarted=TRUE,!.workspace=TRUE,!.pc="writeEnd"]
 /\ UNCHANGED <<p,charged,lock>>
WriteEnd == /\ c.pc="writeEnd"
 /\ c'=[c EXCEPT !.workspace=FALSE,!.written=Mode#2,!.frames=Mode=2,
       !.error=IF Mode=2 THEN 2 ELSE @,!.result=IF Mode=2 THEN "error" ELSE @,
       !.pc=IF Mode=2 THEN "frames" ELSE "replace"]
 /\ UNCHANGED <<p,charged,lock>>
Replace == /\ c.pc="replace"
 /\ c'=[c EXCEPT !.replaceTried=TRUE,!.published=Mode#3,!.frames=Mode=3,
       !.error=IF Mode=3 THEN 3 ELSE @,!.result=IF Mode=3 THEN "error" ELSE "ok",
       !.pc=IF Mode=3 THEN "frames" ELSE "locals"]
 /\ UNCHANGED <<p,charged,lock>>
Frames == /\ c.pc="frames"
 /\ c'=[c EXCEPT !.frames=FALSE,!.pc="locals"]
 /\ UNCHANGED <<p,charged,lock>>
Locals == /\ c.pc="locals"
 /\ c'=[c EXCEPT !.content=FALSE,!.workspace=FALSE,!.pc="refundLock"]
 /\ UNCHANGED <<p,charged,lock>>
OwnerRefund == /\ c.pc="refund" /\ lock=1
 /\ charged'=charged-c.held /\ lock'=0
 /\ c'=[c EXCEPT !.held=0,!.refunds=@+1,!.pc="done"]
 /\ UNCHANGED p
PeerAcquire == /\ p.pc \in {"admitLock","refundLock"} /\ lock=0
 /\ lock'=2 /\ p'=[p EXCEPT !.pc=IF p.pc="admitLock" THEN "admit" ELSE "refund"]
 /\ UNCHANGED <<c,charged>>
PeerAdmit == /\ p.pc="admit" /\ lock=2
 /\ lock'=0 /\ UNCHANGED c
 /\ IF charged+PeerRequest<=Capacity
    THEN /\ charged'=charged+PeerRequest /\ p'=[p EXCEPT !.held=PeerRequest,!.grants=1,!.pc="holding"]
    ELSE /\ UNCHANGED charged /\ p'=[p EXCEPT !.pc="done"]
PeerFinish == /\ p.pc="holding"
 /\ p'=[p EXCEPT !.pc="refundLock"] /\ UNCHANGED <<c,charged,lock>>
PeerRefund == /\ p.pc="refund" /\ lock=2
 /\ charged'=charged-p.held /\ lock'=0
 /\ p'=[p EXCEPT !.held=0,!.refunds=@+1,!.pc="done"]
 /\ UNCHANGED c
OwnerStep == Preflight \/ OwnerAcquire \/ OwnerAdmit \/ Render \/ WriteBegin \/ WriteEnd \/ Replace \/ Frames \/ Locals \/ OwnerRefund
PeerStep == PeerAcquire \/ PeerAdmit \/ PeerFinish \/ PeerRefund
Done == c.pc="done" /\ p.pc="done"
Next == OwnerStep \/ PeerStep \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(OwnerStep) /\ WF_vars(PeerStep)
TypeOK == /\ lock \in 0..2 /\ c.held \in {0,Request} /\ p.held \in {0,PeerRequest} /\ c.error \in 0..4
CapacityBound == charged>=Base /\ charged<=Capacity
Conservation == charged=Base+c.held+p.held
LockOwnership == /\ (lock=1 <=> c.pc \in {"admit","refund"}) /\ (lock=2 <=> p.pc \in {"admit","refund"})
Preallocation == (c.rendered \/ c.writeStarted \/ c.replaceTried) => c.grants=1
DeniedNoWork == c.denied => ~c.rendered /\ ~c.writeStarted /\ ~c.replaceTried
OutputOwned == (c.content \/ c.frames \/ c.workspace) => c.held=Request
PublicationOrder == c.published => c.rendered /\ c.written /\ c.replaceTried /\ c.error=0 /\ Mode=0
Once == /\ c.refunds<=c.grants /\ c.grants<=1 /\ p.refunds<=p.grants /\ p.grants<=1
 /\ (Done => c.refunds=c.grants /\ p.refunds=p.grants)
EndClean == Done => c.held=0 /\ p.held=0 /\ ~c.content /\ ~c.frames /\ ~c.workspace /\ lock=0 /\ charged=Base
ResultContract == c.pc="done" => c.result=(IF c.denied \/ Mode#0 THEN "error" ELSE "ok")
Progress == <>Done
Success == Done /\ c.result="ok"
Denied == Done /\ c.denied
PreflightFailed == Done /\ c.error=4 /\ ~c.rendered
FrameHeld == c.frames /\ c.held=Request
WorkspaceHeld == c.workspace /\ c.held=Request
PeerOverlap == c.held=Request /\ p.held=PeerRequest /\ PeerRequest>0
OwnerBlocked == c.pc \in {"admitLock","refundLock"} /\ lock=2
PeerBlocked == p.pc \in {"admitLock","refundLock"} /\ lock=1
ErrorClean == Done /\ c.error \in 1..3 /\ c.result="error"
=============================================================================

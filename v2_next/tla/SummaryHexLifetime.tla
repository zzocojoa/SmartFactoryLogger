-------------------------- MODULE SummaryHexLifetime --------------------------
EXTENDS Integers, FiniteSets
(* Whole fact.py2268lines and queue.py1028lines read in chunks; truncated
   ranges re-read. Exact source SHA256 bindings:
   fact cabead81e41ea23cc675f13ae37e044142b1f411773480c1edc97e966ce43a9b
   queue 2e7443b044263df0bcc7655dfa67639a01d44218d93c79f66bfeb9731840e436.
   fact1554/1732 forwards borrowed expected SHA;1756-1768 finishes digest
   read then compares in1771-1790 and returns expected immutable string.
   queue107-128 supplies captured SHA and keeps identity/all-field gates;
   queue131-163 releases original-prefix window before same comparison.
   ReadEnter/Build/Clean/Refund abstract existing digest/window helpers.
   HexEnter/Check/Render/Compare/Frames/Local/Refund match new leaf; Caller
   consumes only bool and either returns canonical reference or raises.
   New rendered text is one alias envelope even if actual and frame alias it.
   ReadWindow0/1/3, Hex1/2 abstract actual64 ASCII contents, Calls1/2/3;
   fixed Other occupancy, atomic root charge/refund, no racing caller/lock.
   Mode0 exact,1 owned full lease yielding None,2 short,3 negative,4 enter
   denial. Invalid callbacks are controls, not shipped root grant behavior.
   FailAt1 read,2 render child holding text,3 comparison after local value;
   render/compare failures overapproximate controlled injected native errors,
   not claims stock SHA/str comparison emits ordinary Python exceptions.
   Error/context are identity tokens, foreign context preserved but its own
   content excluded. clear_frames frees completed child frames; active local
   explicitly cleared in finally. Callback never suppresses; cleanup returns.
   Missing files/identity/SQL/index/full owner lifecycle/crypto/GC/object/RSS,
   arbitrary foreign copies/hooks/OOM/BaseException and unreturning I/O outside.
   Offline no-callback/standalone without expected SHA not budget guarantees.
   No CV/worker handover/lock race within scoped synchronous comparison;
   no explicit lock needed. WF(Next) excludes scheduling starvation, not a
   time bound. Native missing-lease RED is reproduced; other mutants controls.
*)
CONSTANTS Calls, Window, Hex, Other, Capacity, Mode, FailAt, Equal, Kind, Foreign
ASSUME /\ Calls \in 1..3 /\ Window \in {0,1,3} /\ Hex \in {1,2}
 /\ Other \in Nat /\ Capacity \in Nat /\ Other<=Capacity /\ Mode \in 0..4
 /\ FailAt \subseteq 1..3 /\ Equal \in BOOLEAN /\ Foreign \in BOOLEAN
 /\ Kind \in {"summary","prefix"}
VARIABLE h
vars == <<h>>
Phases == {"start","readEnter","readBuild","readClean","readRefund","hexEnter",
           "check","render","compare","frames","local","hexRefund","caller","finish","done"}
Give == IF Mode=3 THEN -1 ELSE IF Mode=2 THEN Hex-1 ELSE Hex
Amount == IF Give<0 THEN 0 ELSE Give
Owned == (IF h.readLive THEN Window ELSE 0)+(IF h.actual \/ h.frame THEN Hex ELSE 0)
Init == h=[pc|->"start", i|->0, finished|->0, read|->0, hex|->0, charged|->Other,
 readHeld|->FALSE, hexHeld|->FALSE, readLive|->FALSE, actual|->FALSE, frame|->FALSE,
 readLeases|->0, readRefunds|->0, hexLeases|->0, hexRefunds|->0,
 hexCalls|->0, requested|->0, readReturned|->FALSE, admitted|->FALSE,
 rendered|->FALSE, failed|->FALSE, error|->0, context|->Foreign,
 result|->FALSE, output|->0, outcome|->"none", grant|->0]
Start == /\ h.pc="start" /\ h.i<Calls
 /\ h'=[h EXCEPT !.i=@+1, !.readReturned=FALSE, !.admitted=FALSE, !.rendered=FALSE,
                 !.failed=FALSE, !.error=0, !.result=FALSE, !.output=0, !.outcome="none", !.pc="readEnter"]
ReadEnter == /\ h.pc="readEnter"
 /\ IF Other+Window>Capacity
       THEN h'=[h EXCEPT !.failed=TRUE, !.error=h.i, !.pc="caller"]
       ELSE h'=[h EXCEPT !.read=Window, !.charged=@+Window, !.readHeld=TRUE,
                         !.readLeases=@+1, !.pc="readBuild"]
ReadBuild == /\ h.pc="readBuild"
 /\ \E fail \in ({FALSE} \cup IF 1 \in FailAt THEN {TRUE} ELSE {}):
      h'=[h EXCEPT !.readLive=Window>0, !.failed=fail, !.error=IF fail THEN h.i ELSE 0, !.pc="readClean"]
ReadClean == /\ h.pc="readClean" /\ h'=[h EXCEPT !.readLive=FALSE, !.pc="readRefund"]
ReadRefund == /\ h.pc="readRefund"
 /\ h'=[h EXCEPT !.charged=@-h.read, !.read=0, !.readHeld=FALSE, !.readRefunds=@+1,
                 !.readReturned=TRUE, !.pc=IF h.failed THEN "caller" ELSE "hexEnter"]
HexEnter == /\ h.pc="hexEnter"
 /\ IF Mode=4 \/ Other+Amount>Capacity
       THEN h'=[h EXCEPT !.hexCalls=@+1, !.requested=@+Hex, !.failed=TRUE, !.error=h.i, !.pc="caller"]
       ELSE h'=[h EXCEPT !.hexCalls=@+1, !.requested=@+Hex, !.hex=Amount, !.charged=@+Amount,
                         !.hexHeld=TRUE, !.hexLeases=@+1, !.grant=Give, !.pc="check"]
Check == /\ h.pc="check"
 /\ IF Mode=1 \/ h.grant>=Hex
       THEN h'=[h EXCEPT !.admitted=TRUE, !.pc="render"]
       ELSE h'=[h EXCEPT !.failed=TRUE, !.error=h.i, !.pc="hexRefund"]
Render == /\ h.pc="render"
 /\ \E fail \in ({FALSE} \cup IF 2 \in FailAt THEN {TRUE} ELSE {}):
      h'=[h EXCEPT !.rendered=TRUE, !.actual=~fail, !.frame=fail,
                    !.failed=fail, !.error=IF fail THEN h.i ELSE 0, !.pc=IF fail THEN "frames" ELSE "compare"]
Compare == /\ h.pc="compare"
 /\ \E fail \in ({FALSE} \cup IF 3 \in FailAt THEN {TRUE} ELSE {}):
      h'=[h EXCEPT !.result=Equal /\ ~fail, !.failed=fail,
                    !.error=IF fail THEN h.i ELSE 0, !.pc=IF fail THEN "frames" ELSE "local"]
Frames == /\ h.pc="frames" /\ h'=[h EXCEPT !.frame=FALSE, !.pc="local"]
Local == /\ h.pc="local" /\ h'=[h EXCEPT !.actual=FALSE, !.pc="hexRefund"]
HexRefund == /\ h.pc="hexRefund"
 /\ h'=[h EXCEPT !.charged=@-h.hex, !.hex=0, !.hexHeld=FALSE, !.hexRefunds=@+1, !.pc="caller"]
Caller == /\ h.pc="caller"
 /\ IF h.failed
       THEN h'=[h EXCEPT !.outcome="error", !.pc="finish"]
       ELSE IF h.result
       THEN h'=[h EXCEPT !.output=IF Kind="summary" THEN 1 ELSE 0, !.outcome="success", !.pc="finish"]
       ELSE h'=[h EXCEPT !.outcome="mismatch", !.pc="finish"]
Finish == /\ h.pc="finish"
 /\ h'=[h EXCEPT !.finished=@+1, !.pc=IF h.i=Calls THEN "done" ELSE "start"]
Next == Start \/ ReadEnter \/ ReadBuild \/ ReadClean \/ ReadRefund \/ HexEnter \/ Check \/ Render \/ Compare \/ Frames \/ Local \/ HexRefund \/ Caller \/ Finish \/ (h.pc="done" /\ UNCHANGED h)
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
TypeOK == /\ h.pc \in Phases /\ h.i \in 0..Calls /\ h.finished \in 0..Calls
 /\ h.read \in Nat /\ h.hex \in Nat /\ h.charged \in Nat /\ h.output \in 0..2
Budget == h.charged=Other+h.read+h.hex /\ h.charged<=Capacity
QuotaCoversText == Other+Owned<=h.charged
SeparatePhases == h.hexHeld => h.readReturned /\ ~h.readHeld /\ ~h.readLive
NoDoubleCharge == h.hexCalls<=h.i /\ h.requested=Hex*h.hexCalls
GrantBeforeRender == /\ (h.rendered => h.admitted)
 /\ (h.pc \in {"render","compare","frames","local"} => h.admitted /\ h.hexHeld /\ h.hex>=Hex)
NoRenderAfterDenial == Mode \in {2,3,4} => ~h.rendered
CleanupBeforeRefund == /\ (h.pc="readRefund" => ~h.readLive)
 /\ (h.pc \in {"hexRefund","caller","finish","done","start"} => ~h.actual /\ ~h.frame)
CanonicalOnly == h.output#2
CorrectOutcome == h.outcome="success" => h.result /\ Equal /\ h.rendered /\ ~h.failed
SameFailure == h.failed => h.error=h.i /\ h.context=Foreign
FailurePropagates == h.failed => h.output=0 /\ (h.pc \in {"finish","done"} => h.outcome="error")
RefundOnce == /\ h.readLeases=h.readRefunds+(IF h.readHeld THEN 1 ELSE 0)
 /\ h.hexLeases=h.hexRefunds+(IF h.hexHeld THEN 1 ELSE 0)
RepeatedClean == h.pc \in {"start","done"} => ~h.readHeld /\ ~h.hexHeld /\ ~h.readLive /\ ~h.actual /\ ~h.frame /\ h.read=0 /\ h.hex=0
Progress == <> (h.pc="done")
ExactRender == h.pc="render" /\ Mode=0 /\ h.hex=Hex
LegacyRender == h.pc="render" /\ Mode=1 /\ h.hex=Hex
ShortDenied == h.pc="hexRefund" /\ Mode=2 /\ ~h.rendered
NegativeDenied == h.pc="hexRefund" /\ Mode=3 /\ h.grant<0
EnterDenied == h.pc="caller" /\ Mode=4 /\ h.hexLeases=0
CapacityDenied == h.pc="caller" /\ Other+Hex>Capacity /\ h.failed
EmptyPrefix == h.pc="render" /\ Kind="prefix" /\ Window=0 /\ h.hex=Hex
ChildFrame == h.pc="frames" /\ h.frame
LocalError == h.pc="frames" /\ h.actual
Mismatch == h.pc="finish" /\ h.outcome="mismatch" /\ h.output=0
CanonicalReturn == h.pc="finish" /\ h.output=1
RepeatedCalls == h.pc="done" /\ h.finished=3
CleanDone == h.pc="done" /\ h.charged=Other /\ Owned=0
=============================================================================

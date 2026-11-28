----------------------- MODULE SummaryJsonWorkspace -----------------------
EXTENDS Integers, FiniteSets, Sequences, TLC
(* One synchronous runtime summary leaf; no queue lock or competing wait.
   Whole-file read basis fact SHA256
   0da3be26b98e2950f11c1c182b6da80ffa806dd3d44ff5f4f7c364201b2a5cf8;
   final full diff, corrected helper/leaf and diagnostics re-read.
   Final source bindings:
   spot_observation_fact.py SHA256 3fed7018533d5e92fa76f14421abf2ce40c4fa3b0eedc80698d1641aae193745
   spot_diagnostics.py SHA256 5374bdb2ad85ce867a68e0b18e8972ae8e3bf87a2103dc393c1522ea7b4f9283.
   Fact1363-1404: shortage, reserve/check, missing/evidence/provenance/counts,
   completed-frame clearing and active leaf finally; caller1554+ clears row
   before outer CSV helper closes/refunds. Fact2091+ and diagnostics184+ skip
   JSON non-string entries; module names/counts alone escape the leaf.
   B is the already charged CSV body+slack; R abstracts body content still
   owned (including field buffer). J bounds ALL additional live JSON contents,
   including decoder construction/strip copies: this is an external arithmetic
   contract from r3, E=max(0,J-(B-R)). Final source uses16M+12V-4N shortage;
   no proof of this arithmetic, CPython, UnicodeWriter capacity or RSS here.
   Dynamic locals and inactive-frame aliases may reference the same J envelope;
   frameInput/leaf/row alias one borrowed source already charged in B.
   Enter/short errors may refund extra while the leaf borrows row, covered by B.
   Mode0 exact,1 callback yielding None (full reservation),2 short,3 negative,
   4 enter failure. Negative callback results charge zero; callbacks atomic,
   deny before acquiring on capacity failure, and do not suppress exceptions.
   E=0 skips callback. Offline no-callback is excluded, not a budgeted scan.
   Errors are original ID/context tokens; foreign-owned copies are excluded.
   stdlib completed-frame clearing, atomic assignments, returning cleanup and
   no OOM/BaseException/custom decoder/foreign aliases/stuck OS are assumed.
   WF(Next) excludes permanent scheduling starvation. Finite Rows1/2/3, E0/1/3/5,
   fixed Other occupancy. Parser may fail at any selected phase1..4; no retry.
   Native RED missing reservation is reproduced; isolated controls model-only.
*)
CONSTANTS Rows, B, R, J, E, Other, Capacity, Mode, FailAt, Foreign
ASSUME /\ Rows \in 1..3 /\ R<=B /\ E=IF J>B-R THEN J-(B-R) ELSE 0
       /\ Other+B<=Capacity /\ Mode \in 0..4 /\ FailAt \subseteq 1..4
VARIABLE h
vars == <<h>>
Canon == {1,2}
Phases == {"start","request","enter","check","parse","counts","frames",
           "locals","refund","outerFinally","return","dropRow","baseRefund","done"}
OwnedJson == IF h.locals \/ h.frameJson THEN J ELSE 0
Borrowed == IF h.row \/ h.leaf \/ h.frameInput THEN R ELSE 0
Give == IF Mode=3 THEN -1 ELSE IF Mode=2 THEN (IF E=0 THEN 0 ELSE E-1) ELSE E
Amount == IF Give<0 THEN 0 ELSE Give
Init == h=[pc |-> "start", i |-> 0, base |-> B, extra |-> 0,
 charged |-> Other+B, calls |-> 0, requested |-> 0, leases |-> 0, refunds |-> 0,
 held |-> FALSE, grant |-> 0, row |-> FALSE, leaf |-> FALSE,
 locals |-> FALSE, frameJson |-> FALSE, frameInput |-> FALSE,
 phase |-> 1, parsed |-> 0, admitted |-> FALSE, failed |-> FALSE,
 error |-> 0, context |-> Foreign, output |-> {}, outcome |-> "none", finished |-> 0]
Start == /\ h.pc="start" /\ h.i<Rows
 /\ h'=[h EXCEPT !.i=@+1, !.row=TRUE, !.leaf=TRUE, !.phase=1, !.parsed=0,
                  !.failed=FALSE, !.error=0, !.admitted=FALSE, !.output={}, !.outcome="none", !.pc="request"]
Request == /\ h.pc="request"
 /\ h'=[h EXCEPT !.calls=@+(IF E>0 THEN 1 ELSE 0), !.requested=@+E,
                  !.pc=IF E=0 THEN "check" ELSE "enter"]
Enter == /\ h.pc="enter"
 /\ IF Mode=4 \/ Other+B+Amount>Capacity
       THEN h'=[h EXCEPT !.failed=TRUE, !.error=h.i, !.pc="outerFinally"]
       ELSE h'=[h EXCEPT !.grant=Give, !.extra=Amount, !.charged=@+Amount,
                         !.held=TRUE, !.leases=@+1, !.pc="check"]
Check == /\ h.pc="check"
 /\ IF E=0 \/ Mode=1 \/ h.grant>=E
       THEN h'=[h EXCEPT !.admitted=TRUE, !.pc="parse"]
       ELSE h'=[h EXCEPT !.failed=TRUE, !.error=h.i, !.pc="refund"]
Parse == /\ h.pc="parse" /\ h.phase \in 1..3
 /\ h'=[h EXCEPT !.locals=TRUE, !.parsed=@+1,
                  !.pc=IF h.phase=3 THEN "counts" ELSE "parse", !.phase=@+1]
ParseError == /\ h.pc \in {"parse","counts"} /\ h.phase \in FailAt
 /\ h'=[h EXCEPT !.locals=TRUE, !.frameJson=TRUE, !.frameInput=TRUE,
                  !.parsed=@+1, !.failed=TRUE, !.error=h.i, !.pc="frames"]
Counts == /\ h.pc="counts" /\ h'=[h EXCEPT !.output=Canon, !.pc="locals"]
ClearFrames == /\ h.pc="frames" /\ h'=[h EXCEPT !.frameJson=FALSE, !.frameInput=FALSE, !.pc="locals"]
ClearLocals == /\ h.pc="locals" /\ h'=[h EXCEPT !.locals=FALSE, !.leaf=FALSE, !.pc="refund"]
Refund == /\ h.pc="refund"
 /\ h'=[h EXCEPT !.charged=@-h.extra, !.extra=0, !.refunds=@+(IF h.held THEN 1 ELSE 0),
                  !.held=FALSE, !.pc="outerFinally"]
OuterFinally == /\ h.pc="outerFinally" /\ h'=[h EXCEPT !.leaf=FALSE, !.pc="return"]
Return == /\ h.pc="return"
 /\ h'=[h EXCEPT !.outcome=IF h.failed THEN "error" ELSE "ok", !.finished=@+1, !.pc="dropRow"]
DropRow == /\ h.pc="dropRow" /\ h'=[h EXCEPT !.row=FALSE,
                                           !.pc=IF h.failed \/ h.i=Rows THEN "baseRefund" ELSE "start"]
BaseRefund == /\ h.pc="baseRefund" /\ h'=[h EXCEPT !.charged=@-h.base, !.base=0, !.pc="done"]
Next == Start \/ Request \/ Enter \/ Check \/ Parse \/ ParseError \/ Counts \/ ClearFrames
 \/ ClearLocals \/ Refund \/ OuterFinally \/ Return \/ DropRow \/ BaseRefund
 \/ (h.pc="done" /\ UNCHANGED h)
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
TypeOK == h.pc \in Phases /\ h.i \in 0..Rows /\ h.finished \in 0..Rows /\ h.extra \in 0..E
Budget == h.charged<=Capacity /\ h.charged=Other+h.base+h.extra
NoDoubleCharge == h.calls<=h.i /\ h.requested=E*h.calls /\ (E=0 => h.calls=0)
QuotaCoversOwned == Other+Borrowed+OwnedJson<=h.charged
GrantBeforeParse == /\ (h.parsed>0 => h.admitted)
 /\ (h.pc \in {"parse","counts","frames","locals"} => h.admitted /\ (E=0 \/ (h.held /\ h.extra>=E)))
NoParseAfterDenial == (Mode \in {2,3,4} /\ E>0) => h.parsed=0
DecodedBeforeRefund == h.pc \in {"refund","outerFinally","return","dropRow","baseRefund","done"} => ~h.locals /\ ~h.frameJson /\ ~h.frameInput
BorrowedBeforeBaseRefund == h.pc \in {"baseRefund","done"} => ~h.row /\ ~h.leaf /\ ~h.frameInput
CanonicalOnly == h.output \subseteq Canon
SameFailure == h.failed => h.error=h.i /\ h.context=Foreign
FailurePropagates == h.failed => h.output={} /\ (h.pc \in {"dropRow","baseRefund","done"} => h.outcome="error")
RefundOnce == h.leases=h.refunds+(IF h.held THEN 1 ELSE 0)
RepeatedClean == h.pc="start" => ~h.locals /\ ~h.frameJson /\ ~h.frameInput /\ ~h.leaf /\ ~h.held /\ h.extra=0
Progress == <> (h.pc="done")
ZeroSkip == h.pc="parse" /\ E=0 /\ h.calls=0
ExactEnter == h.pc="parse" /\ Mode=0 /\ E>0 /\ h.extra=E
LegacyEnter == h.pc="parse" /\ Mode=1 /\ E>0 /\ h.extra=E
ShortBorrowed == h.pc="outerFinally" /\ Mode=2 /\ h.leaf /\ h.row /\ h.extra=0 /\ h.base=B
EnterDenied == h.pc="outerFinally" /\ Mode=4 /\ h.leases=0
NegativeDenied == h.pc="refund" /\ Mode=3 /\ h.grant<0 /\ h.parsed=0
CapacityDenied == h.pc="outerFinally" /\ Other+B+Amount>Capacity /\ h.parsed=0
ParserFrames == h.pc="frames" /\ h.frameJson /\ h.frameInput
ForeignError == h.pc="done" /\ h.failed /\ Foreign /\ h.context
RepeatedRows == h.pc="done" /\ h.finished=3 /\ ~h.failed
CleanDone == h.pc="done" /\ h.charged=Other /\ OwnedJson=0 /\ Borrowed=0
=============================================================================

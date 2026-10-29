------------------------- MODULE TemperatureManifestReuse -------------------------
EXTENDS Naturals
CONSTANTS Kind, ChangeAt, ChangeKind, Fault, Rows, Extra, Available, Drained, GenerationChanged
ASSUME /\ Kind \in {"active","closed","retired"} /\ ChangeAt \in 0..6
 /\ ChangeKind \in {"identity","content","both"} /\ Fault \in {"none","first","scan","second","outer"}
 /\ Rows \in 0..1 /\ Extra \in 0..1 /\ Available \in BOOLEAN /\ Drained \in BOOLEAN /\ GenerationChanged \in BOOLEAN
(* spot_observation_queue.py SHA256
   73bfd9c4a314050841a418a38af5c3fd70993b09d977c35bd7d125de17df65b0.
   Whole973lines read:1-220,221-450,451-680,681-900,901-973.
   100-107 drained/available gates;108 first lstat;112-113 rescan;
   114 second lstat and115-117 equality of every captured non-link value;
   121-124 deepcopy captured non-link values into actual summary and return.
   513-526 closed wrapper;active528-539 uses owned index/captured deepcopy518;
   540-547 outer drained/generation and identity check. Deepcopy under _lock518
   is one abstract snapshot step; no competing in-memory writer in this model.
   API drivers/spot_api.py3854-3898 routes selected generation and checks root;
   root selection/other owners/closeout guard remain outside this single owner.
   fact.py1280-1339 builder consumes summary;1342-1534 scan yields content/link
   fields. CSV scan and hash1514 are NOT atomic; sample is the vector of returned
   non-link fields, not proof of a coherent filesystem snapshot or SHA algorithm.
   Captured identity/content normalized0;external identity/content change to1
   may occur at gap1 before firststat,2 before scan,3 before secondstat,4 after
   secondstat before reuse,5 after reuse before outerstat,6 after finalstat.
   No attempt to solve TOCTOU: post-sample same-identity changes and changes
   after last stat may escape; LastCheckGap witness makes this limitation visible.
   One synchronous caller, stable immutable captured strings, successful ordinary
   deepcopy, detached standard containers. Source content lifetime/scan scratch,
   OOM, parser/SQLite workspace, foreign aliases, exceptions retaining scan data,
   arbitrary concurrent writers, object/RSS/OS durability excluded. Current scan
   extras and caller-derived link coverage must survive copying captured fields.
   Caller mutation is an explicit final probe of container isolation, not source
   mutation. No queues/CVs/mutex contention in scoped helper; finite local steps
   weakly fair. Active path is reference behavior, not new active integrity proof.
   API root remains stable; closed outer generation failure is represented by
   GenerationChanged. Retired API-wide generation validation is outside scope. *)
VARIABLES c,f
vars == <<c,f>>
Init == /\ f=[id |-> 0,value |-> 0]
 /\ c=[pc |-> "entry",entryOK |-> FALSE,firstOK |-> FALSE,secondOK |-> FALSE,
 equal |-> FALSE,outerOK |-> FALSE,generationOK |-> FALSE,scanned |-> FALSE,
 sample |-> 0,origin |-> "none",coverage |-> 0,extra |-> 0,alias |-> FALSE,
 capturedContainer |-> 0,callerContainer |-> 0,reused |-> FALSE,returned |-> FALSE,failed |-> FALSE]
Entry == /\ c.pc="entry"
 /\ c'=[c EXCEPT !.entryOK=Available /\ Drained,
       !.pc=IF Available /\ Drained THEN (IF Kind="active" THEN "activeCopy" ELSE "gap1") ELSE "error"]
 /\ UNCHANGED f
Changed == [id |-> IF ChangeKind \in {"identity","both"} THEN 1 ELSE f.id,
            value |-> IF ChangeKind \in {"content","both"} THEN 1 ELSE f.value]
Gap(n,p) == /\ c.pc=(CASE n=1 -> "gap1" [] n=2 -> "gap2" [] n=3 -> "gap3" [] n=4 -> "gap4" [] n=5 -> "gap5" [] OTHER -> "gap6")
 /\ f'=(IF ChangeAt=n THEN Changed ELSE f)
 /\ c'=[c EXCEPT !.pc=p]
First == /\ c.pc="first"
 /\ c'=[c EXCEPT !.firstOK=f.id=0 /\ Fault#"first",
       !.pc=IF f.id=0 /\ Fault#"first" THEN "gap2" ELSE "error"]
 /\ UNCHANGED f
Scan == /\ c.pc="scan"
 /\ c'=[c EXCEPT !.scanned=Fault#"scan",!.sample=f.value,!.origin="fresh",
       !.coverage=Rows,!.extra=Extra,!.pc=IF Fault="scan" THEN "error" ELSE "gap3"]
 /\ UNCHANGED f
Second == /\ c.pc="second"
 /\ c'=[c EXCEPT !.secondOK=f.id=0 /\ Fault#"second",!.equal=c.sample=0,
       !.pc=IF f.id=0 /\ Fault#"second" /\ c.sample=0 THEN "gap4" ELSE "error"]
 /\ UNCHANGED f
Reuse == /\ c.pc="reuse"
 /\ c'=[c EXCEPT !.origin="captured",!.alias=FALSE,!.reused=TRUE,!.pc="gap5"]
 /\ UNCHANGED f
ActiveCopy == /\ c.pc="activeCopy"
 /\ c'=[c EXCEPT !.origin="captured",!.alias=FALSE,!.coverage=Rows,!.extra=Extra,!.pc="gap5"]
 /\ UNCHANGED f
Outer == /\ c.pc="outer"
 /\ c'=[c EXCEPT !.outerOK=f.id=0 /\ Fault#"outer",!.generationOK=~GenerationChanged,
       !.pc=IF f.id=0 /\ Fault#"outer" /\ ~GenerationChanged THEN "gap6" ELSE "error"]
 /\ UNCHANGED f
Return == /\ c.pc="return"
 /\ c'=[c EXCEPT !.returned=TRUE,!.pc="mutate"] /\ UNCHANGED f
CallerMutate == /\ c.pc="mutate"
 /\ c'=[c EXCEPT !.callerContainer=1,!.capturedContainer=IF c.alias THEN 1 ELSE @,!.pc="done"]
 /\ UNCHANGED f
Fail == /\ c.pc="error"
 /\ c'=[c EXCEPT !.failed=TRUE,!.returned=FALSE,!.pc="done"] /\ UNCHANGED f
Step == Entry \/ First \/ Scan \/ Second \/ Reuse \/ ActiveCopy \/ Outer \/ Return \/ CallerMutate \/ Fail
 \/ Gap(1,"first") \/ Gap(2,"scan") \/ Gap(3,"second") \/ Gap(4,"reuse")
 \/ Gap(5,IF Kind="retired" THEN "gap6" ELSE "outer") \/ Gap(6,"return")
Next == Step \/ (c.pc="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
TypeOK == f.id \in 0..1 /\ f.value \in 0..1 /\ c.origin \in {"none","fresh","captured"}
FirstGate == c.scanned => c.firstOK
ReuseValidated == c.reused => c.firstOK /\ c.scanned /\ c.secondOK /\ c.equal
ReturnVerified == c.returned => c.entryOK /\ (Kind="active" \/ (c.firstOK /\ c.scanned /\ c.secondOK /\ c.equal))
 /\ (Kind="retired" \/ (c.outerOK /\ c.generationOK))
BorrowedContents == c.returned => c.origin="captured"
FreshFields == c.returned => c.coverage=Rows /\ c.extra=Extra
CaptureImmutable == c.capturedContainer=0
NoReturnOnError == c.failed => ~c.returned
Progress == <>(c.pc="done")
Success == c.pc="done" /\ c.returned
FirstRejected == c.pc="done" /\ c.failed /\ ~c.firstOK /\ ~c.scanned
ContentRejected == c.pc="done" /\ c.failed /\ c.scanned /\ ~c.equal
SecondRejected == c.pc="done" /\ c.failed /\ c.scanned /\ ~c.secondOK
OuterRejected == c.pc="done" /\ c.failed /\ c.reused /\ ~c.outerOK
FreshReturn == c.returned /\ c.coverage=1 /\ c.extra=1
CallerIsolated == c.pc="done" /\ c.returned /\ c.callerContainer=1 /\ c.capturedContainer=0
LastCheckGap == c.returned /\ f.id=1
InvisibleContentGap == c.returned /\ f.value=1 /\ c.sample=0
GateRejected == c.pc="done" /\ c.failed /\ ~c.entryOK
=============================================================================

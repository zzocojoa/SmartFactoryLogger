------------------------- MODULE ImageManifestOwnership -------------------------
EXTENDS Naturals
CONSTANTS Capacity, Base, ContentRequest, OutputRequest, Caller, Mode, Retain
ASSUME /\ Capacity \in Nat /\ Base \in 0..Capacity
 /\ ContentRequest \in 1..2 /\ OutputRequest \in 1..2
 /\ Caller \in {"initial","final"} /\ Mode \in 0..6
 /\ Retain \in BOOLEAN /\ (Retain => Caller="initial" /\ Mode=5)
(* repository.py SHA256
   c478d7098572de9a42e6e346551a4f458435ec26e24e9fb77a5772158cebe461.
   344-353 clear completed ordinary chained frames/cycles;356-363 content
   bound;989-1005 atomic shared check/add/refund;1524 borrowed string config,
   1525-1527 source lease before strip/getters/builder1530-1565;1566-1571 helper
   errors clear completed frames and local roots but keep caller lease.
   Final1573-1607 owns source ExitStack, separate output lease1590-1600,
   clears output before refund then outer frames/source before resources.close.
   Initial2602-2605 passes source stack;2611-2635 helper errors become explicit
   unfinalized closeout, not valid manifest.2636-2667 separate output pipeline;
   2668-2692 output may be retained for recovery, source never transferred.
   New model needed: FactManifestLifetime treats every helper failure as total
   failure, whereas initial sidecar can successfully write unfinalized evidence.
   One synchronous caller, fixed Base other occupancy, no competing acquisition
   in this model: each admission/refund abstracts one runtime mutex section.
   Content/output request1..2 normalized aggregate content amounts, not byte
   formula/RSS proof. Caller initial/final, Mode0 normal;1 ordinary getter
   error;2 FactPersistencePending;3 builder error;4 serialization error;
   5 write error;6 preflight error. Getter errors require runtime state; offline
   fallback scan/reconstruction and swallowed offline errors are excluded.
   Source/config parsing, Path/OS objects, getter internals, arbitrary aliases,
   OOM/BaseException, cleanup failures and exception attributes owning arbitrary
   payload are excluded. Standard stable string config and finite ordinary
   cleanup assumed; shared timestamp/config strings have external ownership.
   Initial error marker contents are separate source/error-registry scope.
   Here valid means a helper-returned manifest, not physical data certification.
   Final result error propagates, initial helper failure may write incomplete
   evidence. Output write is abstract response, not disk durability proof.
   For final output errors, source-bearing frames may be conservatively kept
   until outer frame cleanup, although inner clear can already release them.
   No queues/condition waits/workers; weak fairness on finite local steps gives
   cleanup completion, not recovery progress or successful budget admission. *)
VARIABLES c,charged
vars == <<c,charged>>
Init == /\ charged=Base
 /\ c=[pc |-> "sourceAdmit",sourceHeld |-> 0,outputHeld |-> 0,
 sg |-> 0,sr |-> 0,og |-> 0,orr |-> 0,denied |-> 0,getter |-> FALSE,
 local |-> FALSE,root |-> FALSE,helperFrame |-> FALSE,callerFrame |-> FALSE,
 outputFrame |-> FALSE,text |-> FALSE,returned |-> FALSE,helperFailed |-> FALSE,
 unfinalized |-> FALSE,rendered |-> FALSE,outputFailed |-> FALSE,
 retained |-> FALSE,sourceCleaned |-> FALSE,outputHandled |-> FALSE,
 borrowCharge |-> 0,result |-> "pending"]
SourceAdmit == /\ c.pc="sourceAdmit"
 /\ IF charged+ContentRequest<=Capacity
    THEN /\ charged'=charged+ContentRequest
         /\ c'=[c EXCEPT !.sourceHeld=ContentRequest,!.sg=1,!.pc="getter"]
    ELSE /\ UNCHANGED charged
         /\ c'=[c EXCEPT !.denied=1,!.helperFailed=TRUE,!.pc="helperFailure"]
Getter == /\ c.pc="getter"
 /\ c'=[c EXCEPT !.getter=TRUE,!.local=TRUE,!.borrowCharge=0,
       !.helperFrame=Mode \in {1,2},!.helperFailed=Mode \in {1,2},
       !.pc=IF Mode \in {1,2} THEN "helperFrames" ELSE "build"]
 /\ UNCHANGED charged
Build == /\ c.pc="build"
 /\ c'=[c EXCEPT !.helperFrame=Mode=3,!.helperFailed=Mode=3,
       !.pc=IF Mode=3 THEN "helperFrames" ELSE "return"]
 /\ UNCHANGED charged
Return == /\ c.pc="return"
 /\ c'=[c EXCEPT !.returned=TRUE,!.root=TRUE,!.local=FALSE,!.pc="preflight"]
 /\ UNCHANGED charged
HelperFrames == /\ c.pc="helperFrames"
 /\ c'=[c EXCEPT !.helperFrame=FALSE,!.pc="helperLocals"]
 /\ UNCHANGED charged
HelperLocals == /\ c.pc="helperLocals"
 /\ c'=[c EXCEPT !.local=FALSE,!.pc="helperFailure"]
 /\ UNCHANGED charged
HelperFailure == /\ c.pc="helperFailure"
 /\ c'=[c EXCEPT !.unfinalized=Caller="initial",
       !.result=IF Caller="final" THEN "error" ELSE @,
       !.pc=IF Caller="initial" THEN "preflight" ELSE "outerFrames"]
 /\ UNCHANGED charged
Preflight == /\ c.pc="preflight"
 /\ c'=[c EXCEPT !.outputFailed=Mode=6,!.callerFrame=Mode=6 /\ c.root,
       !.result=IF Mode=6 THEN "error" ELSE @,
       !.pc=IF Mode=6 THEN "outerFrames" ELSE "outputAdmit"]
 /\ UNCHANGED charged
OutputAdmit == /\ c.pc="outputAdmit"
 /\ IF charged+OutputRequest<=Capacity
    THEN /\ charged'=charged+OutputRequest
         /\ c'=[c EXCEPT !.outputHeld=OutputRequest,!.og=1,!.pc="serialize"]
    ELSE /\ UNCHANGED charged
         /\ c'=[c EXCEPT !.denied=2,!.outputFailed=TRUE,!.result="error",!.pc="outerFrames"]
Serialize == /\ c.pc="serialize"
 /\ c'=[c EXCEPT !.rendered=TRUE,!.text=Mode#4,!.outputFrame=Mode=4,
       !.callerFrame=Mode=4 /\ c.root,!.outputFailed=Mode=4,
       !.result=IF Mode=4 THEN "error" ELSE @,
       !.pc=IF Mode=4 THEN (IF Caller="final" THEN "outputFrames" ELSE "outerFrames") ELSE "write"]
 /\ UNCHANGED charged
Write == /\ c.pc="write"
 /\ c'=[c EXCEPT !.outputFrame=Mode=5,!.callerFrame=Mode=5 /\ c.root,
       !.outputFailed=Mode=5,!.retained=Retain,
       !.result=IF Mode=5 THEN "error" ELSE IF c.unfinalized THEN "written-incomplete" ELSE "written-valid",
       !.pc=IF Caller="final" THEN "outputFrames" ELSE "outerFrames"]
 /\ UNCHANGED charged
OutputFrames == /\ c.pc="outputFrames"
 /\ c'=[c EXCEPT !.outputFrame=FALSE,!.pc="outputClean"]
 /\ UNCHANGED charged
OuterFrames == /\ c.pc="outerFrames"
 /\ c'=[c EXCEPT !.callerFrame=FALSE,!.outputFrame=FALSE,!.helperFrame=FALSE,!.pc="sourceClean"]
 /\ UNCHANGED charged
SourceClean == /\ c.pc="sourceClean"
 /\ c'=[c EXCEPT !.root=FALSE,!.local=FALSE,!.sourceCleaned=TRUE,
       !.pc=IF c.outputHandled THEN "sourceRefund" ELSE "outputClean"]
 /\ UNCHANGED charged
OutputClean == /\ c.pc="outputClean"
 /\ c'=[c EXCEPT !.text=IF c.retained THEN @ ELSE FALSE,!.pc="outputRefund"]
 /\ UNCHANGED charged
OutputRefund == /\ c.pc="outputRefund"
 /\ charged'=(IF c.retained THEN charged ELSE charged-c.outputHeld)
 /\ c'=[c EXCEPT !.outputHeld=IF c.retained THEN @ ELSE 0,
       !.orr=@+(IF ~c.retained /\ c.outputHeld>0 THEN 1 ELSE 0),!.outputHandled=TRUE,
       !.pc=IF c.sourceCleaned THEN "sourceRefund" ELSE "outerFrames"]
SourceRefund == /\ c.pc="sourceRefund"
 /\ charged'=charged-c.sourceHeld
 /\ c'=[c EXCEPT !.sourceHeld=0,!.sr=@+(IF c.sourceHeld>0 THEN 1 ELSE 0),!.pc="done"]
Step == SourceAdmit \/ Getter \/ Build \/ Return \/ HelperFrames \/ HelperLocals \/ HelperFailure \/ Preflight \/ OutputAdmit \/ Serialize \/ Write \/ OutputFrames \/ OuterFrames \/ SourceClean \/ OutputClean \/ OutputRefund \/ SourceRefund
Next == Step \/ (c.pc="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
TypeOK == c.sourceHeld \in {0,ContentRequest} /\ c.outputHeld \in {0,OutputRequest} /\ c.denied \in 0..2
CapacityBound == charged<=Capacity /\ charged>=Base
Conservation == charged=Base+c.sourceHeld+c.outputHeld+c.borrowCharge
SourcePreallocation == c.getter => c.sg=1
OutputPreallocation == c.rendered => c.og=1
SourceOwned == (c.local \/ c.root \/ c.helperFrame \/ c.callerFrame) => c.sourceHeld=ContentRequest
OutputOwned == (c.text \/ c.outputFrame) => c.outputHeld=OutputRequest
BorrowedUncharged == c.borrowCharge=0
FallbackHonest == c.helperFailed => ~c.returned /\ (c.rendered => Caller="initial" /\ c.unfinalized)
Once == /\ c.sr<=c.sg /\ c.sg<=1 /\ c.orr<=c.og /\ c.og<=1
 /\ (c.pc="done" => c.sr=c.sg /\ c.orr+(IF c.retained THEN 1 ELSE 0)=c.og)
EndClean == c.pc="done" => ~c.local /\ ~c.root /\ ~c.helperFrame /\ ~c.callerFrame /\ ~c.outputFrame
 /\ c.sourceHeld=0 /\ c.text=c.retained /\ c.outputHeld=(IF c.retained THEN OutputRequest ELSE 0)
ResultContract == c.pc="done" => c.result=(IF c.outputFailed \/ (Caller="final" /\ c.helperFailed) THEN "error" ELSE IF c.helperFailed THEN "written-incomplete" ELSE "written-valid")
Progress == <>(c.pc="done")
ValidDone == c.pc="done" /\ c.result="written-valid"
IncompleteDone == c.pc="done" /\ c.result="written-incomplete" /\ c.unfinalized
DeniedBeforeGetter == c.denied=1 /\ ~c.getter
ReturnedOwned == c.pc="preflight" /\ c.returned /\ c.sourceHeld=ContentRequest
Overlapped == c.sourceHeld=ContentRequest /\ c.outputHeld=OutputRequest
HelperFrameHeld == c.helperFrame /\ c.sourceHeld=ContentRequest
OutputFrameHeld == c.outputFrame /\ c.outputHeld=OutputRequest
RetainedOnly == c.pc="done" /\ c.retained /\ c.sourceHeld=0 /\ c.outputHeld=OutputRequest
FinalPropagated == c.pc="done" /\ Caller="final" /\ c.helperFailed /\ c.result="error" /\ ~c.rendered
OutputDenied == c.pc="done" /\ c.denied=2
=============================================================================

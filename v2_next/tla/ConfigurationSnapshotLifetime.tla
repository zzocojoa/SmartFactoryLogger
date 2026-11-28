-------------------- MODULE ConfigurationSnapshotLifetime --------------------
EXTENDS Naturals
CONSTANTS Capacity, Base, Borrowed, ReplaceInput, LimitOK, Mode
ASSUME /\ Capacity \in Nat /\ Base \in 0..Capacity /\ Borrowed \in {0,1,3,5}
       /\ ReplaceInput \in BOOLEAN /\ LimitOK \in BOOLEAN /\ Mode \in 0..7
(* spot_config_provenance.py78-121 freezes borrowed plain text and estimates
   new contents;344-455 enters caller ExitStack then settings/fingerprint
   scratch helpers and returns snapshot. Hash062b65cbdd8d03a41c486a66f9d5f752459c9ea021d9e23c6015a7f271c9ad14.
   repository.py967-983 atomic shared ledger;1486-1495/2311-2312 forward stack;
   2564-2595 independent serialization;2596-2628 clear completed chained frames,
   caller roots and unretained serialized text before reservation releases.
   Hash8d541d0af2f6f0bac7761e9718c43e9c74bba79fa671e9791798db63826e7551.
   One synchronous CSV caller and fixed Base peer/commit occupancy, no racing
   lock acquisition. Each admission/refund is one runtime_lock critical section.
   Fresh aggregate content=1, scratch=1, serialized output=1 are normalized
   capacities, NOT a proof of Unicode/diagnostic/content byte formulas or RSS.
   Two sequential scratch rounds abstract settings hash and fingerprint helper;
   their internal parser/normalization nesting is not re-proved. Their returned
   fresh strings belong to aggregate content, not freed helper scratch.
   Borrowed immutable input references have an external owner, require no new
   charge, and remain stable when the global config text reference is replaced.
   Nontext settings/whole generation/file identity are not atomic here.
   Modes0 normal;1 first scratch error;2 construction error after first hash;
   3 second scratch error;4 caller error after return;5 serialization failure;
   6 recoverable writer failure;7 plain-string preflight rejection.
   Completed ordinary frames may retain fresh contents until caller catches and
   clears them. No external aliases, arbitrary __str__, callback misbehavior,
   OOM/BaseException, cleanup failure/stall, whole recovery or API caller without
   content_resources. Finite local phases/weak fairness imply cleanup returns.
   No queue, consumer, condition variable or worker-count protocol applies. *)
VARIABLES c, charged
vars == <<c,charged>>
Init == /\ charged=Base
 /\ c=[pc |-> "freeze",held |-> <<0,0,0>>,grants |-> <<0,0,0>>,refunds |-> <<0,0,0>>,
        stage |-> 1,round |-> 1,borrowCharge |-> 0,frozenId |-> 0,globalId |-> 1,usedId |-> 0,
        entered |-> FALSE,fresh |-> FALSE,scratch |-> FALSE,scratchFrame |-> FALSE,
        helperFrame |-> FALSE,callerFrame |-> FALSE,roots |-> FALSE,returned |-> FALSE,
        serialized |-> FALSE,retained |-> FALSE,denied |-> 0,result |-> "pending"]
Freeze == /\ c.pc="freeze"
 /\ charged'=charged /\ c'=[c EXCEPT !.borrowCharge=0,!.frozenId=c.globalId,!.globalId=IF ReplaceInput THEN 2 ELSE @,
          !.pc=IF Mode=7 THEN "frames" ELSE "admit",!.result=IF Mode=7 THEN "failed" ELSE @]
Admit == /\ c.pc="admit"
 /\ IF (c.stage#1 \/ LimitOK) /\ charged+1<=Capacity
       THEN /\ charged'=charged+1
            /\ c'=[c EXCEPT !.held[c.stage]=1,!.grants[c.stage]=@+1,
                    !.pc=CASE c.stage=1 -> "begin" [] c.stage=2 -> "scratch" [] OTHER -> "serialize"]
       ELSE /\ UNCHANGED charged
            /\ c'=[c EXCEPT !.denied=c.stage,!.helperFrame=c.fresh,!.result="failed",!.pc="frames"]
Begin == /\ c.pc="begin"
 /\ c'=[c EXCEPT !.entered=TRUE,!.stage=2,!.pc="admit"]
 /\ UNCHANGED charged
Scratch == /\ c.pc="scratch"
 /\ c'=[c EXCEPT !.scratch=TRUE,!.scratchFrame=(Mode=1 /\ c.round=1) \/ (Mode=3 /\ c.round=2),
          !.helperFrame=(((Mode=1 /\ c.round=1) \/ (Mode=3 /\ c.round=2)) /\ c.fresh),!.pc="scratchClear"]
 /\ UNCHANGED charged
ScratchClear == /\ c.pc="scratchClear"
 /\ c'=[c EXCEPT !.result=IF c.scratchFrame THEN "failed" ELSE @,
          !.scratch=FALSE,!.scratchFrame=FALSE,!.pc="scratchRelease"]
 /\ UNCHANGED charged
ScratchRelease == /\ c.pc="scratchRelease"
 /\ charged'=charged-c.held[2]
 /\ c'=[c EXCEPT !.held[2]=0,!.refunds[2]=@+1,!.pc=IF c.result="failed" THEN "frames" ELSE "build"]
Build == /\ c.pc="build"
 /\ c'=[c EXCEPT !.fresh=TRUE,!.usedId=c.frozenId,
          !.helperFrame=(Mode=2),!.result=IF Mode=2 THEN "failed" ELSE @,
          !.round=2,!.pc=IF Mode=2 THEN "frames" ELSE IF c.round=1 THEN "admit" ELSE "return"]
 /\ UNCHANGED charged
Return == /\ c.pc="return"
 /\ charged'=charged /\ c'=[c EXCEPT !.returned=TRUE,!.roots=TRUE,!.pc="consume"]
Consume == /\ c.pc="consume"
 /\ c'=[c EXCEPT !.callerFrame=(Mode=4),!.result=IF Mode=4 THEN "failed" ELSE @,
          !.stage=3,!.pc=IF Mode=4 THEN "frames" ELSE "admit"]
 /\ UNCHANGED charged
Serialize == /\ c.pc="serialize"
 /\ c'=[c EXCEPT !.serialized=TRUE,!.callerFrame=(Mode=5),
          !.result=IF Mode=5 THEN "failed" ELSE @,!.pc=IF Mode=5 THEN "frames" ELSE "write"]
 /\ UNCHANGED charged
Write == /\ c.pc="write"
 /\ c'=[c EXCEPT !.retained=(Mode=6),!.callerFrame=(Mode=6),
          !.result=IF Mode=6 THEN "failed" ELSE "written",!.pc="frames"]
 /\ UNCHANGED charged
Frames == /\ c.pc="frames"
 /\ c'=[c EXCEPT !.helperFrame=FALSE,!.callerFrame=FALSE,!.pc="rootsClear"]
 /\ UNCHANGED charged
RootsClear == /\ c.pc="rootsClear"
 /\ c'=[c EXCEPT !.roots=FALSE,!.fresh=FALSE,!.serialized=IF c.retained THEN @ ELSE FALSE,!.pc="outputRelease"]
 /\ UNCHANGED charged
OutputRelease == /\ c.pc="outputRelease"
 /\ charged'=(IF c.retained THEN charged ELSE charged-c.held[3])
 /\ c'=[c EXCEPT !.held[3]=IF c.retained THEN @ ELSE 0,
          !.refunds[3]=@+(IF ~c.retained /\ c.held[3]>0 THEN 1 ELSE 0),!.pc="contentRelease"]
ContentRelease == /\ c.pc="contentRelease"
 /\ charged'=charged-c.held[1]
 /\ c'=[c EXCEPT !.held[1]=0,!.refunds[1]=@+(IF c.held[1]>0 THEN 1 ELSE 0),!.pc="done"]
Step == Freeze \/ Admit \/ Begin \/ Scratch \/ ScratchClear \/ ScratchRelease \/ Build \/ Return \/ Consume \/ Serialize \/ Write \/ Frames \/ RootsClear \/ OutputRelease \/ ContentRelease
Next == Step \/ (c.pc="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
TypeOK == /\ c.round \in 1..2 /\ c.stage \in 1..3 /\ \A i \in 1..3: c.held[i] \in 0..1
CapacityBound == charged<=Capacity
Conservation == charged=Base+c.held[1]+c.held[2]+c.held[3]+c.borrowCharge
NoBorrowCharge == c.borrowCharge=0
Preallocation == c.entered => c.grants[1]=1
FreshOwned == (c.fresh \/ c.helperFrame \/ c.callerFrame \/ c.roots) => c.held[1]=1
ScratchOwned == (c.scratch \/ c.scratchFrame) => c.held[2]=1
OutputOwned == c.serialized => c.held[3]=1
FrozenInput == c.usedId#0 => c.usedId=c.frozenId
Once == /\ \A i \in 1..3: c.refunds[i]<=c.grants[i] /\ c.grants[i]<=(IF i=2 THEN 2 ELSE 1)
        /\ (c.pc="done" => \A i \in 1..3: c.refunds[i]+c.held[i]=c.grants[i])
EndClean == c.pc="done" => /\ ~c.fresh /\ ~c.helperFrame /\ ~c.callerFrame /\ ~c.roots
            /\ ~c.scratch /\ ~c.scratchFrame /\ c.held[1]=0 /\ c.held[2]=0
            /\ c.serialized=c.retained /\ c.held[3]=(IF c.retained THEN 1 ELSE 0)
ResultContract == c.pc="done" => c.result=(IF Mode#0 \/ c.denied>0 THEN "failed" ELSE "written")
Progress == <>(c.pc="done")
Success == c.pc="done" /\ c.result="written"
ContentDenied == c.pc="done" /\ c.denied=1 /\ ~c.entered
ScratchDenied == c.pc="done" /\ c.denied=2
Nested == c.scratch /\ c.held[1]=1 /\ c.held[2]=1
ReturnedOwned == c.pc="consume" /\ c.roots /\ c.held[1]=1 /\ c.held[2]=0
FrameHeld == c.helperFrame \/ c.callerFrame
RetainedOnly == c.pc="done" /\ c.retained /\ c.held = <<0,0,1>>
ReplacementUsed == c.usedId=1 /\ c.globalId=2
FailedClean == c.pc="done" /\ c.result="failed" /\ ~c.retained
=============================================================================

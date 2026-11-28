------------------------- MODULE FactManifestLifetime -------------------------
EXTENDS Naturals
CONSTANTS Capacity, Base, Count, FactKind, Source, Mode, FaultOwner, FaultRound
ASSUME /\ Capacity \in Nat /\ Base \in 0..Capacity /\ Count \in 1..2
 /\ FactKind \in 0..2 /\ Source \in BOOLEAN /\ Mode \in 0..6
 /\ FaultOwner \in 1..Count /\ FaultRound \in 1..2
(* changeover_candidate_resolution_fact.py57-132: both public builders share
   _build_fact_manifest;95-101 bounds path/SHA/source ID fresh content before
   118-121 stat/CSV reading/hash or126 path render.135-160 skips fact hash for
   missing/empty facts, optional source hash still runs, each8192 scratch ends
   independently of returned SHA content. Source SHA256:
   a607fbc782f411bca1f964d4916b85241b7d441af8e4e0bcdfd3195421014915.
   repository.py967-983 atomic mutex check/add/refund;1561-1577,2323-2328
   forward caller ExitStack to BOTH builders sequentially;2576-2618 independent
   serialization and retained recovery;2622-2640 ordinary completed chained
   frames and caller roots cleared before content ExitStack closes. Source:
   5a5cc148eb1c74a0acecc5a261b42f1381039a298fafc4f4a1a023fe7e8d1a09.
   Reused returned-content protocol for initial runtime metadata:
   backend/version.py202-223 (SHA256
   5cb00d5aab8f30be8581d0bf055b33b1fa442c3058e3365bfba32491a85735fd)
   resolves executable Path at215 BEFORE its content admission at217. Thus
   this model does NOT prove preallocation of resolver workspace/Path caches,
   internal OS/Python objects or failures before resolve returns. The admitted
   scope is final returned executable path/naive mtime content at218-223.
   repository.py2240-2242 admits created_at42 first, then2278-2279 runtime
   contents; timestamp is actually rendered later at2293. runtime-* configs
   use Count2,FactKind0,SourceFALSE: owner1 timestamp, owner2 runtime info.
   Making owner1 content live/returned before owner2 is a conservative lifetime
   overapproximation; successful runtime info precedes actual timestamp render.
   Mode2/owner2 abstracts ordinary returned-content helper error, Mode3 caller
   error includes later timestamp construction. Stat OSError yielding mtimeNone
   is a successful branch within the same capacity, not Mode6 failure. Missing
   optional mtime does not release the aggregate runtime content early.
   Normalized capacity assumes content bound, does not prove42/19/path formula.
   One caller, Count1/2 builders, fixed Base peer/other provenance occupancy.
   Admission/refund is one runtime_lock critical section, no dynamic peer or
   lock contention. Content per manifest=1, scratch=1, serialized output=1 are
   normalized independent credits; no proof of byte/path arithmetic or RSS.
   FactKind0 missing,1 empty,2 nonempty; SourceTRUE adds optional source hash.
   Production calls have SourceFALSE; TRUE tests shared helper contract only.
   Optional source Path internal cache allocations are outside this returned
   manifest-content model; normalized capacity is not their byte bound.
   Immutable schema/column strings borrowed, not copied/charged again. Lists,
   dicts, CSV parser internals, OS handles, crypto correctness excluded.
   Mode0 normal;1 selected hash fault;2 selected path/manifest construction
   fault;3 caller failure;4 serialization failure;5 retained writer recovery;
   6 selected file-stat/CSV read failure before scratch. Actual hash read count
   is0/1/2 hash sessions per successful builder, not readinto chunk count.
   Begin conservatively makes fact Path cached text live during stat/CSV access.
   Roots of a prior returned manifest overapproximate literal partial values
   that can already unwind on a later builder error; its credit still remains.
   Each scratch window/view cleaned before
   refund; returned digest remains under content credit. No source mutations,
   arbitrary aliases, hostile callback, OOM/BaseException or cleanup failure.
   Finite synchronous phases with weak fairness; no whole recovery progress,
   queues, condition variables, source CSV parse correctness, or standalone
   no-content_resources lifetime claim. Retained output is a separate owner. *)
Rounds == (IF FactKind=2 THEN 1 ELSE 0)+(IF Source THEN 1 ELSE 0)
VARIABLES c, charged
vars == <<c,charged>>
Init == /\ charged=Base
 /\ c=[pc |-> "admit",slot |-> 1,owner |-> 1,round |-> 1,releasing |-> Count,
 held |-> <<0,0,0,0>>,grants |-> <<0,0,0,0>>,refunds |-> <<0,0,0,0>>,
 entered |-> <<FALSE,FALSE>>,fresh |-> <<FALSE,FALSE>>,frames |-> <<FALSE,FALSE>>,
 roots |-> <<FALSE,FALSE>>,returned |-> <<FALSE,FALSE>>,reads |-> <<0,0>>,
 scratch |-> FALSE,hashFault |-> FALSE,serialized |-> FALSE,retained |-> FALSE,
 borrowCharge |-> 0,denied |-> 0,result |-> "pending"]
Admit == /\ c.pc="admit"
 /\ IF charged+1<=Capacity
    THEN /\ charged'=charged+1
         /\ c'=[c EXCEPT !.held[c.slot]=1,!.grants[c.slot]=@+1,
               !.pc=IF c.slot<=2 THEN "begin" ELSE IF c.slot=3 THEN "hash" ELSE "serialize"]
    ELSE /\ UNCHANGED charged
         /\ c'=[c EXCEPT !.denied=c.slot,!.result="failed",!.pc="frames"]
Begin == /\ c.pc="begin"
 /\ c'=[c EXCEPT !.entered[c.owner]=TRUE,!.fresh[c.owner]=TRUE,
      !.frames[c.owner]=Mode=6 /\ c.owner=FaultOwner,!.round=1,!.slot=3,
      !.result=IF Mode=6 /\ c.owner=FaultOwner THEN "failed" ELSE @,
      !.pc=IF Mode=6 /\ c.owner=FaultOwner THEN "frames" ELSE IF Rounds=0 THEN "build" ELSE "admit"]
 /\ UNCHANGED charged
Hash == /\ c.pc="hash"
 /\ c'=[c EXCEPT !.scratch=TRUE,!.reads[c.owner]=@+1,
      !.hashFault=Mode=1 /\ c.owner=FaultOwner /\ c.round=FaultRound,!.pc="hashClear"]
 /\ UNCHANGED charged
HashClear == /\ c.pc="hashClear"
 /\ c'=[c EXCEPT !.scratch=FALSE,!.fresh[c.owner]=@ \/ ~c.hashFault,
      !.frames[c.owner]=c.hashFault /\ c.fresh[c.owner],
      !.result=IF c.hashFault THEN "failed" ELSE @,!.pc="hashRelease"]
 /\ UNCHANGED charged
HashRelease == /\ c.pc="hashRelease"
 /\ charged'=charged-c.held[3]
 /\ c'=[c EXCEPT !.held[3]=0,!.refunds[3]=@+1,!.round=IF c.round<Rounds THEN @+1 ELSE @,
      !.pc=IF c.hashFault THEN "frames" ELSE IF c.round<Rounds THEN "admit" ELSE "build"]
Build == /\ c.pc="build"
 /\ c'=[c EXCEPT !.fresh[c.owner]=TRUE,!.borrowCharge=0,
      !.frames[c.owner]=Mode=2 /\ c.owner=FaultOwner,
      !.result=IF Mode=2 /\ c.owner=FaultOwner THEN "failed" ELSE @,
      !.pc=IF Mode=2 /\ c.owner=FaultOwner THEN "frames" ELSE "return"]
 /\ UNCHANGED charged
Return == /\ c.pc="return"
 /\ charged'=charged
 /\ c'=[c EXCEPT !.returned[c.owner]=TRUE,!.roots[c.owner]=TRUE,
      !.slot=IF c.owner<Count THEN c.owner+1 ELSE 4,
      !.owner=IF c.owner<Count THEN @+1 ELSE @,
      !.pc=IF c.owner<Count THEN "admit" ELSE "consume"]
Consume == /\ c.pc="consume"
 /\ c'=[c EXCEPT !.frames=IF Mode=3 THEN c.fresh ELSE @,
      !.result=IF Mode=3 THEN "failed" ELSE @,!.pc=IF Mode=3 THEN "frames" ELSE "admit"]
 /\ UNCHANGED charged
Serialize == /\ c.pc="serialize"
 /\ c'=[c EXCEPT !.serialized=TRUE,!.frames=IF Mode=4 THEN c.fresh ELSE @,
      !.result=IF Mode=4 THEN "failed" ELSE @,!.pc=IF Mode=4 THEN "frames" ELSE "write"]
 /\ UNCHANGED charged
Write == /\ c.pc="write"
 /\ c'=[c EXCEPT !.retained=Mode=5,!.frames=IF Mode=5 THEN c.fresh ELSE @,
      !.result=IF Mode=5 THEN "failed" ELSE "written",!.pc="frames"]
 /\ UNCHANGED charged
Frames == /\ c.pc="frames"
 /\ c'=[c EXCEPT !.frames= <<FALSE,FALSE>>,!.pc="rootsClear"]
 /\ UNCHANGED charged
RootsClear == /\ c.pc="rootsClear"
 /\ c'=[c EXCEPT !.roots= <<FALSE,FALSE>>,!.fresh= <<FALSE,FALSE>>,
      !.serialized=IF c.retained THEN @ ELSE FALSE,!.pc="outputRelease"]
 /\ UNCHANGED charged
OutputRelease == /\ c.pc="outputRelease"
 /\ charged'=(IF c.retained THEN charged ELSE charged-c.held[4])
 /\ c'=[c EXCEPT !.held[4]=IF c.retained THEN @ ELSE 0,
      !.refunds[4]=@+(IF ~c.retained /\ c.held[4]>0 THEN 1 ELSE 0),!.pc="contentRelease"]
ContentRelease == /\ c.pc="contentRelease"
 /\ charged'=charged-c.held[c.releasing]
 /\ c'=[c EXCEPT !.held[c.releasing]=0,
      !.refunds[c.releasing]=@+(IF c.held[c.releasing]>0 THEN 1 ELSE 0),
      !.releasing=IF c.releasing>1 THEN @-1 ELSE @,!.pc=IF c.releasing>1 THEN "contentRelease" ELSE "done"]
Step == Admit \/ Begin \/ Hash \/ HashClear \/ HashRelease \/ Build \/ Return \/ Consume \/ Serialize \/ Write \/ Frames \/ RootsClear \/ OutputRelease \/ ContentRelease
Next == Step \/ (c.pc="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
TypeOK == /\ c.owner \in 1..Count /\ c.round \in 1..2 /\ c.slot \in 1..4 /\ \A i \in 1..4: c.held[i] \in 0..1
CapacityBound == charged<=Capacity
Conservation == charged=Base+c.held[1]+c.held[2]+c.held[3]+c.held[4]+c.borrowCharge
NoBorrowCharge == c.borrowCharge=0
Preallocation == \A i \in 1..Count: c.entered[i] => c.grants[i]=1
FreshOwned == \A i \in 1..Count: (c.fresh[i] \/ c.frames[i] \/ c.roots[i]) => c.held[i]=1
ScratchOwned == c.scratch => c.held[3]=1
OutputOwned == c.serialized => c.held[4]=1
ReadContract == \A i \in 1..Count: /\ c.reads[i]<=Rounds /\ (c.returned[i] => c.reads[i]=Rounds)
Once == /\ \A i \in 1..4: c.refunds[i]<=c.grants[i] /\ c.grants[i]<=(IF i=3 THEN Count*Rounds ELSE 1)
        /\ (c.pc="done" => \A i \in 1..4: c.refunds[i]+c.held[i]=c.grants[i])
EndClean == c.pc="done" => /\ c.fresh= <<FALSE,FALSE>> /\ c.frames= <<FALSE,FALSE>> /\ c.roots= <<FALSE,FALSE>>
 /\ ~c.scratch /\ c.held[1]=0 /\ c.held[2]=0 /\ c.held[3]=0
 /\ c.serialized=c.retained /\ c.held[4]=(IF c.retained THEN 1 ELSE 0)
ExpectedFailure == c.denied>0 \/ Mode \in 2..6 \/ (Mode=1 /\ FaultRound<=Rounds)
ResultContract == c.pc="done" => c.result=(IF ExpectedFailure THEN "failed" ELSE "written")
Progress == <>(c.pc="done")
Success == c.pc="done" /\ c.result="written"
ContentDenied == c.pc="done" /\ c.denied \in 1..2 /\ ~c.entered[c.denied]
ScratchDenied == c.pc="done" /\ c.denied=3
OutputDenied == c.pc="done" /\ c.denied=4
ReturnedOwned == c.pc="consume" /\ c.held[1]=1 /\ (Count=2 => c.held[2]=1) /\ c.held[3]=0
Nested == c.scratch /\ c.held[c.owner]=1
BothOwned == c.owner=2 /\ c.scratch /\ c.held[1]=1 /\ c.held[2]=1
FrameHeld == \E i \in 1..Count: c.frames[i]
RetainedOnly == c.pc="done" /\ c.retained /\ c.held = <<0,0,0,1>>
FailedClean == c.pc="done" /\ c.result="failed" /\ ~c.retained
=============================================================================

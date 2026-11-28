-------------------- MODULE BundledProvenanceLifetime --------------------
EXTENDS Naturals
CONSTANTS Capacity, Base, SourceCost, Mode
ASSUME /\ Capacity \in Nat /\ Base \in 0..Capacity
       /\ SourceCost \in {1,3,5} /\ Mode \in 0..12
(* Frozen/budgeted caller only. backend/version.py108-158 (stat, admission,
   bounded read, size check, decode/parse/validation, frames/locals cleanup),
   resolve_runtime_git_commit161-171; repository.py2115-2117 and2222-2230
   parent SHA reservation/None early release;2557-2624 serialize, retain,
   chained-frame/local cleanup, independent serialization/parent releases.
   Source hashes: version bc2bf533ff516779a97a283238f65401cd5b01ede3c78a533acc54ff336494e6;
   repository f4450fd1ee266f6744597544a20ff602714b4bd36cff2c3b14148a49ba157190.
   repository967-983 mutex check/add/subtract are atomic actions. One caller
   and FIXED Base occupancy: no competing acquire, hence no explicit mutex pc.
   Request tokens are parent SHA(1), child workspace(SourceCost), serialized
   metadata(2). Capacities are normalized; 13*(n+1)+512 and40 are NOT proved.
   Raw/text/parsed contents and completed child frames need child ownership;
   one validated shared commit plus caller roots/chained frames need parent.
   Serialized copies own independent credit, possibly retained at terminal.
   Modes0 valid;1 missing/stat OSError;2 size changed;3 UnicodeError;
   4 JSONDecodeError;5 invalid fields/commit;6 open OSError;7 read OSError;
   8 close OSError;9 unexpected parser Exception;10 later payload failure;
   11 serialization error before recovery;12 writer error with recovery.
   Error frames are cleared and caught diagnostics dropped before return;
   no external retention of exception args/causes or parser input is assumed.
   Close/clear_frames/ExitStack terminate normally. Retention covers serialized
   content ownership only, not eventual recovery or filesystem safety.
   Finite local actions and weak fairness imply return. Excludes dev Git
   subprocess, nonbudgeted callers, all other metadata source construction,
   arbitrary concurrent peer changes, OOM/BaseException, hostile callbacks,
   same-size external replacement, physical byte arithmetic/allocator/RSS,
   Python/JSON/cryptographic correctness and whole service. No CV/FIFO/queue. *)
Request == <<1,SourceCost,2>>
VARIABLES c, charged
vars == <<c,charged>>
Init == /\ charged=Base
 /\ c=[pc |-> "reserve",stage |-> 1,held |-> <<0,0,0>>,grants |-> <<0,0,0>>,refunds |-> <<0,0,0>>,
        opened |-> 0,decoded |-> 0,parsed |-> 0,raw |-> FALSE,text |-> FALSE,payload |-> FALSE,
        childFrame |-> FALSE,diagnostic |-> FALSE,commit |-> FALSE,commitEver |-> FALSE,
        roots |-> FALSE,parentFrame |-> FALSE,causeFrame |-> FALSE,serialized |-> FALSE,
        retained |-> FALSE,denied |-> 0,readResult |-> "pending",result |-> "pending"]
Reserve == /\ c.pc="reserve"
 /\ IF charged+Request[c.stage]<=Capacity
       THEN /\ charged'=charged+Request[c.stage]
            /\ c'=[c EXCEPT !.held[c.stage]=Request[c.stage],!.grants[c.stage]=1,
                    !.pc=CASE c.stage=1 -> "stat" [] c.stage=2 -> "open" [] OTHER -> "serialize"]
       ELSE /\ UNCHANGED charged
            /\ c'=[c EXCEPT !.denied=c.stage,!.result="failed",!.pc="parentFrames"]
Stat == /\ c.pc="stat"
 /\ c'=[c EXCEPT !.pc=IF Mode=1 THEN "noneRelease" ELSE "reserve",!.stage=2,
          !.readResult=IF Mode=1 THEN "none" ELSE "pending"]
 /\ UNCHANGED charged
Open == /\ c.pc="open"
 /\ c'=[c EXCEPT !.opened=@+1,!.pc=IF Mode=6 THEN "childFrames" ELSE "read",
          !.readResult=IF Mode=6 THEN "none" ELSE "pending"]
 /\ UNCHANGED charged
Read == /\ c.pc="read"
 /\ c'=[c EXCEPT !.raw=(Mode#7),!.pc=IF Mode \in {7,8} THEN "childFrames" ELSE "sizeCheck",
          !.childFrame=(Mode=8),!.readResult=IF Mode \in {7,8} THEN "none" ELSE "pending"]
 /\ UNCHANGED charged
SizeCheck == /\ c.pc="sizeCheck"
 /\ c'=[c EXCEPT !.pc=IF Mode=2 THEN "childLocals" ELSE "decode",
          !.readResult=IF Mode=2 THEN "none" ELSE "pending"]
 /\ UNCHANGED charged
Decode == /\ c.pc="decode"
 /\ c'=[c EXCEPT !.decoded=@+1,!.text=(Mode#3),!.pc=IF Mode=3 THEN "childFrames" ELSE "parse",
          !.childFrame=(Mode=3),!.readResult=IF Mode=3 THEN "none" ELSE "pending"]
 /\ UNCHANGED charged
Parse == /\ c.pc="parse"
 /\ c'=[c EXCEPT !.parsed=@+1,!.payload=TRUE,!.childFrame=(Mode \in {4,9}),
          !.diagnostic=(Mode=4),!.pc=IF Mode \in {4,9} THEN "childFrames" ELSE "validate",
          !.readResult=IF Mode=4 THEN "none" ELSE IF Mode=9 THEN "error" ELSE "pending"]
 /\ UNCHANGED charged
Validate == /\ c.pc="validate"
 /\ c'=[c EXCEPT !.commit=(Mode#5),!.commitEver=(Mode#5),!.pc="childLocals",
          !.readResult=IF Mode=5 THEN "none" ELSE "commit"]
 /\ UNCHANGED charged
ChildFrames == /\ c.pc="childFrames"
 /\ c'=[c EXCEPT !.childFrame=FALSE,!.diagnostic=FALSE,!.pc="childLocals"]
 /\ UNCHANGED charged
ChildLocals == /\ c.pc="childLocals"
 /\ c'=[c EXCEPT !.raw=FALSE,!.text=FALSE,!.payload=FALSE,!.pc="childRelease"]
 /\ UNCHANGED charged
ChildRelease == /\ c.pc="childRelease"
 /\ charged'=charged-c.held[2]
 /\ c'=[c EXCEPT !.held[2]=0,!.refunds[2]=@+1,
          !.pc=IF c.readResult="commit" THEN "build" ELSE IF c.readResult="none" THEN "noneRelease" ELSE "parentFrames",
          !.result=IF c.readResult="error" THEN "failed" ELSE c.result]
NoneRelease == /\ c.pc="noneRelease"
 /\ charged'=charged-c.held[1]
 /\ c'=[c EXCEPT !.held[1]=0,!.refunds[1]=@+1,!.pc="build"]
Build == /\ c.pc="build"
 /\ c'=[c EXCEPT !.roots=c.commit,!.pc=IF Mode=10 THEN "parentFrames" ELSE "reserve",!.stage=3,
          !.parentFrame=(Mode=10 /\ c.commit),!.causeFrame=(Mode=10 /\ c.commit),
          !.result=IF Mode=10 THEN "failed" ELSE c.result]
 /\ UNCHANGED charged
Serialize == /\ c.pc="serialize"
 /\ c'=[c EXCEPT !.serialized=TRUE,!.pc=IF Mode=11 THEN "parentFrames" ELSE "write",
          !.parentFrame=(Mode=11 /\ c.commit),!.causeFrame=(Mode=11 /\ c.commit),
          !.result=IF Mode=11 THEN "failed" ELSE c.result]
 /\ UNCHANGED charged
Write == /\ c.pc="write"
 /\ c'=[c EXCEPT !.retained=(Mode=12),!.pc="parentFrames",!.result=IF Mode=12 THEN "failed" ELSE "written",
          !.parentFrame=(Mode=12 /\ c.commit),!.causeFrame=(Mode=12 /\ c.commit)]
 /\ UNCHANGED charged
ParentFrames == /\ c.pc="parentFrames"
 /\ c'=[c EXCEPT !.parentFrame=FALSE,!.causeFrame=FALSE,!.pc="parentLocals"]
 /\ UNCHANGED charged
ParentLocals == /\ c.pc="parentLocals"
 /\ c'=[c EXCEPT !.commit=FALSE,!.roots=FALSE,!.serialized=IF c.retained THEN @ ELSE FALSE,!.pc="serializationRelease"]
 /\ UNCHANGED charged
SerializationRelease == /\ c.pc="serializationRelease"
 /\ charged'=(IF c.retained THEN charged ELSE charged-c.held[3])
 /\ c'=[c EXCEPT !.held[3]=IF c.retained THEN @ ELSE 0,
          !.refunds[3]=@+(IF ~c.retained /\ c.held[3]>0 THEN 1 ELSE 0),!.pc="parentRelease"]
ParentRelease == /\ c.pc="parentRelease"
 /\ charged'=charged-c.held[1]
 /\ c'=[c EXCEPT !.held[1]=0,!.refunds[1]=@+(IF c.held[1]>0 THEN 1 ELSE 0),!.pc="done"]
Step == Reserve \/ Stat \/ Open \/ Read \/ SizeCheck \/ Decode \/ Parse \/ Validate \/ ChildFrames \/ ChildLocals \/ ChildRelease \/ NoneRelease \/ Build \/ Serialize \/ Write \/ ParentFrames \/ ParentLocals \/ SerializationRelease \/ ParentRelease
Next == Step \/ (c.pc="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
TypeOK == /\ charged \in Nat /\ c.opened \in 0..1 /\ c.decoded \in 0..1 /\ c.parsed \in 0..1
          /\ \A i \in 1..3: c.held[i] \in {0,Request[i]}
CapacityBound == charged<=Capacity
Conservation == charged=Base+c.held[1]+c.held[2]+c.held[3]
SourceAdmitted == c.opened>0 => c.grants[2]=1
SourceOwned == (c.raw \/ c.text \/ c.payload \/ c.childFrame \/ c.diagnostic) => c.held[2]=SourceCost
CommitOwned == (c.commit \/ c.roots \/ c.parentFrame \/ c.causeFrame) => c.held[1]=1
SerializationOwned == c.serialized => c.held[3]=2
NoPartialParse == Mode=2 => c.decoded=0 /\ c.parsed=0 /\ ~c.commitEver
ValidCommit == c.commitEver => Mode \in {0,10,11,12} /\ c.decoded=1 /\ c.parsed=1
EarlyNoneRelease == c.pc="build" /\ c.readResult="none" => c.held[1]=0
Once == /\ \A i \in 1..3: c.refunds[i]<=c.grants[i] /\ c.grants[i]<=1
        /\ (c.pc="done" => \A i \in 1..3: c.refunds[i]+(IF c.held[i]>0 THEN 1 ELSE 0)=c.grants[i])
EndClean == c.pc="done" => /\ ~c.raw /\ ~c.text /\ ~c.payload /\ ~c.childFrame /\ ~c.diagnostic
           /\ ~c.commit /\ ~c.roots /\ ~c.parentFrame /\ ~c.causeFrame
           /\ c.held[1]=0 /\ c.held[2]=0 /\ (c.serialized=c.retained)
           /\ c.held[3]=(IF c.retained THEN 2 ELSE 0) /\ charged=Base+c.held[3]
ResultContract == c.pc="done" => c.result=(IF c.denied>0 \/ Mode>=9 THEN "failed" ELSE "written")
Progress == <>(c.pc="done")
Success == c.pc="done" /\ c.result="written" /\ c.commitEver
AbsentSuccess == c.pc="done" /\ c.result="written" /\ ~c.commitEver
ParentDenied == c.pc="done" /\ c.denied=1 /\ c.opened=0
ChildDenied == c.pc="done" /\ c.denied=2 /\ c.opened=0
SerializationDenied == c.pc="done" /\ c.denied=3
Overlap == c.commit /\ c.held[2]>0
SharedRoots == c.roots /\ c.held[1]=1 /\ c.serialized
RetainedOnly == c.pc="done" /\ c.retained /\ c.held[1]=0 /\ c.held[3]=2
ChildError == c.childFrame /\ c.held[2]>0
ChainedError == c.causeFrame /\ c.parentFrame /\ c.held[1]=1
FailedClean == c.pc="done" /\ c.result="failed" /\ ~c.retained
=============================================================================

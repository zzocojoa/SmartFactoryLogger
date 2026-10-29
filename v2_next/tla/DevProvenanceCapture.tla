-------------------- MODULE DevProvenanceCapture --------------------
EXTENDS Naturals
CONSTANTS Capacity, Base, Length, Dirty, StatusBad, HeadBad, Ascii, Valid, Fault, LimitOK
ASSUME /\ Capacity \in Nat /\ Base \in 1..Capacity /\ Length \in {0,39,40,41,42,43,100}
       /\ Dirty \in BOOLEAN /\ StatusBad \in BOOLEAN /\ HeadBad \in BOOLEAN
       /\ Ascii \in BOOLEAN /\ Valid \in BOOLEAN /\ Fault \in 0..9 /\ LimitOK \in BOOLEAN
(* version.py56-105: per-call/shared admission, TemporaryFile, status/HEAD,
   read43/limit42/ASCII/40hex validation, close/frame/local cleanup/release.
   Source SHA697b2cd0402864ea29736d186a34d964de131c850cb55c847a6a421a7a69544f.
   repository.py967-983,2115-2117,2222-2230,2592-2624: atomic shared reservation
   and EXTERNALLY OWNED parent40. SHA f4450fd1ee266f6744597544a20ff602714b4bd36cff2c3b14148a49ba157190.
   Workspace641 is normalized to1. Base>=1 includes parent commit credit and
   a FIXED peer; one caller => no racing lock acquisition/no explicit mutex pc.
   Acquire/release each represents its full runtime_lock critical section.
   Length is actual HEAD output; only min(Length,43) is read into Python.
   Valid abstracts a stripped valid40-lowercasehex, possible only length40..42.
   Fault1 temp creation;2 status timeout;3 HEAD timeout;4 status seek;
   5 HEAD seek;6 read;7 close-after-close;8 unexpected decode Exception;
   9 ordinary status subprocess error. stdout is disk sink, stderr DEVNULL.
   Starts/completed count run attempts, not native PID creation; active marks
   the in-flight run responsibility, including a possible spawn failure.
   run's finite kill/wait is abstracted as TimeoutReap. TemporaryFile close,
   clear_frames and reservation release terminate normally; Fault7 means
   close reports OSError after closing, NOT proof of close-before OS cleanup.
   Weak fairness applies to finite synchronous actions. No CV/FIFO/consumer.
   No dynamic peers, grandchildren, stuck kill/wait, disk quota, RSS, internal
   allocations/arithmetic proof, BaseException/OOM, foreign callback/aliases,
   same-size repo consistency transaction, full sidecar/recovery proof.
   The returned SHA is covered by external parent credit, not this workspace. *)
VARIABLES c, charged
vars == <<c,charged>>
ReadSize == IF Length>43 THEN 43 ELSE Length
Eligible == ~Dirty /\ ~StatusBad /\ ~HeadBad /\ Ascii /\ Valid /\ Length \in 40..42 /\ Fault=0
Init == /\ charged=Base
 /\ c=[pc |-> "admit",held |-> 0,granted |-> 0,refunded |-> 0,denied |-> FALSE,
        sink |-> FALSE,active |-> "none",statusStarts |-> 0,headStarts |-> 0,
        completed |-> 0,statusAccepted |-> FALSE,readCalls |-> 0,readBytes |-> 0,
        raw |-> FALSE,text |-> FALSE,frame |-> FALSE,validated |-> FALSE,
        timedOut |-> FALSE,result |-> "none"]
Admit == /\ c.pc="admit"
 /\ IF LimitOK /\ charged+1<=Capacity
       THEN /\ charged'=charged+1
            /\ c'=[c EXCEPT !.held=1,!.granted=1,!.pc="create"]
       ELSE /\ UNCHANGED charged
            /\ c'=[c EXCEPT !.denied=TRUE,!.result="raised",!.pc="done"]
Create == /\ c.pc="create"
 /\ c'=[c EXCEPT !.sink=(Fault#1),!.frame=(Fault=1),!.pc=IF Fault=1 THEN "frames" ELSE "statusStart"]
 /\ UNCHANGED charged
StatusStart == /\ c.pc="statusStart"
 /\ c'=[c EXCEPT !.active="status",!.statusStarts=@+1,!.pc="statusFinish"]
 /\ UNCHANGED charged
StatusFinish == /\ c.pc="statusFinish"
 /\ c'=[c EXCEPT !.active=IF Fault=2 THEN @ ELSE "none",!.completed=@+(IF Fault=2 THEN 0 ELSE 1),
          !.frame=(Fault=9),!.pc=IF Fault=2 THEN "timeout" ELSE IF Fault=9 THEN "close" ELSE "statusCheck"]
 /\ UNCHANGED charged
StatusCheck == /\ c.pc="statusCheck"
 /\ c'=[c EXCEPT !.statusAccepted=(~Dirty /\ ~StatusBad /\ Fault#4),!.frame=(Fault=4),
          !.pc=IF Dirty \/ StatusBad \/ Fault=4 THEN "close" ELSE "headStart"]
 /\ UNCHANGED charged
HeadStart == /\ c.pc="headStart"
 /\ c'=[c EXCEPT !.active="head",!.headStarts=@+1,!.pc="headFinish"]
 /\ UNCHANGED charged
HeadFinish == /\ c.pc="headFinish"
 /\ c'=[c EXCEPT !.active=IF Fault=3 THEN @ ELSE "none",!.completed=@+(IF Fault=3 THEN 0 ELSE 1),
          !.pc=IF Fault=3 THEN "timeout" ELSE IF HeadBad THEN "close" ELSE "seek"]
 /\ UNCHANGED charged
TimeoutReap == /\ c.pc="timeout"
 /\ c'=[c EXCEPT !.active="none",!.completed=@+1,!.frame=TRUE,!.timedOut=TRUE,!.pc="close"]
 /\ UNCHANGED charged
Seek == /\ c.pc="seek"
 /\ c'=[c EXCEPT !.frame=(Fault=5),!.pc=IF Fault=5 THEN "close" ELSE "read"]
 /\ UNCHANGED charged
Read == /\ c.pc="read"
 /\ c'=[c EXCEPT !.raw=(Fault#6),!.frame=(Fault=6),!.readCalls=@+1,
          !.readBytes=IF Fault=6 THEN 0 ELSE ReadSize,!.pc=IF Fault=6 THEN "close" ELSE "lengthCheck"]
 /\ UNCHANGED charged
LengthCheck == /\ c.pc="lengthCheck"
 /\ c'=[c EXCEPT !.pc=IF c.readBytes>42 THEN "close" ELSE "decode"]
 /\ UNCHANGED charged
Decode == /\ c.pc="decode"
 /\ c'=[c EXCEPT !.text=(Ascii /\ Fault#8),!.frame=(~Ascii \/ Fault=8),
          !.result=IF Fault=8 THEN "raised" ELSE @,!.pc=IF ~Ascii \/ Fault=8 THEN "close" ELSE "validate"]
 /\ UNCHANGED charged
Validate == /\ c.pc="validate"
 /\ c'=[c EXCEPT !.validated=(Valid /\ Length \in 40..42),
          !.result=IF Valid /\ Length \in 40..42 THEN "commit" ELSE "none",!.pc="close"]
 /\ UNCHANGED charged
Close == /\ c.pc="close" /\ c.active="none"
 /\ c'=[c EXCEPT !.sink=FALSE,!.frame=(@ \/ Fault=7),
          !.result=IF Fault=7 THEN "none" ELSE @,!.pc="frames"]
 /\ UNCHANGED charged
Frames == /\ c.pc="frames"
 /\ c'=[c EXCEPT !.frame=FALSE,!.pc="locals"]
 /\ UNCHANGED charged
Locals == /\ c.pc="locals"
 /\ c'=[c EXCEPT !.raw=FALSE,!.text=FALSE,!.pc="release"]
 /\ UNCHANGED charged
Release == /\ c.pc="release"
 /\ charged'=charged-c.held
 /\ c'=[c EXCEPT !.held=0,!.refunded=@+1,!.pc="done"]
Step == Admit \/ Create \/ StatusStart \/ StatusFinish \/ StatusCheck \/ HeadStart \/ HeadFinish \/ TimeoutReap \/ Seek \/ Read \/ LengthCheck \/ Decode \/ Validate \/ Close \/ Frames \/ Locals \/ Release
Next == Step \/ (c.pc="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
TypeOK == /\ c.statusStarts \in 0..1 /\ c.headStarts \in 0..1 /\ c.readCalls \in 0..1
          /\ c.held \in 0..1 /\ c.active \in {"none","status","head"}
CapacityBound == charged<=Capacity
Conservation == charged=Base+c.held
Admitted == (c.sink \/ c.statusStarts>0 \/ c.headStarts>0) => c.granted=1
Owned == (c.sink \/ c.active#"none" \/ c.raw \/ c.text \/ c.frame) => c.held=1
StatusGate == c.headStarts>0 => c.statusAccepted /\ ~Dirty /\ ~StatusBad
BoundedRead == c.readBytes<=43
ProcessOrder == /\ c.completed<=c.statusStarts+c.headStarts
                /\ (c.pc \in {"frames","locals","release","done"} => c.active="none" /\ c.completed=c.statusStarts+c.headStarts)
Certified == c.pc="done" /\ c.result="commit" => Eligible /\ c.validated /\ c.readCalls=1
OrdinaryFailure == c.pc="done" /\ ~c.denied /\ Fault#8 /\ ~Eligible => c.result="none"
Once == c.refunded<=c.granted /\ c.granted<=1 /\ (c.pc="done" => c.refunded=c.granted)
EndClean == c.pc="done" => ~c.sink /\ ~c.raw /\ ~c.text /\ ~c.frame /\ c.held=0 /\ charged=Base
Denial == c.denied => c.statusStarts=0 /\ c.headStarts=0 /\ c.readCalls=0 /\ ~c.sink /\ c.result="raised"
Progress == <>(c.pc="done")
Success == c.pc="done" /\ c.result="commit"
Rejected == c.pc="done" /\ c.result="none"
BudgetDenied == c.pc="done" /\ c.denied
WaitTimeout == c.pc="timeout" /\ c.active#"none"
TimeoutClean == c.pc="done" /\ c.timedOut /\ c.result="none"
WorkspaceFull == c.sink /\ charged=Capacity
RawBoundary == c.raw /\ c.readBytes=43
CallerCommitOverlap == c.pc="close" /\ c.result="commit" /\ c.held=1 /\ Base>=1
OrdinaryError == c.frame /\ c.held=1
RaisedClean == c.pc="done" /\ c.result="raised" /\ ~c.denied
=============================================================================

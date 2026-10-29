-------------------- MODULE SettingsParserAdmission --------------------
EXTENDS Naturals
CONSTANTS Capacity, Base, ParserCost, Contents, Mode
ASSUME /\ Capacity \in Nat /\ Base \in 0..Capacity /\ ParserCost \in {1,3}
       /\ Contents \in {0,1,3,5} /\ Mode \in 0..9
(* Source spot_config_provenance.py74-213 and252-282; SHA256
   a9662070374bdacfc03a2242bc2c7bde5fda75670948021325fdc544c9312538.
   Parser preflight143-148 precedes ConfigParser149, StringIO152/read_file153.
   parse diagnostics/frame cleanup154-158, ordinary error192-196,
   current locals200-207, parser sections/defaults211-213 then ExitStack.
   Shared callback repository.py960-976 check/add and subtract are atomic
   mutex critical sections. Single synchronous caller plus fixed external
   Base occupancy; no racing actor, so explicit acquisition state unnecessary.
   Request tokens1/source,2/parser,3/normalization,4/JSON have normalized costs
   <<1,ParserCost,1,1>>. No byte formula or parser content bound is proved.
   Contents is a content-presence/count boundary, not bytes compared to cost.
   Parse cost includes diagnostics ownership abstractly; actual formula has
   a separate Lean/native target. Stores can survive GC-disabled parser cycles.
   Modes0 success;1 read OSError;2 decode failure;3 size change;4 partial parse
   error;5 normalization error;6 hash preflight error;7 hash ordinary error;
   8 pathNone;9 stat failure. Blank results1,2,4,8,9, other failures propagate.
   Fixed Base credit belongs to another owner and must not be refunded.
   Stock ConfigParser/StringIO cleanup terminates normally. Ordinary Exception
   reaches finally; completed frames and active locals are separately cleared.
   Diagnostic exception object is dropped on leaving its except handler.
   Excludes arbitrary exception args/foreign aliases, BaseException/OOM,
   parser subclass cleanup failure, object/regex/allocator overhead, RSS,
   actual encoding/cryptographic correctness, source byte sizing, unbounded
   callers, concurrent allocator protocol and whole service. No CV/FIFO/queue.
   Weak fairness plus finite local operations gives completion. *)
Request == <<1,ParserCost,1,1>>
VARIABLES c, charged
vars == <<c,charged>>
Init == /\ charged=Base
        /\ c=[pc |-> "start",stage |-> 1,held |-> <<0,0,0,0>>,leases |-> <<0,0,0,0>>,
               releases |-> <<0,0,0,0>>,source |-> FALSE,created |-> 0,opened |-> 0,reads |-> 0,
               parser |-> FALSE,stream |-> FALSE,stores |-> 0,diagnostic |-> FALSE,
               parserFrame |-> FALSE,normFrame |-> FALSE,normalized |-> FALSE,hashLive |-> FALSE,
               hashDone |-> FALSE,denied |-> 0,outcome |-> "pending",result |-> "pending"]
Start == /\ c.pc="start"
         /\ c'=[c EXCEPT !.pc=IF Mode \in {8,9} THEN "done" ELSE "reserve",
                 !.result=IF Mode \in {8,9} THEN "blank" ELSE "pending"]
         /\ UNCHANGED charged
Reserve ==
 /\ c.pc="reserve"
 /\ IF charged+Request[c.stage]<=Capacity
       THEN /\ charged'=charged+Request[c.stage]
            /\ c'=[c EXCEPT !.held[c.stage]=Request[c.stage],!.leases[c.stage]=1,
                    !.pc=CASE c.stage=1 -> "read" [] c.stage=2 -> "create" [] c.stage=3 -> "normalize" [] OTHER -> "hash"]
       ELSE /\ UNCHANGED charged
            /\ c'=[c EXCEPT !.pc="frames",!.denied=c.stage,!.outcome="error"]
Read ==
 /\ c.pc="read"
 /\ c'=[c EXCEPT !.source=(Contents>0 /\ Mode#1),
          !.pc=IF Mode=1 THEN "locals" ELSE IF Mode=3 THEN "frames" ELSE "decode",
          !.outcome=IF Mode=1 THEN "blank" ELSE IF Mode=3 THEN "error" ELSE "pending"]
 /\ UNCHANGED charged
Decode ==
 /\ c.pc="decode"
 /\ c'=[c EXCEPT !.pc=IF Mode=2 THEN "locals" ELSE "parserPreflight",
          !.outcome=IF Mode=2 THEN "blank" ELSE "pending"]
 /\ UNCHANGED charged
ParserPreflight ==
 /\ c.pc="parserPreflight"
 /\ c'=[c EXCEPT !.pc="reserve",!.stage=2]
 /\ UNCHANGED charged
Create ==
 /\ c.pc="create"
 /\ c'=[c EXCEPT !.parser=TRUE,!.created=@+1,!.pc="open"]
 /\ UNCHANGED charged
Open ==
 /\ c.pc="open"
 /\ c'=[c EXCEPT !.stream=TRUE,!.opened=@+1,!.pc="parse"]
 /\ UNCHANGED charged
Parse ==
 /\ c.pc="parse"
 /\ c'=[c EXCEPT !.reads=@+1,!.stores=Contents,!.diagnostic=(Mode=4),
          !.parserFrame=(Mode=4 /\ Contents>0),!.pc="close"]
 /\ UNCHANGED charged
Close ==
 /\ c.pc="close"
 /\ c'=[c EXCEPT !.stream=FALSE,!.pc=IF Mode=4 THEN "frames" ELSE "reserve",
          !.stage=3,!.outcome=IF Mode=4 THEN "blank" ELSE "pending"]
 /\ UNCHANGED charged
Normalize ==
 /\ c.pc="normalize"
 /\ c'=[c EXCEPT !.normalized=(Contents>0),!.pc=IF Mode=5 THEN "frames" ELSE "preflight",
          !.outcome=IF Mode=5 THEN "error" ELSE "pending"]
 /\ UNCHANGED charged
Preflight ==
 /\ c.pc="preflight"
 /\ c'=[c EXCEPT !.pc=IF Mode=6 THEN "frames" ELSE "reserve",!.stage=4,
          !.normFrame=(Mode=6 /\ Contents>0),!.outcome=IF Mode=6 THEN "error" ELSE "pending"]
 /\ UNCHANGED charged
Hash ==
 /\ c.pc="hash"
 /\ c'=[c EXCEPT !.hashLive=TRUE,!.hashDone=(Mode#7),!.pc="clearHash",
          !.normFrame=(Mode=7 /\ Contents>0),!.outcome=IF Mode=7 THEN "error" ELSE "digest"]
 /\ UNCHANGED charged
ClearHash ==
 /\ c.pc="clearHash"
 /\ c'=[c EXCEPT !.hashLive=FALSE,!.pc="release",!.stage=4]
 /\ UNCHANGED charged
Frames ==
 /\ c.pc="frames"
 /\ c'=[c EXCEPT !.parserFrame=FALSE,!.normFrame=FALSE,!.pc="dropException"]
 /\ UNCHANGED charged
DropException ==
 /\ c.pc="dropException"
 /\ c'=[c EXCEPT !.diagnostic=FALSE,!.pc="locals"]
 /\ UNCHANGED charged
Locals ==
 /\ c.pc="locals"
 /\ c'=[c EXCEPT !.source=FALSE,!.normalized=FALSE,!.pc="clearParser"]
 /\ UNCHANGED charged
ClearParser ==
 /\ c.pc="clearParser"
 /\ c'=[c EXCEPT !.stores=0,!.parser=FALSE,!.pc="release",!.stage=3]
 /\ UNCHANGED charged
Release ==
 /\ c.pc="release"
 /\ charged'=charged-c.held[c.stage]
 /\ c'=[c EXCEPT !.held[c.stage]=0,!.releases[c.stage]=@+c.leases[c.stage],
          !.pc=IF c.stage=4 THEN "frames" ELSE IF c.stage=1 THEN "done" ELSE "release",
          !.stage=IF c.stage \in {2,3} THEN @-1 ELSE @,
          !.result=IF c.stage=1 THEN c.outcome ELSE c.result]
Step == Start \/ Reserve \/ Read \/ Decode \/ ParserPreflight \/ Create \/ Open \/ Parse \/ Close \/ Normalize \/ Preflight \/ Hash \/ ClearHash \/ Frames \/ DropException \/ Locals \/ ClearParser \/ Release
Next == Step \/ (c.pc="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
TypeOK == /\ charged \in Nat /\ c.stage \in 1..4 /\ c.stores \in 0..Contents
          /\ c.created \in 0..1 /\ c.opened \in 0..1 /\ c.reads \in 0..1
          /\ \A i \in 1..4: c.held[i] \in {0,Request[i]}
BudgetBound == charged<=Capacity
Conservation == charged=Base+c.held[1]+c.held[2]+c.held[3]+c.held[4]
ParserAdmitted == (c.created>0 \/ c.opened>0 \/ c.reads>0) => c.leases[2]=1
DeniedNoParser == c.denied=2 => c.created=0 /\ c.opened=0 /\ c.reads=0
LiveOwned == /\ (c.source => c.held[1]>0)
             /\ (c.parser \/ c.stream \/ c.stores>0 \/ c.diagnostic \/ c.parserFrame => c.held[2]>0)
             /\ (c.normalized \/ c.normFrame => c.held[3]>0)
             /\ (c.hashLive => c.held[4]>0)
ReleaseOrder == \A i \in 1..4: c.releases[i]>0 => \A j \in (i+1)..4: c.held[j]=0
ReleaseOnce == /\ \A i \in 1..4: c.releases[i]<=c.leases[i] /\ c.leases[i]<=1
               /\ (c.pc="done" => \A i \in 1..4: c.releases[i]=c.leases[i])
EndClean == c.pc="done" => /\ ~c.source /\ ~c.parser /\ ~c.stream /\ c.stores=0 /\ ~c.diagnostic
                              /\ ~c.parserFrame /\ ~c.normFrame /\ ~c.normalized /\ ~c.hashLive
                              /\ charged=Base /\ \A i \in 1..4: c.held[i]=0
ResultContract == c.pc="done" => /\ c.result=(IF c.denied>0 THEN "error" ELSE IF Mode=0 THEN "digest" ELSE IF Mode \in {1,2,4,8,9} THEN "blank" ELSE "error")
                                  /\ (c.result="digest" => c.hashDone)
Progress == <>(c.pc="done")
Successful == c.pc="done" /\ c.result="digest"
ParserRejected == c.pc="done" /\ c.denied=2
SourceRejected == c.pc="done" /\ c.denied=1
NormRejected == c.pc="done" /\ c.denied=3
HashRejected == c.pc="done" /\ c.denied=4
PartialError == c.diagnostic /\ c.stores>0
ParsedOwned == c.reads=1 /\ c.held[2]=ParserCost /\ c.stream
FourOwned == \A i \in 1..4: c.held[i]>0
ErrorClean == c.pc="done" /\ c.result="error" /\ c.denied=0
BlankClean == c.pc="done" /\ c.result="blank"
=============================================================================

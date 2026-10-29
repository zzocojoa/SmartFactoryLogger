-------------------- MODULE SettingsParserLifetime --------------------
EXTENDS Naturals
CONSTANTS Defaults, Sections, Input, Mode, ParseAt
ASSUME /\ Defaults \in {0,1,3,5} /\ Sections \in {0,1,3,5}
       /\ Input \in BOOLEAN /\ Mode \in 0..10 /\ ParseAt \in 0..2
(* Source: backend/FacilityData/spot_config_provenance.py 74-199,
   especially135-144 StringIO/read_file/parse-error frame cleanup,
   178-199 ordinary-error/local/store cleanup; nested hash238-268.
   SHA256a77e3a7c24fd91c74b21fc0e8f723aecd4d82b852a4ab21c11947e31c3a3ba95.
   One synchronous registered-budget caller. Source/normalization/hash leases
   are ownership tokens, NOT byte budgets. There is no peer, FIFO, mutex race
   or condition-variable wait in this lifetime projection. Actual aggregate
   reservation mutex remains in repository.py960-976 and prior models.
   Modes0 success;1 pathNone;2 stat error;3 source denial;4 read OSError;
   5 all decode attempts fail;6 parser error at0 before contents,1 after
   defaults,2 after sections;7 normalization denial;8 nested preflight error;
   9 nested hash ordinary error;10 source size changed. Empty returns1,2,4,5,6;
   propagated ordinary errors3,7,8,9,10. Parser partial states may own stores
   and finished-frame aliases. GC never runs. A parser object can survive in
   cycles, so setting its local reference None is NOT a content release.
   Public clear removes sections; parser[parser.default_section].clear()
   removes DEFAULT. Both stores are explicitly cleared.
   io.StringIO.close and stock parser cleanup complete normally. Finished
   traceback frame clearing and current-frame cleanup are separate actions.
   Source read/parse allocation sizing, parser/StringIO allocation admission,
   arbitrary exception args/external refs, BaseException/OOM, arbitrary parser
   subclasses, allocator/object overhead, RSS and whole-service correctness
   are excluded. Weak fairness and finite synchronous operations ensure end.
   Normalization/hash payload semantics are abstracted to owned live flags.
   No cryptographic/content compatibility claim; native tests remain needed. *)
VARIABLE c
vars == <<c>>
EmptyModes == {1,2,4,5,6}
Init == c=[pc |-> "start", held |-> <<0,0,0>>, leases |-> <<0,0,0>>,
           releases |-> <<0,0,0>>, raw |-> FALSE, text |-> FALSE,
           parser |-> FALSE, defaults |-> 0, sections |-> 0,
           streamOpen |-> FALSE, streamData |-> FALSE, opened |-> 0, closed |-> 0,
           frameData |-> FALSE, normalized |-> FALSE, hashedData |-> FALSE,
           hashDone |-> FALSE, outcome |-> "pending", result |-> "pending"]
Start ==
 /\ c.pc="start"
 /\ c'=[c EXCEPT !.pc=IF Mode \in {1,2} THEN "done" ELSE IF Mode=3 THEN "frames" ELSE "read",
          !.held[1]=IF Mode \in {1,2,3} THEN 0 ELSE 1,
          !.leases[1]=IF Mode \in {1,2,3} THEN 0 ELSE 1,
          !.outcome=IF Mode \in {1,2} THEN "blank" ELSE IF Mode=3 THEN "error" ELSE "pending",
          !.result=IF Mode \in {1,2} THEN "blank" ELSE "pending"]
Read ==
 /\ c.pc="read"
 /\ c'=[c EXCEPT !.raw=Input /\ Mode#4,
          !.pc=IF Mode=4 THEN "locals" ELSE IF Mode=10 THEN "frames" ELSE "decode",
          !.outcome=IF Mode=4 THEN "blank" ELSE IF Mode=10 THEN "error" ELSE "pending"]
Decode ==
 /\ c.pc="decode"
 /\ c'=[c EXCEPT !.text=Input /\ Mode#5, !.pc=IF Mode=5 THEN "locals" ELSE "create",
          !.outcome=IF Mode=5 THEN "blank" ELSE "pending"]
Create ==
 /\ c.pc="create"
 /\ c'=[c EXCEPT !.parser=TRUE, !.streamOpen=TRUE, !.streamData=Input,
          !.opened=1, !.pc=IF Mode=6 /\ ParseAt=0 THEN "closeStream" ELSE "parseDefaults",
          !.frameData=(Mode=6 /\ ParseAt=0 /\ Input)]
ParseDefaults ==
 /\ c.pc="parseDefaults"
 /\ c'=[c EXCEPT !.defaults=Defaults,
          !.pc=IF Mode=6 /\ ParseAt=1 THEN "closeStream" ELSE "parseSections",
          !.frameData=(Mode=6 /\ ParseAt=1 /\ Input)]
ParseSections ==
 /\ c.pc="parseSections"
 /\ c'=[c EXCEPT !.sections=Sections, !.pc="closeStream", !.frameData=(Mode=6 /\ Input)]
CloseStream ==
 /\ c.pc="closeStream"
 /\ c'=[c EXCEPT !.streamOpen=FALSE, !.streamData=FALSE, !.closed=@+1,
          !.pc=IF Mode=6 THEN "frames" ELSE "normalizationAdmission",
          !.outcome=IF Mode=6 THEN "blank" ELSE "pending"]
NormalizationAdmission ==
 /\ c.pc="normalizationAdmission"
 /\ c'=[c EXCEPT !.pc=IF Mode=7 THEN "frames" ELSE "normalize",
          !.held[2]=IF Mode=7 THEN 0 ELSE 1, !.leases[2]=IF Mode=7 THEN 0 ELSE 1,
          !.outcome=IF Mode=7 THEN "error" ELSE "pending"]
Normalize ==
 /\ c.pc="normalize"
 /\ c'=[c EXCEPT !.normalized=(Sections>0), !.pc="preflight"]
Preflight ==
 /\ c.pc="preflight"
 /\ c'=[c EXCEPT !.pc=IF Mode=8 THEN "frames" ELSE "hash",
          !.frameData=(Mode=8 /\ Input), !.outcome=IF Mode=8 THEN "error" ELSE "pending",
          !.held[3]=IF Mode=8 THEN 0 ELSE 1, !.leases[3]=IF Mode=8 THEN 0 ELSE 1]
Hash ==
 /\ c.pc="hash"
 /\ c'=[c EXCEPT !.hashedData=TRUE, !.hashDone=(Mode#9), !.pc="hashClear",
          !.frameData=(Mode=9 /\ Input), !.outcome=IF Mode=9 THEN "error" ELSE "digest"]
HashClear ==
 /\ c.pc="hashClear"
 /\ c'=[c EXCEPT !.hashedData=FALSE, !.pc="hashRelease"]
HashRelease ==
 /\ c.pc="hashRelease"
 /\ c'=[c EXCEPT !.held[3]=0, !.releases[3]=@+1,
          !.pc=IF Mode=9 THEN "frames" ELSE "locals"]
Frames ==
 /\ c.pc="frames"
 /\ c'=[c EXCEPT !.frameData=FALSE, !.pc="locals"]
Locals ==
 /\ c.pc="locals"
 /\ c'=[c EXCEPT !.raw=FALSE, !.text=FALSE, !.normalized=FALSE, !.pc="clearSections"]
ClearSections ==
 /\ c.pc="clearSections"
 /\ c'=[c EXCEPT !.sections=0, !.pc="clearDefaults"]
ClearDefaults ==
 /\ c.pc="clearDefaults"
 /\ c'=[c EXCEPT !.defaults=0, !.pc="dropParser"]
DropParser ==
 /\ c.pc="dropParser"
 /\ c'=[c EXCEPT !.parser=FALSE, !.pc="normalizationRelease"]
NormalizationRelease ==
 /\ c.pc="normalizationRelease"
 /\ c'=[c EXCEPT !.held[2]=0, !.releases[2]=@+c.leases[2], !.pc="sourceRelease"]
SourceRelease ==
 /\ c.pc="sourceRelease"
 /\ c'=[c EXCEPT !.held[1]=0, !.releases[1]=@+c.leases[1], !.pc="done", !.result=c.outcome]
Step == Start \/ Read \/ Decode \/ Create \/ ParseDefaults \/ ParseSections \/ CloseStream \/ NormalizationAdmission \/ Normalize \/ Preflight \/ Hash \/ HashClear \/ HashRelease \/ Frames \/ Locals \/ ClearSections \/ ClearDefaults \/ DropParser \/ NormalizationRelease \/ SourceRelease
Next == Step \/ (c.pc="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
TypeOK == /\ c.defaults \in 0..Defaults /\ c.sections \in 0..Sections
          /\ c.opened \in 0..1 /\ c.closed \in 0..1
          /\ \A i \in 1..3: c.held[i] \in 0..1
LeaseOwnership == /\ (c.raw \/ c.text \/ c.streamData \/ c.defaults>0 \/ c.sections>0 \/ c.frameData => c.held[1]=1)
                  /\ (c.normalized => c.held[2]=1) /\ (c.hashedData => c.held[3]=1)
DefaultClean == c.releases[1]>0 => c.defaults=0
SectionClean == c.releases[1]>0 => c.sections=0
StreamClosed == c.releases[1]>0 => ~c.streamOpen /\ ~c.streamData /\ c.closed=c.opened
FramesClean == c.releases[1]>0 => ~c.frameData
ReleaseOrder == /\ (c.releases[2]>0 => ~c.normalized /\ c.held[3]=0)
                /\ (c.releases[1]>0 => c.held[2]=0 /\ c.held[3]=0)
ReleaseOnce == /\ \A i \in 1..3: c.releases[i]<=c.leases[i] /\ c.leases[i]<=1
               /\ (c.pc="done" => \A i \in 1..3: c.releases[i]=c.leases[i])
EndClean == c.pc="done" => /\ ~c.raw /\ ~c.text /\ ~c.parser /\ ~c.normalized /\ ~c.hashedData
                              /\ c.defaults=0 /\ c.sections=0 /\ ~c.streamData /\ ~c.streamOpen /\ ~c.frameData
                              /\ \A i \in 1..3: c.held[i]=0
ResultContract == c.pc="done" => /\ c.result=(IF Mode=0 THEN "digest" ELSE IF Mode \in EmptyModes THEN "blank" ELSE "error")
                                  /\ (c.result="digest" => c.hashDone)
Progress == <>(c.pc="done")
Successful == c.pc="done" /\ c.result="digest"
BlankEarly == c.pc="done" /\ c.result="blank" /\ c.opened=0
PartialParser == c.pc="closeStream" /\ c.frameData /\ c.defaults>0 /\ c.sections>0
DefaultsOnly == c.defaults>0 /\ c.sections=0 /\ c.opened=1
StreamOwned == c.streamOpen /\ c.streamData
ParsedStreamClosed == c.pc="normalizationAdmission" /\ c.closed=1 /\ c.defaults>0
BlankParse == c.pc="done" /\ Mode=6 /\ c.result="blank"
Propagated == c.pc="done" /\ c.result="error"
DownstreamFrame == c.frameData /\ Mode \in {8,9}
DescendantsOwned == c.held = <<1,1,1>>
=============================================================================

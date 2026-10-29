---------------- MODULE SettingsNormalizationWorkspace ----------------
EXTENDS Naturals, FiniteSets
CONSTANTS Capacity, Base, Peer, Keys, Values, Repeats, Json, Mode
ASSUME /\ Capacity \in Nat /\ Base \in 0..Capacity /\ Peer \in Nat
       /\ Keys \in {0,1,3,5} /\ Values \in 0..5 /\ Repeats \in 1..3
       /\ Json \in 1..3 /\ Mode \in 0..5
(* Sources: spot_config_provenance.py 74-187 (source, parse, cached
   normalization, finished traceback frames then local cleanup), 227-258
   (nested JSON); repository.py 592,959-976 (shared runtime mutex).
   Source file SHA256 80c337d42d401689234731dd9c0b8ae7e2c7173a64853adb5d5296e92996846b.
   One registered synchronous caller and one finite peer. Keys denote the
   union of unique section/key input strings; Values unique value strings.
   Repeats simulates inherited DEFAULT appearances. Equal strings share
   normalized contents; aliases are not independent copies. Worst-case key
   contents: two folds 24 units and transient strip 4; values 4 each.
   M=Keys+Values <= actual decoded length is assumed; source content <=5M;
   normalization credit=28M. Arithmetic/library bounds have a separate Lean
   target; small normalized inputs do not prove ConfigParser or Unicode.
   Source read/parse already succeeds in this target (earlier source model
   covers their failures). Mode1 normalization,2 nested preflight,3 hash,
   4 render,5 encode ordinary Exception. Mode0 success. Finished downstream
   frames can retain normalized aliases until clear_frames. Active caller
   locals are separately cleared before ExitStack releases N then S.
   Hash content is cleared before its own credit is returned, even on error.
   Each lock holder terminates, weak fairness for finite actors. No CV/FIFO.
   Excludes parser retained fields/StringIO/temporaries, containers/scalars,
   allocator/RSS/GC, arbitrary exception args or external retaining callers,
   BaseException/OOM, same-size file mutation, hash correctness and complete
   metadata publication. Immutable input strings are not changed. *)
M == Keys+Values
Request == [i \in 1..3 |-> CASE i=1 -> 5*(M+1) [] i=2 -> 28*M [] OTHER -> 2*Json]
VARIABLES c, peer, charged, lock
vars == <<c,peer,charged,lock>>
Init ==
 /\ c=[pc |-> "acquire", stage |-> 1, dropping |-> FALSE,
        held |-> [i \in 1..3 |-> 0], leases |-> [i \in 1..3 |-> 0],
        releases |-> [i \in 1..3 |-> 0], source |-> 0, normBytes |-> 0,
        temp |-> 0, text |-> 0, bytes |-> 0, keys |-> {}, values |-> {},
        ki |-> 0, vi |-> 0, caches |-> FALSE, locals |-> FALSE,
        traceAlias |-> FALSE, error |-> FALSE, denied |-> 0,
        hashDone |-> FALSE, success |-> FALSE]
 /\ peer=[pc |-> "acquire",held |-> 0]
 /\ charged=Base /\ lock=0
Acquire ==
 /\ c.pc="acquire" /\ lock=0 /\ lock'=1
 /\ c'=[c EXCEPT !.pc="critical"] /\ UNCHANGED <<peer,charged>>
Reserve ==
 /\ c.pc="critical" /\ ~c.dropping /\ lock=1 /\ lock'=0
 /\ IF charged+Request[c.stage]<=Capacity
       THEN /\ charged'=charged+Request[c.stage]
            /\ c'=[c EXCEPT !.held[c.stage]=Request[c.stage], !.leases[c.stage]=1,
                    !.pc=CASE c.stage=1 -> "source" [] c.stage=2 -> "key" [] OTHER -> "render"]
       ELSE /\ charged'=charged
            /\ c'=[c EXCEPT !.pc="frames", !.error=TRUE, !.denied=c.stage,
                    !.traceAlias=(c.stage=3)]
 /\ UNCHANGED peer
Source ==
 /\ c.pc="source"
 /\ c'=[c EXCEPT !.source=5*M, !.pc="acquire", !.stage=2]
 /\ UNCHANGED <<peer,charged,lock>>
Key ==
 /\ c.pc="key"
 /\ IF c.ki<Keys*Repeats
       THEN LET k == (c.ki % Keys)+1 IN
            /\ c'=[c EXCEPT !.ki=@+1, !.keys=@ \cup {k},
                    !.normBytes=@+IF k \notin c.keys THEN 24 ELSE 0,
                    !.temp=IF k \notin c.keys THEN 4 ELSE 0,
                    !.caches=TRUE, !.locals=TRUE, !.pc="strip"]
       ELSE /\ c'=[c EXCEPT !.pc="value"]
 /\ UNCHANGED <<peer,charged,lock>>
Strip ==
 /\ c.pc="strip"
 /\ c'=[c EXCEPT !.temp=0, !.pc=IF Mode=1 THEN "frames" ELSE "key",
          !.error=(Mode=1)]
 /\ UNCHANGED <<peer,charged,lock>>
Value ==
 /\ c.pc="value"
 /\ IF c.vi<Values*Repeats
       THEN LET v == (c.vi % Values)+1 IN
            /\ c'=[c EXCEPT !.vi=@+1, !.values=@ \cup {v},
                    !.normBytes=@+IF v \notin c.values THEN 4 ELSE 0,
                    !.caches=TRUE, !.locals=TRUE]
       ELSE /\ c'=[c EXCEPT !.pc="preflight"]
 /\ UNCHANGED <<peer,charged,lock>>
Preflight ==
 /\ c.pc="preflight"
 /\ c'=[c EXCEPT !.pc=IF Mode=2 THEN "frames" ELSE "acquire", !.stage=3,
          !.error=(Mode=2), !.traceAlias=(Mode=2)]
 /\ UNCHANGED <<peer,charged,lock>>
Render ==
 /\ c.pc="render"
 /\ c'=[c EXCEPT !.text=IF Mode=4 THEN 0 ELSE Json,
          !.pc=IF Mode=4 THEN "clearHash" ELSE "encode",
          !.error=(Mode=4), !.traceAlias=(Mode=4)]
 /\ UNCHANGED <<peer,charged,lock>>
Encode ==
 /\ c.pc="encode"
 /\ c'=[c EXCEPT !.bytes=IF Mode=5 THEN 0 ELSE Json,
          !.pc=IF Mode=5 THEN "clearHash" ELSE "hash",
          !.error=(Mode=5), !.traceAlias=(Mode=5)]
 /\ UNCHANGED <<peer,charged,lock>>
Hash ==
 /\ c.pc="hash"
 /\ c'=[c EXCEPT !.pc="clearHash", !.hashDone=(Mode#3),
          !.error=(Mode=3), !.traceAlias=(Mode=3)]
 /\ UNCHANGED <<peer,charged,lock>>
ClearHash ==
 /\ c.pc="clearHash"
 /\ c'=[c EXCEPT !.text=0, !.bytes=0, !.pc="acquire", !.stage=3, !.dropping=TRUE]
 /\ UNCHANGED <<peer,charged,lock>>
Frames ==
 /\ c.pc="frames"
 /\ c'=[c EXCEPT !.traceAlias=FALSE, !.pc="clearLocals"]
 /\ UNCHANGED <<peer,charged,lock>>
ClearLocals ==
 /\ c.pc="clearLocals"
 /\ c'=[c EXCEPT !.source=0, !.caches=FALSE, !.locals=FALSE, !.temp=0,
          !.pc="acquire", !.stage=2, !.dropping=TRUE]
 /\ UNCHANGED <<peer,charged,lock>>
Release ==
 /\ c.pc="critical" /\ c.dropping /\ lock=1 /\ lock'=0
 /\ charged'=charged-c.held[c.stage]
 /\ c'=[c EXCEPT !.held[c.stage]=0,
          !.releases[c.stage]=@+c.leases[c.stage],
          !.pc=CASE c.stage=3 -> "frames" [] c.stage=2 -> "acquire" [] OTHER -> "done",
          !.stage=IF c.stage=2 THEN 1 ELSE c.stage,
          !.success=IF c.stage=1 THEN c.hashDone /\ ~c.error ELSE c.success]
 /\ UNCHANGED peer
PeerAcquire ==
 /\ peer.pc="acquire" /\ lock=0 /\ lock'=2
 /\ peer'=[peer EXCEPT !.pc="critical"] /\ UNCHANGED <<c,charged>>
PeerReserve ==
 /\ peer.pc="critical" /\ lock=2 /\ lock'=0
 /\ IF charged+Peer<=Capacity
       THEN /\ charged'=charged+Peer /\ peer'=[pc |-> "done",held |-> Peer]
       ELSE /\ charged'=charged /\ peer'=[pc |-> "done",held |-> 0]
 /\ UNCHANGED c
Caller == Acquire \/ Reserve \/ Source \/ Key \/ Strip \/ Value \/ Preflight \/ Render \/ Encode \/ Hash \/ ClearHash \/ Frames \/ ClearLocals \/ Release
PeerStep == PeerAcquire \/ PeerReserve
Next == Caller \/ PeerStep \/ (c.pc="done" /\ peer.pc="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Caller) /\ WF_vars(PeerStep)
NormLive == IF c.caches \/ c.locals \/ c.traceAlias THEN c.normBytes ELSE 0
TypeOK == /\ lock \in 0..2 /\ charged \in Nat /\ c.stage \in 1..3
          /\ c.keys \subseteq 1..Keys /\ c.values \subseteq 1..Values
          /\ c.ki \in 0..(Keys*Repeats) /\ c.vi \in 0..(Values*Repeats)
          /\ \A i \in 1..3: c.held[i] \in {0,Request[i]}
BudgetBound == charged<=Capacity
Conservation == charged=Base+peer.held+c.held[1]+c.held[2]+c.held[3]
LiveOwned == /\ c.source<=c.held[1] /\ NormLive+c.temp<=c.held[2]
             /\ c.text+c.bytes<=c.held[3]
Admitted == (c.normBytes>0 => c.leases[2]=1) /\ (c.text+c.bytes>0 => c.leases[3]=1)
CacheUnique == c.normBytes=24*Cardinality(c.keys)+4*Cardinality(c.values)
ReleaseOnce == /\ \A i \in 1..3: c.releases[i]<=c.leases[i] /\ c.leases[i]<=1
               /\ (c.pc="done" => \A i \in 1..3: c.releases[i]=c.leases[i])
CleanDone == c.pc="done" => c.source=0 /\ NormLive=0 /\ c.temp=0 /\ c.text=0 /\ c.bytes=0 /\ (\A i \in 1..3: c.held[i]=0)
CleanupOrder == c.releases[2]>0 => ~c.caches /\ ~c.locals /\ ~c.traceAlias /\ c.held[3]=0
SuccessSafe == c.success => c.hashDone /\ ~c.error /\ c.denied=0
Progress == <>(c.pc="done" /\ peer.pc="done")
Successful == c.success
SourceDenied == c.pc="done" /\ c.denied=1
NormDenied == c.pc="done" /\ c.denied=2
HashDenied == c.pc="done" /\ c.denied=3
RepeatedShared == c.ki=Keys*Repeats /\ Repeats>1 /\ Keys>0 /\ c.normBytes=24*Keys
TraceRetained == c.traceAlias /\ c.normBytes>0
FaultClean == c.pc="done" /\ c.error /\ c.denied=0
TripleOwned == c.held[1]>0 /\ c.held[2]>0 /\ c.held[3]>0
PeerOverlap == c.normBytes>0 /\ peer.held>0
PeakKey == c.temp=4 /\ c.normBytes=24*Keys /\ Keys>0
=============================================================================

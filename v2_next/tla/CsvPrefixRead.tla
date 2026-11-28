---- MODULE CsvPrefixRead ----
(* Candidate repository.py SHA6f124be3c03e3c3d225841c958da2741fc2a80bf8fe85653df942068388bb57d;
 spot_observation_fact.py SHA167888890f72337e77e933d6a0503775b45a2959f6c74b524dbe7a2d6de09c01;
 persistence_payload.py SHA39be7ae8c1133f094ffff25478c6f96a4b8fa15eef9b1aa3fb3be033646dd3f4.
 Repository whole baseline+all subsequent exact diffs and this helper1421ff
 were read; observation fact whole2589 lines read this phase, including
 normalized/missed output rereads; payload whole read reused at same hash.
 Source helper1421ff: update/runtime guard, ExitStack preflight4099 before
 stat/open, prefix profile1/2 records+window, optional Unicode65536, existing
 parser workspace, borrowed prefix view, field-limit guard, scalar tuple,
 catch frame cleanup/except exit, row/C-reader/line detach, text/transport/
 view/raw close, marker+all-handles/ExitStack handoff or refund; path stamp
 after confirmed close. Profile/view/workspace code is in observation fact
 1436ff/1513ff/1364ff; field guard in persistence_payload.py16ff.
 Literal properties were frozen AFTER candidate production implementation;
 the earlier native failure and pre-existing plan supplied the contract.

 One/two calls under update RLock, runtime ledger lock, finite external field
 lock user which may also reserve runtime credit but NEVER takes update lock.
 Peer releases field lock after finite work; OS I/O/cleanup calls return.
 No CV/automatic retry/queue. Source global field guard is abstracted as an
 acquire/restore pair; callers restore it before cleanup/close. The peer's
 charge remains externally owned at scope end. No unfair busy retry loop.
 All ordinary callback/map/ExitStack operations unwind normally; arbitrary
 OOM/interruption, callback failure, forever-held global lock, blocking OS I/O,
 foreign traceback aliases and whole filesystem/RSS correctness excluded.

 Pre/Uni/Parser are separate leases; parser arithmetic is the existing source
 contract, not proved here. Stack refund is an atomic ledger abstraction only
 after EVERY resource/root is gone; successful component refunds can commute
 with finite peer admission because no resource uses the leases afterward.
 Prefix boundary/CSV grammar and byte/Unicode bounds are assumptions supplied
 by source preflight+guards and root's native stdlib vectors, not a grammar
 proof. Profile offset <= prefix+one window; consuming offset <= prefix.
 Depth1/2/3 captures constructor prefixes view/transport/text; before-close
 leaves the still-owned chain (partially closed children conservatively
 retained); after-close wrappers are closed and raw is closed explicitly.
 A silent closed=False return is treated like before-close uncertainty.
 Original error roots last until except exit; parser/row roots until finally;
 canonical escape is derived from remaining roots and refunded resources.
 Exhaustiveness of modeled helper-owned large aliases is an assumption.
*)
EXTENDS Naturals
CONSTANTS Callers, Capacity, Base, Peer, Pre, Uni, Parser, Unicode, Records,
          Wanted, HeaderBlank, FirstBlank, Match, Prefix, History, Window,
          FailAt, Mode, Depth, CloseTarget, SamePath, Ordered
VARIABLES c, charged, updateLock, runtimeLock, fieldLock, peerPC, peerHeld,
          failures, mapped, stacks, cleanPermit
Ids == 1..Callers
Paths == 1..Callers
Kinds == {"raw","view","transport","text"}
PathOf(i) == IF SamePath THEN 1 ELSE i
Fault(i) == IF i=FailAt THEN Mode ELSE "ok"
BodyFault(i) == IF Fault(i)="constructBefore" THEN "construct" ELSE IF Fault(i)="parseBefore" THEN "parse" ELSE Fault(i)
CloseFault(i) == IF Fault(i) \in {"constructBefore","parseBefore"} THEN "closeBefore" ELSE Fault(i)
Min(a,b) == IF a<b THEN a ELSE b
Held(i) == c[i].pre+c[i].uni+c[i].parser
RECURSIVE Total(_)
Total(n) == IF n=0 THEN 0 ELSE Held(n)+Total(n-1)
Terminal(i) == c[i].pc \in {"done","retained"}
Content(i) == c[i].windowRoot \/ c[i].unicodeRoot \/ c[i].rowRoot \/ c[i].parserRoot \/ c[i].linesRoot \/ c[i].framesRoot \/ c[i].errorRoot
Clean(i) == ~Content(i) /\ ~c[i].exceptActive /\ ~c[i].fieldOwned
ExpectedVerdict == IF Records=0 \/ HeaderBlank \/ ~Match THEN "mismatch" ELSE "match"
AllReturned == \A i \in Ids: Terminal(i)
vars == <<c,charged,updateLock,runtimeLock,fieldLock,peerPC,peerHeld,failures,mapped,stacks,cleanPermit>>
maps == <<failures,mapped,stacks,cleanPermit>>
TypeOK == /\ Callers \in {1,2} /\ DOMAIN c=Ids /\ DOMAIN failures=Paths
 /\ charged \in Nat /\ updateLock \in 0..Callers /\ runtimeLock \in 0..(Callers+1) /\ fieldLock \in 0..(Callers+1)
 /\ peerHeld \in {0,Peer} /\ peerPC \in {"new","runtime","reserve","release","done"}
 /\ \A i \in Ids: c[i].resources \subseteq Kinds /\ c[i].pre \in {0,Pre}
          /\ c[i].uni \in {0,Uni} /\ c[i].parser \in {0,Parser}
          /\ c[i].result \in {"none","match","mismatch","error","blocked","denied"}
 /\ \A p \in Paths: failures[p] \in 0..Callers /\ stacks[p] \in 0..Callers /\ mapped[p] \subseteq Kinds
BudgetSafe == charged<=Capacity /\ charged=Base+peerHeld+Total(Callers)
ReadOwned == \A i \in Ids:
 /\ ((c[i].resources#{} \/ c[i].windowRoot) => c[i].pre=Pre /\ c[i].owner \in {"local","map"})
 /\ (c[i].unicodeRoot => c[i].uni=Uni)
 /\ ((c[i].rowRoot \/ c[i].parserRoot \/ c[i].linesRoot \/ c[i].resources \cap {"text","transport"}#{}) => c[i].parser=Parser)
PrefixBound == \A i \in Ids: c[i].profileRead<=Prefix+Window /\ c[i].parsedRead<=Prefix
                         /\ c[i].recordsRead<=Wanted
CleanupBeforeRefund == \A i \in Ids: c[i].pc \in {"refund","refundLocked","path","return"}
                         => Clean(i) /\ c[i].resources={}
RetainedOwned == \A i \in Ids: c[i].pc="retained" => c[i].resources#{} /\ Held(i)>0
        /\ c[i].owner="map" /\ failures[PathOf(i)]=i /\ mapped[PathOf(i)]=c[i].resources
        /\ stacks[PathOf(i)]=i /\ ~c[i].refunded /\ Clean(i)
MarkerTruthful == \A i \in Ids: Terminal(i) /\ c[i].uncertain => failures[PathOf(i)]=i /\ ~cleanPermit
RetrySafe == \A i \in Ids: c[i].seen#0 => c[i].profileRead=0 /\ c[i].parsedRead=0 /\ Held(i)=0
BorrowedRaw == \A i \in Ids: c[i].rawEver /\ "raw" \notin c[i].resources => c[i].rawCloseTried
CloseOrder == \A i \in Ids: c[i].stoppedAtWrapper => ~c[i].rawCloseTried
FieldRestored == \A i \in Ids: Terminal(i) => ~c[i].fieldOwned /\ c[i].fieldRestored
ScalarTruthful == \A i \in Ids: Terminal(i) /\ c[i].result \in {"match","mismatch"} =>
          ~c[i].error /\ ~c[i].uncertain /\ c[i].openedOK /\ c[i].finalOK /\ c[i].pathOK
          /\ c[i].result=ExpectedVerdict /\ c[i].resources={} /\ Held(i)=0
          /\ c[i].hasRow=(Records>=2 /\ Wanted=2 /\ ~FirstBlank)
NoEscape == \A i \in Ids: Terminal(i) => ~c[i].escaped
TerminalClean == \A i \in Ids: c[i].pc="done" => Clean(i) /\ c[i].resources={} /\ Held(i)=0
Progress == <>(AllReturned /\ peerPC="done")

Init ==
 /\ c=[i \in Ids |-> [pc |-> "new", task |-> "pre", pre |-> 0, uni |-> 0, parser |-> 0,
  resources |-> {}, owner |-> "free", seen |-> 0, result |-> "none", error |-> FALSE,
  uncertain |-> FALSE, denied |-> FALSE, refunded |-> FALSE, escaped |-> FALSE,
  windowRoot |-> FALSE, unicodeRoot |-> FALSE, rowRoot |-> FALSE, parserRoot |-> FALSE,
  linesRoot |-> FALSE, framesRoot |-> FALSE, errorRoot |-> FALSE, exceptActive |-> FALSE,
  fieldOwned |-> FALSE, fieldRestored |-> TRUE, openedOK |-> FALSE, finalOK |-> FALSE,
  pathOK |-> FALSE, rawEver |-> FALSE, rawCloseTried |-> FALSE, stoppedAtWrapper |-> FALSE,
  profileRead |-> 0, parsedRead |-> 0, recordsRead |-> 0, hasRow |-> FALSE]]
 /\ charged=Base /\ updateLock=0 /\ runtimeLock=0 /\ fieldLock=0 /\ peerPC="new" /\ peerHeld=0
 /\ failures=[p \in Paths |-> 0] /\ stacks=failures /\ mapped=[p \in Paths |-> {}] /\ cleanPermit=TRUE
TakeUpdate(i) == /\ c[i].pc="new" /\ updateLock=0
 /\ (IF ~Ordered \/ i=1 THEN TRUE ELSE Terminal(i-1))
 /\ updateLock'=i /\ c'=[c EXCEPT ![i].pc="guard"]
 /\ UNCHANGED <<charged,runtimeLock,fieldLock,peerPC,peerHeld,maps>>
TakeRuntime(i) == /\ c[i].pc \in {"guard","pre","uni","parser","decide","refund"} /\ runtimeLock=0
 /\ runtimeLock'=i /\ c'=[c EXCEPT ![i].task=c[i].pc, ![i].pc="locked"]
 /\ UNCHANGED <<charged,updateLock,fieldLock,peerPC,peerHeld,maps>>
Guard(i) == /\ c[i].pc="locked" /\ c[i].task="guard" /\ runtimeLock=i
 /\ c'=[c EXCEPT ![i].seen=failures[PathOf(i)], ![i].pc=IF failures[PathOf(i)]#0 THEN "blocked" ELSE "pre",
                ![i].result=IF failures[PathOf(i)]#0 THEN "blocked" ELSE @]
 /\ runtimeLock'=0 /\ UNCHANGED <<charged,updateLock,fieldLock,peerPC,peerHeld,maps>>
Reserve(i,kind,amount,next) == /\ c[i].pc="locked" /\ c[i].task=kind /\ runtimeLock=i
 /\ (IF charged+amount<=Capacity
 THEN /\ charged'=charged+amount
      /\ c'=[c EXCEPT ![i].pre=@+(IF kind="pre" THEN amount ELSE 0),
             ![i].uni=@+(IF kind="uni" THEN amount ELSE 0), ![i].parser=@+(IF kind="parser" THEN amount ELSE 0),
             ![i].owner="local", ![i].pc=next]
 ELSE /\ charged'=charged /\ c'=[c EXCEPT ![i].pc="catchBody", ![i].error=TRUE, ![i].denied=TRUE, ![i].result="denied"])
 /\ runtimeLock'=0 /\ UNCHANGED <<updateLock,fieldLock,peerPC,peerHeld,maps>>
Open(i) == /\ c[i].pc="open"
 /\ c'=[c EXCEPT ![i].resources=IF Fault(i)="open" THEN {} ELSE {"raw"},
       ![i].rawEver=(Fault(i)#"open"), ![i].error=(Fault(i)="open"),
       ![i].pc=IF Fault(i)="open" THEN "catchBody" ELSE "opened"]
 /\ UNCHANGED <<charged,updateLock,runtimeLock,fieldLock,peerPC,peerHeld,maps>>
Opened(i) == /\ c[i].pc="opened"
 /\ c'=[c EXCEPT ![i].openedOK=(Fault(i)#"opened"), ![i].error=(Fault(i)="opened"),
                 ![i].pc=IF Fault(i)="opened" THEN "catchBody" ELSE "profile"]
 /\ UNCHANGED <<charged,updateLock,runtimeLock,fieldLock,peerPC,peerHeld,maps>>
Profile(i) == /\ c[i].pc="profile"
 /\ c'=[c EXCEPT ![i].profileRead=Min(History,Prefix+Window), ![i].windowRoot=TRUE, ![i].framesRoot=TRUE,
       ![i].error=(Fault(i)="profile"), ![i].pc="profileDone"]
 /\ UNCHANGED <<charged,updateLock,runtimeLock,fieldLock,peerPC,peerHeld,maps>>
ProfileDone(i) == /\ c[i].pc="profileDone"
 /\ c'=[c EXCEPT ![i].windowRoot=FALSE, ![i].framesRoot=c[i].error,
       ![i].resources=IF c[i].error THEN @ ELSE @ \cup {"view"},
       ![i].pc=IF c[i].error THEN "catchBody" ELSE IF Unicode THEN "uni" ELSE "parser"]
 /\ UNCHANGED <<charged,updateLock,runtimeLock,fieldLock,peerPC,peerHeld,maps>>
UnicodeProfile(i) == /\ c[i].pc="unicode"
 /\ c'=[c EXCEPT ![i].unicodeRoot=TRUE, ![i].framesRoot=TRUE, ![i].error=(Fault(i)="unicode"), ![i].pc="unicodeDone"]
 /\ UNCHANGED <<charged,updateLock,runtimeLock,fieldLock,peerPC,peerHeld,maps>>
UnicodeDone(i) == /\ c[i].pc="unicodeDone"
 /\ c'=[c EXCEPT ![i].unicodeRoot=FALSE, ![i].framesRoot=c[i].error, ![i].pc=IF c[i].error THEN "catchBody" ELSE "parser"]
 /\ UNCHANGED <<charged,updateLock,runtimeLock,fieldLock,peerPC,peerHeld,maps>>
Build(i) == /\ c[i].pc="build"
 /\ c'=[c EXCEPT ![i].resources=@ \cup (IF Depth>=2 THEN {"transport"} ELSE {}) \cup (IF Depth>=3 THEN {"text"} ELSE {}),
       ![i].parserRoot=TRUE, ![i].linesRoot=TRUE, ![i].error=(BodyFault(i)="construct"),
       ![i].pc=IF BodyFault(i)="construct" THEN "catchBody" ELSE "field"]
 /\ UNCHANGED <<charged,updateLock,runtimeLock,fieldLock,peerPC,peerHeld,maps>>
TakeField(i) == /\ c[i].pc="field" /\ fieldLock=0 /\ fieldLock'=i
 /\ c'=[c EXCEPT ![i].fieldOwned=TRUE, ![i].fieldRestored=FALSE, ![i].pc="parse"]
 /\ UNCHANGED <<charged,updateLock,runtimeLock,peerPC,peerHeld,maps>>
ParseRows(i) == /\ c[i].pc="parse"
 /\ c'=[c EXCEPT ![i].recordsRead=Min(Records,Wanted), ![i].parsedRead=Prefix,
       ![i].rowRoot=(Records>0 \/ BodyFault(i)="parse"), ![i].framesRoot=TRUE,
       ![i].hasRow=(Records>=2 /\ Wanted=2 /\ ~FirstBlank), ![i].error=(BodyFault(i)="parse"), ![i].pc="restore"]
 /\ UNCHANGED <<charged,updateLock,runtimeLock,fieldLock,peerPC,peerHeld,maps>>
RestoreField(i) == /\ c[i].pc="restore" /\ fieldLock=i /\ fieldLock'=0
 /\ c'=[c EXCEPT ![i].fieldOwned=FALSE, ![i].fieldRestored=TRUE, ![i].pc=IF c[i].error THEN "catchBody" ELSE "fstat"]
 /\ UNCHANGED <<charged,updateLock,runtimeLock,peerPC,peerHeld,maps>>
FinalStat(i) == /\ c[i].pc="fstat"
 /\ c'=[c EXCEPT ![i].finalOK=(Fault(i)#"stamp"), ![i].error=(Fault(i)="stamp"),
       ![i].pc=IF Fault(i)="stamp" THEN "catchBody" ELSE "clear", ![i].result=IF Fault(i)="stamp" THEN "error" ELSE ExpectedVerdict]
 /\ UNCHANGED <<charged,updateLock,runtimeLock,fieldLock,peerPC,peerHeld,maps>>
CatchBody(i) == /\ c[i].pc="catchBody"
 /\ c'=[c EXCEPT ![i].exceptActive=TRUE, ![i].errorRoot=Content(i), ![i].framesRoot=FALSE,
       ![i].windowRoot=FALSE, ![i].unicodeRoot=FALSE, ![i].result=IF c[i].denied THEN "denied" ELSE "error", ![i].pc="exitBody"]
 /\ UNCHANGED <<charged,updateLock,runtimeLock,fieldLock,peerPC,peerHeld,maps>>
ExitBody(i) == /\ c[i].pc="exitBody"
 /\ c'=[c EXCEPT ![i].exceptActive=FALSE, ![i].errorRoot=FALSE, ![i].pc="clear"]
 /\ UNCHANGED <<charged,updateLock,runtimeLock,fieldLock,peerPC,peerHeld,maps>>
Clear(i) == /\ c[i].pc="clear"
 /\ c'=[c EXCEPT ![i].windowRoot=FALSE, ![i].unicodeRoot=FALSE, ![i].rowRoot=FALSE,
       ![i].parserRoot=FALSE, ![i].linesRoot=FALSE, ![i].framesRoot=FALSE, ![i].pc="closeTop"]
 /\ UNCHANGED <<charged,updateLock,runtimeLock,fieldLock,peerPC,peerHeld,maps>>
CloseTop(i) == /\ c[i].pc="closeTop"
 /\ LET bad == CloseFault(i) \in {"closeBefore","closeAfter","silentOpen"} /\ CloseTarget="top" /\ c[i].resources \ {"raw"}#{}
        stuck == bad /\ CloseFault(i)#"closeAfter"
    IN c'=[c EXCEPT ![i].resources=IF stuck THEN @ ELSE @ \cap {"raw"},
       ![i].stoppedAtWrapper=stuck, ![i].uncertain=@ \/ bad, ![i].error=@ \/ bad,
       ![i].pc=IF bad THEN "catchCloseTop" ELSE "closeRaw"]
 /\ UNCHANGED <<charged,updateLock,runtimeLock,fieldLock,peerPC,peerHeld,maps>>
CloseRaw(i) == /\ c[i].pc="closeRaw"
 /\ LET bad == "raw" \in c[i].resources /\ CloseFault(i) \in {"closeBefore","closeAfter","silentOpen"} /\ CloseTarget="raw"
        stuck == bad /\ CloseFault(i)#"closeAfter"
    IN c'=[c EXCEPT ![i].resources=IF stuck THEN @ ELSE @ \ {"raw"},
       ![i].rawCloseTried=@ \/ "raw" \in c[i].resources, ![i].uncertain=@ \/ bad, ![i].error=@ \/ bad,
       ![i].pc=IF bad THEN "catchCloseRaw" ELSE "decide"]
 /\ UNCHANGED <<charged,updateLock,runtimeLock,fieldLock,peerPC,peerHeld,maps>>
CatchClose(i,where) == /\ c[i].pc=where
 /\ c'=[c EXCEPT ![i].exceptActive=TRUE, ![i].errorRoot=TRUE, ![i].result="error",
       ![i].pc=IF where="catchCloseTop" THEN "exitCloseTop" ELSE "exitCloseRaw"]
 /\ UNCHANGED <<charged,updateLock,runtimeLock,fieldLock,peerPC,peerHeld,maps>>
ExitClose(i,where) == /\ c[i].pc=where
 /\ c'=[c EXCEPT ![i].exceptActive=FALSE, ![i].errorRoot=FALSE,
       ![i].pc=IF where="exitCloseTop" /\ ~c[i].stoppedAtWrapper THEN "closeRaw" ELSE "decide"]
 /\ UNCHANGED <<charged,updateLock,runtimeLock,fieldLock,peerPC,peerHeld,maps>>
Decide(i) == /\ c[i].pc="locked" /\ c[i].task="decide" /\ runtimeLock=i
 /\ failures'=[failures EXCEPT ![PathOf(i)]=IF c[i].uncertain THEN i ELSE @]
 /\ mapped'=[mapped EXCEPT ![PathOf(i)]=IF c[i].uncertain THEN c[i].resources ELSE @]
 /\ stacks'=[stacks EXCEPT ![PathOf(i)]=IF c[i].resources#{} THEN i ELSE @]
 /\ cleanPermit'=(cleanPermit /\ ~c[i].uncertain)
 /\ c'=[c EXCEPT ![i].owner=IF c[i].resources#{} THEN "map" ELSE @,
       ![i].pc=IF c[i].resources#{} THEN "retainedReturn" ELSE "refund"]
 /\ runtimeLock'=0 /\ UNCHANGED <<charged,updateLock,fieldLock,peerPC,peerHeld>>
Refund(i) == /\ c[i].pc="locked" /\ c[i].task="refund" /\ runtimeLock=i
 /\ charged'=charged-Held(i)
 /\ c'=[c EXCEPT ![i].pre=0, ![i].uni=0, ![i].parser=0, ![i].owner="free", ![i].refunded=TRUE,
       ![i].pc=IF c[i].error THEN "return" ELSE "path"]
 /\ runtimeLock'=0 /\ UNCHANGED <<updateLock,fieldLock,peerPC,peerHeld,maps>>
PathCheck(i) == /\ c[i].pc="path"
 /\ c'=[c EXCEPT ![i].pathOK=(Fault(i)#"path"), ![i].error=@ \/ Fault(i)="path",
       ![i].result=IF Fault(i)="path" THEN "error" ELSE @, ![i].pc="return"]
 /\ UNCHANGED <<charged,updateLock,runtimeLock,fieldLock,peerPC,peerHeld,maps>>
Return(i) == /\ c[i].pc \in {"return","retainedReturn","blocked"} /\ updateLock=i
 /\ c'=[c EXCEPT ![i].escaped=(c[i].error /\ (Content(i) \/ c[i].exceptActive)) \/ (c[i].refunded /\ c[i].resources#{}),
       ![i].pc=IF @="retainedReturn" THEN "retained" ELSE "done"]
 /\ updateLock'=0 /\ UNCHANGED <<charged,runtimeLock,fieldLock,peerPC,peerHeld,maps>>
PeerTake == /\ peerPC="new" /\ fieldLock=0 /\ fieldLock'=Callers+1 /\ peerPC'="runtime"
 /\ UNCHANGED <<c,charged,updateLock,runtimeLock,peerHeld,maps>>
PeerRuntime == /\ peerPC="runtime" /\ runtimeLock=0 /\ runtimeLock'=Callers+1 /\ peerPC'="reserve"
 /\ UNCHANGED <<c,charged,updateLock,fieldLock,peerHeld,maps>>
PeerReserve == /\ peerPC="reserve" /\ runtimeLock=Callers+1
 /\ peerHeld'=(IF charged+Peer<=Capacity THEN Peer ELSE 0) /\ charged'=charged+peerHeld' /\ runtimeLock'=0 /\ peerPC'="release"
 /\ UNCHANGED <<c,updateLock,fieldLock,maps>>
PeerRelease == /\ peerPC="release" /\ fieldLock=Callers+1 /\ fieldLock'=0 /\ peerPC'="done"
 /\ UNCHANGED <<c,charged,updateLock,runtimeLock,peerHeld,maps>>
Caller(i) == TakeUpdate(i) \/ TakeRuntime(i) \/ Guard(i)
 \/ Reserve(i,"pre",Pre,"open") \/ Reserve(i,"uni",Uni,"unicode") \/ Reserve(i,"parser",Parser,"build")
 \/ Open(i) \/ Opened(i) \/ Profile(i) \/ ProfileDone(i) \/ UnicodeProfile(i) \/ UnicodeDone(i)
 \/ Build(i) \/ TakeField(i) \/ ParseRows(i) \/ RestoreField(i) \/ FinalStat(i) \/ CatchBody(i) \/ ExitBody(i) \/ Clear(i)
 \/ CloseTop(i) \/ CloseRaw(i) \/ CatchClose(i,"catchCloseTop") \/ CatchClose(i,"catchCloseRaw")
 \/ ExitClose(i,"exitCloseTop") \/ ExitClose(i,"exitCloseRaw") \/ Decide(i) \/ Refund(i) \/ PathCheck(i) \/ Return(i)
PeerStep == PeerTake \/ PeerRuntime \/ PeerReserve \/ PeerRelease
Next == (\E i \in Ids: Caller(i)) \/ PeerStep \/ (AllReturned /\ peerPC="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ (\A i \in Ids: WF_vars(Caller(i))) /\ WF_vars(PeerStep)
FullDenied == \E i \in Ids: Terminal(i) /\ c[i].denied /\ c[i].profileRead=0
ParserDenied == \E i \in Ids: Terminal(i) /\ c[i].denied /\ c[i].profileRead>0
Successful == \E i \in Ids: Terminal(i) /\ c[i].result="match"
Failed == \E i \in Ids: Terminal(i) /\ c[i].result="error"
Retained == \E i \in Ids: c[i].pc="retained"
ClosedUncertain == \E i \in Ids: c[i].pc="done" /\ c[i].uncertain
BlockedLater == Callers=2 /\ c[2].pc="done" /\ c[2].result="blocked"
HeaderOnly == Successful /\ Wanted=1
EmptyFirst == Successful /\ FirstBlank /\ Records=2
====

---- MODULE MetadataEvidenceRead ----
(* Source backend/FacilityData/repository.py, SHA256
 1ef7f1f7134bf39f6dce441ab1a64f1ce6b0a1cfa39c3d22762ef9c0c41d51fa (5399 lines).
 960-976 shared runtime Lock; 1737-1768 immediate commit; 1915-1998 stage
 ownership/catch/finally; 2078-2104 completion; 2624-2632 close uncertainty;
 2740-2799 retry and extent-bounded verification; 4159-4168 boundary append.
 One already admitted/published registered stage or pending retry owner;
 update RLock excludes another metadata updater throughout this invocation.
 Runtime lock explicitly arbitrates one optional finite peer and final return.
 Retry entry assumes its first verification succeeded: this is its final
 record-commit verification only. Stage entry has staged_stamp and no manual
 marker, so selected errors retain its owner, as retry errors also do.
 Content=1, file buffer=1 normalized units; Credit >= Expected+3 assumed.
 This is not the Python byte-formula/RSS proof. Immutable expected identity,
 extent and hash are abstracted; Mode selects one observed check failure.
 Modes: 0 success, 1 path identity, 2 open I/O, 3 opened identity,
 4 read I/O, 5 extent/hash/stat, 6 close-before, 7 close-after,
 8 postclose identity, 9 append failure. Expected>Limit is pre-open rejection.
 Returned read bytes and file buffer remain under the ORIGINAL credit.
 Error catch always retains content/credit; open handle retained only mode6.
 Accepted evidence is trace admission, NOT durable journal persistence.
 Exception frames do not export extra raw aliases; finally clears raw first.
 No async cancellation/process kill; OOM/partial publication/recovery before
 this entry, arbitrary external replacement after final check, additional
 retries, full CSV/source/read-returned payload lifetimes excluded.
 Weak fairness of finite owner/peer steps and mutex acquisition assumed.
 No condition variables, queue slots, worker pool, iterator/close API here.
*)
EXTENDS Naturals
CONSTANTS Expected, Limit, Credit, Capacity, Base, Peer, Mode, Retry
VARIABLES c, peer, charged, lock
vars == <<c,peer,charged,lock>>
Phases == {"limit","path","open","identity","read","validate","clear",
 "close","post","append","catch","clean","acquire","release","done","retained"}
Init ==
 /\ c=[pc |-> "limit", held |-> Credit, content |-> TRUE, raw |-> 0,
        handle |-> FALSE, request |-> 0, error |-> FALSE, uncertain |-> FALSE,
        verified |-> FALSE, evidence |-> FALSE, success |-> FALSE, releases |-> 0,
        leases |-> 1, registered |-> Retry]
 /\ peer=[pc |-> "acquire",held |-> 0]
 /\ charged=Base+Credit /\ lock=0
LimitCheck ==
 /\ c.pc="limit"
 /\ c'=[c EXCEPT !.pc=IF Expected>Limit THEN "catch" ELSE "path",
        !.error=(Expected>Limit), !.uncertain=(Expected>Limit)]
 /\ UNCHANGED <<peer,charged,lock>>
PathCheck ==
 /\ c.pc="path"
 /\ c'=[c EXCEPT !.pc=IF Mode=1 THEN "catch" ELSE "open", !.error=(Mode=1), !.uncertain=(Mode=1)]
 /\ UNCHANGED <<peer,charged,lock>>
Open ==
 /\ c.pc="open"
 /\ c'=[c EXCEPT !.pc=IF Mode=2 THEN "catch" ELSE "identity", !.handle=(Mode#2), !.error=(Mode=2)]
 /\ UNCHANGED <<peer,charged,lock>>
Identity ==
 /\ c.pc="identity"
 /\ c'=[c EXCEPT !.pc=IF Mode=3 THEN "clear" ELSE "read", !.error=(Mode=3), !.uncertain=(Mode=3)]
 /\ UNCHANGED <<peer,charged,lock>>
Read ==
 /\ c.pc="read"
 /\ c'=[c EXCEPT !.request=Expected+1, !.raw=Expected+1,
        !.pc=IF Mode=4 THEN "clear" ELSE "validate", !.error=(Mode=4)]
 /\ UNCHANGED <<peer,charged,lock>>
Validate ==
 /\ c.pc="validate"
 /\ c'=[c EXCEPT !.pc="clear", !.error=(Mode=5), !.uncertain=(Mode=5)]
 /\ UNCHANGED <<peer,charged,lock>>
Clear ==
 /\ c.pc="clear"
 /\ c'=[c EXCEPT !.pc="close", !.raw=0]
 /\ UNCHANGED <<peer,charged,lock>>
Close ==
 /\ c.pc="close"
 /\ c'=[c EXCEPT !.handle=(Mode=6),
        !.pc=IF c.error \/ Mode \in {6,7} THEN "catch" ELSE "post",
        !.error=@ \/ Mode \in {6,7}, !.uncertain=@ \/ Mode \in {6,7}]
 /\ UNCHANGED <<peer,charged,lock>>
Post ==
 /\ c.pc="post"
 /\ c'=[c EXCEPT !.pc=IF Mode=8 THEN "catch" ELSE "append",
        !.error=(Mode=8), !.uncertain=(Mode=8), !.verified=(Mode#8)]
 /\ UNCHANGED <<peer,charged,lock>>
Append ==
 /\ c.pc="append"
 /\ c'=[c EXCEPT !.pc=IF Mode=9 THEN "catch" ELSE "clean",
        !.error=(Mode=9), !.evidence=(Mode#9)]
 /\ UNCHANGED <<peer,charged,lock>>
Catch ==
 /\ c.pc="catch"
 /\ c'=[c EXCEPT !.pc="retained", !.registered=TRUE]
 /\ UNCHANGED <<peer,charged,lock>>
Clean ==
 /\ c.pc="clean"
 /\ c'=[c EXCEPT !.pc="acquire", !.content=FALSE]
 /\ UNCHANGED <<peer,charged,lock>>
Acquire ==
 /\ c.pc="acquire" /\ lock=0
 /\ lock'=1 /\ c'=[c EXCEPT !.pc="release"]
 /\ UNCHANGED <<peer,charged>>
Release ==
 /\ c.pc="release" /\ lock=1
 /\ charged'=charged-c.held
 /\ c'=[c EXCEPT !.pc="done", !.held=0, !.releases=@+1, !.success=TRUE]
 /\ lock'=0 /\ UNCHANGED peer
PeerAcquire ==
 /\ peer.pc="acquire" /\ lock=0
 /\ lock'=2 /\ peer'=[peer EXCEPT !.pc="reserve"] /\ UNCHANGED <<c,charged>>
PeerReserve ==
 /\ peer.pc="reserve" /\ lock=2
 /\ IF charged+Peer<=Capacity
       THEN /\ peer'=[peer EXCEPT !.pc="done",!.held=Peer] /\ charged'=charged+Peer
       ELSE /\ peer'=[peer EXCEPT !.pc="done"] /\ charged'=charged
 /\ lock'=0 /\ UNCHANGED c
Owner == LimitCheck \/ PathCheck \/ Open \/ Identity \/ Read \/ Validate \/ Clear \/ Close \/ Post \/ Append \/ Catch \/ Clean \/ Acquire \/ Release
PeerStep == PeerAcquire \/ PeerReserve
Terminal == c.pc \in {"done","retained"}
Done == Terminal /\ peer.pc="done" /\ UNCHANGED vars
Next == Owner \/ PeerStep \/ Done
Spec == Init /\ [][Next]_vars /\ WF_vars(Owner) /\ WF_vars(PeerStep)
TypeOK == c.pc \in Phases /\ c.held \in {0,Credit} /\ c.releases \in 0..2 /\ lock \in 0..2
 /\ peer.pc \in {"acquire","reserve","done"} /\ peer.held \in {0,Peer}
BudgetBound == charged<=Capacity
Conservation == charged=Base+c.held+peer.held
ReadBound == c.request>0 => c.request+2<=Credit
OriginalLease == c.leases=1
LiveOwned == (c.content \/ c.raw>0 \/ c.handle) => c.held=Credit
EvidenceSafe == c.evidence => c.verified /\ ~c.handle /\ c.raw=0 /\ ~c.error
RetainedOwned == c.pc="retained" => c.registered /\ c.held=Credit /\ c.content /\ ~c.success /\ c.error
CleanDone == c.pc="done" => ~c.content /\ ~c.handle /\ c.raw=0 /\ c.held=0 /\ c.evidence /\ c.success
ReleaseOnce == c.releases<=1
Progress == <>(Terminal /\ peer.pc="done")
Successful == c.pc="done"
Failed == c.pc="retained"
Unclosed == c.pc="retained" /\ c.handle
ClosedUncertain == c.pc="retained" /\ c.uncertain /\ ~c.handle
ReadAtFull == c.request>0 /\ charged=Capacity
PeerPresent == peer.held=Peer /\ Peer>0
BeforeReadDenied == c.pc="retained" /\ c.request=0 /\ ~c.handle
RetryDone == Retry /\ c.pc="done"
====

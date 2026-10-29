-------------------- MODULE SettingsSourceWorkspace --------------------
EXTENDS Naturals
CONSTANTS Capacity, Base, Peer, Size, Received, Chars, Width, Json, DecodeAt, Mode
ASSUME /\ Capacity \in Nat /\ Base \in 0..Capacity /\ Peer \in Nat
       /\ Size \in {0,1,3,5} /\ Received \in 0..(Size+1)
       /\ Chars \in 0..Size /\ Width \in {1,2,4} /\ Json \in 1..3
       /\ DecodeAt \in 0..4 /\ Mode \in {0,1,2,3,4,6,7,8,9}
(* spot_config_provenance.py72-150: stat95, reserve101-104, unbuffered
   open/read109-110, size gate111-112, fallbacks116-123, parse128-130,
   nested fingerprint144-145 and cleanup149-150. Nested workspace189-219.
   repository.py Lock592, shared reserve959-976, callback1482-1489,
   initial metadata try/catch2217-2597. One caller and one finite peer;
   atomic check/add/refund under explicit mutex, no wait other than mutex.
   Mode0 normal,1 stat OSError,2 open OSError,3 read OSError,4 close OSError,
   DecodeAt4 exhausts four decoders;6 parser Error,7 hash error,
   8 nested render error,9 nested encode error. Ordinary failures terminate.
   Size is observed stat size; read returns Received<=Size+1. Only exact size
   decodes. Chars<=Size,Width<=4 and nested ASCII Json sizes are assumptions;
   separate arithmetic/native checks justify these, not this state model.
   Explicit raw/text and nested JSON locals clear before credit refund.
   Allocation succeeds or selected ordinary error; no OOM/BaseException,
   hostile callback/traceback-retained argument, parser/container/normalization
   strings, decoder/hash internals, returned hex, same-size mutation or RSS.
   Close failure means attempted close, not proof of OS-handle cleanup.
   One callback-connected invocation; path=None/nullcontext are excluded.
   Weak fairness and finite operations/peer/mutex holders imply Progress.
   No FIFO, condition variables or whole metadata publication guarantee. *)
VARIABLES r, peer, charged, lock
vars == <<r,peer,charged,lock>>
SourceCredit == 5*(Size+1)
NestedCredit == 2*Json
EmptyReasons == {"stat","open","read","close","decode","parse"}
Init ==
 /\ r=[pc |-> "stat", held |-> 0, nested |-> 0, raw |-> 0, text |-> 0,
        jtext |-> 0, jbytes |-> 0, leases |-> 0, releases |-> 0,
        nleases |-> 0,nreleases |-> 0,opened |-> FALSE,readCount |-> 0,requested |-> 0,
        validated |-> FALSE,decodeStarted |-> FALSE,attempt |-> 0,
        hashDone |-> FALSE,reason |-> "none",result |-> "unset"]
 /\ peer=[pc |-> "acquire",held |-> 0] /\ charged=Base /\ lock=0
Stat ==
 /\ r.pc="stat"
 /\ r'=[r EXCEPT !.pc=IF Mode=1 THEN "done" ELSE "acquireSource",
          !.reason=IF Mode=1 THEN "stat" ELSE "none", !.result=IF Mode=1 THEN "empty" ELSE "unset"]
 /\ UNCHANGED <<peer,charged,lock>>
Acquire ==
 /\ r.pc \in {"acquireSource","acquireNested","acquireDropNested","acquireDropSource"} /\ lock=0
 /\ lock'=1
 /\ r'=[r EXCEPT !.pc=CASE @="acquireSource" -> "reserveSource" [] @="acquireNested" -> "reserveNested"
                             [] @="acquireDropNested" -> "dropNested" [] OTHER -> "dropSource"]
 /\ UNCHANGED <<peer,charged>>
ReserveSource ==
 /\ r.pc="reserveSource" /\ lock=1 /\ lock'=0
 /\ IF charged+SourceCredit<=Capacity
       THEN /\ charged'=charged+SourceCredit
            /\ r'=[r EXCEPT !.pc="open", !.held=SourceCredit, !.leases=1]
       ELSE /\ charged'=charged
            /\ r'=[r EXCEPT !.pc="done", !.reason="denied", !.result="error"]
 /\ UNCHANGED peer
Open ==
 /\ r.pc="open"
 /\ r'=[r EXCEPT !.opened=TRUE, !.pc=IF Mode=2 THEN "clearSource" ELSE "read",
          !.reason=IF Mode=2 THEN "open" ELSE "none"]
 /\ UNCHANGED <<peer,charged,lock>>
Read ==
 /\ r.pc="read"
 /\ r'=[r EXCEPT !.pc=IF Mode=3 THEN "clearSource" ELSE "close",
          !.raw=IF Mode=3 THEN 0 ELSE Received, !.readCount=IF Mode=3 THEN 0 ELSE Received, !.requested=Size+1,
          !.reason=IF Mode=3 THEN "read" ELSE "none"]
 /\ UNCHANGED <<peer,charged,lock>>
Close ==
 /\ r.pc="close"
 /\ r'=[r EXCEPT !.pc=IF Mode=4 THEN "clearSource" ELSE "validate",
          !.reason=IF Mode=4 THEN "close" ELSE "none"]
 /\ UNCHANGED <<peer,charged,lock>>
Validate ==
 /\ r.pc="validate"
 /\ r'=[r EXCEPT !.pc=IF r.readCount=Size THEN "decode" ELSE "clearSource",
          !.validated=(r.readCount=Size), !.reason=IF r.readCount=Size THEN "none" ELSE "size"]
 /\ UNCHANGED <<peer,charged,lock>>
Decode ==
 /\ r.pc="decode"
 /\ r'=[r EXCEPT !.decodeStarted=TRUE,
          !.pc=IF r.attempt=4 THEN "clearSource" ELSE IF r.attempt=DecodeAt THEN "parse" ELSE "decode",
          !.text=IF r.attempt=DecodeAt /\ r.attempt<4 THEN Chars*Width ELSE 0,
          !.attempt=IF r.attempt<DecodeAt THEN @+1 ELSE @,
          !.reason=IF r.attempt=4 THEN "decode" ELSE "none"]
 /\ UNCHANGED <<peer,charged,lock>>
Parse ==
 /\ r.pc="parse"
 /\ r'=[r EXCEPT !.pc=IF Mode=6 THEN "clearSource" ELSE "acquireNested",
          !.reason=IF Mode=6 THEN "parse" ELSE "none"]
 /\ UNCHANGED <<peer,charged,lock>>
ReserveNested ==
 /\ r.pc="reserveNested" /\ lock=1 /\ lock'=0
 /\ IF charged+NestedCredit<=Capacity
       THEN /\ charged'=charged+NestedCredit
            /\ r'=[r EXCEPT !.pc="render", !.nested=NestedCredit, !.nleases=1]
       ELSE /\ charged'=charged
            /\ r'=[r EXCEPT !.pc="clearSource", !.reason="nested-denied"]
 /\ UNCHANGED peer
Render ==
 /\ r.pc="render"
 /\ r'=[r EXCEPT !.pc=IF Mode=8 THEN "clearNested" ELSE "encode",
          !.jtext=IF Mode=8 THEN 0 ELSE Json, !.reason=IF Mode=8 THEN "render" ELSE "none"]
 /\ UNCHANGED <<peer,charged,lock>>
Encode ==
 /\ r.pc="encode"
 /\ r'=[r EXCEPT !.pc=IF Mode=9 THEN "clearNested" ELSE "hash",
          !.jbytes=IF Mode=9 THEN 0 ELSE Json, !.reason=IF Mode=9 THEN "encode" ELSE "none"]
 /\ UNCHANGED <<peer,charged,lock>>
Hash ==
 /\ r.pc="hash"
 /\ r'=[r EXCEPT !.pc="clearNested", !.hashDone=(Mode#7), !.reason=IF Mode=7 THEN "hash" ELSE "none"]
 /\ UNCHANGED <<peer,charged,lock>>
ClearNested ==
 /\ r.pc="clearNested"
 /\ r'=[r EXCEPT !.pc="acquireDropNested", !.jtext=0, !.jbytes=0]
 /\ UNCHANGED <<peer,charged,lock>>
DropNested ==
 /\ r.pc="dropNested" /\ lock=1 /\ lock'=0 /\ charged'=charged-r.nested
 /\ r'=[r EXCEPT !.pc="clearSource", !.nested=0, !.nreleases=@+1]
 /\ UNCHANGED peer
ClearSource ==
 /\ r.pc="clearSource"
 /\ r'=[r EXCEPT !.pc="acquireDropSource", !.raw=0, !.text=0]
 /\ UNCHANGED <<peer,charged,lock>>
DropSource ==
 /\ r.pc="dropSource" /\ lock=1 /\ lock'=0
 /\ charged'=charged-r.held
 /\ r'=[r EXCEPT !.pc="done", !.held=0, !.releases=@+1,
          !.result=IF r.hashDone THEN "digest" ELSE IF r.reason \in EmptyReasons THEN "empty" ELSE "error"]
 /\ UNCHANGED peer
PeerAcquire ==
 /\ peer.pc="acquire" /\ lock=0 /\ lock'=2
 /\ peer'=[peer EXCEPT !.pc="reserve"] /\ UNCHANGED <<r,charged>>
PeerReserve ==
 /\ peer.pc="reserve" /\ lock=2 /\ lock'=0
 /\ IF charged+Peer<=Capacity
       THEN /\ charged'=charged+Peer /\ peer'=[pc |-> "done",held |-> Peer]
       ELSE /\ charged'=charged /\ peer'=[pc |-> "done",held |-> 0]
 /\ UNCHANGED r
Caller == Stat \/ Acquire \/ ReserveSource \/ Open \/ Read \/ Close \/ Validate \/ Decode \/ Parse \/ ReserveNested \/ Render \/ Encode \/ Hash \/ ClearNested \/ DropNested \/ ClearSource \/ DropSource
PeerStep == PeerAcquire \/ PeerReserve
Next == Caller \/ PeerStep \/ (r.pc="done" /\ peer.pc="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Caller) /\ WF_vars(PeerStep)
TypeOK == /\ lock \in 0..2 /\ charged \in Nat /\ r.attempt \in 0..4
          /\ r.held \in {0,SourceCredit} /\ r.nested \in {0,NestedCredit}
BudgetBound == charged<=Capacity
Conservation == charged=Base+r.held+r.nested+peer.held
LiveOwned == /\ r.raw+r.text<=r.held /\ r.jtext+r.jbytes<=r.nested
ReadAdmitted == /\ (r.opened => r.leases=1) /\ (r.reason="denied" => ~r.opened)
ReadBounded == r.readCount<=r.requested /\ r.requested<=Size+1
SizeGate == (r.decodeStarted \/ r.nleases>0 \/ r.hashDone) => r.validated /\ r.readCount=Size
ReleaseOnce == /\ r.releases<=r.leases /\ r.leases<=1 /\ r.nreleases<=r.nleases /\ r.nleases<=1
               /\ (r.pc="done" => r.releases=r.leases /\ r.nreleases=r.nleases)
CleanDone == r.pc="done" => r.raw=0 /\ r.text=0 /\ r.jtext=0 /\ r.jbytes=0 /\ r.held=0 /\ r.nested=0
ResultContract == r.pc="done" =>
  /\ (r.result="digest" <=> r.hashDone /\ r.reason="none")
  /\ (r.result="empty" <=> r.reason \in EmptyReasons)
  /\ (r.result="error" <=> r.reason \in {"denied","nested-denied","size","hash","render","encode"})
Progress == <>(r.pc="done" /\ peer.pc="done")
Successful == r.result="digest"
Denied == r.reason="denied"
NestedDenied == r.reason="nested-denied"
EmptyReturn == r.result="empty"
Propagated == r.result="error" /\ r.leases=1
SizeRejected == r.pc="done" /\ r.reason="size" /\ ~r.decodeStarted
FallbackSuccess == r.result="digest" /\ r.attempt>0
OverlappingCredit == r.raw+r.text>0 /\ r.jbytes>0
PeerOverlap == peer.held>0 /\ r.nested>0
=============================================================================

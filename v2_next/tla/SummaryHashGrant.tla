-------------------------- MODULE SummaryHashGrant --------------------------
EXTENDS Naturals, Sequences
CONSTANTS Capacity, Base, PeerSize, Buffer, Items, Callback, Mode
(* Whole current fact.py and queue.py read (chunked to avoid output truncation).
   backend/FacilityData/spot_observation_fact.py1545-1564: reserve4096, validate
   yielded int or None, bytearray/memoryview, unbuffered open, readinto, chunk
   update, context exits, return digest. Caller1538-1542 hexdigest is excluded.
   queue.py496-523: shared RLock, atomic available/min/charge, finally refund;
   846-851 handoff callback maps summary reason to fact_digest_byte_limit.
   queue107-125 retired summary/identity and846-881 retry are caller scope,
   modeled separately by DestinationHandoffBudget; no stop check in this helper.
   One reader, one finite peer admission+refund, immutable Base charge. Peer is
   aggregate competing credit, not the producer serialization two-copy lifecycle.
   Callback0 adaptive;1 exact;2 exact charged callback returning None for legacy
   compatibility;3/4 arbitrary callback yielding0/Buffer+1 without owning bytes.
   Actual nullcontext/no callback is offline and has NO shared-budget guarantee;
   it is NOT Callback2. Bad callbacks exercise validation, not shipped admission.
   Buffer1/2/3 scales4096; Items0/1/3/5. Not a proof for all integer sizes.
   Fixed finite file bytes represented by unique ordered indices1..Items. Reads
   choose any positive short length <=window and remaining, EOF only at end.
   Mode0 success,1 open exception,2 read exception,3 hash exception,4 close
   exception. Standard readinto contract and returning I/O assumed. Hash may
   partially mutate on error but is never returned; cryptographic correctness,
   returned SHAhex, source mutation/identity, CSV/SQLite scans, object/RSS,
   allocation/OOM/BaseException and callback-internal bookkeeping failures are
   excluded. Lock body integer updates, dictionary creation/setdefault must not
   throw after charging. No longjmp/exit or condition-variable wait exists here.
   Python context cleanup is modeled: released views may remain in tracebacks
   without retaining buffer contents. file=FALSE means context close attempted,
   not proof OS handle closes after a close exception. WF reader/finite peer and
   returning I/O imply termination, not success/admission or cancellation bound.
*)
ASSUME /\ Capacity \in Nat /\ Base \in 0..Capacity /\ PeerSize \in Nat
       /\ Buffer > 0 /\ Items \in Nat /\ Callback \in 0..4 /\ Mode \in 0..4
VARIABLES h, peer, charged, lock
vars == <<h,peer,charged,lock>>
Input == [i \in 1..Items |-> i]
Min(a,b) == IF a<b THEN a ELSE b
Grant(free) == IF Callback=0 THEN Min(Buffer,free)
              ELSE IF Callback=3 THEN 0 ELSE IF Callback=4 THEN Buffer+1 ELSE Buffer
Charge(free) == IF Callback \in {3,4} THEN 0 ELSE Grant(free)
Allowed(free) == IF Callback=0 THEN free>0 ELSE Charge(free)<=free
Init == /\ h=[pc |-> "acquire", held |-> 0, grant |-> 0, reply |-> 0,
                available |-> 0, checked |-> FALSE, admitted |-> FALSE,
                buffer |-> 0, window |-> FALSE, view |-> FALSE, file |-> FALSE,
                pos |-> 0, chunk |-> <<>>, hashed |-> <<>>, error |-> "none",
                digest |-> FALSE, leases |-> 0, releases |-> 0,
                allocations |-> 0, opens |-> 0, readBad |-> FALSE]
        /\ peer=[pc |-> "acquire", held |-> 0]
        /\ charged=Base /\ lock=0
Acquire == /\ h.pc="acquire" /\ lock=0 /\ lock'=1
           /\ h'=[h EXCEPT !.pc="reserve"] /\ UNCHANGED <<peer,charged>>
Reserve ==
 /\ h.pc="reserve" /\ lock=1 /\ lock'=0
 /\ LET free == Capacity-charged IN
    IF Allowed(free)
    THEN /\ charged'=charged+Charge(free)
         /\ h'=[h EXCEPT !.pc="validate", !.held=Charge(free), !.leases=1,
                  !.reply=IF Callback=2 THEN Buffer+2 ELSE Grant(free),
                  !.available=free, !.checked=TRUE, !.admitted=TRUE]
    ELSE /\ charged'=charged
         /\ h'=[h EXCEPT !.pc="done", !.error="denied", !.available=free, !.checked=TRUE]
 /\ UNCHANGED peer
Validate ==
 /\ h.pc="validate"
 /\ LET g == IF Callback=2 THEN Buffer ELSE h.reply IN
    h'=[h EXCEPT !.grant=g, !.pc=IF g>0 /\ g<=Buffer THEN "allocate" ELSE "acquireRelease",
                !.error=IF g>0 /\ g<=Buffer THEN "none" ELSE "invalid"]
 /\ UNCHANGED <<peer,charged,lock>>
Allocate == /\ h.pc="allocate"
            /\ h'=[h EXCEPT !.pc="open", !.buffer=h.grant, !.window=TRUE, !.allocations=@+1]
            /\ UNCHANGED <<peer,charged,lock>>
Open == /\ h.pc="open"
        /\ h'=[h EXCEPT !.pc=IF Mode=1 THEN "dropwindow" ELSE "read", !.opens=@+1,
                         !.file=(Mode#1), !.error=IF Mode=1 THEN "open" ELSE @]
        /\ UNCHANGED <<peer,charged,lock>>
Read ==
 /\ h.pc="read"
 /\ LET bad == h.buffer>h.held \/ h.buffer#h.grant \/ h.buffer=0 IN
    IF Mode=2 THEN h'=[h EXCEPT !.pc="close", !.error="read", !.readBad=bad]
    ELSE IF h.pos=Items THEN h'=[h EXCEPT !.pc="close", !.readBad=bad]
    ELSE \E n \in 1..h.buffer:
      /\ h.pos+n<=Items
      /\ h'=[h EXCEPT !.pc="hash", !.view=TRUE, !.pos=@+n,
                       !.chunk=[i \in 1..n |-> h.pos+i], !.readBad=bad]
 /\ UNCHANGED <<peer,charged,lock>>
Hash == /\ h.pc="hash"
        /\ h'=[h EXCEPT !.pc="dropchunk", !.error=IF Mode=3 THEN "hash" ELSE @,
                         !.hashed=IF Mode=3 THEN @ ELSE @ \o h.chunk]
        /\ UNCHANGED <<peer,charged,lock>>
DropChunk == /\ h.pc="dropchunk"
             /\ h'=[h EXCEPT !.pc=IF h.error#"none" THEN "close" ELSE "read",
                              !.view=FALSE, !.chunk= <<>>]
             /\ UNCHANGED <<peer,charged,lock>>
Close == /\ h.pc="close"
         /\ h'=[h EXCEPT !.pc="dropwindow", !.file=FALSE,
                          !.error=IF Mode=4 THEN "close" ELSE @]
         /\ UNCHANGED <<peer,charged,lock>>
DropWindow == /\ h.pc="dropwindow"
              /\ h'=[h EXCEPT !.pc="acquireRelease", !.buffer=0, !.window=FALSE]
              /\ UNCHANGED <<peer,charged,lock>>
AcquireRelease == /\ h.pc="acquireRelease" /\ lock=0 /\ lock'=1
                  /\ h'=[h EXCEPT !.pc="release"] /\ UNCHANGED <<peer,charged>>
Release == /\ h.pc="release" /\ lock=1 /\ lock'=0
           /\ charged'=charged-h.held
           /\ h'=[h EXCEPT !.pc="done", !.held=0, !.releases=@+1, !.digest=(h.error="none")]
           /\ UNCHANGED peer
PeerAcquire == /\ peer.pc \in {"acquire","refund"} /\ lock=0 /\ lock'=2
               /\ peer'=[peer EXCEPT !.pc=IF @="acquire" THEN "reserve" ELSE "release"]
               /\ UNCHANGED <<h,charged>>
PeerReserve == /\ peer.pc="reserve" /\ lock=2 /\ lock'=0
               /\ LET amount == IF charged+PeerSize<=Capacity THEN PeerSize ELSE 0 IN
                    /\ charged'=charged+amount /\ peer'=[peer EXCEPT !.pc="refund", !.held=amount]
               /\ UNCHANGED h
PeerRelease == /\ peer.pc="release" /\ lock=2 /\ lock'=0
               /\ charged'=charged-peer.held /\ peer'=[peer EXCEPT !.pc="done", !.held=0]
               /\ UNCHANGED h
Reader == Acquire \/ Reserve \/ Validate \/ Allocate \/ Open \/ Read \/ Hash \/ DropChunk
          \/ Close \/ DropWindow \/ AcquireRelease \/ Release
PeerStep == PeerAcquire \/ PeerReserve \/ PeerRelease
Next == Reader \/ PeerStep \/ (h.pc="done" /\ peer.pc="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Reader) /\ WF_vars(PeerStep)
TypeOK == /\ lock \in {0,1,2} /\ charged \in Nat /\ h.pos \in 0..Items
          /\ h.allocations \in 0..1 /\ h.opens \in 0..1 /\ h.grant \in 0..(Buffer+1)
          /\ h.pc \in {"acquire","reserve","validate","allocate","open","read","hash",
                       "dropchunk","close","dropwindow","acquireRelease","release","done"}
BudgetBound == charged<=Capacity
Conservation == charged=Base+h.held+peer.held
GrantPolicy == h.checked => /\ h.admitted=Allowed(h.available)
                 /\ (h.admitted => h.reply=(IF Callback=2 THEN Buffer+2 ELSE Grant(h.available)))
LiveOwned == /\ h.buffer<=h.held /\ ((h.window \/ h.view) => h.buffer=h.grant /\ h.grant>0)
ReadReserved == ~h.readBad
OrderedHash == h.hashed=SubSeq(Input,1,Len(h.hashed))
NoFalseSuccess == h.digest => h.error="none" /\ h.hashed=Input /\ h.pos=Items /\ h.pc="done"
CleanDone == h.pc="done" => h.buffer=0 /\ ~h.window /\ ~h.view /\ ~h.file /\ h.held=0
ReleaseOnce == /\ h.releases<=h.leases /\ h.leases<=1
               /\ (h.pc="done" => h.releases=h.leases)
DeniedBeforeIO == h.error \in {"denied","invalid"} => h.allocations=0 /\ h.opens=0
CleanupOrder == h.pc \in {"acquireRelease","release","done"} =>
                   h.buffer=0 /\ ~h.window /\ ~h.view /\ ~h.file
Progress == <>(h.pc="done" /\ peer.pc="done")
Successful == h.pc="done" /\ h.digest
Denied == h.pc="done" /\ h.error="denied"
Invalid == h.pc="done" /\ h.error="invalid"
Partial == h.pc="read" /\ h.grant>0 /\ h.grant<Buffer
Empty == Successful /\ Items=0
ShortRead == h.pc="hash" /\ Len(h.chunk)<h.grant
PeerPresent == peer.held>0 /\ h.buffer>0
Failed == h.pc="done" /\ h.error \in {"open","read","hash","close"}
EOF == h.pc="close" /\ h.pos=Items /\ h.error="none"
=============================================================================

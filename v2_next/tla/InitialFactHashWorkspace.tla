-------------------- MODULE InitialFactHashWorkspace --------------------
EXTENDS Naturals, Sequences
CONSTANTS Capacity, Base, Peer, Buffer, Items, Mode, Closeout
ASSUME /\ Capacity \in Nat /\ Base \in 0..Capacity /\ Peer \in Nat
       /\ Buffer \in {1,2} /\ Items \in 0..5 /\ Mode \in 0..5
       /\ Closeout \in BOOLEAN /\ (Closeout => Mode#5)
(* Existing initial path: changeover_candidate_resolution_fact.py148-160;
   repository.py1620-1635 callbacks,989-1005 CSV ledger,2256+ initial catch.
   New Closeout=TRUE path: spot_observation_fact.py1342/1515 passes callback;
   1538-1562 helper, constant4096 at53. Queue100-128 retired verification,
   525-548 closed wrapper,496-523 exact shared reservation. API3854-3901
   captures current root and supplies its callback per call; retired record
   88-95 has no stored callback. Callback lifetime/routing verified by source
   review, not proved by this one-reader lifecycle model.
   Current source SHA256s: fact 3ec057c3f0b1cde37d88bd49b340af63881776efb468f06b7c738208ce20cad2;
   queue 7fea5d981dd21926b0acb40c7d55ad4a37be99d3ba17ef6c4c523d9d2e790f61;
   API 8f558f4c8402829152614e4d53f16ff1001bbafbe60e505e26d77f525bb5de38.
   Original fact whole2014line reading at3fe39269 plus complete current diff
   reviewed. Queue whole973line basis717357b5/hash73bfd9c4
   and API5355line basise42ba9de/hashffd7ec12 reused with verified CRLF blobs,
   complete diffs and current changed functions; not fresh whole-file reads.
   Original13configs/12properties retained. Buffer1/2 normalizes fixed8192
   initial or4096 closeout. New reason fact_summary_hash_byte_limit is exact;
   adaptive fact_digest_byte_limit and callback=None are outside this model.
   The helper now honors returned grants; these callers still grant exactly
   the request or None. SummaryHashGrant models the new adaptive handoff use;
   DestinationHandoffBudget models its retry/controller, neither covered here.
   Mode0 success,1 open,2 read,3 update,4 close,5 initial-only hexdigest error.
   Closeout skips Hex: views drop, credit refunded, digest object returned.
   Its hexdigest in caller1538-1542 and returned text are outside the model.
   Legacy field manual denotes initial manual pending or closeout propagated
   error; it does NOT claim the closeout API sets a manual-recovery flag.
   A fixed immutable input is represented by ordered indices1..Items.
   Short reads choose any positive count fitting buffer/remainder, EOF only
   at end. Hash update does not retain views. One reader, one finite peer,
   existing charge Base, shared mutex; no nested acquisition, so queue RLock
   and initial Lock have the same modeled exclusion. No condition/FIFO waits.
   Allocation succeeds; no OOM/BaseException/foreign exported views. Released
   standard memoryviews can remain in ordinary traceback frames without
   retaining buffer bytes. Native handle close is attempted, not guaranteed;
   file flag records context exit, not proof OS resource cleanup succeeds.
   Parsing/SQLite/strings/hex allocation/RSS/external writers and digest
   cryptographic correctness excluded. No historical-prefix/handoff/offline
   or callback-free budget guarantee. Weakly fair finite reader/peer steps
   and returning I/O imply completion, not successful admission or publication. *)
VARIABLES h, peer, charged, lock
vars == <<h,peer,charged,lock>>
Input == [i \in 1..Items |-> i]
Init ==
 /\ h=[pc |-> "acquire", held |-> 0, buffer |-> 0, window |-> FALSE,
        view |-> FALSE, file |-> FALSE, pos |-> 0, chunk |-> <<>>,
        hashed |-> <<>>, error |-> FALSE, digest |-> FALSE,
        eligible |-> FALSE, manual |-> FALSE, leases |-> 0,
        releases |-> 0, readBad |-> FALSE, request |-> 0]
 /\ peer=[pc |-> "acquire", held |-> 0]
 /\ charged=Base /\ lock=0
Acquire ==
 /\ h.pc="acquire" /\ lock=0
 /\ lock'=1 /\ h'=[h EXCEPT !.pc="reserve"]
 /\ UNCHANGED <<peer,charged>>
Reserve ==
 /\ h.pc="reserve" /\ lock=1 /\ lock'=0
 /\ IF charged+Buffer<=Capacity
       THEN /\ charged'=charged+Buffer
            /\ h'=[h EXCEPT !.pc="allocate", !.held=Buffer, !.leases=1]
       ELSE /\ charged'=charged
            /\ h'=[h EXCEPT !.pc="caller", !.error=TRUE]
 /\ UNCHANGED peer
Allocate ==
 /\ h.pc="allocate"
 /\ h'=[h EXCEPT !.pc="open", !.buffer=Buffer, !.window=TRUE]
 /\ UNCHANGED <<peer,charged,lock>>
Open ==
 /\ h.pc="open"
 /\ h'=[h EXCEPT !.pc=IF Mode=1 THEN "dropwindow" ELSE "read",
                  !.file=(Mode#1), !.error=(Mode=1)]
 /\ UNCHANGED <<peer,charged,lock>>
Read ==
 /\ h.pc="read"
 /\ IF Mode=2
       THEN h'=[h EXCEPT !.pc="close", !.error=TRUE,
                         !.request=Buffer, !.readBad=(h.held#Buffer)]
       ELSE IF h.pos=Items
       THEN h'=[h EXCEPT !.pc="close", !.request=Buffer,
                         !.readBad=(h.held#Buffer)]
       ELSE \E n \in 1..Buffer:
         /\ h.pos+n<=Items
         /\ h'=[h EXCEPT !.pc="hash", !.view=TRUE, !.pos=@+n,
                         !.chunk=[i \in 1..n |-> h.pos+i],
                         !.request=Buffer, !.readBad=(h.held#Buffer)]
 /\ UNCHANGED <<peer,charged,lock>>
Hash ==
 /\ h.pc="hash"
 /\ h'=[h EXCEPT !.pc="dropchunk", !.error=(Mode=3),
                  !.hashed=IF Mode=3 THEN @ ELSE @ \o h.chunk]
 /\ UNCHANGED <<peer,charged,lock>>
DropChunk ==
 /\ h.pc="dropchunk"
 /\ h'=[h EXCEPT !.pc=IF h.error THEN "close" ELSE "read",
                  !.view=FALSE, !.chunk= <<>>]
 /\ UNCHANGED <<peer,charged,lock>>
Close ==
 /\ h.pc="close"
 /\ h'=[h EXCEPT !.pc="dropwindow", !.file=FALSE,
                  !.error=(@ \/ Mode=4)]
 /\ UNCHANGED <<peer,charged,lock>>
DropWindow ==
 /\ h.pc="dropwindow"
 /\ h'=[h EXCEPT !.pc=IF h.error \/ Closeout THEN "acquireRelease" ELSE "hex",
                  !.buffer=0, !.window=FALSE]
 /\ UNCHANGED <<peer,charged,lock>>
Hex ==
 /\ h.pc="hex"
 /\ h'=[h EXCEPT !.pc="acquireRelease", !.digest=(Mode#5), !.error=(Mode=5)]
 /\ UNCHANGED <<peer,charged,lock>>
AcquireRelease ==
 /\ h.pc="acquireRelease" /\ lock=0
 /\ lock'=1 /\ h'=[h EXCEPT !.pc="release"]
 /\ UNCHANGED <<peer,charged>>
Release ==
 /\ h.pc="release" /\ lock=1 /\ lock'=0
 /\ charged'=charged-h.held
 /\ h'=[h EXCEPT !.pc="caller", !.held=0, !.releases=@+1,
                  !.digest=IF Closeout THEN ~h.error ELSE @]
 /\ UNCHANGED peer
Caller ==
 /\ h.pc="caller"
 /\ h'=[h EXCEPT !.pc="done", !.eligible=~h.error, !.manual=h.error]
 /\ UNCHANGED <<peer,charged,lock>>
PeerAcquire ==
 /\ peer.pc="acquire" /\ lock=0
 /\ lock'=2 /\ peer'=[peer EXCEPT !.pc="reserve"]
 /\ UNCHANGED <<h,charged>>
PeerReserve ==
 /\ peer.pc="reserve" /\ lock=2 /\ lock'=0
 /\ IF charged+Peer<=Capacity
       THEN /\ charged'=charged+Peer
            /\ peer'=[peer EXCEPT !.pc="done", !.held=Peer]
       ELSE /\ charged'=charged /\ peer'=[peer EXCEPT !.pc="done"]
 /\ UNCHANGED h
Reader == Acquire \/ Reserve \/ Allocate \/ Open \/ Read \/ Hash \/ DropChunk
          \/ Close \/ DropWindow \/ Hex \/ AcquireRelease \/ Release \/ Caller
PeerStep == PeerAcquire \/ PeerReserve
Next == Reader \/ PeerStep \/ (h.pc="done" /\ peer.pc="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Reader) /\ WF_vars(PeerStep)
TypeOK == /\ lock \in {0,1,2} /\ charged \in Nat /\ h.pos \in 0..Items
          /\ h.pc \in {"acquire","reserve","allocate","open","read","hash",
                       "dropchunk","close","dropwindow","hex","acquireRelease",
                       "release","caller","done"}
BudgetBound == charged<=Capacity
Conservation == charged=Base+h.held+peer.held
LiveOwned == (h.buffer>0 \/ h.window \/ h.view) => h.held=Buffer
ReadReserved == ~h.readBad
FixedBuffer == /\ h.buffer<=Buffer /\ h.request<=Buffer
OrderedHash == h.hashed=SubSeq(Input,1,Len(h.hashed))
NoFalseSuccess == h.eligible => /\ ~h.error /\ h.digest /\ h.hashed=Input
                                            /\ h.pos=Items
CleanDone == h.pc="done" => /\ h.buffer=0 /\ ~h.window /\ ~h.view /\ ~h.file /\ h.held=0
ReleaseOnce == /\ h.releases<=h.leases /\ h.leases<=1
               /\ (h.pc="done" => h.releases=h.leases)
FailurePending == (h.pc="done" /\ h.error) => (h.manual /\ ~h.eligible)
CloseoutRoute == Closeout => h.pc#"hex"
CloseoutReturnAfterRefund == (Closeout /\ h.digest) => h.releases=1 /\ h.held=0
Progress == <>(h.pc="done" /\ peer.pc="done")
Successful == h.pc="done" /\ h.eligible
Denied == h.pc="done" /\ h.leases=0
Failed == h.pc="done" /\ h.error /\ h.leases=1
ReadAtFull == h.pc="hash" /\ charged=Capacity
ShortRead == h.pc="hash" /\ Len(h.chunk)<Buffer
PeerPresent == peer.held>0 /\ h.held=Buffer
CloseFailed == h.pc="done" /\ Mode=4 /\ h.error
EmptySuccess == Successful /\ Items=0
=============================================================================

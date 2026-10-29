-------------------- MODULE InitialFactHashWorkspace --------------------
EXTENDS Naturals, Sequences
CONSTANTS Capacity, Base, Peer, Buffer, Items, Mode
ASSUME /\ Capacity \in Nat /\ Base \in 0..Capacity /\ Peer \in Nat
       /\ Buffer \in {1,2} /\ Items \in 0..5 /\ Mode \in 0..5
(* Source: changeover_candidate_resolution_fact.py _file_sha256, service
   callbacks repository.py 1552-1562, _reserve_csv_output 959-976,
   initial metadata try/catch 2215-2595. SHA256s are in agent findings.
   Mode 0 success,1 open,2 read,3 update,4 close,5 hexdigest failure.
   A fixed immutable input is represented by ordered indices 1..Items.
   Short successful reads choose any positive count fitting buffer/remainder.
   EOF only at end; hash update does not retain chunk views. One caller,
   one finite peer admission, shared non-reentrant mutex, no condition/FIFO.
   Abstract allocation succeeds; no OOM/BaseException/traceback retaining
   exported views. File-context exit is attempted on ordinary errors, not
   proof OS handle cleanup succeeds. Caller success means hash may enter
   metadata payload, NOT whole metadata publication correctness. Parsing,
   payload construction, hex string allocation, RSS and external writers
   are excluded. Base is pre-existing charge, never released by this reader.
   Progress requires weak fairness of finite reader and peer actions. *)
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
 /\ h'=[h EXCEPT !.pc=IF h.error THEN "acquireRelease" ELSE "hex",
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
 /\ h'=[h EXCEPT !.pc="caller", !.held=0, !.releases=@+1]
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

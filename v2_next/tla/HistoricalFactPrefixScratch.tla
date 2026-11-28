---------------- MODULE HistoricalFactPrefixScratch ----------------
EXTENDS Naturals, Sequences
CONSTANTS Capacity, Base, Peer, Buffer, Items, Mode
ASSUME /\ Capacity \in Nat /\ Base \in 0..Capacity /\ Peer \in Nat
       /\ Buffer \in {1,2} /\ Items \in {0,1,3,5} /\ Mode \in 0..11
(* Source spot_observation_queue.py whole993lines freshly read; SHA256
   c0aaac30eff09db642c3fe08fdc2bf66db5fb542f264a5aaec0813dad3155f61.
   Gates134-139, exact scratch141-145, open146, handle gate147-148,
   window149, target/read151-154, chunk/hash155-157, posthandle158-159,
   final path/digest160-162. Shared RLock495-523, wrapper580-591.
   Source snapshot size Items; stable prefix abstracted as ordered indices.
   Later appended bytes exist outside Items and are never requested.
   Buffer1/2 normalizes8192. Request=min(Buffer,Items), including zero.
   One synchronous reader, one finite peer, Base preowned; real exact reason
   fact_prefix_hash_byte_limit (adaptive writer digest is a different reason).
   Explicit mutex; no nested acquisition/CV/FIFO/consumer protocol here.
   Modes:0 normal;1 prepath;2 open;3 first fstat;4 read;5 hash;6 zero-read
   truncation;7 last fstat;8 close;9 final path;10 digest;11 unclosed generation.
   Gate faults represent selected observed mismatches/errors, not a theorem
   that every mutation is detectable. Same-identity writes or changes after
   last path stat are excluded. Digest equality abstracts captured-content
   comparison; cryptographic correctness/collision resistance not proved.
   I/O returns; allocation succeeds; ordinary exceptions unwind nested with
   statements. No OOM/BaseException/hostile callback/foreign exported views.
   Released standard memoryviews may remain in tracebacks but retain no data.
   file flag denotes context exit attempt, not guaranteed native handle close.
   No CSV/parser/SQLite/Path/string/RSS/returnedhex or offline/defaultNone
   budget claims. Current root callback capture/lifetime is source/native
   checked separately. WF finite reader/peer implies return, not admission.
   No resource-producing operation runs under lock in this abstraction;
   scalar ledger bookkeeping succeeds and always unlocks. *)
VARIABLES h, peer, charged, lock
vars == <<h,peer,charged,lock>>
Min(a,b) == IF a<b THEN a ELSE b
Scratch == Min(Buffer,Items)
Input == [i \in 1..Items |-> i]
Init == /\ h=[pc |-> "pre", held |-> 0, bytes |-> 0, window |-> FALSE,
              target |-> FALSE, chunk |-> <<>>, file |-> FALSE, opened |-> FALSE,
              pos |-> 0, hashed |-> <<>>, request |-> 0, limit |-> 0,
              error |-> FALSE, reported |-> FALSE, verified |-> FALSE,
              first |-> FALSE, last |-> FALSE, path |-> FALSE,
              leases |-> 0, releases |-> 0, usedWithoutLease |-> FALSE]
        /\ peer=[pc |-> "acquire", held |-> 0]
        /\ charged=Base /\ lock=0
Pre == /\ h.pc="pre"
       /\ h'=[h EXCEPT !.pc=IF Mode \in {1,11} THEN "finish" ELSE "acquire",
                        !.error=(Mode \in {1,11})]
       /\ UNCHANGED <<peer,charged,lock>>
Acquire == /\ h.pc="acquire" /\ lock=0
           /\ lock'=1 /\ h'=[h EXCEPT !.pc="reserve"]
           /\ UNCHANGED <<peer,charged>>
Reserve == /\ h.pc="reserve" /\ lock=1 /\ lock'=0
           /\ IF charged+Scratch<=Capacity
              THEN /\ charged'=charged+Scratch
                   /\ h'=[h EXCEPT !.pc="open", !.held=Scratch, !.leases=1]
              ELSE /\ charged'=charged
                   /\ h'=[h EXCEPT !.pc="finish", !.error=TRUE]
           /\ UNCHANGED peer
Open == /\ h.pc="open"
        /\ h'=[h EXCEPT !.pc=IF Mode=2 THEN "acquireRelease" ELSE "first",
                         !.file=(Mode#2), !.opened=TRUE, !.error=(Mode=2),
                         !.usedWithoutLease=(h.leases#1 \/ h.held#Scratch)]
        /\ UNCHANGED <<peer,charged,lock>>
First == /\ h.pc="first"
         /\ h'=[h EXCEPT !.pc=IF Mode=3 THEN "close" ELSE "allocate",
                          !.first=(Mode#3), !.error=(Mode=3)]
         /\ UNCHANGED <<peer,charged,lock>>
Allocate == /\ h.pc="allocate"
            /\ h'=[h EXCEPT !.pc="target", !.bytes=Scratch, !.window=TRUE]
            /\ UNCHANGED <<peer,charged,lock>>
Target == /\ h.pc="target"
          /\ h'=[h EXCEPT !.pc=IF h.pos=Items THEN "dropwindow" ELSE "read",
                           !.target=(h.pos#Items), !.request=Min(Scratch,Items-h.pos),
                           !.limit=Items-h.pos]
          /\ UNCHANGED <<peer,charged,lock>>
Read == /\ h.pc="read"
        /\ IF Mode \in {4,6}
              THEN h'=[h EXCEPT !.pc="dropviews", !.error=TRUE]
              ELSE \E n \in 1..h.request:
                     h'=[h EXCEPT !.pc="hash", !.pos=@+n,
                                  !.chunk=[i \in 1..n |-> h.pos+i]]
        /\ UNCHANGED <<peer,charged,lock>>
Hash == /\ h.pc="hash"
        /\ h'=[h EXCEPT !.pc="dropviews", !.error=(Mode=5),
                         !.hashed=IF Mode=5 THEN @ ELSE @ \o h.chunk]
        /\ UNCHANGED <<peer,charged,lock>>
DropViews == /\ h.pc="dropviews"
             /\ h'=[h EXCEPT !.pc=IF h.error THEN "dropwindow" ELSE "target",
                              !.target=FALSE, !.chunk= <<>>]
             /\ UNCHANGED <<peer,charged,lock>>
DropWindow == /\ h.pc="dropwindow"
              /\ h'=[h EXCEPT !.pc=IF h.error THEN "close" ELSE "last",
                               !.bytes=0, !.window=FALSE]
              /\ UNCHANGED <<peer,charged,lock>>
Last == /\ h.pc="last"
        /\ h'=[h EXCEPT !.pc="close", !.last=(Mode#7), !.error=(Mode=7)]
        /\ UNCHANGED <<peer,charged,lock>>
Close == /\ h.pc="close"
         /\ h'=[h EXCEPT !.pc="acquireRelease", !.file=FALSE,
                          !.error=(@ \/ Mode=8)]
         /\ UNCHANGED <<peer,charged,lock>>
AcquireRelease == /\ h.pc="acquireRelease" /\ lock=0
                  /\ lock'=1 /\ h'=[h EXCEPT !.pc="release"]
                  /\ UNCHANGED <<peer,charged>>
Release == /\ h.pc="release" /\ lock=1 /\ lock'=0
           /\ charged'=charged-h.held
           /\ h'=[h EXCEPT !.pc=IF h.error THEN "finish" ELSE "final",
                            !.held=0, !.releases=@+1]
           /\ UNCHANGED peer
Final == /\ h.pc="final"
         /\ h'=[h EXCEPT !.pc="finish", !.path=(Mode#9),
                          !.error=(Mode \in {9,10})]
         /\ UNCHANGED <<peer,charged,lock>>
Finish == /\ h.pc="finish"
          /\ h'=[h EXCEPT !.pc="done", !.verified=~h.error, !.reported=h.error]
          /\ UNCHANGED <<peer,charged,lock>>
PeerAcquire == /\ peer.pc="acquire" /\ lock=0
               /\ lock'=2 /\ peer'=[peer EXCEPT !.pc="reserve"]
               /\ UNCHANGED <<h,charged>>
PeerReserve == /\ peer.pc="reserve" /\ lock=2 /\ lock'=0
               /\ IF charged+Peer<=Capacity
                  THEN /\ charged'=charged+Peer
                       /\ peer'=[peer EXCEPT !.pc="done", !.held=Peer]
                  ELSE /\ charged'=charged /\ peer'=[peer EXCEPT !.pc="done"]
               /\ UNCHANGED h
Reader == Pre \/ Acquire \/ Reserve \/ Open \/ First \/ Allocate \/ Target
          \/ Read \/ Hash \/ DropViews \/ DropWindow \/ Last \/ Close
          \/ AcquireRelease \/ Release \/ Final \/ Finish
PeerStep == PeerAcquire \/ PeerReserve
Next == Reader \/ PeerStep \/ (h.pc="done" /\ peer.pc="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Reader) /\ WF_vars(PeerStep)
TypeOK == lock \in {0,1,2} /\ charged \in Nat /\ h.pos \in 0..Items
BudgetBound == charged<=Capacity
Conservation == charged=Base+h.held+peer.held
LiveOwned == (h.window \/ h.target \/ Len(h.chunk)>0) => h.leases=1 /\ h.held=Scratch
AdmissionBeforeUse == ~h.usedWithoutLease
PrefixExtent == /\ h.bytes<=Scratch /\ h.request<=Scratch /\ h.request<=h.limit
                /\ h.pos<=Items
OrderedHash == h.hashed=SubSeq(Input,1,Len(h.hashed))
NoFalseVerify == h.verified => /\ ~h.error /\ Mode=0 /\ h.hashed=Input
                               /\ h.first /\ h.last /\ h.path
CleanDone == h.pc="done" => /\ h.bytes=0 /\ ~h.window /\ ~h.target
                            /\ h.chunk= <<>> /\ ~h.file /\ h.held=0
ReleaseOnce == /\ h.releases<=h.leases /\ h.leases<=1
               /\ (h.pc="done" => h.releases=h.leases)
ErrorReported == (h.pc="done" /\ h.error) => h.reported /\ ~h.verified
GateOrder == (h.window => h.first) /\ (h.pc="final" => h.releases=1 /\ h.last)
Progress == <>(h.pc="done" /\ peer.pc="done")
Successful == h.pc="done" /\ h.verified
Denied == h.pc="done" /\ h.leases=0 /\ Mode=0
EmptyFull == Successful /\ Items=0 /\ Base=Capacity
Failed == h.pc="done" /\ h.error /\ h.leases=1
PeerOverlap == peer.held>0 /\ h.window
ShortRead == h.pc="hash" /\ Len(h.chunk)<h.request
FirstMismatch == Failed /\ Mode=3 /\ ~h.first
LastMismatch == Failed /\ Mode=7 /\ ~h.last
FinalMismatch == Failed /\ Mode=9 /\ ~h.path
Truncated == Failed /\ Mode=6 /\ h.pos<Items
====================================================================

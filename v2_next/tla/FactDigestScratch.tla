-------------------------- MODULE FactDigestScratch --------------------------
EXTENDS Naturals, Sequences
(* Runtime own reservation OR borrowed CSV-credit helper path.
   fact.py = backend/FacilityData/spot_observation_fact.py:
   _read_manifest_digest1211-1237, _extend_manifest_digest1239-1259,
   initial caller1137, _finish_fact_append556-562, chunk constant53.
   queue.py = backend/FacilityData/spot_observation_queue.py: shared RLock185,
   reserve/check/charge 478-497, finally release499-505, competing admission294-344.
   Runtime factory spot_api.py288 defers initial I/O; queue.py847-851 binds its
   callback before ensure. Eager standalone/unbound writers and caller treatment
   of budget denial are outside THIS helper model; see QueueFactInitialization.
   One reader, one bounded competing admission/release, Base pre-existing bytes
   (including enclosing output/recovery reservations) never disappear implicitly.
   Credit models reserved_scratch: zero takes the existing shared reservation;
   positive credit lends min(Scratch,Credit) through nullcontext without a new
   charge or budget return. Credit<=Base is a CALLER CONTRACT: it is already
   charged inside the live CSV workspace, its prior encoder/append-file buffers
   have been released, and nobody reuses/returns it before this helper returns.
   This model verifies helper borrowing/cleanup under that contract, not the
   caller's CSV phase ordering or exact _csv_output_reservation arithmetic.
   FactAppendDigest owns those caller phases; _read_pending_fact's borrowed
   read and FactRecoveryScratch's idle protocol are separate targets.
   The peer abstracts one aggregate budget charge/release; it does not encode
   producer serialization's 2x peak -> retained-payload lifecycle. The separate
   QueueFactInitialization model covers that producer admission boundary.
   Positive free capacity grants min(Scratch, available) under the shared lock;
   a positive request with no free byte is denied before any allocation. Zero
   requests succeed even at zero capacity and do not read. The granted size,
   not the requested Scratch, fixes the one reusable allocation/read window.
   Each lock check/update is atomic; unlocked allocation/read/hash/cleanup phases
   admit interleavings. Python with/finally unlock and view release are modeled,
   not proven. Under the lock, integer counter updates, stage dict creation and
   setdefault must not fail after charge; denial raises before charge. No exit
   or longjmp exists here. Lock-body bookkeeping allocations must not fail;
   no exception is injected into that excluded callback-internal region.
   One reusable bytearray is owned through root/target/chunk views; hash.update
   retains no view. A successful read returns1..requested; zero or exceptions
   exit via cleanup. Short reads change consumed exactly once, after hash.
   Byte indices stand for content/order, not SHA256 cryptographic correctness.
   Hash failure result is unusable; partial internal digest mutation is excluded.
   File size is stable/nonnegative, source identity separately checked by callers.
   Units are abstract bytes; small0..5 instances do not prove every integer size,
   Python object overhead, allocator/RSS retention, other unbudgeted read paths,
   OS I/O termination, None-returning standalone callbacks, non-digest exact-size
   reservations, or queue initialization/retry lifecycle. No condition wait,
   next/close API, worker pool or arithmetic involving modulo belongs here.
   No stop check exists inside this helper: an already-started read finishes or
   errors before its caller can finish stopping; ReaderReturns covers both
   ownership modes under I/O-return assumptions, not cancellation latency.
   WF assumes caller
   and lock-holder progress plus modeled I/O returns; no whole-app time bound.
*)
CONSTANTS Budget, Base, Size, Chunk, PeerSize, Credit
VARIABLES r, peer, charged, lock
vars == <<r, peer, charged, lock>>
Min(a,b) == IF a < b THEN a ELSE b
Scratch == Min(Chunk, Size)
Prefix(n) == [i \in 1..n |-> i]
ReaderPhases == {"select", "borrow", "borrowReturn", "reserve", "reserveLocked", "unlockReserve", "allocate",
                 "target", "read", "hash", "advance", "cleanupViews",
                 "cleanupRoot", "release", "releaseLocked", "unlockReturn", "done"}
Init ==
    /\ r = [pc |-> "select", reserved |-> 0, borrowed |-> 0, granted |-> 0, available |-> 0,
             checked |-> FALSE, buffer |-> 0,
             window |-> FALSE, target |-> FALSE, chunk |-> FALSE,
             remaining |-> Size, consumed |-> 0, request |-> 0, count |-> 0,
             hashed |-> <<>>, error |-> "none", allocations |-> 0]
    /\ peer = [pc |-> "admit", bytes |-> 0]
    /\ charged = Base /\ lock = "free"

SelectMode == /\ r.pc = "select"
              /\ r' = [r EXCEPT !.pc = IF Credit > 0 THEN "borrow" ELSE "reserve"]
              /\ UNCHANGED <<peer, charged, lock>>
Borrow == /\ r.pc = "borrow"
          /\ r' = [r EXCEPT !.borrowed = Min(Scratch,Credit), !.granted = Min(Scratch,Credit),
                   !.available = Credit, !.checked = TRUE, !.pc = "allocate"]
          /\ UNCHANGED <<peer, charged, lock>>
ReserveLock == /\ r.pc = "reserve" /\ lock = "free"
               /\ lock' = "reader" /\ r' = [r EXCEPT !.pc = "reserveLocked"]
               /\ UNCHANGED <<peer, charged>>
Reserve ==
    /\ r.pc = "reserveLocked" /\ lock = "reader"
    /\ IF Scratch = 0 \/ Budget - charged > 0
          THEN /\ charged' = charged + Min(Scratch, Budget - charged)
               /\ r' = [r EXCEPT !.reserved = Min(Scratch, Budget - charged),
                        !.granted = Min(Scratch, Budget - charged),
                        !.available = Budget - charged, !.checked = TRUE, !.pc = "unlockReserve"]
          ELSE /\ charged' = charged
               /\ r' = [r EXCEPT !.error = "denied", !.available = Budget - charged,
                        !.checked = TRUE, !.pc = "unlockReserve"]
    /\ UNCHANGED <<peer, lock>>
UnlockReserve == /\ r.pc = "unlockReserve"
                 /\ lock' = "free"
                 /\ r' = [r EXCEPT !.pc = IF r.error = "denied" THEN "done" ELSE "allocate"]
                 /\ UNCHANGED <<peer, charged>>
Allocate == /\ r.pc = "allocate"
            /\ r' = [r EXCEPT !.buffer = r.granted, !.window = TRUE,
                     !.allocations = @ + 1, !.pc = "target"]
            /\ UNCHANGED <<peer, charged, lock>>
Target == /\ r.pc = "target"
          /\ r' = IF r.remaining = 0 THEN [r EXCEPT !.pc = "cleanupViews"]
                  ELSE [r EXCEPT !.target = TRUE, !.request = Min(r.granted,r.remaining), !.pc = "read"]
          /\ UNCHANGED <<peer, charged, lock>>
Read == /\ r.pc = "read"
        /\ \E n \in 1..r.request: r' = [r EXCEPT !.count = n, !.pc = "hash"]
        /\ UNCHANGED <<peer, charged, lock>>
Hash == /\ r.pc = "hash"
        /\ r' = [r EXCEPT !.chunk = TRUE,
                 !.hashed = @ \o [i \in 1..r.count |-> r.consumed + i], !.pc = "advance"]
        /\ UNCHANGED <<peer, charged, lock>>
Advance == /\ r.pc = "advance"
           /\ r' = [r EXCEPT !.consumed = @ + r.count, !.remaining = @ - r.count,
                    !.chunk = FALSE, !.target = FALSE, !.pc = "target"]
           /\ UNCHANGED <<peer, charged, lock>>
Fail == /\ (r.pc \in {"allocate", "read", "hash"} \/ (r.pc = "target" /\ r.remaining > 0))
        /\ r' = [r EXCEPT !.error = IF r.pc = "read" THEN "read_or_eof" ELSE "allocation_or_hash",
                 !.pc = "cleanupViews"]
        /\ UNCHANGED <<peer, charged, lock>>
CleanupViews == /\ r.pc = "cleanupViews"
                /\ r' = [r EXCEPT !.chunk = FALSE, !.target = FALSE, !.pc = "cleanupRoot"]
                /\ UNCHANGED <<peer, charged, lock>>
CleanupRoot == /\ r.pc = "cleanupRoot"
               /\ r' = [r EXCEPT !.window = FALSE, !.buffer = 0,
                        !.pc = IF Credit > 0 THEN "borrowReturn" ELSE "release"]
               /\ UNCHANGED <<peer, charged, lock>>
BorrowReturn == /\ r.pc = "borrowReturn"
                /\ r' = [r EXCEPT !.borrowed = 0, !.pc = "done"]
                /\ UNCHANGED <<peer, charged, lock>>
ReleaseLock == /\ r.pc = "release" /\ lock = "free"
               /\ lock' = "reader" /\ r' = [r EXCEPT !.pc = "releaseLocked"]
               /\ UNCHANGED <<peer, charged>>
Release == /\ r.pc = "releaseLocked" /\ lock = "reader"
           /\ charged' = charged - r.reserved
           /\ r' = [r EXCEPT !.reserved = 0, !.pc = "unlockReturn"]
           /\ UNCHANGED <<peer, lock>>
UnlockReturn == /\ r.pc = "unlockReturn" /\ lock' = "free"
                /\ r' = [r EXCEPT !.pc = "done"] /\ UNCHANGED <<peer, charged>>
Reader == SelectMode \/ Borrow \/ BorrowReturn \/ ReserveLock \/ Reserve \/ UnlockReserve \/ Allocate \/ Target \/ Read
          \/ Hash \/ Advance \/ Fail \/ CleanupViews \/ CleanupRoot
          \/ ReleaseLock \/ Release \/ UnlockReturn

PeerLock == /\ peer.pc \in {"admit", "release"} /\ lock = "free"
            /\ lock' = "peer" /\ peer' = [peer EXCEPT !.pc = IF @ = "admit" THEN "admitLocked" ELSE "releaseLocked"]
            /\ UNCHANGED <<r, charged>>
PeerAdmit == /\ peer.pc = "admitLocked" /\ lock = "peer"
             /\ LET amount == IF charged + PeerSize <= Budget THEN PeerSize ELSE 0 IN
                  /\ charged' = charged + amount
                  /\ peer' = [peer EXCEPT !.bytes = amount, !.pc = "release"]
             /\ lock' = "free" /\ UNCHANGED r
PeerRelease == /\ peer.pc = "releaseLocked" /\ lock = "peer"
               /\ charged' = charged - peer.bytes
               /\ peer' = [peer EXCEPT !.bytes = 0, !.pc = "done"]
               /\ lock' = "free" /\ UNCHANGED r
Peer == PeerLock \/ PeerAdmit \/ PeerRelease
Terminal == /\ r.pc = "done" /\ peer.pc = "done" /\ UNCHANGED vars
Next == Reader \/ Peer \/ Terminal
Spec == Init /\ [][Next]_vars /\ WF_vars(Reader) /\ WF_vars(Peer)

TypeOK == /\ r.pc \in ReaderPhases /\ lock \in {"free", "reader", "peer"}
          /\ r.reserved \in Nat /\ r.buffer \in Nat /\ charged \in Nat
          /\ r.borrowed \in Nat
          /\ r.granted \in 0..Scratch /\ r.available \in 0..Budget
          /\ r.checked \in BOOLEAN /\ peer.bytes \in 0..PeerSize
          /\ r.remaining \in 0..Size /\ r.consumed \in 0..Size
          /\ r.allocations \in 0..1
GrantPolicy == r.checked =>
                 IF Credit > 0
                   THEN r.granted = Min(Scratch,Credit) /\ r.error # "denied"
                 ELSE IF Scratch = 0 \/ r.available > 0
                   THEN r.granted = Min(Scratch, r.available) /\ r.error # "denied"
                   ELSE r.granted = 0 /\ r.error = "denied"
ReservationMode == /\ (Credit > 0 => r.reserved = 0 /\ r.error # "denied"
                         /\ r.pc \notin {"reserve","reserveLocked","unlockReserve","release","releaseLocked","unlockReturn"})
                   /\ (Credit = 0 => r.borrowed = 0 /\ r.pc \notin {"borrow","borrowReturn"})
                   /\ (r.pc = "allocate" => r.checked)
BorrowCoverage == r.borrowed <= Credit /\ Credit <= Base
MemoryCovered == /\ r.buffer <= r.reserved + r.borrowed
                 /\ ((r.window \/ r.target \/ r.chunk) => r.buffer = r.granted)
ReadExtent == r.pc = "read" => r.remaining > 0 /\ r.request > 0
               /\ r.request <= r.remaining /\ r.request <= r.buffer
AggregateBudget == /\ charged = Base + peer.bytes + r.reserved /\ charged <= Budget
DeniedNoAllocation == r.error = "denied" => r.allocations = 0 /\ r.buffer = 0 /\ r.reserved = 0
ReadAccounting == /\ r.remaining + r.consumed = Size
                  /\ r.hashed = Prefix(Len(r.hashed))
                  /\ Len(r.hashed) = r.consumed + (IF r.pc = "advance" THEN r.count ELSE 0)
                  /\ (r.pc = "done" /\ r.error = "none" => r.hashed = Prefix(Size) /\ r.remaining = 0)
CleanupOrder == r.pc \in {"borrowReturn", "release", "releaseLocked", "unlockReturn", "done"} =>
                  r.buffer = 0 /\ ~r.window /\ ~r.target /\ ~r.chunk
NoLeaks == r.pc = "done" => r.reserved = 0 /\ r.borrowed = 0 /\ r.buffer = 0
           /\ ~r.window /\ ~r.target /\ ~r.chunk /\ lock # "reader"
ReaderReturns == <> (r.pc = "done")

EmptySuccess == r.pc = "done" /\ Size = 0 /\ r.error = "none"
Denied == r.pc = "done" /\ r.error = "denied"
ShortRead == r.pc = "hash" /\ r.count < r.request
PeerWithScratch == peer.bytes > 0 /\ r.buffer > 0
ReadErrorClean == r.pc = "done" /\ r.error = "read_or_eof"
SuccessfulDigest == r.pc = "done" /\ r.error = "none" /\ Size > 0
PartialGrant == r.pc = "allocate" /\ r.granted > 0 /\ r.granted < Scratch
PartialSuccess == SuccessfulDigest /\ r.granted < Scratch
FullGrant == r.pc = "allocate" /\ r.granted = Scratch /\ Scratch > 0
AllocationErrorClean == r.pc = "done" /\ r.error = "allocation_or_hash" /\ r.allocations = 0
BorrowedAtFull == Credit > 0 /\ charged = Budget /\ r.pc = "read"
BorrowedSuccess == Credit > 0 /\ SuccessfulDigest
BorrowedReadError == Credit > 0 /\ ReadErrorClean
BorrowedAllocationError == Credit > 0 /\ AllocationErrorClean
=============================================================================

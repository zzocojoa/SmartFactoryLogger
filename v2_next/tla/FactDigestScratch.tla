-------------------------- MODULE FactDigestScratch --------------------------
EXTENDS Naturals, Sequences
(* Bound callback path ONLY. fact.py = backend/FacilityData/spot_observation_fact.py:
   _read_manifest_digest 1192-1210, callers 1117-1118 and 1220-1222, chunk constant53.
   queue.py = backend/FacilityData/spot_observation_queue.py: shared RLock185,
   reserve/check/charge 478-490, finally release493-499, competing admission294-344.
   Runtime factory spot_api.py288 defers initial I/O; queue.py839-844 binds its
   callback before ensure. Eager standalone/unbound writers and caller treatment
   of budget denial are outside THIS helper model; see QueueFactInitialization.
   One reader, one bounded competing admission/release, Base pre-existing bytes
   (including enclosing output/recovery reservations) never disappear implicitly.
   Each lock check/update is atomic; unlocked allocation/read/hash/cleanup phases
   admit interleavings. Python with/finally unlock and view release are modeled,
   not proven. Lock-body bookkeeping allocations must not fail after charge;
   no exception is injected into that excluded callback-internal region.
   One reusable bytearray is owned through root/target/chunk views; hash.update
   retains no view. A successful read returns1..requested; zero or exceptions
   exit via cleanup. Short reads change consumed exactly once, after hash.
   Byte indices stand for content/order, not SHA256 cryptographic correctness.
   Hash failure result is unusable; partial internal digest mutation is excluded.
   File size is stable/nonnegative, source identity separately checked by callers.
   Units are abstract bytes; small0..5 instances do not prove every integer size,
   Python object overhead, allocator/RSS retention, other unbudgeted read paths,
   OS I/O termination, or queue initialization/retry lifecycle. WF assumes caller
   and lock-holder progress plus modeled I/O returns; no whole-app time bound.
*)
CONSTANTS Budget, Base, Size, Chunk, PeerSize
VARIABLES r, peer, charged, lock
vars == <<r, peer, charged, lock>>
Min(a,b) == IF a < b THEN a ELSE b
Scratch == Min(Chunk, Size)
Prefix(n) == [i \in 1..n |-> i]
ReaderPhases == {"reserve", "reserveLocked", "unlockReserve", "allocate",
                 "target", "read", "hash", "advance", "cleanupViews",
                 "cleanupRoot", "release", "releaseLocked", "unlockReturn", "done"}
Init ==
    /\ r = [pc |-> "reserve", reserved |-> 0, buffer |-> 0,
             window |-> FALSE, target |-> FALSE, chunk |-> FALSE,
             remaining |-> Size, consumed |-> 0, request |-> 0, count |-> 0,
             hashed |-> <<>>, error |-> "none", allocations |-> 0]
    /\ peer = [pc |-> "admit", bytes |-> 0]
    /\ charged = Base /\ lock = "free"

ReserveLock == /\ r.pc = "reserve" /\ lock = "free"
               /\ lock' = "reader" /\ r' = [r EXCEPT !.pc = "reserveLocked"]
               /\ UNCHANGED <<peer, charged>>
Reserve ==
    /\ r.pc = "reserveLocked" /\ lock = "reader"
    /\ IF charged + Scratch <= Budget
          THEN /\ charged' = charged + Scratch
               /\ r' = [r EXCEPT !.reserved = Scratch, !.pc = "unlockReserve"]
          ELSE /\ charged' = charged
               /\ r' = [r EXCEPT !.error = "denied", !.pc = "unlockReserve"]
    /\ UNCHANGED <<peer, lock>>
UnlockReserve == /\ r.pc = "unlockReserve"
                 /\ lock' = "free"
                 /\ r' = [r EXCEPT !.pc = IF r.error = "denied" THEN "done" ELSE "allocate"]
                 /\ UNCHANGED <<peer, charged>>
Allocate == /\ r.pc = "allocate"
            /\ r' = [r EXCEPT !.buffer = Scratch, !.window = TRUE,
                     !.allocations = @ + 1, !.pc = "target"]
            /\ UNCHANGED <<peer, charged, lock>>
Target == /\ r.pc = "target"
          /\ r' = IF r.remaining = 0 THEN [r EXCEPT !.pc = "cleanupViews"]
                  ELSE [r EXCEPT !.target = TRUE, !.request = Min(Scratch,r.remaining), !.pc = "read"]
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
Fail == /\ r.pc \in {"allocate", "read", "hash"} \/ (r.pc = "target" /\ r.remaining > 0)
        /\ r' = [r EXCEPT !.error = IF r.pc = "read" THEN "read_or_eof" ELSE "allocation_or_hash",
                 !.pc = "cleanupViews"]
        /\ UNCHANGED <<peer, charged, lock>>
CleanupViews == /\ r.pc = "cleanupViews"
                /\ r' = [r EXCEPT !.chunk = FALSE, !.target = FALSE, !.pc = "cleanupRoot"]
                /\ UNCHANGED <<peer, charged, lock>>
CleanupRoot == /\ r.pc = "cleanupRoot"
               /\ r' = [r EXCEPT !.window = FALSE, !.buffer = 0, !.pc = "release"]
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
Reader == ReserveLock \/ Reserve \/ UnlockReserve \/ Allocate \/ Target \/ Read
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
          /\ r.remaining \in 0..Size /\ r.consumed \in 0..Size
          /\ r.allocations \in 0..1
MemoryCovered == /\ r.buffer <= r.reserved
                 /\ ((r.window \/ r.target \/ r.chunk) => r.buffer = Scratch)
                 /\ (r.pc = "read" => r.request <= r.remaining /\ r.request <= r.buffer)
AggregateBudget == /\ charged = Base + peer.bytes + r.reserved /\ charged <= Budget
DeniedNoAllocation == r.error = "denied" => r.allocations = 0 /\ r.buffer = 0 /\ r.reserved = 0
ReadAccounting == /\ r.remaining + r.consumed = Size
                  /\ r.hashed = Prefix(Len(r.hashed))
                  /\ (r.pc = "done" /\ r.error = "none" => r.hashed = Prefix(Size) /\ r.remaining = 0)
NoLeaks == r.pc = "done" => r.reserved = 0 /\ r.buffer = 0
           /\ ~r.window /\ ~r.target /\ ~r.chunk /\ lock # "reader"
ReaderReturns == <> (r.pc = "done")

EmptySuccess == r.pc = "done" /\ Size = 0 /\ r.error = "none"
Denied == r.pc = "done" /\ r.error = "denied"
ShortRead == r.pc = "hash" /\ r.count < r.request
PeerWithScratch == peer.bytes > 0 /\ r.buffer > 0
ReadErrorClean == r.pc = "done" /\ r.error = "read_or_eof"
SuccessfulDigest == r.pc = "done" /\ r.error = "none" /\ Size > 0
=============================================================================

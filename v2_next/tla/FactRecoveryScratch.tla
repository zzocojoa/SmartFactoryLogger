-------------------------- MODULE FactRecoveryScratch --------------------------
EXTENDS Naturals, Sequences
(* Source: backend/FacilityData/spot_observation_fact.py477-552 (reservation,
   prefix/tail read/hash, closed-file identity, exception/finally cleanup), and
   spot_observation_queue.py478-505 (shared reservation), 640-684 (probe/backoff),
   740-785 and887-912 (idle recovery, stop gates). Both entire files reviewed.
   One recovery owner; one peer starts with PeerBytes and may return them under
   the same lock. Base models other/nested charges and never disappears. Peer
   is one aggregate charge/release, not a producer serialization/queue model.
   An enclosing CSV reservation is only Base: its exact io.DEFAULT_BUFFER_SIZE
   coverage and conservative double reservation/false-denial boundary are NOT
   checked. Subsequent outer r+b access and spool writes are not modeled here.
   Lock check+charge is atomic; open/read/hash/advance/close/cleanup are separate
   unlocked phases. With/finally unlock is assumed; under-lock integer updates,
   stage dict allocation/setdefault and bookkeeping must not fail after charge.
   No longjmp/exit or condition-variable wait belongs to this helper.
   Scratch = min(Chunk,max(prefix,tail)); tail may be absent. Each read owns one
   bytes block, released before the next read and before reservation return.
   Byte indices stand for hash input order, not cryptographic correctness.
   Fault is one optional injected read/hash OSError, read EOF RuntimeError,
   identity/prefix/tail/post
   RuntimeError, or close OSError leaving the handle unresolved. Prefix/tail
   equality and identity checks are abstract outcomes; metadata ABA, external
   concurrent changes invisible to those checks, arbitrary callbacks, parser,
   RSS, buffered I/O internals, arbitrary MemoryError/hash exception classes,
   full spool/queue lifecycle are not proved.
   Uncertain close retains handle ownership, sets writerManual; the outer probe
   initially sees OSError before its own r+b open, so schedules one retry. That
   retry sees writerManual and propagates RuntimeError to queueManual. We never
   claim this unresolved handle is closed. Scratch is still released in finally.
   Due-time waiting abstracts finite exponential backoff, not elapsed seconds;
   a fair Tick eventually makes it due. Stop does not cancel an in-flight read,
   but gates the next probe. I/O and hash calls return. Weak fairness means
   continuously enabled owner/peer/timer work runs. Progress is conditional on
   peer release and positive eventual free capacity (or zero requested bytes).
   Lock starvation before peer release is not hidden by strong fairness.
   Inputs in the matrix are small integer bytes0..5; not an all-size proof.
   One episode ends after success/manual/stop; later application work excluded.
*)
CONSTANTS Budget, Base, PeerBytes, PrefixSize, TailSize, Chunk, Present, Fault
Min(a,b) == IF a < b THEN a ELSE b
Max(a,b) == IF a > b THEN a ELSE b
Scratch == Min(Chunk, Max(PrefixSize,TailSize))
Total == PrefixSize + IF Present THEN TailSize ELSE 0
Bytes(n) == [i \in 1..n |-> i]
VARIABLES r, peer, charged, lock, stop, original
vars == <<r, peer, charged, lock, stop, original>>
Phases == {"idle","reserve","reserveLocked","unlock","open","read","hash",
           "advance","prefixCheck","verify","close","postCheck","cleanup","release",
           "releaseLocked","publish","done"}
Remaining == (IF r.part = "prefix" THEN PrefixSize ELSE Total) - r.pos
Init == /\ r = [pc |-> "idle", due |-> "ready", reserved |-> 0, grant |-> 0,
                available |-> 0, checked |-> FALSE, block |-> 0, handle |-> FALSE,
                part |-> "prefix", pos |-> 0, hashed |-> <<>>, error |-> "none",
                writerManual |-> FALSE, queueManual |-> FALSE, verified |-> FALSE,
                faultUsed |-> FALSE, deniedSeen |-> FALSE, matched |-> TRUE]
        /\ peer = PeerBytes /\ charged = Base + PeerBytes /\ lock = "free"
        /\ stop = FALSE /\ original = Bytes(Total)
Start == /\ r.pc = "idle" /\ r.due = "ready" /\ ~stop
         /\ r' = [r EXCEPT !.pc = IF r.writerManual THEN "publish" ELSE "reserve",
                  !.error = IF r.writerManual THEN "runtime" ELSE "none",
                  !.part = "prefix", !.pos = 0, !.hashed = <<>>, !.checked = FALSE]
         /\ UNCHANGED <<peer,charged,lock,stop,original>>
ReserveLock == /\ r.pc = "reserve" /\ lock = "free"
               /\ lock' = "owner" /\ r' = [r EXCEPT !.pc = "reserveLocked"]
               /\ UNCHANGED <<peer,charged,stop,original>>
Reserve == /\ r.pc = "reserveLocked" /\ lock = "owner"
           /\ LET grant == Min(Scratch,Budget-charged) IN
               IF Scratch = 0 \/ Budget > charged
                 THEN /\ charged' = charged + grant
                      /\ r' = [r EXCEPT !.reserved = grant, !.grant = grant,
                               !.available = Budget-charged, !.checked = TRUE, !.pc = "unlock"]
                 ELSE /\ charged' = charged
                      /\ r' = [r EXCEPT !.error = "denied", !.grant = 0,
                               !.available = Budget-charged, !.checked = TRUE,
                               !.deniedSeen = TRUE, !.pc = "unlock"]
           /\ UNCHANGED <<peer,lock,stop,original>>
Unlock == /\ r.pc = "unlock" /\ lock' = "free"
          /\ r' = [r EXCEPT !.pc = IF r.error = "denied" THEN "publish" ELSE "open"]
          /\ UNCHANGED <<peer,charged,stop,original>>
Open == /\ r.pc = "open"
        /\ r' = [r EXCEPT !.handle = TRUE, !.pc = "read"]
        /\ UNCHANGED <<peer,charged,lock,stop,original>>
Read == /\ r.pc = "read" /\ Remaining > 0
        /\ \E n \in 1..Min(r.grant,Remaining):
             r' = [r EXCEPT !.block = n, !.pc = "hash"]
        /\ UNCHANGED <<peer,charged,lock,stop,original>>
EndPart == /\ r.pc = "read" /\ Remaining = 0
           /\ r' = [r EXCEPT !.pc = IF r.part = "prefix" THEN "prefixCheck" ELSE "verify"]
           /\ UNCHANGED <<peer,charged,lock,stop,original>>
Hash == /\ r.pc = "hash"
        /\ r' = [r EXCEPT !.hashed = @ \o [i \in 1..r.block |-> r.pos+i], !.pc = "advance"]
        /\ UNCHANGED <<peer,charged,lock,stop,original>>
Advance == /\ r.pc = "advance"
           /\ r' = [r EXCEPT !.pos = @ + r.block, !.block = 0, !.pc = "read"]
           /\ UNCHANGED <<peer,charged,lock,stop,original>>
PrefixCheck == /\ r.pc = "prefixCheck"
               /\ ~(Fault = "prefix" /\ ~r.faultUsed)
               /\ r' = [r EXCEPT !.part = "tail", !.pc = "read"]
               /\ UNCHANGED <<peer,charged,lock,stop,original>>
Verify == /\ r.pc = "verify"
          /\ ~(Fault = "tail" /\ ~r.faultUsed)
          /\ r' = [r EXCEPT !.pc = "close"]
          /\ UNCHANGED <<peer,charged,lock,stop,original>>
Mismatch == /\ ~r.faultUsed
            /\ ((Fault = "identity" /\ r.pc = "open")
                \/ (Fault = "prefix" /\ r.pc = "prefixCheck")
                \/ (Fault = "tail" /\ r.pc = "verify")
                \/ (Fault = "post" /\ r.pc = "postCheck"))
            /\ r' = [r EXCEPT !.error = "runtime", !.matched = FALSE,
                     !.faultUsed = TRUE, !.pc = IF r.pc = "postCheck" THEN "cleanup" ELSE "close"]
            /\ UNCHANGED <<peer,charged,lock,stop,original>>
IoFault == /\ ~r.faultUsed
           /\ ((Fault \in {"read","eof"} /\ r.pc = "read" /\ Remaining > 0)
               \/ (Fault = "hash" /\ r.pc = "hash"))
           /\ r' = [r EXCEPT !.error = IF Fault = "eof" THEN "runtime" ELSE "io",
                    !.faultUsed = TRUE, !.pc = "close"]
           /\ UNCHANGED <<peer,charged,lock,stop,original>>
Close == /\ r.pc = "close"
         /\ IF Fault = "close" /\ ~r.faultUsed /\ r.handle
              THEN r' = [r EXCEPT !.error = "io", !.writerManual = TRUE,
                         !.faultUsed = TRUE, !.pc = "cleanup"]
              ELSE r' = [r EXCEPT !.handle = FALSE,
                         !.pc = IF r.error = "none" THEN "postCheck" ELSE "cleanup"]
         /\ UNCHANGED <<peer,charged,lock,stop,original>>
PostCheck == /\ r.pc = "postCheck" /\ ~(Fault = "post" /\ ~r.faultUsed)
             /\ r' = [r EXCEPT !.pc = "cleanup"]
             /\ UNCHANGED <<peer,charged,lock,stop,original>>
Cleanup == /\ r.pc = "cleanup"
           /\ r' = [r EXCEPT !.block = 0, !.writerManual = @ \/ r.error = "runtime", !.pc = "release"]
           /\ UNCHANGED <<peer,charged,lock,stop,original>>
ReleaseLock == /\ r.pc = "release" /\ lock = "free"
               /\ lock' = "owner" /\ r' = [r EXCEPT !.pc = "releaseLocked"]
               /\ UNCHANGED <<peer,charged,stop,original>>
Release == /\ r.pc = "releaseLocked" /\ lock = "owner"
           /\ charged' = charged-r.reserved /\ lock' = "free"
           /\ r' = [r EXCEPT !.reserved = 0, !.pc = "publish"]
           /\ UNCHANGED <<peer,stop,original>>
Publish == /\ r.pc = "publish"
           /\ r' = [r EXCEPT !.queueManual = r.error = "runtime", !.verified = r.error = "none",
                    !.due = IF r.error \in {"denied","io"} THEN "waiting" ELSE "none",
                    !.pc = IF stop \/ r.error \in {"none","runtime"} THEN "done" ELSE "idle"]
           /\ UNCHANGED <<peer,charged,lock,stop,original>>
StopIdle == /\ r.pc = "idle" /\ stop
            /\ r' = [r EXCEPT !.pc = "done"]
            /\ UNCHANGED <<peer,charged,lock,stop,original>>
Owner == Start \/ ReserveLock \/ Reserve \/ Unlock \/ Open \/ Read \/ EndPart
         \/ Hash \/ Advance \/ PrefixCheck \/ Verify \/ Mismatch \/ IoFault
         \/ Close \/ PostCheck \/ Cleanup \/ ReleaseLock \/ Release \/ Publish \/ StopIdle
PeerRelease == /\ peer > 0 /\ lock = "free"
               /\ charged' = charged-peer /\ peer' = 0
               /\ UNCHANGED <<r,lock,stop,original>>
Tick == /\ r.pc = "idle" /\ r.due = "waiting"
        /\ r' = [r EXCEPT !.due = "ready"]
        /\ UNCHANGED <<peer,charged,lock,stop,original>>
Stop == /\ ~stop /\ stop' = TRUE /\ UNCHANGED <<r,peer,charged,lock,original>>
Terminal == /\ r.pc = "done" /\ UNCHANGED vars
Spec == Init /\ [][Owner \/ PeerRelease \/ Tick \/ Stop \/ Terminal]_vars
        /\ WF_vars(Owner) /\ WF_vars(PeerRelease) /\ WF_vars(Tick)

TypeOK == /\ r.pc \in Phases /\ r.pos \in 0..Total /\ r.block \in Nat
          /\ r.reserved \in Nat /\ r.grant \in 0..Scratch /\ peer \in 0..PeerBytes
          /\ lock \in {"free","owner"} /\ charged \in Nat
BudgetCovered == /\ charged = Base + peer + r.reserved /\ charged <= Budget
                 /\ r.block <= r.reserved
GrantPolicy == r.checked => IF Scratch = 0 \/ r.available > 0
                 THEN r.grant = Min(Scratch,r.available) /\ r.error # "denied"
                 ELSE r.grant = 0 /\ r.error = "denied"
ReadOrder == /\ r.hashed = Bytes(Len(r.hashed))
             /\ (r.pc \in {"hash","advance"} => r.block > 0 /\ r.block <= Remaining)
             /\ (r.pc = "read" => r.block = 0)
             /\ (r.pc = "advance" => Len(r.hashed) = r.pos+r.block)
CleanupOrder == r.pc \in {"release","releaseLocked","publish","idle","done"} => r.block = 0
NoScratchLeak == r.pc \in {"idle","done"} => r.reserved = 0 /\ r.block = 0
                 /\ (r.handle => r.writerManual)
RetryNotManual == r.error = "denied" => ~r.writerManual /\ ~r.queueManual /\ ~r.handle
StableOriginal == original = Bytes(Total)
VerifiedSafe == r.verified => r.pos = Total /\ r.hashed = Bytes(Total) /\ r.matched
                /\ ~r.writerManual /\ ~r.queueManual /\ ~r.handle
ManualGate == r.writerManual => r.pc \notin {"open","read","hash","advance"}
ConditionalProgress == ((Scratch = 0 \/ Base < Budget) /\ <> (peer = 0)) => <> (r.pc = "done")
StopReturns == [](stop => <> (r.pc = "done"))

DeniedBackoff == r.pc = "idle" /\ r.error = "denied" /\ r.due = "waiting"
RetriedSuccess == r.verified /\ r.deniedSeen
PartialRead == r.pc = "hash" /\ r.grant > 0 /\ r.grant < Scratch
EmptySuccess == r.verified /\ Total = 0
ShortRead == r.pc = "hash" /\ r.block < Min(r.grant,Remaining)
ReadRetry == r.pc = "idle" /\ r.error = "io" /\ ~r.writerManual
HashErrorHeld == r.pc = "close" /\ r.error = "io" /\ r.block > 0
EofManual == r.pc = "done" /\ r.queueManual /\ Fault = "eof"
MismatchManual == r.pc = "done" /\ r.queueManual /\ ~r.matched
CloseUncertain == r.pc = "idle" /\ r.handle /\ r.writerManual /\ ~r.queueManual
CloseEscalated == r.pc = "done" /\ r.handle /\ r.queueManual
StoppedDuringWait == r.pc = "done" /\ stop /\ r.deniedSeen
=============================================================================

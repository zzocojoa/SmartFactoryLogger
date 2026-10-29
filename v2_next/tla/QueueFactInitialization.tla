----------------------- MODULE QueueFactInitialization -----------------------
EXTENDS Naturals, FiniteSets, Sequences, TLC

(* Sources (whole-file prior reading plus verified complete diffs is recorded
   in external findings): spot_api.py 252-301 factory; fact.py 255,305-353,
   545-581,1098-1146,1192-1215; queue.py 287-345 admission,477-505 reservation,
   785-816 retry,845-884 binding/init,885-965 processing,388-396 and544-556 close.
   One new owner, no existing eager writer/predecessor/destination handoff.
   Existing nonempty valid current-schema original; no spool or storage-probe
   failure. Parser/identity/hash correctness is abstracted, not proved here.
   The factory defers reading; callback binds before first ensure. First ensure
   may run after stop. A retry checks stop once; stop after that check may still
   precede its read. No stronger no-I/O-after-stop claim is made.
   One producer offers at most Entries<=2 fixed-size payloads. Its encoding peak
   is abstracted as 2*Payload, checked while holding the shared budget lock.
   Worker hash reservation and producer admissions use the same explicit lock.
   Allocation/read/free are unlocked phases; resource budget release is locked.
   Hash alone receives min(request, positive available bytes) under that lock.
   The allocated/read window equals the granted reservation, not the request.
   External is fixed already-charged occupancy, not another modeled owner; its
   release protocol is excluded. All charge accounting includes External.
   A failed hash read closes normally and is retryable; manual/identity cases
   belong to InitialFactBudgetRetry. Read and cleanup I/O always return.
   Retry backoff is a fair internal timer step, not a wall-clock deadline.
   RetryLimit<=2 is a model exploration bound, NOT a product retry limit. At the
   bound, boundedWait preserves ownership and can still respond to stop.
   PositiveSpaceProgress assumes External<Limit, enough modeled retries for the
   one configured transient read failure, fair execution and returning I/O.
   Admissions leave positive capacity (their peak is 2*Payload before retaining
   Payload), so pending entries alone cannot keep denying the adaptive window.
   Permanent zero room remains denied and never allocates. No progress of an
   external owner is assumed; requested stop may settle failed with data retained.
   Post-init processing is a successful atomic-storage abstraction followed by
   release; decoding, append reservations/failures/dedup detail are out of scope.
   Failure history remains sticky even after ready and successful draining.
   WF worker and producer-held-lock work assumes enabled execution progresses;
   producer offers and stop request are external choices, not assumed fair.
*)
CONSTANTS Limit, Scratch, Payload, Entries, RetryLimit, FailFirst, External
ASSUME /\ Limit \in 1..8 /\ Scratch \in 1..3 /\ Payload \in 1..3
       /\ Entries \in 0..2 /\ RetryLimit \in 0..2 /\ FailFirst \in BOOLEAN
       /\ External \in 0..Limit
VARIABLE r
vars == <<r>>
IDs == 1..Entries
Pending == {r.queue[i] : i \in 1..Len(r.queue)}
Held == IF r.held = 0 THEN {} ELSE {r.held}
PayloadBytes == Payload * (Len(r.queue) + Cardinality(Held))
Available == Limit - r.bytes
GrantSize == IF Available > 0 THEN IF Scratch < Available THEN Scratch ELSE Available ELSE Scratch
PCs == {"factory", "bind", "attempt", "reserve", "reserveLocked", "allocate",
        "read", "free", "release", "releaseLocked", "result", "schedule",
        "scheduleLocked", "backoff", "retryCheck", "boundedWait", "publish",
        "publishLocked", "ready", "dequeueLocked", "process", "complete",
        "completeLocked", "fail", "failLocked", "done"}
Init == r = [pc |-> "factory", producer |-> 1, lock |-> "none", stop |-> FALSE,
             accepting |-> TRUE, bound |-> FALSE, initialized |-> FALSE,
             state |-> "pending", attempt |-> 0, queue |-> <<>>, held |-> 0,
             accepted |-> {}, completed |-> {}, rejected |-> {}, bytes |-> External,
             reservation |-> 0, buffer |-> 0, outcome |-> "none",
             granted |-> 0, availableAtRequest |-> 0, decision |-> "none",
             failures |-> 0, everFailed |-> FALSE, readFailed |-> FALSE, clean |-> FALSE]

Offer == /\ r.producer <= Entries /\ r.lock = "none"
         /\ r' = [r EXCEPT !.lock = "producer"]
Admission == /\ r.lock = "producer"
             /\ IF r.accepting /\ r.bytes + 2 * Payload <= Limit
                THEN r' = [r EXCEPT !.queue = Append(@, r.producer),
                           !.accepted = @ \cup {r.producer}, !.bytes = @ + Payload,
                           !.producer = @ + 1, !.lock = "none"]
                ELSE r' = [r EXCEPT !.rejected = @ \cup {r.producer}, !.clean = FALSE,
                           !.producer = @ + 1, !.lock = "none"]
Stop == /\ ~r.stop /\ r.lock = "none"
        /\ r' = [r EXCEPT !.stop = TRUE, !.accepting = FALSE]
Factory == /\ r.pc = "factory" /\ r' = [r EXCEPT !.pc = "bind"]
Bind == /\ r.pc = "bind" /\ r' = [r EXCEPT !.bound = TRUE, !.pc = "attempt"]
Attempt == /\ r.pc = "attempt"
           /\ r' = [r EXCEPT !.attempt = @ + 1, !.outcome = "none", !.pc = "reserve",
                               !.granted = 0, !.decision = "none"]
Acquire(from, dest) == /\ r.pc = from /\ r.lock = "none"
                       /\ r' = [r EXCEPT !.lock = "worker", !.pc = dest]
Reserve == /\ r.pc = "reserveLocked" /\ r.lock = "worker"
           /\ IF r.bytes + GrantSize <= Limit
              THEN r' = [r EXCEPT !.bytes = @ + GrantSize, !.reservation = GrantSize,
                                  !.granted = GrantSize, !.availableAtRequest = Available,
                                  !.decision = "granted",
                                  !.pc = "allocate", !.lock = "none"]
              ELSE r' = [r EXCEPT !.outcome = "denied", !.failures = @ + 1,
                                  !.availableAtRequest = Available, !.decision = "denied",
                                  !.everFailed = TRUE, !.pc = "result", !.lock = "none"]
Allocate == /\ r.pc = "allocate"
            /\ r' = [r EXCEPT !.buffer = r.granted, !.pc = "read"]
Read == /\ r.pc = "read"
        /\ r' = [r EXCEPT !.outcome = IF FailFirst /\ r.attempt = 1 THEN "error" ELSE "success",
                  !.failures = @ + IF FailFirst /\ r.attempt = 1 THEN 1 ELSE 0,
                  !.everFailed = @ \/ (FailFirst /\ r.attempt = 1),
                  !.readFailed = @ \/ (FailFirst /\ r.attempt = 1), !.pc = "free"]
Free == /\ r.pc = "free" /\ r' = [r EXCEPT !.buffer = 0, !.pc = "release"]
Release == /\ r.pc = "releaseLocked" /\ r.lock = "worker"
           /\ r' = [r EXCEPT !.bytes = @ - r.reservation, !.reservation = 0,
                               !.lock = "none", !.pc = "result"]
Result == /\ r.pc = "result"
          /\ r' = [r EXCEPT !.pc = IF r.outcome = "success" THEN "publish"
                                   ELSE IF r.stop THEN "fail" ELSE "schedule"]
Schedule == /\ r.pc = "scheduleLocked" /\ r.lock = "worker"
            /\ r' = [r EXCEPT !.state = "failed", !.accepting = FALSE,
                                !.lock = "none", !.pc = "backoff"]
Backoff == /\ r.pc = "backoff"
           /\ r' = [r EXCEPT !.pc = IF r.stop THEN "fail" ELSE "retryCheck"]
RetryCheck == /\ r.pc = "retryCheck"
              /\ r' = [r EXCEPT !.pc = IF r.stop THEN "fail"
                      ELSE IF r.attempt <= RetryLimit THEN "attempt" ELSE "boundedWait"]
BoundedStop == /\ r.pc = "boundedWait" /\ r.stop
               /\ r' = [r EXCEPT !.pc = "fail"]
Publish == /\ r.pc = "publishLocked" /\ r.lock = "worker"
           /\ r' = [r EXCEPT !.initialized = TRUE, !.state = "ready",
                      !.accepting = ~r.stop, !.lock = "none", !.pc = "ready"]
Ready == /\ r.pc = "ready" /\ r.lock = "none"
         /\ IF Len(r.queue) > 0
            THEN r' = [r EXCEPT !.lock = "worker", !.pc = "dequeueLocked"]
            ELSE IF r.stop
                 THEN r' = [r EXCEPT !.pc = "done",
                      !.clean = r.failures = 0 /\ r.rejected = {}]
                 ELSE UNCHANGED vars
Dequeue == /\ r.pc = "dequeueLocked" /\ r.lock = "worker"
           /\ r' = [r EXCEPT !.held = Head(r.queue), !.queue = Tail(@),
                               !.lock = "none", !.pc = "process"]
Process == /\ r.pc = "process" /\ r' = [r EXCEPT !.pc = "complete"]
Complete == /\ r.pc = "completeLocked" /\ r.lock = "worker"
            /\ r' = [r EXCEPT !.completed = @ \cup {r.held}, !.held = 0,
                       !.bytes = @ - Payload, !.lock = "none", !.pc = "ready"]
Fail == /\ r.pc = "failLocked" /\ r.lock = "worker"
        /\ r' = [r EXCEPT !.state = "failed", !.accepting = FALSE,
                            !.lock = "none", !.pc = "done"]
Worker == Factory \/ Bind \/ Attempt \/ Acquire("reserve", "reserveLocked") \/ Reserve
          \/ Allocate \/ Read \/ Free \/ Acquire("release", "releaseLocked") \/ Release
          \/ Result \/ Acquire("schedule", "scheduleLocked") \/ Schedule \/ Backoff
          \/ RetryCheck \/ BoundedStop \/ Acquire("publish", "publishLocked") \/ Publish
          \/ Ready \/ Dequeue \/ Process \/ Acquire("complete", "completeLocked") \/ Complete
          \/ Acquire("fail", "failLocked") \/ Fail
Next == Worker \/ Offer \/ Admission \/ Stop \/ (r.pc \in {"done", "boundedWait"} /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Worker) /\ WF_vars(Admission)

TypeOK == /\ r.pc \in PCs /\ r.producer \in 1..(Entries+1) /\ r.attempt \in 0..(RetryLimit+1)
          /\ r.lock \in {"none", "producer", "worker"} /\ r.stop \in BOOLEAN
          /\ r.accepting \in BOOLEAN /\ r.bound \in BOOLEAN /\ r.initialized \in BOOLEAN
          /\ r.state \in {"pending", "failed", "ready"} /\ r.queue \in Seq(IDs)
          /\ r.held \in IDs \cup {0} /\ r.accepted \subseteq IDs /\ r.completed \subseteq IDs
          /\ r.rejected \subseteq IDs /\ r.bytes \in Nat /\ r.reservation \in 0..Scratch
          /\ r.buffer \in 0..Scratch /\ r.outcome \in {"none", "denied", "error", "success"}
          /\ r.granted \in 0..Scratch /\ r.availableAtRequest \in 0..Limit
          /\ r.decision \in {"none", "granted", "denied"}
          /\ r.failures \in 0..(RetryLimit+1) /\ r.everFailed \in BOOLEAN
          /\ r.readFailed \in BOOLEAN /\ r.clean \in BOOLEAN
ReadCovered == r.pc = "read" => (r.bound /\ r.granted > 0
                                /\ r.reservation = r.granted /\ r.buffer = r.granted)
GrantExact == /\ (r.decision = "granted" =>
                  (r.availableAtRequest > 0 /\ r.granted =
                    IF Scratch < r.availableAtRequest THEN Scratch ELSE r.availableAtRequest))
              /\ (r.decision = "denied" => (r.availableAtRequest = 0 /\ r.granted = 0))
AggregateBudget == r.bytes <= Limit
Accounting == r.bytes = External + PayloadBytes + r.reservation
DeniedNoAllocation == r.outcome = "denied" => r.buffer = 0
AcceptedRetained == /\ r.accepted = Pending \cup Held \cup r.completed
                    /\ Pending \cap Held = {} /\ Pending \cap r.completed = {}
                    /\ Held \cap r.completed = {} /\ Cardinality(Pending) = Len(r.queue)
InitializationGuard == (r.state = "ready" \/ r.held # 0 \/ r.completed # {}) => r.initialized
CleanHonest == r.clean => (r.initialized /\ r.state = "ready" /\ r.accepted = r.completed
                           /\ ~r.everFailed /\ r.failures = 0 /\ r.rejected = {})
StoppedScratchReleased == r.pc = "done" => (r.reservation = 0 /\ r.buffer = 0)
StopTerminates == r.stop ~> (r.pc = "done")
PositiveSpaceProgress == (External < Limit /\ (~FailFirst \/ RetryLimit >= 1)) =>
                          <>(r.initialized \/ r.pc = "done")

ReadAfterEarlyStop == r.pc = "read" /\ r.stop /\ r.attempt = 1
AdmissionDuringRead == r.pc = "read" /\ Len(r.queue) > 0
RecoveredWithHistory == r.state = "ready" /\ r.everFailed
PartialGrant == r.pc = "read" /\ r.granted < Scratch /\ r.granted > 0
PartialWithPending == PartialGrant /\ Len(r.queue) > 0
PartialAfterReadError == PartialWithPending /\ r.readFailed
ZeroRoomDenied == r.outcome = "denied" /\ r.availableAtRequest = 0 /\ r.buffer = 0
ZeroRoomParked == r.pc = "boundedWait" /\ ZeroRoomDenied
StoppedPending == r.pc = "done" /\ Len(r.queue) > 0 /\ ~r.clean
CleanStopped == r.pc = "done" /\ r.clean
RecoveredStopped == r.pc = "done" /\ r.state = "ready" /\ r.everFailed
                    /\ r.accepted = r.completed /\ ~r.clean
=============================================================================

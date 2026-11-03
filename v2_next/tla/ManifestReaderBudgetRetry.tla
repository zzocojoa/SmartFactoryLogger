---- MODULE ManifestReaderBudgetRetry ----
(* Source: backend/FacilityData/repository.py, SHA256
   c6f6acc942f08d5701d7caf4b69cb078c421ed5b0b7991fde62c745061d264eb.
   Source has 5550 lines. Follows capture/read/reader denial and
   atomic locked failure+intent at 1723-1813; stage retry intent 2030-2113;
   verified receipt replacement 2193-2224; locked helper 2733-2768;
   due worker and old-stage exclusion 2823-2946.

   Finite serial external refresh calls (1..Calls, distinct ordered reasons),
   one due worker, one optional registered binding change between capture and
   bookkeeping. The worker may interleave with the unlocked CSV scan. Its U
   lock is reentrant in Python; R is the ACTUAL NONREENTRANT runtime lock.
   Each short capture/read/selection critical section is one atomic step;
   the denial handler exposes its U then R acquisition and locked helper call.
   No condition variable, wakeup, consumer close/next, queue slot, or heap
   ownership transfer belongs to this target. Reader lifetime is another model.

   Budget abstracts fixed other occupancy: metadata fits but CSV workspace
   does not. Occupancy is released after the finite external calls, and remains
   available. Retry failures are bounded by MaxRetries; backoff doubles with
   exact cap 30. Tick abstracts eventual deadlines, without elapsed seconds.
   Fairness means enabled requester/worker/timer/release steps eventually run.
   Old stages are retained until verified publication, never marked manual for
   this recoverable denial. Publication/receipt replacement is an atomic
   abstraction of successful guarded verified I/O, not arbitrary external writes.
   Registered binding change is disabled while pending: _write_v2_sidecar
   refuses same-path pending at 2303-2307. Field changes are pre-adoption native
   instrumentation, not a claim that shipped callers mutate receipts freely.
   Binding changes select one field: generation, exact receipt object, created
   identity, expected byte count, or expected SHA. Hashes are distinct symbols;
   CSV parsing, quota arithmetic, cryptography, process shutdown, all exceptions
   other than reader budget denial, arbitrary request-start order and unbounded
   arrivals are omitted. No claim of whole-pipeline or arbitrary concurrent
   latest semantics. Python with releases locks for normal exceptions; fatal
   OOM/process exits omitted. Locked helper allocations are state dict creation,
   hash/encoding/path strings, state.update and integer counters; no explicit
   exit/longjmp exists. All ordinary successful operations terminate.
   Bounds: Calls=1/2, MaxRetries=0/1/5, optional old stage, six binding modes.
   Check budget: 90 seconds each, heap 512 MiB, 10 minutes active agent work.
*)
EXTENDS Naturals
CONSTANTS Calls, MaxRetries, OldStage, Change
VARIABLES binding, capture, readStamp, rpc, call, ulock, rlock,
          wpc, chosen, pending, request, latest, published, oldStage,
          failures, denialEvents, retries, delay, due, space, changed,
          staleAdopted, badPublication
requester == <<capture, readStamp, rpc, call>>
worker == <<wpc, chosen>>
locks == <<ulock, rlock>>
receipt == <<binding, pending, request, latest, published, oldStage>>
history == <<failures, denialEvents, retries, delay, due>>
environment == <<space, changed>>
audit == <<staleAdopted, badPublication>>
vars == <<requester, worker, locks, receipt, history, environment, audit>>
B0 == [gen |-> 1, object |-> 1, identity |-> 1, bytes |-> 1, sha |-> 1]
BindingSet == [gen: 1..2, object: 1..3, identity: 1..2, bytes: 1..2, sha: 1..2]
SourceMatches == /\ binding.gen = capture.gen
               /\ binding.object = capture.object
               /\ binding.identity = readStamp.identity
               /\ binding.bytes = readStamp.bytes
               /\ binding.sha = readStamp.sha
ValidSource == SourceMatches
NextDelay == IF delay * 2 > 30 THEN 30 ELSE delay * 2
Init == /\ binding = B0 /\ capture = B0 /\ readStamp = B0
        /\ rpc = "capture" /\ call = 1 /\ wpc = "idle" /\ chosen = 0
        /\ ulock = "none" /\ rlock = "none"
        /\ pending = OldStage /\ request = 0 /\ latest = 0 /\ published = 0
        /\ oldStage = OldStage /\ failures = 0 /\ denialEvents = 0
        /\ retries = 0 /\ delay = 1 /\ due = FALSE
        /\ space = FALSE /\ changed = FALSE
        /\ staleAdopted = FALSE /\ badPublication = FALSE
Capture == /\ rpc = "capture" /\ rlock = "none"
           /\ capture' = binding /\ rpc' = "readLock"
           /\ UNCHANGED <<readStamp, call, worker, locks, receipt, history, environment, audit>>
ReadLock == /\ rpc = "readLock" /\ ulock = "none"
            /\ ulock' = "caller" /\ rpc' = "read"
            /\ UNCHANGED <<capture, readStamp, call, worker, rlock, receipt, history, environment, audit>>
Read == /\ rpc = "read" /\ rlock = "none" /\ ulock = "caller"
        /\ readStamp' = binding /\ rpc' = "scan" /\ ulock' = "none"
        /\ UNCHANGED <<capture, call, worker, rlock, receipt, history, environment, audit>>
Scan == /\ rpc = "scan" /\ ~space /\ rpc' = "catchLock"
        /\ UNCHANGED <<capture, readStamp, call, worker, locks, receipt, history, environment, audit>>
CatchLock == /\ rpc = "catchLock" /\ ulock = "none"
             /\ ulock' = "caller" /\ rpc' = "runtimeLock"
             /\ UNCHANGED <<capture, readStamp, call, worker, rlock, receipt, history, environment, audit>>
RuntimeLock == /\ rpc = "runtimeLock" /\ rlock = "none"
               /\ rlock' = "caller" /\ rpc' = "record"
               /\ UNCHANGED <<capture, readStamp, call, worker, ulock, receipt, history, environment, audit>>
RecordFailure == /\ rpc = "record" /\ rlock = "caller"
                 /\ pending' = IF ValidSource THEN TRUE ELSE pending
                 /\ request' = IF ValidSource THEN call ELSE request
                 /\ latest' = IF ValidSource THEN call ELSE latest
                 /\ failures' = failures + IF ValidSource THEN 1 ELSE 0
                 /\ denialEvents' = denialEvents + IF ValidSource THEN 1 ELSE 0
                 /\ due' = IF ValidSource THEN FALSE ELSE due
                 /\ staleAdopted' = (staleAdopted \/ (request' = call /\ ~SourceMatches))
                 /\ rpc' = "return"
                 /\ UNCHANGED <<capture, readStamp, call, worker, locks, binding, published,
                                oldStage, retries, delay, environment, badPublication>>
Return == /\ rpc = "return" /\ ulock' = "none" /\ rlock' = "none"
          /\ rpc' = IF call = Calls THEN "done" ELSE "capture"
          /\ call' = IF call = Calls THEN call ELSE call + 1
          /\ UNCHANGED <<capture, readStamp, worker, receipt, history, environment, audit>>
AlterBinding == /\ ~changed /\ ~pending /\ Change # "none" /\ ulock = "none" /\ rlock = "none"
                /\ rpc \in {"readLock", "scan", "catchLock"}
                /\ binding' = CASE Change = "generation" -> [binding EXCEPT !.gen = 2]
                                    [] Change = "object" -> [binding EXCEPT !.object = 2]
                                    [] Change = "identity" -> [binding EXCEPT !.identity = 2]
                                    [] Change = "bytes" -> [binding EXCEPT !.bytes = 2]
                                    [] OTHER -> [binding EXCEPT !.sha = 2]
                /\ changed' = TRUE
                /\ UNCHANGED <<requester, worker, locks, pending, request, latest, published,
                               oldStage, history, space, audit>>
WorkerLock == /\ wpc = "idle" /\ ulock = "none"
              /\ ((request > 0 /\ due /\ (space \/ retries < MaxRetries)) \/ (oldStage /\ request = 0))
              /\ ulock' = "worker" /\ wpc' = "select"
              /\ UNCHANGED <<requester, chosen, rlock, receipt, history, environment, audit>>
Select == /\ wpc = "select" /\ rlock = "none"
          /\ chosen' = request
          /\ wpc' = IF request > 0 THEN "retry" ELSE IF oldStage THEN "old" ELSE "release"
          /\ UNCHANGED <<requester, locks, receipt, history, environment, audit>>
Retry == /\ wpc = "retry" /\ rlock = "none"
         /\ rlock' = "worker"
         /\ wpc' = IF space THEN "publish" ELSE "failed"
         /\ UNCHANGED <<requester, chosen, ulock, receipt, history, environment, audit>>
RetryFailed == /\ wpc = "failed" /\ rlock = "worker" /\ retries < MaxRetries
               /\ failures' = failures + 1 /\ denialEvents' = denialEvents + 1
               /\ retries' = retries + 1 /\ delay' = NextDelay /\ due' = FALSE
               /\ wpc' = "release" /\ rlock' = "none"
               /\ UNCHANGED <<requester, chosen, ulock, receipt, environment, audit>>
Publish == /\ wpc = "publish" /\ rlock = "worker"
           /\ published' = chosen /\ pending' = FALSE /\ request' = 0
           /\ binding' = [binding EXCEPT !.object = 3]
           /\ oldStage' = FALSE /\ wpc' = "release" /\ rlock' = "none"
           /\ badPublication' = (badPublication \/ chosen # latest)
           /\ UNCHANGED <<requester, chosen, ulock, latest, history, environment, staleAdopted>>
OldPublish == /\ wpc = "old" /\ rlock = "none"
              /\ request = 0
              /\ oldStage' = FALSE /\ pending' = FALSE /\ binding' = [binding EXCEPT !.object = 3]
              /\ badPublication' = (badPublication \/ request > 0)
              /\ wpc' = "release"
              /\ UNCHANGED <<requester, chosen, locks, request, latest, published,
                             history, environment, staleAdopted>>
WorkerRelease == /\ wpc = "release" /\ wpc' = "idle" /\ ulock' = "none"
                 /\ UNCHANGED <<requester, chosen, rlock, receipt, history, environment, audit>>
Tick == /\ request > 0 /\ ~due /\ due' = TRUE
        /\ UNCHANGED <<requester, worker, locks, receipt, failures, denialEvents, retries,
                       delay, environment, audit>>
ReleaseSpace == /\ rpc = "done" /\ ~space /\ space' = TRUE
                /\ UNCHANGED <<requester, worker, locks, receipt, history, changed, audit>>
Quiescent == /\ rpc = "done" /\ request = 0 /\ ~oldStage
             /\ ulock = "none" /\ rlock = "none" /\ UNCHANGED vars
RequesterStep == Capture \/ ReadLock \/ Read \/ Scan \/ CatchLock \/ RuntimeLock \/ RecordFailure \/ Return
WorkerStep == WorkerLock \/ Select \/ Retry \/ RetryFailed \/ Publish \/ OldPublish \/ WorkerRelease
Next == RequesterStep \/ WorkerStep \/ AlterBinding \/ Tick \/ ReleaseSpace \/ Quiescent
Spec == Init /\ [][Next]_vars /\ WF_vars(RequesterStep) /\ WF_vars(WorkerStep)
        /\ WF_vars(Tick) /\ WF_vars(ReleaseSpace)
TypeOK == /\ binding \in BindingSet /\ capture \in BindingSet /\ readStamp \in BindingSet
          /\ call \in 1..Calls /\ request \in 0..Calls /\ latest \in 0..Calls
          /\ published \in 0..Calls /\ failures \in 0..(Calls + MaxRetries)
          /\ denialEvents \in 0..(Calls + MaxRetries) /\ retries \in 0..MaxRetries
          /\ delay \in {1, 2, 4, 8, 16, 30} /\ due \in BOOLEAN
          /\ pending \in BOOLEAN /\ oldStage \in BOOLEAN /\ space \in BOOLEAN /\ changed \in BOOLEAN
          /\ ulock \in {"none", "caller", "worker"} /\ rlock \in {"none", "caller", "worker"}
LockOrder == /\ (rlock = "caller" => ulock = "caller")
             /\ (rlock = "worker" => ulock = "worker")
NoStaleSourceAdoption == ~staleAdopted
AtomicFailureIntent == latest > published => pending /\ request > 0
NoOldRecovery == ~badPublication
FailureHistoryLatched == failures = denialEvents
AllRequestsReturn == <>(rpc = "done")
RecoveryAfterSpace == <>(rpc = "done" /\ space /\ request = 0 /\ ~pending /\ ~oldStage /\ wpc = "idle")
ReaderDenied == rpc = "record" /\ ValidSource
LatestIntentQueued == pending /\ request = Calls /\ oldStage
ChangedSourceRefused == changed /\ rpc = "return" /\ ~ValidSource
BackoffCapped == delay = 30
VerifiedReplacement == published > 0 /\ binding.object = 3 /\ request = 0
====

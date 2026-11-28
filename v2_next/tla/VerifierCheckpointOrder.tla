---- MODULE VerifierCheckpointOrder ----
(* Candidate backport: finish every beginChkpt before the single resumeAll,
   then commit. The original early resume is only a deliberate mutation.

   Source correspondence, read in full on 2026-11-21:
   - CHKPT_20261121_70b7c2a1/ModelChecker.stock.java:675-702 is the successful
     suspendAll caller; :705-727 is checkpoint, with the original resume at
     :711 before intern :712 and optional live :715. Cleanup also calls
     checkpoint at :813, so its entry quiescence is an explicit assumption.
   - HEAPREAD_20261121_d081f635/model-checker-javap.txt:1607-1656 is the actual
     pinned checkpoint bytecode: queue/trace/FP begins at pc14/23/30, resume
     pc37, intern begin pc49, optional live begin pc63, commits pc72..112.
     Actual bytecode is authoritative; saved source is not a byte identity
     claim. The candidate moves the resume block after intern/live begins.
   - IDXBOUND_20261118_4d71a908/stock/LiveCheck.java:370-383 forwards begin
     and commit to disk graphs; :482-549 and :616-685 serialize writers on
     the OrderOfSolution monitor. graphOwner models that monitor. This is
     distinct from the synchronized LiveCheck/AbstractDiskGraph beginChkpt
     monitors: the snapshot does NOT acquire graphOwner.
   - The full AbstractDiskGraph.java:169-188 appends a complete pointer entry
     before GraphNode.write; :511-519 flushes then saves node and pointer
     positions in that order; :522-528 commits the temporary checkpoint.
     Claim/WritePointer/WriteHeader/WriteBody expose the writer's unlocked
     IO phases while retaining its writer monitor. LiveStart/ReadNode/ReadPtr
     expose the snapshot interval and its separate position observations.
   - CHKPT_20261121_70b7c2a1/CheckpointOrderProbe.java and stock-r1/witness/
     result.json are independent native reproducer evidence: original
     checkpoint node6/pointer16 versus completed node40, exit41 reported
     by the owner. This model uses logical units, NOT those byte values.

   Risk: high, because a resumed writer can publish a pointer before the
   corresponding node completes while a checkpoint is captured. The model
   checks all interleavings of the small candidate instances; native tests
   and the actual full verifier run remain necessary.

   Assumptions and bounds:
   1. One successful checkpoint invocation starts with suspendAll already
      returned: suspended=TRUE, every worker parked, graphOwner=0, existing
      graph prefix complete. The queue's implementation of that barrier is
      ASSUMED, not proved. InitialRecords is 0 or 1 in the matrix.
   2. Each worker has at most one subsequent node write. Workers respect the
      suspended queue; only this coordinator can resume it. No external
      forced resume, stop/cancel, exception, IO error, crash, or other writer.
   3. One graph is enough for this ordering property. Multiple workers hold
      one graphOwner from append admission through body completion. Other
      graphs, tableau recursion, and the contents of queue/trace/FP/intern
      are omitted; their successful begin/commit calls are ordered events.
   4. IO completes in finite steps. Weak fairness on coordinator and each
      worker means a continuously runnable thread eventually runs. Spurious
      wakeups have NO fairness: a parked worker leaves only on resume's
      broadcast or a spurious wake, then atomically retakes the queue monitor
      and rereads suspended in Recheck. Queue critical sections have no
      intervening wait/unlocked step and are represented atomically.
   5. nodePos counts logical header/body units (two per complete record);
      ptrPos counts complete pointer entries. Existing prefix and records
      are append-only. Actual encodings, buffers, flush/rename durability,
      filesystem bytes, OS/JVM memory ordering and failures are NOT proved.
      No result establishes the original R9 corruption's cause or U04/8.3.

   There is no close/consumer/error protocol here, no resource deallocation,
   and no bounded-window arithmetic target. graphOwner is the relevant
   ownership partition. Explicit stuttering makes a lost broadcast a
   temporal failure rather than a TLC deadlock. Reach predicates demonstrate
   the barrier, both liveness branches, writer boundaries and completion.
   Draft only: the owner must run the matrix and mutations serially before
   reporting any result. Budget: 8 runs, at most 3 workers, 1 graph, 1 write
   per worker; suggested 60 seconds per run, no bound increase on timeout.
*)
EXTENDS Naturals, Sequences, FiniteSets

CONSTANTS WorkerCount, CheckLiveness, InitialRecords

Workers == 1..WorkerCount
Components == {"queue", "trace", "fp", "intern"}
              \cup (IF CheckLiveness THEN {"live"} ELSE {})

Schedule == <<"queue.begin", "trace.begin", "fp.begin", "intern.begin">>
            \o (IF CheckLiveness THEN <<"live.begin">> ELSE <<>>)
            \o <<"resume", "queue.commit", "trace.commit", "fp.commit",
                 "intern.commit">>
            \o (IF CheckLiveness THEN <<"live.commit">> ELSE <<>>)

SimpleBegins == {<<"queue.begin", "queue">>, <<"trace.begin", "trace">>,
                 <<"fp.begin", "fp">>, <<"intern.begin", "intern">>}
Commits == {<<"queue.commit", "queue">>, <<"trace.commit", "trace">>,
            <<"fp.commit", "fp">>, <<"intern.commit", "intern">>}
           \cup (IF CheckLiveness THEN {<<"live.commit", "live">>} ELSE {})
CommitPhases == {p[1] : p \in Commits}
WorkerPCs == {"parked", "woken", "ready", "pointer", "header", "body", "done"}
WritingPCs == {"pointer", "header", "body"}

VARIABLES cpc, begun, committed, resumeCount, livePC, snapNode, snapPtr,
          overlap, suspended, wpc, graphOwner, nodePos, ptrPos

coordinator == <<cpc, begun, committed, resumeCount, livePC,
                 snapNode, snapPtr, overlap>>
queue == <<suspended, wpc>>
graph == <<graphOwner, nodePos, ptrPos>>
vars == <<coordinator, queue, graph>>

Phase == IF cpc <= Len(Schedule) THEN Schedule[cpc] ELSE "done"
SnapshotActive == livePC \in {"node", "ptr"}
ActiveWrite == graphOwner # 0
AllWorkersDone == \A w \in Workers : wpc[w] = "done"
Quiescent == /\ graphOwner = 0
             /\ \A w \in Workers : wpc[w] \in {"parked", "woken"}

Init == /\ cpc = 1
        /\ begun = {}
        /\ committed = {}
        /\ resumeCount = 0
        /\ livePC = "idle"
        /\ snapNode = 0
        /\ snapPtr = 0
        /\ overlap = FALSE
        /\ suspended = TRUE
        /\ wpc = [w \in Workers |-> "parked"]
        /\ graphOwner = 0
        /\ nodePos = 2 * InitialRecords
        /\ ptrPos = InitialRecords

BeginSimple(p) ==
    /\ Phase = p[1]
    /\ cpc' = cpc + 1
    /\ begun' = begun \cup {p[2]}
    /\ UNCHANGED <<committed, resumeCount, livePC, snapNode, snapPtr,
                    overlap, queue, graph>>

LiveStart ==
    /\ Phase = "live.begin"
    /\ livePC = "idle"
    /\ livePC' = "node"
    /\ overlap' = (overlap \/ ActiveWrite)
    /\ UNCHANGED <<cpc, begun, committed, resumeCount, snapNode, snapPtr,
                    queue, graph>>

ReadNode ==
    /\ Phase = "live.begin"
    /\ livePC = "node"
    /\ snapNode' = nodePos
    /\ livePC' = "ptr"
    /\ UNCHANGED <<cpc, begun, committed, resumeCount, snapPtr, overlap,
                    queue, graph>>

ReadPtr ==
    /\ Phase = "live.begin"
    /\ livePC = "ptr"
    /\ snapPtr' = ptrPos
    /\ livePC' = "saved"
    /\ begun' = begun \cup {"live"}
    /\ cpc' = cpc + 1
    /\ UNCHANGED <<committed, resumeCount, snapNode, overlap, queue, graph>>

Resume ==
    /\ Phase = "resume"
    /\ suspended' = FALSE
    /\ wpc' = [w \in Workers |-> IF wpc[w] = "parked" THEN "woken" ELSE wpc[w]]
    /\ resumeCount' = resumeCount + 1
    /\ cpc' = cpc + 1
    /\ UNCHANGED <<begun, committed, livePC, snapNode, snapPtr, overlap, graph>>

CommitSimple(p) ==
    /\ Phase = p[1]
    /\ committed' = committed \cup {p[2]}
    /\ cpc' = cpc + 1
    /\ UNCHANGED <<begun, resumeCount, livePC, snapNode, snapPtr, overlap,
                    queue, graph>>

CoordinatorStep == (\E p \in SimpleBegins : BeginSimple(p))
                   \/ LiveStart \/ ReadNode \/ ReadPtr \/ Resume
                   \/ (\E p \in Commits : CommitSimple(p))

SpuriousWake(w) ==
    /\ wpc[w] = "parked"
    /\ wpc' = [wpc EXCEPT ![w] = "woken"]
    /\ UNCHANGED <<suspended, coordinator, graph>>

Recheck(w) ==
    /\ wpc[w] = "woken"
    /\ wpc' = [wpc EXCEPT ![w] = IF suspended THEN "parked"
                                  ELSE IF CheckLiveness THEN "ready" ELSE "done"]
    /\ UNCHANGED <<suspended, coordinator, graph>>

Claim(w) ==
    /\ wpc[w] = "ready"
    /\ ~suspended
    /\ graphOwner = 0
    /\ graphOwner' = w
    /\ wpc' = [wpc EXCEPT ![w] = "pointer"]
    /\ overlap' = (overlap \/ SnapshotActive)
    /\ UNCHANGED <<suspended, cpc, begun, committed, resumeCount,
                    livePC, snapNode, snapPtr, nodePos, ptrPos>>

WritePointer(w) ==
    /\ wpc[w] = "pointer"
    /\ graphOwner = w
    /\ ptrPos' = ptrPos + 1
    /\ wpc' = [wpc EXCEPT ![w] = "header"]
    /\ overlap' = (overlap \/ SnapshotActive)
    /\ UNCHANGED <<suspended, cpc, begun, committed, resumeCount,
                    livePC, snapNode, snapPtr, graphOwner, nodePos>>

WriteHeader(w) ==
    /\ wpc[w] = "header"
    /\ graphOwner = w
    /\ nodePos' = nodePos + 1
    /\ wpc' = [wpc EXCEPT ![w] = "body"]
    /\ overlap' = (overlap \/ SnapshotActive)
    /\ UNCHANGED <<suspended, cpc, begun, committed, resumeCount,
                    livePC, snapNode, snapPtr, graphOwner, ptrPos>>

WriteBody(w) ==
    /\ wpc[w] = "body"
    /\ graphOwner = w
    /\ nodePos' = nodePos + 1
    /\ graphOwner' = 0
    /\ wpc' = [wpc EXCEPT ![w] = "done"]
    /\ overlap' = (overlap \/ SnapshotActive)
    /\ UNCHANGED <<suspended, cpc, begun, committed, resumeCount,
                    livePC, snapNode, snapPtr, ptrPos>>

WorkerStep(w) == Recheck(w) \/ Claim(w) \/ WritePointer(w)
                 \/ WriteHeader(w) \/ WriteBody(w)
Stutter == UNCHANGED vars
Next == CoordinatorStep \/ (\E w \in Workers : WorkerStep(w) \/ SpuriousWake(w))
        \/ Stutter

Spec == Init /\ [][Next]_vars
        /\ WF_vars(CoordinatorStep)
        /\ (\A w \in Workers : WF_vars(WorkerStep(w)))

TypeOK ==
    /\ WorkerCount \in 1..3
    /\ CheckLiveness \in BOOLEAN
    /\ InitialRecords \in 0..1
    /\ cpc \in 1..(Len(Schedule) + 1)
    /\ begun \subseteq Components
    /\ committed \subseteq Components
    /\ resumeCount \in 0..1
    /\ livePC \in {"idle", "node", "ptr", "saved"}
    /\ snapNode \in 0..(2 * (InitialRecords + WorkerCount))
    /\ snapPtr \in 0..(InitialRecords + WorkerCount)
    /\ overlap \in BOOLEAN
    /\ suspended \in BOOLEAN
    /\ wpc \in [Workers -> WorkerPCs]
    /\ graphOwner \in {0} \cup Workers
    /\ nodePos \in 0..(2 * (InitialRecords + WorkerCount))
    /\ ptrPos \in 0..(InitialRecords + WorkerCount)

GraphWriterOwnership ==
    /\ ((graphOwner = 0) <=> (\A w \in Workers : wpc[w] \notin WritingPCs))
    /\ \A w \in Workers : ((graphOwner = w) <=> (wpc[w] \in WritingPCs))

ResumeAfterAllBegins == resumeCount > 0 => begun = Components
LiveSnapshotExcludesWrite == ~overlap
NoPartialNodeSnapshot == "live" \in begun => snapNode = 2 * snapPtr
ResumeExactlyOnce ==
    /\ resumeCount <= 1
    /\ (Phase \in CommitPhases \cup {"done"} => resumeCount = 1)
    /\ (resumeCount = 1 => ~suspended)
CheckpointCommitComplete ==
    /\ committed \subseteq begun
    /\ (Phase = "done" => committed = Components)

CheckpointEventuallyCompletes == <>(Phase = "done" /\ resumeCount = 1 /\ ~suspended)
WorkersEventuallyResume == <>AllWorkersDone

\* Explicit reachability witnesses, checked independently by the matrix runner.
SuspendedBarrier == suspended /\ Quiescent /\ Phase = "queue.begin"
SpuriousWaiterRechecks == suspended /\ (\E w \in Workers : wpc[w] = "woken")
AllBeginsBeforeResume == Phase = "resume" /\ begun = Components /\ suspended
LiveSnapshotAtBarrier == SnapshotActive /\ suspended /\ Quiescent
NonemptyCompleteSnapshot == "live" \in begun /\ snapPtr > 0 /\ snapNode = 2 * snapPtr
ResumedBeforeCommits == Phase = "queue.commit" /\ resumeCount = 1 /\ committed = {}
PointerBeforeNode ==
    /\ ActiveWrite
    /\ \E w \in Workers : wpc[w] = "header"
    /\ ptrPos > InitialRecords
    /\ nodePos = 2 * (ptrPos - 1)
PartialNodeWhileCommitPending ==
    /\ Phase \in CommitPhases
    /\ \E w \in Workers : wpc[w] = "body"
    /\ nodePos < 2 * ptrPos
TwoWorkersContend == ActiveWrite /\ (\E w \in Workers : wpc[w] = "ready")
LivenessBranchSkipped == ~CheckLiveness /\ Phase = "resume" /\ begun = Components
CheckpointAndWorkersDone == Phase = "done" /\ AllWorkersDone /\ committed = Components
====

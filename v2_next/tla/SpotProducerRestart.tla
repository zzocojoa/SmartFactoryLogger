------------------------ MODULE SpotProducerRestart ------------------------
EXTENDS Naturals, FiniteSets

(* Retained diagnostics/internal-temperature ownership across two generations.
   Source: backend/FacilityData/drivers/spot_api.py, _start_spot_poll_loop
   (4632-4715), _stop_spot_poll_loop (4723-4868), and
   _record_late_spot_background_shutdown_result (4905-4930), as inspected in
   the final working-tree source for task 6.2.
   Start/stop share _spot_poll_lifecycle_lock. BeginStop keeps that lock across
   the bounded wait; Complete may interleave while the lifecycle caller waits.
   Start's guard and evidence reset precede its first await, so one step models
   that prefix. Active start is an idempotent return. Other resource guards are
   assumed clear; their protocols, HTTP payloads and persistence are excluded.
   FinishStop abstracts the bounded task wait and successful auxiliary cleanup.
   Weak fairness for FinishStop represents timer/event-loop progress, NOT task
   cooperation: a producer may remain pending forever. Complete coalesces task
   completion and its already-registered callback. Python's callback dispatch
   delay is excluded; no claim is made about arbitrary callback postponement.
   Reap after completion is a separate explicit stop. Completed references are
   deliberately retained until that stop, matching the final source guard.
   Each matrix uses zero/one/two producers and at most two generations. New
   generation task scheduling is outside scope: reaching generation 2 suffices
   to test whether old references can cross the restart boundary.
*)
CONSTANTS Producers, MaxGeneration
VARIABLES generation, pollActive, retained, done, timedOut, evidence,
          lifecycleLock, rejected, rejectedEvidence
vars == <<generation, pollActive, retained, done, timedOut, evidence,
          lifecycleLock, rejected, rejectedEvidence>>
EvidenceStates == {"running", "timeout_pending", "completed", "completed_late", "not_started"}

Init ==
    /\ generation = 1
    /\ pollActive = TRUE
    /\ retained = Producers
    /\ done = {}
    /\ timedOut = {}
    /\ evidence = [p \in Producers |-> "running"]
    /\ lifecycleLock = "free"
    /\ rejected = FALSE
    /\ rejectedEvidence = evidence

BeginStop ==
    /\ lifecycleLock = "free"
    /\ generation = 1
    /\ lifecycleLock' = "stop"
    /\ pollActive' = FALSE
    /\ rejected' = FALSE
    /\ UNCHANGED <<generation, retained, done, timedOut, evidence, rejectedEvidence>>

FinishStop ==
    /\ lifecycleLock = "stop"
    /\ lifecycleLock' = "free"
    /\ retained' = retained \ done
    /\ timedOut' = retained \ done
    /\ evidence' = [p \in Producers |->
          IF p \notin retained THEN "not_started"
          ELSE IF p \in done THEN "completed" ELSE "timeout_pending"]
    /\ rejected' = FALSE
    /\ UNCHANGED <<generation, pollActive, done, rejectedEvidence>>

Complete(p) ==
    /\ p \in retained \ done
    /\ done' = done \cup {p}
    /\ evidence' = IF p \in timedOut
          THEN [evidence EXCEPT ![p] = "completed_late"] ELSE evidence
    /\ rejected' = FALSE
    /\ UNCHANGED <<generation, pollActive, retained, timedOut, lifecycleLock, rejectedEvidence>>

Start ==
    /\ lifecycleLock = "free"
    /\ ~pollActive
    /\ generation < MaxGeneration
    /\ retained = {}
    /\ generation' = generation + 1
    /\ pollActive' = TRUE
    /\ evidence' = [p \in Producers |-> "running"]
    /\ rejected' = FALSE
    /\ UNCHANGED <<retained, done, timedOut, lifecycleLock, rejectedEvidence>>

RejectStart ==
    /\ lifecycleLock = "free"
    /\ ~pollActive
    /\ retained # {}
    /\ rejected' = TRUE
    /\ rejectedEvidence' = evidence
    /\ UNCHANGED <<generation, pollActive, retained, done, timedOut, evidence, lifecycleLock>>

ActiveStart ==
    /\ lifecycleLock = "free"
    /\ pollActive
    /\ UNCHANGED vars

Next == BeginStop \/ FinishStop \/ Start \/ RejectStart \/ ActiveStart
        \/ (\E p \in Producers : Complete(p))
Spec == Init /\ [][Next]_vars /\ WF_vars(FinishStop)

TypeOK ==
    /\ generation \in 1..MaxGeneration
    /\ pollActive \in BOOLEAN
    /\ retained \subseteq Producers
    /\ done \subseteq Producers
    /\ timedOut \subseteq Producers
    /\ evidence \in [Producers -> EvidenceStates]
    /\ lifecycleLock \in {"free", "stop"}
    /\ rejected \in BOOLEAN
    /\ rejectedEvidence \in [Producers -> EvidenceStates]
NoGenerationOverlap == generation > 1 => retained = {}
RejectedEvidencePreserved == rejected => evidence = rejectedEvidence
StopReturns == [](lifecycleLock = "stop" ~> lifecycleLock = "free")

PendingRetained == /\ lifecycleLock = "free"
                   /\ ~pollActive
                   /\ retained \ done # {}
                   /\ timedOut # {}
LateCompletedRetained == /\ lifecycleLock = "free"
                         /\ retained # {}
                         /\ retained \subseteq done
                         /\ \E p \in retained : evidence[p] = "completed_late"
CleanRestart == generation = 2 /\ retained = {} /\ pollActive
EmptyStop == Producers = {} /\ ~pollActive /\ lifecycleLock = "free"
=============================================================================

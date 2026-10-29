------------------------ MODULE SpotPartialStartup ------------------------
EXTENDS Naturals, Sequences

(* One ASGI lifespan attempt and its finally cleanup; no competing control
   shutdown. Source: backend/app.py lifespan 1757-1962, probes 485-589,
   evidence helpers 3698-3792; spot_api.py start 4632-4715, stop 4723-4868,
   shutdown snapshot 4933-4965.
   Acquisition tokens follow fact owner, journal, image owner, monitor,
   transport, poll. A token means ownership, not a running thread. Monitor
   allocation precedes monitor.start: both before/after-start faults map to
   stage 4. Internal startup monitor cleanup is coalesced into StopPoll.
   FailureStages=0..6 inject ordinary startup Exceptions at each ownership
   boundary; 7 means successful startup followed by a normal lifespan exit.
   StopModes: 0=success; 1=one selected incomplete/pending case whose snapshot
   reports tasks_settled=FALSE (not every incomplete snapshot has this value);
   2=Exception after real cleanup with complete snapshot; 3=Exception with
   retained ownership but a stale complete snapshot, an adversarial caller
   input not demonstrated reachable after startup resets shutdown evidence.
   Complete implies tasks_settled in the same consistent snapshot, including
   mode 3. app.py probes tasks_settled independently of the stop exception:
   modes 0,2,3 therefore permit journal close while mode 3 remains a failure.
   Journal helper success is assumed, not a proof of producer safety when an
   adversarial snapshot lies about actual ownership. Other retained tokens
   in mode 3 remain unresolved. Independent image/fact cleanup succeeds here.
   Retained tokens are explicitly unresolved, not
   modeled as forcibly reclaimed. Other service cleanup, evidence writers,
   persistence bytes, repeated cancellation and BaseException are excluded.
   Logging/evidence and cleanup helpers must return without an unmodeled
   exception or hang. WF(Next) is caller scheduling/helper-return progress,
   NOT a whole-application wall-clock deadline or forced-stop guarantee.
   Instance release means the finally release call, not OS unlink success.
*)
CONSTANTS FailureStages, StopModes
VARIABLE s
vars == <<s>>
Owners == <<"fact", "journal", "image", "monitor", "transport", "poll">>
Resources == {"fact", "journal", "image", "monitor", "transport", "poll"}
PollResources == {"fact", "monitor", "transport", "poll"}
Phases == {"start", "allocate", "cleanup", "image", "probe", "journal", "decide", "release", "done"}

Init ==
    \E f \in FailureStages, m \in StopModes:
      s = [pc |-> "start", failAt |-> f, mode |-> m, stage |-> 0,
           attempted |-> FALSE, primary |-> FALSE, retained |-> {},
           allocated |-> {}, cleanupCalled |-> FALSE, stopRaised |-> FALSE,
           initialStop |-> FALSE, snapshotComplete |-> FALSE,
           snapshotTasksSettled |-> FALSE,
           pollStopped |-> FALSE, failed |-> FALSE, unresolved |-> {},
           error |-> "none", evidenceCode |-> 0, instanceHeld |-> TRUE]

Begin ==
    /\ s.pc = "start"
    /\ s' = [s EXCEPT !.attempted = TRUE, !.pc = "allocate"]

Allocate ==
    /\ s.pc = "allocate"
    /\ s.stage < 6 /\ s.stage # s.failAt
    /\ s' = [s EXCEPT !.stage = @ + 1,
             !.retained = @ \cup {Owners[s.stage + 1]},
             !.allocated = @ \cup {Owners[s.stage + 1]}]

StartupExit ==
    /\ s.pc = "allocate"
    /\ s.stage = s.failAt \/ s.stage = 6
    /\ s' = [s EXCEPT !.primary = (s.failAt # 7), !.pc = "cleanup"]

StopPoll ==
    /\ s.pc = "cleanup"
    /\ s' = [s EXCEPT !.cleanupCalled = s.attempted,
             !.stopRaised = (s.attempted /\ s.mode \in {2, 3}),
             !.initialStop = (s.attempted /\ s.mode = 0),
             !.snapshotComplete = (s.mode \in {0, 2, 3}),
             !.snapshotTasksSettled = (s.mode \in {0, 2, 3}),
             !.retained = IF s.attempted /\ s.mode \in {0, 2}
                          THEN @ \ PollResources ELSE @,
             !.pc = "image"]

IndependentDrains ==
    /\ s.pc = "image"
    /\ s' = [s EXCEPT !.retained = IF s.attempted
                          THEN @ \ {"image", "fact"} ELSE @,
             !.pc = "probe"]

FinalProbe ==
    /\ s.pc = "probe"
    /\ s' = [s EXCEPT !.pollStopped = (~s.stopRaised /\ (s.initialStop \/ s.snapshotComplete)),
             !.pc = "journal"]

CloseJournal ==
    /\ s.pc = "journal"
    /\ s' = [s EXCEPT !.retained = IF s.attempted /\ (s.pollStopped \/ s.snapshotTasksSettled)
                          THEN @ \ {"journal"} ELSE @,
             !.failed = (s.attempted /\ ~s.pollStopped),
             !.pc = "decide"]

Decide ==
    /\ s.pc = "decide"
    /\ s' = [s EXCEPT !.error = IF s.primary THEN "startup"
                          ELSE IF s.failed THEN "shutdown" ELSE "none",
             !.evidenceCode = IF s.primary \/ s.failed THEN 2 ELSE 0,
             !.unresolved = s.retained, !.pc = "release"]

Release ==
    /\ s.pc = "release"
    /\ s' = [s EXCEPT !.instanceHeld = FALSE, !.pc = "done"]

Terminal == /\ s.pc = "done" /\ UNCHANGED s
Next == Begin \/ Allocate \/ StartupExit \/ StopPoll \/ IndependentDrains
        \/ FinalProbe \/ CloseJournal \/ Decide \/ Release \/ Terminal
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)

TypeOK == /\ s.pc \in Phases /\ s.stage \in 0..6
          /\ s.retained \subseteq Resources /\ s.allocated \subseteq Resources
          /\ s.unresolved \subseteq Resources /\ s.error \in {"none", "startup", "shutdown"}
          /\ s.evidenceCode \in {0, 2}
CleanupDispatched == s.pc = "done" => s.cleanupCalled
PrimaryPreserved == s.pc = "done" /\ s.primary => s.error = "startup"
StopExceptionSticky == s.pc \in {"release", "done"} /\ s.stopRaised
                       => s.failed /\ s.evidenceCode = 2 /\ s.error # "none"
ResourceAccounted == s.pc = "done" =>
                     /\ s.unresolved = s.retained
                     /\ (s.retained # {} => s.failed)
ReleaseCalled == s.pc = "done" => ~s.instanceHeld
LifecycleReturns == <> (s.pc = "done")

BeforeMonitorFailure == s.pc = "done" /\ s.failAt = 3 /\ s.error = "startup"
MonitorOwnedFailure == s.pc = "done" /\ s.failAt = 4 /\ s.error = "startup"
CompleteSnapshotWithStopException == s.pc = "done" /\ s.mode = 2 /\ s.failed
PreviousCompleteWithStopException == s.pc = "done" /\ s.mode = 3 /\ s.failed /\ s.retained # {}
                                    /\ s.snapshotTasksSettled /\ "journal" \notin s.retained
SuccessfulClose == s.pc = "done" /\ s.failAt = 7 /\ s.mode = 0 /\ s.error = "none"
=============================================================================

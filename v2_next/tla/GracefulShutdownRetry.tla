---- MODULE GracefulShutdownRetry ----
(* Candidate native shutdown retry protocol. Source correspondence:
   backendProcessLifecycle.js:28-275 stopProcessTree/requestShutdown/forceStop/onClose;
   277-312 isVerifiedGracefulShutdownResult/createBackendCloseoutGate.
   backendControlClient.js:83-202 requestBackendGracefulShutdown:
   generation-bound authenticated POST, fresh HTTP request, absolute timeout
   classified as SFL_SHUTDOWN_TIMEOUT; target mismatch as
   SFL_SHUTDOWN_TARGET_CHANGED; settle-once response/error callbacks.
   main.js:649-671 backendGenerationIds binding to child, 727-775
   requestBackendGracefulShutdown/stopBackendProcess, 909-931 verified stop before quit.
   backend/app.py:2521-2527 _require_control_shutdown_access, 3945-4067
   _run_control_shutdown, 4069-4089 _schedule_control_shutdown/shutdown:
   generation guard, one active task in one event loop, actual child exit.

   One shutdown attempt for one child and one listening server (could be
   a foreign generation). Electron invokes one local HTTP request at a time.
   An expired/destroyed request may already have reached the endpoint, or a
   detached delivery can reach it later. Detached requests of the same
   generation are represented by one Boolean pending-delivery capability:
   repeated independently delivered requests can overlap the active task.
   A connection refusal proves that invocation did not reach the endpoint.
   Generic rejection deliberately has the existing force-after-grace policy
   unless a preceding timeout or refusal is still unresolved.
   HTTP409 or observed main-process child/generation replacement is terminal
   target-changed failure. The Electron request always supplies the header;
   direct legacy clients omitting it are outside this model.
   The timeout and refusal budgets count retries, not initial attempts.
   A tagged timeout remains unresolved until a successful 2xx callback, or
   the attempt settles. No force if a request is still locally pending,
   a tagged timeout is unresolved, refusal remains unresolved, or the child
   exit has been recorded without its close event.
   Timers are event actions; the one-second delay and original grace deadline
   are abstract scheduling points, not wall-clock inequalities. Weak
   fairness on the original deadline and force callback/timeout guarantees
   a terminal result, even if backend delivery/response/normal exit never
   occur. Actual close/exit outcomes and user-independent child exit are
   nondeterministic; no fairness assumes a successful close.
   The initial already-exited branch and outer subsequent attempts are
   outside this model. The verified result is non-forced observed exit code
   zero with no signal; forced termination never verifies the backend gate.
   No OS process tree behavior, network packet order, token cryptography,
   Node event-loop timer precision, Python closeout byte integrity or
   dynamic restart after this attempt is verified here. The backend task
   cannot finish normally while the server remains listening (os._exit);
   independent task cancellation/failure is outside the bounded protocol.
*)
EXTENDS Naturals
CONSTANTS TimeoutLimit, RefusalLimit, Listener, MayChange, IndependentExit
Child == 1
Other == 2
MaxAttempts == TimeoutLimit + RefusalLimit + 1

VARIABLES w, backend
vars == <<w, backend>>

Terminal == w.pc \in {"verified","failed","forced"}
AttemptActive == ~Terminal /\ w.pc # "forcing"
RequestPending == w.pc = "inflight"
HasExited == backend.exit # "none"
Match(gen) == gen = Listener
CanDeliver == Listener # Child \/ ~HasExited

Init ==
    /\ w = [pc |-> "ready", wire |-> "none", gen |-> 0,
             sends |-> 0, timeoutCount |-> 0, refusalCount |-> 0,
             uncertain |-> FALSE, seenTimeout |-> FALSE, refused |-> FALSE,
             last |-> "none", reason |-> "none", binding |-> TRUE,
             mismatch |-> FALSE, forced |-> FALSE, forceUnsafe |-> FALSE,
             badSend |-> FALSE, late |-> FALSE, lateGen |-> 0,
             deliveredTimeout |-> FALSE]
    /\ backend = [closeouts |-> 0, forGen |-> 0, duplicate |-> FALSE,
                   lateDelivered |-> FALSE, exit |-> "none", closed |-> FALSE]

\* queueMicrotask initial invocation or the one sequential retry timer.
Send ==
    /\ w.pc \in {"ready","retry"} /\ ~HasExited /\ w.binding
    /\ w' = [w EXCEPT !.pc = "inflight", !.wire = "undelivered",
              !.gen = Child, !.sends = @ + 1, !.last = "none",
              !.badSend = @ \/ HasExited \/ ~AttemptActive \/ ~w.binding]
    /\ UNCHANGED backend

ChangeBinding ==
    /\ MayChange /\ w.binding /\ AttemptActive
    /\ w' = [w EXCEPT !.binding = FALSE]
    /\ UNCHANGED backend

RejectChangedBinding ==
    /\ w.pc \in {"ready","retry"} /\ ~HasExited /\ ~w.binding
    /\ w' = [w EXCEPT !.pc = "failed", !.mismatch = TRUE,
              !.reason = "target-change", !.last = "target-change"]
    /\ UNCHANGED backend

\* Backend auth/generation check and task-set guard run without a suspension.
Schedule(b,gen,late) ==
    IF CanDeliver /\ Match(gen)
    THEN IF b.closeouts = 0
         THEN [b EXCEPT !.closeouts = @ + 1, !.forGen = Listener,
                      !.lateDelivered = @ \/ late]
         ELSE [b EXCEPT !.duplicate = TRUE, !.lateDelivered = @ \/ late]
    ELSE b

DeliverCurrent ==
    /\ RequestPending /\ w.wire = "undelivered" /\ CanDeliver
    /\ w' = [w EXCEPT !.wire = IF Match(w.gen) THEN "delivered" ELSE "rejected"]
    /\ backend' = Schedule(backend,w.gen,FALSE)

\* An earlier request's late delivery can overlap a retry; it has no live
\* local callback after its timeout, so it cannot settle the new request.
DeliverDetached ==
    /\ w.late /\ CanDeliver
    /\ w' = [w EXCEPT !.late = FALSE]
    /\ backend' = Schedule(backend,w.lateGen,TRUE)

DropDetached ==
    /\ w.late
    /\ w' = [w EXCEPT !.late = FALSE]
    /\ UNCHANGED backend

\* Detach an undelivered request if local handling finishes first. One
\* retained capability is sufficient to expose duplicate-delivery races.
Detach(s) ==
    [s EXCEPT !.late = @ \/ (w.wire = "undelivered"),
              !.lateGen = IF w.wire = "undelivered" THEN w.gen ELSE @,
              !.wire = "none"]

Timeout ==
    /\ RequestPending /\ ~HasExited
    /\ w' = Detach([w EXCEPT !.timeoutCount = @ + 1,
          !.uncertain = TRUE, !.seenTimeout = TRUE, !.last = "timeout",
          !.deliveredTimeout = @ \/ w.wire = "delivered",
          !.pc = IF w.timeoutCount < TimeoutLimit THEN "retry" ELSE "waiting"])
    /\ UNCHANGED backend

Refusal ==
    /\ RequestPending /\ w.wire = "undelivered" /\ ~HasExited
    /\ w' = [w EXCEPT !.wire = "none", !.refusalCount = @ + 1,
              !.refused = TRUE, !.last = "refusal",
              !.pc = IF w.refusalCount < RefusalLimit THEN "retry"
                     ELSE IF w.uncertain THEN "waiting" ELSE "failed",
              !.reason = IF w.refusalCount >= RefusalLimit /\ ~w.uncertain
                         THEN "request-error" ELSE @]
    /\ UNCHANGED backend

GenericError ==
    /\ RequestPending /\ ~HasExited
    /\ w' = Detach([w EXCEPT !.last = "generic",
              !.pc = IF w.refused /\ ~w.uncertain THEN "failed" ELSE "waiting",
              !.reason = IF w.refused /\ ~w.uncertain THEN "request-error" ELSE @])
    /\ UNCHANGED backend

TargetError ==
    /\ RequestPending /\ w.wire = "rejected" /\ ~HasExited
    /\ w' = [w EXCEPT !.wire = "none", !.pc = "failed",
              !.mismatch = TRUE, !.reason = "target-change", !.last = "target-change"]
    /\ UNCHANGED backend

Success2xx ==
    /\ RequestPending /\ w.wire = "delivered" /\ ~HasExited
    /\ w' = [w EXCEPT !.wire = "none", !.pc = "waiting", !.last = "2xx",
              !.uncertain = FALSE, !.seenTimeout = FALSE, !.refused = FALSE]
    /\ UNCHANGED backend

\* Represents actual exit status recorded by the child process object.
RecordExit(code) ==
    /\ ~HasExited
    /\ (backend.forGen = Child \/ IndependentExit \/ w.pc = "forcing")
    /\ backend' = [backend EXCEPT !.exit = code]
    /\ UNCHANGED w

ObserveClose ==
    /\ HasExited /\ ~backend.closed
    /\ backend' = [backend EXCEPT !.closed = TRUE]
    /\ w' = IF Terminal THEN w ELSE Detach([w EXCEPT
              !.pc = IF w.pc = "forcing" THEN "forced"
                     ELSE IF backend.exit = "zero" THEN "verified" ELSE "failed",
              !.reason = IF w.pc = "forcing" THEN "force-close"
                         ELSE IF backend.exit = "zero" THEN "normal-close" ELSE "bad-exit"])

\* No retry re-arms the original grace deadline.
UnsafeToForce == HasExited \/ RequestPending \/ w.uncertain \/ w.refused
GraceDeadline ==
    /\ AttemptActive
    /\ w' = Detach([w EXCEPT !.pc = IF UnsafeToForce THEN "failed" ELSE "forcing",
              !.reason = IF UnsafeToForce THEN "deadline" ELSE "force",
              !.forced = @ \/ ~UnsafeToForce,
              !.forceUnsafe = @ \/ (~UnsafeToForce /\
                              (HasExited \/ RequestPending \/ w.uncertain \/ w.refused))])
    /\ UNCHANGED backend

\* kill callback success/missing/error or forceClose timeout. The outer
\* closeout gate rejects every forced result, regardless of exit code.
ForceSettles ==
    /\ w.pc = "forcing"
    /\ w' = [w EXCEPT !.pc = "forced", !.reason = "force-result"]
    /\ UNCHANGED backend

Next == Send \/ ChangeBinding \/ RejectChangedBinding \/ DeliverCurrent
        \/ DeliverDetached \/ DropDetached \/ Timeout \/ Refusal \/ GenericError
        \/ TargetError \/ Success2xx \/ (\E code \in {"zero","bad","signal"}: RecordExit(code))
        \/ ObserveClose \/ GraceDeadline \/ ForceSettles \/ UNCHANGED vars

Spec == Init /\ [][Next]_vars /\ WF_vars(GraceDeadline) /\ WF_vars(ForceSettles)

TypeOK ==
    /\ w.pc \in {"ready","inflight","retry","waiting","forcing","verified","failed","forced"}
    /\ w.wire \in {"none","undelivered","delivered","rejected"}
    /\ w.last \in {"none","timeout","refusal","generic","2xx","target-change"}
    /\ w.reason \in {"none","target-change","request-error","normal-close","bad-exit",
                     "force","force-close","force-result","deadline"}
    /\ w.gen \in 0..2 /\ w.lateGen \in 0..2
    /\ w.sends \in Nat /\ w.timeoutCount \in Nat /\ w.refusalCount \in Nat
    /\ w.uncertain \in BOOLEAN /\ w.seenTimeout \in BOOLEAN /\ w.refused \in BOOLEAN
    /\ w.binding \in BOOLEAN /\ w.mismatch \in BOOLEAN /\ w.forced \in BOOLEAN
    /\ w.forceUnsafe \in BOOLEAN /\ w.badSend \in BOOLEAN /\ w.late \in BOOLEAN
    /\ w.deliveredTimeout \in BOOLEAN
    /\ backend.closeouts \in Nat /\ backend.forGen \in 0..2
    /\ backend.duplicate \in BOOLEAN /\ backend.lateDelivered \in BOOLEAN
    /\ backend.exit \in {"none","zero","bad","signal"} /\ backend.closed \in BOOLEAN

OneLocalRequest == (w.wire # "none") = RequestPending
RetryBound ==
    /\ w.sends <= MaxAttempts
    /\ w.timeoutCount <= TimeoutLimit + 1
    /\ w.refusalCount <= RefusalLimit + 1

RetryPolicy ==
    /\ (w.pc = "retry" /\ w.last = "timeout") => w.timeoutCount <= TimeoutLimit
    /\ (w.pc = "waiting" /\ w.last = "timeout") => w.timeoutCount > TimeoutLimit
    /\ (w.pc = "retry" /\ w.last = "refusal") => w.refusalCount <= RefusalLimit
    /\ (w.pc = "waiting" /\ w.last = "refusal") =>
                  w.refusalCount > RefusalLimit /\ w.uncertain
    /\ (w.pc = "failed" /\ w.last = "refusal" /\ w.reason = "request-error") =>
                  w.refusalCount > RefusalLimit

TimeoutSticky == w.uncertain = w.seenTimeout
AmbiguousNotEarlyFailure == (w.pc = "failed" /\ w.reason = "request-error") => ~w.uncertain
NoUnsafeForce == ~w.forceUnsafe /\ (w.forced => ~w.uncertain /\ ~w.refused)
NoLateDispatch == ~w.badSend
RequestGeneration == w.sends > 0 => w.gen = Child
BackendGeneration == backend.forGen \in {0,Child}
OnlyOneCloseout == backend.closeouts <= 1
MismatchTerminal == w.mismatch => w.pc = "failed" /\ w.reason = "target-change" /\ ~w.forced
NoFalseVerified ==
    w.pc = "verified" => backend.exit = "zero" /\ backend.closed /\ ~w.forced
CallerSettles == ~Terminal ~> Terminal

TimeoutRetry == w.pc = "retry" /\ w.last = "timeout"
RefusalRetry == w.pc = "retry" /\ w.last = "refusal"
TimeoutExhausted == w.pc = "waiting" /\ w.last = "timeout"
RefusalExhausted == w.pc = "failed" /\ w.last = "refusal" /\ w.reason = "request-error"
RefusalExhaustedAfterTimeout == w.pc = "waiting" /\ w.last = "refusal" /\ w.uncertain
AcceptedReplyLost == w.deliveredTimeout /\ backend.closeouts = 1
LateDuplicate == backend.lateDelivered /\ backend.duplicate
AmbiguityCleared == w.pc = "waiting" /\ w.last = "2xx" /\ w.timeoutCount > 0
ClosedBeforeRetry == w.pc = "verified" /\ w.last = "timeout"
CloseBeforeSend == w.pc = "verified" /\ w.sends = 0
NonzeroClose == w.pc = "failed" /\ w.reason = "bad-exit" /\ backend.exit = "bad"
SignalClose == w.pc = "failed" /\ w.reason = "bad-exit" /\ backend.exit = "signal"
DeadlineUncertain == w.pc = "failed" /\ w.reason = "deadline" /\ w.uncertain
DeadlinePending == w.pc = "failed" /\ w.reason = "deadline" /\ w.last = "none"
                   /\ w.sends > 0 /\ ~w.uncertain /\ ~w.refused /\ ~HasExited
DeadlineRefused == w.pc = "failed" /\ w.reason = "deadline" /\ w.refused /\ ~w.uncertain
ExitRecordedBeforeClose == w.pc = "failed" /\ w.reason = "deadline" /\ HasExited /\ ~backend.closed
TargetHttpRejected == w.pc = "failed" /\ w.mismatch /\ Listener = Other /\ w.sends > 0
TargetChangedBeforeSend == w.pc = "failed" /\ w.mismatch /\ w.sends = 0
TargetChangedAfterTimeout == w.pc = "failed" /\ w.mismatch /\ w.timeoutCount > 0
ForceWithoutAmbiguity == w.pc = "forcing" /\ ~w.uncertain /\ ~w.refused /\ w.last = "generic"
ForceCloseNotVerified == w.pc = "forced" /\ backend.closed
====

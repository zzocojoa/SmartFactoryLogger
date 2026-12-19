---- MODULE LateControlShutdown ----
EXTENDS Naturals

\* Electron controller: backendProcessLifecycle.js:5-6 (limits), 75-149
\* (ownership, cancellation and close), 151-190 (grace) and 192-242 (one
\* request and retry timer). Loopback transport: backendControlClient.js:91-175.
\* main.js:726-793 supplies the one child, request and control token. One model
\* action is one event-loop callback or asynchronous transport/child transition.
\* No mutex is needed in this model. Main's process tracking across attempts is
\* outside the model; the one stop is for a single fixed process generation.
\*
\* Scope: initial success or connection refusal and the resulting retry,
\* including an unrelated terminal error after a refusal. Legacy initial
\* non-refusal errors/force and an initial request outliving the much longer
\* grace period are outside the model. Delays are abstract timer events.
\* Once armed, timers, transport completion and delivery of an actual child
\* close are weakly fair. Backend listening and natural exit are optional;
\* rejection/force initiation, not a successful process kill, is terminal.
\* On settlement the controller drops ownership of the one request slot; a
\* transport callback already in flight may subsequently return and is ignored.

CONSTANT MaxAttempts

VARIABLES pc, child, wire, attempts, inFlight, refused, accepted,
          retry, grace, failure, sentAfterExit

worker == <<pc, attempts, inFlight, refused, accepted, retry, grace,
            failure, sentAfterExit>>
vars == <<worker, child, wire>>

Init == /\ pc = "queued"
        /\ child = "starting"
        /\ wire = "idle"
        /\ attempts = 0
        /\ inFlight = 0
        /\ refused = FALSE
        /\ accepted = FALSE
        /\ retry = FALSE
        /\ grace = TRUE
        /\ failure = "none"
        /\ sentAfterExit = FALSE

Settled == pc \in {"closed", "failed", "forced"}

Settle(final, why) ==
    /\ pc' = final
    /\ failure' = why
    /\ wire' = "idle"
    /\ inFlight' = 0
    /\ retry' = FALSE
    /\ grace' = FALSE
    /\ UNCHANGED <<child, attempts, refused, accepted, sentAfterExit>>

Open == /\ child = "starting"
        /\ ~Settled
        /\ child' = "listening"
        /\ UNCHANGED <<worker, wire>>

Exit == /\ child # "exited"
        /\ ~Settled
        /\ child' = "exited"
        /\ UNCHANGED <<worker, wire>>

Close == /\ child = "exited"
         /\ ~Settled
         /\ Settle("closed", "none")

MayDispatch == /\ (pc = "queued" \/ (pc = "retry" /\ retry))
               /\ child # "exited"

Dispatch == /\ MayDispatch
            /\ attempts < MaxAttempts
            /\ attempts' = attempts + 1
            /\ inFlight' = inFlight + 1
            /\ pc' = "request"
            /\ wire' = "connecting"
            /\ retry' = FALSE
            /\ sentAfterExit' = (sentAfterExit \/ child = "exited")
            /\ UNCHANGED <<child, refused, accepted, grace, failure>>

Connect == /\ pc = "request"
           /\ wire = "connecting"
           /\ child # "exited"
           /\ IF child = "starting"
              THEN wire' = "refusal"
              ELSE wire' \in (IF refused THEN {"ok", "other"} ELSE {"ok"})
           /\ UNCHANGED <<worker, child>>

ObserveRefusal ==
    /\ pc = "request"
    /\ wire = "refusal"
    /\ child # "exited"
    /\ refused' = TRUE
    /\ inFlight' = 0
    /\ wire' = "idle"
    /\ IF attempts < MaxAttempts
       THEN /\ pc' = "retry"
            /\ retry' = TRUE
            /\ UNCHANGED <<grace, failure>>
       ELSE /\ pc' = "failed"
            /\ retry' = FALSE
            /\ grace' = FALSE
            /\ failure' = "exhausted"
    /\ UNCHANGED <<child, attempts, accepted, sentAfterExit>>

ObserveOK == /\ pc = "request"
             /\ wire = "ok"
             /\ child # "exited"
             /\ pc' = "closing"
             /\ accepted' = TRUE
             /\ inFlight' = 0
             /\ wire' = "idle"
             /\ UNCHANGED <<child, attempts, refused, retry, grace,
                             failure, sentAfterExit>>

ObserveOther == /\ pc = "request"
                /\ wire = "other"
                /\ child # "exited"
                /\ Settle("failed", "other")

Reply == ObserveRefusal \/ ObserveOK \/ ObserveOther

GraceFailure == /\ grace /\ refused /\ ~accepted
                /\ ~Settled
                /\ child # "exited"
                /\ Settle("failed", "grace")

GraceForce == /\ grace /\ accepted
              /\ ~Settled
              /\ child # "exited"
              /\ Settle("forced", "none")

GraceAfterExit == /\ grace /\ child = "exited"
                  /\ ~Settled
                  /\ Settle("failed", "close-deadline")

Deadline == GraceFailure \/ GraceForce \/ GraceAfterExit

Terminal == Settled /\ UNCHANGED vars

Next == Open \/ Exit \/ Close \/ Dispatch \/ Connect \/ Reply \/ Deadline \/ Terminal

Spec == Init /\ [][Next]_vars
        /\ WF_vars(Dispatch) /\ WF_vars(Connect) /\ WF_vars(Reply)
        /\ WF_vars(Deadline) /\ WF_vars(Close)

TypeOK == /\ pc \in {"queued", "request", "retry", "closing", "closed", "failed", "forced"}
          /\ child \in {"starting", "listening", "exited"}
          /\ wire \in {"idle", "connecting", "refusal", "ok", "other"}
          /\ attempts \in 0..MaxAttempts
          /\ inFlight \in Nat
          /\ failure \in {"none", "other", "grace", "exhausted", "close-deadline"}
          /\ <<refused, accepted, retry, grace, sentAfterExit>> \in [1..5 -> BOOLEAN]

OneRequestSlot == inFlight = (IF pc = "request" THEN 1 ELSE 0)
NoForceBeforeAcceptance == (pc = "forced" /\ refused) => accepted
NoForceAfterExit == (pc = "forced") => child # "exited"
NoRequestsAfterExit == ~sentAfterExit
SettledClearsTimers == Settled => (~retry /\ ~grace)
RetryWaitIsArmed == (pc = "retry") => retry
EventuallySettled == <>Settled

AcceptedAfterRefusal == accepted /\ refused
RetryExhaustion == pc = "failed" /\ failure = "exhausted"
TimerPendingOnExit == child = "exited" /\ retry
GraceExpiredBeforeAcceptance == pc = "failed" /\ failure = "grace"
GraceExpiredAfterExit == pc = "failed" /\ failure = "close-deadline"

====

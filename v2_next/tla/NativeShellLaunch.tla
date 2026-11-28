---- MODULE NativeShellLaunch ----
(* One protocol target, recorded before modelling:
   Actors: 1/2 clients, existing Explorer, independent guarded owner, owned
   child, original result observer. Shared: pinned validity, exclusive durable
   intent, dispatch count/pending request, client/owner/child state, native
   evidence, observer status. Waits: COM reply may return or be lost; an accepted
   owner waits for its child or original deadline; owner loss requests eventual
   OS cleanup; observer waits for strict completed evidence. Resources: one
   atomic CreateNew intent and the existing qualified owned job/child.

   Source correspondence (whole files read, 2026-11-21):
   scripts/temperature-shell-launch-r1/invoke-shell-launch.ps1:15-18,23-90,
     91-103: pinned validation (including Lifecycle work equality at line 49);
     atomic intent; one ShellExecute; receipt says
     NOT_RUNTIME_VERIFIED; finally releases COM refs, not the new owned job.
     SHA256 1daff8d3080121e144a126f4c650cc9fd47f1da6003531a37b2469bd70484439.
   scripts/temperature-shell-launch-r1/README.md: required target/boundaries.
   scripts/field-v1028/invoke-field-run.template.ps1:163-197,264-269,273-342:
     qualified kill-on-close job (0x2000), suspended/assigned-before-resume
     start, deadline, idle accounting, finally close. SHA256
     d4237376c03afc729acd1158d206079c8a63bdfdb07c04d15ee9f1b75f3333ba.
   scripts/temperature-pair-verification/candidate_checkpoint_r1/invoke-rehash.ps1:
     44-92,100-148,190-196: unchanged qualified wrapper and lifecycle boundary.
     SHA256 7c4bf0a99972b9722f1d60e5d647c155f6374ff9a5ab3ba5ec3351f9c455c3a9.
   scripts/temperature-checkpoint-postcheck-r1/rehash_postcheck.py:390-438,
     559-608,647-720: terminal_receipt/controller_handoff/raw_handoff and
     source/hash binding. SHA256
     da0cf49d77e1560f8a4d11e4b2ba8a27a01e2fded2a51525f1a8ead4af7c0fb8.

   Assumptions/bounds: Clients in {1,2}; one immutable valid/invalid pinned
   request/profile; absent/present intent. Successful local IO, atomic CreateNew
   and durable marker with no automatic removal/retry. Same logged-in desktop
   user/session, live Explorer, unchanged qualified guard and Windows job
   semantics. A request can be dropped, including after a lost reply: Explorer
   acceptance/start has NO fairness requirement or eventual-start promise.

   ValidRequest abstracts the conjunction of the launcher's dispatch-before
   guards at lines 23-90: pinned bytes, identity/session, allowed operation,
   canonical work/contract/qualification and literal argv. It now includes
   work = pins.lifecycle_work for Lifecycle (line 49); invalid includes failure
   of that guard. It does not assert that every later wrapper/runtime check
   succeeds. AcquireOwnedChild is only the successful path after the unchanged
   wrapper's semantic validation; refusal/no-child remains an allowed absence
   of that transition. The guard predicates and their cryptographic/path
   implementation are abstracted, not individually executed by this model.
   This header refresh changes no model expression, property or matrix bound.

   AcquireOwnedChild abstracts successful CreateProcess(suspended)+Assign as
   one qualified acquisition; ResumeOwnedChild is separate. Owner-loss cleanup
   covers already assigned descendants; abrupt failure inside the pre-assignment
   native constructor is outside this abstraction. It is not proof that these
   two Windows calls are atomic. Job accounting is abstracted by ChildLive;
   one child represents all assigned descendants, not individual PID reuse.
   Owner loss and OS cleanup are separate steps; no instantaneous kill promise.

   Deadline is an abstract expiry of the ORIGINAL deadline, never an extension.
   Weak fairness is assumed only for Deadline, OsCleanup, OwnerClose and
   ObserveNative: a continuously enabled such action eventually runs. This is
   the eventual Windows termination / continuing original observer assumption.
   No scheduling fairness is assumed for clients, Explorer, startup or child
   success. No condition variable, queue slots, FIFO or integer representation
   is present in this caller-ownership protocol; those template rules do not
   apply. Unconditional stuttering is allowed; liveness checks expose omitted
   cleanup/polling rather than treating stopped choices as a TLC deadlock.

   StrictEvidence keeps completed temporal/native evidence, actual native exit0,
   owner exit0, job idle, raw/identity/contract closure and source binding as
   separate gates. Complete/rawBound/sourceBound are abstract facts chosen at
   child termination. Their byte-level checks (exact stages/counts, complete
   temporal footer, identities/times, caps, hashes/inventory, source closure)
   remain obligations of the unchanged external readers, not proved here.
   Observer acceptance is only eligibility of that native evidence contract;
   it never grants whole-task/release/minimum-RAM/source-postcheck PASS.
   Logoff/reboot/Explorer failure, Windows/COM internals and the historical
   stream-failure cause are not modelled. This is not full native TLC evidence.
*)
EXTENDS Naturals

CONSTANTS Clients, ValidRequest, InitialIntent
ClientIds == 1..Clients
ClientPC == {"validate", "claim", "dispatch", "wait", "returned", "exit0",
             "invalid", "denied", "lost"}

VARIABLES pc, connected, replyLost,
          intent, holder, dispatches, pending, launcher,
          owner, child, jobOwner, cleanupPending, terminationRequested, cleanupWitness,
          nativeComplete, nativeExit, rawBound, sourceBound, controllerResult,
          observer
clientState == <<pc, connected, replyLost>>
handoff == <<intent, holder, dispatches, pending, launcher>>
runtime == <<owner, child, jobOwner, cleanupPending, terminationRequested, cleanupWitness>>
evidence == <<nativeComplete, nativeExit, rawBound, sourceBound, controllerResult>>
vars == <<clientState, handoff, runtime, evidence, observer>>

OwnerLive == owner \in {"ready", "holding", "running", "draining"}
ChildLive == child \in {"suspendedOwned", "running"}
JobIdle == ~ChildLive
StrictEvidence == /\ nativeComplete
                  /\ nativeExit = "exit0"
                  /\ controllerResult = "exit0"
                  /\ JobIdle
                  /\ rawBound
                  /\ sourceBound

Init == /\ pc = [c \in ClientIds |-> "validate"]
        /\ connected = [c \in ClientIds |-> TRUE]
        /\ replyLost = FALSE
        /\ intent = InitialIntent /\ holder = 0
        /\ dispatches = 0 /\ pending = "none" /\ launcher = 0
        /\ owner = "none" /\ child = "none" /\ jobOwner = "none"
        /\ cleanupPending = FALSE /\ terminationRequested = FALSE /\ cleanupWitness = FALSE
        /\ nativeComplete = FALSE /\ nativeExit = "none"
        /\ rawBound = FALSE /\ sourceBound = FALSE /\ controllerResult = "none"
        /\ observer = "waiting"

Validate(c) == /\ connected[c] /\ pc[c] = "validate"
               /\ pc' = [pc EXCEPT ![c] = IF ValidRequest THEN "claim" ELSE "invalid"]
               /\ UNCHANGED <<connected, replyLost, handoff, runtime, evidence, observer>>

CreateIntent(c) == /\ connected[c] /\ pc[c] = "claim"
                   /\ ~intent
                   /\ intent' = TRUE /\ holder' = c
                   /\ pc' = [pc EXCEPT ![c] = "dispatch"]
                   /\ UNCHANGED <<connected, replyLost, dispatches, pending, launcher,
                                   runtime, evidence, observer>>

DenyExisting(c) == /\ connected[c] /\ pc[c] = "claim" /\ intent
                   /\ pc' = [pc EXCEPT ![c] = "denied"]
                   /\ UNCHANGED <<connected, replyLost, handoff, runtime, evidence, observer>>

Dispatch(c) == /\ connected[c] /\ pc[c] = "dispatch"
               /\ dispatches' = dispatches + 1
               /\ pending' = "submitted" /\ launcher' = c
               /\ pc' = [pc EXCEPT ![c] = "wait"]
               /\ UNCHANGED <<connected, replyLost, intent, holder, runtime, evidence, observer>>

ReturnReply(c) == /\ connected[c] /\ pc[c] = "wait"
                  /\ pc' = [pc EXCEPT ![c] = "returned"]
                  /\ UNCHANGED <<connected, replyLost, handoff, runtime, evidence, observer>>

ClientExit(c) == /\ connected[c] /\ pc[c] = "returned"
                 /\ connected' = [connected EXCEPT ![c] = FALSE]
                 /\ pc' = [pc EXCEPT ![c] = "exit0"]
                 /\ UNCHANGED <<replyLost, handoff, runtime, evidence, observer>>

ClientDisconnect(c) == /\ connected[c]
                       /\ connected' = [connected EXCEPT ![c] = FALSE]
                       /\ replyLost' = (replyLost \/ pc[c] = "wait")
                       /\ pc' = [pc EXCEPT ![c] = "lost"]
                       /\ UNCHANGED <<handoff, runtime, evidence, observer>>

ExplorerAccept == /\ pending = "submitted" /\ owner = "none"
                  /\ pending' = "accepted" /\ owner' = "ready"
                  /\ UNCHANGED <<clientState, intent, holder, dispatches, launcher, child,
                                  jobOwner, cleanupPending, terminationRequested, cleanupWitness, evidence, observer>>

ExplorerDrop == /\ pending = "submitted"
                /\ pending' = "dropped"
                /\ UNCHANGED <<clientState, intent, holder, dispatches, launcher, runtime, evidence, observer>>

AcquireOwnedChild == /\ owner = "ready" /\ child = "none"
                     /\ owner' = "holding" /\ child' = "suspendedOwned"
                     /\ jobOwner' = "owner"
                     /\ UNCHANGED <<clientState, handoff, cleanupPending,
                                     terminationRequested, cleanupWitness, evidence, observer>>

ResumeOwnedChild == /\ owner = "holding" /\ child = "suspendedOwned"
                    /\ owner' = "running" /\ child' = "running"
                    /\ UNCHANGED <<clientState, handoff, jobOwner, cleanupPending,
                                    terminationRequested, cleanupWitness, evidence, observer>>

ChildFinish == /\ owner = "running" /\ child = "running"
               /\ child' = "terminal" /\ owner' = "draining"
               /\ nativeComplete' \in BOOLEAN /\ nativeExit' \in {"exit0","nonzero"}
               /\ rawBound' \in BOOLEAN /\ sourceBound' \in BOOLEAN
               /\ UNCHANGED <<clientState, handoff, jobOwner, cleanupPending,
                               terminationRequested, cleanupWitness, controllerResult, observer>>

Deadline == /\ owner \in {"holding", "running"}
            /\ owner' = "draining" /\ cleanupPending' = TRUE
            /\ terminationRequested' = TRUE
            /\ UNCHANGED <<clientState, handoff, child, jobOwner, cleanupWitness, evidence, observer>>

LoseOwner == /\ OwnerLive
             /\ owner' = "lost"
             /\ jobOwner' = IF ChildLive THEN "os" ELSE "none"
             /\ cleanupPending' = ChildLive
             /\ UNCHANGED <<clientState, handoff, child, terminationRequested, cleanupWitness, evidence, observer>>

OsCleanup == /\ cleanupPending /\ ChildLive
             /\ child' = "terminal" /\ cleanupPending' = FALSE /\ cleanupWitness' = TRUE
             /\ jobOwner' = IF OwnerLive THEN "owner" ELSE "none"
             /\ nativeComplete' = FALSE /\ nativeExit' = "nonzero"
             /\ rawBound' = FALSE /\ sourceBound' = FALSE
             /\ UNCHANGED <<clientState, handoff, owner, terminationRequested,
                             controllerResult, observer>>

OwnerClose == /\ owner = "draining" /\ child = "terminal"
              /\ owner' = "closed" /\ jobOwner' = "none" /\ cleanupPending' = FALSE
              /\ controllerResult' = IF nativeExit = "exit0" /\ ~terminationRequested
                                      THEN "exit0" ELSE "failed"
              /\ UNCHANGED <<clientState, handoff, child, terminationRequested,
                              cleanupWitness, nativeComplete, nativeExit, rawBound, sourceBound, observer>>

ObserveNative == /\ observer = "waiting" /\ StrictEvidence
                 /\ observer' = "accepted"
                 /\ UNCHANGED <<clientState, handoff, runtime, evidence>>

Next == (\E c \in ClientIds : Validate(c) \/ CreateIntent(c) \/ DenyExisting(c) \/
                             Dispatch(c) \/ ReturnReply(c) \/ ClientExit(c) \/ ClientDisconnect(c))
        \/ ExplorerAccept \/ ExplorerDrop \/ AcquireOwnedChild \/ ResumeOwnedChild
        \/ ChildFinish \/ Deadline \/ LoseOwner \/ OsCleanup \/ OwnerClose \/ ObserveNative
        \/ UNCHANGED vars

Spec == Init /\ [][Next]_vars
        /\ WF_vars(Deadline) /\ WF_vars(OsCleanup)
        /\ WF_vars(OwnerClose) /\ WF_vars(ObserveNative)

TypeOK == /\ pc \in [ClientIds -> ClientPC] /\ connected \in [ClientIds -> BOOLEAN]
          /\ replyLost \in BOOLEAN /\ intent \in BOOLEAN /\ holder \in ClientIds \cup {0}
          /\ dispatches \in 0..Clients /\ launcher \in ClientIds \cup {0}
          /\ pending \in {"none", "submitted", "accepted", "dropped"}
          /\ owner \in {"none", "ready", "holding", "running", "draining", "closed", "lost"}
          /\ child \in {"none", "suspendedOwned", "running", "terminal"}
          /\ jobOwner \in {"none", "owner", "os", "client"}
          /\ cleanupPending \in BOOLEAN /\ terminationRequested \in BOOLEAN /\ cleanupWitness \in BOOLEAN
          /\ nativeComplete \in BOOLEAN /\ nativeExit \in {"none","exit0","nonzero"}
          /\ rawBound \in BOOLEAN /\ sourceBound \in BOOLEAN
          /\ controllerResult \in {"none", "exit0", "failed"}
          /\ observer \in {"waiting", "accepted"}

AtMostOneDispatch == dispatches <= 1 /\ (InitialIntent => dispatches = 0)
PinnedRequestRequired == ~ValidRequest => dispatches = 0
JobOwnership == /\ jobOwner # "client"
                /\ (ChildLive => jobOwner # "none")
                /\ (jobOwner = "owner" => OwnerLive)
                /\ (owner = "lost" /\ ChildLive => jobOwner = "os")
NativeSuccessOnly == observer = "accepted" => StrictEvidence

DisconnectPreservesRuntime ==
    (\E c \in ClientIds : connected[c] /\ ~connected'[c])
    => ((OwnerLive => OwnerLive') /\ (ChildLive => ChildLive'))
ClientLossContinuity == [][DisconnectPreservesRuntime]_vars
OwnerLossCleanup == (owner = "lost") ~> ~ChildLive
ObserverEventuallyAccepts == StrictEvidence ~> (observer = "accepted")

LostReply == replyLost /\ pending = "accepted"
CompetingDenial == Clients = 2 /\ dispatches = 1 /\ (\E c \in ClientIds : pc[c] = "denied")
LiveChildAfterClientLoss == OwnerLive /\ ChildLive /\ launcher # 0 /\ pc[launcher] = "lost"
OwnerLossAwaitingCleanup == owner = "lost" /\ ChildLive /\ cleanupPending
OwnerLossCleaned == owner = "lost" /\ child = "terminal" /\ jobOwner = "none" /\ cleanupWitness
ValidAcceptance == observer = "accepted"
DispatchReceiptWithoutSuccess == (\E c \in ClientIds : pc[c] \in {"returned","exit0"})
                                /\ ~nativeComplete /\ observer = "waiting"
InvalidRejected == ~ValidRequest /\ (\E c \in ClientIds : pc[c] = "invalid")
ExistingIntentDenied == InitialIntent /\ (\E c \in ClientIds : pc[c] = "denied")
====

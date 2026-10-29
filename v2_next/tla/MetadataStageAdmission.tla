----------------------- MODULE MetadataStageAdmission -----------------------
EXTENDS Naturals
(* Task 7.2, bounded staging admission only. Source: repository.py SHA256
   2105fb667c51ee713cab262bd53f9c84bffa4ce10379a37392f64664d8c5cdff.
   _stage_csv_sidecar_update 1887-1964; preflight/reserve/render 1904-1914;
   writer handoff 1917-1928; catch classification 1930-1958.
   _reserve_csv_output 959-975 atomically checks/charges under threading.Lock.
   Update RLock (532,1896) is held throughout this attempt. Captured generation,
   current receipt and prior-stage mapping are assumed stable except for this
   attempt; concurrent retirement/other CSV owner changes are not modeled.
   Peer models one aggregate admission sharing the runtime lock (823-828).
   mutex records runtime acquisition; each protected check/charge or catch
   classification is atomic. Peer gets one attempt, with weak fairness on its
   held-lock completion; no spurious waits or condition variable exists here.
   Python with-lock unwind is assumed; no longjmp. Accounting arithmetic,
   failure-dictionary/hash allocation (2569-2580), logging and lock operations
   may fail under OOM but those exits are outside the selected outcomes.
   Request is normalized workspace, NOT a proof of Python byte formula.
   One attempt; Base includes other stable charges, oldHeld is separately
   owned prior staging credit. Positive request and old credit; 0 capacity.
   Outcome 0 success,1 preflight budget,2 preflight invalid,3 render budget,
   4 render exception,5 source identity uncertainty before writer acquisition.
   Registered/Receipt distinguish caller state. InitialManual is sticky.
   Offline cases here start without a metadata-read hold or prior stage.
   Scope ENDS before writer I/O or at catch classification, before finally.
   In particular local content/update survive current finally: NO claim of
   cleanup/lifetime correctness beyond admission/handoff. New owned stage,
   retained handles/publication, nested suppression, later retry completion,
   read-returned payload, source construction, initial metadata are excluded.
   Receipt new intent is the input to newer-first retry selection at 2652-2674,
   2710-2714; those retries and capacity recovery are NOT executed here.
   WF is scheduling of finite local operations, NOT Python termination proof.
*)
CONSTANTS Capacity, Base, Request, Peer, Old, Registered, Receipt,
          InitialManual, Outcome, Active
ASSUME /\ Capacity \in Nat /\ Base \in Nat /\ Request \in Nat \ {0}
       /\ Peer \in Nat /\ Old \in BOOLEAN /\ Registered \in BOOLEAN
       /\ Receipt \in BOOLEAN /\ InitialManual \in BOOLEAN /\ Active \in BOOLEAN
       /\ Outcome \in 0..5 /\ (Receipt => Registered)
       /\ (Old => Registered) /\ (InitialManual => Registered)
       /\ Base + (IF Old THEN 1 ELSE 0) <= Capacity
VARIABLES o, charged, peerHeld, peerDone, oldHeld, oldStage, mutex
vars == <<o, charged, peerHeld, peerDone, oldHeld, oldStage, mutex>>
OldUnits == IF Old THEN 1 ELSE 0
Terminal == o.pc \in {"idle", "classified", "handed"}
Init == /\ o = [pc |-> IF Active THEN "gate" ELSE "idle", held |-> 0,
                reserved |-> FALSE, live |-> FALSE, renderCalls |-> 0,
                error |-> "none", preDenied |-> FALSE, retry |-> FALSE,
                intent |-> 0, manual |-> InitialManual, handCredit |-> 0]
        /\ charged = Base + OldUnits /\ peerHeld = 0 /\ peerDone = FALSE
        /\ oldHeld = OldUnits /\ oldStage = Old /\ mutex = "none"
Gate == /\ o.pc = "gate"
        /\ o' = [o EXCEPT !.pc = IF InitialManual THEN "catch" ELSE "preflight",
                          !.error = IF InitialManual THEN "uncertain" ELSE "none"]
        /\ UNCHANGED <<charged, peerHeld, peerDone, oldHeld, oldStage, mutex>>
Preflight == /\ o.pc = "preflight"
             /\ o' = [o EXCEPT !.pc = IF Outcome \in {1,2} THEN "catch" ELSE "reserve",
                               !.error = CASE Outcome = 1 -> "budget" [] Outcome = 2 -> "invalid" [] OTHER -> "none",
                               !.preDenied = (Outcome = 1)]
             /\ UNCHANGED <<charged, peerHeld, peerDone, oldHeld, oldStage, mutex>>
TakeReserve == /\ o.pc = "reserve" /\ mutex = "none"
               /\ mutex' = "owner" /\ o' = [o EXCEPT !.pc = "reserveLocked"]
               /\ UNCHANGED <<charged, peerHeld, peerDone, oldHeld, oldStage>>
Reserve == /\ o.pc = "reserveLocked" /\ mutex = "owner"
           /\ mutex' = "none"
           /\ IF charged + Request <= Capacity
                 THEN /\ charged' = charged + Request
                      /\ o' = [o EXCEPT !.pc = "render", !.held = Request, !.reserved = TRUE]
                 ELSE /\ charged' = charged
                      /\ o' = [o EXCEPT !.pc = "catch", !.error = "budget", !.preDenied = TRUE]
           /\ UNCHANGED <<peerHeld, peerDone, oldHeld, oldStage>>
Render == /\ o.pc = "render"
          /\ o' = [o EXCEPT !.renderCalls = 1, !.live = (Outcome \notin {3,4}),
                            !.pc = IF Outcome \in {3,4} THEN "catch" ELSE "validate",
                            !.error = CASE Outcome = 3 -> "budget" [] Outcome = 4 -> "render" [] OTHER -> "none"]
          /\ UNCHANGED <<charged, peerHeld, peerDone, oldHeld, oldStage, mutex>>
Validate == /\ o.pc = "validate"
            /\ o' = [o EXCEPT !.pc = IF Outcome = 5 THEN "catch" ELSE "handed",
                              !.error = IF Outcome = 5 THEN "uncertain" ELSE "none",
                              !.handCredit = IF Outcome = 5 THEN 0 ELSE o.held]
            /\ UNCHANGED <<charged, peerHeld, peerDone, oldHeld, oldStage, mutex>>
TakeCatch == /\ o.pc = "catch" /\ mutex = "none"
             /\ mutex' = "owner" /\ o' = [o EXCEPT !.pc = "catchLocked"]
             /\ UNCHANGED <<charged, peerHeld, peerDone, oldHeld, oldStage>>
Catch == /\ o.pc = "catchLocked" /\ mutex = "owner"
         /\ mutex' = "none"
         /\ LET retryable == Registered /\ Receipt /\ ~o.manual
                              /\ o.error = "budget" /\ ~o.reserved
            IN o' = [o EXCEPT !.pc = "classified", !.retry = retryable,
                              !.intent = IF retryable THEN 1 ELSE @,
                              !.manual = IF Registered /\ ~retryable THEN TRUE ELSE @]
         /\ UNCHANGED <<charged, peerHeld, peerDone, oldHeld, oldStage>>
Owner == Gate \/ Preflight \/ TakeReserve \/ Reserve \/ Render \/ Validate \/ TakeCatch \/ Catch
PeerTake == /\ ~peerDone /\ ~Terminal /\ mutex = "none"
            /\ mutex' = "peer" /\ UNCHANGED <<o, charged, peerHeld, peerDone, oldHeld, oldStage>>
PeerAdmission == /\ ~peerDone /\ mutex = "peer"
                 /\ mutex' = "none"
                 /\ IF charged + Peer <= Capacity
                       THEN /\ charged' = charged + Peer /\ peerHeld' = Peer
                       ELSE /\ UNCHANGED <<charged, peerHeld>>
                 /\ peerDone' = TRUE
                 /\ UNCHANGED <<o, oldHeld, oldStage>>
Next == Owner \/ PeerTake \/ PeerAdmission \/ (Terminal /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Owner) /\ WF_vars(PeerAdmission)
TypeOK == /\ o.pc \in {"idle","gate","preflight","reserve","reserveLocked","render","validate","catch","catchLocked","classified","handed"}
          /\ o.held \in Nat /\ o.renderCalls \in 0..1 /\ o.intent \in 0..1
          /\ o.reserved \in BOOLEAN /\ o.live \in BOOLEAN /\ o.preDenied \in BOOLEAN
          /\ o.retry \in BOOLEAN /\ o.manual \in BOOLEAN /\ o.handCredit \in Nat
          /\ o.error \in {"none","budget","invalid","render","uncertain"}
          /\ charged \in Nat /\ peerHeld \in Nat /\ peerDone \in BOOLEAN
          /\ oldHeld \in Nat /\ oldStage \in BOOLEAN /\ mutex \in {"none","owner","peer"}
BudgetBound == charged <= Capacity
Conservation == charged = Base + oldHeld + peerHeld + o.held
RenderReserved == (o.renderCalls > 0 \/ o.live) => (o.reserved /\ o.held = Request)
RetryHonest == o.retry => (o.preDenied /\ ~o.reserved /\ o.held = 0 /\ o.renderCalls = 0
                           /\ ~o.live /\ Registered /\ Receipt /\ ~InitialManual)
RetryIntent == (o.pc = "classified" /\ o.preDenied /\ Registered /\ Receipt /\ ~InitialManual)
               => (o.retry /\ o.intent = 1 /\ ~o.manual)
PriorStagePreserved == o.preDenied => (oldStage = Old /\ oldHeld = OldUnits)
ManualClassification == (o.pc = "classified" /\ Registered
                         /\ (o.reserved \/ o.error # "budget" \/ ~Receipt \/ InitialManual)) => o.manual
OfflineHonest == ~Registered => (~o.retry /\ o.intent = 0 /\ ~o.manual)
HandoffIntact == o.pc = "handed" => (o.live /\ o.reserved /\ o.held = Request
                                     /\ o.handCredit = Request /\ ~o.retry /\ ~o.manual)
Progress == <>Terminal
NoInvocation == o.pc = "idle"
UnrenderedRetry == o.pc = "classified" /\ o.retry /\ o.renderCalls = 0
OldStageRetry == UnrenderedRetry /\ oldStage /\ o.intent = 1
PeerWon == UnrenderedRetry /\ peerHeld > 0 /\ Outcome = 0
ReservedBudgetManual == o.pc = "classified" /\ Outcome = 3 /\ o.reserved /\ o.manual
RenderErrorManual == o.pc = "classified" /\ Outcome = 4 /\ o.manual
IdentityManual == o.pc = "classified" /\ Outcome = 5 /\ o.live /\ o.manual
NoReceiptManual == o.pc = "classified" /\ ~Receipt /\ Registered /\ o.manual
OfflineDenied == o.pc = "classified" /\ ~Registered /\ o.preDenied
ManualBlocked == o.pc = "classified" /\ InitialManual /\ o.renderCalls = 0
PreflightInvalid == o.pc = "classified" /\ Outcome = 2 /\ o.manual
PreflightBudgetRetry == UnrenderedRetry /\ Outcome = 1
Handed == o.pc = "handed"
=============================================================================

---- MODULE MetadataRenderReservation ----
(* Initial CSV metadata aggregate-text reservation protocol only.
   Source read in full: backend/FacilityData/repository.py (5360 lines,
   SHA256 2d22c651daf247ed81688a7049c67e0878c7a3eb500861a802522f86efa0a01c)
   and persistence_payload.py (190 lines,
   SHA256 078268b8ff3a3a33565d02212a73ad2ea2f649127b06a9a09443b37fa06a4a20).
   Preflight: repository 2505-2512 / persistence_payload 94-189; reserve:
   repository 959-975,2513-2515; render:2516; transfer text+reservation:
   2521-2526; retain on downstream error:2537-2544; clear before return:
   2549-2554. Existing retained recovery eventual release is2039-2065;
   this model stops at recovery handoff and does NOT prove that recovery.
   Shared budget is64MiB (:328); runtime mutex is threading.Lock (:591),
   not sidecar's RLock (:532). Each check+charge/release is one atomic
   critical section. No mutex is held across preflight/render/file phases,
   hence no explicit lock owner or condition-variable/wakeup state is needed.
   A peer denotes other compliant admissions sharing this same budget
   (823-828). One aggregate peer admission suffices for this one-attempt
   ownership property; this is not a multi-worker queue or delivery model.
   Assumptions: positive Request is a normalized workspace bound; exact
   characters*(width+8)+2*8192 arithmetic and scalar/container allocations
   are NOT proved here. Preflight can call json.dumps on individual scalars
   (:133,149); render means aggregate metadata JSON text only. Outer payload,
   fixed config strings, returned read payload and staging render(:1904)
   remain out of scope. Valid detached input is stable between phases.
   Mutex primitive works; arithmetic/assignments, exception handling and
   cleanup cannot themselves fail (OOM/interpreter/process death excluded).
   Outcome:0 successful writer return,1 preflight error,2 render error,
   3 downstream error retaining original recovery,4 identity failure before
   recovery. WriterReturn is an assumed response boundary, not file safety.
   Cancellation/stop cannot asynchronously abort this synchronous owner;
   stop/join/filesystem durability, subsequent recovery, and source-payload
   accounting are not checked. Active=FALSE is no invocation / idle exit.
   WF(Worker) assumes enabled owner steps eventually run; no fairness on
   peer choices and no claim that a retained reservation is eventually freed.
   Derived from the BoundedQueue template; this is a hand-written bounded
   abstraction, not a proof of Python execution or complete U05 accounting.
*)
EXTENDS Naturals
CONSTANTS Capacity, Base, Request, Peer, Outcome, Active
ASSUME /\ Capacity \in Nat /\ Base \in 0..Capacity
       /\ Request \in Nat \ {0} /\ Peer \in Nat
       /\ Outcome \in 0..4 /\ Active \in BOOLEAN
VARIABLES o, peer, charged
vars == <<o, peer, charged>>
Terminal == {"done", "denied", "retained"}
Init ==
  /\ o = [pc |-> IF Active THEN "preflight" ELSE "done", held |-> 0,
           live |-> FALSE, owner |-> "none", renderCalls |-> 0,
           succeeded |-> FALSE, acquired |-> 0, released |-> 0,
           handed |-> FALSE, handCredit |-> 0]
  /\ peer = [pc |-> "ready", held |-> 0]
  /\ charged = Base

Preflight ==
  /\ o.pc = "preflight"
  /\ o' = [o EXCEPT !.pc = IF Outcome = 1 THEN "denied" ELSE "reserve"]
  /\ UNCHANGED <<peer, charged>>
Reserve ==
  /\ o.pc = "reserve"
  /\ IF charged + Request <= Capacity
        THEN /\ o' = [o EXCEPT !.pc = "render", !.held = Request, !.acquired = 1]
             /\ charged' = charged + Request
        ELSE /\ o' = [o EXCEPT !.pc = "denied"]
             /\ UNCHANGED charged
  /\ UNCHANGED peer
Render ==
  /\ o.pc = "render"
  /\ o' = [o EXCEPT !.pc = IF Outcome \in {2,4} THEN "drop" ELSE "handoff",
           !.live = TRUE, !.owner = "local", !.renderCalls = 1,
           !.succeeded = Outcome # 2]
  /\ UNCHANGED <<peer, charged>>
Handoff ==
  /\ o.pc = "handoff"
  /\ o' = [o EXCEPT !.pc = "writer", !.owner = "writer",
           !.handed = TRUE, !.handCredit = o.held]
  /\ UNCHANGED <<peer, charged>>
WriterReturn ==
  /\ o.pc = "writer"
  /\ o' = [o EXCEPT !.pc = IF Outcome = 3 THEN "retained" ELSE "drop",
           !.owner = IF Outcome = 3 THEN "recovery" ELSE "local"]
  /\ UNCHANGED <<peer, charged>>
DropText ==
  /\ o.pc = "drop"
  /\ o' = [o EXCEPT !.pc = "release", !.live = FALSE, !.owner = "none"]
  /\ UNCHANGED <<peer, charged>>
Release ==
  /\ o.pc = "release"
  /\ o' = [o EXCEPT !.pc = "done", !.held = 0, !.released = 1]
  /\ charged' = charged - o.held
  /\ UNCHANGED peer
PeerAdmission ==
  /\ peer.pc = "ready"
  /\ IF charged + Peer <= Capacity
        THEN /\ peer' = [pc |-> "held", held |-> Peer]
             /\ charged' = charged + Peer
        ELSE /\ peer' = [pc |-> "denied", held |-> 0]
             /\ UNCHANGED charged
  /\ UNCHANGED o
Worker == Preflight \/ Reserve \/ Render \/ Handoff \/ WriterReturn \/ DropText \/ Release
Done == o.pc \in Terminal /\ UNCHANGED vars
Next == Worker \/ PeerAdmission \/ Done
Spec == Init /\ [][Next]_vars /\ WF_vars(Worker)

TypeOK ==
  /\ o.pc \in {"preflight","reserve","render","handoff","writer","drop","release"} \cup Terminal
  /\ o.held \in {0,Request} /\ o.live \in BOOLEAN /\ o.succeeded \in BOOLEAN
  /\ o.owner \in {"none","local","writer","recovery"}
  /\ o.renderCalls \in 0..1 /\ o.acquired \in 0..1 /\ o.released \in 0..1
  /\ o.handed \in BOOLEAN /\ o.handCredit \in {0,Request}
  /\ peer.pc \in {"ready","held","denied"} /\ peer.held \in {0,Peer}
  /\ charged \in Nat
BudgetBound == charged <= Capacity
Conservation == charged = Base + peer.held + o.held
TextReserved == o.live => (o.held = Request /\ o.owner # "none")
NoRenderOnDenied == o.pc = "denied" => (o.renderCalls = 0 /\ ~o.live /\ o.held = 0)
HandoffIntact == o.handed => (o.renderCalls = 1 /\ o.succeeded /\ o.handCredit = Request)
TerminalOwnership ==
  /\ (o.pc = "done" => (~o.live /\ o.held = 0 /\ o.owner = "none" /\ o.acquired = o.released))
  /\ (o.pc = "retained" => (o.live /\ o.held = Request /\ o.owner = "recovery" /\ o.released = 0))
Progress == <>(o.pc \in Terminal)
NoInvocation == ~Active /\ o.pc = "done" /\ o.renderCalls = 0
PreflightRejected == Outcome = 1 /\ o.pc = "denied"
BudgetRejected == Outcome # 1 /\ o.pc = "denied"
FullBeforeRender == o.pc = "render" /\ charged = Capacity
PeerWonRace == o.pc = "denied" /\ peer.held > 0 /\ Base + Request <= Capacity
RenderFailedClean == Outcome = 2 /\ o.pc = "done"
IdentityFailedClean == Outcome = 4 /\ o.pc = "done"
HandedToWriter == o.pc = "writer" /\ o.handed
RetainedRecovery == o.pc = "retained"
CleanReturn == Active /\ Outcome = 0 /\ o.pc = "done"
====

-------------------- MODULE MetadataStageLifetime --------------------
EXTENDS Naturals, TLC
(* Task 7.2: one staging frame + one aggregate peer, normalized workspace.
   repository.py aaf2516b1296cb1d4656449315cd380eb07b78a9bba03d69b628be92e5ee47d2.
   reserve/release 959-975; staging 1887-1970; complete 2050-2076;
   writer 2606-2642; selected later retry 2712-2746.
   Text/raw/update aliases share one reservation, not one charge per alias.
   Old denotes a retained prior call whose finally ALREADY completed, hence
   no old local-text alias. Active outer refresh -> nested suppression
   (1736-1741,1796-1800) is NOT VERIFIED here; the prior-frame assumption
   must NOT be used to claim that reentrant lifetime is safe.
   Outcome 0 publish; 1 open failure before ownership; 2 pre-update raw error;
   3 retained recoverable failure + selected successful later completion;
   4 retained manual failure (no automatic completion guarantee).
   Exception traceback may keep this frame alive: locals are explicitly
   cleared, not assumed collected. Other writer/publication-frame copies,
   arbitrary caller aliases, source/prepared payload, returned-read payload,
   exact Python byte formula, OS/RSS, allocation failure during cleanup,
   async interruption of lock/accounting and filesystem recovery are excluded.
   One serialized stage frame corresponds to update RLock; runtime Lock is
   explicit because peer admission races with reserve/return. All finite
   owner actions and the one peer attempt are weakly fair. No progress is
   asserted for manual recovery or actual external I/O that never returns. *)
CONSTANTS Capacity, Base, Request, Peer, Old, Outcome, Active
VARIABLES o, old, charged, peerHeld, peerDone, mutex
vars == <<o,old,charged,peerHeld,peerDone,mutex>>
OldUnits == IF Old THEN 1 ELSE 0
Init == /\ o = [pc |-> IF Active THEN "take" ELSE "done", held |-> 0,
                 text |-> FALSE, raw |-> FALSE, update |-> FALSE,
                 retained |-> FALSE, admitted |-> FALSE, releases |-> 0]
        /\ old = [held |-> OldUnits, text |-> Old, releases |-> 0]
        /\ charged = Base + OldUnits /\ peerHeld = 0
        /\ peerDone = FALSE /\ mutex = "none"
Take == /\ o.pc \in {"take","oldTake","takeRelease"} /\ mutex = "none"
        /\ mutex' = "owner"
        /\ o' = [o EXCEPT !.pc = CASE @ = "take" -> "locked"
                    [] @ = "oldTake" -> "oldRelease" [] OTHER -> "release"]
        /\ UNCHANGED <<old,charged,peerHeld,peerDone>>
Reserve == /\ o.pc = "locked" /\ mutex = "owner"
           /\ IF charged + Request <= Capacity
              THEN /\ o' = [o EXCEPT !.pc = "render", !.held = Request, !.admitted = TRUE]
                   /\ charged' = charged + Request
              ELSE /\ o' = [o EXCEPT !.pc = "done"] /\ UNCHANGED charged
           /\ mutex' = "none" /\ UNCHANGED <<old,peerHeld,peerDone>> \* reserve boundary
Render == /\ o.pc = "render"
          /\ o' = [o EXCEPT !.pc = "encode", !.text = TRUE]
          /\ UNCHANGED <<old,charged,peerHeld,peerDone,mutex>>
Encode == /\ o.pc = "encode"
          /\ o' = [o EXCEPT !.pc = IF Outcome = 2 THEN "cleanup" ELSE "construct", !.raw = TRUE]
          /\ UNCHANGED <<old,charged,peerHeld,peerDone,mutex>>
Construct == /\ o.pc = "construct"
             /\ o' = [o EXCEPT !.pc = "writer", !.update = TRUE, !.raw = FALSE]
             /\ UNCHANGED <<old,charged,peerHeld,peerDone,mutex>>
Writer == /\ o.pc = "writer"
          /\ o' = [o EXCEPT !.pc = IF Outcome = 1 THEN "cleanup" ELSE "oldDrop",
                             !.retained = Outcome \in {3,4}]
          /\ UNCHANGED <<old,charged,peerHeld,peerDone,mutex>>
OldDrop == /\ o.pc = "oldDrop"
           /\ old' = [old EXCEPT !.text = FALSE]
           /\ o' = [o EXCEPT !.pc = IF old.held > 0 THEN "oldTake" ELSE "cleanup"]
           /\ UNCHANGED <<charged,peerHeld,peerDone,mutex>>
OldRelease == /\ o.pc = "oldRelease" /\ mutex = "owner"
              /\ charged' = charged - old.held
              /\ old' = [old EXCEPT !.held = 0, !.releases = @ + 1]
              /\ o' = [o EXCEPT !.pc = "cleanup"] /\ mutex' = "none"
              /\ UNCHANGED <<peerHeld,peerDone>>
Cleanup == /\ o.pc = "cleanup"
           /\ o' = [o EXCEPT !.pc = "dropUpdate", !.text = FALSE, !.raw = FALSE]
           /\ UNCHANGED <<old,charged,peerHeld,peerDone,mutex>>
DropUpdate == /\ o.pc = "dropUpdate"
              /\ o' = [o EXCEPT !.pc = IF o.retained THEN "park" ELSE "takeRelease",
                                  !.update = IF o.retained THEN @ ELSE FALSE]
              /\ UNCHANGED <<old,charged,peerHeld,peerDone,mutex>>
LaterComplete == /\ o.pc = "park" /\ Outcome = 3
                 /\ o' = [o EXCEPT !.pc = "takeRelease", !.update = FALSE, !.retained = FALSE]
                 /\ UNCHANGED <<old,charged,peerHeld,peerDone,mutex>>
Release == /\ o.pc = "release" /\ mutex = "owner"
           /\ charged' = charged - o.held
           /\ o' = [o EXCEPT !.pc = "done", !.held = 0, !.releases = @ + 1]
           /\ mutex' = "none" /\ UNCHANGED <<old,peerHeld,peerDone>>
PeerTake == /\ ~peerDone /\ mutex = "none" /\ mutex' = "peer"
            /\ UNCHANGED <<o,old,charged,peerHeld,peerDone>>
PeerAdmit == /\ ~peerDone /\ mutex = "peer"
             /\ peerHeld' = IF charged + Peer <= Capacity THEN Peer ELSE 0
             /\ charged' = charged + peerHeld'
             /\ peerDone' = TRUE /\ mutex' = "none" /\ UNCHANGED <<o,old>>
Owner == Take \/ Reserve \/ Render \/ Encode \/ Construct \/ Writer \/ OldDrop
         \/ OldRelease \/ Cleanup \/ DropUpdate \/ LaterComplete \/ Release
Quiescent == o.pc = "done" \/ (o.pc = "park" /\ Outcome = 4)
Next == Owner \/ PeerTake \/ PeerAdmit \/ (Quiescent /\ peerDone /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Owner) /\ WF_vars(PeerTake) /\ WF_vars(PeerAdmit)
TypeOK == /\ o.pc \in {"take","locked","render","encode","construct","writer",
                      "oldDrop","oldTake","oldRelease","cleanup","dropUpdate",
                      "park","takeRelease","release","done"}
          /\ o.held \in {0,Request} /\ old.held \in {0,1}
          /\ o.text \in BOOLEAN /\ o.raw \in BOOLEAN /\ o.update \in BOOLEAN
          /\ o.retained \in BOOLEAN /\ o.admitted \in BOOLEAN /\ old.text \in BOOLEAN
          /\ peerDone \in BOOLEAN /\ peerHeld \in {0,Peer}
          /\ mutex \in {"none","owner","peer"}
          /\ charged \in Nat /\ o.releases \in Nat /\ old.releases \in Nat
BudgetBound == charged <= Capacity
Conservation == charged = Base + peerHeld + o.held + old.held
LiveHasCredit == /\ (o.text \/ o.raw \/ o.update) => o.held = Request
                 /\ old.text => old.held = 1
RetainedIntact == o.pc = "park" => (o.retained /\ o.update /\ o.held = Request)
ReleaseOnce == o.releases <= 1 /\ old.releases <= OldUnits
ReturnClean == o.pc = "done" => (~o.text /\ ~o.raw /\ ~o.update /\ o.held = 0)
DeniedPreservesOld == (o.pc = "done" /\ ~o.admitted) => (old.held = OldUnits /\ old.text = Old)
Progress == <>Quiescent /\ ((Outcome = 3) => <>(o.pc = "done"))
Idle == ~Active /\ o.pc = "done"
Denied == Active /\ o.pc = "done" /\ ~o.admitted
RawErrorClean == Outcome = 2 /\ o.pc = "done" /\ o.admitted
OpenErrorClean == Outcome = 1 /\ o.pc = "done" /\ o.admitted
PublishedClean == Outcome = 0 /\ o.pc = "done" /\ o.admitted
Retained == o.pc = "park"
Recovered == Outcome = 3 /\ o.pc = "done" /\ o.admitted
OldReplaced == old.releases = 1
PeerFilled == peerHeld > 0 /\ charged = Capacity
=====================================================================

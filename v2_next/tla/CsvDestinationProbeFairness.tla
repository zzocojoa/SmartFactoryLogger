----------------------- MODULE CsvDestinationProbeFairness ----------------------
EXTENDS Integers, FiniteSets

\* RR-T02. backend/FacilityData/repository.py:5019-5048 introduces a current
\* destination and can rearm an old admitted file. Lines 5098-5108 preserve
\* outstanding write failure independently of probe success. Lines 5111-5178
\* select an eligible key on the single CSV owner, probe it, and publish its
\* completion time and next deadline.
\* Destinations are fixed and live for this run. Numeric keys preserve their
\* generation/sink key ordering. Last completion times progress strictly
\* between owner turns; their rank stores the same ordering in a finite space.
\* Zero rank means never checked. Relative waits stand for absolute deadlines;
\* a worker turn advances time one unit. Failure backoff has one doubling.
\* An old data write can keep failing while its directory/file probe succeeds.
\* No manual recovery freeze, I/O duration, concurrent producer, clock-domain
\* change or target removal is modelled. The one owner's steps are weakly fair.

CONSTANTS DestinationCount, SuccessDelay, FailedProbes, ReopenOld
Keys == 1..DestinationCount
Old == 1
New == DestinationCount
MaxDelay == 2 * SuccessDelay
ASSUME /\ DestinationCount \in Nat \ {0} /\ SuccessDelay \in Nat \ {0}
       /\ FailedProbes \subseteq Keys /\ ReopenOld \in BOOLEAN

VARIABLES pc, owner, probes
vars == <<pc, owner, probes>>

Init == /\ pc = "reopen" /\ owner = 0
        /\ probes = [d \in Keys |-> [rank |-> 0, wait |-> 0, zeroDue |-> TRUE,
                                    delay |-> SuccessDelay, status |-> "unknown"]]

Eligible == {d \in Keys : probes[d].wait = 0}
RankKey(d) == probes[d].rank
FirstInOrder(d, e) == \/ RankKey(d) < RankKey(e)
                      \/ (RankKey(d) = RankKey(e) /\ d <= e)

TryReopenOld == /\ pc = "reopen"
                /\ probes' = IF ReopenOld /\ probes[Old].status # "blocked"
                             THEN [probes EXCEPT ![Old].wait = 0, ![Old].zeroDue = TRUE]
                             ELSE probes
                /\ pc' = "select" /\ UNCHANGED owner

Select == /\ pc = "select" /\ Eligible # {}
          /\ owner' = CHOOSE d \in Eligible : \A e \in Eligible : FirstInOrder(d, e)
          /\ pc' = "probe" /\ UNCHANGED probes

NoEligible == /\ pc = "select" /\ Eligible = {}
              /\ pc' = "advance" /\ UNCHANGED <<owner, probes>>

MoveToNewest(d) ==
    IF d = owner
    THEN Cardinality({e \in Keys : probes[e].rank > 0} \cup {owner})
    ELSE IF 0 < probes[owner].rank /\ probes[owner].rank < probes[d].rank
         THEN probes[d].rank - 1 ELSE probes[d].rank

Doubled(delay) == IF 2 * delay < MaxDelay THEN 2 * delay ELSE MaxDelay

FinishProbe == /\ pc = "probe"
               /\ LET failed == owner \in FailedProbes
                  IN probes' = [d \in Keys |-> IF d = owner
                       THEN [probes[d] EXCEPT !.rank = MoveToNewest(d),
                              !.wait = IF failed THEN probes[d].delay ELSE SuccessDelay,
                              !.zeroDue = FALSE,
                              !.delay = IF failed THEN Doubled(@) ELSE SuccessDelay,
                              !.status = IF failed THEN "blocked" ELSE "available"]
                       ELSE [probes[d] EXCEPT !.rank = MoveToNewest(d)]]
               /\ owner' = 0 /\ pc' = "advance"

Advance == /\ pc = "advance"
           /\ probes' = [d \in Keys |-> [probes[d] EXCEPT !.wait = IF @ > 0 THEN @ - 1 ELSE 0]]
           /\ pc' = "reopen" /\ UNCHANGED owner

Next == TryReopenOld \/ Select \/ NoEligible \/ FinishProbe \/ Advance
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)

Reported(d) == IF d = Old /\ ReopenOld THEN "blocked" ELSE probes[d].status

TypeOK == /\ pc \in {"reopen", "select", "probe", "advance"}
          /\ owner \in 0..DestinationCount
          /\ probes \in [Keys -> [rank: 0..DestinationCount, wait: 0..MaxDelay,
                                    zeroDue: BOOLEAN, delay: SuccessDelay..MaxDelay,
                                    status: {"unknown", "blocked", "available"}]]
SerialOwner == (pc = "probe") <=> owner \in Keys
DueBeforeProbe == pc = "probe" => owner \in Eligible
BackoffSurvivesReopen == probes[Old].status = "blocked" => ~probes[Old].zeroDue
WriteFailureStillBlocked == ReopenOld /\ probes[Old].status = "available" => Reported(Old) = "blocked"
EachDestinationRechecked == \A d \in Keys : []<>(pc = "probe" /\ owner = d)

OldRearmedWhileNewUnseen == /\ DestinationCount > 1 /\ pc = "select" /\ probes[Old].rank > 0
                            /\ probes[Old].zeroDue /\ probes[New].rank = 0
                            /\ {Old, New} \subseteq Eligible
NewRunsDespiteOldWriteFailure == ReopenOld /\ pc = "probe" /\ owner = New /\ New # Old
                                 /\ probes[Old].rank > 0 /\ Old \in Eligible /\ Reported(Old) = "blocked"
ReadyNewPublishes == New # Old /\ probes[New].rank > 0 /\ probes[New].status = "available"
BlockedReopenBacksOff == ReopenOld /\ pc = "select" /\ probes[Old].status = "blocked"
                         /\ probes[Old].delay = MaxDelay /\ Old \notin Eligible
AllCoolingDown == pc = "select" /\ Eligible = {}
ThirdChecked == DestinationCount = 3 /\ \A d \in Keys : probes[d].rank > 0
===============================================================================

---------------- MODULE DestinationHandoffBudget ----------------
EXTENDS Naturals
CONSTANTS Capacity, Base, Initial, Adds, Peer, Fault, StopMode
ASSUME /\ Capacity \in 1..4 /\ Base \in Nat /\ Initial \in 0..2
       /\ Adds \in 0..2 /\ Peer \in Nat /\ Base+Initial+Peer<=Capacity
       /\ Fault \in {0,1} /\ StopMode \in {0,1,2}
(* Whole current spot_observation_queue.py1026lines read afresh, SHA256
   7fea5d981dd21926b0acb40c7d55ad4a37be99d3ba17ef6c4c523d9d2e790f61.
   _verify_destination_predecessor846-881; _run883-945; adaptive callback
   847-850 to ledger495-523. Admission312-363, close566-578, sticky summary
   406-414/648 and drain1012-1026. One captured retired predecessor, already
   joined/closed; immutable identity/content verification is abstracted.
   One worker, <=2 optional producer attempts, one finite peer release; mutex
   explicit. No CV/FIFO synchronization in target. Hash helper success/failure
   and cleanup before refund assumed from separate SummaryHashGrant target;
   adaptive positive free window normalized to min(2,free); nofree throws.
   Ordinary nonbudget exception Fault1 sets manual and propagates; budget
   error alone retries with same predecessor, state failure and sticky history.
   Except frame cleared before timed wait. Retry timer is one fair event;
   delay values1,2,4,8,16,30 preserved, numeric timestamps not modeled.
   No production retry limit: counters saturate at2 only to make state finite.
   Persistent Base+queued work may occupy capacity forever: no success claim.
   StopMode0 no stop,1 offers stop only at wait,2 optional stop any time.
   Mode1 weak fairness does not guarantee a request during intermittent waits;
   progress after stop is conditional on the stop flag actually being set.
   Stop after wait returns false may race the next verification/factory;
   only observed true wait prevents subsequent verification/factory.
   After successful handoff, writer init/append assumed successful and finite;
   drain counts abstract bytes/records, not full CSV durability or error paths.
   Admit retains one abstract byte whenever it fits. This overapproximates the
   real producer's two-copy encoding peak check; it is not a byte-formula proof.
   Success done is a logical handoff/finite initial-drain observation boundary,
   not actual worker termination: the real worker remains idle/accepting until
   close. Later admissions, idle work and the whole close protocol are excluded.
   OOM/BaseException/arbitrary traceback owners/foreign callbacks excluded.
   Dict bookkeeping under lock succeeds; lock ownership cannot diverge from
   live frames in this ordinary-exception subset. Returned summaries/parser/
   SQLite/strings/Path/RSS/hash correctness/late file mutation excluded.
   Invocation-local callback/current-root capture source reviewed, not proved.
   Weak fairness on worker/finite producer/peer and returning IO/timer; optional
   stop has no fairness. Initial weak-fair model produced pure mutex-starvation
   traces: retry reacquired forever while peer release was repeatedly enabled.
   SF on PeerAcquire excludes only this starvation for conditional progress;
   it is an explicit scheduling assumption, not a Python Lock guarantee.
   No discarded item path: admitted=written+pending. *)
VARIABLES h, producer, peer, stopper, lock, charged, pending, accepted, written, stop
vars == <<h,producer,peer,stopper,lock,charged,pending,accepted,written,stop>>
Cap(n) == IF n>2 THEN 2 ELSE n
Min(a,b) == IF a<b THEN a ELSE b
Init == /\ h=[pc |-> "acquire", held |-> 0, accepting |-> TRUE,
               attempts |-> 0, observedAttempts |-> 0, verified |-> FALSE,
               factory |-> FALSE, predecessor |-> TRUE, manual |-> FALSE,
               denials |-> 0, failures |-> 0, nextRetry |-> FALSE,
               frame |-> FALSE, delay |-> 1, observedStop |-> FALSE,
               outcome |-> "none", clean |-> FALSE]
        /\ producer=[pc |-> "acquire", remaining |-> Adds]
        /\ peer=[pc |-> "acquire", held |-> Peer]
        /\ stopper="idle" /\ lock=0 /\ charged=Base+Initial+Peer
        /\ pending=Initial /\ accepted=Initial /\ written=0 /\ stop=FALSE
Acquire == /\ h.pc \in {"acquire","refundAcquire","catchAcquire","manualAcquire","finallyAcquire","outerAcquire","drainAcquire"}
           /\ lock=0 /\ lock'=1
           /\ h'=[h EXCEPT !.pc=CASE @="acquire" -> "reserve"
                [] @="refundAcquire" -> "refund" [] @="catchAcquire" -> "catch"
                [] @="manualAcquire" -> "manual" [] @="finallyAcquire" -> "finally"
                [] @="outerAcquire" -> "outer" [] OTHER -> "drain"]
           /\ UNCHANGED <<producer,peer,stopper,charged,pending,accepted,written,stop>>
Reserve == /\ h.pc="reserve" /\ lock=1 /\ lock'=0
           /\ IF charged<Capacity
              THEN /\ charged'=charged+Min(2,Capacity-charged)
                   /\ h'=[h EXCEPT !.pc="verify", !.held=Min(2,Capacity-charged), !.attempts=Cap(@+1)]
              ELSE /\ charged'=charged
                   /\ h'=[h EXCEPT !.pc="catchAcquire", !.frame=TRUE, !.attempts=Cap(@+1)]
           /\ UNCHANGED <<producer,peer,stopper,pending,accepted,written,stop>>
Verify == /\ h.pc="verify"
          /\ h'=[h EXCEPT !.pc="refundAcquire", !.outcome=IF Fault=1 THEN "error" ELSE "success", !.frame=(Fault=1)]
          /\ UNCHANGED <<producer,peer,stopper,lock,charged,pending,accepted,written,stop>>
Refund == /\ h.pc="refund" /\ lock=1 /\ lock'=0
          /\ charged'=charged-h.held
          /\ h'=[h EXCEPT !.held=0, !.verified=(h.outcome="success"),
                           !.pc=IF h.outcome="error" THEN "manualAcquire" ELSE "finallyAcquire"]
          /\ UNCHANGED <<producer,peer,stopper,pending,accepted,written,stop>>
Catch == /\ h.pc="catch" /\ lock=1 /\ lock'=0
         /\ h'=[h EXCEPT !.pc="leaveExcept", !.accepting=FALSE,
                          !.denials=Cap(@+1), !.failures=Cap(@+1), !.nextRetry=TRUE]
         /\ UNCHANGED <<producer,peer,stopper,charged,pending,accepted,written,stop>>
LeaveExcept == /\ h.pc="leaveExcept"
               /\ h'=[h EXCEPT !.pc="wait", !.frame=FALSE]
               /\ UNCHANGED <<producer,peer,stopper,lock,charged,pending,accepted,written,stop>>
Wait == /\ h.pc="wait"
        /\ h'=[h EXCEPT !.pc=IF stop THEN "finallyAcquire" ELSE "acquire",
                         !.observedStop=stop, !.observedAttempts=h.attempts,
                         !.outcome=IF stop THEN "stopped" ELSE @,
                         !.delay=IF stop THEN @ ELSE Min(30,2*@)]
        /\ UNCHANGED <<producer,peer,stopper,lock,charged,pending,accepted,written,stop>>
Manual == /\ h.pc="manual" /\ lock=1 /\ lock'=0
          /\ h'=[h EXCEPT !.pc="finallyAcquire", !.manual=TRUE]
          /\ UNCHANGED <<producer,peer,stopper,charged,pending,accepted,written,stop>>
Finally == /\ h.pc="finally" /\ lock=1 /\ lock'=0
           /\ h'=[h EXCEPT !.pc=IF h.verified THEN "clear" ELSE "outerAcquire", !.nextRetry=FALSE]
           /\ UNCHANGED <<producer,peer,stopper,charged,pending,accepted,written,stop>>
Clear == /\ h.pc="clear"
         /\ h'=[h EXCEPT !.pc="factory", !.predecessor=FALSE]
         /\ UNCHANGED <<producer,peer,stopper,lock,charged,pending,accepted,written,stop>>
Factory == /\ h.pc="factory"
           /\ h'=[h EXCEPT !.pc="drainAcquire", !.factory=TRUE, !.accepting=~stop]
           /\ UNCHANGED <<producer,peer,stopper,lock,charged,pending,accepted,written,stop>>
Outer == /\ h.pc="outer" /\ lock=1 /\ lock'=0
         /\ h'=[h EXCEPT !.pc="done", !.failures=Cap(@+1), !.accepting=FALSE, !.frame=FALSE]
         /\ UNCHANGED <<producer,peer,stopper,charged,pending,accepted,written,stop>>
Drain == /\ h.pc="drain" /\ lock=1 /\ lock'=0
         /\ IF pending>0
            THEN /\ pending'=pending-1 /\ written'=written+1 /\ charged'=charged-1
                 /\ h'=[h EXCEPT !.pc="drainAcquire"]
            ELSE /\ UNCHANGED <<pending,written,charged>>
                 /\ h'=[h EXCEPT !.pc="done", !.accepting=FALSE, !.clean=(h.failures=0)]
         /\ UNCHANGED <<producer,peer,stopper,accepted,stop>>
ProducerAcquire == /\ producer.pc="acquire" /\ lock=0 /\ lock'=2
                   /\ producer'=[producer EXCEPT !.pc="admit"]
                   /\ UNCHANGED <<h,peer,stopper,charged,pending,accepted,written,stop>>
Admit == /\ producer.pc="admit" /\ lock=2 /\ lock'=0
         /\ IF producer.remaining>0 /\ h.accepting /\ charged<Capacity
            THEN /\ pending'=pending+1 /\ accepted'=accepted+1 /\ charged'=charged+1
            ELSE /\ UNCHANGED <<pending,accepted,charged>>
         /\ producer'=[producer EXCEPT !.remaining=IF @>0 THEN @-1 ELSE @,
                          !.pc=IF producer.remaining>1 THEN "acquire" ELSE "done"]
         /\ UNCHANGED <<h,peer,stopper,written,stop>>
PeerAcquire == /\ peer.pc="acquire" /\ lock=0 /\ lock'=3
               /\ peer'=[peer EXCEPT !.pc="release"]
               /\ UNCHANGED <<h,producer,stopper,charged,pending,accepted,written,stop>>
PeerRelease == /\ peer.pc="release" /\ lock=3 /\ lock'=0
               /\ charged'=charged-peer.held /\ peer'=[peer EXCEPT !.pc="done", !.held=0]
               /\ UNCHANGED <<h,producer,stopper,pending,accepted,written,stop>>
StopAcquire == /\ stopper="idle" /\ StopMode#0 /\ lock=0
               /\ (StopMode=2 \/ h.pc="wait")
               /\ lock'=4 /\ stopper'="set"
               /\ UNCHANGED <<h,producer,peer,charged,pending,accepted,written,stop>>
SetStop == /\ stopper="set" /\ lock=4 /\ lock'=0
           /\ stop'=TRUE /\ stopper'="done" /\ h'=[h EXCEPT !.accepting=FALSE]
           /\ UNCHANGED <<producer,peer,charged,pending,accepted,written>>
Worker == Acquire \/ Reserve \/ Verify \/ Refund \/ Catch \/ LeaveExcept \/ Wait
          \/ Manual \/ Finally \/ Clear \/ Factory \/ Outer \/ Drain
Producer == ProducerAcquire \/ Admit
PeerStep == PeerAcquire \/ PeerRelease
StopStep == StopAcquire \/ SetStop
Next == Worker \/ Producer \/ PeerStep \/ StopStep \/ (h.pc="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Worker) /\ WF_vars(Producer)
        /\ WF_vars(PeerStep) /\ SF_vars(PeerAcquire) /\ WF_vars(SetStop)
        /\ (StopMode=1 => WF_vars(StopAcquire))
TypeOK == lock \in 0..4 /\ pending \in 0..(Initial+Adds) /\ h.delay \in {1,2,4,8,16,30}
BudgetBound == charged<=Capacity /\ charged=Base+pending+peer.held+h.held
PreserveWork == accepted=pending+written
FactoryGate == h.factory => h.verified /\ ~h.predecessor
PredecessorHeld == ~h.verified => h.predecessor
BudgetNotManual == Fault=0 => ~h.manual
GenericManual == (h.pc="done" /\ h.outcome="error") => h.manual
WaitCleanup == h.pc="wait" => ~h.frame /\ h.nextRetry /\ ~h.accepting /\ h.held=0
StickyHistory == h.failures>=h.denials
NoFalseClean == h.clean => h.failures=0 /\ pending=0 /\ h.factory
StopHonored == h.observedStop => /\ h.attempts=h.observedAttempts /\ ~h.factory /\ ~h.verified
                                  /\ h.pc \notin {"acquire","reserve","verify","refundAcquire","refund",
                                                  "clear","factory","drainAcquire","drain"}
TerminalCleanup == h.pc="done" => ~h.nextRetry /\ h.held=0 /\ ~h.frame
Progress == /\ (Capacity>Base+Initial+Adds => <>(h.pc="done"))
            /\ [](stop => <>(h.pc="done"))
Verified == h.factory
Partial == h.pc="verify" /\ h.held=1
Waiting == h.pc="wait"
RecoveredSticky == h.pc="done" /\ h.factory /\ h.denials>0 /\ ~h.clean
StoppedWait == h.pc="done" /\ h.observedStop /\ h.predecessor
ManualFailure == h.pc="done" /\ h.manual
PreservedPending == h.pc="done" /\ ~h.factory /\ pending>0
DelayCapped == h.pc="wait" /\ h.delay=30
StopRace == stop /\ h.factory /\ ~h.observedStop
====================================================================

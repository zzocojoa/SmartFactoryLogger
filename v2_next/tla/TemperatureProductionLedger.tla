-------------------- MODULE TemperatureProductionLedger --------------------
EXTENDS Naturals, Integers, Sequences, FiniteSets, TLC
CONSTANTS Items, Cap, After, Pattern, Generations, LoseTicket
ASSUME /\ Items \in {0,1,3,4} /\ Cap \in {0,1,2,4096}
 /\ After \in Nat /\ Pattern \in {"accepted","disabled","rejected","mixed"}
 /\ Generations \in {"same","split"} /\ LoseTicket \in BOOLEAN
(* Target: ProductionAdmissionLedger in backend/FacilityData/temperature_production.py
   SHA256 8eb722b8b0975df6035e4ebd1feddfc14658400ec770cc916d4ffc765da4c514.
   Entire129-line final file reread: opaque ticket20-42 (copy/deepcopy preserve
   the same settled bit; dataclasses.replace cannot clone this non-dataclass),
   init54-65, begin72-84, resolve86-101, freeze103-106, snapshot108-116,
   claim118-120, exact-object ack122-125, diagnosis127-129. generation is an already-bound
   caller parameter, NOT proof of capture by the real driver/admission path.
   Legacy AdmissionRejectionLedger: persistence_trace.py37-144, SHA256
   741635c7256a6c806a2a0e52979ecdccd2d2c3b5d52c1eabb3d27815978631d4.
   Read entire persistence_trace.py. record56-76, snapshot78-105, close112-113,
   claim115-118, exact-object ack120-124, counter transfer126-132.
   One begin/freeze caller, two callback callers, one range publisher; mutex
   acquisition is explicit and each Execute is one complete critical section.
   There are no condition variables, blocking waits, drains or owned files here.
   PCs identify idle/holding callers. Tickets (t) are EXTERNAL caller history,
   not a production ticket/payload registry; the actual ledger stores pending
   as one scalar. A ticket carries only owner, seq, generation and settled.
   Fixed status patterns normalize original ACCEPTED to A, DISABLED to D and
   one fixed representative rejection status/machine-code reason to R. Each of
   the five rejection statuses has the same source branch; renaming preserves
   it. Distinct reason strings/rejection subtypes, omitted endpoint fields and
   constructor scalar validation are left to native tests. Generation0/1 is
   supplied at begin. Omitted sets and committedIds are ghost witnesses whose
   cardinalities abstract unchanged legacy integer counter increments.
   Ranges keep source FIFO and adjacent same-status/reason/generation merging;
   id is unique object identity, replaced on compression, never reused. Range
   ids sets are ghost witnesses only, not additional production storage.
   One claimed immutable object is counted in Cap; no staged ranges or writer
   sequence-domain API is exposed by this wrapper. Actual Cap4096 is checked
   with <=4 tickets; native tests must cover actual4097-range pressure.
   Acknowledgment after matching publication is an EXTERNAL publisher assumption.
   failed/succeeded publication steps model caller choices, not filesystem I/O.
   Published ghost IDs establish count transfer, not durability or writer truth.
   Lost tickets may remain pending forever. Global callback submission, mutex
   acquisition and successful publication have no fairness guarantee. Only an
   already-acquired API operation is weakly fair: it eventually returns. Thus
   no claim of eventual overall resolution/publication is made. Snapshot
   all_dispositions_resolved means closed AND no unresolved callbacks, even if
   ranges remain unpublished. No files, encoder, byte budgets, TTL, queues,
   arbitrary integers, allocation failure, malicious private mutation, async
   exceptions or lock memory ordering are proved. Ordinary successful Python
   object/counter operations under Lock are assumed. All schedules are finite
   bounds; TLC is not an unbounded arithmetic proof. Run budget120s/checker,
   initial target12min. Baseline requirement-gap is reproduced; helper alone
   does not fix8.1. *)
Ids == 1..Items
Statuses == {"A","D","R"}
Actors == {"producer","r1","r2","publisher"}
NoRange == [identity |-> 0, first |-> 0, last |-> 0, status |-> "none", generation |-> 0, ids |-> {}]
Status(i) == CASE Pattern="accepted" -> "A" [] Pattern="disabled" -> "D"
 [] Pattern="rejected" -> "R" [] OTHER -> CASE i%3=1 -> "D" [] i%3=2 -> "A" [] OTHER -> "R"
Generation(i) == IF Generations="same" THEN 0 ELSE i%2
EmptyRequest == [op |-> "none", ticket |-> 0, status |-> "A", owner |-> TRUE, identity |-> 0]
VARIABLES l,t,p,lock,pc,request,seen
vars == <<l,t,p,lock,pc,request,seen>>
Born == {i \in Ids : t[i].state#"unborn"}
Open == {i \in Born : t[i].state="open"}
Resolved(s) == {i \in Born : t[i].state=s}
ResolvedNonaccepted == Resolved("D") \cup Resolved("R")
Counted == l.counts["A"]+l.counts["D"]+l.counts["R"]
StoredRanges == {l.ranges[n] : n \in 1..Len(l.ranges)} \cup (IF l.claimed=NoRange THEN {} ELSE {l.claimed})
Represented == UNION {r.ids : r \in StoredRanges}
RangeMembers == IF l.claimed=NoRange THEN Len(l.ranges) ELSE Len(l.ranges)+1
Produced == l.boundary-After
AllResolved == l.closed /\ l.pending=0
DetailsIncomplete == l.omitted#{} \/ Produced-Counted#0
ValidResolve == request.ticket \in Born /\ request.owner
 /\ t[request.ticket].state="open" /\ request.status \in Statuses
ValidBegin == ~l.closed /\ request.ticket=l.last-After+1 /\ request.ticket \in Ids
ValidAck == request.op="ack" /\ l.claimed#NoRange /\ request.identity=l.claimed.identity
ValidCall == CASE request.op="begin" -> ValidBegin [] request.op="resolve" -> ValidResolve
 [] request.op="ack" -> ValidAck [] OTHER -> TRUE
NewRange(i,s) == [identity |-> i,first |-> After+i,last |-> After+i,
 status |-> s,generation |-> t[i].generation,ids |-> {i}]
CanCompress(i,s) ==
 /\ Len(l.ranges)>0
 /\ LET r==l.ranges[Len(l.ranges)] IN r.last+1=After+i /\ r.status=s /\ r.generation=t[i].generation
Recorded(i,s) == LET counts==[l.counts EXCEPT ![s]=@+1]
 IN IF s="A" THEN [l EXCEPT !.counts=counts]
 ELSE IF CanCompress(i,s) THEN LET n==Len(l.ranges) IN
 [l EXCEPT !.counts=counts,!.ranges[n]=[@ EXCEPT !.identity=i,!.last=After+i,!.ids=@ \cup {i}]]
 ELSE IF RangeMembers<Cap THEN [l EXCEPT !.counts=counts,!.ranges=Append(@,NewRange(i,s)),!.rangeCount=@+1]
 ELSE [l EXCEPT !.counts=counts,!.omitted=@ \cup {i}]
Init ==
 /\ l=[last |-> After,boundary |-> After,pending |-> 0,closed |-> FALSE,frozen |-> After,
       counts |-> [s \in Statuses |-> 0],ranges |-> <<>>,claimed |-> NoRange,rangeCount |-> 0,
       omitted |-> {},committed |-> 0,committedIds |-> {}]
 /\ t=[i \in Ids |-> [state |-> "unborn",generation |-> 0]]
 /\ p=[box |-> NoRange,published |-> {},pc |-> "idle",failed |-> FALSE]
 /\ lock="none" /\ pc=[a \in Actors |-> "idle"] /\ request=EmptyRequest /\ seen="none"
Acquire(a,r) ==
 /\ lock="none" /\ pc[a]="idle"
 /\ lock'=a /\ pc'=[pc EXCEPT ![a]="holding"] /\ request'=r
 /\ UNCHANGED <<l,t,p,seen>>
BeginCall ==
 /\ ~l.closed /\ l.last<After+Items
 /\ Acquire("producer",[EmptyRequest EXCEPT !.op="begin",!.ticket=l.last-After+1])
FreezeCall == Acquire("producer",[EmptyRequest EXCEPT !.op="freeze"])
BadBeginCall == Acquire("producer",[EmptyRequest EXCEPT !.op="begin",!.ticket=IF l.closed THEN l.last-After+1 ELSE l.last-After+2])
ResolveCall(w,i) ==
 /\ i \in Born /\ (~LoseTicket \/ i#1)
 /\ Acquire(w,[EmptyRequest EXCEPT !.op="resolve",!.ticket=i,!.status=Status(i)])
ForeignCall(w,i) ==
 /\ i \in Born
 /\ Acquire(w,[EmptyRequest EXCEPT !.op="resolve",!.ticket=i,!.status=Status(i),!.owner=FALSE])
BadStatusCall(w,i) ==
 /\ i \in Born
 /\ Acquire(w,[EmptyRequest EXCEPT !.op="resolve",!.ticket=i,!.status="BAD"])
ClaimCall == Acquire("publisher",[EmptyRequest EXCEPT !.op="claim"])
AckCall ==
 /\ p.pc="ack" /\ p.box#NoRange
 /\ Acquire("publisher",[EmptyRequest EXCEPT !.op="ack",!.identity=p.box.identity])
BadAckCall == Acquire("publisher",[EmptyRequest EXCEPT !.op="ack",!.identity=-1])
Release ==
 /\ lock'="none" /\ pc'=[pc EXCEPT ![lock]="idle"] /\ request'=EmptyRequest
ExecuteBegin ==
 /\ lock="producer" /\ request.op="begin"
 /\ l'=IF ValidBegin THEN [l EXCEPT !.last=@+1,!.boundary=@+1,!.pending=@+1] ELSE l
 /\ t'=IF ValidBegin THEN [t EXCEPT ![request.ticket]=[state |-> "open",generation |-> Generation(request.ticket)]] ELSE t
 /\ seen'=IF ValidBegin THEN "begin" ELSE IF l.closed THEN "closed-begin" ELSE "bad-sequence"
 /\ Release /\ UNCHANGED p
ExecuteFreeze ==
 /\ lock="producer" /\ request.op="freeze"
 /\ l'=[l EXCEPT !.closed=TRUE,!.frozen=l.last]
 /\ seen'="freeze" /\ Release /\ UNCHANGED <<t,p>>
ExecuteResolve ==
 /\ lock \in {"r1","r2"} /\ request.op="resolve"
 /\ l'=IF ValidResolve THEN [Recorded(request.ticket,request.status) EXCEPT !.pending=@-1,!.boundary=l.last] ELSE l
 /\ t'=IF ValidResolve THEN [t EXCEPT ![request.ticket].state=request.status] ELSE t
 /\ seen'=IF ~request.owner THEN "foreign" ELSE IF request.status="BAD" THEN "bad-status"
       ELSE IF t[request.ticket].state#"open" THEN "duplicate" ELSE IF l.closed THEN "late-settle" ELSE "resolve"
 /\ Release /\ UNCHANGED p
ExecuteClaim ==
 /\ lock="publisher" /\ request.op="claim"
 /\ LET chosen==IF l.claimed#NoRange THEN l.claimed ELSE IF Len(l.ranges)>0 THEN Head(l.ranges) ELSE NoRange
    IN /\ l'=[l EXCEPT !.claimed=chosen,!.ranges=IF l.claimed=NoRange /\ chosen#NoRange THEN Tail(@) ELSE @]
       /\ p'=IF p.box=NoRange /\ chosen#NoRange THEN [p EXCEPT !.box=chosen,!.pc="publish"] ELSE p
 /\ seen'=IF l.claimed#NoRange THEN "claim-retry" ELSE "claim"
 /\ Release /\ UNCHANGED t
PublicationFailure ==
 /\ lock="none" /\ p.pc="publish" /\ ~p.failed
 /\ p'=[p EXCEPT !.failed=TRUE] /\ seen'="publication-failed"
 /\ UNCHANGED <<l,t,lock,pc,request>>
PublicationSuccess ==
 /\ lock="none" /\ p.pc="publish"
 /\ p'=[p EXCEPT !.published=@ \cup p.box.ids,!.pc="ack"]
 /\ UNCHANGED <<l,t,lock,pc,request,seen>>
ExecuteAck ==
 /\ lock="publisher" /\ request.op="ack"
 /\ l'=IF ValidAck THEN [l EXCEPT !.committed=@+Cardinality(l.claimed.ids),
       !.committedIds=@ \cup l.claimed.ids,!.rangeCount=@-1,!.claimed=NoRange] ELSE l
 /\ p'=IF ValidAck THEN [p EXCEPT !.box=NoRange,!.pc="idle"] ELSE p
 /\ seen'=IF ValidAck THEN "ack" ELSE "bad-ack"
 /\ Release /\ UNCHANGED t
Execute == ExecuteBegin \/ ExecuteFreeze \/ ExecuteResolve \/ ExecuteClaim \/ ExecuteAck
Next == BeginCall \/ FreezeCall \/ BadBeginCall \/ ClaimCall \/ AckCall \/ BadAckCall
 \/ (\E w \in {"r1","r2"}, i \in Ids : ResolveCall(w,i) \/ ForeignCall(w,i) \/ BadStatusCall(w,i))
 \/ Execute \/ PublicationFailure \/ PublicationSuccess
Spec == Init /\ [][Next]_vars /\ WF_vars(Execute)
(* FROZEN-PROPERTIES-BEGIN: immutable before root production implementation. *)
TypeOK == /\ l.last \in After..(After+Items) /\ l.pending \in 0..Items /\ l.closed \in BOOLEAN
 /\ l.counts \in [Statuses -> 0..Items] /\ l.rangeCount \in Nat /\ l.committed \in Nat
 /\ l.omitted \subseteq Ids /\ l.committedIds \subseteq Ids /\ p.published \subseteq Ids
 /\ lock \in Actors \cup {"none"} /\ pc \in [Actors -> {"idle","holding"}]
 /\ t \in [Ids -> [state : Statuses \cup {"unborn","open"},generation : {0,1}]]
 /\ \A a \in Actors : (pc[a]="holding")=(lock=a)
IndependentBoundary == l.last=After+Cardinality(Born) /\ l.boundary=l.last
DispositionConservation == /\ Produced=Counted+l.pending /\ l.pending=Cardinality(Open)
 /\ \A s \in Statuses : l.counts[s]=Cardinality(Resolved(s))
ClosureAndSnapshotTruth == /\ (l.closed => l.last=l.frozen)
 /\ AllResolved=(l.closed /\ Open={})
 /\ DetailsIncomplete=(l.omitted#{} \/ Open#{})
RangeBudget == l.rangeCount=RangeMembers /\ RangeMembers<=Cap
RangeTruth == \A r \in StoredRanges : /\ r.status \in {"D","R"}
 /\ r.ids={i \in Ids : r.first<=After+i /\ After+i<=r.last}
 /\ \A i \in r.ids : t[i].state=r.status /\ t[i].generation=r.generation
RangePartition == /\ Represented \cup l.omitted \cup l.committedIds=ResolvedNonaccepted
 /\ Represented \cap l.omitted={} /\ Represented \cap l.committedIds={} /\ l.omitted \cap l.committedIds={}
 /\ \A r1,r2 \in StoredRanges : r1#r2 => r1.ids \cap r2.ids={}
PublicationAccounting == l.committed=Cardinality(l.committedIds) /\ l.committedIds \subseteq p.published
InvalidRequestsDoNotMutate == [][(lock#"none" /\ ~ValidCall) => UNCHANGED <<l,t>>]_vars
ClaimIdentityStable == [][(l.claimed#NoRange /\ ~(lock="publisher" /\ ValidAck)) => l.claimed'=l.claimed]_vars
CallsReturn == \A a \in Actors : [](lock=a => <>(lock# a))
(* FROZEN-PROPERTIES-END *)
ProducedBeforeResolution == Cardinality(Born)>0 /\ Counted=0 /\ l.pending=Cardinality(Born)
OutOfOrderResolved == Items>=3 /\ t[3].state \in Statuses /\ t[1].state="open"
ClosedPending == l.closed /\ Open#{}
LateSettlement == seen="late-settle"
RejectedForeign == seen="foreign"
RejectedDuplicate == seen="duplicate"
RejectedBadStatus == seen="bad-status"
RejectedBadSequence == seen="bad-sequence"
RejectedClosedBegin == seen="closed-begin"
BoundReached == RangeMembers=Cap /\ Cap>0
OmissionExposed == l.omitted#{} /\ DetailsIncomplete
CompressedRange == \E r \in StoredRanges : Cardinality(r.ids)>1
ClaimRetried == seen="claim-retry"
FailedPublicationRetained == seen="publication-failed" /\ p.pc="publish" /\ l.claimed=p.box /\ p.box#NoRange
Acknowledged == seen="ack" /\ l.committed>0
RejectedBadAcknowledgment == seen="bad-ack"
ClosedResolvedUnpublished == AllResolved /\ RangeMembers>0
LostTicketPending == LoseTicket /\ l.closed /\ 1 \in Open
EmptyClosed == l.closed /\ Born={}
=============================================================================

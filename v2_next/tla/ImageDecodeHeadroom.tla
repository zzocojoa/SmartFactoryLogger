----------------------- MODULE ImageDecodeHeadroom -----------------------
EXTENDS Naturals, Sequences, FiniteSets
(* Source: backend/FacilityData/drivers/spot_api.py globals430+, reserve760+,
   worker1038+, pool sync1230+, producer1850+; append nonescaping scope:
   backend/FacilityData/spot_image_fact.py _append_fact/_append_reserved_fact530-610.
   Whole pre-patch file5354 lines inventoried/read; final selected blocks re-read.
   One accounting mutex, configuration RLock, two one-shot acquisition producers,
   one image writer, one finite independent workspace, optional shutdown.
   Every lock acquisition is explicit; protected counter/map/task_done changes
   are one step. Python with-lock unwind on ordinary exceptions is assumed;
   MemoryError in dict insertion/replace/logging, interpreter death, allocator
   internals and lock failures are outside this model. No condition variable or
   spurious wakeup in this selected admission/accounting protocol.
   Base/Decode/Scratch are abstract nonnegative logical capacity credits, not
   Python byte formula/RSS. Scratch>=Base follows native preflight upper bound.
   Pool binds the first maximum-demand unfinished item in insertion order.
   All producer policy/config/path inputs are fixed per call under config lock;
   original integer labels stand for generation/path/admitted clock binding.
   Single writer borrows max Decode once, holds it through retry, never charges
   it again. Legacy unregistered queue injection retains a separate old path
   and is OUTSIDE this model; native tests cover it. Arbitrary fact-write
   workspace success, I/O byte correctness, metadata and retention are excluded.
   Local phases are finite; one injected OSError retry then success/failure.
   Closing in retry preserves pending ownership; capacity release is not clean.
   clean means capacity/owner release ONLY, not native writes_drained or QA PASS.
   Final producer source drops event/payload aliases before unlocking publish;
   abstract p.live becomes false at that atomic handover. This is not a proof
   of CPython allocator internals or arbitrary external aliases.
   Nonescaping _append_fact reservation alone borrows slack on the actual writer
   thread with a registered active event. Its requested amount splits once into
   borrowed pool slack and newly charged credit. Input readers/probes/legacy
   callers are Peer and never borrow. Retained bytes + borrowed <= pool; the
   single writer cannot terminal any queued/current event while append runs.
   Append caller drops rendered data before lexical context finally returns
   fixed borrow/charge; no arbitrary escaping context or retained-close-uncertain
   reader is assumed to satisfy this. Such callers are excluded/never borrow.
   Current pool cannot shrink during append (single writer), but producer
   admissions can grow it; borrowed amount is never recalculated at exit.
   Weak fairness is finite thread scheduling, not a claim that OS I/O terminates.
   Slots1/2/shipped128 are checked with two items, one actual writer. Multiple
   writers are invalid in native design; this does not model them as supported.
*)
CONSTANTS Capacity, Slots, BA, BB, DA, DB, SA, SB, PeerSize,
          FailAt, FailMode, InitiallyClosed, RetA, RetB, AppendSize
E == {1,2}
Base(i) == IF i=1 THEN BA ELSE IF i=2 THEN BB ELSE 0
Demand(i) == IF i=1 THEN DA ELSE IF i=2 THEN DB ELSE 0
Scratch(i) == IF i=1 THEN SA ELSE SB
Retained(i) == IF i=1 THEN RetA ELSE IF i=2 THEN RetB ELSE 0
Min(a,b) == IF a<=b THEN a ELSE b
ASSUME /\ Capacity \in Nat /\ Slots \in Nat \ {0}
       /\ BA \in Nat \ {0} /\ BB \in Nat \ {0}
       /\ DA \in Nat /\ DB \in Nat /\ SA \in Nat /\ SB \in Nat
       /\ SA>=BA /\ SB>=BB /\ PeerSize \in Nat
       /\ FailAt \subseteq E /\ FailMode \in {"none","preflight","encode","full"}
       /\ InitiallyClosed \in BOOLEAN
       /\ RetA \in 0..DA /\ RetB \in 0..DB /\ AppendSize \in Nat
Max(a,b) == IF a>=b THEN a ELSE b
Items(o) == {o[k]: k \in 1..Len(o)}
PoolFor(o) == Max(IF 1 \in Items(o) THEN DA ELSE 0,
                 IF 2 \in Items(o) THEN DB ELSE 0)
FirstMaximum(o) == IF Len(o)=0 \/ PoolFor(o)=0 THEN 0
                   ELSE IF Demand(o[1])=PoolFor(o) THEN o[1] ELSE o[2]
Remove(o,i) == SelectSeq(o,LAMBDA x:x # i)
Bytes(o) == (IF 1 \in Items(o) THEN BA ELSE 0)+(IF 2 \in Items(o) THEN BB ELSE 0)
VARIABLES p, w, peer, order, q, accepted, completed, failed,
          charged, pool, poolOwner, poolBinding, mutex, configOwner,
          closed, joined, clean, lateAccepted
vars == <<p,w,peer,order,q,accepted,completed,failed,charged,pool,poolOwner,
          poolBinding,mutex,configOwner,closed,joined,clean,lateAccepted>>
book == <<order,q,accepted,completed,failed,charged,pool,poolOwner,poolBinding>>
ending == <<closed,joined,clean,lateAccepted>>
threads == <<p,w,peer,mutex,configOwner>>
Init == /\ p=[i \in E |-> [pc|->"ready",credit|->0,live|->FALSE,status|->"new"]]
        /\ w=[pc|->"idle",id|->0,live|->FALSE,retried|->FALSE,retained|->0,borrowed|->0,appendCredit|->0,appendLive|->FALSE,writeOK|->TRUE]
        /\ peer=[pc|->"ready",held|->0]
        /\ order = <<>> /\ q = <<>> /\ accepted={} /\ completed={} /\ failed={}
        /\ charged=0 /\ pool=0 /\ poolOwner=0 /\ poolBinding=0
        /\ mutex=0 /\ configOwner=0 /\ closed=InitiallyClosed
        /\ joined=FALSE /\ clean=FALSE /\ lateAccepted=FALSE
Start(i) == /\ p[i].pc="ready" /\ configOwner=0
            /\ configOwner'=i
            /\ p'=[p EXCEPT ![i].pc=IF closed \/ (i \in FailAt /\ FailMode="preflight")
                                      \/ Cardinality(Items(order))>=Slots
                                    THEN "drop" ELSE "reserve"]
            /\ UNCHANGED <<book,w,peer,mutex,ending>>
ReserveTake(i) == /\ p[i].pc="reserve" /\ mutex=0
                  /\ mutex'=i /\ p'=[p EXCEPT ![i].pc="reserveLocked"]
                  /\ UNCHANGED <<book,w,peer,configOwner,ending>>
Reserve(i) == /\ p[i].pc="reserveLocked" /\ mutex=i
              /\ mutex'=0
              /\ IF charged+Scratch(i)<=Capacity
                 THEN /\ charged'=charged+Scratch(i)
                      /\ p'=[p EXCEPT ![i].pc="build",![i].credit=Scratch(i)]
                 ELSE /\ charged'=charged /\ p'=[p EXCEPT ![i].pc="drop"]
              /\ UNCHANGED <<order,q,accepted,completed,failed,pool,poolOwner,poolBinding,w,peer,configOwner,ending>>
Build(i) == /\ p[i].pc="build"
            /\ p'=[p EXCEPT ![i].live=TRUE,
                  ![i].pc=IF i \in FailAt /\ FailMode="encode" THEN "drop" ELSE "publish"]
            /\ UNCHANGED <<book,w,peer,mutex,configOwner,ending>>
PublishTake(i) == /\ p[i].pc="publish" /\ mutex=0
                  /\ mutex'=i /\ p'=[p EXCEPT ![i].pc="publishLocked"]
                  /\ UNCHANGED <<book,w,peer,configOwner,ending>>
Publish(i) == /\ p[i].pc="publishLocked" /\ mutex=i
              /\ mutex'=0
              /\ IF closed
                 THEN /\ p'=[p EXCEPT ![i].pc="drop"]
                      /\ UNCHANGED <<book,lateAccepted>>
                 ELSE IF charged-p[i].credit+Base(i)+PoolFor(Append(order,i))-pool<=Capacity
                 THEN IF i \in FailAt /\ FailMode="full"
                      THEN /\ charged'=charged-p[i].credit+Base(i)
                           /\ p'=[p EXCEPT ![i].credit=Base(i),![i].pc="drop"]
                           /\ UNCHANGED <<order,q,accepted,completed,failed,pool,poolOwner,poolBinding,lateAccepted>>
                      ELSE /\ order'=Append(order,i) /\ q'=Append(q,i)
                           /\ accepted'=accepted \cup {i}
                           /\ charged'=charged-p[i].credit+Base(i)+PoolFor(Append(order,i))-pool
                           /\ pool'=PoolFor(Append(order,i))
                           /\ poolOwner'=FirstMaximum(Append(order,i))
                           /\ poolBinding'=FirstMaximum(Append(order,i))
                           /\ p'=[p EXCEPT ![i].credit=0,![i].status="accepted",![i].live=FALSE,![i].pc="drop"]
                           /\ lateAccepted'=closed
                           /\ UNCHANGED <<completed,failed>>
                 ELSE /\ p'=[p EXCEPT ![i].pc="drop"]
                      /\ UNCHANGED <<book,lateAccepted>>
              /\ UNCHANGED <<w,peer,configOwner,closed,joined,clean>>
Drop(i) == /\ p[i].pc="drop"
           /\ p'=[p EXCEPT ![i].live=FALSE,![i].pc="cleanup"]
           /\ UNCHANGED <<book,w,peer,mutex,configOwner,ending>>
CleanupTake(i) == /\ p[i].pc="cleanup" /\ mutex=0
                  /\ mutex'=i /\ p'=[p EXCEPT ![i].pc="cleanupLocked"]
                  /\ UNCHANGED <<book,w,peer,configOwner,ending>>
Cleanup(i) == /\ p[i].pc="cleanupLocked" /\ mutex=i
              /\ charged'=charged-p[i].credit /\ mutex'=0 /\ configOwner'=0
              /\ p'=[p EXCEPT ![i].credit=0,![i].pc="done",
                   ![i].status=IF @="accepted" THEN @ ELSE "rejected"]
              /\ UNCHANGED <<order,q,accepted,completed,failed,pool,poolOwner,poolBinding,w,peer,ending>>
Producer(i) == Start(i) \/ ReserveTake(i) \/ Reserve(i) \/ Build(i) \/ PublishTake(i)
               \/ Publish(i) \/ Drop(i) \/ CleanupTake(i) \/ Cleanup(i)
WorkerTake == /\ w.pc="idle" /\ Len(q)>0 /\ ~joined
              /\ w'=[pc|->"initialize",id|->Head(q),live|->FALSE,retried|->FALSE,retained|->0,borrowed|->0,appendCredit|->0,appendLive|->FALSE,writeOK|->TRUE]
              /\ q'=Tail(q)
              /\ UNCHANGED <<p,peer,order,accepted,completed,failed,charged,pool,poolOwner,poolBinding,mutex,configOwner,ending>>
WorkerConfig == /\ w.pc="initialize" /\ configOwner=0
                /\ configOwner'=3 /\ w'=[w EXCEPT !.pc="initializeLocked"]
                /\ UNCHANGED <<book,p,peer,mutex,ending>>
WorkerConfigDone == /\ w.pc="initializeLocked" /\ configOwner=3
                    /\ configOwner'=0 /\ w'=[w EXCEPT !.pc="decode"]
                    /\ UNCHANGED <<book,p,peer,mutex,ending>>
DecodeTake == /\ w.pc="decode" /\ mutex=0
              /\ mutex'=3 /\ w'=[w EXCEPT !.pc="decodeLocked"]
              /\ UNCHANGED <<book,p,peer,configOwner,ending>>
Decode == /\ w.pc="decodeLocked" /\ mutex=3
          /\ w'=[w EXCEPT !.pc="decoding",!.live=TRUE,!.retained=Demand(w.id)] /\ mutex'=0
          /\ UNCHANGED <<book,p,peer,configOwner,ending>>
Decoded == /\ w.pc="decoding"
           /\ w'=[w EXCEPT !.pc="write",!.retained=Retained(w.id)]
           /\ UNCHANGED <<book,p,peer,mutex,configOwner,ending>>
AppendTake == /\ w.pc="write" /\ mutex=0
              /\ mutex'=3 /\ w'=[w EXCEPT !.pc="appendLocked"]
              /\ UNCHANGED <<book,p,peer,configOwner,ending>>
AppendBegin == /\ w.pc="appendLocked" /\ mutex=3 /\ mutex'=0
               /\ LET borrow==IF Demand(w.id)>0 THEN Min(AppendSize,pool-w.retained-w.borrowed) ELSE 0
                      fresh==AppendSize-borrow IN
                  IF charged+fresh<=Capacity
                  THEN /\ charged'=charged+fresh
                       /\ w'=[w EXCEPT !.pc="append",!.borrowed=borrow,!.appendCredit=fresh,!.appendLive=TRUE]
                  ELSE /\ UNCHANGED charged
                       /\ w'=[w EXCEPT !.pc="writeDone",!.writeOK=FALSE]
               /\ UNCHANGED <<order,q,accepted,completed,failed,pool,poolOwner,poolBinding,p,peer,configOwner,ending>>
AppendDrop == /\ w.pc="append"
              /\ w'=[w EXCEPT !.pc="appendExit",!.appendLive=FALSE]
              /\ UNCHANGED <<book,p,peer,mutex,configOwner,ending>>
AppendExitTake == /\ w.pc="appendExit" /\ mutex=0
                  /\ mutex'=3 /\ w'=[w EXCEPT !.pc="appendExitLocked"]
                  /\ UNCHANGED <<book,p,peer,configOwner,ending>>
AppendExit == /\ w.pc="appendExitLocked" /\ mutex=3 /\ mutex'=0
              /\ charged'=charged-w.appendCredit
              /\ w'=[w EXCEPT !.pc="writeDone",!.borrowed=0,!.appendCredit=0]
              /\ UNCHANGED <<order,q,accepted,completed,failed,pool,poolOwner,poolBinding,p,peer,configOwner,ending>>
Retry == /\ w.pc="writeDone" /\ ~w.retried /\ ~closed /\ w.writeOK
         /\ w'=[w EXCEPT !.pc="retry",!.live=FALSE,!.retained=0,!.retried=TRUE]
         /\ UNCHANGED <<book,p,peer,mutex,configOwner,ending>>
RetryNext == /\ w.pc="retry" /\ ~closed
             /\ w'=[w EXCEPT !.pc="initialize"]
             /\ UNCHANGED <<book,p,peer,mutex,configOwner,ending>>
RetryStop == /\ w.pc="retry" /\ closed
             /\ w'=[w EXCEPT !.pc="stopped"]
             /\ UNCHANGED <<book,p,peer,mutex,configOwner,ending>>
FinishReady == /\ w.pc="writeDone"
               /\ w'=[w EXCEPT !.pc="finish",!.live=FALSE,!.retained=0]
               /\ UNCHANGED <<book,p,peer,mutex,configOwner,ending>>
FinishTake == /\ w.pc="finish" /\ mutex=0
              /\ mutex'=3 /\ w'=[w EXCEPT !.pc="finishLocked"]
              /\ UNCHANGED <<book,p,peer,configOwner,ending>>
Finish(success) == /\ w.pc="finishLocked" /\ mutex=3 /\ (success => w.writeOK)
                   /\ LET nextOrder==Remove(order,w.id) IN
                      /\ order'=nextOrder
                      /\ charged'=charged-Base(w.id)+PoolFor(nextOrder)-pool
                      /\ pool'=PoolFor(nextOrder) /\ poolOwner'=FirstMaximum(nextOrder)
                      /\ poolBinding'=FirstMaximum(nextOrder)
                   /\ completed'=IF success THEN completed \cup {w.id} ELSE completed
                   /\ failed'=IF success THEN failed ELSE failed \cup {w.id}
                   /\ w'=[pc|->"idle",id|->0,live|->FALSE,retried|->FALSE,retained|->0,borrowed|->0,appendCredit|->0,appendLive|->FALSE,writeOK|->TRUE]
                   /\ mutex'=0
                   /\ UNCHANGED <<q,accepted,p,peer,configOwner,ending>>
Worker == WorkerTake \/ WorkerConfig \/ WorkerConfigDone \/ DecodeTake \/ Decode \/ Decoded
           \/ AppendTake \/ AppendBegin \/ AppendDrop \/ AppendExitTake \/ AppendExit
           \/ Retry \/ RetryNext \/ RetryStop \/ FinishReady \/ FinishTake \/ (\E s \in BOOLEAN:Finish(s))
PeerTake == /\ peer.pc="ready" /\ mutex=0
            /\ mutex'=5 /\ peer'=[peer EXCEPT !.pc="reserve"]
            /\ UNCHANGED <<book,p,w,configOwner,ending>>
PeerReserve == /\ peer.pc="reserve" /\ mutex=5 /\ mutex'=0
               /\ IF charged+PeerSize<=Capacity
                  THEN /\ charged'=charged+PeerSize /\ peer'=[pc|->"held",held|->PeerSize]
                  ELSE /\ UNCHANGED charged /\ peer'=[pc|->"done",held|->0]
               /\ UNCHANGED <<order,q,accepted,completed,failed,pool,poolOwner,poolBinding,p,w,configOwner,ending>>
PeerDrop == /\ peer.pc="held" /\ mutex=0
            /\ mutex'=5 /\ peer'=[peer EXCEPT !.pc="release"]
            /\ UNCHANGED <<book,p,w,configOwner,ending>>
PeerRelease == /\ peer.pc="release" /\ mutex=5
               /\ charged'=charged-peer.held /\ peer'=[pc|->"done",held|->0] /\ mutex'=0
               /\ UNCHANGED <<order,q,accepted,completed,failed,pool,poolOwner,poolBinding,p,w,configOwner,ending>>
Peer == PeerTake \/ PeerReserve \/ PeerDrop \/ PeerRelease
CloseTake == /\ ~closed /\ mutex=0 /\ mutex'=4
             /\ UNCHANGED <<book,p,w,peer,configOwner,ending>>
Close == /\ mutex=4 /\ mutex'=0 /\ closed'=TRUE
         /\ UNCHANGED <<book,p,w,peer,configOwner,joined,clean,lateAccepted>>
LocalsDone == (\A i \in E:p[i].pc="done") /\ peer.pc="done"
Report == /\ LocalsDone /\ w.pc \in {"idle","stopped"} /\ ~joined
          /\ joined'=TRUE
          /\ clean'=(Items(order)={} /\ charged=0 /\ ~w.live)
          /\ UNCHANGED <<book,p,w,peer,mutex,configOwner,closed,lateAccepted>>
Finished == LocalsDone /\ joined
Next == (\E i \in E:Producer(i)) \/ Worker \/ Peer \/ CloseTake \/ Close \/ Report
        \/ (Finished /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars
        /\ (\A i \in E:WF_vars(Producer(i))) /\ WF_vars(Worker)
        /\ WF_vars(Peer) /\ WF_vars(Close) /\ WF_vars(Report)
TypeOK == /\ p \in [E->[pc:{"ready","reserve","reserveLocked","build","publish","publishLocked","drop","cleanup","cleanupLocked","done"},credit:Nat,live:BOOLEAN,status:{"new","accepted","rejected"}]]
          /\ w \in [pc:{"idle","initialize","initializeLocked","decode","decodeLocked","decoding","write","appendLocked","append","appendExit","appendExitLocked","writeDone","retry","stopped","finish","finishLocked"},id:0..2,live:BOOLEAN,retried:BOOLEAN,retained:Nat,borrowed:Nat,appendCredit:Nat,appendLive:BOOLEAN,writeOK:BOOLEAN]
          /\ peer \in [pc:{"ready","reserve","held","release","done"},held:Nat]
          /\ order \in Seq(E) /\ Len(order)<=2 /\ q \in Seq(E) /\ Len(q)<=2
          /\ accepted \subseteq E /\ completed \subseteq E /\ failed \subseteq E
          /\ charged \in Nat /\ pool \in Nat /\ poolOwner \in 0..2 /\ poolBinding \in 0..2
          /\ mutex \in 0..5 /\ configOwner \in 0..3
          /\ closed \in BOOLEAN /\ joined \in BOOLEAN /\ clean \in BOOLEAN /\ lateAccepted \in BOOLEAN
Conservation == charged=Bytes(order)+pool+p[1].credit+p[2].credit+peer.held+w.appendCredit
BudgetBound == charged<=Capacity
PoolShared == /\ \A i \in Items(order):Demand(i)<=pool
              /\ IF Items(order)={} THEN pool=0 ELSE \E i \in Items(order):Demand(i)=pool
DecodeReserved == w.id # 0 => w.id \in Items(order) /\ Demand(w.id)<=pool
BindingPreserved == poolOwner=FirstMaximum(order) /\ poolBinding=poolOwner
Ownership == /\ accepted=Items(order) \cup completed \cup failed
             /\ Items(order) \cap completed={} /\ Items(order) \cap failed={} /\ completed \cap failed={}
             /\ Len(order)=Cardinality(Items(order)) /\ Len(q)=Cardinality(Items(q))
             /\ Items(order)=Items(q) \cup (IF w.id=0 THEN {} ELSE {w.id})
             /\ w.id=0 \/ w.id \notin Items(q)
NoLateAdmission == ~lateAccepted
CleanHonest == clean => joined /\ LocalsDone /\ Items(order)={} /\ charged=0 /\ ~w.live
ProducerCopiesOwned == \A i \in E:p[i].live => p[i].credit>=Base(i)
BorrowCapacity == w.retained+w.borrowed<=pool
AppendSplit == IF w.pc \in {"append","appendExit","appendExitLocked"}
               THEN w.borrowed+w.appendCredit=AppendSize
               ELSE w.borrowed=0 /\ w.appendCredit=0
BorrowLifetime == w.pc \in {"retry","stopped","finish","finishLocked","idle"}
                  => w.borrowed=0 /\ w.appendCredit=0 /\ ~w.appendLive
UnregisteredNoBorrow == Demand(w.id)=0 => w.borrowed=0
Progress == <>Finished
NoAccepted == accepted={}
BothAccepted == accepted=E
SharedPending == Items(order)=E /\ pool=Max(DA,DB) /\ DA>0 /\ DB>0
RetryHeld == w.pc="retry" /\ w.id \in Items(order)
StoppedPending == joined /\ Items(order) # {} /\ ~clean
CleanReleased == joined /\ Items(order)={} /\ charged=0 /\ clean
PoolShrunk == accepted=E /\ Cardinality(Items(order))=1 /\ pool<Max(DA,DB)
ClosedRejected == closed /\ \E i \in E:p[i].status="rejected"
BorrowedAtCapacity == w.pc="append" /\ w.borrowed>0 /\ charged=Capacity
AppendPoolOnly == w.pc="append" /\ w.borrowed=AppendSize /\ w.appendCredit=0 /\ AppendSize>0
AppendFreshCharge == w.pc="append" /\ w.borrowed>0 /\ w.appendCredit>0
ClosedAppend == closed /\ w.pc="append"
BorrowReturnedOnRetry == w.pc="retry" /\ w.borrowed=0 /\ w.appendCredit=0
EncodingHeld == \E i \in E:p[i].pc="publish" /\ p[i].credit=Scratch(i) /\ p[i].live
=============================================================================

---------------------- MODULE ImageAsyncPreparation ----------------------
EXTENDS Naturals, Sequences, FiniteSets
(* Current source backend/FacilityData/drivers/spot_api.py was read in full:
   preparation handle373+, complete/run/async helpers1859-1929,
   refresh4537+, fetch4602+, bounded stop4720+, fresh start4860+.
   Source protocol SHA4973ba1b96748db56d6b299b1decf110c9e720fe3e8c45e73fc8b4f7669d6b9f.
   Current full filefcbc94b0fa9df75bafb55de1511ec6a91492a835939a65c53d0af80badcba61a
   changes only a diagnostics getter's local handle snapshot, not this protocol.
   One event loop, one owned preparation operation, a finite request driver,
   abstract downstream waiter cancellation, and at most two explicit stop calls.
   A worker operation is not the lifetime of an executor's reusable OS thread.

   Binding plus create_task plus handle publication is one non-await loop step.
   The task may still be scheduled before to_thread submits it. A worker finish
   owns its finally/cleanup; delivery of Task.done is a distinct later loop step.
   Normal shield-await observation reaps only success. Cancelled refresh/stop
   and error observation retain owned handles, including a done-success handle
   after refresh cancellation. Callback observations never reap them. Creation
   failure before Task publication cleans up on loop; executor-dispatch failure
   after publication cleans up in the owned task and retains its error handle.

   Stop snapshots handles, waits without cancelling them, then atomically
   rereads preparation and decides whether a network-only cancel is safe.
   Its zero-time cancellation yield is separate from the final decision. The
   model's timer event is a fair eventual deadline, not a wall-clock bound.
   The normal guarded transport propagates CancelledError (spot_http_transport
   request428-440); a non-cooperative/stalled network remains pending. A custom
   dependency that suppresses cancel and later returns a JPEG is excluded.
   Another explicit stop can reap settled success after timeout/cancellation.
   Fresh-start checks are modelled as guarded observations, not a full new run;
   existing-running poll idempotence and other startup owners remain native
   regression responsibilities. No reset-for-tests transition exists here.

   Held is one logical preparation obligation; underlying queue publication,
   actual byte formulas, decode/append/retry and storage ownership are separate
   unchanged admission models and native tests. Normal worker completion here
   may mean ACCEPTED or an explicit rejected admission; neither is field QA.
   IDs and configuration/observation labels are immutable. A single combined
   input change tests off-loop binding; independent changes are checked in
   ImageAdmissionBinding. Callback identities coalesce equivalent observations;
   this is not a proof of exact callback counts or RSS.
   Public waiter/refresh/stop cancellation is modelled. Arbitrary cancellation
   of the PRIVATE preparation Task, loop-wide interpreter teardown, OOM, task
   arbitrary eager/nonstandard task factories, executor internals, hardware timing/GIL and filesystem results
   are excluded. Python ordinary finally and finite worker completion are
   assumed. Weak fairness means an enabled loop/worker step eventually runs;
   it does not mean real operating-system CPU or I/O latency is bounded.
   No mutex is shared for these loop-owned handles: non-await loop phases are
   atomic. Worker payload/account critical sections are abstracted by the
   separately verified admission handover; no condition variable is invented.
*)
CONSTANTS Requests, NetworkMode, CooperativeCancel, CreateFailAt, DispatchFailAt,
          WorkerFailAt, ChangeInputs, StopLimit
ASSUME /\ Requests\in Nat /\ NetworkMode\in{"ok","expected","unexpected","stalled"}
       /\ CooperativeCancel\in BOOLEAN /\ CreateFailAt\subseteq 1..Requests
       /\ DispatchFailAt\subseteq 1..Requests /\ WorkerFailAt\subseteq 1..Requests
       /\ ChangeInputs\in BOOLEAN /\ StopLimit\in 0..2
IDs == 1..Requests
TerminalR == {"idle","ok","expected","error","cancelled"}
PendingW == {"scheduled","queued","running","notifyOk","notifyError"}
DoneW == {"ok","error"}
EmptyBinding == [id|->0,configuration|->0,observation|->0]
VARIABLES g,r,w,s,held,activeOps,created,submitted,finished,settled,errors,
          bound,used,callbacks,consumed,configuration,observation,
          waiterCancelled,refreshCancelled,stopCancelled,freshTested,badFresh,
          refusedFresh,creationFailed,busyRejected,history
owner == <<g,r,w,held,activeOps,created,submitted,finished,settled,errors,bound,used>>
audit == <<callbacks,consumed,configuration,observation,waiterCancelled,
           refreshCancelled,stopCancelled,freshTested,badFresh,refusedFresh,
           creationFailed,busyRejected,history>>
vars == <<owner,s,audit>>
DoneR(i) == i=0 \/ (r.id=i /\ r.pc\in TerminalR)
DoneP(i) == i=0 \/ (w.id=i /\ w.pc\in DoneW)
SafeR(i) == i=0 \/ (r.id=i /\ r.pc\in{"ok","expected","cancelled"})
SafeP(i) == i=0 \/ (w.id=i /\ w.pc="ok")
Owned == g.rref#0 \/ g.pref#0 \/ held#{}
Init == /\ g=[issued|->0,rref|->0,pref|->0,accepting|->TRUE,unreaped|->{}]
        /\ r=[id|->0,pc|->"idle",cancelRequested|->FALSE]
        /\ w=[id|->0,pc|->"idle"]
        /\ s=[pc|->"idle",calls|->0,lr|->0,lp|->0,expired|->FALSE,res|->"none"]
        /\ held={} /\ activeOps={} /\ created={} /\ submitted={} /\ finished={}
        /\ settled={} /\ errors={} /\ bound=[i\in IDs|->EmptyBinding] /\ used=bound
        /\ callbacks={} /\ consumed={} /\ configuration=1 /\ observation=1
        /\ waiterCancelled=FALSE /\ refreshCancelled=FALSE /\ stopCancelled=FALSE
        /\ freshTested=FALSE /\ badFresh=FALSE /\ refusedFresh=0
        /\ creationFailed={} /\ busyRejected={} /\ history= <<>>

Request == /\ g.accepting /\ g.issued<Requests /\ r.pc\in TerminalR
           /\ g'=[g EXCEPT !.issued=@+1,!.rref=g.issued+1]
           /\ r'=[id|->g.issued+1,pc|->"network",cancelRequested|->FALSE]
           /\ UNCHANGED <<w,held,activeOps,created,submitted,finished,settled,errors,bound,used,s,audit>>
NetworkDone == /\ r.pc="network" /\ NetworkMode#"stalled" /\ ~r.cancelRequested
               /\ LET i==r.id IN
                  /\ IF NetworkMode#"ok"
                     THEN /\ r'=[r EXCEPT !.pc=IF NetworkMode="expected" THEN "expected" ELSE "error"]
                          /\ callbacks'=callbacks\cup{i}
                          /\ UNCHANGED <<g,w,held,created,bound,creationFailed,busyRejected>>
                     ELSE IF g.pref#0
                     THEN /\ r'=[r EXCEPT !.pc="ok"] /\ busyRejected'=busyRejected\cup{i}
                          /\ callbacks'=callbacks\cup{i}
                          /\ UNCHANGED <<g,w,held,created,bound,creationFailed>>
                     ELSE /\ bound'=[bound EXCEPT ![i]=[id|->i,configuration|->configuration,observation|->observation]]
                          /\ IF i\in CreateFailAt
                             THEN /\ r'=[r EXCEPT !.pc="error"] /\ creationFailed'=creationFailed\cup{i}
                                  /\ callbacks'=callbacks\cup{i}
                                  /\ UNCHANGED <<g,w,held,created>>
                             ELSE /\ g'=[g EXCEPT !.pref=i,!.unreaped=@\cup{i}]
                                  /\ w'=[id|->i,pc|->"scheduled"] /\ held'=held\cup{i}
                                  /\ created'=created\cup{i} /\ r'=[r EXCEPT !.pc="await"]
                                  /\ UNCHANGED <<callbacks,creationFailed>>
                          /\ UNCHANGED busyRejected
               /\ UNCHANGED <<activeOps,submitted,finished,settled,errors,used,s,
                              consumed,configuration,observation,waiterCancelled,refreshCancelled,
                              stopCancelled,freshTested,badFresh,refusedFresh,history>>
Dispatch == /\ w.pc="scheduled"
            /\ LET i==w.id IN
               /\ IF i\in DispatchFailAt
                  THEN /\ w'=[w EXCEPT !.pc="error"] /\ held'=held\{i}
                       /\ settled'=settled\cup{i} /\ errors'=errors\cup{i}
                       /\ callbacks'=callbacks\cup{i}
                       /\ UNCHANGED <<submitted,activeOps,used>>
                  ELSE /\ w'=[w EXCEPT !.pc="queued"] /\ submitted'=submitted\cup{i}
                       /\ activeOps'=activeOps\cup{i} /\ used'=[used EXCEPT ![i]=bound[i]]
                       /\ UNCHANGED <<held,settled,errors,callbacks>>
            /\ UNCHANGED <<g,r,created,finished,bound,s,consumed,configuration,observation,
                           waiterCancelled,refreshCancelled,stopCancelled,freshTested,badFresh,
                           refusedFresh,creationFailed,busyRejected,history>>
WorkerStart == /\ w.pc="queued" /\ w'=[w EXCEPT !.pc="running"]
               /\ UNCHANGED <<g,r,held,activeOps,created,submitted,finished,settled,errors,bound,used,s,audit>>
WorkerFinish == /\ w.pc="running"
                /\ w'=[w EXCEPT !.pc=IF w.id\in WorkerFailAt THEN "notifyError" ELSE "notifyOk"]
                /\ held'=held\{w.id} /\ activeOps'=activeOps\{w.id} /\ finished'=finished\cup{w.id}
                /\ UNCHANGED <<g,r,created,submitted,settled,errors,bound,used,s,audit>>
NotifyTask == /\ w.pc\in{"notifyOk","notifyError"}
              /\ w'=[w EXCEPT !.pc=IF w.pc="notifyOk" THEN "ok" ELSE "error"]
              /\ settled'=settled\cup{w.id} /\ callbacks'=callbacks\cup{w.id}
              /\ errors'=(IF w.pc="notifyError" THEN errors\cup{w.id} ELSE errors)
              /\ UNCHANGED <<g,r,held,activeOps,created,submitted,finished,bound,used,s,
                             consumed,configuration,observation,waiterCancelled,refreshCancelled,
                             stopCancelled,freshTested,badFresh,refusedFresh,creationFailed,busyRejected,history>>
ObservePreparation == /\ r.pc="await" /\ w.id=r.id /\ w.pc\in DoneW
                      /\ IF w.pc="ok"
                         THEN /\ g'=[g EXCEPT !.pref=IF @=w.id THEN 0 ELSE @,
                                               !.unreaped=@\{w.id}]
                              /\ r'=[r EXCEPT !.pc="ok"]
                         ELSE /\ r'=[r EXCEPT !.pc="error"] /\ UNCHANGED g
                      /\ callbacks'=callbacks\cup{r.id}
                      /\ UNCHANGED <<w,held,activeOps,created,submitted,finished,settled,errors,bound,used,s,
                                     consumed,configuration,observation,waiterCancelled,refreshCancelled,
                                     stopCancelled,freshTested,badFresh,refusedFresh,creationFailed,busyRejected,history>>
ClearRefresh == /\ r.pc\in TerminalR /\ g.rref=r.id /\ r.id#0
                /\ g'=[g EXCEPT !.rref=0]
                /\ UNCHANGED <<r,w,held,activeOps,created,submitted,finished,settled,errors,bound,used,s,audit>>
Callback(i) == /\ i\in callbacks /\ callbacks'=callbacks\{i} /\ consumed'=consumed\cup{i}
               /\ UNCHANGED <<owner,s,configuration,observation,waiterCancelled,refreshCancelled,
                              stopCancelled,freshTested,badFresh,refusedFresh,creationFailed,busyRejected,history>>
Change == /\ ChangeInputs /\ configuration=1 /\ configuration'=2 /\ observation'=2
          /\ UNCHANGED <<owner,s,callbacks,consumed,waiterCancelled,refreshCancelled,stopCancelled,
                         freshTested,badFresh,refusedFresh,creationFailed,busyRejected,history>>
CancelWaiter == /\ ~waiterCancelled /\ r.pc\in{"network","await"}
                /\ waiterCancelled'=TRUE
                /\ UNCHANGED <<owner,s,callbacks,consumed,configuration,observation,refreshCancelled,
                               stopCancelled,freshTested,badFresh,refusedFresh,creationFailed,busyRejected,history>>
CancelRefresh == /\ ~refreshCancelled /\ r.pc\in{"network","await"}
                 /\ refreshCancelled'=TRUE
                 /\ r'=[r EXCEPT !.cancelRequested=TRUE,
                                  !.pc=IF r.pc="await" \/ CooperativeCancel THEN "cancelled" ELSE @]
                 /\ callbacks'=(IF r.pc="await" \/ CooperativeCancel THEN callbacks\cup{r.id} ELSE callbacks)
                 /\ UNCHANGED <<g,w,held,activeOps,created,submitted,finished,settled,errors,bound,used,s,
                                consumed,configuration,observation,waiterCancelled,stopCancelled,
                                freshTested,badFresh,refusedFresh,creationFailed,busyRejected,history>>
NetworkCancelAck == /\ r.pc="network" /\ r.cancelRequested /\ CooperativeCancel
                    /\ r'=[r EXCEPT !.pc="cancelled"] /\ callbacks'=callbacks\cup{r.id}
                    /\ UNCHANGED <<g,w,held,activeOps,created,submitted,finished,settled,errors,bound,used,s,
                                   consumed,configuration,observation,waiterCancelled,refreshCancelled,
                                   stopCancelled,freshTested,badFresh,refusedFresh,creationFailed,busyRejected,history>>

CallStop == /\ s.pc\in{"idle","done"} /\ s.calls<StopLimit
            /\ g'=[g EXCEPT !.accepting=FALSE]
            /\ IF g.rref=0 /\ g.pref=0
               THEN /\ s'=[s EXCEPT !.pc="done",!.calls=@+1,!.lr=0,!.lp=0,!.expired=FALSE,
                                    !.res=IF held={} THEN "true" ELSE "false"]
                    /\ history'=Append(history,IF held={} THEN "true" ELSE "false")
               ELSE /\ s'=[s EXCEPT !.pc="wait",!.calls=@+1,!.lr=g.rref,!.lp=g.pref,!.expired=FALSE,!.res="none"]
                    /\ UNCHANGED history
            /\ UNCHANGED <<r,w,held,activeOps,created,submitted,finished,settled,errors,bound,used,
                           callbacks,consumed,configuration,observation,waiterCancelled,refreshCancelled,
                           stopCancelled,freshTested,badFresh,refusedFresh,creationFailed,busyRejected>>
Expire == /\ s.pc="wait" /\ ~s.expired /\ s'=[s EXCEPT !.expired=TRUE]
          /\ UNCHANGED <<owner,audit>>
StopAdvance == /\ s.pc="wait" /\ ((DoneR(s.lr) /\ DoneP(s.lp)) \/ s.expired)
               /\ IF s.lr#0 /\ ~DoneR(s.lr) /\ g.pref=0
                  THEN /\ r'=[r EXCEPT !.cancelRequested=TRUE]
                       /\ s'=[s EXCEPT !.lp=g.pref,!.pc="yield"]
                  ELSE /\ s'=[s EXCEPT !.lp=g.pref,!.pc="decide"] /\ UNCHANGED r
               /\ UNCHANGED <<g,w,held,activeOps,created,submitted,finished,settled,errors,bound,used,audit>>
StopYield == /\ s.pc="yield" /\ s'=[s EXCEPT !.pc="decide"]
             /\ UNCHANGED <<owner,audit>>
StopDecide == /\ s.pc="decide"
              /\ LET good==DoneR(s.lr) /\ DoneP(s.lp) /\ held={} /\ SafeR(s.lr) /\ SafeP(s.lp)
                 IN /\ IF good
                       THEN /\ g'=[g EXCEPT !.rref=IF @=s.lr THEN 0 ELSE @,
                                            !.pref=IF @=s.lp THEN 0 ELSE @,
                                            !.unreaped=IF g.pref=s.lp THEN @\{s.lp} ELSE @]
                       ELSE /\ UNCHANGED g
                    /\ s'=[s EXCEPT !.pc="done",!.res=IF good THEN "true" ELSE "false"]
                    /\ history'=Append(history,IF good THEN "true" ELSE "false")
              /\ UNCHANGED <<r,w,held,activeOps,created,submitted,finished,settled,errors,bound,used,
                             callbacks,consumed,configuration,observation,waiterCancelled,refreshCancelled,
                             stopCancelled,freshTested,badFresh,refusedFresh,creationFailed,busyRejected>>
CancelStop == /\ ~stopCancelled /\ s.pc\in{"wait","yield","decide"}
              /\ stopCancelled'=TRUE /\ s'=[s EXCEPT !.pc="done",!.res="cancelled"]
              /\ history'=Append(history,"cancelled")
              /\ UNCHANGED <<owner,callbacks,consumed,configuration,observation,waiterCancelled,
                             refreshCancelled,freshTested,badFresh,refusedFresh,creationFailed,busyRejected>>
TryFresh == /\ ~freshTested
            /\ LET allowed==g.pref=0 /\ g.rref=0 /\ held={}
               IN /\ freshTested'=TRUE
                  /\ refusedFresh'=(IF allowed THEN 0 ELSE IF w.pc="ok" /\ g.pref=w.id THEN 2 ELSE 1)
                  /\ badFresh'=(badFresh \/ (allowed /\ Owned))
            /\ UNCHANGED <<owner,s,callbacks,consumed,configuration,observation,waiterCancelled,
                           refreshCancelled,stopCancelled,creationFailed,busyRejected,history>>
WorkerStep == Dispatch \/ WorkerStart \/ WorkerFinish \/ NotifyTask
LoopStep == NetworkDone \/ ObservePreparation \/ ClearRefresh \/ NetworkCancelAck
StopStep == Expire \/ StopAdvance \/ StopYield \/ StopDecide
Next == Request \/ WorkerStep \/ LoopStep \/ (\E i\in IDs:Callback(i)) \/ Change
        \/ CancelWaiter \/ CancelRefresh \/ CallStop \/ StopStep \/ CancelStop \/ TryFresh
        \/ UNCHANGED vars
Spec == Init /\ [][Next]_vars /\ WF_vars(WorkerStep) /\ WF_vars(LoopStep) /\ WF_vars(StopStep)

TypeOK == /\ g\in[issued:0..Requests,rref:0..Requests,pref:0..Requests,accepting:BOOLEAN,unreaped:SUBSET IDs]
          /\ r\in[id:0..Requests,pc:{"idle","network","await","ok","expected","error","cancelled"},cancelRequested:BOOLEAN]
          /\ w\in[id:0..Requests,pc:{"idle","scheduled","queued","running","notifyOk","notifyError","ok","error"}]
          /\ s\in[pc:{"idle","wait","yield","decide","done"},calls:0..StopLimit,lr:0..Requests,lp:0..Requests,
                   expired:BOOLEAN,res:{"none","true","false","cancelled"}]
          /\ \A set\in{held,activeOps,created,submitted,finished,settled,errors,callbacks,consumed,creationFailed,busyRejected}:set\subseteq IDs
          /\ bound\in[IDs->[id:0..Requests,configuration:0..2,observation:0..2]]
          /\ used\in[IDs->[id:0..Requests,configuration:0..2,observation:0..2]]
          /\ configuration\in{1,2} /\ observation\in{1,2}
          /\ \A flag\in{waiterCancelled,refreshCancelled,stopCancelled,freshTested,badFresh}:flag\in BOOLEAN
          /\ refusedFresh\in 0..2
          /\ history\in Seq({"true","false","cancelled"}) /\ Len(history)<=StopLimit
OnePreparation == Cardinality(held)<=1 /\ Cardinality(activeOps)<=1
OwnerHandle == g.unreaped=(IF g.pref=0 THEN {} ELSE {g.pref})
OutstandingOwned == held\subseteq g.unreaped /\ activeOps\subseteq g.unreaped
WorkerOwnsCleanup == held=(IF w.pc\in{"scheduled","queued","running"} THEN {w.id} ELSE {})
ActualCompletion == settled\subseteq finished\cup DispatchFailAt /\ finished\subseteq submitted
TaskSettlementExact == (w.id\in settled) <=> (w.pc\in DoneW)
BindingPinned == \A i\in submitted:used[i]=bound[i] /\ used[i].id=i
ErrorHeld == errors\subseteq g.unreaped
CleanHonest == s.res="true" => g.pref=0 /\ g.rref=0 /\ g.unreaped={} /\ held={} /\ activeOps={}
FreshGuarded == ~badFresh
WaiterShielded == [][waiterCancelled' # waiterCancelled =>
                       UNCHANGED <<g.pref,g.unreaped,r,w,held,activeOps>>]_vars
RefreshShielded == [][refreshCancelled' # refreshCancelled =>
                        UNCHANGED <<g.pref,g.unreaped,w,held,activeOps>>]_vars
StopShielded == [][stopCancelled' # stopCancelled =>
                     UNCHANGED <<g.pref,g.unreaped,r,w,held,activeOps>>]_vars
PreparationProgress == \A i\in IDs:[](i\in created => <> (i\in settled))
StopReturns == [](s.pc\in{"wait","yield","decide"} => <> (s.pc="done"))

BeforeDispatch == w.pc="scheduled" /\ g.pref=w.id /\ held={w.id}
Running == w.pc="running"
CancelledWaiterRunning == waiterCancelled /\ w.pc="running"
CancelledRefreshOwned == r.pc="cancelled" /\ w.pc="running" /\ g.pref=w.id
CancelledStopOwned == stopCancelled /\ w.pc="running" /\ g.pref=w.id
TimeoutOwned == "false"\in{history[k]:k\in 1..Len(history)} /\ w.pc\in PendingW /\ g.pref=w.id
CompletedUnreaped == r.pc="cancelled" /\ w.pc="ok" /\ g.pref=w.id
RetryClean == s.calls=2 /\ s.res="true" /\ g.pref=0 /\ w.id#0 /\ w.pc="ok"
              /\ "false"\in{history[k]:k\in 1..Len(history)}
DispatchErrorOwned == w.pc="error" /\ w.id\in DispatchFailAt /\ g.pref=w.id
WorkerErrorOwned == w.pc="error" /\ w.id\in WorkerFailAt /\ g.pref=w.id
CreationErrorCleaned == creationFailed#{} /\ held={} /\ g.pref=0
CallbackErrorOwned == w.pc="error" /\ w.id\in consumed /\ g.pref=w.id
FreshRefusedUnreaped == refusedFresh=2 /\ w.pc="ok" /\ g.pref=w.id
PrepAppearedDuringStop == s.pc="wait" /\ s.lp=0 /\ g.pref#0
NewInputsOldBinding == configuration=2 /\ w.id\in submitted /\ used[w.id].configuration=1
NetworkCancelPending == r.pc="network" /\ r.cancelRequested /\ s.res="false" /\ g.pref=0
EmptyClean == g.issued=0 /\ s.res="true"
BusyRejectedWithOwner == busyRejected#{} /\ g.pref#0
====

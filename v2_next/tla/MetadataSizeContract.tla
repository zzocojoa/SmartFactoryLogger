---- MODULE MetadataSizeContract ----
(* One bounded metadata lifecycle; baseline source HEAD 9dee464d:
 backend/FacilityData/repository.py (5551 lines), SHA256
 234fb44898a8ef81cc09dd9dc1502a08bbd3f5df6f677d983a22e35854122572;
 persistence_validation.py (968 lines), SHA256
 f1cc19aa72897714a424650aedaac84e9b36dee154825bf3674aa3429dfe3085.
 Candidate repository SHA256
 732a6b673a7f3b6871a2b471bd30829ffe2d0dff61f8d2207edfd1a6918a50d7;
 candidate validator SHA256
 500f30c0a57dc22d0f5045912f7c65900727bd5f2479ce807f7329198af45ef6.
 Candidate mapping: repository 990-1009 CSV budget; 1867-1886 commit;
 1930-2005 registered read credit; 2007-2032 receipt extent read;
 2033-2117 stage; 2118-2201 publication identity; 2250-2297 reopen;
 2298-2737 initial creation; 2778-2786 close; 2930-2959 verify;
 4377-4512 closeout and 5522-5549 truthful shutdown.
 Validator 578-612 read (591-592 pre-read extent cap), 637-652 commit index;
 persistence_payload.py and persistence_trace.py were read in full: trace
 stores extent/hash, not metadata body. The five Allows guards below map to
 the three registered source guards and the validator's shared size alias.

 Bytes/Chars/Width are one unchanged config-dominated extent across initial
 creation, one registered update, final evidence, reopen and validation. A
 publication changes version/hash tokens, not this chosen size. Caller JSON
 preflight is assumed correct: Chars <= Bytes <= 4*Chars; Width in {1,2,4}.
 Bytes and workspace admission are separate. Capacity=MetadataLimit is the
 existing CSV pooled contract, not an added capacity. ReadHold and StageHold
 use production formulas. Base stands for other already-held CSV payload;
 one finite peer may reserve and release under the explicit runtime lock.
 Reservation failures retain update intent and RELEASE decoded-source credit
 on return, as the caller's ExitStack does. One explicit later retry is in
 scope: a failed stage must reread its source with fresh credit. Initial
 creation is not automatically retried. A second or intrinsically excessive
 workspace denial returns a pending/error outcome; history remains unclean.
 The bound is one retry, not a guarantee that arbitrary retries eventually
 find capacity. Timed backoff/repeated attempts are outside this model.
 This mapping replaced an artificial immediate retry/lock-starvation loop;
 its model-only failing trace is retained in external candidate-matrix-r1.
 Clean-close credit/handle/error assertions refer to an immutable close-time
 snapshot. A later reopened reader owns new credit in a distinct epoch.
 closed is the final closeout decision, not an OS CSV handle. Physical CSV
 close is assumed successful before the final refresh. The update RLock
 serializes metadata updaters; the optional peer owns only other CSV credit.

 create follows all gates; reopen/validate are seeded existing-file entries
 so metadata-bound cases do not pretend fresh creation admitted impossible
 workspaces. These seeds assume prior valid CSV identity/schema/commit.
 Read/source, publication, commit and reopen check results are Boolean fault
 abstractions of real extent/hash/inode/stat/schema checks. Commit readback
 reuses ORIGINAL stage credit; close uncertainty keeps that owner. All other
 finite operations succeed except Fault. Validator is a separate process:
 its bounded read is not charged to the runtime CSV pool. TraceEnvelope is
 a fixed small record+header containing extent/hash and bounded paths; trace
 append/publication is assumed successful unless Fault=append.

 A full JSON/parser/filesystem safety, actual RSS, timing, crash recovery,
 arbitrary peers/retries and unbounded caller inputs are not proved. The
 compatibility header precheck's read_text is excluded; this is not a proof
 that every operation before registration is memory bounded. Offline reads
 remain separately reserved at TraceLimit and are outside this target.
 There are no CV waits, consumer iterator, delivery queue or worker pool.
 Each critical section and unlocked phase is explicit. Weak fairness of
 finite owner/peer steps is assumed; no spurious wakes exist in this scope.
 NoSpuriousCap is frozen before the baseline RED and unchanged by the fix.
*)
EXTENDS Naturals
CONSTANTS TraceLimit, MetadataLimit, BufferBytes, Bytes, Chars, Width,
          Base, PeerBytes, TraceEnvelope, Entry, Fault
VARIABLES c, peer, charged, lock
vars == <<c, peer, charged, lock>>
ReadHold == 9 * (Bytes + 1) + BufferBytes
StageHold == Chars * (Width + 8) + 2 * BufferBytes
StageAllows == Bytes <= MetadataLimit
CommitAllows == Bytes <= MetadataLimit
ReopenAllows == Bytes <= MetadataLimit
IndexAllows == Bytes <= MetadataLimit
ValidateAllows == Bytes <= MetadataLimit
Faults == {"none", "sourceIdentity", "publishIdentity", "commitIdentity",
           "reopenIdentity", "validationHash", "closeBefore", "closeAfter",
           "append", "invalidJSON"}
BudgetPCs == {"reserveInitial", "releaseInitial", "reserveRead", "reserveStage",
             "releaseUpdate", "reserveReopen", "releaseReopen", "releaseError", "releaseRetry"}
Phases == BudgetPCs \cup {"budgetLock", "initialWrite", "initialVerify", "readSource",
 "stageRender", "stageCap", "publish", "commitCap", "commitOpen", "commitVerify",
 "commitClose", "append", "clearUpdate", "closeCSV", "reopenCap", "reopenRead",
 "clearReopen", "indexCap", "validate", "finish", "errorClear", "retryClear", "retryPending", "done"}
ASSUME /\ TraceLimit < MetadataLimit /\ TraceEnvelope <= TraceLimit
       /\ Bytes >= Chars /\ Bytes <= 4*Chars /\ Width \in {1,2,4}
       /\ Bytes \in Nat /\ Chars \in Nat /\ BufferBytes \in Nat /\ BufferBytes>0
       /\ Base \in Nat /\ PeerBytes \in Nat /\ Base <= MetadataLimit
       /\ Entry \in {"create", "reopen", "validate"}
       /\ Fault \in Faults
Init ==
 /\ c = [pc |-> CASE Entry="create" -> "reserveInitial"
                     [] Entry="reopen" -> "reopenCap" [] OTHER -> "indexCap",
          task |-> "reserveInitial", readHeld |-> 0, stageHeld |-> 0,
          liveRead |-> FALSE, liveStage |-> FALSE, handle |-> FALSE,
          pending |-> FALSE, waited |-> FALSE, runtimeError |-> FALSE,
          retryCount |-> 0, retryTask |-> "reserveInitial",
          capRejected |-> "none", failure |-> "none", retained |-> FALSE,
          created |-> (Entry#"create"), receipt |-> FALSE,
          fileVersion |-> IF Entry="create" THEN 0 ELSE 1,
          recordVersion |-> IF Entry="create" THEN 0 ELSE 1,
          published |-> (Entry#"create"), sourceVerified |-> (Entry#"create"),
          publishVerified |-> (Entry#"create"), commitVerified |-> (Entry#"create"),
          committed |-> (Entry#"create"), traceBytes |-> IF Entry="create" THEN 0 ELSE TraceEnvelope,
          recordExtent |-> IF Entry="create" THEN 0 ELSE Bytes,
          commitRequest |-> 0, commitOwner |-> "none",
          closed |-> (Entry#"create"), stopClean |-> (Entry#"create"),
          closeReadHeld |-> 0, closeStageHeld |-> 0, closeHandle |-> FALSE,
          closeRuntimeError |-> FALSE, closeCommitted |-> (Entry#"create"),
          reopenCapPassed |-> FALSE, reopened |-> (Entry="validate"),
          reopenVerified |-> (Entry="validate"), indexed |-> FALSE,
          validationRequest |-> 0, validationVerified |-> FALSE, verified |-> FALSE]
 /\ peer = [pc |-> "acquire", held |-> 0]
 /\ charged = Base /\ lock = 0
AcquireOwner ==
 /\ c.pc \in BudgetPCs /\ lock=0
 /\ c'=[c EXCEPT !.task=c.pc, !.pc="budgetLock"] /\ lock'=1
 /\ UNCHANGED <<peer,charged>>
CanRetry(task, amount) == task#"reserveInitial" /\ c.retryCount=0 /\ peer.held>0
                          /\ Base+c.readHeld+c.stageHeld+amount <= MetadataLimit
Reserve(task, amount, next, read) ==
 /\ c.pc="budgetLock" /\ c.task=task /\ lock=1
 /\ IF charged + amount <= MetadataLimit
       THEN /\ c'=[c EXCEPT !.pc=next,
                     !.readHeld=@ + (IF read THEN amount ELSE 0),
                     !.stageHeld=@ + (IF read THEN 0 ELSE amount)]
            /\ charged'=charged+amount
       ELSE /\ c'=[c EXCEPT !.pc=IF CanRetry(task,amount) THEN "retryClear" ELSE "errorClear",
                     !.pending=TRUE, !.waited=TRUE, !.runtimeError=TRUE,
                     !.retryCount=IF CanRetry(task,amount) THEN 1 ELSE @,
                     !.retryTask=IF task="reserveStage" THEN "reserveRead" ELSE task,
                     !.failure=IF CanRetry(task,amount) THEN @ ELSE "budget"]
            /\ UNCHANGED charged
 /\ lock'=0 /\ UNCHANGED peer
Release(task, next, releaseRead, releaseStage) ==
 /\ c.pc="budgetLock" /\ c.task=task /\ lock=1
 /\ charged'=charged-(IF releaseRead THEN c.readHeld ELSE 0)
                      -(IF releaseStage THEN c.stageHeld ELSE 0)
 /\ c'=[c EXCEPT !.pc=next, !.readHeld=IF releaseRead THEN 0 ELSE @,
                  !.stageHeld=IF releaseStage THEN 0 ELSE @]
 /\ lock'=0 /\ UNCHANGED peer
InitialWrite ==
 /\ c.pc="initialWrite"
 /\ c'=[c EXCEPT !.pc="initialVerify", !.liveStage=TRUE, !.created=TRUE, !.fileVersion=1]
 /\ UNCHANGED <<peer,charged,lock>>
InitialVerify ==
 /\ c.pc="initialVerify"
 /\ c'=[c EXCEPT !.pc="releaseInitial", !.receipt=TRUE, !.liveStage=FALSE]
 /\ UNCHANGED <<peer,charged,lock>>
ReadSource ==
 /\ c.pc="readSource"
 /\ c'=[c EXCEPT !.pc=IF Fault="sourceIdentity" THEN "errorClear" ELSE "reserveStage",
                  !.sourceVerified=(Fault#"sourceIdentity"), !.liveRead=(Fault#"sourceIdentity"),
                  !.failure=IF Fault="sourceIdentity" THEN "identity" ELSE @,
                  !.runtimeError=@ \/ Fault="sourceIdentity"]
 /\ UNCHANGED <<peer,charged,lock>>
StageRender ==
 /\ c.pc="stageRender"
 /\ c'=[c EXCEPT !.pc="stageCap", !.liveStage=TRUE]
 /\ UNCHANGED <<peer,charged,lock>>
RejectCap(gate) ==
 /\ c'=[c EXCEPT !.pc="errorClear", !.capRejected=gate,
                  !.failure="cap", !.runtimeError=TRUE]
 /\ UNCHANGED <<peer,charged,lock>>
StageCap ==
 /\ c.pc="stageCap"
 /\ IF StageAllows THEN /\ c'=[c EXCEPT !.pc="publish"] /\ UNCHANGED <<peer,charged,lock>>
                    ELSE RejectCap("stage")
Publish ==
 /\ c.pc="publish"
 /\ c'=[c EXCEPT !.pc=IF Fault="publishIdentity" THEN "errorClear" ELSE "commitCap",
                  !.publishVerified=(Fault#"publishIdentity"),
                  !.published=(Fault#"publishIdentity"),
                  !.fileVersion=IF Fault="publishIdentity" THEN @ ELSE 2,
                  !.pending=FALSE, !.retained=(Fault="publishIdentity"),
                  !.failure=IF Fault="publishIdentity" THEN "identity" ELSE @,
                  !.runtimeError=@ \/ Fault="publishIdentity"]
 /\ UNCHANGED <<peer,charged,lock>>
CommitCap ==
 /\ c.pc="commitCap"
 /\ IF CommitAllows THEN /\ c'=[c EXCEPT !.pc="commitOpen"] /\ UNCHANGED <<peer,charged,lock>>
                     ELSE RejectCap("commit")
CommitOpen ==
 /\ c.pc="commitOpen"
 /\ c'=[c EXCEPT !.pc="commitVerify", !.handle=TRUE,
                  !.commitRequest=Bytes+1, !.commitOwner="stage"]
 /\ UNCHANGED <<peer,charged,lock>>
CommitVerify ==
 /\ c.pc="commitVerify"
 /\ c'=[c EXCEPT !.pc="commitClose", !.commitVerified=(Fault#"commitIdentity"),
                  !.failure=IF Fault="commitIdentity" THEN "identity" ELSE @,
                  !.runtimeError=@ \/ Fault="commitIdentity"]
 /\ UNCHANGED <<peer,charged,lock>>
CommitClose ==
 /\ c.pc="commitClose"
 /\ c'=[c EXCEPT !.pc=IF c.failure#"none" \/ Fault \in {"closeBefore","closeAfter"}
                                THEN "errorClear" ELSE "append",
                  !.handle=(Fault="closeBefore"), !.commitRequest=0,
                  !.retained=(c.failure#"none" \/ Fault \in {"closeBefore","closeAfter"}),
                  !.failure=IF Fault \in {"closeBefore","closeAfter"} THEN "close" ELSE @,
                  !.runtimeError=@ \/ Fault \in {"closeBefore","closeAfter"}]
 /\ UNCHANGED <<peer,charged,lock>>
Append ==
 /\ c.pc="append"
 /\ c'=[c EXCEPT !.pc=IF Fault="append" THEN "errorClear" ELSE "clearUpdate",
                  !.committed=(Fault#"append"), !.retained=(Fault="append"),
                  !.traceBytes=IF Fault="append" THEN 0 ELSE TraceEnvelope,
                  !.recordExtent=IF Fault="append" THEN 0 ELSE Bytes,
                  !.recordVersion=IF Fault="append" THEN 0 ELSE c.fileVersion,
                  !.failure=IF Fault="append" THEN "append" ELSE @,
                  !.runtimeError=@ \/ Fault="append"]
 /\ UNCHANGED <<peer,charged,lock>>
ClearUpdate ==
 /\ c.pc="clearUpdate"
 /\ c'=[c EXCEPT !.pc="releaseUpdate", !.liveRead=FALSE, !.liveStage=FALSE, !.receipt=TRUE]
 /\ UNCHANGED <<peer,charged,lock>>
CloseCSV ==
 /\ c.pc="closeCSV"
 /\ c'=[c EXCEPT !.pc="reopenCap", !.closed=TRUE,
                  !.closeReadHeld=c.readHeld, !.closeStageHeld=c.stageHeld,
                  !.closeHandle=c.handle, !.closeRuntimeError=c.runtimeError,
                  !.closeCommitted=c.committed,
                  !.stopClean=(c.committed /\ ~c.runtimeError /\ c.failure="none")]
 /\ UNCHANGED <<peer,charged,lock>>
ReopenCap ==
 /\ c.pc="reopenCap"
 /\ IF ReopenAllows THEN /\ c'=[c EXCEPT !.pc="reserveReopen", !.reopenCapPassed=TRUE]
                         /\ UNCHANGED <<peer,charged,lock>>
                     ELSE RejectCap("reopen")
ReopenRead ==
 /\ c.pc="reopenRead"
 /\ c'=[c EXCEPT !.pc=IF Fault="reopenIdentity" THEN "errorClear" ELSE "clearReopen",
                  !.liveRead=TRUE, !.reopened=(Fault#"reopenIdentity"),
                  !.reopenVerified=(Fault#"reopenIdentity"),
                  !.failure=IF Fault="reopenIdentity" THEN "identity" ELSE @,
                  !.runtimeError=@ \/ Fault="reopenIdentity"]
 /\ UNCHANGED <<peer,charged,lock>>
ClearReopen ==
 /\ c.pc="clearReopen"
 /\ c'=[c EXCEPT !.pc="releaseReopen", !.liveRead=FALSE, !.receipt=TRUE]
 /\ UNCHANGED <<peer,charged,lock>>
IndexCap ==
 /\ c.pc="indexCap"
 /\ IF IndexAllows THEN /\ c'=[c EXCEPT !.pc="validate", !.indexed=TRUE]
                        /\ UNCHANGED <<peer,charged,lock>>
                    ELSE RejectCap("index")
Validate ==
 /\ c.pc="validate"
 /\ IF ValidateAllows
       THEN /\ c'=[c EXCEPT !.pc="finish", !.validationRequest=MetadataLimit+1,
                     !.validationVerified=(Fault \notin {"validationHash","invalidJSON"}),
                     !.failure=IF Fault \in {"validationHash","invalidJSON"} THEN "validation" ELSE @]
            /\ UNCHANGED <<peer,charged,lock>>
       ELSE RejectCap("validator")
Finish ==
 /\ c.pc="finish"
 /\ c'=[c EXCEPT !.pc="done",
                  !.verified=(c.stopClean /\ ~c.runtimeError /\ c.reopened /\ c.indexed /\ c.validationVerified)]
 /\ UNCHANGED <<peer,charged,lock>>
ErrorClear ==
 /\ c.pc="errorClear"
 /\ c'=[c EXCEPT !.pc="releaseError", !.liveRead=FALSE,
                  !.liveStage=c.retained, !.commitRequest=0]
 /\ UNCHANGED <<peer,charged,lock>>
RetryClear ==
 /\ c.pc="retryClear"
 /\ c'=[c EXCEPT !.pc="releaseRetry", !.liveRead=FALSE, !.liveStage=FALSE]
 /\ UNCHANGED <<peer,charged,lock>>
RetryPending ==
 /\ c.pc="retryPending"
 /\ c'=[c EXCEPT !.pc=c.retryTask]
 /\ UNCHANGED <<peer,charged,lock>>
Owner == AcquireOwner
 \/ Reserve("reserveInitial",StageHold,"initialWrite",FALSE)
 \/ Reserve("reserveRead",ReadHold,"readSource",TRUE)
 \/ Reserve("reserveStage",StageHold,"stageRender",FALSE)
 \/ Reserve("reserveReopen",ReadHold,"reopenRead",TRUE)
 \/ Release("releaseInitial","reserveRead",FALSE,TRUE)
 \/ Release("releaseUpdate","closeCSV",TRUE,TRUE)
 \/ Release("releaseReopen","indexCap",TRUE,FALSE)
 \/ Release("releaseError","done",TRUE,~c.retained)
 \/ Release("releaseRetry","retryPending",TRUE,TRUE)
 \/ InitialWrite \/ InitialVerify \/ ReadSource \/ StageRender \/ StageCap \/ Publish
 \/ CommitCap \/ CommitOpen \/ CommitVerify \/ CommitClose \/ Append \/ ClearUpdate
 \/ CloseCSV \/ ReopenCap \/ ReopenRead \/ ClearReopen \/ IndexCap \/ Validate \/ Finish \/ ErrorClear
 \/ RetryClear \/ RetryPending
PeerAcquire ==
 /\ peer.pc \in {"acquire","releaseAcquire"} /\ lock=0 /\ lock'=2
 /\ peer'=[peer EXCEPT !.pc=IF @="acquire" THEN "reserve" ELSE "release"]
 /\ UNCHANGED <<c,charged>>
PeerReserve ==
 /\ peer.pc="reserve" /\ lock=2
 /\ IF charged+PeerBytes<=MetadataLimit
       THEN /\ peer'=[peer EXCEPT !.pc="releaseAcquire", !.held=PeerBytes]
            /\ charged'=charged+PeerBytes
       ELSE /\ peer'=[peer EXCEPT !.pc="done"] /\ UNCHANGED charged
 /\ lock'=0 /\ UNCHANGED c
PeerRelease ==
 /\ peer.pc="release" /\ lock=2
 /\ charged'=charged-peer.held /\ peer'=[peer EXCEPT !.pc="done", !.held=0]
 /\ lock'=0 /\ UNCHANGED c
PeerStep == PeerAcquire \/ PeerReserve \/ PeerRelease
Terminal == c.pc="done" /\ peer.pc="done"
Done == Terminal /\ UNCHANGED vars
Next == Owner \/ PeerStep \/ Done
Spec == Init /\ [][Next]_vars /\ WF_vars(Owner) /\ WF_vars(PeerStep)
TypeOK == /\ c.pc \in Phases /\ c.task \in BudgetPCs /\ lock \in 0..2
          /\ c.readHeld \in {0,ReadHold} /\ c.stageHeld \in {0,StageHold}
          /\ c.fileVersion \in 0..2 /\ c.recordVersion \in 0..2
          /\ c.retryCount \in 0..1 /\ c.retryTask \in BudgetPCs
          /\ peer.pc \in {"acquire","reserve","releaseAcquire","release","done"}
          /\ peer.held \in {0,PeerBytes} /\ charged \in Nat
          /\ \A name \in {"liveRead","liveStage","handle","pending","waited","runtimeError",
                    "retained","created","receipt","published","sourceVerified","publishVerified",
                    "commitVerified","committed","closed","stopClean","closeHandle","closeRuntimeError",
                    "closeCommitted","reopenCapPassed","reopened","reopenVerified","indexed",
                    "validationVerified","verified"}: c[name] \in BOOLEAN
NoSpuriousCap == Bytes <= MetadataLimit => c.capRejected="none"
SizeBound == /\ (c.indexed \/ c.reopenCapPassed \/ c.commitRequest>0 => Bytes<=MetadataLimit)
             /\ (c.validationRequest>0 => c.validationRequest=MetadataLimit+1 /\ Bytes<=MetadataLimit)
BudgetSafe == charged<=MetadataLimit /\ charged=Base+c.readHeld+c.stageHeld+peer.held
CreditOwned == /\ (c.liveRead => c.readHeld=ReadHold)
               /\ ((c.liveStage \/ c.handle) => c.stageHeld=StageHold)
               /\ (c.commitRequest>0 => c.commitOwner="stage"
                        /\ c.commitRequest+BufferBytes<=c.stageHeld)
               /\ (c.pc="done" => c.readHeld=0 /\ (c.retained \/ c.stageHeld=0))
               /\ (c.pc="retryPending" => c.readHeld=0 /\ c.stageHeld=0
                                             /\ ~c.liveRead /\ ~c.liveStage /\ c.pending)
IdentitySafe == /\ (c.committed => c.sourceVerified /\ c.publishVerified /\ c.commitVerified
                                    /\ c.recordVersion=c.fileVersion /\ c.recordExtent=Bytes)
                /\ (c.reopened => c.reopenVerified)
                /\ (c.verified => c.validationVerified)
CleanTruthful == /\ (c.stopClean => c.closeCommitted /\ c.closed /\ ~c.closeRuntimeError
                           /\ ~c.closeHandle /\ c.closeReadHeld=0 /\ c.closeStageHeld=0)
                 /\ (c.verified => c.stopClean /\ c.committed /\ c.reopened /\ c.indexed
                                      /\ c.failure="none" /\ ~c.retained)
TraceSmall == c.traceBytes<=TraceLimit
Progress == <>Terminal
FullLifecycleSuccess == Entry="create" /\ c.verified
AboveTraceSuccess == FullLifecycleSuccess /\ Bytes>TraceLimit
ReadAtFull == c.pc="readSource" /\ charged=MetadataLimit
AggregateAtFull == c.pc="stageCap" /\ charged=MetadataLimit
BudgetRetry == c.waited /\ c.retryCount=1 /\ c.published /\ c.committed /\ c.pc="done"
RetryExhaustedPending == c.pc="done" /\ c.retryCount=1 /\ c.failure="budget" /\ ~c.verified
BudgetPending == c.pc="done" /\ c.failure="budget" /\ ~c.stopClean
RetainedClose == c.pc="done" /\ c.retained /\ c.handle
ClosedUncertain == c.pc="done" /\ c.retained /\ ~c.handle /\ c.failure="close"
IdentityRejected == c.pc="done" /\ c.failure="identity" /\ ~c.committed
ReopenBoundaryAccepted == c.reopenCapPassed /\ Bytes=MetadataLimit
MetadataBoundRejected == c.pc="done" /\ c.capRejected#"none" /\ Bytes>MetadataLimit
ValidatorAtMetadataBound == c.verified /\ Bytes=MetadataLimit
====

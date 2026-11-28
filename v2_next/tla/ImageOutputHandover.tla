----------------------- MODULE ImageOutputHandover -----------------------
EXTENDS Naturals, Integers, FiniteSets, Sequences

(*
PREPARED_NOT_EXECUTED (current recovery-stop correspondence). Historical root
evaluation failures, temporal counterexamples and timeouts remain preserved;
no PASS for this candidate is implied.

Source preparation: image-output-protocol-formal-agent-r1/source-pins.json
is historical. Source binding remains unchanged source-pins-native-r5.json.
The native r4 changes add the
initialization-failure startup guard and one original compact native-result
slot, installed in the data finally before releasing its body/lease, and the
accepted-output-context failure's manual body/lease retention before data I/O.
The r5 change also permits a preexisting manifest-only physical owner to adopt
an original source under the account lock, without waiting for initializer I/O.
Root observed an integer/record equality evaluation error in the historical
r3 model. The domain-disjoint record sentinel encodes Python None. Root's next
no-close probe exposed a missing trace-turn ACK ordering constraint. That
projection is retained. This candidate adds the actual restarted-recovery
stop branch; all existing properties, source assumptions, cases and fairness
remain unchanged. No checker execution is included in this preparation.

Mapped code:
  backend/FacilityData/image_output_evidence.py:31-284: original claim/accept,
  per-sink state/revision/fingerprint, bounded result hand-over, own trace ACK.
  image_production_trace.py:58-163: acquisition/binding/disposition.
  temperature_production_trace.py:177-334: producer freeze, source/receipt
  settlement, terminal output summary and bounded caller join.
  drivers/spot_api.py:434-439: mutable physical interval box; 884-981:
  source registration/adoption, manifest request and activation; 1036-1077:
  native wrapper, exact source close and result transfer; 1080-1379:
  same-event retry, metadata publication and actual retention cleanup;
  2033-2379: original preparation/admission; 5221-5673: lifecycle, restart,
  stop and shutdown status (the status function itself is 5619-5673).
  spot_image_fact.py:375-527,571-655: JPEG close/reuse and fact close/hash.
  image_output_content.py:29-56: abstract original/fact content identities.
  persistence_trace.py:203-264,403-469: bounded append, segment flush/ACK.
  Coordinates were refreshed against the exact unchanged native-r5 sources.

Atomic actions represent mutex critical sections; the native JPEG, fact,
encoding and trace-write phases are separate unlocked actions. The special
registered-before-Thread.start boundary has two steps with startingLock held
through their return/unwind; competing account-lock actions cannot enter it.
The model projects native work that may start before Thread.start returns to
the immediately following worker action. No claim about Python scheduler
latency or asynchronous interruption inside Thread.start follows.
Official startup's separate guard/adoption lock acquisitions can race.
No Python lock survives a with-statement unwind in this scope. Account->pub
and append->pub locking are projected as their serial critical sections;
the model does not prove CPython mutex internals or arbitrary abrupt process
termination/OOM during allocation. Allocations under these locks include
Thread/source objects, dict/count snapshots, compact result construction and
trace.append JSON preparation. The model requires ordinary finite allocation,
exception unwinding and finite OS I/O/cleanup (or an explicit failure return).
Trace/worker waits have explicit pc states. Spurious wake is un-fair; normal
work/timeout/thread actions are weakly fair. Idle is an explicit stutter, so
lost progress is a liveness violation rather than a TLC deadlock.
Trace idle denotes the next turn's ACK/work entry. Actual _turn acknowledges
first, but a late flush may make an ACK eligible before _run waits once.
That finite post-flush wait is projected as stutter; the model does NOT claim
that source code never waits with an eligible ACK. Sleep cannot replace the
next turn's mandatory own/opaque ACK work, and normal wake includes ACK-ready
timeout progress. Native/caller interleavings remain available before ACK;
the existing weak fairness and unfair spurious wakes are unchanged.
Caller phases distinguish producer-stop wait, native join, then trace close.
A producer-wait timeout leaves the original preparation/run open; only a
second explicit caller choice (at most2 here) can retry that close. No consumer
choice is fair. DrainTerminates applies only after trace close actually began;
CallerReturns applies to every allowed call, including those incomplete waits.

One original acquisition has two required sink obligations. Config may change
once while preparation is outstanding. Keys, abstract source hashes and two
destinations are immutable after bind; equal hashes never merge distinct IDs.
File content/identity verification is abstracted by the native callback:
"good" means verified closed original content. Hash cryptography, filesystem
atomicity, Python object/RSS/byte arithmetic and arbitrary external file
modification after ACK are NOT proved here. The separate hash arithmetic
target/native file tests must remain connected to the final source.

Ordinary Init (PreexistingWarm=FALSE) begins with prod.startPhase="ready":
original recorder/startup readiness is supplied by its caller. Only
PreexistingWarm=TRUE models the official pre-installation gate and live warm
adoption path. This scope does not establish every ordinary startup stage.
One native worker only. Its physical box lifetime is distinct from a tracked
source interval. PreexistingWarm starts with one live manifest-only initializer,
no tracked source, and no accepted originals. Official startup checks its
eligibility and later adopts under a second account critical section. Initial
I/O can complete or fail between those sections; successful warm initialization
stays alive/idle, and never exits spontaneously. WarmInitFails represents the
real initializer-error cause of the untracked close/adopt race. No fault-free
spontaneous thread exit is invented to reach that race. Acquisition is disabled
until official activation returns. A live closed box can make the real helper
return without adoption; its recorded failure and queued ownership remain.
Fresh admission may put an original into the queue before Thread.start. Its
bound production disposition remains unsettled until the helper returns via a live
thread, caught startup failure, or recorded initializer deferral. The separate
accounting preparation-set token has already been removed by atomic queue
admission; it is NOT falsely retained until the later disposition settlement.
If the original publisher fails after acceptance but before source.open, the
real enqueue wrapper catches that Exception, latches owner/publisher failure,
and returns ACCEPTED. FailSourceRegistration models that helper return without
inventing a started thread or a source that never opened; original queue/task/
lease ownership remains until manual recovery.
A restarted owner can enter idle with both original recovery and a warm
request pending. Native source 1098-1105 checks retained recovery first and
breaks on STOP/baseline irrespective of warm requests or queued successors.
StopIdleNative includes that recovery-priority exit. Existing retention and
wrapper cleanup close only this interval's source; original recovery bodies,
leases, unfinished queue tasks and recorded initialization failure remain.
No new retry, warm-before-queue ordering or successful data drain is implied.
Retention cleanup, account-lock closed+source extraction, exact source.close,
and physical thread return are separate steps. Adoption never waits for
unrelated initialization I/O and never reads a later global recorder at exit.
MaxIntervals counts sequential original-source intervals, never extra workers. Finite tested failures occur at most
once per configured ID. InitFailAt and FactRetryAt are disjoint so at most two
data attempts suffice. Arbitrarily many recurring I/O failures are outside
this finite liveness bound; permanent metadata/publication refusal is included
for ownership and bounded-caller properties, not a drain-success claim.

HeldTaskPrefix represents earlier queued original bodies under their already
checked normal finite consume/ACK contract; one opaque normal completion is
one projection step. Its count participates in the actual128-task admission
guard and global native accounting offset. Explicit sink states below cover
only Ids, not the opaque originals. It is NOT a proof of128 independent
originals' sink-state combinations or fault interleavings.
PrefillSegments/PrefillTail represent already retained original binding/start
or earlier trace records before the modeled data work. HeldReceiptPrefix
represents older, opaque original results. They exercise exact shipped
128-task / 2*1000-receipt limits without pretending that two explicit IDs
enumerate every 2000-ID state. Their prefix is released atomically after its
token is durable. This is a stated occupancy projection, NOT an all-sizes
bisimulation. QueueRefuseAt injects Queue.put_nowait's defensive Full branch:
with stock equal queue/pending limits and only cooperating callers that branch
is model-only; the real full unfinished-task rejection is modeled separately.

The native result slot is a single current untransferred record. Metadata
refusal keeps it while data bodies are released or remain with same-event
recovery. A fatal native exit retains it for manual recovery and latches
failure; it does not automatically replay data or metadata. The terminal trace
may truthfully record incomplete outputs while a manual body/result remains.
Only whole close-success requires every obligation/owner/resource settled.
Model history sets/sequences are bounded proof ghosts, not runtime maps or
queues. Admission/dequeue/attempt history makes this target's delivery ordering
explicit: first dequeue is a FIFO prefix of successful original admission;
recovery of the same original precedes queued successors and cannot start
with an untransferred compact result. Already accepted queued work may drain
after stop, but a same-event data retry may not start after stop. Failed/sealed
publishers and a fatal owner forbid fresh admission and new output contexts.
An output context already active when publication fails may finish its original
data phases; this is not a global no-I/O-after-error guarantee. Per-capture
ordinary errors do not terminate all later originals: recoverable errors retain
priority, nonretryable outcomes can precede a later original, and fatal/manual
ownership blocks progress. Original revisions prevent a late earlier success
ACK from clearing newer uncertainty. No generic consumer exception FIFO or
end-of-stream API exists here; no stronger error ordering is claimed.
After successful publisher transfer, its published flag defines ownership;
the native slot's short-lived alias until its account-lock clear is projected
into that transfer action. This is logical ownership, not reference-count or
arbitrary asynchronous-exception atomicity between Python instructions.
*)

CONSTANTS Items, QueueCapacity, ReceiptCapacity, SegmentSlots,
          RecordsPerSegment, PrefillSegments, PrefillTail, HeldReceiptPrefix, HeldTaskPrefix,
          InitFailAt, FactRetryAt, UncertainAt, QueueRefuseAt,
          StartFails, FatalAt, FatalStage, RetentionFails, PermanentRefusal,
          TraceFailureMode, MaxIntervals, WarmSource, WarmInitFails, PreexistingWarm

Ids == 1..Items
Sinks == {"jpeg", "fact"}
States == {"PENDING", "DATA_WRITTEN_EVIDENCE_PENDING", "COMMITTED",
           "RECOVERY_PENDING", "UNCERTAIN", "FAILED"}
DP == "DATA_WRITTEN_EVIDENCE_PENDING"
Pairs == Ids \X Sinks
ResultKeys == Ids \X (1..2)
NoResult == [absent |-> TRUE]

ASSUME /\ Items \in 0..5
       /\ QueueCapacity \in {1, 2, 128}
       /\ ReceiptCapacity \in {1, 2, 2000}
       /\ SegmentSlots \in {1, 2}
       /\ RecordsPerSegment \in {1, 2, 1000}
       /\ PrefillSegments \in 0..SegmentSlots
       /\ PrefillTail \in 1..RecordsPerSegment
       /\ HeldReceiptPrefix \in 0..ReceiptCapacity
       /\ HeldTaskPrefix \in 0..QueueCapacity
       /\ InitFailAt \subseteq Ids
       /\ FactRetryAt \subseteq Ids
       /\ InitFailAt \cap FactRetryAt = {}
       /\ UncertainAt \subseteq FactRetryAt
       /\ QueueRefuseAt \subseteq Ids
       /\ FatalAt \subseteq Ids
       /\ FatalStage \in {"none", "before-data", "after-jpeg", "finish", "cleanup", "metadata"}
       /\ StartFails \in BOOLEAN
       /\ RetentionFails \in BOOLEAN
       /\ PermanentRefusal \in BOOLEAN
       /\ WarmSource \in BOOLEAN
       /\ WarmInitFails \in BOOLEAN
       /\ PreexistingWarm \in BOOLEAN
       /\ (PreexistingWarm => WarmSource /\ ~StartFails /\ HeldTaskPrefix = 0)
       /\ TraceFailureMode \in {"none", "once", "permanent", "fatal"}
       /\ MaxIntervals \in 1..3
       /\ MaxIntervals >= Cardinality(InitFailAt) + 1 + (IF WarmInitFails THEN 1 ELSE 0)
       /\ (HeldTaskPrefix > 0 =>
            InitFailAt = {} /\ FactRetryAt = {} /\ FatalAt = {}
             /\ ~StartFails /\ ~WarmInitFails /\ TraceFailureMode = "none")

VARIABLES prod, data, out, native, trace, caller
vars == <<prod, data, out, native, trace, caller>>
AccountAvailable == ~native.startingLock

SeqSet(q) == {q[k] : k \in DOMAIN q}
QueueSet == SeqSet(data.queue)
AckKeys == {out.acks[k].key : k \in DOMAIN out.acks}
HeldKeys == IF out.held = NoResult THEN {} ELSE {out.held.key}
PendingBodies == {i \in out.accepted :
                    data.body[i] \in {"queue", "worker", "recovery", "manual"}}
ActiveCount == Cardinality(out.accepted)
AllCommitted == \A i \in out.accepted : \A s \in Sinks : out.state[i][s] = "COMMITTED"
AllDispositions == \A i \in prod.produced : prod.disposition[i] \in {"ACCEPTED", "REJECTED", "EXCLUDED"}
NoRejectedOriginals == \A i \in prod.produced : prod.disposition[i] # "REJECTED"
LastToken == IF Len(trace.segments) = 0 THEN 0 ELSE trace.head + Len(trace.segments) - 1
UseTail == /\ Len(trace.segments) > 0
           /\ LastToken \notin trace.sealed
           /\ trace.segments[Len(trace.segments)] < RecordsPerSegment
CanAppendTrace == UseTail \/ Len(trace.segments) < SegmentSlots
AppendToken == IF UseTail THEN LastToken ELSE trace.next
AppendedSegments == IF UseTail
                      THEN [trace.segments EXCEPT ![Len(trace.segments)] = @ + 1]
                      ELSE Append(trace.segments, 1)
CanTransfer == /\ ~out.failed /\ ~out.sealed /\ ~PermanentRefusal
               /\ Len(out.acks) + out.oldAcks < ReceiptCapacity
               /\ CanAppendTrace
TerminalSourcesSettled == /\ caller.freeze /\ prod.pc = "done" /\ AllDispositions
                          /\ native.stop /\ ~native.source
                          /\ Len(out.acks) = 0 /\ out.oldAcks = 0
                          /\ (out.held = NoResult \/ out.failed)
CanRecordTerminal == TerminalSourcesSettled /\ Len(trace.segments) = 0
NativeClean == /\ ~native.ownerFailed /\ ~native.initFailure
               /\ ~native.retentionHeld /\ ~native.warmPending /\ data.unfinished = 0
               /\ data.oldTasks = 0
               /\ native.pc \in {"dead", "failed", "off"}
CompleteClose == /\ trace.terminal /\ trace.outputsComplete
                 /\ NativeClean /\ NoRejectedOriginals /\ ~trace.historicalFailure /\ ~out.failed
                 /\ out.held = NoResult /\ ~native.source
                 /\ Len(out.acks) = 0 /\ out.oldAcks = 0

DefaultStates == [i \in Ids |-> [s \in Sinks |-> "PENDING"]]
DefaultVersions == [i \in Ids |-> [s \in Sinks |-> 0]]
DefaultPrints == [i \in Ids |-> [s \in Sinks |-> "none"]]
DefaultBools == [i \in Ids |-> [s \in Sinks |-> FALSE]]
DefaultWrites == [i \in Ids |-> [s \in Sinks |-> 0]]

Init ==
  /\ prod = [pc |-> "acquire", next |-> 1, current |-> 0, config |-> 1,
              startPhase |-> IF PreexistingWarm THEN "gate" ELSE "ready",
              installed |-> ~PreexistingWarm, activationReturned |-> ~PreexistingWarm,
              warmAtGate |-> FALSE, kickWitness |-> [i \in Ids |-> 0],
              produced |-> {}, bound |-> [i \in Ids |-> 0],
              disposition |-> [i \in Ids |-> "NONE"]]
  /\ data = [queue |-> <<>>, body |-> [i \in Ids |-> "none"],
              target |-> [i \in Ids |-> 0], payloadHash |-> [i \in Ids |-> 0],
              lease |-> {}, decoded |-> FALSE, enqueued |-> 0, unfinished |-> 0,
              written |-> 0, failed |-> 0, completed |-> {},
              oldTasks |-> HeldTaskPrefix, oldWritten |-> 0,
              admissionOrder |-> <<>>, dequeueOrder |-> <<>>, attemptEvents |-> <<>>,
              admissionAfterBarrier |-> FALSE, attemptAfterBarrier |-> FALSE,
              writes |-> DefaultWrites, confirmed |-> DefaultBools,
              attempts |-> [i \in Ids |-> 0], initTried |-> {}, retryTried |-> {},
              fatalTried |-> {}, resultCreated |-> {}]
  /\ out = [accepted |-> {}, claimed |-> {}, state |-> DefaultStates,
             version |-> DefaultVersions, fingerprint |-> DefaultPrints,
             counts |-> [s \in Sinks |-> [st \in States |-> 0]],
             held |-> NoResult, acks |-> <<>>, acked |-> {}, reported |-> {},
             reportedCount |-> 0, oldAcks |-> HeldReceiptPrefix,
             proofVersion |-> DefaultVersions, proofToken |-> DefaultVersions,
             failed |-> FALSE, sealed |-> FALSE, refusalSeen |-> FALSE,
             staleAckSeen |-> FALSE, sameSegmentSeen |-> FALSE]
  /\ native = [pc |-> IF PreexistingWarm THEN "warmio" ELSE "off",
                current |-> 0, recovery |-> 0, source |-> FALSE,
                physical |-> IF PreexistingWarm THEN 1 ELSE 0, alive |-> PreexistingWarm,
                startingLock |-> FALSE,
                boxClosed |-> ~PreexistingWarm, attached |-> FALSE,
                sourcePhysical |-> 0, extracted |-> 0, extractedPhysical |-> 0,
                closeCount |-> [k \in 1..MaxIntervals |-> 0],
                adopted |-> FALSE, adoptedDuringIO |-> FALSE,
                refusedClosedAdoption |-> FALSE, noSourceCloseSeen |-> FALSE,
                interval |-> 0, opened |-> {}, closed |-> {}, stop |-> FALSE,
                observed |-> {}, fate |-> "none", exitAfter |-> FALSE,
                fatal |-> FALSE, ownerFailed |-> FALSE, ownerFailureEver |-> FALSE,
                initFailure |-> FALSE, initFailureEver |-> FALSE,
                warmPending |-> WarmSource, warmTried |-> FALSE,
                retentionHeld |-> FALSE, replacementStarted |-> FALSE,
                initExitSeen |-> FALSE, restartSeen |-> FALSE]
  /\ trace = [pc |-> "idle", head |-> 1, next |-> PrefillSegments + 1,
               segments |-> [k \in 1..PrefillSegments |->
                               IF k = PrefillSegments THEN PrefillTail ELSE RecordsPerSegment],
               sealed |-> {k \in 1..PrefillSegments :
                               k < PrefillSegments \/ PrefillTail = RecordsPerSegment},
               durable |-> 0, historicalFailure |-> FALSE, errorEver |-> FALSE,
               stopToken |-> 0, summaryToken |-> 0,
               terminal |-> FALSE, outputsComplete |-> FALSE]
  /\ caller = [pc |-> "idle", phase |-> "none", calls |-> 0,
                request |-> FALSE, freeze |-> FALSE, deadline |-> FALSE,
                returned |-> FALSE, clean |-> FALSE, timeout |-> FALSE, timeoutEver |-> FALSE]

\* A target equal to the remembered fingerprint preserves COMMITTED on reuse.
Changed(i, s, prints) == prints[s] # out.fingerprint[i][s]
NewState(i, s, targets, prints) ==
  IF Changed(i, s, prints) THEN targets[s] ELSE out.state[i][s]
ShiftCount(s, st, i, targets, prints) ==
  out.counts[s][st]
   - (IF Changed(i, s, prints) /\ out.state[i][s] = st THEN 1 ELSE 0)
   + (IF Changed(i, s, prints) /\ targets[s] = st THEN 1 ELSE 0)
ReportedOut(i, targets, prints) ==
  [out EXCEPT
    !.state[i] = [s \in Sinks |-> NewState(i, s, targets, prints)],
    !.version[i] = [s \in Sinks |-> @ [s] + IF Changed(i, s, prints) THEN 1 ELSE 0],
    !.fingerprint[i] = prints,
    !.counts = [s \in Sinks |-> [st \in States |-> ShiftCount(s, st, i, targets, prints)]]]

Targets(i, sink, target) ==
  [s \in Sinks |-> IF s = sink THEN target ELSE out.state[i][s]]
Prints(i, sink, fingerprint) ==
  [s \in Sinks |-> IF s = sink THEN fingerprint ELSE out.fingerprint[i][s]]
ErrorTargets(i, target) ==
  [s \in Sinks |-> IF s \in native.observed THEN out.state[i][s] ELSE target]
ErrorPrints(i, target) ==
  [s \in Sinks |-> IF s \in native.observed THEN out.fingerprint[i][s] ELSE target]
FailureOut(i, target) == ReportedOut(i, ErrorTargets(i, target), ErrorPrints(i, target))

Acquire ==
  /\ AccountAvailable /\ prod.pc = "acquire" /\ prod.startPhase = "ready" /\ ~caller.request /\ prod.next <= Items
  /\ prod' = [prod EXCEPT !.pc = "bind", !.current = prod.next,
               !.produced = @ \cup {prod.next}]
  /\ data' = [data EXCEPT !.body[prod.next] = "producer"]
  /\ UNCHANGED <<out, native, trace, caller>>

ProducerDone ==
  /\ prod.pc = "acquire" /\ prod.startPhase = "ready" /\ (caller.request \/ prod.next > Items)
  /\ prod' = [prod EXCEPT !.pc = "done", !.current = 0]
  /\ UNCHANGED <<data, out, native, trace, caller>>

BindOriginal ==
  /\ prod.pc = "bind"
  /\ prod' = [prod EXCEPT !.pc = "encode", !.bound[prod.current] = prod.config]
  /\ out' = [out EXCEPT !.claimed = @ \cup {prod.current}]
  /\ UNCHANGED <<data, native, trace, caller>>

EncodeOriginal ==
  /\ prod.pc = "encode"
  /\ prod' = [prod EXCEPT !.pc = "admit"]
  /\ data' = [data EXCEPT !.payloadHash[prod.current] = prod.current]
  /\ UNCHANGED <<out, native, trace, caller>>

CanAccept(i) == /\ ~native.stop /\ ~native.ownerFailed /\ ~out.failed /\ ~out.sealed
                /\ data.unfinished + data.oldTasks < QueueCapacity /\ i \notin QueueRefuseAt
AcceptOriginal ==
  /\ AccountAvailable /\ prod.pc = "admit" /\ CanAccept(prod.current)
  /\ LET i == prod.current IN
       /\ prod' = [prod EXCEPT !.pc = "settle"]
       /\ data' = [data EXCEPT !.admissionOrder = Append(@, i),
                    !.admissionAfterBarrier = @ \/ native.stop \/ native.ownerFailed \/ out.failed \/ out.sealed,
                    !.queue = Append(@, i), !.body[i] = "queue",
                    !.target[i] = prod.bound[i], !.lease = @ \cup {i},
                    !.enqueued = @ + 1, !.unfinished = @ + 1]
       /\ out' = [out EXCEPT !.accepted = @ \cup {i},
                   !.counts = [s \in Sinks |-> [st \in States |->
                       out.counts[s][st] + IF st = "PENDING" THEN 1 ELSE 0]]]
  /\ UNCHANGED <<native, trace, caller>>

RejectOriginal ==
  /\ AccountAvailable /\ prod.pc = "admit" /\ ~CanAccept(prod.current)
  /\ prod' = [prod EXCEPT !.pc = "acquire", !.next = @ + 1,
               !.disposition[prod.current] = "REJECTED", !.current = 0]
  /\ data' = [data EXCEPT !.body[prod.current] = "released"]
  /\ UNCHANGED <<out, native, trace, caller>>

NativeKickReturned == native.alive \/ native.ownerFailed \/ native.initFailure
KickWitness == IF native.alive THEN 1 ELSE IF native.ownerFailed THEN 2
               ELSE IF native.initFailure THEN 3 ELSE 0
SettleAccepted ==
  /\ prod.pc = "settle" /\ NativeKickReturned /\ AccountAvailable
  /\ prod' = [prod EXCEPT !.pc = "acquire", !.next = @ + 1,
               !.disposition[prod.current] = "ACCEPTED",
               !.kickWitness[prod.current] = KickWitness, !.current = 0]
  /\ UNCHANGED <<data, out, native, trace, caller>>

ConfigPublication ==
  /\ AccountAvailable /\ prod.config = 1
  /\ prod' = [prod EXCEPT !.config = 2]
  /\ UNCHANGED <<data, out, native, trace, caller>>

ProducerStep == Acquire \/ ProducerDone \/ BindOriginal \/ EncodeOriginal
                \/ AcceptOriginal \/ RejectOriginal \/ SettleAccepted

\* Each action below is a separate critical section; initializer I/O is unlocked.
WarmOwnerEligible == native.alive /\ ~native.boxClosed /\ ~native.source
                      /\ ~native.stop /\ ~native.ownerFailed /\ ~native.initFailure
OfficialStartAllowed ==
  /\ AccountAvailable /\ prod.pc = "acquire" /\ data.unfinished = 0 /\ data.oldTasks = 0
  /\ ~native.ownerFailed /\ ~native.initFailure /\ ~native.stop
  /\ (~native.alive \/ WarmOwnerEligible)
BeginOfficialStart ==
  /\ prod.startPhase = "gate" /\ OfficialStartAllowed
  /\ prod' = [prod EXCEPT !.startPhase = "activate", !.installed = TRUE,
               !.warmAtGate = WarmOwnerEligible]
  /\ UNCHANGED <<data, out, native, trace, caller>>
RefuseOfficialStart ==
  /\ AccountAvailable /\ prod.startPhase = "gate" /\ ~OfficialStartAllowed
  /\ prod' = [prod EXCEPT !.startPhase = "refused", !.pc = "done"]
  /\ UNCHANGED <<data, out, native, trace, caller>>

\* No source is created for untracked initialization until the original run exists.
AdoptWarmSource ==
  /\ AccountAvailable /\ prod.installed /\ prod.startPhase = "activate"
  /\ native.alive /\ ~native.boxClosed /\ ~native.source
  /\ ~native.ownerFailed /\ ~out.failed /\ ~out.sealed
  /\ native.interval < MaxIntervals
  /\ native' = [native EXCEPT !.interval = @ + 1,
                 !.opened = @ \cup {native.interval + 1}, !.source = TRUE,
                 !.attached = TRUE, !.sourcePhysical = native.physical,
                 !.adopted = TRUE, !.adoptedDuringIO = native.pc = "warmio"]
  /\ prod' = [prod EXCEPT !.activationReturned = TRUE]
  /\ UNCHANGED <<data, out, trace, caller>>

\* Real helper returns if the old thread is alive but its box already closed.
\* This is only reachable after an actual error/stop exit, never healthy warm I/O.
DeferOfficialActivation ==
  /\ AccountAvailable /\ prod.startPhase = "activate" /\ ~prod.activationReturned
  /\ (native.ownerFailed \/ (native.alive /\ native.boxClosed)
       \/ (~native.alive /\ native.initFailure))
  /\ prod' = [prod EXCEPT !.activationReturned = TRUE]
  /\ native' = [native EXCEPT !.refusedClosedAdoption =
                  @ \/ (native.alive /\ native.boxClosed)]
  /\ UNCHANGED <<data, out, trace, caller>>
CompleteOfficialStart ==
  /\ AccountAvailable /\ prod.startPhase = "activate" /\ prod.activationReturned
  /\ prod' = [prod EXCEPT !.startPhase = "ready"]
  /\ UNCHANGED <<data, out, native, trace, caller>>
OfficialStep == BeginOfficialStart \/ RefuseOfficialStart \/ AdoptWarmSource
                \/ DeferOfficialActivation \/ CompleteOfficialStart

RegisterSource ==
  /\ AccountAvailable /\ prod.installed /\ native.pc = "off" /\ ~native.alive
  /\ ~native.ownerFailed /\ ~out.failed /\ ~out.sealed
  /\ native.interval < MaxIntervals
  /\ (~native.stop \/ ~native.initFailure)
  /\ (Len(data.queue) > 0 \/ data.oldTasks > 0
       \/ (native.recovery # 0 /\ ~native.stop)
       \/ (native.warmPending /\ (~native.stop \/ native.interval = 0)))
  /\ ~(native.recovery # 0 /\ native.stop)
  /\ native' = [native EXCEPT !.pc = "starting", !.interval = @ + 1,
                 !.opened = @ \cup {native.interval + 1}, !.source = TRUE,
                 !.physical = @ + 1, !.startingLock = TRUE, !.boxClosed = FALSE, !.attached = TRUE,
                 !.sourcePhysical = native.physical + 1,
                 !.extracted = 0, !.extractedPhysical = 0,
                 !.restartSeen = @ \/ native.interval > 0]
  /\ UNCHANGED <<prod, data, out, trace, caller>>

FailSourceRegistration ==
  /\ AccountAvailable /\ prod.installed /\ prod.pc = "settle"
  /\ native.pc = "off" /\ ~native.alive /\ ~native.ownerFailed /\ ~native.initFailure
  /\ (out.failed \/ out.sealed) /\ prod.current \in out.accepted
  /\ native' = [native EXCEPT !.ownerFailed = TRUE, !.ownerFailureEver = TRUE]
  /\ out' = [out EXCEPT !.failed = TRUE]
  /\ UNCHANGED <<prod, data, trace, caller>>

StartNative ==
  /\ native.pc = "starting" /\ ~StartFails
  /\ native' = [native EXCEPT !.pc = "idle", !.alive = TRUE, !.startingLock = FALSE]
  /\ prod' = [prod EXCEPT !.activationReturned =
               @ \/ prod.startPhase = "activate"]
  /\ UNCHANGED <<data, out, trace, caller>>

WarmInitializationBegin ==
  /\ native.pc = "idle" /\ Len(data.queue) = 0 /\ data.oldTasks = 0 /\ native.recovery = 0
  /\ native.warmPending
  /\ native' = [native EXCEPT !.pc = "warmio"]
  /\ UNCHANGED <<prod, data, out, trace, caller>>
WarmInitializationSuccess ==
  /\ native.pc = "warmio" /\ (~WarmInitFails \/ native.warmTried)
  /\ native' = [native EXCEPT !.pc = "idle", !.warmPending = FALSE]
  /\ UNCHANGED <<prod, data, out, trace, caller>>
WarmInitializationError ==
  /\ native.pc = "warmio" /\ WarmInitFails /\ ~native.warmTried
  /\ native' = [native EXCEPT !.pc = "retention", !.warmTried = TRUE,
                 !.warmPending = ~native.stop, !.exitAfter = TRUE,
                 !.initFailure = TRUE, !.initFailureEver = TRUE]
  /\ UNCHANGED <<prod, data, out, trace, caller>>

FailThreadStart ==
  /\ native.pc = "starting" /\ StartFails
  /\ native' = [native EXCEPT !.pc = "failed", !.source = FALSE,
                 !.boxClosed = TRUE, !.attached = FALSE, !.startingLock = FALSE,
                 !.closed = @ \cup {native.interval}, !.closeCount[native.interval] = @ + 1,
                 !.ownerFailed = TRUE, !.ownerFailureEver = TRUE]
  /\ out' = [out EXCEPT !.failed = TRUE]
  /\ prod' = [prod EXCEPT !.activationReturned =
               @ \/ prod.startPhase = "activate"]
  /\ UNCHANGED <<data, trace, caller>>

AttemptEvent(i, isRecovery) ==
  [id |-> i, isRecovery |-> isRecovery, priorRecovery |-> native.recovery,
   priorResult |-> out.held # NoResult, stopped |-> native.stop]
TakeQueued ==
  /\ native.pc = "idle" /\ native.recovery = 0 /\ data.oldTasks = 0 /\ Len(data.queue) > 0
  /\ LET i == Head(data.queue) IN
       /\ native' = [native EXCEPT !.pc = "attempt", !.current = i,
                      !.observed = {}, !.fate = "none", !.exitAfter = FALSE, !.fatal = FALSE]
       /\ data' = [data EXCEPT !.dequeueOrder = Append(@, i),
                    !.attemptEvents = Append(@, AttemptEvent(i, FALSE)),
                    !.queue = Tail(@), !.body[i] = "worker",
                    !.attempts[i] = @ + 1, !.decoded = TRUE]
  /\ UNCHANGED <<prod, out, trace, caller>>

ConsumeOpaquePrefix ==
  /\ native.pc = "idle" /\ data.oldTasks > 0 /\ ~out.failed
  /\ data' = [data EXCEPT !.oldTasks = @ - 1, !.oldWritten = @ + 1]
  /\ UNCHANGED <<prod, out, native, trace, caller>>

TakeRecovery ==
  /\ native.pc = "retrywait" /\ native.recovery # 0 /\ ~native.stop
  /\ LET i == native.recovery IN
       /\ native' = [native EXCEPT !.pc = "attempt", !.current = i,
                      !.observed = {}, !.fate = "none", !.exitAfter = FALSE, !.fatal = FALSE]
       /\ data' = [data EXCEPT !.attemptEvents = Append(@, AttemptEvent(i, TRUE)),
                    !.body[i] = "worker",
                    !.attempts[i] = @ + 1, !.decoded = TRUE]
  /\ UNCHANGED <<prod, out, trace, caller>>

TakeRestartedRecovery ==
  /\ native.pc = "idle" /\ native.recovery # 0 /\ ~native.stop
  /\ native' = [native EXCEPT !.pc = "retrywait"]
  /\ UNCHANGED <<prod, data, out, trace, caller>>

BeginOutputAttempt ==
  /\ native.pc = "attempt" /\ ~out.failed /\ ~out.sealed
  /\ native' = [native EXCEPT !.pc = "init"]
  /\ data' = [data EXCEPT !.attemptAfterBarrier = @ \/ out.failed \/ out.sealed \/ native.ownerFailed]
  /\ UNCHANGED <<prod, out, trace, caller>>

RejectFailedAttempt ==
  /\ native.pc = "attempt" /\ (out.failed \/ out.sealed)
  /\ LET i == native.current IN
       /\ native' = [native EXCEPT !.pc = "retention", !.recovery = i,
                      !.ownerFailed = TRUE, !.ownerFailureEver = TRUE]
       /\ data' = [data EXCEPT !.body[i] = "manual", !.decoded = FALSE]
       /\ out' = [out EXCEPT !.failed = TRUE]
  /\ UNCHANGED <<prod, trace, caller>>

ShouldFatal ==
  /\ native.current \in FatalAt /\ native.current \notin data.fatalTried
  /\ ((FatalStage = "before-data" /\ native.pc = "init")
       \/ (FatalStage = "after-jpeg" /\ native.pc = "fact")
       \/ (FatalStage = "finish" /\ native.pc = "finish")
       \/ (FatalStage = "cleanup" /\ native.pc = "account")
       \/ (FatalStage = "metadata" /\ native.pc = "metadata"))

InitData ==
  /\ native.pc = "init" /\ ~ShouldFatal
  /\ ~(native.current \in InitFailAt /\ native.current \notin data.initTried)
  /\ native' = [native EXCEPT !.pc = "jpeg"]
  /\ UNCHANGED <<prod, data, out, trace, caller>>

InitError ==
  /\ native.pc = "init" /\ ~ShouldFatal
  /\ native.current \in InitFailAt /\ native.current \notin data.initTried
  /\ LET i == native.current
         retry == ~native.stop
         target == IF retry THEN "RECOVERY_PENDING" ELSE "FAILED"
     IN /\ native' = [native EXCEPT !.pc = "finish",
                      !.fate = IF retry THEN "retry" ELSE "terminal",
                      !.exitAfter = retry, !.initFailure = TRUE, !.initFailureEver = TRUE]
        /\ data' = [data EXCEPT !.initTried = @ \cup {i}]
        /\ out' = FailureOut(i, target)
  /\ UNCHANGED <<prod, trace, caller>>

WriteJpeg ==
  /\ native.pc = "jpeg" /\ ~ShouldFatal
  /\ ~(native.current \in UncertainAt /\ data.attempts[native.current] = 2)
  /\ LET i == native.current IN
       /\ native' = [native EXCEPT !.pc = "fact", !.observed = @ \cup {"jpeg"}]
       /\ data' = [data EXCEPT !.writes[i]["jpeg"] = IF @ = 0 THEN 1 ELSE @,
                    !.confirmed[i]["jpeg"] = TRUE]
       /\ out' = ReportedOut(i, Targets(i, "jpeg", DP), Prints(i, "jpeg", "good"))
  /\ UNCHANGED <<prod, trace, caller>>

RetryBecomesUncertain ==
  /\ native.pc = "jpeg" /\ ~ShouldFatal
  /\ native.current \in UncertainAt /\ data.attempts[native.current] = 2
  /\ LET i == native.current IN
       /\ native' = [native EXCEPT !.pc = "finish", !.fate = "terminal"]
       /\ data' = [data EXCEPT !.confirmed[i] = [s \in Sinks |-> FALSE]]
       /\ out' = FailureOut(i, "UNCERTAIN")
  /\ UNCHANGED <<prod, trace, caller>>

WriteFact ==
  /\ native.pc = "fact" /\ ~ShouldFatal
  /\ ~(native.current \in FactRetryAt /\ native.current \notin data.retryTried)
  /\ LET i == native.current IN
       /\ native' = [native EXCEPT !.pc = "finish", !.fate = "success",
                      !.observed = @ \cup {"fact"}]
       /\ data' = [data EXCEPT !.writes[i]["fact"] = IF @ = 0 THEN 1 ELSE @,
                    !.confirmed[i]["fact"] = TRUE]
       /\ out' = ReportedOut(i, Targets(i, "fact", DP), Prints(i, "fact", "good"))
  /\ UNCHANGED <<prod, trace, caller>>

FactError ==
  /\ native.pc = "fact" /\ ~ShouldFatal
  /\ native.current \in FactRetryAt /\ native.current \notin data.retryTried
  /\ LET i == native.current
         retry == ~native.stop
         target == IF retry THEN "RECOVERY_PENDING" ELSE "UNCERTAIN"
     IN /\ native' = [native EXCEPT !.pc = "finish", !.fate = IF retry THEN "retry" ELSE "terminal"]
        /\ data' = [data EXCEPT !.retryTried = @ \cup {i}, !.confirmed[i]["fact"] = FALSE]
        /\ out' = FailureOut(i, target)
  /\ UNCHANGED <<prod, trace, caller>>

FatalDataPhase ==
  /\ ShouldFatal /\ native.pc \in {"init", "fact"}
  /\ LET i == native.current
         target == IF native.pc = "init" THEN "FAILED" ELSE "UNCERTAIN"
     IN /\ native' = [native EXCEPT !.pc = "finish", !.fate = "terminal", !.fatal = TRUE]
        /\ data' = [data EXCEPT !.fatalTried = @ \cup {i},
                     !.confirmed[i] = [s \in Sinks |->
                         IF s \in native.observed THEN data.confirmed[i][s] ELSE FALSE]]
        /\ out' = FailureOut(i, target)
  /\ UNCHANGED <<prod, trace, caller>>

ResultFor(i) ==
  [key |-> <<i, data.attempts[i]>>, id |-> i, generation |-> data.target[i],
   sourceHash |-> data.payloadHash[i], scope |-> 1,
   states |-> out.state[i], versions |-> out.version[i]]

FinishAttemptRecord ==
  /\ native.pc = "finish" /\ ~ShouldFatal /\ out.held = NoResult
  /\ LET i == native.current
         key == <<i, data.attempts[i]>>
     IN /\ native' = [native EXCEPT !.pc = "account"]
        /\ data' = [data EXCEPT !.resultCreated = @ \cup {key}]
        /\ out' = [out EXCEPT !.held = ResultFor(i)]
  /\ UNCHANGED <<prod, trace, caller>>

FinalizeDataAccounting ==
  /\ native.pc = "account" /\ ~ShouldFatal /\ out.held # NoResult
  /\ LET i == native.current
         retry == native.fate = "retry"
     IN /\ native' = [native EXCEPT !.pc = IF native.fatal THEN "fail-latch" ELSE "metadata",
                      !.recovery = IF retry THEN i ELSE 0]
        /\ data' = [data EXCEPT !.decoded = FALSE,
                     !.body[i] = IF retry THEN "recovery" ELSE "released",
                     !.lease = IF retry THEN @ ELSE @ \ {i},
                     !.completed = IF retry THEN @ ELSE @ \cup {i},
                     !.unfinished = IF retry THEN @ ELSE @ - 1,
                     !.written = @ + IF native.fate = "success" THEN 1 ELSE 0,
                     !.failed = @ + IF native.fate = "terminal" THEN 1 ELSE 0]
  /\ UNCHANGED <<prod, out, trace, caller>>

FatalFinish ==
  /\ ShouldFatal /\ native.pc = "finish"
  /\ LET i == native.current IN
       /\ native' = [native EXCEPT !.pc = "fail-latch", !.recovery = i]
       /\ data' = [data EXCEPT !.body[i] = "manual", !.decoded = FALSE,
                    !.fatalTried = @ \cup {i}]
  /\ UNCHANGED <<prod, out, trace, caller>>

FatalMetadata ==
  /\ ShouldFatal /\ native.pc = "metadata" /\ out.held # NoResult
  /\ native' = [native EXCEPT !.pc = "fail-latch"]
  /\ data' = [data EXCEPT !.fatalTried = @ \cup {native.current}]
  /\ UNCHANGED <<prod, out, trace, caller>>

FatalCleanup ==
  /\ ShouldFatal /\ native.pc = "account" /\ out.held # NoResult
  /\ LET i == native.current IN
       /\ native' = [native EXCEPT !.pc = "fail-latch", !.recovery = i]
       /\ data' = [data EXCEPT !.body[i] = "manual", !.decoded = FALSE,
                    !.fatalTried = @ \cup {i}]
  /\ UNCHANGED <<prod, out, trace, caller>>

LatchNativeFailure ==
  /\ native.pc = "fail-latch"
  /\ native' = [native EXCEPT !.pc = "retention", !.ownerFailed = TRUE, !.ownerFailureEver = TRUE]
  /\ out' = [out EXCEPT !.failed = TRUE]
  /\ UNCHANGED <<prod, data, trace, caller>>

TransferMetadata ==
  /\ native.pc = "metadata" /\ ~ShouldFatal /\ out.held # NoResult /\ CanTransfer
  /\ LET r == out.held
         token == AppendToken
         receipt == [r EXCEPT !.key = r.key] \* frozen original record, plus own segment
         queued == [key |-> receipt.key, id |-> receipt.id, generation |-> receipt.generation,
                    sourceHash |-> receipt.sourceHash, scope |-> receipt.scope,
                    states |-> receipt.states, versions |-> receipt.versions, segment |-> token]
     IN /\ out' = [out EXCEPT !.held = NoResult, !.acks = Append(@, queued),
                    !.reported = @ \cup {r.id},
                    !.reportedCount = @ + IF r.id \in out.reported THEN 0 ELSE 2,
                    !.sameSegmentSeen = @ \/ (\E k \in DOMAIN out.acks : out.acks[k].segment = token)]
        /\ trace' = [trace EXCEPT !.segments = AppendedSegments,
                      !.head = IF Len(trace.segments) = 0 THEN trace.next ELSE @,
                      !.next = IF UseTail THEN @ ELSE @ + 1]
        /\ native' = [native EXCEPT !.pc = IF native.exitAfter THEN "retention"
                                ELSE IF native.fate = "retry" THEN "retrywait" ELSE "idle",
                       !.current = IF native.fate = "retry" THEN @ ELSE 0]
  /\ UNCHANGED <<prod, data, caller>>

MetadataRefused ==
  /\ native.pc = "metadata" /\ ~ShouldFatal /\ out.held # NoResult /\ ~CanTransfer
  /\ native' = [native EXCEPT !.pc = "metadatawait"]
  /\ out' = [out EXCEPT !.refusalSeen = TRUE]
  /\ UNCHANGED <<prod, data, trace, caller>>

MetadataRetryWake ==
  /\ native.pc = "metadatawait"
  /\ native' = [native EXCEPT !.pc = "metadata"]
  /\ UNCHANGED <<prod, data, out, trace, caller>>

IdleSleep ==
  /\ native.pc = "idle" /\ ~native.stop /\ native.recovery = 0 /\ Len(data.queue) = 0
  /\ ~native.warmPending /\ data.oldTasks = 0
  /\ native' = [native EXCEPT !.pc = "idlewait"]
  /\ UNCHANGED <<prod, data, out, trace, caller>>
WakeNative ==
  /\ native.pc = "idlewait"
  /\ (native.stop \/ native.recovery # 0 \/ Len(data.queue) > 0 \/ data.oldTasks > 0)
  /\ native' = [native EXCEPT !.pc = "idle"]
  /\ UNCHANGED <<prod, data, out, trace, caller>>
SpuriousNativeWake ==
  /\ native.pc = "idlewait"
  /\ native' = [native EXCEPT !.pc = "idle"]
  /\ UNCHANGED <<prod, data, out, trace, caller>>

StopIdleNative ==
  /\ native.stop
  /\ (native.pc = "retrywait"
       \/ (native.pc = "idle" /\ native.recovery # 0)
       \/ (native.pc = "idle" /\ Len(data.queue) = 0 /\ data.oldTasks = 0 /\ ~native.warmPending)
       \/ (native.pc = "off" /\ (native.recovery # 0 \/ native.initFailure \/ native.ownerFailed
             \/ (Len(data.queue) = 0 /\ data.oldTasks = 0 /\ ~native.warmPending))))
  /\ native' = [native EXCEPT !.pc = IF native.alive THEN "retention" ELSE "dead"]
  /\ UNCHANGED <<prod, data, out, trace, caller>>

CompleteRetention ==
  /\ native.pc = "retention"
  /\ native' = [native EXCEPT !.pc = "extract",
                 !.ownerFailed = @ \/ RetentionFails,
                 !.ownerFailureEver = @ \/ RetentionFails,
                 !.retentionHeld = @ \/ RetentionFails,
                 !.initExitSeen = @ \/ native.exitAfter]
  /\ UNCHANGED <<prod, data, out, trace, caller>>

\* Account-lock atomic closed marker and extraction from THIS physical box.
ExtractNativeSource ==
  /\ native.pc = "extract" /\ native.alive /\ ~native.boxClosed
  /\ native' = [native EXCEPT !.pc = "sourceclose", !.boxClosed = TRUE,
                 !.extracted = IF native.attached THEN native.interval ELSE 0,
                 !.extractedPhysical = native.physical, !.attached = FALSE]
  /\ UNCHANGED <<prod, data, out, trace, caller>>

\* Unlocked exact original source.close; no later global recorder lookup.
CloseExtractedSource ==
  /\ native.pc = "sourceclose"
  /\ native' = [native EXCEPT !.pc = "physicalreturn", !.source = FALSE,
                 !.closed = IF native.extracted > 0 THEN @ \cup {native.extracted} ELSE @,
                 !.closeCount = [k \in 1..MaxIntervals |-> native.closeCount[k]
                                  + IF k = native.extracted THEN 1 ELSE 0],
                 !.noSourceCloseSeen = @ \/ native.extracted = 0,
                 !.extracted = 0, !.extractedPhysical = 0]
  /\ UNCHANGED <<prod, data, out, trace, caller>>

FinishPhysicalExit ==
  /\ native.pc = "physicalreturn" /\ ~native.source
  /\ native' = [native EXCEPT !.alive = FALSE,
                 !.pc = IF native.ownerFailed THEN "failed" ELSE IF native.stop THEN "dead" ELSE "off"]
  /\ UNCHANGED <<prod, data, out, trace, caller>>

NativeStep == RegisterSource \/ FailSourceRegistration \/ StartNative \/ WarmInitializationBegin \/ WarmInitializationSuccess
              \/ WarmInitializationError \/ FailThreadStart \/ ConsumeOpaquePrefix \/ TakeQueued
              \/ TakeRecovery \/ TakeRestartedRecovery \/ BeginOutputAttempt
              \/ RejectFailedAttempt \/ InitData \/ InitError
              \/ WriteJpeg \/ RetryBecomesUncertain \/ WriteFact \/ FactError
              \/ FatalDataPhase \/ FinishAttemptRecord \/ FinalizeDataAccounting
              \/ FatalFinish \/ FatalCleanup \/ FatalMetadata
              \/ LatchNativeFailure \/ TransferMetadata \/ MetadataRefused
              \/ MetadataRetryWake \/ IdleSleep \/ WakeNative \/ StopIdleNative
              \/ CompleteRetention \/ ExtractNativeSource \/ CloseExtractedSource \/ FinishPhysicalExit

BeginTraceWrite ==
  /\ trace.pc = "idle" /\ Len(trace.segments) > 0 /\ ~trace.terminal
  /\ trace' = [trace EXCEPT !.pc = "writing", !.sealed = @ \cup {trace.head}]
  /\ UNCHANGED <<prod, data, out, native, caller>>
TraceMustFail == TraceFailureMode \in {"permanent", "fatal"}
                 \/ (TraceFailureMode = "once" /\ ~trace.errorEver)
TraceWriteError ==
  /\ trace.pc = "writing" /\ TraceMustFail
  /\ trace' = [trace EXCEPT !.pc = IF TraceFailureMode = "fatal" THEN "failed" ELSE "backoff",
                !.historicalFailure = TRUE, !.errorEver = TRUE]
  /\ out' = [out EXCEPT !.failed = @ \/ TraceFailureMode = "fatal"]
  /\ UNCHANGED <<prod, data, native, caller>>
TraceRetryWake ==
  /\ trace.pc = "backoff"
  /\ trace' = [trace EXCEPT !.pc = "idle"]
  /\ UNCHANGED <<prod, data, out, native, caller>>
CompleteTraceWrite ==
  /\ trace.pc = "writing" /\ ~TraceMustFail
  /\ trace' = [trace EXCEPT !.pc = "idle", !.durable = trace.head,
                !.segments = Tail(@), !.sealed = @ \ {trace.head},
                !.head = IF Len(trace.segments) = 1 THEN trace.next ELSE @ + 1]
  /\ UNCHANGED <<prod, data, out, native, caller>>

Ackable == {k \in DOMAIN out.acks : out.acks[k].segment <= trace.durable}
AckCount == Cardinality(Ackable)
OpaqueAckReady == out.oldAcks > 0 /\ trace.durable >= PrefillSegments
AckWorkReady == AckCount > 0 \/ OpaqueAckReady
Matching(i, s) == {k \in Ackable :
                   out.acks[k].id = i /\ out.acks[k].versions[s] = out.version[i][s]
                   /\ out.acks[k].states[s] = DP}
CommitPairs == {pair \in Pairs : pair[1] \in out.accepted
                  /\ out.state[pair[1]][pair[2]] = DP
                  /\ Matching(pair[1], pair[2]) # {}}
CommittedAt(i, s) == out.acks[CHOOSE k \in Matching(i, s) : TRUE].segment
CommittedRevision(i, s) == out.acks[CHOOSE k \in Matching(i, s) : TRUE].versions[s]
AckOwnCommitted ==
  /\ AckCount > 0
  /\ out' = [out EXCEPT
       !.acks = SubSeq(@, AckCount + 1, Len(@)),
       !.acked = @ \cup {out.acks[k].key : k \in Ackable},
       !.state = [i \in Ids |-> [s \in Sinks |->
           IF <<i, s>> \in CommitPairs THEN "COMMITTED" ELSE out.state[i][s]]],
       !.counts = [s \in Sinks |-> [st \in States |->
           out.counts[s][st]
            - (IF st = DP THEN Cardinality({i \in out.accepted : <<i, s>> \in CommitPairs}) ELSE 0)
            + (IF st = "COMMITTED" THEN Cardinality({i \in out.accepted : <<i, s>> \in CommitPairs}) ELSE 0)]],
       !.proofVersion = [i \in Ids |-> [s \in Sinks |->
           IF <<i, s>> \in CommitPairs THEN CommittedRevision(i, s) ELSE out.proofVersion[i][s]]],
       !.proofToken = [i \in Ids |-> [s \in Sinks |->
           IF <<i, s>> \in CommitPairs THEN CommittedAt(i, s) ELSE out.proofToken[i][s]]],
       !.staleAckSeen = @ \/ (\E k \in Ackable : \E s \in Sinks :
           out.acks[k].versions[s] # out.version[out.acks[k].id][s]
           /\ out.state[out.acks[k].id][s] = "UNCERTAIN")]
  /\ UNCHANGED <<prod, data, native, trace, caller>>

AckOpaquePrefix ==
  /\ OpaqueAckReady
  /\ out' = [out EXCEPT !.oldAcks = 0]
  /\ UNCHANGED <<prod, data, native, trace, caller>>

AppendStopMarker ==
  /\ trace.pc = "idle" /\ CanRecordTerminal /\ trace.stopToken = 0
  /\ trace' = [trace EXCEPT !.stopToken = AppendToken,
                !.segments = AppendedSegments,
                !.head = IF Len(trace.segments) = 0 THEN trace.next ELSE @,
                !.next = IF UseTail THEN @ ELSE @ + 1]
  /\ UNCHANGED <<prod, data, out, native, caller>>

AppendSummaryMarker ==
  /\ trace.pc = "idle" /\ TerminalSourcesSettled /\ CanAppendTrace
  /\ trace.stopToken > 0 /\ trace.summaryToken = 0
  /\ trace' = [trace EXCEPT !.summaryToken = AppendToken,
                !.segments = AppendedSegments,
                !.head = IF Len(trace.segments) = 0 THEN trace.next ELSE @,
                !.next = IF UseTail THEN @ ELSE @ + 1,
                !.outputsComplete = AllCommitted /\ out.reportedCount = 2 * ActiveCount /\ ~out.failed]
  /\ UNCHANGED <<prod, data, out, native, caller>>

CommitTerminal ==
  /\ trace.pc = "idle" /\ ~trace.terminal
  /\ trace.summaryToken > 0 /\ trace.durable >= trace.summaryToken
  /\ trace' = [trace EXCEPT !.terminal = TRUE]
  /\ out' = [out EXCEPT !.sealed = TRUE]
  /\ UNCHANGED <<prod, data, native, caller>>

TraceSleep ==
  /\ trace.pc = "idle" /\ Len(trace.segments) = 0 /\ ~TerminalSourcesSettled /\ ~trace.terminal
  /\ ~AckWorkReady
  /\ trace' = [trace EXCEPT !.pc = "wait"]
  /\ UNCHANGED <<prod, data, out, native, caller>>
TraceWake ==
  /\ trace.pc = "wait" /\ (Len(trace.segments) > 0 \/ TerminalSourcesSettled \/ AckWorkReady)
  /\ trace' = [trace EXCEPT !.pc = "idle"]
  /\ UNCHANGED <<prod, data, out, native, caller>>
SpuriousTraceWake ==
  /\ trace.pc = "wait"
  /\ trace' = [trace EXCEPT !.pc = "idle"]
  /\ UNCHANGED <<prod, data, out, native, caller>>

TraceStep == BeginTraceWrite \/ TraceWriteError \/ TraceRetryWake
             \/ CompleteTraceWrite \/ AckOwnCommitted \/ AckOpaquePrefix
             \/ AppendStopMarker \/ AppendSummaryMarker \/ CommitTerminal
             \/ TraceSleep \/ TraceWake

CallClose ==
  /\ caller.pc = "idle" /\ prod.startPhase = "ready"
  /\ caller' = [caller EXCEPT !.pc = "waiting", !.phase = "producer",
                 !.calls = @ + 1, !.request = TRUE]
  /\ UNCHANGED <<prod, data, out, native, trace>>
CallCloseAgain ==
  /\ caller.pc = "returned" /\ caller.calls < 2 /\ ~trace.terminal
  /\ caller' = [caller EXCEPT !.pc = "waiting", !.phase = "producer",
                 !.calls = @ + 1, !.deadline = FALSE,
                 !.returned = FALSE, !.clean = FALSE, !.timeout = FALSE]
  /\ UNCHANGED <<prod, data, out, native, trace>>
RequestNativeStop ==
  /\ AccountAvailable /\ caller.pc = "waiting" /\ caller.phase = "producer" /\ prod.pc = "done"
  /\ native' = [native EXCEPT !.stop = TRUE]
  /\ caller' = [caller EXCEPT !.phase = "native", !.deadline = FALSE]
  /\ UNCHANGED <<prod, data, out, trace>>
ProducerWaitTimeout ==
  /\ caller.pc = "waiting" /\ caller.phase = "producer" /\ caller.deadline
  /\ prod.pc # "done"
  /\ caller' = [caller EXCEPT !.pc = "returned", !.returned = TRUE,
                 !.timeout = TRUE, !.timeoutEver = TRUE, !.clean = FALSE]
  /\ UNCHANGED <<prod, data, out, native, trace>>
BeginTraceClose ==
  /\ caller.pc = "waiting" /\ caller.phase = "native" /\ native.stop
  /\ (native.pc \in {"dead", "failed"}
       \/ (native.pc = "off" /\ (native.initFailure \/ native.ownerFailed))
       \/ (caller.deadline /\ native.alive))
  /\ caller' = [caller EXCEPT !.phase = "trace", !.freeze = TRUE, !.deadline = FALSE]
  /\ UNCHANGED <<prod, data, out, native, trace>>
DeadlineArrives ==
  /\ caller.pc = "waiting" /\ ~caller.deadline
  /\ caller' = [caller EXCEPT !.deadline = TRUE]
  /\ UNCHANGED <<prod, data, out, native, trace>>
ReturnClean ==
  /\ caller.pc = "waiting" /\ CompleteClose
  /\ caller.phase = "trace"
  /\ caller' = [caller EXCEPT !.pc = "returned", !.returned = TRUE, !.clean = TRUE]
  /\ UNCHANGED <<prod, data, out, native, trace>>
ReturnTimeout ==
  /\ caller.pc = "waiting" /\ caller.deadline
  /\ caller.phase = "trace"
  /\ caller' = [caller EXCEPT !.pc = "returned", !.returned = TRUE,
                 !.timeout = TRUE, !.timeoutEver = TRUE, !.clean = FALSE]
  /\ UNCHANGED <<prod, data, out, native, trace>>
AttemptReplacement ==
  /\ caller.returned /\ ~native.replacementStarted /\ CompleteClose
  /\ native' = [native EXCEPT !.replacementStarted = TRUE]
  /\ UNCHANGED <<prod, data, out, trace, caller>>

Idle == UNCHANGED vars
Next == ProducerStep \/ NativeStep \/ TraceStep \/ OfficialStep \/ ConfigPublication
        \/ CallClose \/ CallCloseAgain \/ RequestNativeStop \/ ProducerWaitTimeout
        \/ BeginTraceClose \/ DeadlineArrives
        \/ ReturnClean \/ ReturnTimeout \/ AttemptReplacement
        \/ SpuriousNativeWake \/ SpuriousTraceWake \/ Idle

Spec == Init /\ [][Next]_vars
        /\ WF_vars(ProducerStep) /\ WF_vars(NativeStep) /\ WF_vars(TraceStep)
        /\ WF_vars(OfficialStep)
        /\ WF_vars(RequestNativeStop)
        /\ WF_vars(BeginTraceClose) /\ WF_vars(DeadlineArrives)
        /\ WF_vars(ProducerWaitTimeout \/ ReturnClean \/ ReturnTimeout)

ResultType == [key : ResultKeys, id : Ids, generation : 1..2,
               sourceHash : Ids, scope : {1, 2}, states : [Sinks -> States],
               versions : [Sinks -> 0..2]]
AttemptEventType == [id : Ids, isRecovery : BOOLEAN, priorRecovery : 0..Items,
                     priorResult : BOOLEAN, stopped : BOOLEAN]
AckType == [key : ResultKeys, id : Ids, generation : 1..2,
            sourceHash : Ids, scope : {1, 2}, states : [Sinks -> States],
            versions : [Sinks -> 0..2], segment : Nat]

TypeOK ==
  /\ prod.pc \in {"acquire", "bind", "encode", "admit", "settle", "done"}
  /\ prod.startPhase \in {"gate", "activate", "ready", "refused"}
  /\ prod.installed \in BOOLEAN /\ prod.activationReturned \in BOOLEAN
  /\ prod.warmAtGate \in BOOLEAN /\ prod.kickWitness \in [Ids -> 0..3]
  /\ prod.produced \subseteq Ids /\ prod.current \in 0..Items
  /\ prod.config \in {1, 2} /\ prod.bound \in [Ids -> 0..2]
  /\ prod.disposition \in [Ids -> {"NONE", "ACCEPTED", "REJECTED", "EXCLUDED"}]
  /\ out.accepted \subseteq Ids /\ out.claimed \subseteq Ids
  /\ out.state \in [Ids -> [Sinks -> States]]
  /\ out.version \in [Ids -> [Sinks -> 0..2]]
  /\ out.counts \in [Sinks -> [States -> 0..(Items+2)]]
  /\ out.reported \subseteq Ids /\ out.reportedCount \in 0..(2*Items)
  /\ out.oldAcks \in 0..ReceiptCapacity
  /\ out.held \in {NoResult} \cup ResultType /\ out.acks \in Seq(AckType)
  /\ out.acked \subseteq ResultKeys /\ data.resultCreated \subseteq ResultKeys
  /\ data.queue \in Seq(Ids) /\ data.target \in [Ids -> 0..2]
  /\ data.payloadHash \in [Ids -> 0..Items]
  /\ data.attempts \in [Ids -> 0..2]
  /\ data.admissionOrder \in Seq(Ids) /\ Len(data.admissionOrder) <= Items
  /\ data.dequeueOrder \in Seq(Ids) /\ Len(data.dequeueOrder) <= Items
  /\ data.attemptEvents \in Seq(AttemptEventType) /\ Len(data.attemptEvents) <= 2*Items
  /\ data.admissionAfterBarrier \in BOOLEAN /\ data.attemptAfterBarrier \in BOOLEAN
  /\ data.body \in [Ids -> {"none", "producer", "queue", "worker", "recovery", "manual", "released"}]
  /\ data.writes \in [Ids -> [Sinks -> 0..2]]
  /\ data.confirmed \in [Ids -> [Sinks -> BOOLEAN]]
  /\ data.lease \subseteq Ids /\ data.completed \subseteq Ids
  /\ data.enqueued \in 0..Items /\ data.written \in 0..Items
  /\ data.failed \in 0..Items /\ data.unfinished \in 0..QueueCapacity
  /\ data.oldTasks \in 0..HeldTaskPrefix /\ data.oldWritten \in 0..HeldTaskPrefix
  /\ native.pc \in {"off", "starting", "idle", "idlewait", "attempt", "init", "jpeg", "fact",
                     "finish", "account", "metadata", "metadatawait", "retrywait", "fail-latch", "retention",
                     "warmio", "extract", "sourceclose", "physicalreturn", "dead", "failed"}
  /\ native.current \in 0..Items /\ native.recovery \in 0..Items
  /\ native.physical \in 0..(MaxIntervals+1) /\ native.alive \in BOOLEAN
  /\ native.startingLock \in BOOLEAN
  /\ native.boxClosed \in BOOLEAN /\ native.attached \in BOOLEAN
  /\ native.sourcePhysical \in 0..(MaxIntervals+1)
  /\ native.extracted \in 0..MaxIntervals /\ native.extractedPhysical \in 0..(MaxIntervals+1)
  /\ native.closeCount \in [1..MaxIntervals -> 0..2]
  /\ native.adopted \in BOOLEAN /\ native.adoptedDuringIO \in BOOLEAN
  /\ native.refusedClosedAdoption \in BOOLEAN /\ native.noSourceCloseSeen \in BOOLEAN
  /\ native.interval \in 0..MaxIntervals
  /\ native.opened \subseteq 1..MaxIntervals /\ native.closed \subseteq native.opened
  /\ trace.pc \in {"idle", "wait", "writing", "backoff", "failed"}
  /\ trace.segments \in Seq(1..RecordsPerSegment)
  /\ trace.head \in Nat /\ trace.next \in Nat /\ trace.durable \in Nat
  /\ trace.stopToken \in Nat /\ trace.summaryToken \in Nat
  /\ caller.pc \in {"idle", "waiting", "returned"}
  /\ caller.phase \in {"none", "producer", "native", "trace"} /\ caller.calls \in 0..2

OriginalBinding ==
  /\ \A i \in out.accepted : data.target[i] = prod.bound[i] /\ data.payloadHash[i] = i
  /\ \A k \in DOMAIN out.acks :
       LET r == out.acks[k] IN
         r.id \in out.accepted /\ r.generation = prod.bound[r.id]
          /\ r.sourceHash = r.id /\ r.scope = 1
  /\ (out.held # NoResult =>
       out.held.id \in out.accepted /\ out.held.generation = prod.bound[out.held.id]
        /\ out.held.sourceHash = out.held.id /\ out.held.scope = 1)

ObligationConservation ==
  /\ \A s \in Sinks : \A st \in States :
       out.counts[s][st] = Cardinality({i \in out.accepted : out.state[i][s] = st})
  /\ out.reportedCount = 2 * Cardinality(out.reported)
  /\ out.reported \subseteq out.accepted

NativeAccounting ==
  /\ data.enqueued = ActiveCount
  /\ data.enqueued = data.written + data.failed + data.unfinished
  /\ data.unfinished = Cardinality(PendingBodies)
  /\ data.completed = out.accepted \ PendingBodies
  /\ HeldTaskPrefix = data.oldTasks + data.oldWritten
  /\ data.enqueued + HeldTaskPrefix = data.written + data.oldWritten + data.failed
                                        + data.unfinished + data.oldTasks

BodyOwnership ==
  /\ Len(data.queue) = Cardinality(QueueSet)
  /\ QueueSet = {i \in out.accepted : data.body[i] = "queue"}
  /\ \A i \in out.accepted :
       (data.body[i] = "worker" => native.current = i /\ native.source)
  /\ \A i \in out.accepted :
       (data.body[i] \in {"recovery", "manual"} => native.recovery = i)
  /\ data.lease = PendingBodies
  /\ (data.decoded => native.current \in out.accepted /\ data.body[native.current] = "worker")

MetadataHasNoDecodedBody ==
  native.pc \in {"metadata", "metadatawait"} =>
    ~data.decoded /\ (out.held # NoResult =>
      data.body[out.held.id] \in {"released", "recovery"})

ResultOwnership ==
  /\ data.resultCreated = HeldKeys \cup AckKeys \cup out.acked
  /\ HeldKeys \cap AckKeys = {} /\ HeldKeys \cap out.acked = {} /\ AckKeys \cap out.acked = {}
  /\ Len(out.acks) = Cardinality(AckKeys)

FifoDeliveryOrder ==
  /\ SeqSet(data.admissionOrder) = out.accepted
  /\ Len(data.admissionOrder) = Cardinality(out.accepted)
  /\ Len(data.dequeueOrder) <= Len(data.admissionOrder)
  /\ \A k \in DOMAIN data.dequeueOrder : data.dequeueOrder[k] = data.admissionOrder[k]
  /\ SeqSet(data.dequeueOrder) = {i \in Ids : data.attempts[i] > 0}

RecoveryAndHandoverOrder ==
  \A k \in DOMAIN data.attemptEvents :
    LET e == data.attemptEvents[k] IN
      /\ ~e.priorResult
      /\ IF e.isRecovery
           THEN /\ e.priorRecovery = e.id
                /\ IF k > 1 THEN data.attemptEvents[k-1].id = e.id ELSE FALSE
           ELSE e.priorRecovery = 0

ErrorBoundaryOrder ==
  /\ ~data.admissionAfterBarrier /\ ~data.attemptAfterBarrier
  /\ \A k \in DOMAIN data.attemptEvents :
       data.attemptEvents[k].isRecovery => ~data.attemptEvents[k].stopped

CapacityBounds ==
  /\ data.unfinished + data.oldTasks <= QueueCapacity
  /\ Len(data.queue) + data.oldTasks <= QueueCapacity
  /\ Len(out.acks) + out.oldAcks <= ReceiptCapacity
  /\ Len(trace.segments) <= SegmentSlots

NoDoubleDataWrite == \A i \in Ids : \A s \in Sinks : data.writes[i][s] <= 1

OwnDurableAck ==
  \A i \in out.accepted : \A s \in Sinks :
    out.state[i][s] = "COMMITTED" =>
      data.confirmed[i][s] /\ out.proofToken[i][s] > 0 /\ out.proofToken[i][s] <= trace.durable

NoStaleCommit ==
  \A i \in out.accepted : \A s \in Sinks :
    out.state[i][s] = "COMMITTED" => out.proofVersion[i][s] = out.version[i][s]

SourceOwnership ==
  /\ native.opened = 1..native.interval /\ native.closed \subseteq native.opened
  /\ Cardinality(native.opened \ native.closed) = IF native.source THEN 1 ELSE 0
  /\ (native.source => native.interval \in native.opened \ native.closed)
  /\ (native.pc \in {"off", "dead", "failed"} => ~native.source)
  /\ \A k \in 1..MaxIntervals : native.closeCount[k] = IF k \in native.closed THEN 1 ELSE 0

IntervalBoxOwnership ==
  /\ (native.startingLock <=> native.pc = "starting")
  /\ (native.attached => native.source /\ ~native.boxClosed /\ native.extracted = 0
                          /\ native.sourcePhysical = native.physical /\ native.physical > 0)
  /\ (native.extracted > 0 => native.source /\ native.boxClosed /\ ~native.attached
             /\ native.extracted = native.interval
             /\ native.sourcePhysical = native.extractedPhysical
             /\ native.extractedPhysical = native.physical)
  /\ (native.source => native.attached \/ native.extracted > 0)
  /\ (native.pc = "starting" => ~native.alive /\ native.attached /\ ~native.boxClosed)
  /\ (native.pc \in {"off", "dead", "failed"} => ~native.alive /\ ~native.attached)
  /\ (native.pc \in {"sourceclose", "physicalreturn"} => native.boxClosed /\ native.alive)
  /\ (native.adoptedDuringIO => native.adopted /\ prod.warmAtGate)

PreparationSettledAfterKick ==
  \A i \in prod.produced : prod.disposition[i] = "ACCEPTED" => prod.kickWitness[i] > 0

TerminalSourceSettled ==
  trace.terminal => prod.pc = "done" /\ AllDispositions /\ ~native.source
                    /\ Len(out.acks) = 0 /\ out.oldAcks = 0
                    /\ trace.summaryToken > 0 /\ trace.summaryToken <= trace.durable

NoFalseClean ==
  caller.clean => AllCommitted /\ out.reportedCount = 2 * ActiveCount
                   /\ NoRejectedOriginals /\ data.unfinished = 0 /\ data.oldTasks = 0
                   /\ data.lease = {} /\ ~data.decoded
                   /\ out.held = NoResult /\ Len(out.acks) = 0 /\ out.oldAcks = 0
                   /\ ~native.source /\ ~native.retentionHeld
                   /\ ~out.failed /\ ~trace.historicalFailure /\ ~native.initFailure /\ ~native.ownerFailed

FailureHistory ==
  /\ (native.ownerFailureEver => native.ownerFailed)
  /\ (native.initFailureEver => native.initFailure)
  /\ (trace.errorEver => trace.historicalFailure)

ReplacementSafe ==
  native.replacementStarted => CompleteClose

CallerReturns == [](caller.pc = "waiting" ~> caller.returned)
DrainTerminates ==
  (TraceFailureMode \notin {"permanent", "fatal"} /\ ~PermanentRefusal)
    => [](caller.freeze ~> trace.terminal)
OpenRunEventuallyCommits ==
  (([]~caller.request) /\ TraceFailureMode \notin {"permanent", "fatal"}
   /\ ~PermanentRefusal /\ ~StartFails /\ FatalAt = {} /\ UncertainAt = {})
    => [](prod.startPhase = "ready" ~>
              (prod.pc = "done" /\ AllCommitted /\ out.reportedCount = 2 * ActiveCount))
NoInjectedDataFaults ==
  InitFailAt = {} /\ FactRetryAt = {} /\ UncertainAt = {} /\ FatalAt = {}
   /\ ~StartFails /\ ~WarmInitFails /\ ~RetentionFails /\ ~PermanentRefusal
   /\ TraceFailureMode = "none" /\ QueueRefuseAt = {}
CleanDataDrain == NoInjectedDataFaults =>
  [](native.stop ~> (data.unfinished = 0 /\ data.oldTasks = 0 /\ AllCommitted))

FullQueue == data.unfinished + data.oldTasks = QueueCapacity /\ QueueCapacity > 0
QueuedFull == Len(data.queue) + data.oldTasks = QueueCapacity /\ QueueCapacity > 0
MetadataHeldWithoutBody ==
  out.held # NoResult /\ native.pc \in {"metadata", "metadatawait"}
    /\ data.body[out.held.id] = "released" /\ ~data.decoded
PartialFactRecovery ==
  \E i \in out.accepted :
    out.state[i]["jpeg"] \in {DP, "COMMITTED"} /\ out.state[i]["fact"] = "RECOVERY_PENDING"
StaleSuccessAfterUncertainty == out.staleAckSeen
SameSegmentReceipts == out.sameSegmentSeen
RefusedMetadata == out.refusalSeen
OriginalBodyAcrossSourceRestart == native.restartSeen /\ native.recovery # 0
InitErrorSourceClosed == native.initExitSeen /\ ~native.source /\ native.recovery # 0
FailedThreadStartRetainsQueue == StartFails /\ native.ownerFailed /\ Len(data.queue) > 0
FatalResultRetained == native.ownerFailed /\ out.held # NoResult
LatePreparationAfterClose ==
  caller.request /\ prod.pc \in {"bind", "encode", "admit", "settle"}
SourceStillOpenAfterProducerStop == prod.pc = "done" /\ native.source
CallerTimedOutWithOwnedResult == caller.timeout /\ out.held # NoResult
OpaqueReceiptBoundary == out.oldAcks = ReceiptCapacity /\ out.oldAcks > 0
ShippedTaskBoundary == QueueCapacity = 128 /\ data.oldTasks > 0
                       /\ data.unfinished + data.oldTasks = 128
ManualBeforeOutputContext == native.ownerFailed /\ out.failed
  /\ \E i \in out.accepted : data.body[i] = "manual"
       /\ (\A s \in Sinks : out.version[i][s] = 0 /\ data.writes[i][s] = 0)
TwoGenerations == \E i, j \in out.accepted : prod.bound[i] # prod.bound[j]
UntrackedWarmIO == PreexistingWarm /\ native.alive /\ native.pc = "warmio"
                    /\ ~native.source /\ native.interval = 0 /\ ~prod.installed
AdoptionDuringWarmIO == native.adoptedDuringIO /\ native.physical = 1
                         /\ native.source /\ native.attached /\ native.pc = "warmio"
AdoptionAfterWarmIO == native.adopted /\ ~native.adoptedDuringIO
                        /\ native.physical = 1 /\ ~native.warmPending /\ native.source
OfficialReadyWhileWarmIO == native.adoptedDuringIO /\ native.pc = "warmio"
                             /\ prod.startPhase = "ready"
ClosedBoxDefersAdoption == native.refusedClosedAdoption /\ native.initFailure
                          /\ prod.warmAtGate /\ native.interval = 0
AdoptedSourceExtracted == native.adopted /\ native.extracted > 0
                           /\ native.pc = "sourceclose" /\ native.source /\ ~native.attached
UntrackedExitDoesNotClosePublisher == native.noSourceCloseSeen /\ native.interval = 0
                                     /\ native.opened = {} /\ native.closed = {}
FreshQueueBeforeThreadStart == native.pc = "starting" /\ ~native.alive
  /\ prod.pc = "settle" /\ Len(data.queue) > 0
  /\ prod.disposition[prod.current] = "NONE" /\ prod.kickWitness[prod.current] = 0
OfficialStartRefusedAfterInitError == prod.startPhase = "refused" /\ native.initFailure
QueuedSuccessors == Len(data.queue) >= 2
RecoveryAheadOfQueuedSuccessor == native.recovery > 0 /\ Len(data.queue) > 0
  /\ native.pc \in {"idle", "retrywait"}
StoppedOriginalRetry == native.recovery > 0 /\ native.pc = "retrywait" /\ native.stop
PublisherFailedBeforeAdmission == out.failed /\ prod.pc = "admit" /\ prod.current > 1
AcceptedPublisherFailedBeforeSource == prod.pc = "settle" /\ out.failed
  /\ native.pc = "off" /\ ~native.ownerFailed /\ native.interval = 0 /\ Len(data.queue) > 0
AcceptedSourceOpenRefusal == out.failed /\ native.ownerFailed /\ native.interval = 0
  /\ Len(data.queue) > 0 /\ data.unfinished > 0 /\ native.opened = {} /\ native.closed = {}
=============================================================================


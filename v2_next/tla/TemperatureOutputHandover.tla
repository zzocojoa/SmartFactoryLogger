---- MODULE TemperatureOutputHandover ----
(* Original temperature required-output/evidence handover, not a filesystem proof.
   Complete sources read: temperature_output_evidence.py:1-235 (capabilities,
   source counts, bounded FIFO); temperature_production_trace.py:96-328 (late
   Future resolution, freeze, one-head-segment flush, structural terminal record);
   spot_observation_queue.py:458-612,648-709,870-930,1204-1434 (accept before
   Future callback, real owner lifetime, data/recovery/publication handover);
   spot_observation_fact.py:395-436,663-721,742-943 (fixed row, original spool
   context, cursor after metadata ownership); temperature_production.py and
   persistence_trace.py complete (one-shot disposition and trace namespace).
   Driver wiring read: spot_api.py:3387-3458,5018-5164,5380-5440.
   Core SHA256 659ad49072092429b80f4bf2d43b64d5487afa14055c16bc7653c4b390a2e19d;
   queue a7097c1313ab150a164d1a8fda280604525489048c70fc7573212bc1a29e3ec1;
   writer 2598f081e9e2adf2353aa9004a6cdf033a24de35b5e6b9fb41cdb0de77ca3aa4;
   recorder c93bfa6b1a514a1df4a3dfb6ed467485d4c44cc3e48d82c3fcda6e2a2bc73d6e;
   driver ac462e42b8d500c0cf6571f7d289f3f1745f9db22c088a9ae7f2bae81cfc78fe.

   One atomic action per calling critical section; output RLock operations do
   not call back into queue locks. File work, callback, trace flush, ownership
   transfer/release and timed wake are separate phases. Fairness is weak on
   finite producer/admission/callback steps, each native owner and publisher
   phases. The existing bounded timer eventually wakes a waiting publisher;
   consumer close choices themselves have no fairness. Notifications set wake
   before wait; TurnStart clears it BEFORE work. No spurious-wake fairness.

   Component assumptions: production's original sequence/binding is truthful;
   valid closed data receipt means fixed original bytes/content/file identity;
   spool records/cursor are unique and retain their original verified binding;
   a retained trace token means its encoded record remains owned until this
   same writer publishes it. One flush publishes ONE oldest segment. Metadata
   control records/byte budget are abstracted as possible append refusal; the
   FIFO record upper bound is still checked. Inputs are finite; transient I/O
   eventually recovers. Permanent metadata refusal intentionally retains work
   while caller timeout returns incomplete, and is excluded from drain liveness.
   Sources can fail while idle/initializing with queued accepted work. In that
   case publisher release is explicitly incomplete; accepted queue ownership
   remains visible. A stopped source never implies successful data delivery.
   Private-field forgery, allocation/OOM while mutating a critical section,
   OS memory ordering, CSV/JSON/SHA correctness, actual file/cursor identity,
   process crash recovery, image output and full8.3 are NOT proved here.
   Python unbounded nonnegative counts use bounded Nat instances below.
   R5 ACK-history representation only; exact R1-R4 bytes/results are preserved.
   R4 was11/13 runs,19/19 reach,28/28 mutants; two900s cases NOT VERIFIED.
   Previous publish/ACK histories P/A become independent outstanding Q and
   sticky B. ReceiptExpectedAppend never reads the actual FIFO. The actual
   ordered ACK batch comes from e.fifo/Ackable, never Q. Total empty/overlong
   updates keep erroneous transitions with B=FALSE rather than adding guards.
   Prior-valid/first-safety-violation equivalence is the list representation
   result in Lean ReceiptHistoryProjection (generic list/Nat;9 theorems).
   No global post-fault prefix equivalence, Python proof, or liveness/bisimulation
   theorem is claimed. Other real state/guards/actors/fairness are unchanged;
   Publish still changes native pc/FIFO, ACK changes publisher pc/core receipts.
   The actual idle-error RED is reproduced in native integration tests. Queue
   _run:1215-1233 latches native_owner_failed/accepting in one lock, records its
   failure counter in the next lock (_record_failure:771-783), then closes its
   real source in finally. NativeDeath, CountNativeFailure and CloseNativeSource
   preserve those phases. Native seen/dead sets are per ORIGINAL owner, unlike
   aggregate data/init failure history. seenFailure/nativeSeen are independent
   proof ghosts, not permission flags; no extra payload or native per-ID map.
   Counter0 is allowed while pc=native-count; closed native failures must have
   their counter recorded. InitFailure is the distinct _run_owned:1283-1297
   initialization handler, before this owner's first Take; it does not set the
   native-death flag. NativeDeath before first Take denotes already-initialized
   idle probe failure, with readiness as an unobserved component step.
   Accept/Reject map to _complete_admission:519-614's FINAL sealed=False guard.
   A prepared admission can survive ordinary close/init failure only during
   drain; native death is refused even then (_admission_refusal_locked:447-459).
   NativeAdmissionSafe uses a ghost for acceptance after that failure latch,
   not after an exception has merely been raised before acquiring the lock.
   RestartAllowed checks every original native generation outside storage mode
   (_start_spot_poll_loop:5064-5068); other app/start gates remain assumptions.
   Stop and summary append/refusal and one-segment publication are separate
   phases. Structural completion may recover despite retained trace failure;
   normal-stop permission is dynamically derived from current source/history.
   An idle source may retire before producer freeze. During drain, an admitted
   later write first recovers its owner's older spool rows; the later payload
   stays leased in resume. <=5 rows fit the real recovery batch of20. Idle spool
   recovery stops at freeze; in-write recovery does not. All decoded byte/hash,
   identity checks and unique disk rows remain explicit component assumptions.
   No allocation failure/unwind under Python locks is proved by this model.
   R1-R4 budgets/results are unchanged. Explicit R5 budget: matrix5400s,
   perJava900s, workers4; mutations900s/perJava120s; final liveness retained.
   Old/new direct1/shared2 core-state comparison600s/perJava120s; bounded
   streaming observers. External temporal negatives120s each ignore deadlock
   reporting while keeping final LTL checking, separate from canonical mutants.
*)
EXTENDS Naturals, Integers, Sequences, FiniteSets, TLC

CONSTANTS Items, Sources, QueueCap, ReceiptCap, SegmentWidth, FailAt,
          FailSources, TraceFailure, TerminalFailure, PermanentRefusal

VARIABLES a, f, e, t, p, wake, refused, foreignTried, foreignAccepted, caller
vars == <<a,f,e,t,p,wake,refused,foreignTried,foreignAccepted,caller>>
Ids == 1..Items
Owners == 1..Sources
Caps == 1..(2*Items)
StopRecord == 2*Items+1
SummaryRecord == 2*Items+2
Records == 1..(2*Items+2)
States == {"PENDING","DATA","RECOVERY","UNCERTAIN","FAILED","COMMITTED"}
Owner(i) == 1 + ((i-1) % Sources)
Original(i) == 2*i-1
Recovery(i) == 2*i
Item(c) == (c+1) \div 2
IsRecovery(c) == c % 2 = 0
Binding(i) == [run |-> 1, owner |-> Owner(i), generation |-> Owner(i), path |-> Owner(i), key |-> i]
ForeignBindings(i) == {[Binding(i) EXCEPT !.run = 2],
                      [Binding(i) EXCEPT !.owner = Sources+1],
                      [Binding(i) EXCEPT !.generation = Sources+1],
                      [Binding(i) EXCEPT !.path = Sources+1],
                      [Binding(i) EXCEPT !.key = Items+1]}
OwnBinding(expected, actual) == expected = actual
SeqSet(seq) == {seq[n] : n \in 1..Len(seq)}
Accepted == {i \in Ids : a.status[i] = "accepted"}
Produced == 1..a.produced
Reserved == Cardinality({i \in Ids : f.memory[i] # "none"})
InFile == {f.item[s] : s \in {s \in Owners : f.item[s] # 0}}
          \cup {f.resume[s] : s \in {s \in Owners : f.resume[s] # 0}}
Token(c) == IF c \in Caps THEN e.token[c]
            ELSE IF c = StopRecord THEN p.stopToken ELSE p.summaryToken
TokensPending == {Token(c) : c \in SeqSet(t.pending)}
Ackable == {c \in SeqSet(e.fifo) : e.token[c] <= t.committed}
ReceiptExpectedAppend(Q,c) == Append(Q,c)
ReceiptPendingAfter(Q,J) ==
  IF Len(J) = 0 THEN Q
  ELSE IF Len(J) >= Len(Q) THEN <<>>
  ELSE SubSeq(Q,Len(J)+1,Len(Q))
ReceiptChecked(B,Q,J) ==
  IF Len(J) = 0 THEN B
  ELSE IF Len(J) > Len(Q) THEN FALSE
  ELSE B /\ J = SubSeq(Q,1,Len(J))
ReceiptActualAckBatch == SelectSeq(e.fifo,LAMBDA c : c \in Ackable)
DataAckable == {c \in Ackable : e.capState[c] = "DATA"}
AckCount(s) == Cardinality({c \in DataAckable : Owner(Item(c)) = s})
NewSegment == Len(t.pending) = 0 \/ t.tailUsed >= SegmentWidth \/ t.tailSealed
AppendToken == IF NewSegment THEN t.nextToken ELSE t.tailToken
CanAppend == ~PermanentRefusal /\ Len(e.fifo) < ReceiptCap
             /\ (~NewSegment \/ Cardinality(TokensPending) < 2)
CanControlAppend == ~NewSegment \/ Cardinality(TokensPending) < 2
SourcesSettled == f.registered \subseteq f.closed /\ Len(e.fifo) = 0
CallbacksSettled == a.resolved = Produced /\ \A i \in Produced : a.status[i] # "prepared"
Structural == e.expected = e.reported /\ e.expected = e.committed
              /\ e.expected = Cardinality(Accepted)
NormalAllowed == p.terminal /\ p.complete /\ ~t.history /\ ~f.failure
                 /\ f.nativeDead = {}
                 /\ {i \in Produced : a.status[i] = "rejected"} = {}
RestartAllowed(storageEnabled) == p.terminal /\ f.open = 0 /\ f.nativeDead = {}
                                 /\ (~storageEnabled \/ NormalAllowed)
OldSpool(s) == {i \in Accepted : Owner(i) = s /\ e.state[i] \in {"RECOVERY","UNCERTAIN"}
                  /\ Original(i) \in e.published /\ Recovery(i) \notin e.published
                  /\ i \notin f.cursor}
Closing == a.frozen /\ CallbacksSettled /\ SourcesSettled
AfterFlush == IF p.pc = "flush" THEN "terminal" ELSE "confirm"
CountsAfter(old, s, previous, target) ==
  [old EXCEPT ![s][previous] = @-1, ![s][target] = @+1]

Init ==
  /\ a = [produced |-> 0, frozen |-> FALSE,
            status |-> [i \in Ids |-> "new"], resolved |-> {}, claimed |-> {},
            afterNativeDeath |-> {}, nativeRejected |-> {}]
  /\ f = [pc |-> [s \in Owners |-> "idle"], item |-> [s \in Owners |-> 0],
            resume |-> [s \in Owners |-> 0], nested |-> FALSE, retiredEarly |-> FALSE,
            queue |-> {}, memory |-> [i \in Ids |-> "none"], registered |-> {}, closed |-> {},
            open |-> 0, writes |-> [i \in Ids |-> 0], cursor |-> {}, failure |-> FALSE,
            seenFailure |-> FALSE, used |-> {}, initFailed |-> {},
            nativeDead |-> {}, nativeSeen |-> {}, nativeCounted |-> {}]
  /\ e = [state |-> [i \in Ids |-> "NONE"], counts |-> [s \in Owners |-> [v \in States |-> 0]],
            expected |-> 0, reported |-> 0, committed |-> 0,
            capState |-> [c \in Caps |-> "UNUSED"], published |-> {}, acked |-> {},
            binding |-> [c \in Caps |-> Binding(Item(c))], token |-> [c \in Caps |-> 0], fifo |-> <<>>,
            expectedOrder |-> <<>>, ackPrefixOK |-> TRUE]
  /\ t = [pending |-> <<>>, nextToken |-> 1, tailToken |-> 0, tailUsed |-> 0,
            tailSealed |-> FALSE, committed |-> 0, foreign |-> 0,
            history |-> FALSE, seenFailure |-> FALSE, failUsed |-> FALSE, termFailUsed |-> FALSE, blocked |-> FALSE]
  /\ p = [pc |-> "wait", terminal |-> FALSE, complete |-> FALSE, summary |-> FALSE,
            stopToken |-> 0, summaryToken |-> 0, stopRefused |-> FALSE, summaryRefused |-> FALSE]
  /\ wake = FALSE /\ refused = FALSE /\ foreignTried = FALSE /\ foreignAccepted = FALSE
  /\ caller = "idle"

Produce ==
  /\ ~a.frozen /\ a.produced < Items /\ ~p.terminal
  /\ LET i == a.produced+1
         room == Reserved < QueueCap /\ Owner(i) \notin f.closed /\ Owner(i) \notin f.nativeDead IN
      /\ a' = [a EXCEPT !.produced = i, !.status[i] = IF room THEN "prepared" ELSE "rejected",
                        !.claimed = IF room THEN @ \cup {i} ELSE @,
                        !.resolved = IF room THEN @ ELSE @ \cup {i}]
      /\ f' = [f EXCEPT !.memory[i] = IF room THEN "producer" ELSE "none"]
  /\ wake' = TRUE
  /\ UNCHANGED <<e,t,p,refused,foreignTried,foreignAccepted,caller>>

Freeze ==
  /\ ~a.frozen /\ a.produced = Items
  /\ a' = [a EXCEPT !.frozen = TRUE] /\ wake' = TRUE
  /\ UNCHANGED <<f,e,t,p,refused,foreignTried,foreignAccepted,caller>>
ProducerStep == Produce \/ Freeze

Accept(i) ==
  /\ a.status[i] = "prepared" /\ ~p.terminal
  /\ Owner(i) \notin f.nativeDead
  /\ Owner(i) \notin f.closed \/ a.frozen
  /\ a' = [a EXCEPT !.status[i] = "accepted",
                    !.afterNativeDeath = IF Owner(i) \in f.nativeSeen THEN @ \cup {i} ELSE @]
  /\ f' = [f EXCEPT !.queue = @ \cup {i}, !.memory[i] = "queue",
                    !.registered = @ \cup {Owner(i)},
                    !.open = @ + IF Owner(i) \notin f.registered /\ Owner(i) \notin f.closed THEN 1 ELSE 0]
  /\ e' = [e EXCEPT !.state[i] = "PENDING", !.counts[Owner(i)]["PENDING"] = @+1,
                    !.expected = @+1, !.capState[Original(i)] = "PENDING"]
  /\ wake' = TRUE
  /\ UNCHANGED <<t,p,refused,foreignTried,foreignAccepted,caller>>

Reject(i) ==
  /\ a.status[i] = "prepared" /\ ~p.terminal
  /\ Owner(i) \in f.closed \/ Owner(i) \in f.nativeDead
  /\ a' = [a EXCEPT !.status[i] = "rejected",
                    !.nativeRejected = IF Owner(i) \in f.nativeSeen THEN @ \cup {i} ELSE @]
  /\ f' = [f EXCEPT !.memory[i] = "none"]
  /\ wake' = TRUE
  /\ UNCHANGED <<e,t,p,refused,foreignTried,foreignAccepted,caller>>
AdmissionStep == \E i \in Ids : Accept(i) \/ Reject(i)

Resolve(i) ==
  /\ i \in Produced /\ a.status[i] \in {"accepted","rejected"} /\ i \notin a.resolved
  /\ a' = [a EXCEPT !.resolved = @ \cup {i}]
  /\ wake' = TRUE
  /\ UNCHANGED <<f,e,t,p,refused,foreignTried,foreignAccepted,caller>>
CallbackStep == \E i \in Ids : Resolve(i)

Take(s) ==
  /\ f.pc[s] = "idle" /\ s \notin f.closed /\ ~p.terminal
  /\ \E i \in f.queue :
       /\ Owner(i) = s /\ ~\E j \in f.queue : Owner(j) = s /\ j < i
       /\ f' = [f EXCEPT !.queue = @ \ {i}, !.pc[s] = "data", !.item[s] = i,
                         !.used = @ \cup {s}, !.memory[i] = "file"]
  /\ UNCHANGED <<a,e,t,p,wake,refused,foreignTried,foreignAccepted,caller>>

Data(s) ==
  /\ f.pc[s] = "data"
  /\ LET i == f.item[s] IN
      \E result \in IF OldSpool(s) # {} THEN {"RECOVERY"}
                    ELSE IF i \in FailAt THEN {"RECOVERY","UNCERTAIN","FAILED"} ELSE {"DATA"} :
        /\ f' = [f EXCEPT !.pc[s] = "handover", !.failure = @ \/ result # "DATA",
                          !.seenFailure = @ \/ result # "DATA",
                          !.writes[i] = IF result = "DATA" THEN @+1 ELSE IF result = "UNCERTAIN" THEN 1 ELSE @]
        /\ e' = [e EXCEPT !.state[i] = result, !.counts = CountsAfter(@,s,"PENDING",result),
                          !.capState[Original(i)] = result]
  /\ UNCHANGED <<a,t,p,wake,refused,foreignTried,foreignAccepted,caller>>

Recover(s) ==
  /\ f.pc[s] = "idle" /\ s \notin f.closed /\ ~a.frozen /\ ~p.terminal
  /\ \E i \in OldSpool(s) :
       /\ f' = [f EXCEPT !.pc[s] = "recover", !.item[s] = i]
       /\ e' = [e EXCEPT !.capState[Recovery(i)] = e.state[i]]
  /\ UNCHANGED <<a,t,p,wake,refused,foreignTried,foreignAccepted,caller>>

RecoverBeforeData(s) ==
  /\ f.pc[s] = "data" /\ a.frozen /\ OldSpool(s) # {}
  /\ \E i \in OldSpool(s) :
       /\ i < f.item[s]
       /\ f' = [f EXCEPT !.resume[s] = f.item[s], !.item[s] = i,
                         !.pc[s] = "recover", !.nested = TRUE]
       /\ e' = [e EXCEPT !.capState[Recovery(i)] = e.state[i]]
  /\ UNCHANGED <<a,t,p,wake,refused,foreignTried,foreignAccepted,caller>>

RecoveredData(s) ==
  /\ f.pc[s] = "recover"
  /\ LET i == f.item[s] IN
       /\ f' = [f EXCEPT !.pc[s] = "recovery-handover", !.writes[i] = IF @ = 0 THEN 1 ELSE @]
       /\ e' = [e EXCEPT !.state[i] = "DATA", !.counts = CountsAfter(@,s,e.state[i],"DATA"),
                         !.capState[Recovery(i)] = "DATA"]
  /\ UNCHANGED <<a,t,p,wake,refused,foreignTried,foreignAccepted,caller>>

Refuse(s) ==
  /\ f.pc[s] \in {"handover","recovery-handover"} /\ ~refused
  /\ refused' = TRUE /\ wake' = TRUE
  /\ UNCHANGED <<a,f,e,t,p,foreignTried,foreignAccepted,caller>>

Publish(s) ==
  /\ f.pc[s] \in {"handover","recovery-handover"} /\ CanAppend /\ ~p.terminal
  /\ LET i == f.item[s]
         c == IF f.pc[s] = "recovery-handover" THEN Recovery(i) ELSE Original(i) IN
       /\ c \notin e.published
       /\ e' = [e EXCEPT !.published = @ \cup {c}, !.fifo = Append(@,c),
                         !.expectedOrder = ReceiptExpectedAppend(@,c),
                         !.token[c] = AppendToken, !.binding[c] = Binding(i),
                         !.reported = @ + IF IsRecovery(c) THEN 0 ELSE 1]
       /\ f' = [f EXCEPT !.pc[s] = "release", !.cursor = IF IsRecovery(c) THEN @ \cup {i} ELSE @]
       /\ t' = [t EXCEPT !.pending = Append(@,c), !.tailToken = AppendToken,
                         !.nextToken = @ + IF NewSegment THEN 1 ELSE 0,
                         !.tailUsed = IF NewSegment THEN 1 ELSE @+1, !.tailSealed = FALSE]
  /\ wake' = TRUE
  /\ UNCHANGED <<a,p,refused,foreignTried,foreignAccepted,caller>>

Release(s) ==
  /\ f.pc[s] = "release"
  /\ LET i == f.item[s] IN
       f' = [f EXCEPT !.pc[s] = IF f.resume[s] = 0 THEN "idle" ELSE "data",
                         !.item[s] = f.resume[s], !.resume[s] = 0, !.memory[i] = "none"]
  /\ UNCHANGED <<a,e,t,p,wake,refused,foreignTried,foreignAccepted,caller>>

CloseSource(s) ==
  /\ f.pc[s] = "idle" /\ s \notin f.closed
  /\ a.frozen \/ s \in f.registered
  /\ ~\E i \in Produced : Owner(i) = s /\ (a.status[i] = "prepared" \/ i \in f.queue)
  /\ f' = [f EXCEPT !.closed = @ \cup {s}, !.pc[s] = "closed", !.retiredEarly = @ \/ ~a.frozen,
                    !.open = @ - IF s \in f.registered THEN 1 ELSE 0]
  /\ wake' = TRUE
  /\ UNCHANGED <<a,e,t,p,refused,foreignTried,foreignAccepted,caller>>

InitFailure(s) ==
  /\ s \notin f.used
  /\ s \in FailSources /\ s \notin f.closed /\ f.pc[s] = "idle"
  /\ f' = [f EXCEPT !.closed = @ \cup {s}, !.pc[s] = "closed", !.failure = TRUE,
                    !.seenFailure = TRUE, !.initFailed = @ \cup {s},
                    !.open = @ - IF s \in f.registered THEN 1 ELSE 0]
  /\ wake' = TRUE
  /\ UNCHANGED <<a,e,t,p,refused,foreignTried,foreignAccepted,caller>>

NativeDeath(s) ==
  /\ s \in FailSources /\ s \notin f.closed /\ f.pc[s] = "idle"
  /\ f' = [f EXCEPT !.pc[s] = "native-count", !.nativeDead = @ \cup {s},
                    !.nativeSeen = @ \cup {s}]
  /\ wake' = TRUE
  /\ UNCHANGED <<a,e,t,p,refused,foreignTried,foreignAccepted,caller>>
CountNativeFailure(s) ==
  /\ f.pc[s] = "native-count"
  /\ f' = [f EXCEPT !.pc[s] = "native-close", !.failure = TRUE,
                    !.seenFailure = TRUE, !.nativeCounted = @ \cup {s}]
  /\ UNCHANGED <<a,e,t,p,wake,refused,foreignTried,foreignAccepted,caller>>
CloseNativeSource(s) ==
  /\ f.pc[s] = "native-close"
  /\ f' = [f EXCEPT !.closed = @ \cup {s}, !.pc[s] = "closed",
                    !.open = @ - IF s \in f.registered THEN 1 ELSE 0]
  /\ wake' = TRUE
  /\ UNCHANGED <<a,e,t,p,refused,foreignTried,foreignAccepted,caller>>
FileStep(s) == Take(s) \/ Data(s) \/ Recover(s) \/ RecoverBeforeData(s) \/ RecoveredData(s) \/ Refuse(s)
               \/ Publish(s) \/ Release(s) \/ CloseSource(s) \/ InitFailure(s)
               \/ NativeDeath(s) \/ CountNativeFailure(s) \/ CloseNativeSource(s)

TurnStart ==
  /\ p.pc = "wait" /\ ~p.terminal
  /\ p' = [p EXCEPT !.pc = "ack"]
  /\ wake' = FALSE
  /\ t' = [t EXCEPT !.blocked = FALSE]
  /\ UNCHANGED <<a,f,e,refused,foreignTried,foreignAccepted,caller>>

Acknowledge ==
  /\ p.pc = "ack"
  /\ e' = [e EXCEPT !.fifo = SelectSeq(@,LAMBDA c : c \notin Ackable),
                    !.expectedOrder = ReceiptPendingAfter(e.expectedOrder,ReceiptActualAckBatch),
                    !.ackPrefixOK = ReceiptChecked(e.ackPrefixOK,e.expectedOrder,ReceiptActualAckBatch),
                    !.acked = @ \cup Ackable,
                    !.capState = [c \in Caps |-> IF c \in DataAckable THEN "COMMITTED" ELSE e.capState[c]],
                    !.state = [i \in Ids |-> IF Original(i) \in DataAckable \/ Recovery(i) \in DataAckable THEN "COMMITTED" ELSE e.state[i]],
                    !.counts = [s \in Owners |-> [e.counts[s] EXCEPT !["DATA"] = @-AckCount(s), !["COMMITTED"] = @+AckCount(s)]],
                    !.committed = @ + Cardinality(DataAckable)]
  /\ p' = [p EXCEPT !.pc = "flush"]
  /\ UNCHANGED <<a,f,t,wake,refused,foreignTried,foreignAccepted,caller>>

FlushFailure ==
  /\ p.pc \in {"flush","terminal-flush"} /\ Len(t.pending) > 0
  /\ (TraceFailure /\ ~t.failUsed /\ Head(t.pending) \in Caps)
       \/ (TerminalFailure /\ ~t.termFailUsed /\ SummaryRecord \in SeqSet(t.pending)
            /\ Token(SummaryRecord) = Token(Head(t.pending)))
  /\ t' = [t EXCEPT !.history = TRUE, !.seenFailure = TRUE,
                    !.failUsed = @ \/ Head(t.pending) \in Caps,
                    !.termFailUsed = @ \/ Head(t.pending) \notin Caps,
                    !.blocked = TRUE, !.tailSealed = @ \/ Token(Head(t.pending)) = t.tailToken]
  /\ p' = [p EXCEPT !.pc = AfterFlush]
  /\ UNCHANGED <<a,f,e,wake,refused,foreignTried,foreignAccepted,caller>>

FlushSuccess ==
  /\ p.pc \in {"flush","terminal-flush"} /\ Len(t.pending) > 0 /\ ~t.blocked
  /\ LET headToken == Token(Head(t.pending)) IN
       t' = [t EXCEPT !.committed = headToken,
                     !.pending = SelectSeq(@,LAMBDA c : Token(c) # headToken),
                     !.tailSealed = @ \/ headToken = t.tailToken]
  /\ p' = [p EXCEPT !.pc = AfterFlush]
  /\ UNCHANGED <<a,f,e,wake,refused,foreignTried,foreignAccepted,caller>>

FlushEmpty ==
  /\ p.pc \in {"flush","terminal-flush"} /\ (Len(t.pending) = 0 \/ t.blocked)
  /\ p' = [p EXCEPT !.pc = AfterFlush]
  /\ UNCHANGED <<a,f,e,t,wake,refused,foreignTried,foreignAccepted,caller>>

Terminal ==
  /\ p.pc = "terminal"
  /\ IF Closing /\ Len(t.pending) = 0
        THEN p' = [p EXCEPT !.pc = "stop-append"]
        ELSE p' = [p EXCEPT !.pc = "wait"]
  /\ UNCHANGED <<a,f,e,t,wake,refused,foreignTried,foreignAccepted,caller>>

StopAppend ==
  /\ p.pc = "stop-append" /\ p.stopToken = 0 /\ CanControlAppend
  /\ p' = [p EXCEPT !.stopToken = AppendToken, !.pc = "summary-append"]
  /\ t' = [t EXCEPT !.pending = Append(@,StopRecord), !.tailToken = AppendToken,
                    !.nextToken = @ + IF NewSegment THEN 1 ELSE 0,
                    !.tailUsed = IF NewSegment THEN 1 ELSE @+1, !.tailSealed = FALSE]
  /\ UNCHANGED <<a,f,e,wake,refused,foreignTried,foreignAccepted,caller>>
StopExisting ==
  /\ p.pc = "stop-append" /\ p.stopToken > 0
  /\ p' = [p EXCEPT !.pc = "summary-append"]
  /\ UNCHANGED <<a,f,e,t,wake,refused,foreignTried,foreignAccepted,caller>>
StopRefuse ==
  /\ p.pc = "stop-append" /\ p.stopToken = 0 /\ ~p.stopRefused
  /\ p' = [p EXCEPT !.stopRefused = TRUE, !.pc = "terminal-flush"]
  /\ UNCHANGED <<a,f,e,t,wake,refused,foreignTried,foreignAccepted,caller>>
SummaryAppend ==
  /\ p.pc = "summary-append" /\ p.summaryToken = 0 /\ CanControlAppend
  /\ p' = [p EXCEPT !.summaryToken = AppendToken, !.summary = Structural, !.pc = "terminal-flush"]
  /\ t' = [t EXCEPT !.pending = Append(@,SummaryRecord), !.tailToken = AppendToken,
                    !.nextToken = @ + IF NewSegment THEN 1 ELSE 0,
                    !.tailUsed = IF NewSegment THEN 1 ELSE @+1, !.tailSealed = FALSE]
  /\ UNCHANGED <<a,f,e,wake,refused,foreignTried,foreignAccepted,caller>>
SummaryExisting ==
  /\ p.pc = "summary-append" /\ p.summaryToken > 0
  /\ p' = [p EXCEPT !.pc = "terminal-flush"]
  /\ UNCHANGED <<a,f,e,t,wake,refused,foreignTried,foreignAccepted,caller>>
SummaryRefuse ==
  /\ p.pc = "summary-append" /\ p.summaryToken = 0 /\ ~p.summaryRefused
  /\ p' = [p EXCEPT !.summaryRefused = TRUE, !.pc = "terminal-flush"]
  /\ UNCHANGED <<a,f,e,t,wake,refused,foreignTried,foreignAccepted,caller>>
Confirm ==
  /\ p.pc = "confirm"
  /\ IF p.summaryToken > 0 /\ t.committed >= p.summaryToken
       THEN p' = [p EXCEPT !.terminal = TRUE, !.complete = Structural, !.pc = "closed"]
       ELSE p' = [p EXCEPT !.pc = "wait"]
  /\ UNCHANGED <<a,f,e,t,wake,refused,foreignTried,foreignAccepted,caller>>
PublisherStep == TurnStart \/ Acknowledge \/ FlushFailure \/ FlushSuccess \/ FlushEmpty \/ Terminal
                 \/ StopAppend \/ StopExisting \/ StopRefuse \/ SummaryAppend
                 \/ SummaryExisting \/ SummaryRefuse \/ Confirm

ForeignAttempt ==
  /\ Items > 0 /\ ~foreignTried
  /\ foreignTried' = TRUE
  /\ foreignAccepted' = \E wrong \in ForeignBindings(1) : OwnBinding(Binding(1),wrong)
  /\ t' = [t EXCEPT !.foreign = 2*Items+1]
  /\ UNCHANGED <<a,f,e,p,wake,refused,caller>>

CallClose ==
  /\ caller = "idle"
  /\ caller' = "waiting" /\ a' = [a EXCEPT !.frozen = TRUE] /\ wake' = TRUE
  /\ UNCHANGED <<f,e,t,p,refused,foreignTried,foreignAccepted>>
CallerReturn ==
  /\ caller = "waiting"
  /\ caller' = "returned"
  /\ UNCHANGED <<a,f,e,t,p,wake,refused,foreignTried,foreignAccepted>>
Done == p.terminal /\ caller # "waiting" /\ UNCHANGED vars
Next == ProducerStep \/ AdmissionStep \/ CallbackStep \/ (\E s \in Owners : FileStep(s))
        \/ PublisherStep \/ ForeignAttempt \/ CallClose \/ CallerReturn \/ Done
Spec == Init /\ [][Next]_vars /\ WF_vars(ProducerStep) /\ WF_vars(AdmissionStep)
        /\ WF_vars(CallbackStep) /\ (\A s \in Owners : WF_vars(FileStep(s)))
        /\ WF_vars(PublisherStep) /\ WF_vars(CallerReturn)

TypeOK ==
  /\ a.produced \in 0..Items /\ a.frozen \in BOOLEAN
  /\ a.status \in [Ids -> {"new","prepared","accepted","rejected"}]
  /\ a.resolved \subseteq Ids /\ a.claimed \subseteq Ids
  /\ a.afterNativeDeath \subseteq Ids /\ a.nativeRejected \subseteq Ids
  /\ f.pc \in [Owners -> {"idle","data","handover","recover","recovery-handover","release","closed","native-count","native-close"}]
  /\ f.failure \in BOOLEAN /\ f.seenFailure \in BOOLEAN
  /\ f.nativeDead \subseteq Owners /\ f.nativeSeen \subseteq Owners /\ f.nativeCounted \subseteq Owners
  /\ f.used \subseteq Owners /\ f.initFailed \subseteq Owners
  /\ f.item \in [Owners -> 0..Items] /\ f.resume \in [Owners -> 0..Items] /\ f.queue \subseteq Ids
  /\ f.memory \in [Ids -> {"none","producer","queue","file"}]
  /\ f.registered \subseteq Owners /\ f.closed \subseteq Owners
  /\ f.open \in 0..Sources /\ f.writes \in [Ids -> 0..(2*Items+1)] /\ f.cursor \subseteq Ids
  /\ e.state \in [Ids -> States \cup {"NONE"}]
  /\ e.counts \in [Owners -> [States -> 0..(2*Items+1)]]
  /\ e.expected \in 0..(2*Items+1) /\ e.reported \in 0..(2*Items+1) /\ e.committed \in 0..(2*Items+1)
  /\ e.capState \in [Caps -> States \cup {"UNUSED"}]
  /\ e.published \subseteq Caps /\ e.acked \subseteq Caps
  /\ e.token \in [Caps -> 0..(2*Items+2)] /\ e.fifo \in Seq(Caps)
  /\ e.expectedOrder \in Seq(Caps) /\ e.ackPrefixOK \in BOOLEAN
  /\ t.pending \in Seq(Records) /\ t.committed \in 0..(2*Items+2)
  /\ t.nextToken \in 1..(2*Items+3) /\ t.tailToken \in 0..(2*Items+2)
  /\ p.stopToken \in 0..(2*Items+2) /\ p.summaryToken \in 0..(2*Items+2)
  /\ t.tailUsed \in 0..SegmentWidth /\ t.foreign \in 0..(2*Items+1)
  /\ caller \in {"idle","waiting","returned"}

StatePartition ==
  /\ e.expected = Cardinality(Accepted)
  /\ \A s \in Owners : \A v \in States :
       e.counts[s][v] = Cardinality({i \in Accepted : Owner(i) = s /\ e.state[i] = v})

PayloadOwnership ==
  /\ f.queue \cap InFile = {}
  /\ \A i \in Accepted : Original(i) \notin e.published => f.memory[i] \in {"queue","file"}
  /\ \A s \in Owners : f.resume[s] # 0 => f.memory[f.resume[s]] = "file"
  /\ \A i \in Ids :
       /\ (i \in f.queue) = (f.memory[i] = "queue")
       /\ (i \in InFile /\ f.pc[Owner(i)] # "recover" /\ f.pc[Owner(i)] # "recovery-handover")
           => f.memory[i] \in {"file","none"}
       /\ (f.memory[i] = "file") => i \in InFile
  /\ Reserved <= QueueCap

ReceiptOwnership ==
  /\ Len(e.fifo) <= ReceiptCap /\ Len(e.fifo) = Cardinality(SeqSet(e.fifo))
  /\ e.published = e.acked \cup SeqSet(e.fifo) /\ e.acked \cap SeqSet(e.fifo) = {}
  /\ e.ackPrefixOK /\ e.expectedOrder = e.fifo
  /\ SeqSet(t.pending) \cap Caps \subseteq SeqSet(e.fifo)
  /\ Cardinality(TokensPending) <= 2
  /\ e.reported = Cardinality({c \in e.published : ~IsRecovery(c)})

OriginalIdentity ==
  /\ ~foreignAccepted
  /\ \A c \in e.published : OwnBinding(Binding(Item(c)),e.binding[c])

MatchingCommit ==
  /\ \A c \in e.acked : e.token[c] <= t.committed
  /\ \A i \in Ids : e.state[i] = "COMMITTED" =>
       (\E c \in e.acked : Item(c) = i /\ e.capState[c] = "COMMITTED" /\ f.writes[i] = 1)
  /\ e.committed = Cardinality({i \in Ids : e.state[i] = "COMMITTED"})

AtMostOnceData == \A i \in Ids : f.writes[i] <= 1
SourceLifetime ==
  /\ f.open = Cardinality(f.registered \ f.closed)
  /\ \A s \in f.closed : f.item[s] = 0 /\ f.resume[s] = 0 /\ f.pc[s] = "closed"
NoPrematureTerminal == p.terminal =>
   a.frozen /\ CallbacksSettled /\ SourcesSettled /\ Len(t.pending) = 0
TerminalDurable == p.terminal => p.stopToken > 0 /\ p.summaryToken > 0 /\ p.summaryToken <= t.committed
CompletionSound == p.complete =>
   p.terminal /\ \A i \in Accepted : e.state[i] = "COMMITTED"
TerminalRecordMatches == p.terminal => p.summary = p.complete
FailureHistoryVisible ==
  /\ t.seenFailure => t.history
  /\ f.seenFailure => f.failure
  /\ f.nativeSeen \subseteq f.nativeDead
  /\ f.nativeSeen \cap f.closed \subseteq f.nativeCounted
CleanStopSound == NormalAllowed => p.complete /\ ~t.seenFailure /\ ~f.seenFailure /\ f.nativeSeen = {}
                   /\ {i \in Produced : a.status[i] = "rejected"} = {}
NativeAdmissionSafe == a.afterNativeDeath = {}
RestartSound == \A enabled \in BOOLEAN : RestartAllowed(enabled) => f.nativeSeen = {}
DrainTerminates == ~PermanentRefusal => <>p.terminal
CallerReturns == (caller = "waiting") ~> (caller = "returned")

SharedToken == \E c,d \in e.published : c # d /\ e.token[c] = e.token[d]
LateCallback == \E i \in Accepted : i \notin a.resolved /\ e.state[i] # "PENDING"
RefusedOwned == refused /\ \E s \in Owners : f.pc[s] \in {"handover","recovery-handover"}
RecoveredOriginal == \E i \in Ids : Recovery(i) \in e.acked /\ Original(i) \in e.published
FailureRecovered == t.seenFailure /\ e.committed > 0
IncompleteTerminal == p.terminal /\ ~p.complete /\ e.expected > 0
TimeoutOwned == caller = "returned" /\ ~p.terminal /\ f.open > 0
SuccessfulTerminal == p.terminal /\ p.complete /\ e.expected > 0
QueueFull == Reserved = QueueCap /\ QueueCap > 0
ReceiptsFull == Len(e.fifo) = ReceiptCap /\ ReceiptCap > 0
TerminalRetry == p.terminal /\ t.termFailUsed /\ p.complete /\ ~NormalAllowed
StopWithoutSummary == p.stopToken > 0 /\ p.summaryToken = 0 /\ p.summaryRefused
DrainRecovery == f.nested /\ \E i \in Ids : Recovery(i) \in e.published
RetiredEarly == f.retiredEarly
ForeignRejected == foreignTried /\ ~foreignAccepted
LatePreparedRejected == a.nativeRejected # {}
CompletedThenIdleFailure == p.terminal /\ p.complete /\ e.committed > 0
                           /\ f.nativeSeen # {} /\ ~NormalAllowed
NativeCounterLag == \E s \in f.nativeSeen : f.pc[s] = "native-count" /\ s \notin f.nativeCounted /\ ~f.failure
InitializationFailure == f.initFailed # {} /\ f.nativeSeen = {}
====

import Model.TemperatureProjectionFairness

/-!
Wake replay for the retained actions of `ObserverTrial.tla:7–18`, pinned at
SHA256 `299b5f0441110b0a9a0f59610b894f9cb5efce614bbc1b666d565c9e37013141`.
The action bodies are in `tla/TemperatureOutputHandover.tla:180–447`, SHA256
`a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1`.
Init sets wake to false. The excluded Refuse and ForeignAttempt were the only
writers of refused, foreignTried and t.foreign. Their observer values are
therefore false, false and zero. Interpret a raw replay state as its nonwake
core with those values and its replayed wake bit.

The source actions read wake only to preserve its value. Produce, Freeze,
Accept, Reject, Resolve, Publish, CloseSource, InitFailure, NativeDeath,
CloseNativeSource and CallClose set it. TurnStart clears it. All other
retained actions frame it, including both publisher refusals and Done.

For a retained edge, a changes in the first five set cases, and CallClose
changes caller from idle to waiting even when a is already frozen. The five
owner set cases change a single owner PC into release, closed or native-count;
the framed owner steps write other target PCs. TurnStart alone changes the
publisher PC from wait to ack. A visible pair therefore selects a common
wake update even when multiple retained actions or groups match. No disjointness
of those groups is needed. The signed pair refers to a, f.pc, p.pc and caller.

`replay_compact_behavior` composes the checked wake replay with an independent
projection certificate for the nonwake compact state. That certificate still
needs the healthy-domain induction, raw fallback handling, retained receipt
and segment successor/label equivalence, and proof that discarding retiredEarly
preserves the configured properties. RetiredEarly:549 is a separate reachability
goal. This model does not instantiate those certificates for the full TLA graph
or certify TLC fingerprint or liveness behavior. Time indices are unbounded
natural numbers; wake and visible signatures are Boolean.
-/

namespace TemperatureWakeReplay

open TemperatureProjectionFairness

inductive WakeMode where
  | frame
  | signal
  | clear
  deriving DecidableEq, Repr

def WakeMode.apply : WakeMode → Bool → Bool
  | .frame, wake => wake
  | .signal, _ => true
  | .clear, _ => false

inductive RetainedAction where
  | produce | freeze | accept | reject | resolve
  | take | data | recover | recoverBeforeData | recoveredData | publish | release
  | closeSource | initFailure | nativeDeath | countNativeFailure | closeNativeSource
  | turnStart | acknowledge | flushFailure | flushSuccess | flushEmpty | terminal
  | stopAppend | stopExisting | stopRefuse | summaryAppend | summaryExisting | summaryRefuse | confirm
  | callClose | callerReturn | done
  deriving DecidableEq, Repr

def RetainedAction.mode : RetainedAction → WakeMode
  | .produce | .freeze | .accept | .reject | .resolve | .publish | .closeSource
  | .initFailure | .nativeDeath | .closeNativeSource | .callClose => .signal
  | .turnStart => .clear
  | _ => .frame

structure VisibleDelta where
  admissionChanged : Bool
  callerStartsClose : Bool
  publisherStartsTurn : Bool
  ownerSignals : Bool
  deriving Repr

def VisibleDelta.mode (delta : VisibleDelta) : WakeMode :=
  if delta.publisherStartsTurn then .clear
  else if delta.admissionChanged || delta.callerStartsClose || delta.ownerSignals then .signal
  else .frame

def RetainedAction.changesAdmission : RetainedAction → Bool
  | .produce | .freeze | .accept | .reject | .resolve => true
  | _ => false

def RetainedAction.signalsOwner : RetainedAction → Bool
  | .publish | .closeSource | .initFailure | .nativeDeath | .closeNativeSource => true
  | _ => false

def hasSignature (move : RetainedAction) (delta : VisibleDelta) : Bool :=
  (decide (move = .callClose) || (delta.admissionChanged == move.changesAdmission)) &&
    (delta.callerStartsClose == decide (move = .callClose)) &&
    (delta.publisherStartsTurn == decide (move = .turnStart)) &&
    (delta.ownerSignals == move.signalsOwner)

theorem mode_of_match {move : RetainedAction} {delta : VisibleDelta} (edge : hasSignature move delta = true) :
    move.mode = delta.mode := by
  cases move <;>
    simp_all [hasSignature, RetainedAction.mode, RetainedAction.changesAdmission, RetainedAction.signalsOwner,
      VisibleDelta.mode]

theorem matching_updates_agree {left right : RetainedAction} {delta : VisibleDelta}
    (leftEdge : hasSignature left delta = true) (rightEdge : hasSignature right delta = true) : left.mode = right.mode := by
  exact (mode_of_match leftEdge).trans (mode_of_match rightEdge).symm

universe u v w x

structure Rules (State : Type u) (Action : Type v) (Group : Type w) where
  initial : State → Prop
  edge : Action → State → State → Prop
  inGroup : Group → Action → Prop
  sourceAction : Action → RetainedAction
  delta : State → State → VisibleDelta

def Core {S : Type u} {A : Type v} {G : Type w} (rules : Rules S A G) : Graph S G :=
  ⟨rules.initial, fun before after => ∃ move, rules.edge move before after,
    fun group before after => ∃ move, rules.edge move before after ∧ rules.inGroup group move⟩

def RawEdge {S : Type u} {A : Type v} {G : Type w} (rules : Rules S A G)
    (move : A) (before after : S × Bool) : Prop :=
  rules.edge move before.1 after.1 ∧ after.2 = (rules.sourceAction move).mode.apply before.2

def Raw {S : Type u} {A : Type v} {G : Type w} (rules : Rules S A G) : Graph (S × Bool) G :=
  ⟨fun s => rules.initial s.1 ∧ s.2 = false,
    fun before after => ∃ move, RawEdge rules move before after,
    fun group before after => ∃ move, RawEdge rules move before after ∧ rules.inGroup group move⟩

theorem wake_projection {S : Type u} {A : Type v} {G : Type w} (rules : Rules S A G)
    (sourceSignatures : ∀ move before after, rules.edge move before after →
      hasSignature (rules.sourceAction move) (rules.delta before after) = true)
    (fairVisible : ∀ move group before after, rules.edge move before after → rules.inGroup group move → before ≠ after) :
    Projection (Raw rules) (Core rules) Prod.fst := by
  refine ⟨?_, ?_, ?_, ?_, ?_⟩
  · intro s start
    exact start.1
  · intro s start
    exact ⟨(s, false), ⟨start, rfl⟩, rfl⟩
  · rintro _ _ ⟨move, visible, _⟩
    exact Or.inr ⟨move, visible⟩
  · rintro before after ⟨move, edge⟩
    exact ⟨(after, (rules.sourceAction move).mode.apply before.2), ⟨move, edge, rfl⟩, rfl⟩
  · intro group before after admitted
    constructor
    · rintro ⟨_, _, move, raw, labeled⟩
      exact ⟨fairVisible move group _ _ raw.1 labeled, ⟨move, raw.1⟩, ⟨move, raw.1, labeled⟩⟩
    · rintro ⟨distinct, _, move, edge, labeled⟩
      have rawDistinct : before ≠ after := fun equal => distinct (congrArg Prod.fst equal)
      obtain ⟨other, actual, update⟩ := admitted.resolve_left rawDistinct
      have sameMode := matching_updates_agree (sourceSignatures move _ _ edge) (sourceSignatures other _ _ actual)
      have sameWake : after.2 = (rules.sourceAction move).mode.apply before.2 := sameMode.symm ▸ update
      exact ⟨rawDistinct, ⟨other, actual, update⟩, ⟨move, ⟨edge, sameWake⟩, labeled⟩⟩

theorem replay_compact_behavior {S : Type u} {A : Type v} {G : Type w} {K : Type x}
    (rules : Rules S A G)
    (sourceSignatures : ∀ move before after, rules.edge move before after →
      hasSignature (rules.sourceAction move) (rules.delta before after) = true)
    (fairVisible : ∀ move group before after, rules.edge move before after → rules.inGroup group move → before ≠ after)
    {compressed : Graph K G} {key : S → K} (compact : Projection (Core rules) compressed key)
    {run : Nat → K} (path : Behavior compressed run) (fair : FairTrace compressed run) :
    ∃ raw, Behavior (Raw rules) raw ∧ FairTrace (Raw rules) raw ∧ ∀ n, key (raw n).1 = run n := by
  obtain ⟨core, corePath, coreFair, keyMatch⟩ := lift_fair_behavior compact path fair
  obtain ⟨raw, rawPath, rawFair, coreMatch⟩ :=
    lift_fair_behavior (wake_projection rules sourceSignatures fairVisible) corePath coreFair
  exact ⟨raw, rawPath, rawFair, fun n => (congrArg key (coreMatch n)).trans (keyMatch n)⟩

def moves : List RetainedAction :=
  [.produce, .freeze, .accept, .reject, .resolve, .take, .data, .recover, .recoverBeforeData,
   .recoveredData, .publish, .release, .closeSource, .initFailure, .nativeDeath, .countNativeFailure,
   .closeNativeSource, .turnStart, .acknowledge, .flushFailure, .flushSuccess, .flushEmpty, .terminal,
   .stopAppend, .stopExisting, .stopRefuse, .summaryAppend, .summaryExisting, .summaryRefuse, .confirm,
   .callClose, .callerReturn, .done]

def booleans : List Bool := [false, true]

def signatures : List VisibleDelta := booleans.flatMap fun admission => booleans.flatMap fun caller =>
  booleans.flatMap fun publisher => booleans.map (fun owner => ⟨admission, caller, publisher, owner⟩)

def matchingPairs : List (RetainedAction × VisibleDelta) := moves.flatMap fun move =>
  (signatures.filter (hasSignature move)).map (fun delta => (move, delta))

def signatureErrors : List (RetainedAction × VisibleDelta) := matchingPairs.filter fun (move, delta) =>
  !(decide (move.mode = delta.mode))

def replayExample : List Bool :=
  [.callClose, .take, .publish, .turnStart, .acknowledge, .closeSource].foldl
    (fun states move => (RetainedAction.mode move |>.apply (states.headD false)) :: states) [false] |>.reverse

#guard moves.length * signatures.length = 528
#guard matchingPairs.length = 34
#guard signatureErrors.isEmpty
#guard (signatures.filter (hasSignature .callClose)).length = 2
#guard signatures.any (fun delta => hasSignature .closeSource delta && hasSignature .initFailure delta)
#guard !(signatures.any (fun delta => hasSignature .publish delta && hasSignature .data delta))
#guard replayExample == [false, true, true, true, false, false, true]
#eval replayExample

end TemperatureWakeReplay

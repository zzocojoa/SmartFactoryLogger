import Model.TemperatureReceiptEffectCongruence
import Model.TemperatureKeyFairGroups

/-!
Compose the healthy receipt quotient with retained actor effects. The source
candidate is `ObserverTrial.tla` over `tla/TemperatureOutputHandover.tla`,
SHA256 `a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1`,
using `ObserverCompactKey` and the exact direct5 receipt constants. The receipt
operations come from `TemperatureReceiptEffectCongruence` and cover publish,
control append, acknowledgement, successful flush, and frame. The retained
fairness action groups come from `TemperatureKeyFairGroups`.

Actor is an exact retained payload, including any state, counters, binding
data, and control flags read by an action. Each action parameter identifies a
source clause and its fixed choices, such as owner, item and record ID. Rules
give a guard, receipt operation and actor effect from the same compact input.
Raw successor construction applies the original projected receipt operation
to the actual representative. The key keeps independent presence for each
control and all seven-record membership bits. Owner IDs are Fin 3 and receipt
IDs Fin 7. Counters and timestamps of the Lean model are natural numbers.

The remaining literal source obligation is to factor every TLA guard and
retained effect, including source witness fields, into these Rules with a
lossless actor encoding and the exact raw receipt gate. `signatures` is the
explicit per-action source premise over retained actor coordinates. This
theorem concerns the healthy receipt envelope; entering that envelope from
the literal model, raw fallback handling, omitted steps, wake/retirement
replay, and configured observation correspondence are separate arguments.
-/

namespace TemperatureFactoredProjection

open TemperatureProjectionFairness
open TemperatureKeyFairGroups (Move FairGroup Signature CallerChange fits groupOf groupFromSignature)
open TemperatureReceiptEnvelope (State RecordId Envelope Init initial_envelope step_preserves_envelope)
open TemperatureReceiptEffectCongruence (Action Apply SameKey enabled_label_is_projected_step equivalent_enabled same_key_successor)

universe u v

abbrev Owner := Fin 3
abbrev HealthyReceipt := { state : State // Envelope state }

structure ReceiptKey where
  sticky : Bool
  assigned : RecordId → Bool
  pending : RecordId → Bool
  fifo : RecordId → Bool
  acked : RecordId → Bool

def receiptKey (state : State) : ReceiptKey :=
  ⟨state.receipts.sticky, fun id => decide (id ∈ state.tokens.assigned), fun id => decide (id ∈ state.tokens.pending),
    fun id => decide (id ∈ state.receipts.fifo), fun id => decide (id ∈ state.receipts.acked)⟩

theorem bit_eq (a b : Prop) [Decidable a] [Decidable b] : decide a = decide b ↔ (a ↔ b) := by
  by_cases h : a <;> by_cases k : b <;> simp [h, k]

theorem receipt_key_eq {left right : State} : receiptKey left = receiptKey right ↔ SameKey left right := by
  constructor
  · intro same
    exact ⟨fun id => (bit_eq _ _).mp (congrArg (fun k : ReceiptKey => k.assigned id) same),
      fun id => (bit_eq _ _).mp (congrArg (fun k : ReceiptKey => k.pending id) same),
      fun id => (bit_eq _ _).mp (congrArg (fun k : ReceiptKey => k.fifo id) same),
      fun id => (bit_eq _ _).mp (congrArg (fun k : ReceiptKey => k.acked id) same),
      congrArg ReceiptKey.sticky same⟩
  · intro same
    unfold receiptKey
    rw [ReceiptKey.mk.injEq]
    exact ⟨same.sticky, funext fun id => (bit_eq _ _).mpr (same.assigned id),
      funext fun id => (bit_eq _ _).mpr (same.pending id), funext fun id => (bit_eq _ _).mpr (same.fifo id),
      funext fun id => (bit_eq _ _).mpr (same.acked id)⟩

inductive CallerPc where
  | idle | waiting | returned
  deriving DecidableEq

structure ActorCoordinates where
  produced : Nat
  frozen : Bool
  status : List Nat
  resolved : List Bool
  ownerPc : Owner → Nat
  publisherPc : Nat
  caller : CallerPc

def callerChange (old new : CallerPc) : CallerChange :=
  if old = new then .stable else match old, new with
  | .idle, .waiting => .requestsClose
  | .waiting, .returned => .returns
  | _, _ => .other

def actorSignature (before after : ActorCoordinates) : Signature Owner :=
  let workers := (List.finRange 3).filter (fun s => decide (before.ownerPc s ≠ after.ownerPc s))
  let owner := match workers with | [s] => some s | _ => none
  -- Every valid source action touches at most one worker PC. The existing
  -- signature rules reject .other, so a malformed multi-owner edge fails.
  let caller := if workers.length ≤ 1 then callerChange before.caller after.caller else .other
  ⟨decide (before.produced ≠ after.produced), decide (before.frozen ≠ after.frozen),
    decide (before.status ≠ after.status), decide (before.resolved ≠ after.resolved),
    owner, decide (before.publisherPc ≠ after.publisherPc), caller⟩

theorem stationary_has_no_group (state : ActorCoordinates) : groupFromSignature (actorSignature state state) = none := by
  simp [actorSignature, callerChange, groupFromSignature] <;> decide

abbrev Raw (Actor : Type u) := Actor × HealthyReceipt
abbrev Key (Actor : Type u) := Actor × ReceiptKey

def project {Actor : Type u} (s : Raw Actor) : Key Actor := (s.1, receiptKey s.2.val)

structure Rules (Actor : Type u) (Parameter : Type v) where
  initialActor : Actor → Prop
  observe : Actor → ActorCoordinates
  move : Parameter → Move Owner
  guard : Parameter → Key Actor → Prop
  operation : Parameter → Key Actor → Action
  actorEffect : Parameter → Key Actor → Actor

def rawInitial {Actor : Type u} {Parameter : Type v} (rules : Rules Actor Parameter) (s : Raw Actor) : Prop :=
  rules.initialActor s.1 ∧ s.2.val = Init

def permitted {Actor : Type u} {Parameter : Type v} (rules : Rules Actor Parameter) (action : Parameter) (s : Raw Actor) : Prop :=
  rules.guard action (project s) ∧ TemperatureReceiptEffectCongruence.Enabled s.2.val (rules.operation action (project s))

def applyReceipt (s : HealthyReceipt) (action : Action) (ready : TemperatureReceiptEffectCongruence.Enabled s.val action) : HealthyReceipt :=
  ⟨Apply s.val action, step_preserves_envelope (enabled_label_is_projected_step action ready) s.property⟩

def successor {Actor : Type u} {Parameter : Type v} (rules : Rules Actor Parameter) (action : Parameter)
    (s : Raw Actor) (ready : permitted rules action s) : Raw Actor :=
  (rules.actorEffect action (project s), applyReceipt s.2 (rules.operation action (project s)) ready.2)

def rawAction {Actor : Type u} {Parameter : Type v} (rules : Rules Actor Parameter) (action : Parameter) (s t : Raw Actor) : Prop :=
  ∃ ready : permitted rules action s, t = successor rules action s ready

def keyAction {Actor : Type u} {Parameter : Type v} (rules : Rules Actor Parameter) (action : Parameter) (before after : Key Actor) : Prop :=
  ∃ s t, project s = before ∧ project t = after ∧ rawAction rules action s t

def namedKeyEdge {Actor : Type u} {Parameter : Type v} (rules : Rules Actor Parameter) (move : Move Owner) (before after : Key Actor) : Prop :=
  ∃ action, rules.move action = move ∧ keyAction rules action before after

def rawGraph {Actor : Type u} {Parameter : Type v} (rules : Rules Actor Parameter) : Graph (Raw Actor) (FairGroup Owner) :=
  ⟨rawInitial rules, fun s t => ∃ action, rawAction rules action s t,
    fun group s t => ∃ action, rawAction rules action s t ∧ groupOf (rules.move action) = some group⟩

def keyGraph {Actor : Type u} {Parameter : Type v} (rules : Rules Actor Parameter) : Graph (Key Actor) (FairGroup Owner) :=
  ⟨fun key => ∃ raw, rawInitial rules raw ∧ project raw = key, fun before after => ∃ action, keyAction rules action before after,
    fun group before after => ∃ action, keyAction rules action before after ∧ groupOf (rules.move action) = some group⟩

def keySignature {Actor : Type u} {Parameter : Type v} (rules : Rules Actor Parameter) (before after : Key Actor) : Signature Owner :=
  actorSignature (rules.observe before.1) (rules.observe after.1)

def Signatures {Actor : Type u} {Parameter : Type v} (rules : Rules Actor Parameter) : Prop :=
  ∀ action s t, rawAction rules action s t → fits (rules.move action) (keySignature rules (project s) (project t)) = true

theorem representative_enabled {Actor : Type u} {Parameter : Type v} (rules : Rules Actor Parameter) (action : Parameter)
    {s t : Raw Actor} (same : project s = project t) : permitted rules action s ↔ permitted rules action t := by
  have sameReceipt : SameKey s.2.val t.2.val := receipt_key_eq.mp (congrArg Prod.snd same)
  have gate := equivalent_enabled s.2.property t.2.property sameReceipt (rules.operation action (project s))
  simp only [permitted, ← same, gate]

theorem representative_successor {Actor : Type u} {Parameter : Type v} (rules : Rules Actor Parameter) (action : Parameter)
    {s t : Raw Actor} (same : project s = project t) (readyS : permitted rules action s) (readyT : permitted rules action t) :
    project (successor rules action s readyS) = project (successor rules action t readyT) := by
  have sameReceipt : SameKey s.2.val t.2.val := receipt_key_eq.mp (congrArg Prod.snd same)
  apply Prod.ext
  · exact congrArg (rules.actorEffect action) same
  · change receiptKey (Apply s.2.val (rules.operation action (project s))) =
      receiptKey (Apply t.2.val (rules.operation action (project t)))
    rw [← congrArg (rules.operation action) same]
    exact receipt_key_eq.mpr (same_key_successor s.2.property t.2.property sameReceipt _ readyS.2)

theorem lift_named_action {Actor : Type u} {Parameter : Type v} (rules : Rules Actor Parameter) (action : Parameter)
    (raw : Raw Actor) {after : Key Actor} (abstractEdge : keyAction rules action (project raw) after) :
    ∃ next, rawAction rules action raw next ∧ project next = after := by
  obtain ⟨witness, _, sameBefore, sameAfter, ready, rfl⟩ := abstractEdge
  have readyRaw := (representative_enabled rules action sameBefore).mp ready
  refine ⟨successor rules action raw readyRaw, ⟨readyRaw, rfl⟩, ?_⟩
  exact (representative_successor rules action sameBefore ready readyRaw).symm.trans sameAfter

theorem named_edge_signature {Actor : Type u} {Parameter : Type v} {rules : Rules Actor Parameter}
    (signature : Signatures rules) {move : Move Owner} {before after : Key Actor}
    (edge : namedKeyEdge rules move before after) : fits move (keySignature rules before after) = true := by
  obtain ⟨action, rfl, s, t, rfl, rfl, rawEdge⟩ := edge
  exact signature action s t rawEdge

theorem factored_projection {Actor : Type u} {Parameter : Type v} (rules : Rules Actor Parameter) (signature : Signatures rules) :
    Projection (rawGraph rules) (keyGraph rules) project := by
  refine ⟨fun s starts => ⟨s, starts, rfl⟩, fun _ starts => starts, ?_, ?_, ?_⟩
  · rintro s t ⟨action, step⟩
    exact Or.inr ⟨action, s, t, rfl, rfl, step⟩
  · rintro s after ⟨action, edge⟩
    obtain ⟨next, concrete, key⟩ := lift_named_action rules action s edge
    exact ⟨next, ⟨action, concrete⟩, key⟩
  · intro group s t admitted
    constructor
    · rintro ⟨_, _, action, step, labeled⟩
      have visible : project s ≠ project t := by
        intro same
        have actors : (project s).1 = (project t).1 := congrArg (fun key : Key Actor => key.1) same
        change s.1 = t.1 at actors
        have silent : groupFromSignature (keySignature rules (project s) (project t)) = none := by
          change groupFromSignature (actorSignature (rules.observe s.1) (rules.observe t.1)) = none
          rw [actors]
          exact stationary_has_no_group _
        have expected := TemperatureKeyFairGroups.group_of_fitting_action (signature action s t step)
        have impossible : (some group : Option (FairGroup Owner)) = none := labeled.symm.trans (expected.trans silent)
        cases impossible
      have edge : keyAction rules action (project s) (project t) := ⟨s, t, rfl, rfl, step⟩
      exact ⟨visible, ⟨action, edge⟩, ⟨action, edge, labeled⟩⟩
    · rintro ⟨visible, _, labelAction, abstractEdge, labeled⟩
      have distinct : s ≠ t := fun same => visible (congrArg project same)
      obtain ⟨actual, rawEdge⟩ := admitted.resolve_left distinct
      have chosen : namedKeyEdge rules (rules.move actual) (project s) (project t) :=
        ⟨actual, rfl, s, t, rfl, rfl, rawEdge⟩
      have shared := TemperatureKeyFairGroups.all_labels_on_lifted_pair (namedKeyEdge rules) (keySignature rules)
        (fun _ _ _ => named_edge_signature signature) chosen group
      have actualLabel := shared.mp ⟨rules.move labelAction, ⟨labelAction, rfl, abstractEdge⟩, labeled⟩
      exact ⟨distinct, ⟨actual, rawEdge⟩, ⟨actual, rawEdge, actualLabel⟩⟩

theorem lift_fair_key_run {Actor : Type u} {Parameter : Type v} (rules : Rules Actor Parameter) (signature : Signatures rules)
    {run : Nat → Key Actor} (behavior : Behavior (keyGraph rules) run) (fair : FairTrace (keyGraph rules) run) :
    ∃ raw, Behavior (rawGraph rules) raw ∧ FairTrace (rawGraph rules) raw ∧ ∀ n, project (raw n) = run n := by
  exact lift_fair_behavior (factored_projection rules signature) behavior fair

def probeRules : Rules Nat Bool where
  initialActor := (· = 0)
  observe := fun actor => ⟨0, false, [], [], fun _ => 0, actor, .idle⟩
  move := fun flush => ⟨if flush then .flushSuccess else .stopAppend, 0⟩
  guard := fun _ key => key.1 = 0 ∧ key.2.pending 0 = true
  operation := fun flush _ => if flush then .flush else .append 5
  actorEffect := fun _ key => key.1 + if key.2.pending 1 then 2 else 1

def initialReceipt : HealthyReceipt := ⟨Init, initial_envelope⟩

def leftFixture : Raw Nat :=
  (0, applyReceipt (applyReceipt initialReceipt (.append 0) (by decide)) (.append 1) (by decide))

def rightFixture : Raw Nat :=
  (0, applyReceipt (applyReceipt initialReceipt (.append 1) (by decide)) (.append 0) (by decide))

def leftAppend : Raw Nat := successor probeRules false leftFixture (by unfold permitted probeRules; decide)
def rightAppend : Raw Nat := successor probeRules false rightFixture (by unfold permitted probeRules; decide)
def leftFlush : Raw Nat := successor probeRules true leftFixture (by unfold permitted probeRules; decide)
def rightFlush : Raw Nat := successor probeRules true rightFixture (by unfold permitted probeRules; decide)

def fixtureBits (s : Raw Nat) : Nat × List Bool :=
  let key := project s
  let ids := List.finRange 7
  (key.1, [key.2.sticky] ++ ids.map key.2.assigned ++ ids.map key.2.pending ++ ids.map key.2.fifo ++ ids.map key.2.acked)

#guard leftFixture.2.val.receipts.fifo != rightFixture.2.val.receipts.fifo
#guard fixtureBits leftFixture = fixtureBits rightFixture
#guard fixtureBits leftAppend = fixtureBits rightAppend
#guard fixtureBits leftFlush = fixtureBits rightFlush
#guard leftAppend.1 = 2 ∧ (project leftAppend).2.assigned 5 = true ∧ (project leftAppend).2.pending 5 = true
#guard leftFlush.1 = 2 ∧ (project leftFlush).2.assigned 0 = true ∧ (project leftFlush).2.pending 0 = false
#guard fits (probeRules.move true) (keySignature probeRules (project leftFixture) (project leftFlush)) = true
#eval [fixtureBits leftFixture, fixtureBits leftAppend, fixtureBits leftFlush]

end TemperatureFactoredProjection

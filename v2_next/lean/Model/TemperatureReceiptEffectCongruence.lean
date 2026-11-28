import Model.TemperatureReceiptEnvelope

/-!
Receipt/token effect congruence for the healthy projection of the original
`tla/TemperatureOutputHandover.tla` (SHA256
a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1).
The active `CompactReceiptView.tla` key (SHA256
85f43d1c3280dd1a3ee76fd36d4347c178888757a4e61598849bac1654ce031c)
retains published/acked/FIFO/pending membership and sticky ACK validity.
The assigned component includes the two separate control-presence bits.

Source operations: Token/Ackable/NewSegment and capacity guards (119–139),
data Publish (277–292), Acknowledge and FlushSuccess (346–377), and the two
control appends (392–412). `TemperatureReceiptEnvelope` establishes the
healthy source projection's invariants. Effect lemmas reason about transitions
on natural-number tokens and seven distinct record identifiers. A data or
control append with the specified ID has the same effect on the compact view;
commits and ACKs use the original projected functions.

Actor guards (owner/publisher program counters, terminal flags and action
eligibility outside the receipt layer), the original data states/counters,
receipt bindings and refusal flags belong to the remaining compact key.
The full action result needs those fields to agree and to be checked separately.
FlushFailure is outside the healthy flags. This result covers only the projected
receipt/token effects, independent of FIFO permutation or absolute token epoch.
-/

namespace TemperatureReceiptEffectCongruence

open TemperatureReceiptEnvelope TemperatureReceiptOrderCongruence

structure SameKey (left right : State) : Prop where
  assigned : ∀ id, id ∈ left.tokens.assigned ↔ id ∈ right.tokens.assigned
  pending : ∀ id, id ∈ left.tokens.pending ↔ id ∈ right.tokens.pending
  fifo : ∀ id, id ∈ left.receipts.fifo ↔ id ∈ right.receipts.fifo
  acked : ∀ id, id ∈ left.receipts.acked ↔ id ∈ right.receipts.acked
  sticky : left.receipts.sticky = right.receipts.sticky

def RawKind (s : State) (id : RecordId) : Nat :=
  if s.tokens.token id = 0 then 0 else if s.tokens.token id ≤ s.tokens.committed then 1 else 2

def CompactKind (s : State) (id : RecordId) : Nat :=
  if id ∈ s.tokens.pending then 2 else if id ∈ s.tokens.assigned then 1 else 0

def CanControlAppend (s : State) : Prop :=
  NewSegment s.tokens = false ∨ ((s.tokens.pending.map s.tokens.token).eraseDups).length < 2

def CanAppend (s : State) : Prop := s.receipts.fifo.length < 2000 ∧ CanControlAppend s

inductive Action where
  | append (id : RecordId) | ack | flush | frame
  deriving Repr, BEq, DecidableEq

def Enabled (s : State) : Action → Prop
  | .append id => id ∉ s.tokens.assigned ∧ (if IsData id then CanAppend s else CanControlAppend s)
  | .ack => True
  | .flush => s.tokens.pending ≠ []
  | .frame => True

instance (s : State) (action : Action) : Decidable (Enabled s action) := by
  cases action <;> unfold Enabled CanAppend CanControlAppend <;> infer_instance

def Apply (s : State) : Action → State
  | .append id => AppendRecord s id
  | .ack => Acknowledge s
  | .flush => Flush s
  | .frame => s

def keyBits (s : State) : List Bool :=
  let membership (ids : List RecordId) := (List.finRange 7).map fun id => decide (id ∈ ids)
  [s.receipts.sticky] ++ membership s.tokens.assigned ++ membership s.tokens.pending ++
    membership s.receipts.fifo ++ membership s.receipts.acked

def actionSamples : List Action := (List.finRange 7).map Action.append ++ [Action.ack, Action.flush, Action.frame]

def agrees (left right : State) (action : Action) : Bool :=
  let first := decide (Enabled left action)
  let second := decide (Enabled right action)
  (first == second) && (!first || keyBits (Apply left action) == keyBits (Apply right action))

def boundedGroups : Std.HashMap (List Bool) (List State) :=
  (reachable 8).foldl (fun acc s => acc.insert (keyBits s) (s :: (acc.get? (keyBits s)).getD [])) {}

def groupAgrees : List State → Bool
  | [] => true
  | first :: rest => rest.all fun other => (actionSamples.all fun action => agrees first other action)

def oneEpoch : State := Acknowledge (Flush (AppendRecord (AppendRecord Init 0) 1))
def twoEpochs : State := Acknowledge (Flush (AppendRecord (Acknowledge (Flush (AppendRecord Init 0))) 1))
def pendingAB : State := AppendRecord (AppendRecord Init 0) 1
def pendingBA : State := AppendRecord (AppendRecord Init 1) 0

#guard boundedGroups.toList.all fun (_, rows) => groupAgrees rows
#guard keyBits oneEpoch == keyBits twoEpochs && oneEpoch.tokens.committed != twoEpochs.tokens.committed
#guard keyBits pendingAB == keyBits pendingBA && pendingAB.receipts.fifo != pendingBA.receipts.fifo
#guard decide (Enabled oneEpoch (.append 0)) == false
#guard (actionSamples.all fun action => agrees pendingAB pendingBA action)
#guard (actionSamples.all fun action => agrees oneEpoch twoEpochs action)
#guard keyBits (AppendRecord Init 5) != keyBits (AppendRecord Init 6)
#guard (Apply pendingAB .flush).tokens.pending.isEmpty
#guard (Apply (Flush pendingAB) .ack).receipts.acked == [0, 1]
#guard (reachable 8).all fun s => (List.finRange 7).all fun id => RawKind s id == CompactKind s id
#eval ((reachable 8).length, boundedGroups.size, actionSamples.length)
#eval [keyBits oneEpoch, keyBits (Apply oneEpoch (.append 5)), keyBits pendingAB, keyBits (Flush pendingAB)]

theorem token_kind_from_membership {s : State} (healthy : Envelope s) (id : RecordId) :
    RawKind s id = CompactKind s id := by
  by_cases pending : id ∈ s.tokens.pending
  · have later := (healthy.tokens.pendingExact id).1 pending
    have nonzero : s.tokens.token id ≠ 0 := by omega
    simp [RawKind, CompactKind, pending, nonzero, Nat.not_le_of_lt later]
  · have earlier : s.tokens.token id ≤ s.tokens.committed :=
      Nat.not_lt.mp (fun h => pending ((healthy.tokens.pendingExact id).2 h))
    by_cases assigned : id ∈ s.tokens.assigned
    · have positive := (healthy.tokens.assignedPositive id).1 assigned
      simp [RawKind, CompactKind, pending, assigned, Nat.ne_of_gt positive, earlier]
    · have zero : s.tokens.token id = 0 := by
        have notPositive : ¬0 < s.tokens.token id := fun positive => assigned ((healthy.tokens.assignedPositive id).2 positive)
        omega
      simp [RawKind, CompactKind, pending, assigned, zero]

theorem new_segment_observable {s : State} (healthy : Envelope s) :
    NewSegment s.tokens = s.tokens.pending.isEmpty := by
  cases pending : s.tokens.pending with
  | nil => simp [NewSegment, pending]
  | cons first rest =>
    obtain ⟨_, used, sealed⟩ := healthy.tokens.activeTail (by simp [pending])
    have bounded := (records_and_fifo_bounded healthy).2.1
    have notFull : ¬1000 ≤ s.tokens.tailUsed := by omega
    simp [NewSegment, pending, notFull, sealed]

theorem pending_uniform {s : State} (healthy : Envelope s) (nonempty : s.tokens.pending ≠ []) :
    0 < s.tokens.tail ∧ ∀ id ∈ s.tokens.pending, s.tokens.token id = s.tokens.tail := by
  have tail := (healthy.tokens.activeTail nonempty).1
  refine ⟨by omega, ?_⟩
  intro id member
  have lower := (healthy.tokens.pendingExact id).1 member
  have upper := healthy.tokens.tokenBound id
  omega

theorem acknowledge_membership {s : State} (healthy : Envelope s) (id : RecordId) :
    (id ∈ (Acknowledge s).receipts.fifo ↔ id ∈ s.receipts.fifo ∧ id ∈ s.tokens.pending) ∧
    (id ∈ (Acknowledge s).receipts.acked ↔ id ∈ s.receipts.acked ∨
      (id ∈ s.receipts.fifo ∧ id ∉ s.tokens.pending)) := by
  by_cases pending : id ∈ s.tokens.pending
  · have later := (healthy.tokens.pendingExact id).1 pending
    have uncommitted : Classified s.tokens.token s.tokens.committed id = false := by
      simp [Classified, Nat.not_le_of_lt later]
    simp [Acknowledge, ReceiptActualAckBatch, RetainedAfterAck, Ackable, List.mem_append, pending, uncommitted]
  · have earlier : s.tokens.token id ≤ s.tokens.committed :=
      Nat.not_lt.mp (fun later => pending ((healthy.tokens.pendingExact id).2 later))
    have committed : Classified s.tokens.token s.tokens.committed id = true := by simp [Classified, earlier]
    simp [Acknowledge, ReceiptActualAckBatch, RetainedAfterAck, Ackable, List.mem_append, pending, committed]

private theorem control_capacity_open {s : State} (healthy : Envelope s) : CanControlAppend s := by
  by_cases empty : s.tokens.pending = []
  · exact Or.inr (by simp [empty])
  · apply Or.inl
    rw [new_segment_observable healthy]
    cases pending : s.tokens.pending with
    | nil => exact False.elim (empty pending)
    | cons first rest => rfl

private theorem append_capacity_open {s : State} (healthy : Envelope s) (id : RecordId) :
    (if IsData id then CanAppend s else CanControlAppend s) := by
  by_cases data : IsData id
  · rw [ite_eq_left data]
    exact ⟨Nat.lt_of_le_of_lt (records_and_fifo_bounded healthy).2.2 (by decide), control_capacity_open healthy⟩
  · rw [ite_eq_right data]
    exact control_capacity_open healthy

private theorem nonempty_from_membership {left right : List RecordId}
    (same : ∀ id, id ∈ left ↔ id ∈ right) (nonempty : left ≠ []) : right ≠ [] := by
  intro empty
  cases members : left with
  | nil => exact nonempty members
  | cons first rest =>
    have l : first ∈ left := by simp [members]
    have r := (same first).mp l
    simp [empty] at r

theorem equivalent_enabled {s t : State} (healthyS : Envelope s) (healthyT : Envelope t)
    (same : SameKey s t) (action : Action) : Enabled s action ↔ Enabled t action := by
  cases action with
  | append id =>
    have readyS := append_capacity_open healthyS id
    have readyT := append_capacity_open healthyT id
    simp [Enabled, readyS, readyT, same.assigned id]
  | ack => rfl
  | flush =>
    exact ⟨nonempty_from_membership same.pending,
           nonempty_from_membership (fun id => (same.pending id).symm)⟩
  | frame => rfl

private theorem flush_projection {s : State} (healthy : Envelope s) (nonempty : s.tokens.pending ≠ []) :
    (Flush s).tokens = {s.tokens with pending := [], committed := s.tokens.tail, sealed := true} := by
  have tail := (healthy.tokens.activeTail nonempty).1
  have result := flush_homogeneous s.tokens.pending s.tokens.token s.tokens.committed s.tokens.tail nonempty
    (pending_uniform healthy nonempty).2 (by omega)
  simp [Flush, FlushTokens, result.1]

theorem same_key_successor {s t : State} (healthyS : Envelope s) (healthyT : Envelope t)
    (same : SameKey s t) (action : Action) (enabled : Enabled s action) :
    SameKey (Apply s action) (Apply t action) := by
  cases action with
  | append id =>
    constructor
    · intro cap
      simp [Apply, AppendRecord, AppendTokens, List.mem_append, same.assigned cap]
    · intro cap
      simp [Apply, AppendRecord, AppendTokens, List.mem_append, same.pending cap]
    · intro cap
      by_cases data : IsData id <;> simp [Apply, AppendRecord, data, List.mem_append, same.fifo cap]
    · intro cap
      by_cases data : IsData id <;> simp [Apply, AppendRecord, data, same.acked cap]
    · by_cases data : IsData id <;> simp [Apply, AppendRecord, data, same.sticky]
  | ack =>
    refine ⟨same.assigned, same.pending, ?_, ?_, ?_⟩
    · intro cap
      change cap ∈ (Acknowledge s).receipts.fifo ↔ cap ∈ (Acknowledge t).receipts.fifo
      rw [(acknowledge_membership healthyS cap).1, (acknowledge_membership healthyT cap).1,
          same.fifo cap, same.pending cap]
    · intro cap
      change cap ∈ (Acknowledge s).receipts.acked ↔ cap ∈ (Acknowledge t).receipts.acked
      rw [(acknowledge_membership healthyS cap).2, (acknowledge_membership healthyT cap).2,
          same.fifo cap, same.pending cap, same.acked cap]
    · have checkS := (step_preserves_envelope (.ack s) healthyS).receipts.sticky
      have checkT := (step_preserves_envelope (.ack t) healthyT).receipts.sticky
      exact checkS.trans checkT.symm
  | flush =>
    have enabledT := (equivalent_enabled healthyS healthyT same .flush).1 enabled
    have projS := flush_projection healthyS enabled
    have projT := flush_projection healthyT enabledT
    refine ⟨?_, ?_, same.fifo, same.acked, same.sticky⟩
    · intro cap
      change cap ∈ (Flush s).tokens.assigned ↔ cap ∈ (Flush t).tokens.assigned
      rw [projS, projT]
      exact same.assigned cap
    · intro cap
      change cap ∈ (Flush s).tokens.pending ↔ cap ∈ (Flush t).tokens.pending
      rw [projS, projT]
  | frame => exact same

theorem enabled_label_is_projected_step {s : State} (action : Action) (enabled : Enabled s action) :
    Step s (Apply s action) := by
  cases action with
  | append id =>
    have fresh := enabled.1
    by_cases data : IsData id
    · exact .publish s id data fresh
    · have bound := id.isLt
      have notData : ¬ id.val < 5 := data
      have controls : id.val = 5 ∨ id.val = 6 := by omega
      rcases controls with stop | summary
      · have idStop : id = (5 : RecordId) := Fin.ext stop
        subst id
        exact .stop s fresh
      · have idSummary : id = (6 : RecordId) := Fin.ext summary
        subst id
        exact .summary s fresh
  | ack => exact .ack s
  | flush => exact .flush s enabled
  | frame => exact .frame s

theorem same_key_token_class {s t : State} (healthyS : Envelope s) (healthyT : Envelope t)
    (same : SameKey s t) (id : RecordId) : RawKind s id = RawKind t id := by
  rw [token_kind_from_membership healthyS, token_kind_from_membership healthyT]
  simp [CompactKind, same.pending id, same.assigned id]

end TemperatureReceiptEffectCongruence

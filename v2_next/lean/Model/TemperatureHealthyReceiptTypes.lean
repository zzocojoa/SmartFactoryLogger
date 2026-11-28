import Model.TemperatureReceiptEffectCongruence

/-!
Receipt field validity for the exact healthy direct5 configuration. Source
`tla/TemperatureOutputHandover.tla` SHA256
a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1.
`direct5.cfg` SHA256
095fa36476114e17654ee606b1ccf7770139f0fb85bed356a0c0b624b20110f5.
The checked `HealthyReceiptView.tla` and `CheckedReceiptView.tla` full input
SHA256s are 7725af84e0f845fb4a4717607bd0b5f93f9fd06b26f89d61c5f61009e720edaf
and fc47323f43dfdc69ad07b4b8f34f34ccaf7113dd7321c7de28ea8f662de578cb.

Init, data and control append, ACK, successful flush, and all projected frame
steps are supplied by `TemperatureReceiptEnvelope` (157–178, 277–291,
346–377, 392–412). This module connects their invariants to the receipt parts
of `CandidateDomain`, `NormalizedFieldTypes`, `ReceiptOwnership` (496–502),
`MatchingCommit` (509), `Confirm` (424) and `TerminalDurable` (520).

Projected IDs 0..4 are the five original caps, 5 is stop and 6 is summary.
Types use nonnegative mathematical `Nat` as in these TLA+ actions. Every
unrepresented recovery cap has token zero, and does not appear in sequences
or sets, by the separate healthy-source correspondence premise. Refusal and
failure flags, actual record identity apart from the ID, actor states, and
e.reported are carried outside this projection. Actual terminal entry still
needs its control-flow proof. The theorem here factors the token comparisons
and does not infer a terminal condition from an arbitrary receipt state.
-/

namespace TemperatureHealthyReceiptTypes

open TemperatureReceiptEnvelope TemperatureReceiptOrderCongruence
open TemperatureReceiptEffectCongruence (pending_uniform)

def NormalizedFieldTypes (s : State) : Prop :=
  (∀ id, s.tokens.token id ≤ 12) ∧ s.tokens.committed ≤ 12 ∧
  1 ≤ s.tokens.next ∧ s.tokens.next ≤ 13 ∧ s.tokens.tail ≤ 12 ∧
  s.tokens.tailUsed ≤ 1000

def Published (s : State) (id : RecordId) : Prop :=
  IsData id ∧ id ∈ s.tokens.assigned

def PendingTokens (s : State) : List Nat :=
  (s.tokens.pending.map s.tokens.token).eraseDups

def ReceiptOwnership (s : State) : Prop :=
  s.receipts.fifo.length ≤ 2000 ∧ s.receipts.fifo.Nodup ∧
  (∀ id, Published s id ↔ id ∈ s.receipts.acked ∨ id ∈ s.receipts.fifo) ∧
  (∀ id ∈ s.receipts.acked, id ∉ s.receipts.fifo) ∧
  s.receipts.sticky = true ∧ s.receipts.expected = s.receipts.fifo ∧
  (∀ id ∈ s.tokens.pending, IsData id → id ∈ s.receipts.fifo) ∧
  (PendingTokens s).length ≤ 2

def RawSummaryCommitted (s : State) : Prop :=
  0 < s.tokens.token 6 ∧ s.tokens.token 6 ≤ s.tokens.committed

def ViewSummaryCommitted (s : State) : Prop :=
  (6 : RecordId) ∈ s.tokens.assigned ∧ (6 : RecordId) ∉ s.tokens.pending

def RawTerminalDurable (s : State) (terminal : Bool) : Prop :=
  terminal = true → 0 < s.tokens.token 5 ∧ RawSummaryCommitted s

def ViewTerminalDurable (s : State) (terminal : Bool) : Prop :=
  terminal = true → (5 : RecordId) ∈ s.tokens.assigned ∧ ViewSummaryCommitted s

def RawMatchingToken (s : State) : Prop :=
  ∀ id ∈ s.receipts.acked, s.tokens.token id ≤ s.tokens.committed

def ViewMatchingToken (s : State) : Prop :=
  ∀ id ∈ s.receipts.acked, id ∉ s.tokens.pending

instance (s : State) : Decidable (NormalizedFieldTypes s) := by
  unfold NormalizedFieldTypes
  infer_instance

instance (s : State) : Decidable (ReceiptOwnership s) := by
  unfold ReceiptOwnership Published
  infer_instance

instance (s : State) (terminal : Bool) : Decidable (RawTerminalDurable s terminal) := by
  unfold RawTerminalDurable RawSummaryCommitted
  infer_instance

instance (s : State) (terminal : Bool) : Decidable (ViewTerminalDurable s terminal) := by
  unfold ViewTerminalDurable ViewSummaryCommitted
  infer_instance

instance (s : State) : Decidable (RawMatchingToken s) := by
  unfold RawMatchingToken
  infer_instance

instance (s : State) : Decidable (ViewMatchingToken s) := by
  unfold ViewMatchingToken
  infer_instance

def CheckTailUsed (s : State) : Bool := decide (s.tokens.tailUsed ≤ 7)

def MaxEpochs : State := (List.finRange 7).foldl (fun s id => Flush (AppendRecord s id)) Init

def sample : List State := reachable 8 ++ [boundary, Flush boundary, Acknowledge (Flush boundary), MaxEpochs]

-- Bounded all-step fixture search uses the two originals/two controls from
-- Envelope. The explicit seven-ID vectors exercise width and epoch endpoints.
#guard sample.all fun s => CheckTailUsed s && decide (NormalizedFieldTypes s) && decide (ReceiptOwnership s)
#guard sample.all fun s => decide (RawTerminalDurable s true) == decide (ViewTerminalDurable s true)
#guard sample.all fun s => decide (RawMatchingToken s) == decide (ViewMatchingToken s)
#guard boundary.tokens.tailUsed == 7 && (PendingTokens boundary) == [1]
#guard (Flush boundary).tokens.tailUsed == 7 && (PendingTokens (Flush boundary)) == []
#guard MaxEpochs.tokens.committed == 7 && MaxEpochs.tokens.next == 8 && MaxEpochs.tokens.tailUsed == 1
#guard !(CheckTailUsed {boundary with tokens := {boundary.tokens with tailUsed := 8}})
#guard decide (RawTerminalDurable boundary true) == false
#guard decide (RawTerminalDurable (Flush boundary) true) == true
#guard !(decide (RawMatchingToken {boundary with receipts := {boundary.receipts with acked := [0]}}))
#eval (sample.length, [signature Init, signature boundary, signature (Flush boundary), signature MaxEpochs])

theorem tail_used_step {s t : State} (healthy : Envelope s) (bound : s.tokens.tailUsed ≤ 7)
    (step : Step s t) : CheckTailUsed t = true := by
  have appendBound (id : RecordId) (fresh : id ∉ s.tokens.assigned) :
      CheckTailUsed (AppendRecord s id) = true := by
    have next := append_token_envelope healthy.tokens id fresh
    have nonempty : (AppendTokens s.tokens id).pending ≠ [] := by simp [AppendTokens]
    have used := (next.activeTail nonempty).2.1
    have subset : (AppendTokens s.tokens id).pending ⊆ List.finRange 7 :=
      fun {_} _ => List.mem_finRange _
    have length : (AppendTokens s.tokens id).pending.length ≤ 7 := by
      simpa using next.pendingUnique.length_le_of_subset subset
    simp [CheckTailUsed, AppendRecord, used, length]
  cases step with
  | publish id _ fresh => exact appendBound id fresh
  | stop fresh => exact appendBound 5 fresh
  | summary fresh => exact appendBound 6 fresh
  | ack => exact decide_eq_true bound
  | flush _ =>
    unfold CheckTailUsed Flush FlushTokens
    split <;> simpa using bound
  | frame => simpa [CheckTailUsed] using bound

theorem tail_used_on_trace (run : Nat → State) (init : run 0 = Init)
    (step : ∀ n, Step (run n) (run (n + 1))) (n : Nat) : (run n).tokens.tailUsed ≤ 7 := by
  induction n with
  | zero => simp [init, Init]
  | succ n ih => exact of_decide_eq_true (tail_used_step (finite_trace_envelope run init step n) ih (step n))

theorem normalized_field_types {s : State} (envelope : Envelope s) (width : s.tokens.tailUsed ≤ 7) :
    NormalizedFieldTypes s := by
  have tail : s.tokens.tail ≤ 7 :=
    Nat.le_trans envelope.tokens.tailBudget (records_and_fifo_bounded envelope).1
  have committed : s.tokens.committed ≤ s.tokens.tail := by
    by_cases empty : s.tokens.pending = []
    · exact Nat.le_of_eq (envelope.tokens.emptyTail empty).symm
    · have active := (envelope.tokens.activeTail empty).1
      omega
  have next := envelope.tokens.nextContiguous
  exact ⟨fun id => Nat.le_trans (envelope.tokens.tokenBound id) (by omega), by omega,
    by omega, by omega, by omega, by omega⟩

theorem pending_token_count {s : State} (envelope : Envelope s) : (PendingTokens s).length ≤ 1 := by
  cases pending : s.tokens.pending with
  | nil => simp [PendingTokens, pending]
  | cons first rest =>
    have tokens := (pending_uniform envelope (by simp [pending])).2
    have firstToken : s.tokens.token first = s.tokens.tail := tokens first (by simp [pending])
    unfold PendingTokens
    rw [pending, List.map_cons, List.eraseDups_cons]
    have none : (List.map s.tokens.token rest).filter (fun b => !b == s.tokens.token first) = [] := by
      apply List.filter_eq_nil_iff.mpr
      intro b member
      obtain ⟨id, idMember, rfl⟩ := List.mem_map.mp member
      have same := tokens id (by simp [pending, idMember])
      simp [same, firstToken]
    rw [none]
    simp

theorem receipt_ownership {s : State} (envelope : Envelope s) : ReceiptOwnership s := by
  have fifo := (records_and_fifo_bounded envelope).2.2
  have pending := pending_token_count envelope
  refine ⟨by omega, envelope.receipts.fifoUnique, ?_, ?_, envelope.receipts.sticky,
    envelope.receipts.order, ?_, by omega⟩
  · intro id
    exact ⟨fun h => (envelope.receipts.accounted id h.2 h.1).symm,
      fun h => envelope.receipts.registered id h.symm⟩
  · intro id acked queued
    exact envelope.receipts.disjoint id queued acked
  · intro id member data
    have future := (envelope.tokens.pendingExact id).1 member
    have issued := (envelope.tokens.assignedPositive id).2 (by omega)
    rcases envelope.receipts.accounted id issued data with queued | acked
    · exact queued
    · have committed := envelope.receipts.ackedCommitted id acked
      omega

theorem cap_is_published_iff_positive {s : State} (envelope : Envelope s) {id : RecordId} (data : IsData id) :
    Published s id ↔ 0 < s.tokens.token id := by
  simp [Published, data, envelope.tokens.assignedPositive id]

theorem committed_iff_not_pending {s : State} (envelope : Envelope s) (id : RecordId) :
    s.tokens.token id ≤ s.tokens.committed ↔ id ∉ s.tokens.pending := by
  rw [envelope.tokens.pendingExact id]
  exact Nat.not_lt.symm

theorem summary_committed_factors {s : State} (envelope : Envelope s) :
    RawSummaryCommitted s ↔ ViewSummaryCommitted s := by
  simp only [RawSummaryCommitted, ViewSummaryCommitted, ← envelope.tokens.assignedPositive,
    committed_iff_not_pending envelope]

theorem terminal_durable_factors {s : State} (envelope : Envelope s) (terminal : Bool) :
    RawTerminalDurable s terminal ↔ ViewTerminalDurable s terminal := by
  simp only [RawTerminalDurable, ViewTerminalDurable, ← envelope.tokens.assignedPositive,
    summary_committed_factors envelope]

theorem matching_token_factors {s : State} (envelope : Envelope s) :
    (RawMatchingToken s ↔ ViewMatchingToken s) ∧ RawMatchingToken s := by
  exact ⟨by simp only [RawMatchingToken, ViewMatchingToken, committed_iff_not_pending envelope],
    envelope.receipts.ackedCommitted⟩

theorem ackable_factors {s : State} (envelope : Envelope s) (id : RecordId) :
    (id ∈ s.receipts.fifo ∧ s.tokens.token id ≤ s.tokens.committed) ↔
      (id ∈ s.receipts.fifo ∧ id ∉ s.tokens.pending) := by
  rw [committed_iff_not_pending envelope id]

theorem receipt_prefix_indices {s : State} (envelope : Envelope s)
    (i j : Nat) (inOrder : i < j) (iIn : i < s.receipts.fifo.length)
    (jIn : j < s.receipts.fifo.length) :
    s.tokens.committed < s.tokens.token s.receipts.fifo[i] →
      s.tokens.committed < s.tokens.token s.receipts.fifo[j] := by
  obtain ⟨ready, waiting, shape, readyYes, waitingNo⟩ := envelope.receipts.prefixOrdered
  let ordered := fun x y => s.tokens.committed < s.tokens.token x → s.tokens.committed < s.tokens.token y
  have readyCommitted (id : RecordId) (member : id ∈ ready) : s.tokens.token id ≤ s.tokens.committed :=
    of_decide_eq_true (readyYes id member)
  have waitingFuture (id : RecordId) (member : id ∈ waiting) : s.tokens.committed < s.tokens.token id :=
    Nat.lt_of_not_ge (of_decide_eq_false (waitingNo id member))
  have pairwise : List.Pairwise ordered s.receipts.fifo := by
    rw [shape, List.pairwise_append]
    refine ⟨List.pairwise_iff_getElem.mpr ?_, List.pairwise_iff_getElem.mpr ?_, ?_⟩
    · intro l r lIn rIn lt future
      exact False.elim (Nat.not_lt_of_ge (readyCommitted ready[l] (List.getElem_mem lIn)) future)
    · intro l r lIn rIn lt _
      exact waitingFuture waiting[r] (List.getElem_mem rIn)
    · intro l lIn r rIn _
      exact waitingFuture r rIn
  exact List.pairwise_iff_getElem.mp pairwise i j iIn jIn inOrder

end TemperatureHealthyReceiptTypes

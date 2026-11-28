import Model.ReceiptHistoryProjection

/-!
Local receipt-order congruence for the pinned `TemperatureOutputHandover.tla`
(SHA256 a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1).
`SeqSet`, `Ackable`, `ReceiptExpectedAppend`, `ReceiptPendingAfter`,
`ReceiptChecked` and the actual `SelectSeq` batch are at 113 and 119–139.
`Publish`, `Acknowledge`, and `FlushSuccess` are at 277–292, 346–357 and 371–377.
The actual ACK batch is a stable filter of the actual FIFO, never of expectedOrder.
The TLA+ piecewise oracle operations are proved equivalent here to the existing
`ReceiptHistoryProjection` Lean definitions.

For an ACK, the premises are actual FIFO = expected order, sticky check true,
distinct FIFO IDs and a committed prefix followed by an uncommitted suffix.
`classified` means the record token is at most the committed threshold. For an
append, the ID is fresh, its token is still uncommitted, and classification of
old entries is unchanged. For FlushSuccess, pending records share one positive
token above the old threshold. FIFO classification becomes all committed when
every uncommitted FIFO entry is represented in pending. This last coverage and
the premises that enable any source action are obligations of the source proof.

Lists are arbitrary finite lists of IDs. Tokens are nonnegative mathematical
natural numbers, as in the original bounded instances. This file proves local
list/set consequences, not full-state reachability, liveness, quotient
equivalence, disk durability or production Python correspondence.
-/

namespace TemperatureReceiptOrderCongruence

set_option maxRecDepth 10000

universe u
variable {α : Type u}

def Ackable [DecidableEq α] (fifo : List α) (classified : α → Bool) (cap : α) : Bool :=
  decide (cap ∈ fifo) && classified cap

def ReceiptActualAckBatch [DecidableEq α] (fifo : List α) (classified : α → Bool) : List α :=
  fifo.filter (Ackable fifo classified)

def RetainedAfterAck [DecidableEq α] (fifo : List α) (classified : α → Bool) : List α :=
  fifo.filter (fun cap => !(Ackable fifo classified cap))

def ReceiptPendingAfter (expected batch : List α) : List α :=
  if batch.isEmpty then expected
  else if expected.length ≤ batch.length then []
  else expected.drop batch.length

def ReceiptChecked [DecidableEq α] (sticky : Bool) (expected batch : List α) : Bool :=
  if batch.isEmpty then sticky
  else if expected.length < batch.length then false
  else sticky && decide (batch = expected.take batch.length)

def ReceiptExpectedAppend (expected : List α) (cap : α) : List α := expected ++ [cap]

def PrefixPartition (classified : α → Bool) (fifo : List α) : Prop :=
  ∃ prefixRows suffixRows, fifo = prefixRows ++ suffixRows ∧
    (∀ c ∈ prefixRows, classified c = true) ∧ (∀ c ∈ suffixRows, classified c = false)

def Classified (token : α → Nat) (committed : Nat) (cap : α) : Bool :=
  decide (token cap ≤ committed)

def FlushSuccess (pending : List α) (token : α → Nat) : Option (List α × Nat) :=
  match pending with
  | [] => none
  | head :: _ => some (pending.filter (fun cap => decide (token cap ≠ token head)), token head)

def words (alphabet : List Nat) : Nat → List (List Nat)
  | 0 => [[]]
  | n + 1 => [] :: (words alphabet n).flatMap fun suffix => alphabet.map (· :: suffix)

def samples : List (List Nat) := (words [1, 3, 5, 7, 9] 5).filter (fun rows => decide rows.Nodup)

def ackCases : List (List Nat × Nat) :=
  samples.flatMap fun fifo => (List.range (fifo.length + 1)).map fun n => (fifo, n)

def classifyPrefix (fifo : List Nat) (count : Nat) : Nat → Bool :=
  fun cap => decide (cap ∈ fifo.take count)

def ackCaseOK (fifo : List Nat) (count : Nat) : Bool :=
  let classified := classifyPrefix fifo count
  let batch := ReceiptActualAckBatch fifo classified
  (batch == fifo.take count) && (RetainedAfterAck fifo classified == fifo.drop count) &&
    ReceiptChecked true fifo batch && (ReceiptPendingAfter fifo batch == fifo.drop count)

def appendCases : List (List Nat × Nat × Nat) :=
  ackCases.flatMap fun (fifo, count) =>
    ([1, 3, 5, 7, 9].filter fun c => decide (c ∉ fifo)).map fun cap => (fifo, count, cap)

def appendCaseOK (fifo : List Nat) (count cap : Nat) : Bool :=
  let grown := ReceiptExpectedAppend fifo cap
  let classified := classifyPrefix fifo count
  (ReceiptActualAckBatch grown classified == fifo.take count) &&
    (RetainedAfterAck grown classified == fifo.drop count ++ [cap]) &&
    (decide grown.Nodup)

#guard samples.length == 326
#guard ackCases.length == 1631
#guard ackCases.all fun (fifo, count) => ackCaseOK fifo count
#guard appendCases.all fun (fifo, count, cap) => appendCaseOK fifo count cap
#guard samples.all fun pending =>
  pending.isEmpty || FlushSuccess pending (fun _ => 4) == some ([], 4)
#guard ackCases.contains ([9,7,5,3,1], 0) && ackCases.contains ([9,7,5,3,1], 5)
#guard ackCases.contains ([9,1,5,3,7], 2) && appendCases.contains ([9,1,5,3], 2, 7)
#guard !(ReceiptChecked true ([1,3,5] : List Nat) [1,5])
#guard !(ReceiptChecked true ([1,3] : List Nat) [3,1])
#guard !(ReceiptChecked false ([1,3] : List Nat) [1])
#guard !(ReceiptChecked true ([1] : List Nat) [1,3])
#guard FlushSuccess [3,1,5] (fun c => c) == some ([1,5], 3)
#eval (samples.length, ackCases.length, appendCases.length)

def ackVector (name : String) (fifo expected yes : List Nat) (sticky : Bool) : String :=
  let classified := fun c => decide (c ∈ yes)
  let batch := ReceiptActualAckBatch fifo classified
  "VECTOR " ++ (Lean.Json.mkObj [
    ("kind", Lean.toJson "ack"), ("name", Lean.toJson name), ("fifo", Lean.toJson fifo),
    ("expected", Lean.toJson expected), ("yes", Lean.toJson yes), ("sticky", Lean.toJson sticky),
    ("batch", Lean.toJson batch), ("retained", Lean.toJson (RetainedAfterAck fifo classified)),
    ("checked", Lean.toJson (ReceiptChecked sticky expected batch)),
    ("next_expected", Lean.toJson (ReceiptPendingAfter expected batch))]).compress

def flushVector (name : String) (pending : List Nat) (uniform : Option Nat) : String :=
  "VECTOR " ++ (Lean.Json.mkObj [
    ("kind", Lean.toJson "flush"), ("name", Lean.toJson name), ("pending", Lean.toJson pending),
    ("uniform", Lean.toJson uniform),
    ("flush", Lean.toJson (FlushSuccess pending (fun c => uniform.getD c)))]).compress

#eval IO.println (ackVector "empty" [] [] [] true)
#eval IO.println (ackVector "all_ready" [9,1,5] [9,1,5] [1,5,9] true)
#eval IO.println (ackVector "none_ready" [9,1,5] [9,1,5] [] true)
#eval IO.println (ackVector "mixed_prefix" [9,1,5,3,7] [9,1,5,3,7] [9,1] true)
#eval IO.println (ackVector "wrong_order" [3,1] [1,3] [1,3] true)
#eval IO.println (ackVector "hole" [1,3,5] [1,3,5] [1,5] true)
#eval IO.println (ackVector "prior_false" [3,1] [3,1] [3] false)
#eval IO.println (ackVector "overlong" [3,1] [3] [3,1] true)
#eval IO.println (flushVector "empty" [] (some 4))
#eval IO.println (flushVector "uniform" [3,1,5] (some 4))
#eval IO.println (flushVector "same_tokens_other_head" [1,5,3] (some 4))
#eval IO.println (flushVector "mixed" [3,1,5] none)

theorem pending_matches_drop (expected batch : List α) :
    ReceiptPendingAfter expected batch = ReceiptHistoryProjection.pendingAfter expected batch := by
  cases batch <;> simp [ReceiptPendingAfter, ReceiptHistoryProjection.pendingAfter]

theorem checked_matches_oracle [DecidableEq α] (sticky : Bool) (expected batch : List α) :
    ReceiptChecked sticky expected batch = ReceiptHistoryProjection.checked sticky expected batch := by
  cases batch with
  | nil => simp [ReceiptChecked, ReceiptHistoryProjection.checked, ReceiptHistoryProjection.prefixOK]
  | cons first rest =>
    by_cases overlong : expected.length < rest.length + 1
    · have notWithin : ¬rest.length + 1 ≤ expected.length := by omega
      simp [ReceiptChecked, ReceiptHistoryProjection.checked, ReceiptHistoryProjection.prefixOK, overlong, notWithin]
    · have within : rest.length + 1 ≤ expected.length := by omega
      simp [ReceiptChecked, ReceiptHistoryProjection.checked, ReceiptHistoryProjection.prefixOK, overlong, within]

private theorem actual_ack_filter [DecidableEq α] (fifo : List α) (classified : α → Bool) :
    ReceiptActualAckBatch fifo classified = fifo.filter classified := by
  apply List.filter_congr
  intro c member
  simp [Ackable, member]

private theorem retained_filter [DecidableEq α] (fifo : List α) (classified : α → Bool) :
    RetainedAfterAck fifo classified = fifo.filter (fun c => !classified c) := by
  apply List.filter_congr
  intro c member
  simp [Ackable, member]

private theorem retained_membership [DecidableEq α] (fifo : List α) (classified : α → Bool) (cap : α) :
    cap ∈ RetainedAfterAck fifo classified ↔ cap ∈ fifo ∧ classified cap = false := by
  rw [retained_filter, List.mem_filter]
  simp

theorem ack_prefix_congruence [DecidableEq α] (fifo expected : List α) (classified : α → Bool)
    (equalOrder : expected = fifo) (unique : fifo.Nodup) (ordered : PrefixPartition classified fifo) :
    let batch := ReceiptActualAckBatch fifo classified
    let retained := RetainedAfterAck fifo classified
    batch = expected.take batch.length ∧ ReceiptChecked true expected batch = true ∧
      ReceiptPendingAfter expected batch = retained ∧ retained.Nodup ∧
      (∀ cap, cap ∈ retained ↔ cap ∈ fifo ∧ classified cap = false) := by
  subst expected
  obtain ⟨ready, pending, shape, readyYes, pendingNo⟩ := ordered
  have readySelected : ready.filter classified = ready := List.filter_eq_self.mpr readyYes
  have pendingNotSelected : pending.filter classified = [] :=
    List.filter_eq_nil_iff.mpr (fun c hc => by simp [pendingNo c hc])
  have readyNotRetained : ready.filter (fun c => !classified c) = [] :=
    List.filter_eq_nil_iff.mpr (fun c hc => by simp [readyYes c hc])
  have pendingRetained : pending.filter (fun c => !classified c) = pending :=
    List.filter_eq_self.mpr (fun c hc => by simp [pendingNo c hc])
  have batch : ReceiptActualAckBatch fifo classified = ready := by
    rw [actual_ack_filter, shape, List.filter_append, readySelected, pendingNotSelected, List.append_nil]
  have retained : RetainedAfterAck fifo classified = pending := by
    rw [retained_filter, shape, List.filter_append, readyNotRetained, pendingRetained, List.nil_append]
  obtain ⟨prefixOK, expectedTail⟩ := (ReceiptHistoryProjection.split_ack_iff fifo ready pending).mp shape
  have check : ReceiptChecked true fifo ready = true := by
    rw [checked_matches_oracle]
    simp [ReceiptHistoryProjection.checked, prefixOK]
  have pendingUnique : pending.Nodup := (List.nodup_append.mp (shape ▸ unique)).2.1
  simp only [batch, retained]
  refine ⟨prefixOK.2, check, ?_, pendingUnique, ?_⟩
  · rw [pending_matches_drop, expectedTail]
  · intro cap
    simpa only [retained] using retained_membership fifo classified cap

theorem append_preserves_prefix [DecidableEq α] (fifo expected : List α) (before after : α → Bool) (new : α)
    (equalOrder : expected = fifo) (unique : fifo.Nodup) (ordered : PrefixPartition before fifo)
    (fresh : new ∉ fifo) (uncommitted : after new = false)
    (stable : ∀ cap ∈ fifo, after cap = before cap) :
    ReceiptExpectedAppend expected new = fifo ++ [new] ∧ (fifo ++ [new]).Nodup ∧
      PrefixPartition after (fifo ++ [new]) ∧
      (∀ cap, cap ∈ RetainedAfterAck (fifo ++ [new]) after ↔
        (cap ∈ fifo ∧ before cap = false) ∨ cap = new) := by
  subst expected
  obtain ⟨ready, pending, shape, readyYes, pendingNo⟩ := ordered
  have allReady (cap : α) (hc : cap ∈ ready) : cap ∈ fifo := shape.symm ▸ List.mem_append_left _ hc
  have allPending (cap : α) (hc : cap ∈ pending) : cap ∈ fifo := shape.symm ▸ List.mem_append_right _ hc
  refine ⟨rfl, ?_, ?_, ?_⟩
  · apply List.nodup_append.mpr
    refine ⟨unique, by simp, fun cap member candidate singleton equal => ?_⟩
    have same : cap = new := equal.trans (List.mem_singleton.mp singleton)
    exact fresh (same ▸ member)
  · refine ⟨ready, pending ++ [new], ?_, ?_, ?_⟩
    · rw [shape, List.append_assoc]
    · exact fun cap hc => (stable cap (allReady cap hc)).trans (readyYes cap hc)
    · intro cap hc
      rcases List.mem_append.mp hc with previous | singleton
      · exact (stable cap (allPending cap previous)).trans (pendingNo cap previous)
      · exact (List.mem_singleton.mp singleton).symm ▸ uncommitted
  · intro cap
    rw [retained_membership, List.mem_append]
    constructor
    · rintro ⟨prior | added, h⟩
      · exact Or.inl ⟨prior, (stable cap prior).symm.trans h⟩
      · exact Or.inr (List.mem_singleton.mp added)
    · rintro (⟨prior, h⟩ | rfl)
      · exact ⟨Or.inl prior, (stable cap prior).trans h⟩
      · exact ⟨Or.inr (by simp), uncommitted⟩

theorem flush_homogeneous (pending : List α) (token : α → Nat) (oldCommitted shared : Nat)
    (nonempty : pending ≠ []) (uniform : ∀ cap ∈ pending, token cap = shared)
    (uncommitted : oldCommitted < shared) :
    FlushSuccess pending token = some ([], shared) ∧ 0 < shared ∧
      (∀ cap ∈ pending, Classified token oldCommitted cap = false ∧ Classified token shared cap = true) := by
  cases pending with
  | nil => exact False.elim (nonempty rfl)
  | cons first rest =>
    have headToken := uniform first (by simp)
    have removed : (first :: rest).filter (fun cap => decide (token cap ≠ token first)) = [] := by
      apply List.filter_eq_nil_iff.mpr
      intro cap member
      simp [uniform cap member, headToken]
    refine ⟨?_, by omega, ?_⟩
    · change some ((first :: rest).filter (fun cap => decide (token cap ≠ token first)), token first) = some ([], shared)
      rw [removed, headToken]
    · intro cap member
      simp [Classified, uniform cap member, Nat.not_le_of_lt uncommitted]

theorem flush_ignores_order {pending reordered : List α} (token : α → Nat) (oldCommitted shared : Nat)
    (sameRecords : pending.Perm reordered) (nonempty : pending ≠ [])
    (uniform : ∀ cap ∈ pending, token cap = shared) (uncommitted : oldCommitted < shared) :
    FlushSuccess pending token = FlushSuccess reordered token := by
  have otherNonempty : reordered ≠ [] := by
    intro empty
    have len := sameRecords.length_eq
    rw [empty] at len
    exact nonempty (List.length_eq_zero_iff.mp len)
  have otherUniform : ∀ cap ∈ reordered, token cap = shared :=
    fun cap member => uniform cap (sameRecords.mem_iff.mpr member)
  exact (flush_homogeneous pending token oldCommitted shared nonempty uniform uncommitted).1.trans
    (flush_homogeneous reordered token oldCommitted shared otherNonempty otherUniform uncommitted).1.symm

theorem flush_covers_uncommitted_fifo (fifo pending : List α) (token : α → Nat) (oldCommitted shared : Nat)
    (uniform : ∀ cap ∈ pending, token cap = shared) (uncommitted : oldCommitted < shared)
    (covered : ∀ cap ∈ fifo, oldCommitted < token cap → cap ∈ pending) :
    ∀ cap ∈ fifo, Classified token shared cap = true := by
  intro cap member
  by_cases later : oldCommitted < token cap
  · simp [Classified, uniform cap (covered cap member later)]
  · have monotone : token cap ≤ shared := by omega
    simp [Classified, monotone]

end TemperatureReceiptOrderCongruence

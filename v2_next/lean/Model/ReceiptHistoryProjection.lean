import Lean
/-!
Model-representation proof only; no production Python implementation is claimed.
Sources read in full: frozen tla/TemperatureOutputHandover.tla R4,
especially Init:137-156, Publish:252-267, Acknowledge:323-333,
ReceiptOwnership:474-481; and the external state-space-reduction-review-r4.md.
R4 model SHA256 ef30120b07efb453092f6bf8a0a641602086a00a89fe87663c8fcfae6407ffb3.
P=e.pubOrder, A=e.ackOrder, F=actual FIFO. Candidate Q is independent expected
outstanding order; B is a sticky prior ACK-prefix check. The actual ordered ACK
batch J is supplied from implementation state, never derived from oracle Q.
List lengths are unbounded Nat, with total take/drop for every finite list.
Proofs are generic in element type; executable probes instantiate Nat.
Assumption for one-step safety equivalence: the previous represented state has
P=A++Q and B=true. No global equivalence for already-invalid arbitrary faults,
no liveness/fairness/whole-protocol or production storage proof is asserted.
The extra actualF argument of publishExpected is ignored by the oracle and lets
the independence requirement be checked explicitly, including copy-oracle faults.
No ghost here is used to enable/disable a core transition.
Budget: total600s; individual selected checker/mutation invocation<=120s.
Parent performs the later whole-project audit and actual TLA-vector mapping.
-/
namespace ReceiptHistoryProjection

set_option maxRecDepth 10000
set_option maxHeartbeats 2000000

universe u
variable {α : Type u}

def represented (p a q : List α) : Prop := p = a ++ q
def oldSafe (p a f : List α) : Prop := p = a ++ f
def projectedSafe (b : Bool) (q f : List α) : Prop := b = true ∧ q = f
instance (p a q : List α) [DecidableEq α] : Decidable (represented p a q) := by
  unfold represented; infer_instance
instance (p a f : List α) [DecidableEq α] : Decidable (oldSafe p a f) := by
  unfold oldSafe; infer_instance
instance (b : Bool) (q f : List α) [DecidableEq α] : Decidable (projectedSafe b q f) := by
  unfold projectedSafe; infer_instance

def prefixOK (q j : List α) : Prop := j.length ≤ q.length ∧ j = q.take j.length
instance (q j : List α) [DecidableEq α] : Decidable (prefixOK q j) := by
  unfold prefixOK; infer_instance

/-- Independent Publish oracle; actual FIFO cannot supply its order. -/
def publishExpected (q _actualF : List α) (c : α) : List α := q ++ [c]
/-- Total suffix update; an overlong batch does not remove the transition. -/
def pendingAfter (q j : List α) : List α := q.drop j.length
/-- Sticky order/length check; the caller supplies the actual ordered batch. -/
def checked [DecidableEq α] (b : Bool) (q j : List α) : Bool := b && decide (prefixOK q j)

theorem initial_projection : represented ([] : List α) [] [] ∧ projectedSafe true ([] : List α) [] := by
  simp [represented, projectedSafe]

theorem invariant_equivalence (p a q f : List α) (h : represented p a q) :
    oldSafe p a f ↔ projectedSafe true q f := by
  change p = a ++ q at h
  change (p = a ++ f) ↔ (true = true ∧ q = f)
  constructor
  · intro hs
    exact ⟨rfl, List.append_cancel_left (h.symm.trans hs)⟩
  · intro hs
    simpa [hs.2] using h

theorem publish_preserves (p a q actualF : List α) (c : α) (h : represented p a q) :
    represented (p ++ [c]) a (publishExpected q actualF c) := by
  change p = a ++ q at h
  change p ++ [c] = a ++ (q ++ [c])
  rw [h, List.append_assoc]

theorem split_ack_iff (q j f : List α) :
    q = j ++ f ↔ prefixOK q j ∧ pendingAfter q j = f := by
  constructor
  · intro h
    subst q
    simp [prefixOK, pendingAfter]
  · intro h
    rcases h with ⟨⟨_, hp⟩, hd⟩
    change q.drop j.length = f at hd
    calc
      q = q.take j.length ++ q.drop j.length := (List.take_append_drop j.length q).symm
      _ = j ++ f := by rw [← hp, hd]

theorem ack_preserves (p a q j : List α) (h : represented p a q) (hj : prefixOK q j) :
    represented p (a ++ j) (pendingAfter q j) := by
  change p = a ++ q at h
  change p = (a ++ j) ++ pendingAfter q j
  have hq : q = j ++ pendingAfter q j := (split_ack_iff q j _).mpr ⟨hj, rfl⟩
  calc
    p = a ++ q := h
    _ = a ++ (j ++ pendingAfter q j) := congrArg (fun xs => a ++ xs) hq
    _ = (a ++ j) ++ pendingAfter q j := (List.append_assoc _ _ _).symm

theorem ack_invariant_equivalence [DecidableEq α] (p a q j f : List α)
    (h : represented p a q) :
    oldSafe p (a ++ j) f ↔ projectedSafe (checked true q j) (pendingAfter q j) f := by
  change p = a ++ q at h
  have hc : oldSafe p (a ++ j) f ↔ q = j ++ f := by
    change (p = (a ++ j) ++ f) ↔ q = j ++ f
    rw [h, List.append_assoc]
    constructor
    · exact List.append_cancel_left
    · exact congrArg (fun xs => a ++ xs)
  calc
    oldSafe p (a ++ j) f ↔ q = j ++ f := hc
    _ ↔ prefixOK q j ∧ pendingAfter q j = f := split_ack_iff q j f
    _ ↔ projectedSafe (checked true q j) (pendingAfter q j) f := by
      simp [projectedSafe, checked]

theorem overlong_refused [DecidableEq α] (q j : List α) (h : q.length < j.length) :
    checked true q j = false := by
  have hn : ¬ prefixOK q j := fun hp => Nat.not_le_of_lt h hp.1
  simp [checked, hn]

theorem wrong_order_refused [DecidableEq α] (q j : List α) (h : j ≠ q.take j.length) :
    checked true q j = false := by
  have hn : ¬ prefixOK q j := fun hp => h hp.2
  simp [checked, hn]

theorem sticky_refusal [DecidableEq α] (b : Bool) (q j : List α) (h : b = false) :
    checked b q j = false := by
  simp [checked, h]

def listsUpTo : Nat → List (List Nat)
  | 0 => [[]]
  | n+1 => [] :: (listsUpTo n).flatMap (fun xs => [0,1].map (fun x => x :: xs))

def samples : List (List Nat) := listsUpTo 3
def ackCases : List (List Nat × List Nat × List Nat) :=
  samples.flatMap fun q => samples.flatMap fun j => samples.map fun f => (q,j,f)
def badAckCases := ackCases.filter fun (q,j,f) =>
  decide (q = j ++ f) != decide (projectedSafe (checked true q j) (pendingAfter q j) f)
def publishCases : List (List Nat × List Nat × Nat) :=
  samples.flatMap fun q => samples.flatMap fun f => [0,1].map fun c => (q,f,c)
def badPublishCases := publishCases.filter fun (q,f,c) => publishExpected q f c != q ++ [c]

#eval s!"RH_SEARCH ack={ackCases.length} publish={publishCases.length} badAck={badAckCases.length} badPublish={badPublishCases.length}"
#guard badAckCases.isEmpty
#guard badPublishCases.isEmpty
#guard samples.contains [] && samples.contains [0,1] && samples.contains [1,0,1]
#guard ackCases.any (fun (q,j,f) => !j.isEmpty && decide (q = j ++ f))
#guard ackCases.any (fun (q,j,_) => decide (q.length < j.length))
#guard ackCases.any (fun (q,j,_) => j.length == q.length && j != q && !q.isEmpty)
#guard ackCases.any (fun (q,j,f) => j.isEmpty && q == f)
#guard ackCases.any (fun (q,j,f) => !j.isEmpty && q == j && f.isEmpty)
#guard !(checked false ([0,1] : List Nat) [0])

def vector (id : Nat) (kind : String) (a q j f : List Nat) (b : Bool) (c : Nat) : String :=
  let p := a ++ q
  "RH_VECTOR " ++ (Lean.Json.mkObj [
    ("id", Lean.toJson id), ("kind", Lean.toJson kind),
    ("a", Lean.toJson a), ("p", Lean.toJson p), ("q", Lean.toJson q),
    ("j", Lean.toJson j), ("f", Lean.toJson f), ("b", Lean.toJson b), ("c", Lean.toJson c),
    ("prefix_ok", Lean.toJson (decide (prefixOK q j))),
    ("next_b", Lean.toJson (checked b q j)),
    ("next_q", Lean.toJson (pendingAfter q j)),
    ("old_post_safe", Lean.toJson (decide (oldSafe p (a ++ j) f))),
    ("new_post_safe", Lean.toJson (decide (projectedSafe (checked b q j) (pendingAfter q j) f))),
    ("publish_q", Lean.toJson (publishExpected q f c))]).compress

#eval vector 0 "empty" [] [] [] [] true 0
#eval vector 1 "full_ack" [] [0,1] [0,1] [] true 2
#eval vector 2 "prefix_ack" [7] [0,1] [0] [1] true 2
#eval vector 3 "empty_ack" [7] [0,1] [] [0,1] true 2
#eval vector 4 "wrong_order" [] [0,1] [1,0] [] true 2
#eval vector 5 "overlong" [] [0] [0,1] [] true 2
#eval vector 6 "empty_oracle_overlong" [] [] [0] [] true 2
#eval vector 7 "wrong_tail" [7,8] [0,1] [0] [2] true 2
#eval vector 8 "sticky_failure" [] [0,1] [0] [1] false 2
#eval vector 9 "publish_independent_fifo" [] [0,1] [] [1,0] true 2
#eval vector 10 "repeated_values" [9] [1,1,0] [1,1] [0] true 2
#eval vector 11 "partial_wrong_order" [9] [0,1,0] [1] [1,0] true 2

end ReceiptHistoryProjection

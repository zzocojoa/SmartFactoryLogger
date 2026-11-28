-- Copyright (c) 2026 Michael Denyer
-- SPDX-License-Identifier: GPL-3.0-only
import Init.Omega
/-!
RequiredSinkCurrentStates: pure projection of the complete 35-line file
backend/FacilityData/persistence_outcomes.py, especially lines 13-35.
Read caller repository.py:4879-4928 only for scope. Frozen helper SHA256:
9cf2425ee7cc8d8913b796b4e8fd817ed6149a63d2b35dcb8432760efd483f38.
Based on the installed BoundedQueue Lean template and its freeze/check discipline.

Python bool -> Bool. Python arbitrary-precision int -> Nat ONLY under the
caller's committed >= 0 and failed >= 0 preconditions. PendingState is exactly
the four Literal strings; the finite iterable is represented by a List, each
original pending output once. Uniqueness, locking and iterable validity are
caller assumptions, not conclusions. There is no cap on proven Nat/list sizes.
The model proves no I/O, generation/row ownership, mutable-map consistency,
CSV/image/temperature persistence, termination of an arbitrary iterable or all8.3.

Before execution budgets: freeze and targeted proof checking 600 seconds;
whole mutation run 600 seconds, individual check at most120 seconds if wrapped.
Bounded domains are independent of the arbitrary-size proofs below: all8 Bool
triples; all1365 lists through length5; committed/failed in countInputs;
three arbitrary starting counter records; all64 binary counter records for
one-item steps; and four separate repeated-state lists of length10001.
Large repetitions are never an exponential list enumeration.
-/
namespace RequiredSinkCurrentStates

set_option maxRecDepth 200000
set_option maxHeartbeats 0

inductive PendingState where
  | evidence | recovery | uncertain | pending
deriving Repr, DecidableEq, BEq

def pendingStates : List PendingState := [.evidence, .recovery, .uncertain, .pending]

/-- persistence_outcomes.py:13-25, with the source guard priority preserved. -/
def pending_output_state (uncertain data_written recovery_pending : Bool) : PendingState :=
  if uncertain then .uncertain
  else if data_written then .evidence
  else if recovery_pending then .recovery
  else .pending

structure Counts where
  committed : Nat
  evidence : Nat
  recovery : Nat
  uncertain : Nat
  pending : Nat
  failed : Nat
deriving Repr, DecidableEq, BEq

def total (s : Counts) : Nat :=
  s.committed + s.evidence + s.recovery + s.uncertain + s.pending + s.failed

/-- persistence_outcomes.py:31-32: six keys, then the two supplied totals. -/
def initialCounts (committed failed : Nat) : Counts :=
  ⟨committed, 0, 0, 0, 0, failed⟩

/-- persistence_outcomes.py:33-34: exactly one increment at the pending key. -/
def increment (s : Counts) : PendingState → Counts
  | .evidence => { s with evidence := s.evidence + 1 }
  | .recovery => { s with recovery := s.recovery + 1 }
  | .uncertain => { s with uncertain := s.uncertain + 1 }
  | .pending => { s with pending := s.pending + 1 }

/-- persistence_outcomes.py:28-35: the finite iterable's left-to-right fold. -/
def build_sink_state_counts (committed failed : Nat) (pending : List PendingState) : Counts :=
  pending.foldl increment (initialCounts committed failed)

def ClassificationPriority (u d r : Bool) : Prop :=
  (u = true → pending_output_state u d r = .uncertain) ∧
  (u = false ∧ d = true → pending_output_state u d r = .evidence) ∧
  (u = false ∧ d = false ∧ r = true → pending_output_state u d r = .recovery) ∧
  (u = false ∧ d = false ∧ r = false → pending_output_state u d r = .pending)
instance (u d r : Bool) : Decidable (ClassificationPriority u d r) := by
  unfold ClassificationPriority; infer_instance

def OneItemIncrement (s : Counts) (a : PendingState) : Prop :=
  let t := increment s a
  t.committed = s.committed ∧ t.failed = s.failed ∧
  t.evidence = s.evidence + (if a = .evidence then 1 else 0) ∧
  t.recovery = s.recovery + (if a = .recovery then 1 else 0) ∧
  t.uncertain = s.uncertain + (if a = .uncertain then 1 else 0) ∧
  t.pending = s.pending + (if a = .pending then 1 else 0) ∧
  total t = total s + 1
instance (s : Counts) (a : PendingState) : Decidable (OneItemIncrement s a) := by
  unfold OneItemIncrement; infer_instance

def FoldAccounting (s : Counts) (xs : List PendingState) : Prop :=
  let t := xs.foldl increment s
  t.committed = s.committed ∧ t.failed = s.failed ∧
  t.evidence = s.evidence + xs.count .evidence ∧
  t.recovery = s.recovery + xs.count .recovery ∧
  t.uncertain = s.uncertain + xs.count .uncertain ∧
  t.pending = s.pending + xs.count .pending ∧
  total t = total s + xs.length
instance (s : Counts) (xs : List PendingState) : Decidable (FoldAccounting s xs) := by
  unfold FoldAccounting; infer_instance

def BuildAccounting (c f : Nat) (xs : List PendingState) : Prop :=
  let t := build_sink_state_counts c f xs
  t.committed = c ∧ t.failed = f ∧
  t.evidence = xs.count .evidence ∧ t.recovery = xs.count .recovery ∧
  t.uncertain = xs.count .uncertain ∧ t.pending = xs.count .pending ∧
  total t = c + f + xs.length
instance (c f : Nat) (xs : List PendingState) : Decidable (BuildAccounting c f xs) := by
  unfold BuildAccounting; infer_instance

-- Every property is frozen with a theorem stub before any proof is filled.
theorem classification_priority (u d r : Bool) : ClassificationPriority u d r := by
  cases u <;> cases d <;> cases r <;> decide

theorem exact_one_item_increment (s : Counts) (a : PendingState) : OneItemIncrement s a := by
  cases a <;> simp [OneItemIncrement, increment, total] <;> omega

theorem arbitrary_fold_accounting (s : Counts) (xs : List PendingState) : FoldAccounting s xs := by
  induction xs generalizing s with
  | nil => simp [FoldAccounting]
  | cons a xs ih =>
    have h := ih (increment s a)
    cases a <;> simpa [FoldAccounting, List.foldl_cons, increment,
      List.count_cons, BEq.beq, instBEqPendingState.beq, PendingState.ctorIdx, total,
      Nat.add_assoc, Nat.add_left_comm, Nat.add_comm] using h

theorem build_sink_state_counts_exact (c f : Nat) (xs : List PendingState) : BuildAccounting c f xs := by
  simpa [BuildAccounting, build_sink_state_counts, initialCounts, FoldAccounting,
    total, Nat.add_assoc, Nat.add_left_comm, Nat.add_comm] using
    (arbitrary_fold_accounting (initialCounts c f) xs)

def booleanInputs : List (Bool × Bool × Bool) :=
  [false, true].flatMap fun u => [false, true].flatMap fun d =>
    [false, true].map fun r => (u, d, r)

def listsOfLength : Nat → List (List PendingState)
  | 0 => [[]]
  | n + 1 => pendingStates.flatMap fun a => (listsOfLength n).map (a :: ·)

def listsThrough (n : Nat) : List (List PendingState) :=
  (List.range (n + 1)).flatMap listsOfLength

-- Named finite input set, not a product limit: zero, mixed/nonzero and all
-- three5000-event boundaries. Each input pair is independently included.
def countInputs : List Nat := [0, 1, 4999, 5000, 5001]
def countPairs : List (Nat × Nat) :=
  countInputs.flatMap fun c => countInputs.map fun f => (c, f)
def shortLists : List (List PendingState) := listsThrough 5

def binaryCounts : List Counts :=
  [0, 1].flatMap fun c => [0, 1].flatMap fun e => [0, 1].flatMap fun r =>
    [0, 1].flatMap fun u => [0, 1].flatMap fun p =>
      [0, 1].map fun f => ⟨c, e, r, u, p, f⟩
def foldStarts : List Counts :=
  [⟨0, 0, 0, 0, 0, 0⟩, ⟨1, 1, 1, 1, 1, 1⟩, ⟨4999, 1, 5000, 5001, 1, 5001⟩]

def badClassification := booleanInputs.filter fun (u, d, r) =>
  !(decide (ClassificationPriority u d r))
def badIncrements := binaryCounts.flatMap fun s => pendingStates.filterMap fun a =>
  if OneItemIncrement s a then none else some (s, a)
def badFolds := foldStarts.flatMap fun s => shortLists.filterMap fun xs =>
  if FoldAccounting s xs then none else some (s, xs)
def badBuilds := countPairs.flatMap fun (c, f) => shortLists.filterMap fun xs =>
  if BuildAccounting c f xs then none else some (c, f, xs)
def badRepeats := pendingStates.filter fun a =>
  !(decide (BuildAccounting 5001 4999 (List.replicate 10001 a)))

-- Print a bounded prefix of concrete failures; guards test the entire domain.
#eval badClassification.take 8
#guard badClassification.isEmpty
#eval badIncrements.take 8
#guard badIncrements.isEmpty
#eval badFolds.take 8
#guard badFolds.isEmpty
#eval badBuilds.take 8
#guard badBuilds.isEmpty
#eval badRepeats
#guard badRepeats.isEmpty

-- Reach checks prevent a vacuous input domain or an unvisited priority case.
#guard booleanInputs.length = 8 && shortLists.length = 1365 && countPairs.length = 25
#guard binaryCounts.length = 64 && foldStarts.length = 3
#guard booleanInputs.any fun (u, d, r) => u && d && r &&
  pending_output_state u d r == .uncertain
#guard booleanInputs.any fun (u, d, r) => !u && d && r &&
  pending_output_state u d r == .evidence
#guard booleanInputs.any fun (u, d, r) => !u && !d && r &&
  pending_output_state u d r == .recovery
#guard booleanInputs.any fun (u, d, r) => !u && !d && !r &&
  pending_output_state u d r == .pending
#guard pendingStates.all fun a => shortLists.contains [a]
#guard shortLists.contains [.evidence, .recovery, .uncertain, .pending]
#guard countPairs.contains (0, 0) && countPairs.contains (0, 5001) &&
  countPairs.contains (4999, 5000) && countPairs.contains (5001, 4999)
#guard pendingStates.all fun a => (List.replicate 10001 a).length > 2 * 5000

def stateString : PendingState → String
  | .evidence => "DATA_WRITTEN_EVIDENCE_PENDING"
  | .recovery => "RECOVERY_PENDING"
  | .uncertain => "UNCERTAIN"
  | .pending => "PENDING"

def countString (s : Counts) : String :=
  s!"{s.committed},{s.evidence},{s.recovery},{s.uncertain},{s.pending},{s.failed}"
def boolString (b : Bool) : String := if b then "1" else "0"
def pendingString (xs : List PendingState) : String :=
  String.intercalate "," (xs.map stateString)
def differentialCountInputs : List Nat := [0, 1, 5001]
def differentialLists : List (List PendingState) := listsThrough 3
#guard differentialLists.length = 85 && differentialCountInputs.length = 3

-- Bare deterministic lines for the root's independent native Python comparison.
#eval do
  for (u, d, r) in booleanInputs do
    IO.println s!"CLASSIFY|{boolString u}|{boolString d}|{boolString r}|{stateString (pending_output_state u d r)}"
  for c in differentialCountInputs do
    for f in differentialCountInputs do
      for xs in differentialLists do
        IO.println s!"COUNT|{c}|{f}|{pendingString xs}|{countString (build_sink_state_counts c f xs)}"
  for a in pendingStates do
    IO.println s!"COUNT_REPEAT|5001|4999|{stateString a}|10001|{countString (build_sink_state_counts 5001 4999 (List.replicate 10001 a))}"

end RequiredSinkCurrentStates

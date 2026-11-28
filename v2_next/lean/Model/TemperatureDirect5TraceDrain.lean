import Lean

/-!
Pre-terminal publisher drain in `tla/TemperatureOutputHandover.tla`
(SHA256 a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1).

`TurnStart`, `Acknowledge`, `FlushSuccess`, `FlushEmpty`, `Terminal` and
`PublisherStep` are at 339–429. This is the phase before control records
are appended. The exact direct5 instance disables both flush failures.
The suffix starts after appends stop. Its other actions preserve the two
counts and publisher phase. No receipt in the FIFO can remain uncommitted
once the trace is empty; this token correspondence is a source premise.
A move into stop-append is possible only if closing and already drained.
Receipt and trace lengths are mathematical nonnegative integers, as in TLA+.
This model makes no wall-clock claim and does not prove the complete drain.
-/

namespace TemperatureDirect5TraceDrain

inductive Phase
  | waiting | acknowledge | flush | terminalCheck
  deriving DecidableEq, Repr

structure State where
  phase : Phase
  pendingTrace : Nat
  pendingReceipts : Nat
  deriving DecidableEq, Repr

def Drained (s : State) : Prop := s.pendingTrace = 0 ∧ s.pendingReceipts = 0

instance (s : State) : Decidable (Drained s) := by
  unfold Drained
  infer_instance

def PublisherStep (before after : State) : Prop :=
  match before.phase, after.phase with
  | .waiting, .acknowledge | .terminalCheck, .waiting =>
      after.pendingTrace = before.pendingTrace ∧ after.pendingReceipts = before.pendingReceipts
  | .acknowledge, .flush =>
      after.pendingTrace = before.pendingTrace ∧
      (if before.pendingTrace = 0 then after.pendingReceipts = 0
       else after.pendingReceipts ≤ before.pendingReceipts)
  | .flush, .terminalCheck =>
      after.pendingReceipts = before.pendingReceipts ∧
      (if before.pendingTrace = 0 then after.pendingTrace = 0
       else after.pendingTrace < before.pendingTrace)
  | _, _ => False

instance (before after : State) : Decidable (PublisherStep before after) := by
  cases before with
  | mk pre _ _ =>
    cases after with
    | mk post _ _ => cases pre <;> cases post <;> unfold PublisherStep <;> simp only <;> infer_instance

def toFlush : Phase → Nat
  | .waiting => 3 | .acknowledge => 2 | .flush => 1 | .terminalCheck => 4

def toAck : Phase → Nat
  | .waiting => 2 | .acknowledge => 1 | .flush => 4 | .terminalCheck => 3

def rank (s : State) : Nat :=
  if s.pendingTrace > 0 then 5 * s.pendingTrace + toFlush s.phase
  else if s.pendingReceipts > 0 then toAck s.phase else 0

def phases := [Phase.waiting, .acknowledge, .flush, .terminalCheck]

def boundedStates : List State := phases.flatMap fun phase =>
  (List.range 4).flatMap fun trace => (List.range 4).map fun receipts => ⟨phase, trace, receipts⟩

def boundedSteps := boundedStates.flatMap fun before =>
  (boundedStates.filter fun after => decide (PublisherStep before after)).map fun after => (before, after)

def invalidRanks := boundedSteps.filter fun (before, after) =>
  decide (¬ Drained before ∧ ¬ rank after < rank before)

#guard boundedStates.length == 64
#guard invalidRanks.isEmpty
#guard (boundedSteps.filter fun (s, t) =>
  decide (s.phase = .flush ∧ s.pendingTrace = 3 ∧ t.pendingTrace = 1)).length == 4
#guard (boundedSteps.filter fun (s, t) =>
  decide (s.phase = .acknowledge ∧ s.pendingTrace = 0 ∧ s.pendingReceipts = 3 ∧ Drained t)).length == 1
#eval boundedSteps.length
#eval let vectors : List (State × State) :=
    [(⟨.flush, 3, 2⟩, ⟨.terminalCheck, 1, 2⟩), (⟨.acknowledge, 0, 3⟩, ⟨.flush, 0, 0⟩),
     (⟨.flush, 1, 2⟩, ⟨.terminalCheck, 1, 2⟩)]
  vectors.map fun (s, t) => (s, t, decide (PublisherStep s t), rank s, rank t)

def InfinitelyOften (p : Nat → Prop) : Prop := ∀ n, ∃ m, n ≤ m ∧ p m

def PublisherFair (run : Nat → State) : Prop :=
  InfinitelyOften (fun n => ¬ ∃ next, PublisherStep (run n) next) ∨
  InfinitelyOften (fun n => PublisherStep (run n) (run (n + 1)))

theorem publisher_enabled (s : State) : ∃ next, PublisherStep s next := by
  rcases s with ⟨phase, trace, receipts⟩
  cases phase
  · exact ⟨⟨.acknowledge, trace, receipts⟩, by simp [PublisherStep]⟩
  · exact ⟨⟨.flush, trace, 0⟩, by simp [PublisherStep]⟩
  · refine ⟨⟨.terminalCheck, 0, receipts⟩, ?_⟩
    by_cases empty : trace = 0 <;> simp_all [PublisherStep, Nat.pos_iff_ne_zero]
  · exact ⟨⟨.waiting, trace, receipts⟩, by simp [PublisherStep]⟩

theorem step_reduces_rank {before after : State}
    (step : PublisherStep before after) (unfinished : ¬ Drained before) : rank after < rank before := by
  rcases before with ⟨pre, left, receipts⟩
  rcases after with ⟨post, right, nextReceipts⟩
  cases pre <;> cases post <;> simp [PublisherStep] at step <;>
    by_cases leftEmpty : left = 0 <;> by_cases rightEmpty : right = 0 <;>
    by_cases receiptsEmpty : receipts = 0 <;> by_cases nextReceiptsEmpty : nextReceipts = 0 <;>
    simp_all [Drained, rank, toAck, toFlush, Nat.pos_iff_ne_zero] <;> omega

theorem fair_idle_suffix_drains (run : Nat → State)
    (edge : ∀ n, run (n + 1) = run n ∨ PublisherStep (run n) (run (n + 1)))
    (fair : PublisherFair run) : ∃ n, Drained (run n) := by
  by_cases found : ∃ n, Drained (run n)
  · exact found
  · exfalso
    have unfinished (n : Nat) : ¬ Drained (run n) := fun done => found ⟨n, done⟩
    have nonincreasing (n : Nat) : rank (run (n + 1)) ≤ rank (run n) := by
      rcases edge n with same | step
      · simp [same]
      · exact Nat.le_of_lt (step_reduces_rank step (unfinished n))
    have suffixBound (n length : Nat) : rank (run (n + length)) ≤ rank (run n) := by
      induction length with
      | zero => simp
      | succ length ih => exact Nat.le_trans (nonincreasing (n + length)) ih
    have drops (n : Nat) : ∃ later, rank (run later) < rank (run n) := by
      rcases fair with disabled | occurs
      · obtain ⟨later, _, inactive⟩ := disabled n
        exact False.elim (inactive (publisher_enabled (run later)))
      · obtain ⟨later, ordered, step⟩ := occurs n
        have index : n + (later - n) = later := by omega
        have bounded := suffixBound n (later - n)
        rw [index] at bounded
        exact ⟨later + 1, Nat.lt_of_lt_of_le (step_reduces_rank step (unfinished later)) bounded⟩
    have impossible (bound : Nat) : ∀ n, rank (run n) ≤ bound → False := by
      induction bound with
      | zero =>
          intro n within
          obtain ⟨_, lower⟩ := drops n
          omega
      | succ bound ih =>
          intro n within
          obtain ⟨later, lower⟩ := drops n
          exact ih later (by omega)
    exact impossible (rank (run 0)) 0 (Nat.le_refl _)

end TemperatureDirect5TraceDrain

import Model.TemperatureDirect5AdmissionFair
import Model.TemperatureDirect5PublicationBound
import Model.TemperatureDirect5TraceDrain
import Model.TemperatureDirect5FileOwnerFair
import Model.TemperatureDirect5PublisherFair

/-!
Liveness composition for the original healthy direct5 configuration of
`tla/TemperatureOutputHandover.tla` (SHA256
`a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1`).
Uses the original grouping of ProducerStep, AdmissionStep, CallbackStep,
each FileStep(s), and PublisherStep (450–452), on mathematical Nat indices.

`SourceBridge` lists the obligations on a trace of the original specification.
It does not assume eventual closure, drain, or control entry. `beforeStep`
only uses the ordinary publisher on the side of a transition where a first
control entry has not yet occurred. `terminalStep` is the actual guarded
Terminal action (385–391), with the stronger sufficient condition that all
three source owners are closed. `roomWhenDrained` still needs the original
nonterminal and unpublished-original-receipt facts at handover, as well as
the empty FIFO and trace capacity guard (135–139, 277–292). The file and
publisher frames, enabled implications, and terminal observation are local
source obligations, not claims here about Python or all safety invariants.
Weak fairness transfers along suffixes; this does not put a clock bound on
production, I/O, or shutdown.
-/

namespace TemperatureDirect5DrainComposition

open TemperatureDirect5AdmissionFair (Settled WeakFair InfinitelyOften)
open TemperatureDirect5TraceDrain (Drained)

abbrev Admission := TemperatureDirect5AdmissionFair.State
abbrev FileState := TemperatureDirect5FileOwnerFair.State
abbrev TraceState := TemperatureDirect5TraceDrain.State
abbrev ControlState := TemperatureDirect5PublisherFair.State
abbrev Ledger := TemperatureDirect5PublicationBound.Ledger 10
abbrev Publication := TemperatureDirect5PublicationBound.Entry 10

structure Trace where
  admission : Nat → Admission
  admissionAction : Nat → TemperatureDirect5AdmissionFair.Action
  ledger : Nat → Ledger
  append : Nat → Option Publication
  file : Fin 3 → Nat → FileState
  fileRoom : Fin 3 → Nat → Bool
  fileMoved : Fin 3 → Nat → Bool
  fileEnabled : Fin 3 → Nat → Prop
  ordinary : Nat → TraceState
  control : Nat → ControlState
  publisherMoved : Nat → Prop
  publisherEnabled : Nat → Prop
  terminal : Nat → Bool

def suffix {α : Type} (run : Nat → α) (cutoff : Nat) : Nat → α := fun n => run (cutoff + n)

def ControlEntry (x : Trace) (n : Nat) : Prop := x.control n = TemperatureDirect5PublisherFair.entry

def BeforeControl (x : Trace) (n : Nat) : Prop := ∀ m, m ≤ n → ¬ ControlEntry x m

def AllClosed (x : Trace) (n : Nat) : Prop := ∀ i, (x.file i n).phase = .closed

def terminalGuard (a : Admission) (owners : Fin 3 → FileState) (ordinary : TraceState) : Bool :=
  a.frozen && a.rows.all (fun phase => decide (phase = .resolved)) &&
  (List.finRange 3).all (fun i => decide ((owners i).phase = .closed)) &&
  decide (Drained ordinary) && decide (ordinary.phase = .terminalCheck)

structure SourceBridge (x : Trace) : Prop where
  admissionInit : x.admission 0 = ⟨[], false⟩
  admissionStep : ∀ n, TemperatureDirect5AdmissionFair.Step 5 (x.admission n) (x.admission (n + 1)) (x.admissionAction n)
  terminalSettled : ∀ n, x.terminal n = true → Settled (x.admission n)
  producerFair : WeakFair (fun n => TemperatureDirect5AdmissionFair.ReadyToFreeze 5 (x.admission n) (x.terminal n))
    (fun n => x.admissionAction n = .producer)
  admissionFair : WeakFair (fun n => TemperatureDirect5AdmissionFair.ReadyToAdmit (x.admission n) (x.terminal n))
    (fun n => x.admissionAction n = .admission)
  callbackFair : WeakFair (fun n => TemperatureDirect5AdmissionFair.ReadyToResolve (x.admission n))
    (fun n => x.admissionAction n = .callback)
  ledgerInit : x.ledger 0 = TemperatureDirect5PublicationBound.Init 10
  ledgerStep : ∀ n, TemperatureDirect5PublicationBound.Step 10 (x.ledger n) (x.ledger (n + 1)) (x.append n)
  onlyOriginal : ∀ n cap, x.append n = some (.data cap) → cap ∈ TemperatureDirect5PublicationBound.OriginalCaps 5
  fileFair : ∀ i, WeakFair (x.fileEnabled i) (fun n => x.fileMoved i n = true)
  fileStep : ∀ i n, Settled (x.admission n) →
    if x.fileMoved i n then x.file i (n + 1) ∈ TemperatureDirect5FileOwnerFair.fileNext (x.fileRoom i n) (x.file i n)
    else TemperatureDirect5FileOwnerFair.External (x.file i n) (x.file i (n + 1))
  fileEnabledSound : ∀ i n, Settled (x.admission n) →
    TemperatureDirect5FileOwnerFair.fileNext (x.fileRoom i n) (x.file i n) ≠ [] → x.fileEnabled i n
  roomWhenDrained : ∀ i n, BeforeControl x n → Settled (x.admission n) → Drained (x.ordinary n) →
    (x.file i n).phase = .handover → x.fileRoom i n = true
  publisherFair : WeakFair x.publisherEnabled x.publisherMoved
  beforeEnabled : ∀ n, BeforeControl x n → x.publisherEnabled n
  beforeStep : ∀ n, BeforeControl x (n + 1) → x.append n = none →
    (x.publisherMoved n → TemperatureDirect5TraceDrain.PublisherStep (x.ordinary n) (x.ordinary (n + 1))) ∧
    (¬ x.publisherMoved n → x.ordinary (n + 1) = x.ordinary n)
  terminalStep : ∀ n, BeforeControl x n → terminalGuard (x.admission n) (fun i => x.file i n) (x.ordinary n) = true →
    x.publisherMoved n → ControlEntry x (n + 1)
  controlStep : ∀ n, (∃ k, k ≤ n ∧ ControlEntry x k) →
    (x.publisherMoved n → x.control (n + 1) ∈ TemperatureDirect5PublisherFair.publisherNext (x.control n)) ∧
    (¬ x.publisherMoved n → x.control (n + 1) = x.control n)
  controlEnabledSound : ∀ n, (∃ k, k ≤ n ∧ ControlEntry x k) →
    TemperatureDirect5PublisherFair.publisherNext (x.control n) ≠ [] → x.publisherEnabled n
  terminalObservation : ∀ n, (∃ k, k ≤ n ∧ ControlEntry x k) →
    (x.control n).phase = .closed → x.terminal n = true

def guardFixture (settled closed receipts trace check : Bool) : Bool :=
  let admission : Admission := ⟨[if settled then .resolved else .prepared], settled⟩
  let owner (i : Fin 3) : FileState := ⟨if closed || decide (i ≠ 2) then .closed else .idle, 0, [], false⟩
  let ordinary : TraceState := ⟨if check then .terminalCheck else .flush,
    if trace then 0 else 1, if receipts then 0 else 1⟩
  terminalGuard admission owner ordinary

def guardVectors : List (Bool × Bool × Bool × Bool × Bool × Bool) :=
  [false, true].flatMap fun settled => [false, true].flatMap fun closed =>
    [false, true].flatMap fun receipts => [false, true].flatMap fun trace => [false, true].map fun check =>
      (settled, closed, receipts, trace, check, guardFixture settled closed receipts trace check)

#guard guardVectors.length = 32
#guard (guardVectors.filter fun (_, _, _, _, _, enabled) => enabled) == [(true, true, true, true, true, true)]
#eval guardVectors

theorem terminal_guard_reflects (a : Admission) (owners : Fin 3 → FileState) (ordinary : TraceState) :
    terminalGuard a owners ordinary = true ↔
      Settled a ∧ (∀ i, (owners i).phase = .closed) ∧ Drained ordinary ∧ ordinary.phase = .terminalCheck := by
  simp [terminalGuard, Settled, List.all_eq_true, and_assoc]

theorem infinitely_often_suffix {p : Nat → Prop} (k : Nat) (often : InfinitelyOften p) :
    InfinitelyOften (suffix p k) := by
  intro n
  obtain ⟨m, lower, hp⟩ := often (k + n)
  refine ⟨m - k, by omega, ?_⟩
  show p (k + (m - k))
  simpa only [show k + (m - k) = m by omega] using hp

theorem healthy_budget {x : Trace} (bridge : SourceBridge x) (n : Nat) :
    (x.ledger n).published.length ≤ 5 ∧ TemperatureDirect5PublicationBound.Rank (x.ledger n) ≤ 7 ∧
      TemperatureDirect5PublicationBound.Rank (x.ledger n) < 1000 ∧ (x.ledger n).published.length < 2000 := by
  exact TemperatureDirect5PublicationBound.healthy_trace_budget x.ledger x.append
    bridge.ledgerInit bridge.ledgerStep bridge.onlyOriginal n

private theorem drained_preserved {a b : TraceState}
    (step : TemperatureDirect5TraceDrain.PublisherStep a b) (empty : Drained a) : Drained b := by
  rcases a with ⟨ap, traces, receipts⟩
  rcases b with ⟨bp, btrace, breceipt⟩
  cases ap <;> cases bp <;> simp_all [TemperatureDirect5TraceDrain.PublisherStep, Drained]

private theorem drained_before_entry {x : Trace} (bridge : SourceBridge x)
    (before : ∀ n, BeforeControl x n) {k : Nat} (stable : ∀ n, k ≤ n → x.append n = none) :
    ∃ cutoff, k ≤ cutoff ∧ ∀ n, cutoff ≤ n → Drained (x.ordinary n) := by
  classical
  have fromCutoff (n : Nat) (lower : k ≤ n) : x.ordinary (n + 1) = x.ordinary n ∨
      TemperatureDirect5TraceDrain.PublisherStep (x.ordinary n) (x.ordinary (n + 1)) := by
    by_cases moved : x.publisherMoved n
    · exact Or.inr ((bridge.beforeStep n (before (n + 1)) (stable n lower)).1 moved)
    · exact Or.inl ((bridge.beforeStep n (before (n + 1)) (stable n lower)).2 moved)
  have fair : TemperatureDirect5TraceDrain.PublisherFair (suffix x.ordinary k) := by
    rcases bridge.publisherFair with disabled | moves
    · obtain ⟨n, _, unavailable⟩ := disabled 0
      exact False.elim (unavailable (bridge.beforeEnabled n (before n)))
    · right
      intro n
      obtain ⟨m, lower, moved⟩ := infinitely_often_suffix k moves n
      exact ⟨m, lower, (bridge.beforeStep (k + m) (before (k + m + 1)) (stable _ (by omega))).1 moved⟩
  obtain ⟨n, done⟩ := TemperatureDirect5TraceDrain.fair_idle_suffix_drains (suffix x.ordinary k)
    (fun j => fromCutoff (k + j) (by omega)) fair
  have persists (d : Nat) : Drained (x.ordinary (k + n + d)) := by
    induction d with
    | zero => exact done
    | succ d ih =>
      rcases fromCutoff (k + n + d) (by omega) with equal | step
      · rw [show k + n + (d + 1) = k + n + d + 1 by omega, equal]
        exact ih
      · simpa only [Nat.add_assoc] using drained_preserved step ih
  refine ⟨k + n, by omega, ?_⟩
  intro m lower
  obtain ⟨d, rfl⟩ := Nat.exists_eq_add_of_le lower
  exact persists d

private theorem file_closed_preserved {a b : FileState} {room moved : Bool}
    (closed : a.phase = .closed) (step : if moved then b ∈ TemperatureDirect5FileOwnerFair.fileNext room a
      else TemperatureDirect5FileOwnerFair.External a b) : b.phase = .closed := by
  cases moved <;> simp at step
  · rcases step with equal | flag
    · exact equal ▸ closed
    · rw [flag]
      exact closed
  · simp [TemperatureDirect5FileOwnerFair.fileNext, closed] at step

private theorem owner_closes {x : Trace} (bridge : SourceBridge x) (i : Fin 3)
    (before : ∀ n, BeforeControl x n) {k : Nat}
    (settled : ∀ n, k ≤ n → Settled (x.admission n)) (drained : ∀ n, k ≤ n → Drained (x.ordinary n)) :
    ∃ cutoff, k ≤ cutoff ∧ ∀ n, cutoff ≤ n → (x.file i n).phase = .closed := by
  classical
  have projected : TemperatureDirect5FileOwnerFair.ProjectedRun (suffix (x.file i) k)
      (suffix (x.fileRoom i) k) (suffix (x.fileMoved i) k) := by
    intro n
    exact bridge.fileStep i (k + n) (settled _ (by omega))
  have fair : TemperatureDirect5FileOwnerFair.Fair (suffix (x.file i) k)
      (suffix (x.fileRoom i) k) (suffix (x.fileMoved i) k) := by
    rcases bridge.fileFair i with disabled | moves
    · left
      intro n
      obtain ⟨m, lower, unavailable⟩ := infinitely_often_suffix k disabled n
      refine ⟨m, lower, ?_⟩
      apply Classical.byContradiction
      intro nonempty
      exact unavailable (bridge.fileEnabledSound i (k + m) (settled _ (by omega)) nonempty)
    · right
      exact infinitely_often_suffix k moves
  have room : TemperatureDirect5FileOwnerFair.RoomEventually (suffix (x.file i) k) (suffix (x.fileRoom i) k) := by
    refine ⟨0, ?_⟩
    intro n _ handover
    exact bridge.roomWhenDrained i (k + n) (before _) (settled _ (by omega)) (drained _ (by omega)) handover
  obtain ⟨n, closed⟩ := TemperatureDirect5FileOwnerFair.file_owner_closes (suffix (x.file i) k)
    (suffix (x.fileRoom i) k) (suffix (x.fileMoved i) k) projected fair room
  have persists (d : Nat) : (x.file i (k + n + d)).phase = .closed := by
    induction d with
    | zero => exact closed
    | succ d ih =>
      have next := file_closed_preserved ih (bridge.fileStep i (k + n + d) (settled _ (by omega)))
      simpa only [Nat.add_assoc] using next
  refine ⟨k + n, by omega, ?_⟩
  intro m lower
  obtain ⟨d, rfl⟩ := Nat.exists_eq_add_of_le lower
  exact persists d

private theorem all_owners_close {x : Trace} {k : Nat}
    (owners : ∀ i : Fin 3, ∃ cutoff, k ≤ cutoff ∧ ∀ n, cutoff ≤ n → (x.file i n).phase = .closed) :
    ∃ cutoff, k ≤ cutoff ∧ ∀ n, cutoff ≤ n → AllClosed x n := by
  obtain ⟨x0, h0, p0⟩ := owners 0
  obtain ⟨x1, _, p1⟩ := owners 1
  obtain ⟨x2, _, p2⟩ := owners 2
  let last := max (max x0 x1) x2
  have b0 : x0 ≤ last := Nat.le_trans (Nat.le_max_left _ _) (Nat.le_max_left _ _)
  have b1 : x1 ≤ last := Nat.le_trans (Nat.le_max_right _ _) (Nat.le_max_left _ _)
  have b2 : x2 ≤ last := Nat.le_max_right _ _
  refine ⟨last, Nat.le_trans h0 b0, ?_⟩
  intro m lower i
  have value := i.isLt
  have casesOf : i.val = 0 ∨ i.val = 1 ∨ i.val = 2 := by omega
  rcases casesOf with h | h | h
  · have equal : i = 0 := Fin.ext h
    exact equal.symm ▸ p0 m (Nat.le_trans b0 lower)
  · have equal : i = 1 := Fin.ext h
    exact equal.symm ▸ p1 m (Nat.le_trans b1 lower)
  · have equal : i = 2 := Fin.ext h
    exact equal.symm ▸ p2 m (Nat.le_trans b2 lower)

def phaseRemaining : TemperatureDirect5TraceDrain.Phase → Nat
  | .waiting => 3
  | .acknowledge => 2
  | .flush => 1
  | .terminalCheck => 0

private theorem phase_decreases {a b : TraceState}
    (step : TemperatureDirect5TraceDrain.PublisherStep a b)
    (beforeCheck : a.phase ≠ .terminalCheck) : phaseRemaining b.phase < phaseRemaining a.phase := by
  rcases a with ⟨ap, aTrace, aReceipts⟩
  rcases b with ⟨bp, bTrace, bReceipts⟩
  cases ap <;> cases bp <;>
    simp_all [TemperatureDirect5TraceDrain.PublisherStep, phaseRemaining]

private theorem no_infinite_drops (r : Nat → Nat) (monotone : ∀ n, r (n + 1) ≤ r n)
    (often : InfinitelyOften (fun n => r (n + 1) < r n)) : False := by
  have laterBound (n offset : Nat) : r (n + offset) ≤ r n := by
    induction offset with
    | zero => simp
    | succ offset ih => exact Nat.le_trans (monotone (n + offset)) ih
  have smaller (n : Nat) : ∃ m, r m < r n := by
    obtain ⟨m, lower, less⟩ := often n
    have bound := laterBound n (m - n)
    rw [show n + (m - n) = m by omega] at bound
    exact ⟨m + 1, Nat.lt_of_lt_of_le less bound⟩
  have impossible : ∀ limit n : Nat, r n ≤ limit → False := by
    intro limit
    induction limit with
    | zero =>
      intro n lower
      obtain ⟨m, less⟩ := smaller n
      omega
    | succ limit ih =>
      intro n lower
      obtain ⟨m, less⟩ := smaller n
      exact ih m (by omega)
  exact impossible (r 0) 0 (Nat.le_refl _)

theorem reaches_control_entry {x : Trace} (bridge : SourceBridge x) : ∃ n, ControlEntry x n := by
  classical
  apply Classical.byContradiction
  intro absent
  have before (n : Nat) : BeforeControl x n := fun i _ entry => absent ⟨i, entry⟩
  obtain ⟨admitted, stableAdmission⟩ := TemperatureDirect5AdmissionFair.trace_eventually_settles 5
    x.admission x.admissionAction x.terminal bridge.admissionInit bridge.admissionStep
    bridge.terminalSettled bridge.producerFair bridge.admissionFair bridge.callbackFair
  obtain ⟨quiet, stableAppend⟩ := TemperatureDirect5PublicationBound.eventually_no_append 10
    x.ledger x.append bridge.ledgerInit bridge.ledgerStep
  let settledAndQuiet := max admitted quiet
  have admitBefore : admitted ≤ settledAndQuiet := Nat.le_max_left _ _
  have quietBefore : quiet ≤ settledAndQuiet := Nat.le_max_right _ _
  obtain ⟨empty, later, stableDrained⟩ := drained_before_entry bridge before
    (k := settledAndQuiet) (fun n lower => stableAppend n (Nat.le_trans quietBefore lower))
  have settled (n : Nat) (lower : empty ≤ n) : Settled (x.admission n) :=
    stableAdmission n (Nat.le_trans admitBefore (Nat.le_trans later lower))
  obtain ⟨closed, afterEmpty, stableClosed⟩ := all_owners_close (fun i =>
    owner_closes bridge i before settled stableDrained)
  have rawMoves : InfinitelyOften x.publisherMoved := by
    rcases bridge.publisherFair with disabled | moves
    · obtain ⟨n, _, unavailable⟩ := disabled 0
      exact False.elim (unavailable (bridge.beforeEnabled n (before n)))
    · exact moves
  let remaining (n : Nat) := phaseRemaining (x.ordinary (closed + n)).phase
  have decrease (n : Nat) (moved : x.publisherMoved (closed + n)) : remaining (n + 1) < remaining n := by
    have drainedBefore : empty ≤ closed + n := by omega
    have notCheck : (x.ordinary (closed + n)).phase ≠ .terminalCheck := by
      intro check
      have guard := (terminal_guard_reflects _ _ _).2
        ⟨settled (closed + n) drainedBefore, stableClosed (closed + n) (by omega),
          stableDrained (closed + n) drainedBefore, check⟩
      exact absent ⟨closed + n + 1, bridge.terminalStep (closed + n) (before _) guard moved⟩
    have edge := (bridge.beforeStep (closed + n) (before _)
      (stableAppend _ (Nat.le_trans quietBefore (Nat.le_trans later drainedBefore)))).1 moved
    exact phase_decreases edge notCheck
  apply no_infinite_drops remaining
  · intro n
    by_cases moved : x.publisherMoved (closed + n)
    · exact Nat.le_of_lt (decrease n moved)
    · have emptyBefore : empty ≤ closed + n := by omega
      have same := (bridge.beforeStep (closed + n) (before _)
        (stableAppend _ (Nat.le_trans quietBefore (Nat.le_trans later emptyBefore)))).2 moved
      change phaseRemaining (x.ordinary (closed + (n + 1))).phase ≤ phaseRemaining (x.ordinary (closed + n)).phase
      rw [← Nat.add_assoc, same]
      exact Nat.le_refl _
  · intro n
    obtain ⟨m, lower, moved⟩ := infinitely_often_suffix closed rawMoves n
    exact ⟨m, lower, decrease m moved⟩

theorem drains_after_grouped_fairness {x : Trace} (bridge : SourceBridge x) :
    ∃ n, x.terminal n = true ∧ (x.control n).stop = .durable ∧ (x.control n).summary = .durable := by
  classical
  obtain ⟨k, entry⟩ := reaches_control_entry bridge
  have entered (n : Nat) (lower : k ≤ n) : ∃ j, j ≤ n ∧ ControlEntry x j := ⟨k, lower, entry⟩
  have projected : TemperatureDirect5PublisherFair.ProjectedRun (suffix x.control k) := by
    refine ⟨entry, ?_⟩
    intro n
    have step := bridge.controlStep (k + n) (entered _ (by omega))
    by_cases moved : x.publisherMoved (k + n)
    · exact Or.inr (step.1 moved)
    · exact Or.inl (step.2 moved)
  have fair : TemperatureDirect5PublisherFair.Fair (suffix x.control k) := by
    rcases bridge.publisherFair with disabled | moves
    · left
      intro n
      obtain ⟨m, lower, unavailable⟩ := infinitely_often_suffix k disabled n
      refine ⟨m, lower, ?_⟩
      apply Classical.byContradiction
      intro nonempty
      exact unavailable (bridge.controlEnabledSound (k + m) (entered _ (by omega)) nonempty)
    · right
      intro n
      obtain ⟨m, lower, moved⟩ := infinitely_often_suffix k moves n
      exact ⟨m, lower, (bridge.controlStep (k + m) (entered _ (by omega))).1 moved⟩
  obtain ⟨m, complete, stop, summary⟩ := TemperatureDirect5PublisherFair.closes_after_boundary
    (suffix x.control k) projected fair
  exact ⟨k + m, bridge.terminalObservation _ (entered _ (by omega)) complete, stop, summary⟩

end TemperatureDirect5DrainComposition

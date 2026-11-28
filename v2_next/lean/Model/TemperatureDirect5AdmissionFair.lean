import Lean

/-!
Admission and callback progress for the original `tla/TemperatureOutputHandover.tla`,
SHA256 a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1.

The projection lists items 1..a.produced in order. Each is prepared, decided
(accepted or rejected) but awaiting its callback, or resolved. `Produce` may
create a resolved rejection immediately. `Freeze` and `CallClose` set a.frozen.
`Accept` and `Reject` change only one prepared item; `Resolve` marks one
decision resolved. See TLA+ lines 141, 157–226, 439–452 and 518–519. Owner
closure and native death are inputs only to the disjunctive admission guard.
They may change over time. No fairness for individual items or CallClose is
assumed. Items and the rank are bounded mathematical natural numbers; the
original direct5 configuration instantiates the item bound with five.

The result assumes a faithful projection of the original actions and that a
terminal state is already frozen and callback-settled (the relevant part of
NoPrematureTerminal), for the cases where a terminal guard disables progress.
The nonempty action guards are mapped to the original weak-fairness groups;
the proof does not discharge the complete TLA+ invariants, storage-owner drain,
trace publication, full DrainTerminates, or Python/runtime equivalence.
-/

namespace TemperatureDirect5AdmissionFair

inductive Phase where
  | prepared | awaiting | resolved
  deriving Repr, BEq, DecidableEq, Hashable

structure State where
  rows : List Phase
  frozen : Bool
  deriving Repr, BEq, DecidableEq, Hashable

inductive Action where
  | producer | admission | callback | outside
  deriving Repr, BEq, DecidableEq

def ProducedPhase (room : Bool) : Phase :=
  if room then .prepared else .resolved

def callbackResult : Phase := .resolved

def AcceptEnabled (phase : Phase) (terminal closed dead frozen : Bool) : Prop :=
  phase = .prepared ∧ terminal = false ∧ dead = false ∧ (closed = false ∨ frozen = true)

def RejectEnabled (phase : Phase) (terminal closed dead : Bool) : Prop :=
  phase = .prepared ∧ terminal = false ∧ (closed = true ∨ dead = true)

instance (phase : Phase) (terminal closed dead frozen : Bool) :
    Decidable (AcceptEnabled phase terminal closed dead frozen) := by
  unfold AcceptEnabled
  infer_instance

instance (phase : Phase) (terminal closed dead : Bool) :
    Decidable (RejectEnabled phase terminal closed dead) := by
  unfold RejectEnabled
  infer_instance

def ReadyToFreeze (limit : Nat) (s : State) (terminal : Bool) : Prop :=
  s.frozen = false ∧ ((s.rows.length < limit ∧ terminal = false) ∨ s.rows.length = limit)

def ReadyToAdmit (s : State) (terminal : Bool) : Prop :=
  .prepared ∈ s.rows ∧ terminal = false

def ReadyToResolve (s : State) : Prop := .awaiting ∈ s.rows

def Settled (s : State) : Prop := s.frozen = true ∧ ∀ phase ∈ s.rows, phase = .resolved

inductive Step (limit : Nat) : State → State → Action → Prop where
  | produce (s : State) (room : Bool) (openProducer : s.frozen = false)
      (roomForItem : s.rows.length < limit) :
      Step limit s { s with rows := s.rows ++ [ProducedPhase room] } .producer
  | freeze (s : State) (openProducer : s.frozen = false) (full : s.rows.length = limit) :
      Step limit s { s with frozen := true } .producer
  | callClose (s : State) : Step limit s { s with frozen := true } .outside
  | admit (beforeRows afterRows : List Phase) (frozen : Bool) :
      Step limit ⟨beforeRows ++ .prepared :: afterRows, frozen⟩
        ⟨beforeRows ++ .awaiting :: afterRows, frozen⟩ .admission
  | resolve (beforeRows afterRows : List Phase) (frozen : Bool) :
      Step limit ⟨beforeRows ++ .awaiting :: afterRows, frozen⟩
        ⟨beforeRows ++ callbackResult :: afterRows, frozen⟩ .callback
  | frame (s : State) : Step limit s s .outside

def phaseRank : Phase → Nat
  | .prepared => 1
  | .awaiting => 2
  | .resolved => 3

def Rank (s : State) : Nat := (s.rows.map phaseRank).sum + if s.frozen then 1 else 0

def InfinitelyOften (condition : Nat → Prop) : Prop := ∀ n, ∃ m, n ≤ m ∧ condition m

def WeakFair (enabled occurs : Nat → Prop) : Prop :=
  InfinitelyOften (fun n => ¬enabled n) ∨ InfinitelyOften occurs

def replaceOne (before after : Phase) : List Phase → List (List Phase)
  | [] => []
  | phase :: tail =>
    (if phase = before then [after :: tail] else []) ++
      (replaceOne before after tail).map (phase :: ·)

def successors (limit : Nat) (s : State) : List (Action × State) :=
  (if s.frozen then [] else
    (if s.rows.length < limit then
      [(.producer, { s with rows := s.rows ++ [ProducedPhase true] }),
       (.producer, { s with rows := s.rows ++ [ProducedPhase false] })]
     else [(.producer, { s with frozen := true })]) ++
    [(.outside, { s with frozen := true })]) ++
  (replaceOne .prepared .awaiting s.rows).map (fun rows => (.admission, { s with rows })) ++
  (replaceOne .awaiting callbackResult s.rows).map (fun rows => (.callback, { s with rows }))

def reachable (limit : Nat) : Nat → List State
  | 0 => [⟨[], false⟩]
  | steps + 1 =>
    let prior := reachable limit steps
    let seen := prior.foldl (fun (seen : Std.HashSet State) s => seen.insert s) {}
    (prior.foldl (fun states s => (successors limit s).foldl (fun acc next => acc.insert next.2) states) seen).toList

def badEdges (limit steps : Nat) : List (State × Action × State) :=
  (reachable limit steps).flatMap fun before => (successors limit before).filterMap fun (action, after) =>
    if after.rows.length ≤ limit ∧ Rank before ≤ Rank after ∧
        (action ≠ .outside → Rank before < Rank after) then none else some (before, action, after)

def admissionVectors : List (Phase × Bool × Bool × Bool × Bool × Bool × Bool) :=
  [Phase.prepared, .awaiting, .resolved].flatMap fun phase =>
    [false, true].flatMap fun terminal => [false, true].flatMap fun closed =>
      [false, true].flatMap fun dead => [false, true].map fun frozen =>
        (phase, terminal, closed, dead, frozen, decide (AcceptEnabled phase terminal closed dead frozen),
         decide (RejectEnabled phase terminal closed dead))

#guard (badEdges 5 16).isEmpty
#guard (reachable 5 16).length == 728
#guard (reachable 5 16).contains ⟨[], true⟩
#guard (reachable 5 16).contains ⟨[.prepared], true⟩
#guard (reachable 5 16).contains ⟨[.awaiting, .resolved], true⟩
#guard (reachable 5 16).contains ⟨List.replicate 5 .resolved, true⟩
#guard admissionVectors.length == 48
#guard admissionVectors.all fun (phase, terminal, _, _, _, accept, reject) =>
  (accept || reject) == ((phase == .prepared) && !terminal)
#eval (reachable 5 16).length
#eval ((reachable 5 16).map (fun s => (successors 5 s).length)).sum
#eval badEdges 5 16
#eval do
  for (phase, terminal, closed, dead, frozen, accept, reject) in admissionVectors do
    IO.println s!"VECTOR {repr phase} {terminal} {closed} {dead} {frozen} {accept} {reject}"

theorem admission_guard_exact (phase : Phase) (terminal closed dead frozen : Bool) :
    (AcceptEnabled phase terminal closed dead frozen ∨ RejectEnabled phase terminal closed dead) ↔
    phase = .prepared ∧ terminal = false := by
  cases phase <;> cases terminal <;> cases closed <;> cases dead <;> cases frozen <;> decide

theorem rows_stay_within_bound {limit : Nat} {before after : State} {action : Action}
    (edge : Step limit before after action) (bounded : before.rows.length ≤ limit) :
    after.rows.length ≤ limit := by
  cases edge <;> (try simp only [List.length_append, List.length_cons, List.length_nil] at *) <;> omega

private theorem rank_edge_facts {limit : Nat} {before after : State} {action : Action}
    (edge : Step limit before after action) : Rank before ≤ Rank after ∧
    (action ≠ .outside → Rank before < Rank after) ∧ (Rank before = Rank after → before = after) := by
  cases edge with
  | produce s room isOpen _ =>
    cases room <;> simp [Rank, ProducedPhase, phaseRank, isOpen, List.sum_append] <;> omega
  | freeze s isOpen _ =>
    simp [Rank, isOpen] <;> omega
  | callClose =>
    cases before with
    | mk rows frozen => cases frozen <;> simp [Rank] <;> omega
  | admit beforeRows afterRows frozen =>
    simp [Rank, phaseRank, List.sum_append] <;> omega
  | resolve beforeRows afterRows frozen =>
    simp [Rank, phaseRank, callbackResult, List.sum_append] <;> omega
  | frame s => simp

theorem rank_monotone {limit : Nat} {before after : State} {action : Action}
    (edge : Step limit before after action) : Rank before ≤ Rank after := by
  exact (rank_edge_facts edge).1

theorem scheduled_progress {limit : Nat} {before after : State} {action : Action}
    (edge : Step limit before after action) (modeled : action ≠ .outside) : Rank before < Rank after := by
  exact (rank_edge_facts edge).2.1 modeled

theorem rank_bounded {s : State} {limit : Nat} (bounded : s.rows.length ≤ limit) :
    Rank s ≤ 3 * limit + 1 := by
  have scoreBound (rows : List Phase) : (rows.map phaseRank).sum ≤ 3 * rows.length := by
    induction rows with
    | nil => simp
    | cons first tail ih =>
      cases first <;> simp [phaseRank] <;> omega
  have h := scoreBound s.rows
  unfold Rank
  split <;> omega

theorem same_rank_same_projection {limit : Nat} {before after : State} {action : Action}
    (edge : Step limit before after action) (unchangedRank : Rank before = Rank after) : before = after := by
  exact (rank_edge_facts edge).2.2 unchangedRank

private theorem adjacent_monotone_le (score : Nat → Nat)
    (edges : ∀ n, score n ≤ score (n + 1)) (a b : Nat) (h : a ≤ b) : score a ≤ score b := by
  induction b with
  | zero =>
    have eq : a = 0 := by omega
    exact Nat.le_of_eq (congrArg score eq)
  | succ b ih =>
    by_cases eq : a = b + 1
    · exact Nat.le_of_eq (congrArg score eq)
    · exact Nat.le_trans (ih (by omega)) (edges b)

private theorem bounded_rank_stabilizes (score : Nat → Nat) (bound : Nat)
    (edges : ∀ n, score n ≤ score (n + 1)) (bounded : ∀ n, score n ≤ bound) :
    ∃ k, ∀ n, k ≤ n → score n = score k := by
  induction bound with
  | zero =>
    refine ⟨0, ?_⟩
    intro n _
    have a := bounded n
    have b := bounded 0
    omega
  | succ bound ih =>
    by_cases reaches : ∃ k, score k = bound + 1
    · obtain ⟨k, hk⟩ := reaches
      refine ⟨k, ?_⟩
      intro n hn
      have a := adjacent_monotone_le score edges k n hn
      have b := bounded n
      omega
    · apply ih
      intro n
      have a := bounded n
      have b : score n ≠ bound + 1 := fun h => reaches ⟨n, h⟩
      omega

private theorem fair_group_cannot_stay_enabled (enabled occurs : Nat → Prop) (k : Nat)
    (fair : WeakFair enabled occurs) (absent : ∀ n, k ≤ n → ¬occurs n)
    (continuous : ∀ n, k ≤ n → enabled n) : False := by
  rcases fair with disabled | occurrence
  · obtain ⟨n, hn, h⟩ := disabled k
    exact h (continuous n hn)
  · obtain ⟨n, hn, h⟩ := occurrence k
    exact absent n hn h

theorem trace_eventually_settles (limit : Nat) (run : Nat → State) (action : Nat → Action)
    (terminal : Nat → Bool) (initial : run 0 = ⟨[], false⟩)
    (edge : ∀ n, Step limit (run n) (run (n + 1)) (action n))
    (terminalSettled : ∀ n, terminal n = true → Settled (run n))
    (producerFair : WeakFair (fun n => ReadyToFreeze limit (run n) (terminal n))
      (fun n => action n = .producer))
    (admissionFair : WeakFair (fun n => ReadyToAdmit (run n) (terminal n))
      (fun n => action n = .admission))
    (callbackFair : WeakFair (fun n => ReadyToResolve (run n)) (fun n => action n = .callback)) :
    ∃ n, ∀ m, n ≤ m → Settled (run m) := by
  have rowsBounded (n : Nat) : (run n).rows.length ≤ limit := by
    induction n with
    | zero => simp [initial]
    | succ n ih => exact rows_stay_within_bound (edge n) ih
  obtain ⟨k, rankStable⟩ := bounded_rank_stabilizes (fun n => Rank (run n)) (3 * limit + 1)
    (fun n => rank_monotone (edge n)) (fun n => rank_bounded (rowsBounded n))
  have equalRank (n : Nat) (hn : k ≤ n) : Rank (run n) = Rank (run (n + 1)) :=
    (rankStable n hn).trans (rankStable (n + 1) (by omega)).symm
  have stableOffset (d : Nat) : run (k + d) = run k := by
    induction d with
    | zero => simp
    | succ d ih =>
      have st := same_rank_same_projection (edge (k + d)) (equalRank (k + d) (by omega))
      simpa only [Nat.add_assoc] using st.symm.trans ih
  have stable (n : Nat) (hn : k ≤ n) : run n = run k := by
    have index : k + (n - k) = n := by omega
    simpa only [index] using stableOffset (n - k)
  have noAction (wanted : Action) (modeled : wanted ≠ .outside) (n : Nat) (hn : k ≤ n) :
      action n ≠ wanted := by
    intro equality
    have nonOutside : action n ≠ .outside := fun outside => modeled (equality.symm.trans outside)
    have progressed := scheduled_progress (edge n) nonOutside
    exact (Nat.ne_of_lt progressed) (equalRank n hn)
  refine ⟨k, fun n hn => ?_⟩
  rw [stable n hn]
  by_cases notSettled : Settled (run k)
  · exact notSettled
  exfalso
  have nonterminal (m : Nat) (hm : k ≤ m) : terminal m = false := by
    cases h : terminal m with
    | false => rfl
    | true =>
      have settled := terminalSettled m h
      rw [stable m hm] at settled
      exact False.elim (notSettled settled)
  have frozen : (run k).frozen = true := by
    cases h : (run k).frozen with
    | true => rfl
    | false =>
      have continuous (m : Nat) (hm : k ≤ m) : ReadyToFreeze limit (run m) (terminal m) := by
        unfold ReadyToFreeze
        rw [stable m hm]
        refine ⟨h, ?_⟩
        have b := rowsBounded k
        by_cases less : (run k).rows.length < limit
        · exact Or.inl ⟨less, nonterminal m hm⟩
        · exact Or.inr (by omega)
      exact False.elim (fair_group_cannot_stay_enabled _ _ k producerFair (noAction .producer (by decide)) continuous)
  apply notSettled
  refine ⟨frozen, ?_⟩
  intro phase member
  cases phase with
  | resolved => rfl
  | prepared =>
    have continuous (m : Nat) (hm : k ≤ m) : ReadyToAdmit (run m) (terminal m) := by
      unfold ReadyToAdmit
      exact ⟨(stable m hm).symm ▸ member, nonterminal m hm⟩
    exact False.elim (fair_group_cannot_stay_enabled _ _ k admissionFair (noAction .admission (by decide)) continuous)
  | awaiting =>
    have continuous (m : Nat) (hm : k ≤ m) : ReadyToResolve (run m) := by
      unfold ReadyToResolve
      exact (stable m hm).symm ▸ member
    exact False.elim (fair_group_cannot_stay_enabled _ _ k callbackFair (noAction .callback (by decide)) continuous)

end TemperatureDirect5AdmissionFair

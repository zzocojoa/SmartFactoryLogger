import Lean

/-!
Projection of the grouped weak fairness in `tla/TemperatureOutputHandover.tla`
(SHA256 `a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1`).
The original `Next` and `WF_vars` groups are at 448–452. `DrainTerminates`
and `CallerReturns` are at 533–534. Each group is a separate predicate on
an admitted pair. In particular, one shared `Refuse` (272–276) can satisfy
several `FileStep(s)` groups. Steps for which the state tuple is unchanged
never count as fair occurrences. `Done` (447) uses the same stutter semantics.

`Projection.groups` is per concrete edge, in both directions. Independently
matching the different labels to different concrete representatives would
not suffice. `nextLift` requires a lift from every representative of the
current class; this preserves enabledness and lets us reconstruct an infinite
concrete trace using the same sequence of observations. Initial states lift
too. State observations must factor through the projection. These are local
premises, not assumed eventualities or claims about TLC's implementation.

One candidate mapping retains a/f/e/t/p, caller, refused, and foreignTried,
without replacing the original Next or WF. `wake` is initialized, written,
and framed; no explicit action guard reads it. Retain `foreignAccepted` as
well unless its false value on the admitted state domain is proved, since
OriginalIdentity reads it (504–506). A per-action equivalence proof for this
candidate and the actual checker `VIEW` are separate obligations. The small
two-label fixture below checks the abstraction contract, not the developer PC
runtime or the original TLA state space. Indices are mathematical naturals.
-/

namespace TemperatureProjectionFairness

universe u v w

structure Graph (State : Type u) (Group : Type w) where
  initial : State → Prop
  next : State → State → Prop
  label : Group → State → State → Prop

def Admitted {S : Type u} {G : Type w} (g : Graph S G) (before after : S) : Prop :=
  before = after ∨ g.next before after

def GroupStep {S : Type u} {G : Type w} (g : Graph S G) (group : G) (before after : S) : Prop :=
  before ≠ after ∧ g.next before after ∧ g.label group before after

def Enabled {S : Type u} {G : Type w} (g : Graph S G) (group : G) (before : S) : Prop :=
  ∃ after, GroupStep g group before after

def Behavior {S : Type u} {G : Type w} (g : Graph S G) (run : Nat → S) : Prop :=
  g.initial (run 0) ∧ ∀ n, Admitted g (run n) (run (n + 1))

def InfinitelyOften (property : Nat → Prop) : Prop := ∀ n, ∃ m, n ≤ m ∧ property m

def WeakFair (enabled occurs : Nat → Prop) : Prop :=
  InfinitelyOften (fun n => ¬ enabled n) ∨ InfinitelyOften occurs

def FairTrace {S : Type u} {G : Type w} (g : Graph S G) (run : Nat → S) : Prop :=
  ∀ group, WeakFair (fun n => Enabled g group (run n)) (fun n => GroupStep g group (run n) (run (n + 1)))

structure Projection {S : Type u} {T : Type v} {G : Type w}
    (original : Graph S G) (projected : Graph T G) (q : S → T) : Prop where
  initSound : ∀ s, original.initial s → projected.initial (q s)
  initLift : ∀ t, projected.initial t → ∃ s, original.initial s ∧ q s = t
  nextSound : ∀ s s', original.next s s' → Admitted projected (q s) (q s')
  nextLift : ∀ s t, projected.next (q s) t → ∃ s', original.next s s' ∧ q s' = t
  groups : ∀ group s s', Admitted original s s' →
    (GroupStep original group s s' ↔ GroupStep projected group (q s) (q s'))

structure Observations (State : Type u) where
  safe : State → Prop
  terminal : State → Prop
  waiting : State → Prop
  returned : State → Prop

def Agree {S : Type u} {T : Type v} (q : S → T) (source : Observations S) (target : Observations T) : Prop :=
  ∀ s, (source.safe s ↔ target.safe (q s)) ∧ (source.terminal s ↔ target.terminal (q s)) ∧
    (source.waiting s ↔ target.waiting (q s)) ∧ (source.returned s ↔ target.returned (q s))

def Safe {S : Type u} (obs : Observations S) (run : Nat → S) : Prop := ∀ n, obs.safe (run n)

def DrainTerminates {S : Type u} (permanentRefusal : Prop) (obs : Observations S) (run : Nat → S) : Prop :=
  ¬ permanentRefusal → ∃ n, obs.terminal (run n)

def CallerReturns {S : Type u} (obs : Observations S) (run : Nat → S) : Prop :=
  ∀ n, obs.waiting (run n) → ∃ m, n ≤ m ∧ obs.returned (run m)

theorem enabled_equiv {S : Type u} {T : Type v} {G : Type w}
    {original : Graph S G} {projected : Graph T G} {q : S → T} (cert : Projection original projected q)
    (group : G) (s : S) : Enabled original group s ↔ Enabled projected group (q s) := by
  constructor
  · rintro ⟨s', step⟩
    exact ⟨q s', (cert.groups group s s' (Or.inr step.2.1)).1 step⟩
  · rintro ⟨t, step⟩
    obtain ⟨s', next, equal⟩ := cert.nextLift s t step.2.1
    exact ⟨s', (cert.groups group s s' (Or.inr next)).2 (by rwa [equal])⟩

theorem successor_equiv {S : Type u} {T : Type v} {G : Type w}
    {original : Graph S G} {projected : Graph T G} {q : S → T} (cert : Projection original projected q)
    (s : S) (t : T) (visible : q s ≠ t) :
    (∃ s', original.next s s' ∧ q s' = t) ↔ projected.next (q s) t := by
  constructor
  · rintro ⟨s', next, equal⟩
    rcases cert.nextSound s s' next with collapsed | visibleNext
    · exact False.elim (visible (collapsed.trans equal))
    · rwa [equal] at visibleNext
  · exact cert.nextLift s t

theorem fairness_equiv {S : Type u} {T : Type v} {G : Type w}
    {original : Graph S G} {projected : Graph T G} {q : S → T} (cert : Projection original projected q)
    {run : Nat → S} {other : Nat → T} (behavior : Behavior original run)
    (correspond : ∀ n, q (run n) = other n) : FairTrace original run ↔ FairTrace projected other := by
  have enabled (group : G) : (fun n => Enabled original group (run n)) =
      (fun n => Enabled projected group (other n)) := by
    funext n
    apply propext
    simpa only [correspond n] using enabled_equiv cert group (run n)
  have step (group : G) : (fun n => GroupStep original group (run n) (run (n + 1))) =
      (fun n => GroupStep projected group (other n) (other (n + 1))) := by
    funext n
    apply propext
    simpa only [correspond n, correspond (n + 1)] using cert.groups group (run n) (run (n + 1)) (behavior.2 n)
  constructor
  · intro fair group
    simpa only [enabled group, step group] using fair group
  · intro fair group
    simpa only [← enabled group, ← step group] using fair group

theorem observations_class_constant {S : Type u} {T : Type v} {q : S → T}
    {source : Observations S} {target : Observations T} (agree : Agree q source target)
    {x y : S} (same : q x = q y) :
    (source.safe x ↔ source.safe y) ∧ (source.terminal x ↔ source.terminal y) ∧
      (source.waiting x ↔ source.waiting y) ∧ (source.returned x ↔ source.returned y) := by
  obtain ⟨hxSafe, hxTerminal, hxWaiting, hxReturned⟩ := agree x
  obtain ⟨hySafe, hyTerminal, hyWaiting, hyReturned⟩ := agree y
  rw [same] at hxSafe hxTerminal hxWaiting hxReturned
  exact ⟨hxSafe.trans hySafe.symm, hxTerminal.trans hyTerminal.symm,
    hxWaiting.trans hyWaiting.symm, hxReturned.trans hyReturned.symm⟩

theorem obligations_equiv {S : Type u} {T : Type v} {q : S → T}
    {source : Observations S} {target : Observations T} (agree : Agree q source target)
    (permanentRefusal : Prop) {run : Nat → S} {other : Nat → T}
    (correspond : ∀ n, q (run n) = other n) :
    (Safe source run ↔ Safe target other) ∧
      (DrainTerminates permanentRefusal source run ↔ DrainTerminates permanentRefusal target other) ∧
      (CallerReturns source run ↔ CallerReturns target other) := by
  have pointwise (n : Nat) : (source.safe (run n) ↔ target.safe (other n)) ∧
      (source.terminal (run n) ↔ target.terminal (other n)) ∧
      (source.waiting (run n) ↔ target.waiting (other n)) ∧
      (source.returned (run n) ↔ target.returned (other n)) := by
    simpa only [correspond n] using agree (run n)
  refine ⟨?_, ?_, ?_⟩
  · exact ⟨fun safe n => (pointwise n).1.mp (safe n), fun safe n => (pointwise n).1.mpr (safe n)⟩
  · constructor
    · intro drains noRefusal
      obtain ⟨n, terminal⟩ := drains noRefusal
      exact ⟨n, (pointwise n).2.1.mp terminal⟩
    · intro drains noRefusal
      obtain ⟨n, terminal⟩ := drains noRefusal
      exact ⟨n, (pointwise n).2.1.mpr terminal⟩
  · constructor
    · intro returns n waiting
      obtain ⟨m, lower, returned⟩ := returns n ((pointwise n).2.2.1.mpr waiting)
      exact ⟨m, lower, (pointwise m).2.2.2.mp returned⟩
    · intro returns n waiting
      obtain ⟨m, lower, returned⟩ := returns n ((pointwise n).2.2.1.mp waiting)
      exact ⟨m, lower, (pointwise m).2.2.2.mpr returned⟩

theorem project_fair_behavior {S : Type u} {T : Type v} {G : Type w}
    {original : Graph S G} {projected : Graph T G} {q : S → T} (cert : Projection original projected q)
    {run : Nat → S} (behavior : Behavior original run) (fair : FairTrace original run) :
    Behavior projected (q ∘ run) ∧ FairTrace projected (q ∘ run) := by
  constructor
  · refine ⟨cert.initSound _ behavior.1, ?_⟩
    intro n
    rcases behavior.2 n with same | next
    · exact Or.inl (congrArg q same)
    · exact cert.nextSound _ _ next
  · exact (fairness_equiv cert behavior (fun _ => rfl)).mp fair

theorem lift_fair_behavior {S : Type u} {T : Type v} {G : Type w}
    {original : Graph S G} {projected : Graph T G} {q : S → T} (cert : Projection original projected q)
    {other : Nat → T} (behavior : Behavior projected other) (fair : FairTrace projected other) :
    ∃ run, Behavior original run ∧ FairTrace original run ∧ ∀ n, q (run n) = other n := by
  classical
  have rooted := cert.initLift (other 0) behavior.1
  let initial : { s : S // q s = other 0 } :=
    ⟨Classical.choose rooted, (Classical.choose_spec rooted).2⟩
  have liftStep (n : Nat) (current : { s : S // q s = other n }) :
      ∃ s', q s' = other (n + 1) ∧ Admitted original current.val s' := by
    rcases behavior.2 n with same | next
    · exact ⟨current.val, current.property.trans same, Or.inl rfl⟩
    · obtain ⟨s', edge, equal⟩ := cert.nextLift current.val (other (n + 1)) (by rwa [current.property])
      exact ⟨s', equal, Or.inr edge⟩
  let trace : (n : Nat) → { s : S // q s = other n } := Nat.rec
    (motive := fun n => { s : S // q s = other n }) initial
    (fun n previous => ⟨Classical.choose (liftStep n previous), (Classical.choose_spec (liftStep n previous)).1⟩)
  let run (n : Nat) : S := (trace n).val
  have path : Behavior original run := by
    refine ⟨(Classical.choose_spec rooted).1, ?_⟩
    intro n
    exact (Classical.choose_spec (liftStep n (trace n))).2
  have correspond (n : Nat) : q (run n) = other n := (trace n).property
  exact ⟨run, path, (fairness_equiv cert path correspond).mpr fair, correspond⟩

def concreteLabel (group : Bool) (before after : Bool × Bool) : Bool :=
  (!before.1 && after.1) || (group && before.1 && !after.1)

def projectedLabel (group before after : Bool) : Bool :=
  if group then before != after else !before && after

def fixtureStates : List (Bool × Bool) := [false, true].flatMap fun visible =>
  [false, true].map fun hidden => (visible, hidden)

def fixtureVectors : List (Bool × (Bool × Bool) × (Bool × Bool) × Bool × Bool) :=
  [false, true].flatMap fun group => fixtureStates.flatMap fun before => fixtureStates.map fun after =>
    (group, before, after, concreteLabel group before after, projectedLabel group before.1 after.1)

def concreteGraph : Graph (Bool × Bool) Bool :=
  ⟨fun s => s.1 = false, fun _ _ => True, fun group before after => concreteLabel group before after = true⟩

def projectedGraph : Graph Bool Bool :=
  ⟨fun s => s = false, fun _ _ => True, fun group before after => projectedLabel group before after = true⟩

def fixtureRun (n : Nat) : Bool := decide (n % 2 = 1)

def fixtureObs : Observations Bool := ⟨fun _ => True, (· = true), (· = false), (· = true)⟩

def sourceFixtureObs : Observations (Bool × Bool) :=
  ⟨fun _ => True, fun s => s.1 = true, fun s => s.1 = false, fun s => s.1 = true⟩

#guard fixtureVectors.length = 32
#guard fixtureVectors.all (fun (_, _, _, a, b) => a == b)
#guard [false, true].all (fun group => projectedLabel group false true)
#guard !(concreteLabel true (false, false) (false, true))
#guard (List.range 5).map fixtureRun == [false, true, false, true, false]
#eval fixtureVectors

theorem fixture_projection : Projection concreteGraph projectedGraph Prod.fst := by
  refine ⟨?_, ?_, ?_, ?_, ?_⟩
  · exact fun _ proof => proof
  · exact fun target proof => ⟨(target, false), proof, rfl⟩
  · exact fun _ _ _ => Or.inr trivial
  · exact fun _ target _ => ⟨(target, false), trivial, rfl⟩
  · rintro group ⟨a, x⟩ ⟨b, y⟩ _
    cases group <;> cases a <;> cases x <;> cases b <;> cases y <;>
      simp [GroupStep, concreteGraph, projectedGraph, concreteLabel, projectedLabel]

theorem fixture_same_trace :
    ∃ run, Behavior concreteGraph run ∧ FairTrace concreteGraph run ∧
      (∀ n, (run n).1 = fixtureRun n) ∧ Safe sourceFixtureObs run ∧
      DrainTerminates False sourceFixtureObs run ∧ CallerReturns sourceFixtureObs run := by
  have even (n : Nat) : fixtureRun (2 * n) = false := by
    simp [fixtureRun]
  have odd (n : Nat) : fixtureRun (2 * n + 1) = true := by
    simp [fixtureRun, show (2 * n + 1) % 2 = 1 by omega]
  have behavior : Behavior projectedGraph fixtureRun := ⟨rfl, fun _ => Or.inr trivial⟩
  have fair : FairTrace projectedGraph fixtureRun := by
    intro group
    right
    intro n
    refine ⟨2 * n, by omega, ?_⟩
    change GroupStep projectedGraph group (fixtureRun (2 * n)) (fixtureRun (2 * n + 1))
    rw [even n, odd n]
    cases group <;> simp [GroupStep, projectedGraph, projectedLabel]
  obtain ⟨run, path, originalFair, correspond⟩ := lift_fair_behavior fixture_projection behavior fair
  have agree : Agree Prod.fst sourceFixtureObs fixtureObs := fun _ => ⟨Iff.rfl, Iff.rfl, Iff.rfl, Iff.rfl⟩
  obtain ⟨safety, drain, caller⟩ := obligations_equiv agree False correspond
  refine ⟨run, path, originalFair, correspond, safety.mpr (fun _ => trivial), ?_, ?_⟩
  · exact drain.mpr (fun _ => ⟨1, odd 0⟩)
  · exact caller.mpr (fun n _ => ⟨2 * n + 1, by omega, odd n⟩)

end TemperatureProjectionFairness

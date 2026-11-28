import Model.TemperatureProjectionFairness

/-!
Deleting at most two observer steps from grouped weak fairness. The source is
`tla/TemperatureOutputHandover.tla`, SHA256
`a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1`.

* Init (177) clears both latches. Refuse(s) (272–275) sets the shared `refused`
  latch and `wake`. Every owning group with the same guard can label that edge.
  ForeignAttempt (432–437) sets `foreignTried`, `foreignAccepted`, and
  `t.foreign`. Both latches persist after setting. The two publisher refusals
  (403–406, 418–421) are retained steps.
* The trial `ObserverTrial.tla` (7–20) deletes the two actions, but its literal
  view retains all of `t`. For Items > 0, ForeignAttempt actually changes
  `t.foreign` from its initial zero (173) to `2*Items+1`. A source certificate
  must account for this coordinate and prove its TypeOK bound (477), and
  justify preservation of the `foreignAccepted` observation (504–506) using
  the binding definitions (106–112). `wake` is written and framed without an
  explicit guard reading it. `RetiredEarly` (549) is a separate reachability
  goal. The two latch-dependent reachability observations are `RefusedOwned`
  (538) and `ForeignRejected` (550).
* To transport original `Spec` (448–452), the assumptions concern the
  projected initial state, retained successors, simultaneous retained fairness
  labels, and enabling at each concrete representative. For forward transfer
  the enabling implication goes from observer to original. Original FileStep
  can also be enabled solely by Refuse while its latch is clear. State
  predicates must agree over the chosen domain, including TypeOK, the other
  required safety predicates and the predicates of DrainTerminates and
  CallerReturns (533–534). An invariant-restricted state type may be used,
  with an independent proof that initiality and admitted edges stay in it.

The Lean proof is over natural time indices and a labeled state graph. It
does not discharge the source-level relation, validate a TLC fingerprint view,
or assert an exhaustive run result for direct5. A finite fixture exercises
both deletions and a retained step in two groups. The reverse witness shows
why finite occurrences alone do not imply reverse fairness for a given lift.
-/

namespace TemperatureFiniteObservers

open TemperatureProjectionFairness

universe u v w

inductive Omission where
  | refuse
  | foreign
  deriving DecidableEq, Repr

def marks (before after : Bool) : Bool := !before && after

structure ObserverProjection {S : Type u} {T : Type v} {G : Type w}
    (original : Graph S G) (observer : Graph T G) (q : S → T)
    (omission : S → S → Option Omission) (latch : Omission → S → Bool) : Prop where
  initSound : ∀ s, original.initial s → observer.initial (q s)
  retainedSound : ∀ s s', Admitted original s s' → omission s s' = none → Admitted observer (q s) (q s')
  omittedStutters : ∀ s s' tag, Admitted original s s' → omission s s' = some tag → q s = q s'
  retainedLabels : ∀ group s s', GroupStep original group s s' → omission s s' = none →
    GroupStep observer group (q s) (q s')
  enabledSound : ∀ group s, Enabled observer group (q s) → Enabled original group s
  latchPersists : ∀ tag s s', Admitted original s s' → latch tag s = true → latch tag s' = true
  omittedConsumes : ∀ s s' tag, Admitted original s s' → omission s s' = some tag →
    marks (latch tag s) (latch tag s') = true

theorem marks_iff {before after : Bool} : marks before after = true ↔ before = false ∧ after = true := by
  cases before <;> cases after <;> decide

theorem latch_persists_to {flag : Nat → Bool}
    (oneStep : ∀ n, flag n = true → flag (n + 1) = true)
    {n m : Nat} (le : n ≤ m) (set : flag n = true) : flag m = true := by
  induction m with
  | zero => simpa only [show n = 0 by omega] using set
  | succ m ih =>
    by_cases lower : n ≤ m
    · exact oneStep m (ih lower)
    · simpa only [show n = m + 1 by omega] using set

theorem omission_at_most_once {schedule : Nat → Option Omission} {latch : Omission → Nat → Bool}
    (persistent : ∀ tag n, latch tag n = true → latch tag (n + 1) = true)
    (consumes : ∀ tag n, schedule n = some tag → marks (latch tag n) (latch tag (n + 1)) = true)
    {tag : Omission} {n m : Nat} (first : schedule n = some tag) (second : schedule m = some tag) : n = m := by
  have cannotFollow {i j : Nat} (before : i < j)
      (atI : schedule i = some tag) (atJ : schedule j = some tag) : False := by
    have setAtJ := latch_persists_to (persistent tag) (show i + 1 ≤ j by omega) (marks_iff.mp (consumes tag i atI)).2
    have clearAtJ := (marks_iff.mp (consumes tag j atJ)).1
    exact Bool.noConfusion (setAtJ.symm.trans clearAtJ)
  rcases Nat.lt_trichotomy n m with less | equal | greater
  · exact False.elim (cannotFollow less first second)
  · exact equal
  · exact False.elim (cannotFollow greater second first)

theorem finite_omission_cutoff {schedule : Nat → Option Omission}
    (once : ∀ tag n m, schedule n = some tag → schedule m = some tag → n = m) :
    ∃ cutoff, ∀ n, cutoff ≤ n → schedule n = none := by
  classical
  have bounded (tag : Omission) : ∃ cutoff, ∀ n, cutoff ≤ n → schedule n ≠ some tag := by
    by_cases happens : ∃ earlier, schedule earlier = some tag
    · obtain ⟨earlier, hit⟩ := happens
      refine ⟨earlier + 1, fun n lower observed => ?_⟩
      have equal := once tag earlier n hit observed
      omega
    · exact ⟨0, fun n _ observed => happens ⟨n, observed⟩⟩
  obtain ⟨r, refused⟩ := bounded .refuse
  obtain ⟨f, foreign⟩ := bounded .foreign
  refine ⟨max r f, fun n lower => ?_⟩
  cases h : schedule n with
  | none => rfl
  | some tag =>
    cases tag
    · exact False.elim (refused n (by omega) h)
    · exact False.elim (foreign n (by omega) h)

theorem project_fair_behavior {S : Type u} {T : Type v} {G : Type w}
    {original : Graph S G} {observer : Graph T G} {q : S → T}
    {omission : S → S → Option Omission} {latch : Omission → S → Bool}
    (cert : ObserverProjection original observer q omission latch) {run : Nat → S}
    (behavior : Behavior original run) (fair : FairTrace original run) :
    Behavior observer (q ∘ run) ∧ FairTrace observer (q ∘ run) := by
  refine ⟨⟨cert.initSound _ behavior.1, ?_⟩, ?_⟩
  · intro n
    cases tag : omission (run n) (run (n + 1)) with
    | none => exact cert.retainedSound _ _ (behavior.2 n) tag
    | some dropped => exact Or.inl (cert.omittedStutters _ _ dropped (behavior.2 n) tag)
  · have persistent (tag : Omission) (n : Nat) (set : latch tag (run n) = true) :=
      cert.latchPersists tag _ _ (behavior.2 n) set
    have consumes (tag : Omission) (n : Nat) (hit : omission (run n) (run (n + 1)) = some tag) :=
      cert.omittedConsumes _ _ tag (behavior.2 n) hit
    obtain ⟨cutoff, tail⟩ := finite_omission_cutoff (fun _ _ _ => omission_at_most_once persistent consumes)
    intro group
    rcases fair group with disabled | occurs
    · left
      intro n
      obtain ⟨m, lower, h⟩ := disabled n
      exact ⟨m, lower, fun enabled => h (cert.enabledSound group (run m) enabled)⟩
    · right
      intro n
      obtain ⟨m, lower, step⟩ := occurs (max n cutoff)
      exact ⟨m, by omega, cert.retainedLabels group _ _ step (tail m (by omega))⟩

theorem transfer_required_obligations {S : Type u} {T : Type v} {G : Type w}
    {original : Graph S G} {observer : Graph T G} {q : S → T}
    {omission : S → S → Option Omission} {latch : Omission → S → Bool}
    (cert : ObserverProjection original observer q omission latch)
    {source : Observations S} {target : Observations T} (agree : Agree q source target)
    (permanentRefusal : Prop)
    (checked : ∀ other, Behavior observer other → FairTrace observer other →
      Safe target other ∧ DrainTerminates permanentRefusal target other ∧ CallerReturns target other)
    {run : Nat → S} (behavior : Behavior original run) (fair : FairTrace original run) :
    Safe source run ∧ DrainTerminates permanentRefusal source run ∧ CallerReturns source run := by
  obtain ⟨path, projectedFair⟩ := project_fair_behavior cert behavior fair
  obtain ⟨safety, drain, caller⟩ := obligations_equiv agree permanentRefusal
    (other := q ∘ run) (fun _ => rfl)
  obtain ⟨safe, drains, returns⟩ := checked _ path projectedFair
  exact ⟨safety.mpr safe, drain.mpr drains, caller.mpr returns⟩

/-- Reverse fairness for a representative lift. Tail enabling is an
    independent premise: a latent omitted action may remain enabled forever. -/
theorem fair_representative_lift {S : Type u} {T : Type v} {G : Type w}
    {original : Graph S G} {observer : Graph T G} {q : S → T}
    {run : Nat → S} (fair : FairTrace observer (q ∘ run))
    (liftLabels : ∀ group n, GroupStep observer group (q (run n)) (q (run (n + 1))) →
      GroupStep original group (run n) (run (n + 1)))
    (tailEnabled : ∀ group, ∃ cutoff, ∀ n, cutoff ≤ n →
      Enabled original group (run n) → Enabled observer group (q (run n))) :
    FairTrace original run := by
  intro group
  rcases fair group with disabled | occurs
  · left
    obtain ⟨cutoff, tail⟩ := tailEnabled group
    intro n
    obtain ⟨m, lower, h⟩ := disabled (max n cutoff)
    exact ⟨m, by omega, fun enabled => h (tail m (by omega) enabled)⟩
  · right
    intro n
    obtain ⟨m, lower, step⟩ := occurs n
    exact ⟨m, lower, liftLabels group m step⟩

abbrev FixtureState := Bool × (Bool × Bool)

def fixtureOmit (before after : FixtureState) : Option Omission :=
  if marks before.2.1 after.2.1 then some .refuse
  else if marks before.2.2 after.2.2 then some .foreign else none

def fixtureLatch : Omission → FixtureState → Bool
  | .refuse, s => s.2.1
  | .foreign, s => s.2.2

def fixtureOriginal : Graph FixtureState Bool :=
  ⟨fun s => s = (false, false, false),
    fun before after =>
      (marks before.1 after.1 = true ∧ before.2 = after.2) ∨
      (before.1 = after.1 ∧ marks before.2.1 after.2.1 = true ∧ before.2.2 = after.2.2) ∨
      (before.1 = after.1 ∧ before.2.1 = after.2.1 ∧ marks before.2.2 after.2.2 = true),
    fun _ before after => marks before.1 after.1 = true ∨ marks before.2.1 after.2.1 = true⟩

def fixtureObserver : Graph Bool Bool :=
  ⟨(· = false), fun before after => marks before after = true,
    fun _ before after => marks before after = true⟩

def fixtureRun (n : Nat) : FixtureState :=
  (decide (3 ≤ n), decide (1 ≤ n), decide (2 ≤ n))

def fixtureStates : List FixtureState := [false, true].flatMap fun progress =>
  [false, true].flatMap fun refused => [false, true].map fun foreign => (progress, refused, foreign)

def accepts (before after : FixtureState) : Bool :=
  (marks before.1 after.1 && before.2 == after.2) ||
    (before.1 == after.1 && marks before.2.1 after.2.1 && before.2.2 == after.2.2) ||
    (before.1 == after.1 && before.2.1 == after.2.1 && marks before.2.2 after.2.2)

def fixtureBadPairs : List (FixtureState × FixtureState) := fixtureStates.flatMap fun before =>
  (fixtureStates.filter fun after => accepts before after &&
    match fixtureOmit before after with
    | none => !marks before.1 after.1
    | some tag => before.1 != after.1 || !marks (fixtureLatch tag before) (fixtureLatch tag after)).map
    fun after => (before, after)

def fixtureSteps : List (FixtureState × FixtureState × Option Omission) := (List.range 3).map fun n =>
  let before := fixtureRun n
  let after := fixtureRun (n + 1)
  (before, after, fixtureOmit before after)

#guard fixtureStates.length = 8
#guard (fixtureStates.flatMap fun s => fixtureStates.filter (accepts s)).length = 12
#guard fixtureBadPairs.isEmpty
#guard fixtureSteps.all (fun (before, after, _) => accepts before after)
#guard (fixtureSteps.map (·.2.2)) == [some .refuse, some .foreign, none]
#guard (fixtureRun 3).1 && (fixtureRun 3).2.1 && (fixtureRun 3).2.2
#guard !(accepts (true, true, true) (true, true, true))
#eval fixtureSteps

theorem fixture_projection : ObserverProjection fixtureOriginal fixtureObserver Prod.fst fixtureOmit fixtureLatch := by
  refine ⟨fun _ initial => congrArg Prod.fst initial, ?_, ?_, ?_, ?_, ?_, ?_⟩
  · rintro ⟨a, b, c⟩ ⟨d, e, f⟩ edge tag
    cases a <;> cases b <;> cases c <;> cases d <;> cases e <;> cases f <;>
      simp_all [Admitted, fixtureOriginal, fixtureObserver, fixtureOmit, marks]
  · rintro ⟨a, b, c⟩ ⟨d, e, f⟩ tag edge selected
    cases a <;> cases b <;> cases c <;> cases d <;> cases e <;> cases f <;>
      simp_all [Admitted, fixtureOriginal, fixtureOmit, marks]
  · rintro _ ⟨a, b, c⟩ ⟨d, e, f⟩ step tag
    cases a <;> cases b <;> cases c <;> cases d <;> cases e <;> cases f <;>
      simp_all [GroupStep, fixtureOriginal, fixtureObserver, fixtureOmit, marks]
  · rintro group s ⟨next, distinct, edge, labeled⟩
    exact ⟨(next, s.2), fun equal => distinct (congrArg Prod.fst equal), Or.inl ⟨edge, rfl⟩, Or.inl labeled⟩
  · rintro tag ⟨a, b, c⟩ ⟨d, e, f⟩ edge set
    cases tag <;> cases a <;> cases b <;> cases c <;> cases d <;> cases e <;> cases f <;>
      simp_all [Admitted, fixtureOriginal, fixtureLatch, marks]
  · rintro ⟨a, b, c⟩ ⟨d, e, f⟩ tag edge selected
    cases tag <;> cases b <;> cases c <;> cases e <;> cases f <;>
      simp_all [fixtureLatch, fixtureOmit, marks]

theorem fixture_admitted_and_fair : Behavior fixtureOriginal fixtureRun ∧ FairTrace fixtureOriginal fixtureRun := by
  have settled (n : Nat) (lower : 3 ≤ n) : fixtureRun n = (true, true, true) := by
    simp [fixtureRun, lower, show 1 ≤ n by omega, show 2 ≤ n by omega]
  constructor
  · refine ⟨rfl, fun n => ?_⟩
    by_cases lower : 3 ≤ n
    · exact Or.inl ((settled n lower).trans (settled (n + 1) (by omega)).symm)
    · have initial : n = 0 ∨ n = 1 ∨ n = 2 := by omega
      rcases initial with rfl | rfl | rfl <;> exact Or.inr (by simp [fixtureOriginal, fixtureRun, marks])
  · intro group
    left
    intro n
    refine ⟨n + 3, by omega, ?_⟩
    change ¬ Enabled fixtureOriginal group (fixtureRun (n + 3))
    rw [settled (n + 3) (by omega)]
    simp [Enabled, GroupStep, fixtureOriginal, marks]

theorem fixture_projected_behavior :
    Behavior fixtureObserver (Prod.fst ∘ fixtureRun) ∧ FairTrace fixtureObserver (Prod.fst ∘ fixtureRun) := by
  exact project_fair_behavior fixture_projection fixture_admitted_and_fair.1 fixture_admitted_and_fair.2

def latentOriginal : Graph Bool Unit :=
  ⟨(· = false), fun before after => marks before after = true, fun _ _ _ => True⟩

def latentObserver : Graph Unit Unit := ⟨fun _ => True, fun _ _ => False, fun _ _ _ => False⟩

theorem reverse_requires_more_than_finite_occurrences :
    Behavior latentOriginal (fun _ => false) ∧ Behavior latentObserver (fun _ => ()) ∧
      (∀ n : Nat, ¬ GroupStep latentOriginal () ((fun _ : Nat => false) n) false) ∧
      FairTrace latentObserver (fun _ => ()) ∧ ¬ FairTrace latentOriginal (fun _ => false) := by
  have noStep (n : Nat) : ¬ GroupStep latentOriginal () ((fun _ : Nat => false) n) false := by
    simp [GroupStep]
  refine ⟨⟨rfl, fun _ => Or.inl rfl⟩, ⟨trivial, fun _ => Or.inl rfl⟩, noStep, ?_, ?_⟩
  · intro group
    left
    exact fun n => ⟨n, Nat.le_refl n, by simp [Enabled, GroupStep, latentObserver]⟩
  · intro fair
    rcases fair () with disabled | occurs
    · obtain ⟨m, _, noEnable⟩ := disabled 0
      exact noEnable ⟨true, by simp [GroupStep, latentOriginal, marks]⟩
    · obtain ⟨m, _, step⟩ := occurs 0
      exact noStep m step

/-- Invariant checking transfers on all admitted runs, including those without fairness. -/
theorem transfer_required_safety {S : Type u} {T : Type v} {G : Type w}
    {original : Graph S G} {observer : Graph T G} {q : S → T}
    {omission : S → S → Option Omission} {latch : Omission → S → Bool}
    (cert : ObserverProjection original observer q omission latch)
    {source : Observations S} {target : Observations T} (agree : Agree q source target)
    (checked : ∀ other, Behavior observer other → Safe target other)
    {run : Nat → S} (behavior : Behavior original run) : Safe source run := by
  have path : Behavior observer (q ∘ run) := by
    refine ⟨cert.initSound _ behavior.1, fun n => ?_⟩
    cases tag : omission (run n) (run (n + 1)) with
    | none => exact cert.retainedSound _ _ (behavior.2 n) tag
    | some dropped => exact Or.inl (cert.omittedStutters _ _ dropped (behavior.2 n) tag)
  exact fun n => (agree (run n)).1.mpr (checked _ path n)

end TemperatureFiniteObservers

import Lean

/-!
Proof of the caller projection of `tla/TemperatureOutputHandover.tla`
(SHA256 a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1).

`vars` includes caller at 92–93, Init sets it to idle at 178, and TypeOK
lists the three values at 478. CallClose, CallerReturn, Done, Next and Spec
are at 439–452. All other Next branches preserve caller, either expressly
or through UNCHANGED vars. CallerReturn leaves every other variable unchanged.
The full-state transcription carries those variables as an arbitrary type;
the caller frame of the other actions and the source hash are checked separately.
The full-state action is enabled over ordinary TLA+ valuations, with no added
guard constraining its next state. Weak fairness does not give a time bound.

This theorem proves CallerReturns at 534 for the modeled behavior. It does
not establish physical shutdown, DrainTerminates, or a required TLC run.
-/

namespace TemperatureCallerFairProgress

inductive Caller
  | idle
  | waiting
  | returned
  deriving DecidableEq, Repr

def CallClose (before after : Caller) : Prop :=
  before = .idle ∧ after = .waiting

def CallerReturn (before after : Caller) : Prop :=
  before = .waiting ∧ after = .returned

def ProjectedNext (before after : Caller) : Prop :=
  before = after ∨ CallClose before after ∨ CallerReturn before after

def ReturnEnabled (before : Caller) : Prop :=
  before = .waiting

instance (before after : Caller) : Decidable (CallerReturn before after) := by
  unfold CallerReturn
  infer_instance

instance (before after : Caller) : Decidable (ProjectedNext before after) := by
  unfold ProjectedNext CallClose CallerReturn
  infer_instance

instance (before : Caller) : Decidable (ReturnEnabled before) := by
  unfold ReturnEnabled
  infer_instance

abbrev State (Other : Type) := Other × Caller

/-- The nonstuttering full action <<CallerReturn>>_vars. -/
def FullReturn {Other : Type} (before after : State Other) : Prop :=
  CallerReturn before.2 after.2 ∧ before.1 = after.1 ∧ before ≠ after

/-- [Next]_vars, retaining abstract guards for close and other actions. -/
def FullNext {Other : Type}
    (closeOther : Other → Other → Prop) (other : State Other → State Other → Prop)
    (before after : State Other) : Prop :=
  before = after ∨
    (other before after ∧ before.2 = after.2) ∨
    (closeOther before.1 after.1 ∧ CallClose before.2 after.2) ∨
    FullReturn before after

def InfinitelyOften (p : Nat → Prop) : Prop :=
  ∀ n, ∃ m, n ≤ m ∧ p m

/-- WF_vars(A) = []<>~ENABLED <<A>>_vars ∨ []<><<A>>_vars. -/
def WeakFair (enabled occurs : Nat → Prop) : Prop :=
  InfinitelyOften (fun n => ¬ enabled n) ∨ InfinitelyOften occurs

def CallerReturns (run : Nat → Caller) : Prop :=
  ∀ n, run n = .waiting → ∃ m, n ≤ m ∧ run m = .returned

def callerValues : List Caller := [.idle, .waiting, .returned]

def statePairs : List (Caller × Caller) :=
  callerValues.flatMap fun before => callerValues.map fun after => (before, after)

def transitionVectors : List (Caller × Caller × Bool × Bool) :=
  statePairs.map fun (before, after) =>
    (before, after, decide (ProjectedNext before after), decide (CallerReturn before after))

#guard transitionVectors ==
  [(.idle, .idle, true, false), (.idle, .waiting, true, false), (.idle, .returned, false, false),
   (.waiting, .idle, false, false), (.waiting, .waiting, true, false),
   (.waiting, .returned, true, true), (.returned, .idle, false, false),
   (.returned, .waiting, false, false), (.returned, .returned, true, false)]
#guard (callerValues.map fun s => decide (ReturnEnabled s)) == [false, true, false]

-- Starting at Init, two transitions suffice to reach each caller state.
def advance (frontier : List Caller) : List Caller :=
  callerValues.filter fun after => frontier.any fun before => decide (ProjectedNext before after)

#guard advance (advance [.idle]) == callerValues
#eval transitionVectors
#eval callerValues.map fun s => (s, decide (ReturnEnabled s))
#eval (advance (advance [.idle])).length

theorem full_next_projects {Other : Type}
    {closeOther : Other → Other → Prop} {other : State Other → State Other → Prop}
    {before after : State Other} (step : FullNext closeOther other before after) :
    ProjectedNext before.2 after.2 := by
  rcases step with same | frame | close | returned
  · exact Or.inl (congrArg Prod.snd same)
  · exact Or.inl frame.2
  · exact Or.inr (Or.inl close.2)
  · exact Or.inr (Or.inr returned.1)

theorem enabled_exact {Other : Type} (before : State Other) :
    (∃ after, FullReturn before after) ↔ ReturnEnabled before.2 := by
  constructor
  · rintro ⟨_, returned⟩
    exact returned.1.1
  · intro waiting
    refine ⟨(before.1, .returned), ⟨⟨waiting, rfl⟩, rfl, ?_⟩⟩
    intro same
    have impossible : Caller.waiting = Caller.returned :=
      waiting.symm.trans (congrArg Prod.snd same)
    cases impossible

theorem waiting_step {after : Caller} (step : ProjectedNext .waiting after)
    (noReturn : after ≠ .returned) : after = .waiting := by
  rcases step with same | close | returned
  · exact same.symm
  · have impossible : Caller.waiting = Caller.idle := close.1
    cases impossible
  · exact False.elim (noReturn returned.2)

theorem fair_projected_caller_returns (run : Nat → Caller)
    (step : ∀ n, ProjectedNext (run n) (run (n + 1)))
    (fair : WeakFair (fun n => ReturnEnabled (run n)) (fun n => CallerReturn (run n) (run (n + 1)))) :
    CallerReturns run := by
  intro n waiting
  by_cases witness : ∃ m, n ≤ m ∧ run m = .returned
  · exact witness
  · exfalso
    have stays (offset : Nat) : run (n + offset) = .waiting := by
      induction offset with
      | zero => simpa using waiting
      | succ offset ih =>
          have transition := step (n + offset)
          rw [ih] at transition
          have noReturn : run (n + offset + 1) ≠ .returned := by
            intro returned
            exact witness ⟨n + offset + 1, by omega, returned⟩
          exact waiting_step transition noReturn
    rcases fair with disabled | occurs
    · obtain ⟨m, lower, notEnabled⟩ := disabled n
      have index : n + (m - n) = m := by omega
      apply notEnabled
      change run m = .waiting
      simpa only [index] using stays (m - n)
    · obtain ⟨m, lower, returned⟩ := occurs n
      exact witness ⟨m + 1, by omega, returned.2⟩

theorem fair_full_caller_returns {Other : Type} (run : Nat → State Other)
    (closeOther : Other → Other → Prop) (other : State Other → State Other → Prop)
    (step : ∀ n, FullNext closeOther other (run n) (run (n + 1)))
    (fair : WeakFair (fun n => ∃ after, FullReturn (run n) after)
      (fun n => FullReturn (run n) (run (n + 1)))) :
    CallerReturns (fun n => (run n).2) := by
  apply fair_projected_caller_returns (fun n => (run n).2)
  · intro n
    exact full_next_projects (step n)
  · rcases fair with disabled | occurs
    · left
      intro n
      obtain ⟨m, lower, notEnabled⟩ := disabled n
      exact ⟨m, lower, fun enabled => notEnabled ((enabled_exact (run m)).mpr enabled)⟩
    · right
      intro n
      obtain ⟨m, lower, returned⟩ := occurs n
      exact ⟨m, lower, returned.1⟩

end TemperatureCallerFairProgress

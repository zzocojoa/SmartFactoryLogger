import Model.TemperatureFiniteObservers
import Model.TemperatureWakeReplay

/-!
Source-local prerequisites for omitting `Refuse(s)` and `ForeignAttempt`
and projecting `f.retiredEarly`. The source `tla/TemperatureOutputHandover.tla`
has SHA256 `a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1`.

Binding and its five replacements follow lines 101–112. `ForeignAttempt`
(432–437) uses item 1. Its change to `t.foreign` is admitted by TypeOK (477)
and can be normalized after proving the two reachable values. The bindings
are over mathematical natural numbers, as in the TLA integer domain.

`Refuse(s)` (272–275, 335) changes the two shared Boolean fields `refused`
and `wake`. Its owner is not recorded; one edge belongs to every owner's
refusal relation whose pre-state PC permits it. Fields not explicitly written
frame. `marks` is the generic one-shot latch predicate.

`CloseSource` writes `retiredEarly` only at line 304. For healthy
`FailSources = {}` the visible idle-to-closed owner change identifies that
operation. InitFailure and NativeDeath cannot run. CloseNativeSource starts
at native-close. A single owner changes PC in each file action. Replay uses
the old frozen and retired values; retiredEarly occurs as a required
observation only if the separate reachability goal at line 549 is checked.

The action names come from `ObserverTrial`. The source correspondence still
requires the exact owner-PC guard/frame transcription and stable healthy
constants. Neither the receipt/segment quotient nor the TLC implementation
is modelled here.
-/

namespace TemperatureObserverFields

open TemperatureFiniteObservers (marks)
open TemperatureWakeReplay (RetainedAction)

structure Binding where
  run : Nat
  owner : Nat
  generation : Nat
  path : Nat
  key : Nat
  deriving DecidableEq, Repr

def owner (item sources : Nat) : Nat := 1 + (item - 1) % sources

def binding (item sources : Nat) : Binding :=
  ⟨1, owner item sources, owner item sources, owner item sources, item⟩

def foreignBindings (item items sources : Nat) : List Binding :=
  let original := binding item sources
  [{ original with run := 2 }, { original with owner := sources + 1 },
    { original with generation := sources + 1 }, { original with path := sources + 1 },
    { original with key := items + 1 }]

def foreignAccepted (item items sources : Nat) : Bool :=
  (foreignBindings item items sources).any (fun wrong => decide (binding item sources = wrong))

theorem foreign_bindings_rejected {item items sources : Nat} (positive : 0 < sources) (inRange : item ≤ items) :
    foreignAccepted item items sources = false := by
  have ownDifferent : owner item sources ≠ sources + 1 := by
    have moduloBound := Nat.mod_lt (item - 1) positive
    unfold owner
    omega
  have keyDifferent : item ≠ items + 1 := by omega
  simp [foreignAccepted, foreignBindings, binding, Binding.mk.injEq, ownDifferent, keyDifferent]

structure Fields where
  wake : Bool
  refused : Bool
  foreignTried : Bool
  foreignAccepted : Bool
  foreign : Nat
  retiredEarly : Bool
  deriving DecidableEq, Repr

def initialFields : Fields := ⟨false, false, false, false, 0, false⟩

def foreignMarker (items : Nat) : Nat := 2 * items + 1

def foreignUpdate (items sources : Nat) (before : Fields) : Fields :=
  { before with foreignTried := true, foreignAccepted := foreignAccepted 1 items sources, foreign := foreignMarker items }

def refusalUpdate (before : Fields) : Fields := { before with refused := true, wake := true }

def foreignFieldsOK (items : Nat) (state : Fields) : Prop :=
  state.foreignAccepted = false ∧ state.foreign = (if state.foreignTried then foreignMarker items else 0)

theorem foreign_initial_ok (items : Nat) : foreignFieldsOK items initialFields := by
  exact ⟨rfl, rfl⟩

theorem foreign_update_ok {items sources : Nat} {before : Fields} (hasItems : 0 < items) (hasSources : 0 < sources)
    (first : before.foreignTried = false) :
    foreignFieldsOK items (foreignUpdate items sources before) ∧
      marks before.foreignTried (foreignUpdate items sources before).foreignTried = true ∧
      (foreignUpdate items sources before).refused = before.refused := by
  have rejected := foreign_bindings_rejected hasSources (show 1 ≤ items by omega)
  simp [foreignFieldsOK, foreignUpdate, rejected, marks, first]

theorem retained_foreign_frames {items : Nat} {before after : Fields}
    (tried : after.foreignTried = before.foreignTried) (accepted : after.foreignAccepted = before.foreignAccepted)
    (marker : after.foreign = before.foreign) (safe : foreignFieldsOK items before) : foreignFieldsOK items after := by
  exact ⟨accepted.trans safe.1, by rw [marker, tried, safe.2]⟩

theorem foreign_type_ok {items : Nat} {state : Fields} (safe : foreignFieldsOK items state) :
    state.foreign ≤ 2 * items + 1 ∧ state.foreignAccepted = false := by
  refine ⟨?_, safe.1⟩
  rw [safe.2]
  cases state.foreignTried <;> simp [foreignMarker]

inductive FilePc where
  | idle | data | handover | recover | recoveryHandover | release | closed | nativeCount | nativeClose
  deriving DecidableEq, Repr

def refusalGuard (pc : FilePc) : Bool := decide (pc = .handover ∨ pc = .recoveryHandover)

def Refuse {Owner Core : Type} (pc : Core → Owner → FilePc) (s : Owner) (before after : Core × Fields) : Prop :=
  refusalGuard (pc before.1 s) = true ∧ before.2.refused = false ∧ after = (before.1, refusalUpdate before.2)

theorem refusal_shared_labels {Owner Core : Type} {pc : Core → Owner → FilePc} {s : Owner} {before after : Core × Fields}
    (step : Refuse pc s before after) : ∀ other, Refuse pc other before after ↔ refusalGuard (pc before.1 other) = true := by
  intro other
  exact ⟨fun label => label.1, fun allowed => ⟨allowed, step.2.1, step.2.2⟩⟩

theorem refusal_consumes_shared_latch {Owner Core : Type} {pc : Core → Owner → FilePc} {s : Owner} {before after : Core × Fields}
    (step : Refuse pc s before after) :
    before.1 = after.1 ∧ marks before.2.refused after.2.refused = true ∧ after.2.wake = true := by
  obtain ⟨_, clear, rfl⟩ := step
  simp [refusalUpdate, marks, clear]

def healthyPcPair (move : RetainedAction) (before after : FilePc) : Bool :=
  match move with
  | .take => decide (before = .idle ∧ after = .data)
  | .data => decide (before = .data ∧ after = .handover)
  | .recover => decide (before = .idle ∧ after = .recover)
  | .recoverBeforeData => decide (before = .data ∧ after = .recover)
  | .recoveredData => decide (before = .recover ∧ after = .recoveryHandover)
  | .publish => refusalGuard before && decide (after = .release)
  | .release => decide (before = .release ∧ (after = .idle ∨ after = .data))
  | .closeSource => decide (before = .idle ∧ after = .closed)
  | .initFailure | .nativeDeath => false
  | .countNativeFailure => decide (before = .nativeCount ∧ after = .nativeClose)
  | .closeNativeSource => decide (before = .nativeClose ∧ after = .closed)
  | _ => decide (before = after)

def OwnerPcEdge {Owner : Type} (move : RetainedAction) (before after : Owner → FilePc) : Prop :=
  ∃ selected, healthyPcPair move (before selected) (after selected) = true ∧
    ∀ other, other ≠ selected → before other = after other

def retiredAfter (move : RetainedAction) (frozen retired : Bool) : Bool :=
  if move = .closeSource then retired || !frozen else retired

theorem close_source_pc_pair {move : RetainedAction} {before after : FilePc}
    (edge : healthyPcPair move before after = true) :
    (before = .idle ∧ after = .closed) ↔ move = .closeSource := by
  cases move <;> simp_all [healthyPcPair, refusalGuard]
  all_goals rintro ⟨idle, closed⟩ <;> simp_all

theorem close_source_visible {Owner : Type} {move : RetainedAction} {before after : Owner → FilePc}
    (edge : OwnerPcEdge move before after) :
    (∃ s, before s = .idle ∧ after s = .closed) ↔ move = .closeSource := by
  obtain ⟨selected, localEdge, framed⟩ := edge
  constructor
  · rintro ⟨s, idle, closed⟩
    by_cases equal : s = selected
    · subst s
      exact (close_source_pc_pair localEdge).mp ⟨idle, closed⟩
    · exact FilePc.noConfusion (idle.symm.trans ((framed s equal).trans closed))
  · exact fun closes => ⟨selected, (close_source_pc_pair localEdge).mpr closes⟩

theorem retirement_replay_agrees {Owner : Type} {left right : RetainedAction} {before after : Owner → FilePc}
    (first : OwnerPcEdge left before after) (second : OwnerPcEdge right before after) (frozen retired : Bool) :
    retiredAfter left frozen retired = retiredAfter right frozen retired := by
  have sameClose := (close_source_visible first).symm.trans (close_source_visible second)
  by_cases leftCloses : left = .closeSource
  · simp only [retiredAfter, if_pos leftCloses, if_pos (sameClose.mp leftCloses)]
  · have rightFrames : right ≠ .closeSource := fun rightCloses => leftCloses (sameClose.mpr rightCloses)
    simp only [retiredAfter, if_neg leftCloses, if_neg rightFrames]

def allPcs : List FilePc := [.idle, .data, .handover, .recover, .recoveryHandover, .release, .closed, .nativeCount, .nativeClose]

def badRetirePairs : List (RetainedAction × FilePc × FilePc) := TemperatureWakeReplay.moves.flatMap fun move =>
  allPcs.flatMap fun before => (allPcs.filter fun after => healthyPcPair move before after &&
    (decide (before = .idle ∧ after = .closed) != decide (move = .closeSource))).map fun after => (move, before, after)

def bindingVectors : List (Nat × Nat × Nat × Bool) := (List.range 5).flatMap fun item =>
  (List.range 3).map fun sources => (item + 1, 5, sources + 1, foreignAccepted (item + 1) 5 (sources + 1))

#guard badRetirePairs.isEmpty
#guard TemperatureWakeReplay.moves.length * allPcs.length * allPcs.length = 2673
#guard healthyPcPair .closeSource .idle .closed && !(healthyPcPair .initFailure .idle .closed)
#guard healthyPcPair .closeNativeSource .nativeClose .closed && !(healthyPcPair .closeNativeSource .idle .closed)
#guard (retiredAfter .closeSource false false) && !(retiredAfter .closeSource true false)
#guard allPcs.filter refusalGuard == [.handover, .recoveryHandover]
#guard bindingVectors.length = 15 && bindingVectors.all (fun (_, _, _, accepted) => !accepted)
#guard foreignUpdate 5 3 initialFields == ⟨false, false, true, false, 11, false⟩
#eval bindingVectors

end TemperatureObserverFields

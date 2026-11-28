import Model.TemperatureWakeReplay

/-!
Action-group reconstruction for the retained `ObserverTrial` actions.
Pinned `ObserverTrial.tla` (SHA256 `299b5f0441110b0a9a0f59610b894f9cb5efce614bbc1b666d565c9e37013141`)
uses ProducerStep, AdmissionStep, CallbackStep, one ObserverFileStep(s) per
owner, PublisherStep and CallerReturn (16–18). The source action bodies are
in `tla/TemperatureOutputHandover.tla`, SHA256
`a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1`.
The two once-only omitted actions are outside this retained-action lemma.

* Produce (180–189) always increments produced and can also change status
  and resolved. Freeze (191–194) changes frozen with caller unchanged.
  Accept/Reject (197–218) change a.status from prepared. Resolve (221–225)
  grows a.resolved with a.status unchanged. These action guards do not use
  the compacted receipts to distinguish their fairness labels.
* Retained file moves (228–337 excluding Refuse) change exactly their own
  f.pc index. All publisher moves (339–430) change p.pc, including both
  alternatives of Terminal and Confirm and both sources of AfterFlush.
* CallClose (439–442) moves caller idle to waiting and can change frozen.
  It has no fairness label. CallerReturn (443–446) goes waiting to returned.
  Done (447) changes no fields and has no fairness label.

`Signature` represents pairwise differences of coordinates kept in the
healthy `ObserverCompactKey`: a.produced/frozen/status/resolved, f.pc, p.pc,
caller. Passing `fits` is the per-action source premise. `ownerChanged`
records the unique changed worker index; source frames every other index.
The TLA glue still needs to show the key preserves these fields on its
reachable domain, and to supply exact representative successor lifting.
This module closes label equality on a shared projected pair once those
premises hold. It does not certify the compact receipt quotient or TLC.
The owner type is abstract and the finite probes use 3 owners.
-/

namespace TemperatureKeyFairGroups

open TemperatureWakeReplay (RetainedAction)

universe u v

inductive FairGroup (Owner : Type u) where
  | producer
  | admission
  | callback
  | file (owner : Owner)
  | publisher
  | callerReturn
  deriving DecidableEq, Repr

structure Move (Owner : Type u) where
  kind : RetainedAction
  owner : Owner
  deriving Repr

inductive CallerChange where
  | stable
  | requestsClose
  | returns
  | other
  deriving DecidableEq, Repr

structure Signature (Owner : Type u) where
  producedChanged : Bool
  frozenChanged : Bool
  statusChanged : Bool
  resolvedChanged : Bool
  ownerChanged : Option Owner
  publisherChanged : Bool
  caller : CallerChange
  deriving Repr

def groupOf {Owner : Type u} (move : Move Owner) : Option (FairGroup Owner) :=
  match move.kind with
  | .produce | .freeze => some .producer
  | .accept | .reject => some .admission
  | .resolve => some .callback
  | .take | .data | .recover | .recoverBeforeData | .recoveredData | .publish | .release
  | .closeSource | .initFailure | .nativeDeath | .countNativeFailure | .closeNativeSource => some (.file move.owner)
  | .turnStart | .acknowledge | .flushFailure | .flushSuccess | .flushEmpty | .terminal
  | .stopAppend | .stopExisting | .stopRefuse | .summaryAppend | .summaryExisting | .summaryRefuse | .confirm => some .publisher
  | .callerReturn => some .callerReturn
  | .callClose | .done => none

def admissionFrames {Owner : Type u} (d : Signature Owner) : Bool :=
  !d.producedChanged && !d.frozenChanged && !d.statusChanged && !d.resolvedChanged

def workersFrame {Owner : Type u} (d : Signature Owner) : Bool :=
  d.ownerChanged.isNone && !d.publisherChanged

def callerFrames {Owner : Type u} (d : Signature Owner) : Bool := decide (d.caller = .stable)

def fits {Owner : Type u} [DecidableEq Owner] (move : Move Owner) (d : Signature Owner) : Bool :=
  match move.kind with
  | .produce => d.producedChanged && !d.frozenChanged && workersFrame d && callerFrames d
  | .freeze => !d.producedChanged && d.frozenChanged && !d.statusChanged && !d.resolvedChanged && workersFrame d && callerFrames d
  | .accept | .reject =>
    !d.producedChanged && !d.frozenChanged && d.statusChanged && !d.resolvedChanged && workersFrame d && callerFrames d
  | .resolve =>
    !d.producedChanged && !d.frozenChanged && !d.statusChanged && d.resolvedChanged && workersFrame d && callerFrames d
  | .take | .data | .recover | .recoverBeforeData | .recoveredData | .publish | .release
  | .closeSource | .initFailure | .nativeDeath | .countNativeFailure | .closeNativeSource =>
    admissionFrames d && decide (d.ownerChanged = some move.owner) && !d.publisherChanged && callerFrames d
  | .turnStart | .acknowledge | .flushFailure | .flushSuccess | .flushEmpty | .terminal
  | .stopAppend | .stopExisting | .stopRefuse | .summaryAppend | .summaryExisting | .summaryRefuse | .confirm =>
    admissionFrames d && d.ownerChanged.isNone && d.publisherChanged && callerFrames d
  | .callerReturn => admissionFrames d && workersFrame d && decide (d.caller = .returns)
  | .callClose =>
    !d.producedChanged && !d.statusChanged && !d.resolvedChanged && workersFrame d && decide (d.caller = .requestsClose)
  | .done => admissionFrames d && workersFrame d && callerFrames d

def groupFromSignature {Owner : Type u} (d : Signature Owner) : Option (FairGroup Owner) :=
  match d.caller with
  | .returns => some .callerReturn
  | .requestsClose | .other => none
  | .stable =>
    if d.publisherChanged then some .publisher
    else match d.ownerChanged with
    | some owner => some (.file owner)
    | none =>
      if d.producedChanged || d.frozenChanged then some .producer
      else if d.statusChanged then some .admission
      else if d.resolvedChanged then some .callback
      else none

theorem group_of_fitting_action {Owner : Type u} [DecidableEq Owner]
    {move : Move Owner} {d : Signature Owner} (signature : fits move d = true) : groupOf move = groupFromSignature d := by
  have ownerFrame : d.ownerChanged.isNone = true ↔ d.ownerChanged = none := by
    cases h : d.ownerChanged <;> simp
  obtain ⟨kind, owner⟩ := move
  cases kind <;> simp_all [fits, groupOf, groupFromSignature, admissionFrames, workersFrame, callerFrames, ownerFrame]

theorem matched_groups_equal {Owner : Type u} [DecidableEq Owner]
    {left right : Move Owner} {delta : Signature Owner}
    (first : fits left delta = true) (second : fits right delta = true) : groupOf left = groupOf right := by
  exact (group_of_fitting_action first).trans (group_of_fitting_action second).symm

theorem all_labels_on_lifted_pair {Owner : Type u} [DecidableEq Owner] {Key : Type v}
    (edge : Move Owner → Key → Key → Prop) (delta : Key → Key → Signature Owner)
    (source : ∀ move before after, edge move before after → fits move (delta before after) = true)
    {before after : Key} {move : Move Owner} (selected : edge move before after) (group : FairGroup Owner) :
    (∃ witness, edge witness before after ∧ groupOf witness = some group) ↔ groupOf move = some group := by
  constructor
  · rintro ⟨witness, otherEdge, membership⟩
    have agrees := matched_groups_equal (source witness _ _ otherEdge) (source move _ _ selected)
    exact agrees.symm.trans membership
  · exact fun membership => ⟨move, selected, membership⟩

def fixtureOwners : List (Fin 3) := [0, 1, 2]

def fixtureCallers : List CallerChange := [.stable, .requestsClose, .returns, .other]

def booleans : List Bool := [false, true]

def fixtureMotions : List (Move (Fin 3)) := TemperatureWakeReplay.moves.flatMap fun kind =>
  fixtureOwners.map (fun owner => ⟨kind, owner⟩)

def fixtureDeltas : List (Signature (Fin 3)) := booleans.flatMap fun produced => booleans.flatMap fun frozen =>
  booleans.flatMap fun status => booleans.flatMap fun resolved =>
  (none :: fixtureOwners.map some).flatMap fun owner => booleans.flatMap fun publisher =>
    fixtureCallers.map fun caller => ⟨produced, frozen, status, resolved, owner, publisher, caller⟩

def fixtureMatches : List (Move (Fin 3) × Signature (Fin 3)) := fixtureMotions.flatMap fun move =>
  (fixtureDeltas.filter (fits move)).map (fun d => (move, d))

def fixtureNonempty : Bool := fixtureMotions.all fun move =>
  fixtureMatches.any (fun (chosen, _) => decide (chosen.kind = move.kind ∧ chosen.owner = move.owner))

def fixtureDisagreements : List (Move (Fin 3) × Signature (Fin 3)) := fixtureMatches.filter fun (move, d) =>
  decide (groupOf move ≠ groupFromSignature d)

#guard fixtureMotions.length = 99
#guard fixtureDeltas.length = 512
#guard fixtureMatches.length = 111
#guard fixtureNonempty
#guard fixtureDisagreements.isEmpty
#guard fits (⟨.produce, 0⟩ : Move (Fin 3)) ⟨true, false, true, true, none, false, .stable⟩
#guard fits (⟨.callClose, 0⟩ : Move (Fin 3)) ⟨false, true, false, false, none, false, .requestsClose⟩
#guard groupOf (⟨.data, 2⟩ : Move (Fin 3)) = some (.file 2)
#eval fixtureMatches.length

end TemperatureKeyFairGroups

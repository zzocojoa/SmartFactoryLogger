import Lean

/-!
Typed-list correspondence for `scripts/temperature-pair-verification/projection_contract.py:56-60`
(SHA256 7b41400399179546481ff884cf861f746015a0d99baa8cfbb39941c46b481a66).
Python exact lists of exact strings correspond to Lean `List String`; Python's dynamic
type rejection is outside this transcription. Strings compare exactly. There are no
machine-integer arithmetic or overflow assumptions.

The independent acceptance specification uses list length and occurrence counts.
The generic logical theorem instantiates P=DrainTerminates and Q=CallerReturns only
when BOTH projections keep the SAME behavior domain and Spec, including transitions
and fairness. Read source: frozen TemperatureOutputHandover.tla in full (Spec:450-452,
DrainTerminates/CallerReturns:533-534) and direct5.cfg in full, model SHA256
a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1, cfg SHA256
095fa36476114e17654ee606b1ccf7770139f0fb85bed356a0c0b624b20110f5.
No temporal model, TLC soundness/completion, byte projection generation, receipt/hash
validity, native reader/resources, source/commit binding, or whole-product proof is
provided here. Bounded enumeration is a guard, separate from the all-list proof.
Execution limits: 600 seconds per check, 1800 seconds total assigned target work.
-/

namespace TemperaturePropertyCoverage

/-- Typed transcription of projection_contract.py:56-60, preserving the length guard. -/
def covers_all_properties (names : List String) : Bool :=
  if names.length != 2 then false else
    (names == ["DrainTerminates", "CallerReturns"] || names == ["CallerReturns", "DrainTerminates"])

/-- Exactly two entries, with one occurrence of each required property. -/
def ExactRequired (names : List String) : Prop :=
  names.length = 2 ∧ names.count "DrainTerminates" = 1 ∧ names.count "CallerReturns" = 1

instance (names : List String) : Decidable (ExactRequired names) := by
  unfold ExactRequired
  infer_instance

/-- Original obligation, with both properties under the single original Spec. -/
def CombinedObligations {Behavior : Type} (Spec P Q : Behavior → Prop) : Prop :=
  ∀ behavior, Spec behavior → (P behavior ∧ Q behavior)

/-- Each projected obligation retains the same Spec and behavior domain. -/
def ProjectedObligations {Behavior : Type} (Spec P Q : Behavior → Prop) : Prop :=
  (∀ behavior, Spec behavior → P behavior) ∧ (∀ behavior, Spec behavior → Q behavior)

instance (Spec P Q : Bool → Prop) [DecidablePred Spec] [DecidablePred P] [DecidablePred Q] :
    Decidable (ProjectedObligations Spec P Q) := by
  unfold ProjectedObligations
  simp only [Bool.forall_bool]
  infer_instance

theorem exact_iff_orders (names : List String) :
    ExactRequired names ↔
      names = ["DrainTerminates", "CallerReturns"] ∨
      names = ["CallerReturns", "DrainTerminates"] := by
  constructor
  · intro h
    cases names with
    | nil => simp [ExactRequired] at h
    | cons a rest =>
      cases rest with
      | nil => simp [ExactRequired] at h
      | cons b tail =>
        have ht : tail = [] := by
          have hl := h.1
          simp only [List.length_cons] at hl
          have hz : tail.length = 0 := by omega
          exact List.eq_nil_of_length_eq_zero hz
        subst tail
        by_cases haD : a = "DrainTerminates"
        <;> by_cases hbD : b = "DrainTerminates"
        <;> by_cases haC : a = "CallerReturns"
        <;> by_cases hbC : b = "CallerReturns"
        <;> simp_all [ExactRequired]
  · intro h
    rcases h with rfl | rfl <;> decide

theorem covers_all_properties_iff_exact (names : List String) :
    covers_all_properties names = true ↔ ExactRequired names := by
  rw [exact_iff_orders]
  by_cases h : names.length = 2
  · simp [covers_all_properties, h]
  · have hdc : names ≠ ["DrainTerminates", "CallerReturns"] := by
      intro he
      subst names
      simp at h
    have hcd : names ≠ ["CallerReturns", "DrainTerminates"] := by
      intro he
      subst names
      simp at h
    simp [covers_all_properties, h, hdc, hcd]

theorem exact_no_missing_unknown_duplicates (names : List String) (h : ExactRequired names) :
    names.Nodup ∧
      (∀ name ∈ names, name = "DrainTerminates" ∨ name = "CallerReturns") := by
  rcases (exact_iff_orders names).mp h with rfl | rfl
  <;> simp

theorem same_spec_conjunction {Behavior : Type} (Spec P Q : Behavior → Prop) :
    CombinedObligations Spec P Q ↔ ProjectedObligations Spec P Q := by
  constructor
  · intro h
    exact ⟨fun behavior hs => (h behavior hs).1, fun behavior hs => (h behavior hs).2⟩
  · intro h behavior hs
    exact ⟨h.1 behavior hs, h.2 behavior hs⟩

def alphabet : List String := ["DrainTerminates", "CallerReturns", "Other"]

def listsOfLength : Nat → List (List String)
  | 0 => [[]]
  | n + 1 => alphabet.flatMap fun name => (listsOfLength n).map (name :: ·)

def boundedInputs : List (List String) :=
  (List.range 5).flatMap listsOfLength

def spellingInputs : List (List String) :=
  [["drainTerminates", "CallerReturns"], ["DrainTerminates ", "CallerReturns"],
   ["DrainTerminates", "CallerReturns "], ["DrainTerminates", "\tCallerReturns"],
   ["DrainTerminates", "\nCallerReturns"], ["DrainTerminates", "callerReturns"],
   ["DrainTerminates", "CallerReturn"], ["DrainTerminates", ""],
   ["", "CallerReturns"], ["DrainTerminates" ++ String.singleton (Char.ofNat 0), "CallerReturns"],
   ["DrainTerminatés", "CallerReturns"], ["DrainTerminates", "CallerReturns "]]

def differentialInputs : List (List String) := boundedInputs ++ spellingInputs

def badInputs : List (List String) :=
  differentialInputs.filter fun names => covers_all_properties names != decide (ExactRequired names)

/-- Required valid orders, empty/missing, duplicate, unknown, and overlong boundaries. -/
def reachInputs : List (List String) :=
  [["DrainTerminates", "CallerReturns"], ["CallerReturns", "DrainTerminates"],
   [], ["DrainTerminates"], ["CallerReturns"], ["Other"],
   ["DrainTerminates", "DrainTerminates"], ["CallerReturns", "CallerReturns"],
   ["DrainTerminates", "Other"], ["Other", "CallerReturns"],
   ["DrainTerminates", "CallerReturns", "Other"],
   ["DrainTerminates", "CallerReturns", "DrainTerminates", "CallerReturns"]]

#eval badInputs
#guard boundedInputs.length == 121
#guard boundedInputs.all (fun names => names.length ≤ 4)
#guard reachInputs.all (fun names => boundedInputs.contains names)
#guard badInputs.isEmpty
-- Finite witnesses: omitting either logical obligation must reject the equivalence.
#guard !(decide (ProjectedObligations (Behavior := Bool) (fun _ => True) (fun _ => True) (fun _ => False)))
#guard !(decide (ProjectedObligations (Behavior := Bool) (fun _ => True) (fun _ => False) (fun _ => True)))

def vectorLine (names : List String) : String :=
  "TPCOV1|" ++ (Lean.toJson names).compress ++ "|" ++
    (if covers_all_properties names then "true" else "false")

#eval do
  -- Lake prefixes an info block's first line; use a heading before the raw vectors.
  IO.println "TPCOV1_BEGIN"
  for names in differentialInputs do
    IO.println (vectorLine names)

end TemperaturePropertyCoverage

import Init.Data.List.Lemmas
import Init.Data.Nat.Lemmas
import Init.Omega

/-!
Arithmetic only for the unadopted pinned-TLC stack factory candidate.
Source: scripts/temperature-pair-verification/index-stack-budget/
build_liveworker.py:106-123 (one iconst_5 -> iconst_0 change) and README.
Pinned LiveWorker.getStack Code offsets41-50 compute
8388608 << Math.min((int) ratio, ceiling); constructor paths are at61-79,
unchanged OOM fallback at97-105. Parent independently checked the class byte
at12759 and the actual javap instruction at method offset46.

Nat represents only the already converted NONNEGATIVE Java signed32 input,
with explicit input bound2147483647. The Java left shift is transcribed as
low5-bit shift distance and32-bit result wrap. Payload accounting uses wider
natural arithmetic; it counts array body bytes, not object headers.
No IEEE754 conversion or exact factory-local double capture is claimed.
The source's default disk buffer is8388608 ints, fallback4194304 ints and
the unchanged constructor clips positive requests at268435456 ints.

The MemIntStack branch and IO/LIFO/spill/reset protocol are outside this
arithmetic model. Native factory and raw spill checks are separate evidence.
Two stacks per checker follow the source's DFS/component calls. Aggregate
128MiB is conditional on at most TWO checkers; this does not establish a
global TLC thread limit, JVM/OS RAM, duration or minimum physical RAM.
Bounded checks enumerate converted0..33 plus1000/Int.max, all3 disk paths,
and0..2 homogeneous checker inputs. Guards explicitly retain boundary
inputs and every path; the proofs cover arbitrary mixed checker paths.
-/
namespace StackFactoryBudget

set_option maxRecDepth 100000
set_option maxHeartbeats 2000000

def javaIntMax : Nat := 2147483647
def wordModulus : Nat := 4294967296
def defaultBufferInts : Nat := 8388608
def fallbackBufferInts : Nat := 4194304
def constructorMaximum : Nat := 268435456
def bytesPerInt : Nat := 4
def shiftCeiling : Nat := 0

inductive DiskPath where
  | explicitBuffer | defaultBuffer | oomFallback
  deriving Repr, DecidableEq

structure Request where
  converted : Nat
  path : DiskPath
  deriving Repr, DecidableEq

/-- Java ishl masks the distance to5 bits and wraps the result to32 bits. -/
def javaIShl32 (value distance : Nat) : Nat :=
  (value * 2 ^ (distance % 32)) % wordModulus

/-- Patched private getStack: Math.min(nonnegative converted ratio, 0). -/
def selectedShift (converted : Nat) : Nat := min converted shiftCeiling

/-- Unchanged positive SynchronousDiskIntStack constructor clipping. -/
def constructorCapacity (requested : Nat) : Nat := min constructorMaximum requested

def getStack (q : Request) : Nat :=
  match q.path with
  | .explicitBuffer =>
      constructorCapacity (javaIShl32 defaultBufferInts (selectedShift q.converted))
  | .defaultBuffer => constructorCapacity defaultBufferInts
  | .oomFallback => constructorCapacity fallbackBufferInts

def payload (q : Request) : Nat := bytesPerInt * getStack q

/-- Independent source literals ensure that smaller mistaken sizes also fail. -/
def sourceCapacity : DiskPath → Nat
  | .explicitBuffer => 8388608
  | .defaultBuffer => 8388608
  | .oomFallback => 4194304

def Invariant (q : Request) : Prop :=
  q.converted ≤ javaIntMax ∧
  getStack q = sourceCapacity q.path ∧
  0 < getStack q ∧ getStack q ≤ 8388608 ∧
  getStack q < 2147483648 ∧ payload q = 4 * sourceCapacity q.path ∧
  payload q ≤ 33554432

instance (q : Request) : Decidable (Invariant q) := by
  unfold Invariant
  infer_instance

/-- LiveWorker.checkSccs constructs both a DFS and a component stack. -/
def checkerPayload (dfs component : Request) : Nat :=
  payload dfs + payload component

def totalPayload : List (Request × Request) → Nat
  | [] => 0
  | (dfs, component) :: rest => checkerPayload dfs component + totalPayload rest

/-- Required source accounting is independent of implementation byte factors. -/
def sourceTotal : List (Request × Request) → Nat
  | [] => 0
  | (dfs, component) :: rest =>
      (4 * sourceCapacity dfs.path + 4 * sourceCapacity component.path) + sourceTotal rest

def TotalInvariant (qs : List (Request × Request)) : Prop :=
  totalPayload qs = sourceTotal qs ∧ totalPayload qs ≤ 134217728

instance (qs : List (Request × Request)) : Decidable (TotalInvariant qs) := by
  unfold TotalInvariant
  infer_instance

def convertedInputs : List Nat := List.range 34 ++ [1000, 2147483647]
def paths : List DiskPath := [.explicitBuffer, .defaultBuffer, .oomFallback]
def boundedInputs : List Request :=
  convertedInputs.flatMap fun n => paths.map fun path => ⟨n, path⟩

/-- Stateless input reachability: valid enumerated inputs are not filtered away. -/
def reachableInputs : List Request :=
  boundedInputs.filter fun q => decide (q.converted ≤ javaIntMax)

def boundedCheckers : List (List (Request × Request)) :=
  reachableInputs.flatMap fun q => (List.range 3).map fun n => List.replicate n (q, q)

def badInputs : List Request :=
  reachableInputs.filter fun q => !decide (Invariant q)

def badTotals : List (List (Request × Request)) :=
  boundedCheckers.filter fun qs => !decide (TotalInvariant qs)

#eval do
  IO.println s!"STACK_BOUNDED inputs={reachableInputs.length} checker_inputs={boundedCheckers.length} bad_inputs={badInputs.length} bad_totals={badTotals.length}"
#guard badInputs.isEmpty
#guard badTotals.isEmpty
#guard reachableInputs.length == 108
#guard boundedCheckers.length == 324
#guard paths.all fun path => reachableInputs.contains ⟨33, path⟩
#guard paths.all fun path => reachableInputs.contains ⟨2147483647, path⟩
#guard boundedCheckers.any fun qs => qs.length == 2 && totalPayload qs == 134217728
#guard (reachableInputs.map (·.converted)).contains 1000

theorem selected_shift_zero (converted : Nat) : selectedShift converted = 0 := by
  simp only [selectedShift, shiftCeiling, Nat.min_zero]

theorem java_shift_zero (value : Nat) (h : value < wordModulus) :
    javaIShl32 value 0 = value := by
  simp only [javaIShl32, Nat.zero_mod, Nat.pow_zero, Nat.mul_one]
  exact Nat.mod_eq_of_lt h

theorem explicit_capacity_exact (converted : Nat) :
    getStack ⟨converted, .explicitBuffer⟩ = 8388608 := by
  change constructorCapacity (javaIShl32 defaultBufferInts (selectedShift converted)) = 8388608
  rw [selected_shift_zero]
  have hw : defaultBufferInts < wordModulus := by
    unfold defaultBufferInts wordModulus
    omega
  rw [java_shift_zero defaultBufferInts hw]
  have clip : defaultBufferInts ≤ constructorMaximum := by
    unfold defaultBufferInts constructorMaximum
    omega
  unfold constructorCapacity
  rw [Nat.min_eq_right clip]
  simpa only [defaultBufferInts] using (show (8388608 : Nat) = 8388608 by omega)

theorem default_capacity_exact (converted : Nat) :
    getStack ⟨converted, .defaultBuffer⟩ = 8388608 := by
  change constructorCapacity defaultBufferInts = 8388608
  have clip : defaultBufferInts ≤ constructorMaximum := by
    unfold defaultBufferInts constructorMaximum
    omega
  unfold constructorCapacity
  rw [Nat.min_eq_right clip]
  simpa only [defaultBufferInts] using (show (8388608 : Nat) = 8388608 by omega)

theorem fallback_capacity_exact (converted : Nat) :
    getStack ⟨converted, .oomFallback⟩ = 4194304 := by
  change constructorCapacity fallbackBufferInts = 4194304
  have clip : fallbackBufferInts ≤ constructorMaximum := by
    unfold fallbackBufferInts constructorMaximum
    omega
  unfold constructorCapacity
  rw [Nat.min_eq_right clip]
  simpa only [fallbackBufferInts] using (show (4194304 : Nat) = 4194304 by omega)

theorem capacity_matches_source (q : Request) :
    getStack q = sourceCapacity q.path := by
  rcases q with ⟨converted, path⟩
  cases path
  · exact explicit_capacity_exact converted
  · exact default_capacity_exact converted
  · exact fallback_capacity_exact converted

theorem payload_matches_source (q : Request) :
    payload q = 4 * sourceCapacity q.path := by
  simp only [payload, bytesPerInt, capacity_matches_source]

theorem source_capacity_bounds (path : DiskPath) :
    0 < sourceCapacity path ∧ sourceCapacity path ≤ 8388608 := by
  cases path <;> simp only [sourceCapacity] <;> omega

theorem invariant_all (q : Request) (h : q.converted ≤ javaIntMax) :
    Invariant q := by
  have hc := capacity_matches_source q
  have hp := payload_matches_source q
  have hb := source_capacity_bounds q.path
  unfold Invariant
  refine ⟨h, hc, ?_, ?_, ?_, hp, ?_⟩ <;> omega

theorem checker_payload_bound (dfs component : Request) :
    checkerPayload dfs component ≤ 67108864 := by
  have bound (q : Request) : payload q ≤ 33554432 := by
    have hb := source_capacity_bounds q.path
    have hp := payload_matches_source q
    omega
  have hd := bound dfs
  have hc := bound component
  unfold checkerPayload
  omega

theorem aggregate_exact_source (qs : List (Request × Request)) :
    totalPayload qs = sourceTotal qs := by
  induction qs with
  | nil => rfl
  | cons pair rest ih =>
    rcases pair with ⟨dfs, component⟩
    simp only [totalPayload, sourceTotal, checkerPayload, payload_matches_source, ih]

theorem aggregate_length_bound (qs : List (Request × Request)) :
    totalPayload qs ≤ qs.length * 67108864 := by
  induction qs with
  | nil =>
    simp only [totalPayload, List.length_nil, Nat.zero_mul, Nat.le_refl]
  | cons pair rest ih =>
    rcases pair with ⟨dfs, component⟩
    have hb := checker_payload_bound dfs component
    simp only [totalPayload, List.length_cons, Nat.succ_mul]
    omega

theorem at_most_two_checkers (qs : List (Request × Request)) (h : qs.length ≤ 2) :
    totalPayload qs ≤ 134217728 := by
  have hb := aggregate_length_bound qs
  omega

theorem two_explicit_checkers_exact (a b c d : Nat) :
    totalPayload [(⟨a, .explicitBuffer⟩, ⟨b, .explicitBuffer⟩),
      (⟨c, .explicitBuffer⟩, ⟨d, .explicitBuffer⟩)] = 134217728 := by
  rw [aggregate_exact_source]
  simp only [sourceTotal, sourceCapacity]

def differentialInputs : List Nat := [0, 1, 2, 4, 5, 6, 31, 32, 33, 1000, 2147483647]

#eval do
  for n in differentialInputs do
    IO.println s!"STACK_VECTOR converted={n} shift={selectedShift n} explicit_ints={getStack ⟨n, .explicitBuffer⟩} default_ints={getStack ⟨n, .defaultBuffer⟩} fallback_ints={getStack ⟨n, .oomFallback⟩} explicit_bytes={payload ⟨n, .explicitBuffer⟩}"

end StackFactoryBudget

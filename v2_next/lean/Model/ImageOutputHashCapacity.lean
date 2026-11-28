import Init.Data.Nat.Lemmas
import Init.Omega
/-!
Arithmetic projection of backend/FacilityData/image_output_content.py:14-26,
image_output_decode_requirement. Complete image_output_content.py,
fact_source_content.py and fact_output_content.py were read, together with
backend/tests/test_image_output_data_receipts.py. The scratch alias chain is
image_output_content.py:9 -> fact_source_content.py:14 ->
fact_output_content.py:24, whose current bounded encoder scratch is 204828.
Image helper SHA256 488a01df38d79c3334109353bae40b2c74cf8008a5faa7b7a97b9a48d0d5f64d;
source helper SHA256 4db39ca88711b5bf593af671278ac611b156663b5cac1470fb8b4b6b12ed319a;
output helper SHA256 e5cd29603e8348b6a4b303ddab5f6b6833025f32851bd133e748146abfbf1eba.
Python nonnegative arbitrary-precision int maps to Nat. Negative/non-int/bool
rejection is outside Nat and covered by the native helper test. No fixed-width
integer overflow, RSS, allocator/object headers, digest correctness, global
admission, thread ownership, lifecycle or actual native borrowing is proved.
The NEW demand helper is not yet connected to native admission/borrowing.

The existing driver permits retained R up to 2*T (spot_api.py:1084,1101-1102),
not merely T. legacy_retained_allowed records this arithmetic guard only.
scratch_loan instantiates the driver's min(request,max(0,capacity-R-B))
expression (spot_api.py:801-802) with capacity=the NEW demand and request=H-B;
it is a conditional arithmetic consequence, not an integration claim.
Explicit theorem hypotheses are R<=2*T and already borrowed B<=H. Nat
subtraction matches max(0,...) on these nonnegative integers. T=0 includes
the no-snapshot boundary. No caller invariant is introduced as an axiom.
Execution budget after root gate: total600s, each command120s, no extension.
-/
namespace ImageOutputHashCapacity

set_option maxRecDepth 100000
set_option maxHeartbeats 4000000

def hash_scratch_bytes : Nat := 204828

/-- image_output_content.py:14-26; exact arbitrary-precision demand body. -/
def image_output_decode_requirement (text_bytes : Nat) : Nat :=
  2 * text_bytes + hash_scratch_bytes

/-- Existing driver's accepted retained boundary, kept at 2*T rather than T. -/
def legacy_retained_allowed (text_bytes retained : Nat) : Bool :=
  decide (retained <= 2 * text_bytes)

/-- Conditional loan expression with requested remaining scratch H-B. -/
def scratch_loan (text_bytes retained borrowed : Nat) : Nat :=
  min (hash_scratch_bytes - borrowed)
    (image_output_decode_requirement text_bytes - retained - borrowed)

def CapacityInvariant (text_bytes retained borrowed : Nat) : Prop :=
  2 * text_bytes <= image_output_decode_requirement text_bytes ∧
  (legacy_retained_allowed text_bytes retained = true ↔ retained <= 2 * text_bytes) ∧
  hash_scratch_bytes <= image_output_decode_requirement text_bytes ∧
  (image_output_decode_requirement text_bytes = hash_scratch_bytes ↔ text_bytes = 0) ∧
  (retained <= 2 * text_bytes →
    hash_scratch_bytes <= image_output_decode_requirement text_bytes - retained) ∧
  (retained <= 2 * text_bytes → borrowed <= hash_scratch_bytes →
    scratch_loan text_bytes retained borrowed = hash_scratch_bytes - borrowed ∧
    retained + borrowed + scratch_loan text_bytes retained borrowed <=
      image_output_decode_requirement text_bytes)
instance (t r b : Nat) : Decidable (CapacityInvariant t r b) := by
  unfold CapacityInvariant; infer_instance

-- Freeze every definition and theorem statement before replacing proof stubs.
theorem legacy_decode_peak_covered (text_bytes : Nat) :
    2 * text_bytes <= image_output_decode_requirement text_bytes := by
  unfold image_output_decode_requirement
  omega

theorem full_retained_guard_and_scratch (text_bytes retained : Nat) :
    (legacy_retained_allowed text_bytes retained = true ↔ retained <= 2 * text_bytes) ∧
    (retained <= 2 * text_bytes →
      hash_scratch_bytes <= image_output_decode_requirement text_bytes - retained) := by
  constructor
  · simp [legacy_retained_allowed]
  · intro hr
    unfold image_output_decode_requirement
    omega

theorem borrowed_remaining_scratch (text_bytes retained borrowed : Nat)
    (hr : retained <= 2 * text_bytes) (hb : borrowed <= hash_scratch_bytes) :
    scratch_loan text_bytes retained borrowed = hash_scratch_bytes - borrowed ∧
    retained + borrowed + scratch_loan text_bytes retained borrowed <=
      image_output_decode_requirement text_bytes := by
  unfold scratch_loan image_output_decode_requirement
  omega

theorem no_snapshot_exact :
    image_output_decode_requirement 0 = hash_scratch_bytes := by
  simp [image_output_decode_requirement]

theorem minimum_boundary (text_bytes : Nat) :
    hash_scratch_bytes <= image_output_decode_requirement text_bytes ∧
    (image_output_decode_requirement text_bytes = hash_scratch_bytes ↔ text_bytes = 0) := by
  unfold image_output_decode_requirement
  omega

-- Exhaust every T in0..8, R in0..2*T+1, B in0..8:810 entries. The extra
-- retained value crosses the accepted guard. Add168 representative boundary
-- entries to exercise H and arbitrary-precision T without a fixed64-bit cap.
def boundary_text_bytes : List Nat :=
  [0, 1, hash_scratch_bytes - 1, hash_scratch_bytes, hash_scratch_bytes + 1,
    1048576, 9223372036854775808]
def bounded_inputs : List (Nat × Nat × Nat) :=
  ((List.range 9).flatMap fun t => (List.range (2 * t + 2)).flatMap fun r =>
    (List.range 9).map fun b => (t, r, b)) ++
  (boundary_text_bytes.flatMap fun t => [0, t, 2*t, 2*t+1].flatMap fun r =>
    [0, 1, hash_scratch_bytes/2, hash_scratch_bytes-1,
      hash_scratch_bytes, hash_scratch_bytes+1].map fun b => (t, r, b))
def bad_inputs : List (Nat × Nat × Nat) :=
  bounded_inputs.filter fun (t,r,b) => !(decide (CapacityInvariant t r b))
#eval bad_inputs
#guard bad_inputs.isEmpty
#guard bounded_inputs.length = 978
#guard (bounded_inputs.filter fun (t,r,b) =>
  r <= 2*t && b <= hash_scratch_bytes).length = 834
-- Reach/coverage guards: no snapshot, full retained peak, complete borrowing,
-- both rejected premise boundaries, and an input beyond signed64-bit range.
#guard bounded_inputs.any fun (t,r,b) => t=0 && r=0 && b=hash_scratch_bytes
#guard bounded_inputs.any fun (t,r,b) => t=1 && r=2 && b=hash_scratch_bytes/2
#guard bounded_inputs.any fun (t,r,b) => t=hash_scratch_bytes && r=2*t && b=0
#guard bounded_inputs.any fun (t,r,b) => t=1 && r=3 && b=0
#guard bounded_inputs.any fun (t,r,b) => t=1 && r=2 && b=hash_scratch_bytes+1
#guard bounded_inputs.any fun (t,r,b) => t=9223372036854775808 && r=2*t && b=hash_scratch_bytes
#guard legacy_retained_allowed 0 0 = true
#guard legacy_retained_allowed 1 2 = true
#guard legacy_retained_allowed 1 3 = false
#guard image_output_decode_requirement 0 = 204828

-- 63 printed vectors:7 text boundaries x retained0/T/2T x borrowed0/H/2/H.
-- Root performs the actual production-function comparison after this agent.
def differential_inputs : List (Nat × Nat × Nat) :=
  boundary_text_bytes.flatMap fun t => [0,t,2*t].flatMap fun r =>
    [0,hash_scratch_bytes/2,hash_scratch_bytes].map fun b => (t,r,b)
#guard differential_inputs.length = 63
#eval do
  IO.println s!"BOUND_ENTRIES|{bounded_inputs.length}|VALID_PREMISES|{(bounded_inputs.filter fun (t,r,b) => r <= 2*t && b <= hash_scratch_bytes).length}"
  for (t,r,b) in differential_inputs do
    IO.println s!"IMAGE_OUTPUT_CAPACITY|{t}|{r}|{b}|{image_output_decode_requirement t}|{scratch_loan t r b}"

end ImageOutputHashCapacity

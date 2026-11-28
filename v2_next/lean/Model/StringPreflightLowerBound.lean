import Init.Data.Nat.Lemmas
import Init.Omega
/-!
Source: backend/FacilityData/persistence_payload.py, whole 203-line pre-fix file read.
prepare_json_payload string early guard111ff; final size+characters*width198ff.
The corrected early guard is 2*(len(value)+2)>limit, before every string scan.
N is immutable builtin str length; JSON byte size and JSON character count each
are at least N+2 (including quotes), and Python Unicode storage width is >=1.
These encoder/width facts are explicit hypotheses, including ensure_ascii=True.
Python nonnegative arbitrary-size ints map to Nat. A negative limit is rejected
by the source before this branch. No finite machine-width wraparound is assumed.
Only the early decision is modelled. A false result may still be rejected later
for escaping, Unicode, invalid surrogates, cycles, or a larger container budget.
No timing, allocator/RSS, arbitrary str-subclass/mutation, ownership, queue,
lock, exception-priority or whole JSON encoder proof is claimed.
-/
namespace StringPreflightLowerBound

def earlyReject (n limit : Nat) : Bool := decide (2 * (n + 2) > limit)
def minimumBytes (n : Nat) : Nat := 2 * (n + 2)

def Invariant (n limit : Nat) : Prop :=
  earlyReject n limit = decide (limit < minimumBytes n)
instance (n limit : Nat) : Decidable (Invariant n limit) := by
  unfold Invariant; infer_instance

def boundedInputs : List (Nat × Nat) :=
  (List.range 131).flatMap fun n =>
    (List.range (2 * (n + 2) + 3)).map fun limit => (n, limit)
def badInputs := boundedInputs.filter fun (n, limit) => !(decide (Invariant n limit))
#eval badInputs
#guard badInputs.isEmpty
#guard boundedInputs.any fun (n, q) => n == 0 && q == 3
#guard boundedInputs.any fun (n, q) => n == 129 && q == 261
#guard boundedInputs.any fun (n, q) => n == 129 && q == 262
#guard boundedInputs.any fun (n, q) => n == 129 && q == 263

theorem lower_bound (n bytes chars width : Nat)
    (hb : n + 2 ≤ bytes) (hc : n + 2 ≤ chars) (hw : 1 ≤ width) :
    minimumBytes n ≤ bytes + chars * width := by
  have hm := Nat.mul_le_mul hc hw
  simp only [Nat.mul_one] at hm
  unfold minimumBytes
  omega

theorem no_false_rejection (n limit bytes chars width : Nat)
    (hb : n + 2 ≤ bytes) (hc : n + 2 ≤ chars) (hw : 1 ≤ width)
    (fits : bytes + chars * width ≤ limit) :
    earlyReject n limit = false := by
  have h := lower_bound n bytes chars width hb hc hw
  unfold minimumBytes at h
  simp only [earlyReject, decide_eq_false_iff_not]
  omega

theorem too_small_rejected (n limit : Nat) (h : limit < minimumBytes n) :
    earlyReject n limit = true := by
  simpa [earlyReject, minimumBytes] using h

theorem exact_minimum_not_rejected (n : Nat) :
    earlyReject n (minimumBytes n) = false := by
  simp [earlyReject, minimumBytes]

theorem below_minimum_rejected (n : Nat) :
    earlyReject n (minimumBytes n - 1) = true := by
  have h : minimumBytes n - 1 < minimumBytes n := by
    unfold minimumBytes
    omega
  exact too_small_rejected n (minimumBytes n - 1) h

def vectorLengths : List Nat := [0, 1, 2, 31, 129, 65536, 65 * 1024 * 1024]
def vectors : List (Nat × Nat) := vectorLengths.flatMap fun n =>
  [minimumBytes n - 1, minimumBytes n, minimumBytes n + 1].map fun q => (n, q)
#guard vectors.length = 21
#guard vectors.all fun (n, q) => decide (Invariant n q)
#eval vectors.forM fun (n, q) =>
  IO.println s!"VECTOR N={n} LIMIT={q} EARLY_REJECT={earlyReject n q}"

end StringPreflightLowerBound

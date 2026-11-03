import Init.Data.Nat.Lemmas
import Init.Omega
/-!
Source: backend/FacilityData/spot_observation_fact.py1363-1370
_summary_json_workspace; caller1373-1407, CSV base1352-1360.
Whole2235-line read basis in six non-overlapping chunks; SHA256
0da3be26b98e2950f11c1c182b6da80ffa806dd3d44ff5f4f7c364201b2a5cf8.
Final helper source corrected to16M+12V, SHA256
3fed7018533d5e92fa76f14421abf2ce40c4fa3b0eedc80698d1641aae193745;
helper and leaf re-read after source correction; prior12/8 draft preserved.
Python arbitrary nonnegative integers are Lean Nat; subtraction is saturated,
equivalent to max(0, signed Python difference), not machine wraparound.
N bounds raw record bytes, M combined array characters, V provenance characters.
Assume row<=4N, C field<=4P, JSON string contents<=16M+12V, fixed<=262144.
Assume CPython Windows old/new UnicodeWriter capacities each<=1.5J, width<=4,
so JSON character work<=12J; arrays also allow strip4M. This is a hypothesis. Borrowed
input already belongs to row4N. Non-string decoded entries are not repr-rendered.
The remaining CSV4N is reused once. P is abstract in theorems; vectorCapacity
only transcribes the already separately checked CSV capacity for test vectors.
No parser/allocator/Unicode/custom hook/cleanup/lifetime/RSS proof; headers,
history/indexes and arbitrary foreign aliases are outside this arithmetic model.
M+V<=N is a caller constraint; proofs also cover arithmetic inputs outside it.
-/
namespace SummaryJsonBudget

def _summary_json_workspace (n m v : Nat) : Nat := 16*m + 12*v - 4*n
def baseWorkspace (n p : Nat) : Nat := 8*n + 4*p + 262144
def combined (n m v p : Nat) : Nat := baseWorkspace n p + _summary_json_workspace n m v
def admitted (n m v p quota : Nat) : Bool := decide (combined n m v p ≤ quota)

def Invariant (n m v p : Nat) : Prop :=
  _summary_json_workspace n m v = (if 16*m+12*v ≤ 4*n then 0 else 16*m+12*v-4*n) ∧
  _summary_json_workspace n m v ≤ 16*m+12*v ∧
  4*n+4*p+(16*m+12*v)+262144 ≤ combined n m v p ∧
  admitted n m v p (combined n m v p) = true ∧
  admitted n m v p (combined n m v p-1) = false
instance (n m v p : Nat) : Decidable (Invariant n m v p) := by
  unfold Invariant; infer_instance

def boundedInputs : List (Nat × Nat × Nat × Nat) :=
  (List.range 19).flatMap fun n => (List.range 7).flatMap fun m =>
    (List.range 7).flatMap fun v => [0,1,4096].map fun p => (n,m,v,p)
def badInputs := boundedInputs.filter fun (n,m,v,p) => !(decide (Invariant n m v p))
#eval badInputs
#guard badInputs.isEmpty
-- Equality, just over/under slack, both JSON sources, zero, and invalid-source inputs.
#guard boundedInputs.any fun (n,m,v,p) => n=7 && m=1 && v=1 && p=4096
#guard boundedInputs.any fun (n,m,v,p) => n=6 && m=1 && v=1 && p=1
#guard boundedInputs.any fun (n,m,v,p) => n=8 && m=1 && v=1 && p=0
#guard boundedInputs.any fun (n,m,v,p) => n=0 && m=0 && v=0 && p=0
#guard boundedInputs.any fun (n,m,v,p) => n=0 && m=1 && v=1 && p=4096
#guard boundedInputs.any fun (n,m,v,p) => n=18 && m=3 && v=2 && p=4096

theorem exact_signed_formula (n m v : Nat) :
    (Int.ofNat (_summary_json_workspace n m v)) =
      max 0 (16*(m:Int)+12*(v:Int)-4*(n:Int)) := by
  unfold _summary_json_workspace
  simp only [Int.ofNat_eq_natCast]
  omega
theorem slack_zero (n m v : Nat) (h : 16*m+12*v ≤ 4*n) :
    _summary_json_workspace n m v = 0 := by
  unfold _summary_json_workspace
  omega
theorem greater_positive (n m v : Nat) (h : 4*n < 16*m+12*v) :
    0 < _summary_json_workspace n m v := by
  unfold _summary_json_workspace
  omega
theorem extra_bounded (n m v : Nat) :
    _summary_json_workspace n m v ≤ 16*m+12*v := by
  unfold _summary_json_workspace
  omega
theorem combined_content (n m v p row field json fixed : Nat)
    (hr : row ≤ 4*n) (hf : field ≤ 4*p) (hj : json ≤ 16*m+12*v)
    (hd : fixed ≤ 262144) : row+field+json+fixed ≤ combined n m v p := by
  unfold combined baseWorkspace _summary_json_workspace
  omega
theorem no_json (n : Nat) : _summary_json_workspace n 0 0 = 0 := by
  simp [_summary_json_workspace]
theorem exact_quota (n m v p : Nat) :
    admitted n m v p (combined n m v p) = true := by
  simp [admitted]
theorem shortage_one (n m v p : Nat) :
    admitted n m v p (combined n m v p-1) = false := by
  have h : ¬ combined n m v p ≤ combined n m v p-1 := by
    unfold combined baseWorkspace
    omega
  simp [admitted, h]

def vectorCapacity (n : Nat) : Nat :=
  2 ^ max 12 (if max 1 n-1 = 0 then 0 else (max 1 n-1).log2+1)
def vectors : List (Nat × Nat × Nat) :=
  [(0,0,0),(0,1,0),(0,0,1),(1,0,0),(1,1,0),(1,0,1),(1,1,1),
   (2,0,1),(3,1,0),(5,1,1),(4,1,1),(6,1,1),(8,2,1),(7,2,1),(9,2,1),
   (4096,1024,512),(4095,1024,512),(4097,1024,512),
   (1048576,262144,131072),(1048575,262144,131072),(1048577,262144,131072),
   (1048576,1048576,0),(1048576,0,1048576),
   (4294967296,1073741824,536870912),(4294967295,1073741824,536870912),
   (4294967297,1073741824,536870912),
   (18446744073709551616,4611686018427387904,2305843009213693952),
   (18446744073709551615,4611686018427387904,2305843009213693952),
   (18446744073709551617,4611686018427387904,2305843009213693952),
   (18446744073709551617,18446744073709551617,0),
   (18446744073709551617,0,18446744073709551617),
   (18446744073709551617,18446744073709551617,18446744073709551617)]
#guard vectors.length = 32
#guard Invariant 7 1 1 4096
#guard _summary_json_workspace 7 1 1 = 0 && _summary_json_workspace 6 1 1 = 4
#guard _summary_json_workspace 8 1 1 = 0
#guard vectors.all fun (n,m,v) => decide (Invariant n m v (vectorCapacity n))
#eval vectors.forM fun (n,m,v) => do
  let p := vectorCapacity n
  let total := combined n m v p
  IO.println s!"VECTOR N={n} M={m} V={v} P={p} EXTRA={_summary_json_workspace n m v} TOTAL={total} EXACT={admitted n m v p total} SHORT={admitted n m v p (total-1)}"
end SummaryJsonBudget

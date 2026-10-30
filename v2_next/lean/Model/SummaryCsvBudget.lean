import Init.Data.Nat.Lemmas
import Init.Omega
/-!
SummaryCsvBudget: arithmetic projection of spot_observation_fact.py1342-1350.
Read basis: whole2154-line source read in chunks; SHA256
76effd1ce43a2daca34dfb611d0e72dd4d88cb885c95f3759e39974eddc55616.
Final helper1342-1350 re-read unchanged in current source SHA256
ab36c05be8437bdefac04cfea5b39a766c877e0f9d1ec7bfadec8516f60eb338.
Later cleanup/type edits outside this arithmetic helper are not a fresh whole read.
Python nonnegative arbitrary integers -> Lean Nat; no machine overflow claim.
bitLength(0)=0, otherwise floor(log2)+1 models Python bit_length; differential
vectors independently compare the native helper. P=2^max(12,bitLength(max(1,N)-1)).
Q=8N+4P+262144. Each phase assumes its stated live-content bounds. During
C field growth, actual capacity p may be below global P=capacity N. The
assumptions previous+current<=N and p<=2current compensate old/new6p;
p<=P then connects that phase to the actual global reservation Q.
Initial4096 allocation has NO old buffer: its bound is4P, handled by parsing.
Fixed decoder/read allowance<=262144 is an assumption, not a CPython proof.
No parser/Unicode/native allocation proof, retained headers/history/indexes,
nestedJSON, object/allocator/RSS, foreign aliases, error cleanup or lease protocol.
Large vectors are arithmetic-only and do not request real allocations.
-/
namespace SummaryCsvBudget

def bitLength (n : Nat) : Nat := if n = 0 then 0 else n.log2 + 1
def capacity (n : Nat) : Nat := 2 ^ max 12 (bitLength (max 1 n - 1))
def workspace (n p : Nat) : Nat := 8*n + 4*p + 262144
def _summary_csv_workspace (n : Nat) : Nat := workspace n (capacity n)
def growthContents (n previous p : Nat) : Nat := 4*n + 4*previous + 6*p
def admitted (n quota : Nat) : Bool := decide (_summary_csv_workspace n ≤ quota)
def Invariant (n previous current p : Nat) : Prop :=
  previous+current ≤ n ∧ p ≤ 2*current → growthContents n previous p ≤ 8*n+4*p
instance (n previous current p : Nat) : Decidable (Invariant n previous current p) := by
  unfold Invariant; infer_instance

def boundedInputs : List (Nat × Nat × Nat × Nat) :=
  (List.range 13).flatMap fun n => (List.range 25).flatMap fun p =>
    (List.range 13).flatMap fun previous => (List.range 13).map fun current =>
      (n, previous, current, p)
def badGrowth := boundedInputs.filter fun (n,a,b,p) => !(decide (Invariant n a b p))
def badCapacity := (List.range 8194).filter fun n => capacity n < max 1 n || capacity n < 4096
#eval badGrowth
#guard badGrowth.isEmpty
#eval badCapacity
#guard badCapacity.isEmpty
#guard boundedInputs.any fun (n,a,b,p) => n=12 && a=0 && b=12 && p=24
#guard boundedInputs.any fun (n,a,b,p) => n=12 && a=6 && b=6 && p=12
#guard boundedInputs.any fun (n,a,b,p) => n=0 && a=0 && b=0 && p=0
#guard capacity 4096 = 4096 && capacity 4097 = 8192
#guard capacity 8192 = 8192 && capacity 8193 = 16384

theorem bitLength_bound (n : Nat) : n < 2 ^ bitLength n := by
  by_cases h : n = 0
  · subst n; decide
  · simpa [bitLength, h] using (Nat.lt_log2_self (n := n))
theorem capacity_covers (n : Nat) : max 1 n ≤ capacity n := by
  have hb := bitLength_bound (max 1 n - 1)
  have hp := Nat.pow_le_pow_of_le (a := 2) (by decide)
    (Nat.le_max_right 12 (bitLength (max 1 n - 1)))
  unfold capacity
  omega
theorem capacity_minimum (n : Nat) : 4096 ≤ capacity n := by
  have hp := Nat.pow_le_pow_of_le (a := 2) (by decide)
    (Nat.le_max_left 12 (bitLength (max 1 n - 1)))
  exact hp

theorem physical_phase (n p line field fixed : Nat)
    (hl : line ≤ 8*n) (hf : field ≤ 4*p) (hd : fixed ≤ 262144) :
    line+field+fixed ≤ workspace n p := by
  unfold workspace; omega

theorem parsing_and_initial_phase (n p line cells field fixed : Nat)
    (hl : line ≤ 4*n) (hc : cells ≤ 4*n) (hf : field ≤ 4*p)
    (hd : fixed ≤ 262144) : line+cells+field+fixed ≤ workspace n p := by
  unfold workspace; omega

theorem double_growth_phase (n previous current p : Nat)
    (hsum : previous+current ≤ n) (hgrowth : p ≤ 2*current) :
    growthContents n previous p ≤ 8*n+4*p := by
  unfold growthContents; omega

theorem growth_with_fixed (n previous current p fixed : Nat)
    (hsum : previous+current ≤ n) (hgrowth : p ≤ 2*current)
    (hd : fixed ≤ 262144) : growthContents n previous p+fixed ≤ workspace n p := by
  unfold growthContents workspace; omega

-- Actual growing C buffer p is bounded by the global reservation capacity N.
theorem actual_growth_within_summary (n previous current p fixed : Nat)
    (hp : p ≤ capacity n) (hsum : previous+current ≤ n)
    (hgrowth : p ≤ 2*current) (hd : fixed ≤ 262144) :
    growthContents n previous p+fixed ≤ _summary_csv_workspace n := by
  unfold growthContents _summary_csv_workspace workspace
  omega

#guard boundedInputs.all fun (n,a,b,p) =>
  !(decide (p ≤ capacity n ∧ a+b ≤ n ∧ p ≤ 2*b)) ||
    decide (growthContents n a p+262144 ≤ _summary_csv_workspace n)
-- Exercise equality p=P and a strictly smaller actual p<P.
#guard capacity 4096 = 4096 &&
  growthContents 4096 2048 4096+262144 = _summary_csv_workspace 4096
#guard 4096 < capacity 8192 &&
  growthContents 8192 6144 4096+262144 ≤ _summary_csv_workspace 8192

theorem exact_quota (n : Nat) : admitted n (_summary_csv_workspace n) = true := by
  simp [admitted]
theorem short_quota (n : Nat) : admitted n (_summary_csv_workspace n-1) = false := by
  have h : ¬ _summary_csv_workspace n ≤ _summary_csv_workspace n-1 := by
    unfold _summary_csv_workspace workspace
    omega
  simp [admitted, h]

def vectors : List Nat := [0,1,2,3,7,8,9,4095,4096,4097,8191,8192,8193,
  16383,16384,16385,65535,65536,65537,1048575,1048576,1048577,
  4294967295,4294967296,4294967297,18446744073709551615,
  18446744073709551616,18446744073709551617]
#guard vectors.length = 28
#guard vectors.contains 1048577 && vectors.contains 18446744073709551617
#guard vectors.all fun n => admitted n (_summary_csv_workspace n) &&
                            !(admitted n (_summary_csv_workspace n-1))
#eval vectors.forM fun n => IO.println s!"VECTOR N={n} P={capacity n} Q={_summary_csv_workspace n}"
-- Concrete worst-content phases, using the same 28 native differential inputs.
-- The equalities are maxima under physical/parsing hypotheses, not actual RSS.
def badPhaseVectors : List Nat := vectors.filter fun n =>
  !(decide (8*n + 4*capacity n + 262144 ≤ _summary_csv_workspace n)) ||
  !(decide (4*n + 4*n + 4*capacity n + 262144 ≤ _summary_csv_workspace n))
#eval badPhaseVectors
#guard badPhaseVectors.isEmpty
end SummaryCsvBudget

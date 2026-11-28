import Model.SummaryCsvBudget
/-!
RealtimeCsvProfileBudget follows backend/FacilityData/spot_observation_fact.py
1363-1376 (_realtime_csv_workspace), with preflight1425-1475 and
consumer reservation1578-1631. Complete2355-line source read; SHA256
041c1462650be28302914e6cc81b9373726e933a4379866256f975713d80192b.
Python nonnegative arbitrary integers are Lean Nat; H<=N is a source-phase
hypothesis from preflight. Source function/formulas retain operation order;
capacity is exactly2^max(12,bit_length(max(1,N)-1)), importing the unchanged
SummaryCsvBudget proof of the underlying capacity bound/minimum.

These are conditional content bounds, not a proof of CPython allocation:
ASCII steady physical construction OR line+current cells<=2N; previous<=N,
header<=H, C<=4P. ASCII growth line/previous/saved prefix<=N each, header<=H,
C<=6p and p<=P. Generic physical<=8N, previous<=4N; parsing line/cells/previous
<=4N each. Header<=4H and steady C<=4P. Generic growth assumes saved+current<=N,
p<=2current,p<=P, line/previous<=4N, header<=4H,prefix<=4saved,C<=6p.
Initial4096 has no old C buffer and uses the steady4P case. The fixed codec,
raw-buffer and probe allowance<=262144 is an EXPLICIT hypothesis, not proved
from CPython. Evidence inspected: CPython3.12.6 _csv.c612-669 (UCS4/growth),
textio.c2191-2344 (chunks/join). Derived SQL/key/index contents, allocator/RSS,
arbitrary external aliases/copies, body JSON and thread/lifetime protocols are
excluded. Large vectors exercise arithmetic only, without allocating rows.

Bounded search: N0..8,H/saved/current0..N,p0..16. Reach guards require empty,
full header and exact saved+current/growth boundaries. Additional exact/max
phase vectors cover capacity transitions through2^64+1. Native differential
comparison is root's task, not run by this agent. Budget20min active,150s per
check; all theorem statements frozen before proofs. No axioms/native_decide.
-/
namespace RealtimeCsvProfileBudget

def capacity (record_bytes : Nat) : Nat :=
  2 ^ max 12 (SummaryCsvBudget.bitLength (max 1 record_bytes - 1))
def fixedAllowance : Nat := 256 * 1024
def workspace (record_bytes header_bytes capacity : Nat) (ascii_only : Bool) : Nat :=
  if ascii_only then 3 * record_bytes + header_bytes + 6 * capacity + fixedAllowance
  else 12 * record_bytes + 4 * header_bytes + 4 * capacity + fixedAllowance
/-- Exact arithmetic of spot_observation_fact.py1363-1376, factored at capacity. -/
def _realtime_csv_workspace (record_bytes header_bytes : Nat) (ascii_only : Bool) : Nat :=
  let capacity := capacity record_bytes
  workspace record_bytes header_bytes capacity ascii_only
def admitted (n h : Nat) (ascii_only : Bool) (quota : Nat) : Bool :=
  decide (_realtime_csv_workspace n h ascii_only ≤ quota)

def liveTotal (physical previous header c fixed : Nat) : Nat :=
  physical + previous + header + c + fixed
def parsingTotal (line cells previous header c fixed : Nat) : Nat :=
  line + cells + previous + header + c + fixed
def growthTotal (line previous saved header c fixed : Nat) : Nat :=
  line + previous + saved + header + c + fixed
def asciiSteadyMax (n h p : Nat) : Nat := 3*n + h + 4*p + 262144
def asciiGrowthMax (n h p : Nat) : Nat := 3*n + h + 6*p + 262144
def genericSteadyMax (n h p : Nat) : Nat := 12*n + 4*h + 4*p + 262144
def genericGrowthMax (n h saved p : Nat) : Nat := 8*n + 4*h + 4*saved + 6*p + 262144

def Invariant (n h saved current p : Nat) : Prop :=
  (h ≤ n → asciiSteadyMax n h (capacity n) ≤ _realtime_csv_workspace n h true ∧
             genericSteadyMax n h (capacity n) ≤ _realtime_csv_workspace n h false) ∧
  (h ≤ n ∧ p ≤ capacity n → asciiGrowthMax n h p ≤ _realtime_csv_workspace n h true) ∧
  (h ≤ n ∧ saved+current ≤ n ∧ p ≤ 2*current ∧ p ≤ capacity n →
    genericGrowthMax n h saved p ≤ _realtime_csv_workspace n h false)
instance (n h saved current p : Nat) : Decidable (Invariant n h saved current p) := by
  unfold Invariant; infer_instance

def boundedInputs : List (Nat × Nat × Nat × Nat × Nat) :=
  (List.range 9).flatMap fun n => (List.range (n+1)).flatMap fun h =>
    (List.range (n+1)).flatMap fun saved => (List.range (n+1)).flatMap fun current =>
      (List.range 17).map fun p => (n,h,saved,current,p)
def badInputs := boundedInputs.filter fun (n,h,saved,current,p) =>
  !(decide (Invariant n h saved current p))
#eval badInputs.take 8
#guard badInputs.isEmpty
#guard boundedInputs.any fun (n,h,saved,current,p) => n=0 && h=0 && saved=0 && current=0 && p=0
#guard boundedInputs.any fun (n,h,saved,current,p) => n=8 && h=8 && saved=4 && current=4 && p=8
#guard boundedInputs.any fun (n,h,saved,current,p) => n=8 && h=0 && saved=0 && current=8 && p=16
#guard capacity 0 = 4096 && capacity 4096 = 4096 && capacity 4097 = 8192
#guard capacity 8192 = 8192 && capacity 8193 = 16384

theorem capacity_covers (n : Nat) : max 1 n ≤ capacity n := by
  simpa [capacity, SummaryCsvBudget.capacity] using SummaryCsvBudget.capacity_covers n
theorem capacity_minimum (n : Nat) : 4096 ≤ capacity n := by
  simpa [capacity, SummaryCsvBudget.capacity] using SummaryCsvBudget.capacity_minimum n

theorem ascii_steady_phase (n h physical previous header c fixed : Nat)
    (hh : h ≤ n) (hphysical : physical ≤ 2*n) (hprevious : previous ≤ n)
    (hheader : header ≤ h) (hc : c ≤ 4*capacity n) (hfixed : fixed ≤ 262144) :
    liveTotal physical previous header c fixed ≤ 3*n+h+4*capacity n+fixed ∧
    3*n+h+4*capacity n+fixed ≤ _realtime_csv_workspace n h true := by
  change physical+previous+header+c+fixed ≤ 3*n+h+4*capacity n+fixed ∧
    3*n+h+4*capacity n+fixed ≤ 3*n+h+6*capacity n+262144
  omega

theorem ascii_growth_phase (n h p line previous saved header c fixed : Nat)
    (hh : h ≤ n) (hp : p ≤ capacity n) (hline : line ≤ n)
    (hprevious : previous ≤ n) (hsaved : saved ≤ n) (hheader : header ≤ h)
    (hc : c ≤ 6*p) (hfixed : fixed ≤ 262144) :
    growthTotal line previous saved header c fixed ≤ _realtime_csv_workspace n h true := by
  change line+previous+saved+header+c+fixed ≤ 3*n+h+6*capacity n+262144
  omega

theorem generic_physical_phase (n h physical previous header c fixed : Nat)
    (hh : h ≤ n) (hphysical : physical ≤ 8*n) (hprevious : previous ≤ 4*n)
    (hheader : header ≤ 4*h) (hc : c ≤ 4*capacity n) (hfixed : fixed ≤ 262144) :
    liveTotal physical previous header c fixed ≤ _realtime_csv_workspace n h false := by
  change physical+previous+header+c+fixed ≤ 12*n+4*h+4*capacity n+262144
  omega

theorem generic_parsing_and_initial_phase (n h line cells previous header c fixed : Nat)
    (hh : h ≤ n) (hline : line ≤ 4*n) (hcells : cells ≤ 4*n)
    (hprevious : previous ≤ 4*n) (hheader : header ≤ 4*h)
    (hc : c ≤ 4*capacity n) (hfixed : fixed ≤ 262144) :
    parsingTotal line cells previous header c fixed ≤ _realtime_csv_workspace n h false := by
  change line+cells+previous+header+c+fixed ≤ 12*n+4*h+4*capacity n+262144
  omega

theorem generic_growth_phase (n h saved current p line previous prefixContents header c fixed : Nat)
    (hh : h ≤ n) (hsum : saved+current ≤ n) (hgrowth : p ≤ 2*current)
    (hp : p ≤ capacity n) (hline : line ≤ 4*n) (hprevious : previous ≤ 4*n)
    (hprefix : prefixContents ≤ 4*saved) (hheader : header ≤ 4*h)
    (hc : c ≤ 6*p) (hfixed : fixed ≤ 262144) :
    growthTotal line previous prefixContents header c fixed ≤ _realtime_csv_workspace n h false := by
  have hg := SummaryCsvBudget.double_growth_phase n saved current p hsum hgrowth
  change 4*n+4*saved+6*p ≤ 8*n+4*p at hg
  change line+previous+prefixContents+header+c+fixed ≤ 12*n+4*h+4*capacity n+262144
  omega

theorem exact_quota (n h : Nat) (ascii_only : Bool) :
    admitted n h ascii_only (_realtime_csv_workspace n h ascii_only) = true := by
  simp [admitted]
theorem one_byte_short (n h : Nat) (ascii_only : Bool) :
    admitted n h ascii_only (_realtime_csv_workspace n h ascii_only - 1) = false := by
  have hpositive : 0 < _realtime_csv_workspace n h ascii_only := by
    cases ascii_only <;> simp [_realtime_csv_workspace, workspace, fixedAllowance] <;> omega
  have hnot : ¬ _realtime_csv_workspace n h ascii_only ≤ _realtime_csv_workspace n h ascii_only-1 := by
    omega
  simp [admitted, hnot]

def vectors : List Nat := [0,1,4095,4096,4097,8191,8192,8193,
  1048575,1048576,1048577,4194303,4194304,4194305,
  4294967295,4294967296,4294967297,
  18446744073709551615,18446744073709551616,18446744073709551617]
def vectorInputs : List (Nat × Nat × Bool) := vectors.flatMap fun n =>
  [0,min n 17,n].flatMap fun h => [false,true].map fun ascii_only => (n,h,ascii_only)
#guard vectors.length = 20 && vectorInputs.length = 120
#guard vectors.contains 4194305 && vectors.contains 18446744073709551617
#guard vectorInputs.all fun (n,h,a) => admitted n h a (_realtime_csv_workspace n h a) &&
  !(admitted n h a (_realtime_csv_workspace n h a - 1))
#guard vectors.all fun n => asciiGrowthMax n n (capacity n) = _realtime_csv_workspace n n true
#guard genericGrowthMax 8192 17 6144 4096 ≤ _realtime_csv_workspace 8192 17 false
#guard genericGrowthMax 4096 4096 2048 4096 = _realtime_csv_workspace 4096 4096 false
#eval vectorInputs.forM fun (n,h,a) =>
  IO.println s!"VECTOR N={n} H={h} ASCII={a} P={capacity n} Q={_realtime_csv_workspace n h a}"
end RealtimeCsvProfileBudget

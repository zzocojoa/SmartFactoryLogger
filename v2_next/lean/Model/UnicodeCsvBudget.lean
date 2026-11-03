import Model.SummaryCsvBudget
/-!
UnicodeCsvBudget final envelope, spot_observation_fact.py2528lines SHA256
4392beea661ef104f423f0d1cc2a02a3e391394feb4a72a84ff1dbf9f2604bf7;
repository5551lines SHA234fb44898a8ef81cc09dd9dc1502a08bbd3f5df6f677d983a22e35854122572.
Source1378-1386 workspace;1527-1592 scalar prefix/capacity/reset;1595-1653
preflight/raw guard;1656-1830 sizing/limits/leases. Whole earlier source basis
plus normalized complete final delta/modified bodies read; unchanged ranges
accounted by full-file comparison. Prototype-r1 copies/logs preserved before
edit. Re-freeze is authorized because actual production changed after native
mixed-large counterexamples; the old formula is not silently weakened.
Python nonnegative arbitrary integers -> Nat. Independent maxima L/M/MH/G.
Q=M+max(2M+4P(L),G)+MH+262144. Steady current<=2M,previous<=M,C<=4Pglobal;
growth current line+saved<=2m,C<=6p,2m+6p<=G,previous<=M. Header<=MH.
Fixed windows<=262144 and preflight scratch<=65536 are explicit implementation
hypotheses, not CPython/allocator/RSS proofs. Scalar add/reset has a proved
power-of-two/minimum/coverage/strict-half minimality invariant, an equivalent
capacity characterization; closed P(chars) agreement is checked on boundaries.
Prefix chars/width/capacity monotonicity plus final storage/growth bounds
prevents false refusal. Native UTF8/CSV lexical grouping and width observation
are external oracle obligations. SQL/index/bodyJSON/object/RSS/external copies,
codec and lifetime correctness are excluded. Invalid UTF8 uses old fallback.
All statements frozen before proofs. Large vectors make no row allocations.
20min additional active/150s per check; native vectors are root's task.
-/
namespace UnicodeCsvBudget

def capacity (record_chars : Nat) : Nat :=
  2 ^ max 12 (SummaryCsvBudget.bitLength (max 1 record_chars - 1))
def fixedAllowance : Nat := 256 * 1024
def preflightAllowance : Nat := 64 * 1024
def workspace (record_storage header_storage record_growth capacity : Nat) : Nat :=
  record_storage + max (2 * record_storage + 4 * capacity) record_growth + header_storage + fixedAllowance
def _realtime_utf8_csv_workspace (record_chars record_storage header_storage record_growth : Nat) : Nat :=
  workspace record_storage header_storage record_growth (capacity record_chars)
def admitted (request quota : Nat) : Bool := decide (request ≤ quota)
def storage (chars width : Nat) : Nat := chars * width
def growthCost (chars width cap : Nat) : Nat := 2 * storage chars width + 6 * cap
def prefixAllowed (chars width cap m g : Nat) : Bool :=
  decide (storage chars width ≤ m ∧ growthCost chars width cap ≤ g)
def steadyTotal (current previous header c fixed : Nat) := current+previous+header+c+fixed
def growthTotal (line saved previous header c fixed : Nat) := line+saved+previous+header+c+fixed

structure CapacityState where
  chars : Nat
  cap : Nat
  deriving Repr, DecidableEq
def initial : CapacityState := ⟨0,4096⟩
def add (s : CapacityState) : CapacityState :=
  let used := s.chars + 1
  ⟨used, if used > s.cap then s.cap * 2 else s.cap⟩
def reset (_s : CapacityState) : CapacityState := initial
def CapacityInvariant (s : CapacityState) : Prop :=
  ∃ k : Nat, 12 ≤ k ∧ s.cap = 2^k ∧ s.chars ≤ s.cap ∧
    (s.cap = 4096 ∨ s.cap < 2 * max 1 s.chars)

def phaseInputs : List (Nat × Nat × Nat × Nat) :=
  (List.range 9).flatMap fun l => (List.range 33).flatMap fun m =>
    [0,m].flatMap fun mh => [0,2*m+4*capacity l,2*m+6*capacity l].map fun g => (l,m,mh,g)
def badPhases := phaseInputs.filter fun (l,m,mh,g) =>
  !(decide (3*m+4*capacity l+mh+262144 ≤ _realtime_utf8_csv_workspace l m mh g)) ||
  !(decide (m+g+mh+262144 ≤ _realtime_utf8_csv_workspace l m mh g))
def prefixInputs : List (Nat × Nat × Nat × Nat × Nat × Nat) :=
  (List.range 9).flatMap fun pc => (List.range 9).flatMap fun fc =>
    [1,2,4].flatMap fun pw => [1,2,4].flatMap fun fw =>
      [0,storage fc fw].flatMap fun m => [0,growthCost fc fw (capacity fc)].map fun g => (pc,fc,pw,fw,m,g)
def PrefixInvariant (pc fc pw fw m g : Nat) : Prop :=
  ((pc ≤ fc ∧ pw ≤ fw ∧ storage fc fw ≤ m ∧ growthCost fc fw (capacity fc) ≤ g) →
    prefixAllowed pc pw (capacity pc) m g = true) ∧
  ((m < storage pc pw ∨ g < growthCost pc pw (capacity pc)) → prefixAllowed pc pw (capacity pc) m g = false)
instance (pc fc pw fw m g : Nat) : Decidable (PrefixInvariant pc fc pw fw m g) := by unfold PrefixInvariant; infer_instance
def badPrefixes := prefixInputs.filter fun (pc,fc,pw,fw,m,g) => !(decide (PrefixInvariant pc fc pw fw m g))
#eval badPhases.take 8
#eval badPrefixes.take 8
#guard badPhases.isEmpty && badPrefixes.isEmpty
#guard phaseInputs.any fun (l,m,mh,g) => l=8 && m=32 && mh=32 && g=2*m+6*capacity l
#guard phaseInputs.any fun (l,m,mh,g) => l=0 && m=0 && mh=0 && g=0
#guard prefixInputs.any fun (pc,fc,pw,fw,m,g) => pc=4 && fc=8 && pw=2 && fw=4 && m=32 && g=2*m+6*capacity fc
#guard prefixInputs.any fun (pc,fc,pw,fw,m,g) => pc=8 && fc=8 && pw=4 && fw=4 && m=32 && g=2*m+6*capacity fc
#guard capacity 0 = 4096 && capacity 4096 = 4096 && capacity 4097 = 8192
#guard capacity 8192 = 8192 && capacity 8193 = 16384
#guard preflightAllowance = 65536
#guard add ⟨4095,4096⟩ = ⟨4096,4096⟩ && add ⟨4096,4096⟩ = ⟨4097,8192⟩
#guard reset ⟨8193,16384⟩ = initial

theorem capacity_covers (l : Nat) : max 1 l ≤ capacity l := by
  simpa [capacity, SummaryCsvBudget.capacity] using SummaryCsvBudget.capacity_covers l
theorem capacity_minimum (l : Nat) : 4096 ≤ capacity l := by
  simpa [capacity, SummaryCsvBudget.capacity] using SummaryCsvBudget.capacity_minimum l
theorem initial_invariant : CapacityInvariant initial := by
  exact ⟨12,by decide,by decide,by decide,Or.inl rfl⟩
theorem invariant_coverage (s : CapacityState) (hi : CapacityInvariant s) : s.chars ≤ s.cap := by
  rcases hi with ⟨k,hk,hcap,hcover,hmin⟩
  exact hcover
theorem invariant_minimum (s : CapacityState) (hi : CapacityInvariant s) : 4096 ≤ s.cap := by
  rcases hi with ⟨k,hk,hcap,hcover,hmin⟩
  have hp := Nat.pow_le_pow_of_le (a := 2) (by decide) hk
  change 4096 ≤ 2^k at hp
  omega
theorem add_preserves (s : CapacityState) (hi : CapacityInvariant s) : CapacityInvariant (add s) := by
  have hsmall := invariant_minimum s hi
  rcases hi with ⟨k,hk,hcap,hcover,hmin⟩
  unfold CapacityInvariant
  dsimp [add]
  by_cases hg : s.cap < s.chars+1
  · simp only [hg, ↓reduceIte]
    have he : s.chars = s.cap := by omega
    refine ⟨k+1,by omega,?_,by omega,Or.inr ?_⟩
    · rw [hcap, Nat.pow_succ]
    · omega
  · simp only [hg, ↓reduceIte]
    refine ⟨k,hk,hcap,by omega,?_⟩
    rcases hmin with he | he
    · exact Or.inl he
    · right; omega
theorem reset_postcondition (s : CapacityState) : reset s = initial := by rfl
theorem reset_invariant (s : CapacityState) : CapacityInvariant (reset s) := by
  exact initial_invariant
theorem invariant_capacity_monotone (a b : CapacityState) (ha : CapacityInvariant a)
    (hb : CapacityInvariant b) (hc : a.chars ≤ b.chars) : a.cap ≤ b.cap := by
  have hbmin := invariant_minimum b hb
  rcases ha with ⟨ka,hka,hca,hac,hmina⟩
  rcases hb with ⟨kb,hkb,hcb,hbc,hminb⟩
  have hmax : max 1 a.chars ≤ b.cap := by omega
  rcases hmina with he | he
  · omega
  · by_cases hk : ka ≤ kb
    · have hp := Nat.pow_le_pow_of_le (a := 2) (by decide) hk
      omega
    · have hk' : kb+1 ≤ ka := by omega
      have hp := Nat.pow_le_pow_of_le (a := 2) (by decide) hk'
      rw [Nat.pow_succ, ← hcb, ← hca] at hp
      omega

theorem steady_phase (l m mh g current previous header c fixed : Nat)
    (hcurrent : current ≤ 2*m) (hprevious : previous ≤ m) (hheader : header ≤ mh)
    (hc : c ≤ 4*capacity l) (hf : fixed ≤ 262144) :
    steadyTotal current previous header c fixed ≤ _realtime_utf8_csv_workspace l m mh g := by
  have hmax := Nat.le_max_left (2*m+4*capacity l) g
  change current+previous+header+c+fixed ≤ m+max (2*m+4*capacity l) g+mh+262144
  omega
theorem parsing_and_initial_phase (l m mh g line cells previous header c fixed : Nat)
    (hl : line ≤ m) (hcell : cells ≤ m) (hp : previous ≤ m) (hh : header ≤ mh)
    (hc : c ≤ 4*capacity l) (hf : fixed ≤ 262144) :
    steadyTotal (line+cells) previous header c fixed ≤ _realtime_utf8_csv_workspace l m mh g := by
  exact steady_phase l m mh g (line+cells) previous header c fixed (by omega) hp hh hc hf
theorem growth_phase (l m mh g cm p line saved previous header c fixed : Nat)
    (hcurrent : line+saved ≤ 2*cm) (hcost : 2*cm+6*p ≤ g) (hc : c ≤ 6*p)
    (hp : previous ≤ m) (hh : header ≤ mh) (hf : fixed ≤ 262144) :
    growthTotal line saved previous header c fixed ≤ _realtime_utf8_csv_workspace l m mh g := by
  have hmax := Nat.le_max_right (2*m+4*capacity l) g
  change line+saved+previous+header+c+fixed ≤ m+max (2*m+4*capacity l) g+mh+262144
  omega
-- Added after the production freeze: link the scalar G expression to actual
-- decoded contents and old/new C buffers, independently of its own predicate.
theorem growth_cost_covers_contents (chars width cap line saved c : Nat)
    (hcontents : line+saved ≤ 2*storage chars width) (hc : c ≤ 6*cap) :
    line+saved+c ≤ growthCost chars width cap := by
  unfold growthCost
  omega
theorem prefix_monotone (a b : CapacityState) (pw fw m g : Nat)
    (ha : CapacityInvariant a) (hb : CapacityInvariant b) (hchars : a.chars ≤ b.chars)
    (hwidth : pw ≤ fw) (hm : storage b.chars fw ≤ m) (hg : growthCost b.chars fw b.cap ≤ g) :
    prefixAllowed a.chars pw a.cap m g = true := by
  have hcap := invariant_capacity_monotone a b ha hb hchars
  have hs : storage a.chars pw ≤ storage b.chars fw := by
    unfold storage
    exact Nat.mul_le_mul hchars hwidth
  have hsm : storage a.chars pw ≤ m := Nat.le_trans hs hm
  have hcg : growthCost a.chars pw a.cap ≤ g := by
    unfold growthCost at *
    omega
  simp [prefixAllowed,hsm,hcg]
theorem prefix_refuses_storage (chars width cap m g : Nat) (hm : m < storage chars width) :
    prefixAllowed chars width cap m g = false := by
  have hn : ¬ storage chars width ≤ m := by omega
  simp [prefixAllowed,hn]
theorem prefix_refuses_growth (chars width cap m g : Nat) (hg : g < growthCost chars width cap) :
    prefixAllowed chars width cap m g = false := by
  have hn : ¬ growthCost chars width cap ≤ g := by omega
  simp [prefixAllowed,hn]
theorem exact_contract (l m mh g : Nat) : _realtime_utf8_csv_workspace l m mh g =
    m+max (2*m+4*capacity l) g+mh+262144 := by rfl
theorem preflight_contents_fit (scratch : Nat) (hs : scratch ≤ 65536) : scratch ≤ preflightAllowance := by
  simpa [preflightAllowance] using hs
theorem exact_quota (l m mh g : Nat) : admitted (_realtime_utf8_csv_workspace l m mh g) (_realtime_utf8_csv_workspace l m mh g) = true := by
  simp [admitted]
theorem one_byte_short (l m mh g : Nat) : admitted (_realtime_utf8_csv_workspace l m mh g) (_realtime_utf8_csv_workspace l m mh g-1) = false := by
  have hpos : 0 < _realtime_utf8_csv_workspace l m mh g := by
    simp [_realtime_utf8_csv_workspace,workspace,fixedAllowance] <;> omega
  have hn : ¬ _realtime_utf8_csv_workspace l m mh g ≤ _realtime_utf8_csv_workspace l m mh g-1 := by omega
  simp [admitted,hn]
theorem preflight_exact_quota : admitted preflightAllowance preflightAllowance = true := by simp [admitted]
theorem preflight_one_byte_short : admitted preflightAllowance (preflightAllowance-1) = false := by decide

def vectors : List Nat := [0,1,4095,4096,4097,8191,8192,8193,1048575,1048576,1048577,
  4194303,4194304,4194305,4294967295,4294967296,4294967297,
  18446744073709551615,18446744073709551616,18446744073709551617]
def mixedWitness : Nat × Nat × Nat × Nat := (4194843,6293560,1660,58721334)
def vectorInputs : List (Nat × Nat × Nat × Nat) := vectors.flatMap (fun l =>
  [0,min l 17,l].flatMap fun hc => [1,2,4].flatMap fun w =>
    let m := storage l w
    [(l,m,storage hc w,2*m+6*capacity l),(l,m,storage hc w,0),(l,l,hc,2*l+6*capacity l)]) ++ [mixedWitness]
def stepInputs : List CapacityState := vectors.map fun n => ⟨n,capacity n⟩
#guard vectorInputs.length = 541
#guard vectorInputs.contains mixedWitness
#guard _realtime_utf8_csv_workspace 4194843 6293560 1660 58721334 = 65278698
#guard vectorInputs.all fun (l,m,mh,g) => admitted (_realtime_utf8_csv_workspace l m mh g) (_realtime_utf8_csv_workspace l m mh g) &&
  !(admitted (_realtime_utf8_csv_workspace l m mh g) (_realtime_utf8_csv_workspace l m mh g-1))
#guard stepInputs.all fun s => (add s).chars = s.chars+1 && (add s).cap = capacity (s.chars+1)
#eval vectorInputs.forM fun (l,m,mh,g) => IO.println s!"VECTOR L={l} M={m} MH={mh} G={g} P={capacity l} Q={_realtime_utf8_csv_workspace l m mh g}"
#eval stepInputs.forM fun s => IO.println s!"STEP CHARS={s.chars} CAP={s.cap} NEXT_CHARS={(add s).chars} NEXT_CAP={(add s).cap}"
end UnicodeCsvBudget

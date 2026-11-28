/-!
Sequential byte accounting for `backend/FacilityData/repository.py:1012–1025`,
`:1057–1077`, `:4214–4218`, `:4242–4254`, and `:5617–5638`.

Assume bound v1/v2 rows partition string identities into v1-only, v2-only,
and shared identities counted once by `decoded_string_bytes`. `temporary`
covers decoded values held only by local references or the copies map. Those
references have been cleared before `_finish_csv_decode` returns their charge.
Assume the old reservation equals the retained and temporary byte counts and
other existing charges do not change during the sequential comparison. The
original input envelope remains charged. Python integers have arbitrary
precision; natural subtraction agrees where the partition ensures the bytes
subtracted are present. The model assumes the measured byte bounds rather than
proving that they bound allocations or modelling file/worker behaviour.
-/

namespace CsvDecodeReleaseBeforeFlush

structure State where
  source : Nat
  other : Nat
  v1Only : Nat
  v2Only : Nat
  shared : Nat
  temporary : Nat
  processing : Nat
deriving Repr, DecidableEq

def boundRows (s : State) : Nat := s.v1Only + s.v2Only + s.shared

def liveBytes (s : State) : Nat := s.source + s.other + boundRows s + s.temporary

def charged (s : State) : Nat := s.source + s.processing

def Exact (s : State) : Prop := s.processing = s.other + boundRows s + s.temporary

instance (s : State) : Decidable (Exact s) := by unfold Exact; infer_instance

/-- `repository.py:1064–1077`, after `:5630` drops the local references. -/
def _finish_csv_decode (s : State) : State :=
  let reservation := boundRows s + s.temporary
  let retained := boundRows s
  { s with temporary := 0, processing := s.processing - (reservation - retained) }

/-- `repository.py:1012–1017`; also models the identical receipt budget guard. -/
def _reserve_csv_output (s : State) (quota size : Nat) : Option State :=
  if charged s + size ≤ quota then
    some { s with other := s.other + size, processing := s.processing + size }
  else none

/-- `_ReservedCSVWriter.writerow`, `_write_csv_record`, `_csv_output_content_digest`. -/
def flush (s : State) (quota writer receipt digest : Nat) : Option State := do
  let writerState ← _reserve_csv_output s quota writer
  let receiptState ← _reserve_csv_output writerState quota receipt
  _reserve_csv_output receiptState quota digest

def initial (source other v1Only v2Only shared temporary : Nat) : State :=
  ⟨source, other, v1Only, v2Only, shared, temporary, other + (v1Only + v2Only + shared) + temporary⟩

def small (quota : Nat) : List State :=
  (List.range (quota + 1)).flatMap fun source =>
    (List.range (quota + 1)).flatMap fun shared =>
      (List.range (quota + 1)).filterMap fun temporary =>
        let s := initial source 1 1 1 shared temporary
        if charged s ≤ quota then some s else none

def badStates (quota : Nat) : List State := (small quota).filter fun s =>
  let finished := _finish_csv_decode s
  let expected := charged s - s.temporary
  charged finished != expected || charged finished != liveBytes finished ||
  (List.range (quota + 2)).any fun size =>
    (match flush finished quota size 1 1 with
     | some peak => charged peak != expected + size + 2 || decide (charged peak > quota)
     | none => decide (expected + size + 2 ≤ quota))

#eval (small 10).length
#eval badStates 10
#guard (badStates 10).isEmpty
#guard (small 10).any fun s =>
  s.temporary == 1 && decide (s.source > 0) && decide (s.shared > 0) &&
  (flush s 10 1 1 1).isNone &&
  (flush (_finish_csv_decode s) 10 1 1 1).any (fun peak => charged peak == 10)

theorem finish_exact (s : State) (hs : Exact s) :
    charged (_finish_csv_decode s) = liveBytes (_finish_csv_decode s) ∧
    charged (_finish_csv_decode s) + s.temporary = charged s ∧
    (_finish_csv_decode s).source = s.source := by
  have accounted : s.processing = s.other + boundRows s + s.temporary := hs
  have released : boundRows s + s.temporary - boundRows s = s.temporary := by omega
  change s.source + (s.processing - (boundRows s + s.temporary - boundRows s)) =
      s.source + s.other + boundRows s + 0 ∧
    s.source + (s.processing - (boundRows s + s.temporary - boundRows s)) + s.temporary =
      s.source + s.processing ∧ s.source = s.source
  rw [released]
  exact ⟨by omega, by omega, rfl⟩

theorem reserve_exact (s t : State) (quota size : Nat) (hs : Exact s)
    (ht : _reserve_csv_output s quota size = some t) :
    Exact t ∧ charged t = charged s + size ∧ charged t ≤ quota := by
  unfold _reserve_csv_output at ht
  split at ht
  · cases ht
    simp only [Exact, charged, boundRows] at *
    omega
  · contradiction

theorem flush_exact (s : State) (quota writer receipt digest : Nat) (hs : Exact s)
    (fits : charged s - s.temporary + writer + receipt + digest ≤ quota) :
    ∃ peak, flush (_finish_csv_decode s) quota writer receipt digest = some peak ∧
      charged peak = liveBytes peak ∧ charged peak ≤ quota := by
  let f := _finish_csv_decode s
  obtain ⟨fLive, fCharge, _⟩ := finish_exact s hs
  have live_exact (x : State) (h : charged x = liveBytes x) : Exact x := by
    simp only [charged, liveBytes, Exact] at *
    omega
  have charge_live (x : State) (h : Exact x) : charged x = liveBytes x := by
    simp only [charged, liveBytes, Exact] at *
    omega
  have firstFits : charged f + writer ≤ quota := by
    change charged f + s.temporary = charged s at fCharge
    omega
  let w := { f with other := f.other + writer, processing := f.processing + writer }
  have hw : _reserve_csv_output f quota writer = some w := by
    simp [_reserve_csv_output, firstFits, w]
  obtain ⟨wExact, wCharge, _⟩ := reserve_exact f w quota writer (live_exact f fLive) hw
  have secondFits : charged w + receipt ≤ quota := by
    change charged f + s.temporary = charged s at fCharge
    omega
  let r := { w with other := w.other + receipt, processing := w.processing + receipt }
  have hr : _reserve_csv_output w quota receipt = some r := by
    simp [_reserve_csv_output, secondFits, r]
  obtain ⟨rExact, rCharge, _⟩ := reserve_exact w r quota receipt wExact hr
  have thirdFits : charged r + digest ≤ quota := by
    change charged f + s.temporary = charged s at fCharge
    omega
  let d := { r with other := r.other + digest, processing := r.processing + digest }
  have hd : _reserve_csv_output r quota digest = some d := by
    simp [_reserve_csv_output, thirdFits, d]
  obtain ⟨dExact, _, dBound⟩ := reserve_exact r d quota digest rExact hd
  refine ⟨d, ?_, charge_live d dExact, dBound⟩
  change (do
    let w' ← _reserve_csv_output f quota writer
    let r' ← _reserve_csv_output w' quota receipt
    _reserve_csv_output r' quota digest) = some d
  simp [hw, hr, hd]

-- This partition of the observed pre-flush charge is illustrative. Only the
-- aggregate 8,392,319 and the released 4,196,976 were inferred from the trace.
def measured : State := initial 4196976 0 0 4195343 0 4196976

#guard charged measured + 46413492 == 59002787
#guard 67108864 - (charged measured + 46413492 + 64) == 8106013
#guard (flush measured 67108864 46413492 64 8394202).isNone
#guard (flush (_finish_csv_decode measured) 67108864 46413492 64 8394202).any
  (fun peak => charged peak == 63200077)

def vectors : List (State × Nat × Nat × Nat × Nat) :=
  [(initial 0 0 0 0 0 0, 0, 0, 0, 0),
   (initial 2 1 1 1 1 1, 10, 2, 1, 1),
   (initial 2 1 1 1 1 1, 9, 2, 1, 1),
   (initial 3 0 0 2 2 0, 10, 1, 1, 1),
   (initial 3 0 0 2 2 2, 11, 1, 0, 1),
   (measured, 67108864, 46413492, 64, 8394202)]

#eval do
  for (s, quota, writer, receipt, digest) in vectors do
    let finished := _finish_csv_decode s
    let old := (flush s quota writer receipt digest).map charged
    let new := (flush finished quota writer receipt digest).map charged
    IO.println s!"VECTOR source={s.source} other={s.other} v1={s.v1Only} v2={s.v2Only} shared={s.shared} temp={s.temporary} quota={quota} writer={writer} receipt={receipt} digest={digest} finished={charged finished} old={old} new={new}"

end CsvDecodeReleaseBeforeFlush

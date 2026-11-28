/-!
Arithmetic of backend/FacilityData/spot_config_provenance.py (whole 397 lines read):
compute_settings_file_sha25672ff; noninterpolating parser133-134;
normalization_workspace145 = 28 * len(text), admission148;
sort/fold key caches149-156; cached stripped values166-168;
nested canonical hash170-171; ordinary-error/local cleanup172-187.
Source workspace109 and canonical hash workspace243 are independent credits.
Python nonnegative arbitrary-precision int corresponds to Nat, without overflow.
Assumptions: unique section/key source chars K plus unique value chars V <= text
length M; each casefold output <=3K; strip never increases its input chars;
each payload character uses <=4 bytes. These are explicit library/storage
contracts, NOT proofs of ConfigParser, Unicode, Python strings or the allocator.
Equal input cache keys share each normalization once across DEFAULT inheritance;
copies counts repeated references to that same unique set, not new unique inputs.
No claim about parser/StringIO retained fields, container headers, internal/C
allocations, RSS/GC, semantic normalization, BaseException/OOM, arbitrary error
args, same-size file changes, or feasible allocation of huge arithmetic vectors.
Source/hash payloads are bounded by independently live credits (caller contract).
The protocol target owns temporal admission and release; native comparison is separate.
-/
namespace SettingsNormalizationBudget

structure Input where
  m : Nat
  k : Nat
  v : Nat
  fold1 : Nat
  fold2 : Nat
  keyStrip : Nat
  valueStrip : Nat
  width : Nat
  copies : Nat
deriving Repr, DecidableEq

/-- The actual normalization preflight expression at source145. -/
def compute_settings_file_sha256 (m : Nat) : Nat := 28 * m
def keyContents (x : Input) : Nat :=
  x.fold1 * x.width + x.fold2 * x.width + x.keyStrip * x.width
def valueContents (x : Input) : Nat := x.valueStrip * x.width
def required (x : Input) : Nat := keyContents x + valueContents x
/-- Dictionary sharing contract: zero visits own nothing; subsequent visits share. -/
def cachedContents (copies payload : Nat) : Nat := if copies = 0 then 0 else payload
def combinedReservation (m sourceCredit hashCredit : Nat) : Nat :=
  sourceCredit + compute_settings_file_sha256 m + hashCredit

def KeyAdmissible (x : Input) : Prop :=
  x.fold1 ≤ 3 * x.k ∧ x.fold2 ≤ 3 * x.k ∧ x.keyStrip ≤ x.k ∧ x.width ≤ 4
instance (x : Input) : Decidable (KeyAdmissible x) := by unfold KeyAdmissible; infer_instance
def ValueAdmissible (x : Input) : Prop := x.valueStrip ≤ x.v ∧ x.width ≤ 4
instance (x : Input) : Decidable (ValueAdmissible x) := by unfold ValueAdmissible; infer_instance
def Admissible (x : Input) : Prop :=
  x.k + x.v ≤ x.m ∧ KeyAdmissible x ∧ ValueAdmissible x
instance (x : Input) : Decidable (Admissible x) := by unfold Admissible; infer_instance

def boundedInputs (bound : Nat) : List Input :=
  (List.range (bound + 1)).flatMap fun m =>
    (List.range (m + 2)).flatMap fun k =>
      (List.range (m + 2)).flatMap fun v =>
        (List.range 6).flatMap fun width =>
          (List.range 5).map fun copies => ⟨m,k,v,3*k,3*k,k,v,width,copies⟩
def badKey (bound : Nat) : List Input := (boundedInputs bound).filter fun x =>
  decide (KeyAdmissible x) && decide (keyContents x > 28 * x.k)
def badValue (bound : Nat) : List Input := (boundedInputs bound).filter fun x =>
  decide (ValueAdmissible x) && decide (valueContents x > 4 * x.v)
def badBudget (bound : Nat) : List Input := (boundedInputs bound).filter fun x =>
  decide (Admissible x) && decide (required x > compute_settings_file_sha256 x.m)
def badCache (bound : Nat) : List Input := (boundedInputs bound).filter fun x =>
  decide (cachedContents x.copies (required x) > required x)
def badCombined (bound : Nat) : List (Input × Nat × Nat) :=
  (boundedInputs bound).flatMap fun x =>
    if Admissible x then [0,1,5].flatMap fun source => [0,1,5].filterMap fun hash =>
      if source + cachedContents x.copies (required x) + hash ≤
          combinedReservation x.m source hash then none else some (x,source,hash)
    else []

#eval badKey 4
#eval badValue 4
#eval badBudget 4
#eval badCache 4
#eval badCombined 4
#guard (badKey 4).isEmpty
#guard (badValue 4).isEmpty
#guard (badBudget 4).isEmpty
#guard (badCache 4).isEmpty
#guard (badCombined 4).isEmpty
#guard (boundedInputs 4).length = 2700
#guard (boundedInputs 4).any fun x => x == ⟨0,0,0,0,0,0,0,4,0⟩
#guard (boundedInputs 4).any fun x => x == ⟨4,4,0,12,12,4,0,4,4⟩
#guard (boundedInputs 4).any fun x => x == ⟨4,0,4,0,0,0,4,4,4⟩
#guard (boundedInputs 4).any fun x => x == ⟨4,5,5,15,15,5,5,5,4⟩

theorem key_covered (x : Input) (h : KeyAdmissible x) :
    keyContents x ≤ 28 * x.k := by
  rcases h with ⟨h1,h2,hs,hw⟩
  have a := Nat.mul_le_mul h1 hw
  have b := Nat.mul_le_mul h2 hw
  have c := Nat.mul_le_mul hs hw
  unfold keyContents
  omega
theorem value_covered (x : Input) (h : ValueAdmissible x) :
    valueContents x ≤ 4 * x.v := by
  rcases h with ⟨hv,hw⟩
  have a := Nat.mul_le_mul hv hw
  unfold valueContents
  omega
theorem normalization_covered (x : Input) (h : Admissible x) :
    required x ≤ compute_settings_file_sha256 x.m := by
  rcases h with ⟨hm,hk,hv⟩
  have a := key_covered x hk
  have b := value_covered x hv
  unfold required compute_settings_file_sha256
  omega
theorem cache_once (copies payload : Nat) :
    cachedContents copies payload ≤ payload := by
  unfold cachedContents
  split <;> omega
theorem independent_credits (x : Input) (sourceCredit sourcePayload hashCredit hashPayload : Nat)
    (h : Admissible x) (hs : sourcePayload ≤ sourceCredit) (hh : hashPayload ≤ hashCredit) :
    sourcePayload + cachedContents x.copies (required x) + hashPayload ≤
      combinedReservation x.m sourceCredit hashCredit := by
  have hn := normalization_covered x h
  have hc := cache_once x.copies (required x)
  unfold combinedReservation
  omega

def vectors : List Input :=
  [⟨0,0,0,0,0,0,0,4,0⟩,⟨0,0,0,0,0,0,0,4,100⟩,
   ⟨1,1,0,3,3,1,0,4,1⟩,⟨1,1,0,3,3,1,0,4,100⟩,
   ⟨1,0,1,0,0,0,1,4,100⟩,⟨2,1,1,3,3,1,1,4,2⟩,
   ⟨3,1,2,1,1,1,2,1,3⟩,⟨3,1,2,1,1,0,1,2,3⟩,
   ⟨5,2,3,6,6,2,3,4,4⟩,⟨5,5,0,15,15,5,0,4,0⟩,
   ⟨4096,4096,0,12288,12288,4096,0,4,100⟩,
   ⟨4096,0,4096,0,0,0,4096,4,100⟩,
   ⟨18446744073709551616,18446744073709551616,0,55340232221128654848,
     55340232221128654848,18446744073709551616,0,4,18446744073709551616⟩]
def jsonNat (key : String) (value : Nat) : String := "\"" ++ key ++ "\":" ++ toString value
def emitVector (x : Input) : IO Unit := IO.println ("{" ++ String.intercalate "," [
  jsonNat "m" x.m, jsonNat "k" x.k, jsonNat "v" x.v, jsonNat "copies" x.copies,
  jsonNat "fold1" x.fold1, jsonNat "fold2" x.fold2, jsonNat "key_strip" x.keyStrip,
  jsonNat "value_strip" x.valueStrip, jsonNat "width" x.width,
  jsonNat "source_credit" 5, jsonNat "hash_credit" 7,
  jsonNat "reserve" (compute_settings_file_sha256 x.m), jsonNat "required" (required x),
  jsonNat "cached" (cachedContents x.copies (required x)),
  jsonNat "combined" (combinedReservation x.m 5 7)] ++ "}")
#eval vectors.forM emitVector

/-- Formula-only vectors for native callback checks on actual INI of length m.
The final value is arithmetic-only; it does not request a huge allocation.
These added declarations do not change any frozen definition or theorem type. -/
def formulaLengths : List Nat := [0,1,4,19,37,64,128,256,1024,4096,18446744073709551616]
def emitFormulaVector (m : Nat) : IO Unit := IO.println ("{" ++ String.intercalate "," [
  jsonNat "m" m, jsonNat "reserve" (compute_settings_file_sha256 m)] ++ "}")
#eval formulaLengths.forM emitFormulaVector
end SettingsNormalizationBudget

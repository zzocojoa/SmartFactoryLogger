/-!
Arithmetic target for spot_config_provenance.py72-150 (whole360 lines read):
stat96, source_workspace101=5*(n+1), admitted104, unbuffered read110=n+1,
size equality111, codec attempts116ff, canonical hash143ff, raw/text clear149-150.
Nested hash reservation206 is separately charged. Actual callback is repository.py
_reserve_csv_output960-976, bound1487; check/add/subtract under runtime lock.
Python nonnegative arbitrary-size int maps to Nat, with no overflow premise.
Assume raw<=read capacity, decoded chars<=raw, width<=4. These are codec/storage
contracts, NOT proofs of utf-8-sig/utf-8/cp949/euc-kr or Python allocation.
Success requires raw=n. The peak bound conservatively permits decoding all
n+1 bytes although the implementation rejects changed size before decoding.
Both source and nested canonical hash reservations stay live independently.
Exclude parser/normalization/shared strings, C/decoder/encoder internal memory,
object overhead, RSS/GC, same-size mutation/identity, untrusted callbacks,
arbitrary traceback retention, BaseException/OOM and API allocation limits.
The TLA target owns ordering/cleanup; native differential comparison is separate.
-/
namespace SettingsSourceBudget

structure Input where
  n : Nat
  raw : Nat
  chars : Nat
  width : Nat
deriving Repr, DecidableEq

def readCapacity (n : Nat) : Nat := n + 1
/-- Source workspace expression at spot_config_provenance.py101. -/
def compute_settings_file_sha256 (n : Nat) : Nat := 5 * (n + 1)
def required (x : Input) : Nat := x.raw + x.chars * x.width
/-- Source111 rejects unequal observed size before decoding/canonical hashing. -/
def validate_source_size (n raw : Nat) : Bool := raw == n
/-- Separate reservations add; nesting is not permission to reuse source credit. -/
def combinedReservation (n hashCredit : Nat) : Nat :=
  compute_settings_file_sha256 n + hashCredit

def Admissible (x : Input) : Prop :=
  x.raw ≤ readCapacity x.n ∧ x.chars ≤ x.raw ∧ x.width ≤ 4
instance (x : Input) : Decidable (Admissible x) := by unfold Admissible; infer_instance
def ReadWindow (n : Nat) : Prop := n < readCapacity n ∧ readCapacity n ≤ n + 1
instance (n : Nat) : Decidable (ReadWindow n) := by unfold ReadWindow; infer_instance
def SizeExact (x : Input) : Prop := validate_source_size x.n x.raw = true ↔ x.raw = x.n
instance (x : Input) : Decidable (SizeExact x) := by unfold SizeExact; infer_instance

def boundedInputs (bound : Nat) : List Input :=
  (List.range (bound + 1)).flatMap fun n =>
    (List.range (n + 3)).flatMap fun raw =>
      (List.range (raw + 2)).flatMap fun chars =>
        (List.range 6).map fun width => ⟨n,raw,chars,width⟩
def badBudget (bound : Nat) : List Input := (boundedInputs bound).filter fun x =>
  decide (Admissible x) && decide (required x > compute_settings_file_sha256 x.n)
def badChecks (bound : Nat) : List Input := (boundedInputs bound).filter fun x =>
  !decide (ReadWindow x.n ∧ SizeExact x)
def badCombined (bound : Nat) : List (Input × Nat) :=
  (boundedInputs bound).flatMap fun x =>
    if Admissible x then [0,1,5].filterMap fun h =>
      if required x + h ≤ combinedReservation x.n h then none else some (x,h)
    else []

#eval badBudget 6
#eval badChecks 6
#eval badCombined 6
#guard (badBudget 6).isEmpty
#guard (badChecks 6).isEmpty
#guard (badCombined 6).isEmpty
#guard (boundedInputs 6).length = 1218
#guard (boundedInputs 6).any fun x => x == ⟨0,0,0,1⟩
#guard (boundedInputs 6).any fun x => x == ⟨0,1,1,4⟩
#guard (boundedInputs 6).any fun x => x == ⟨6,6,6,4⟩
#guard (boundedInputs 6).any fun x => x == ⟨6,7,7,4⟩
#guard (boundedInputs 6).any fun x => x == ⟨6,8,9,5⟩

theorem read_window (n : Nat) : ReadWindow n := by
  unfold ReadWindow readCapacity
  omega

theorem source_covered (x : Input) (h : Admissible x) :
    required x ≤ compute_settings_file_sha256 x.n := by
  rcases h with ⟨hr, hc, hw⟩
  have hm : x.chars * x.width ≤ x.raw * 4 := Nat.mul_le_mul hc hw
  unfold readCapacity at hr
  unfold required compute_settings_file_sha256
  omega

theorem size_validation_exact (n raw : Nat) :
    validate_source_size n raw = true ↔ raw = n := by
  simp [validate_source_size]

theorem source_hash_covered (x : Input) (hashCredit hashPayload : Nat)
    (h : Admissible x) (hh : hashPayload ≤ hashCredit) :
    required x + hashPayload ≤ combinedReservation x.n hashCredit := by
  have hs := source_covered x h
  unfold combinedReservation
  omega

def vectors : List Input :=
  [⟨0,0,0,1⟩,⟨0,1,0,0⟩,⟨0,1,1,4⟩,⟨1,0,0,1⟩,⟨1,1,1,1⟩,
   ⟨1,1,1,2⟩,⟨1,1,1,4⟩,⟨1,2,2,4⟩,⟨3,3,1,4⟩,⟨3,4,4,4⟩,
   ⟨5,5,5,4⟩,⟨5,6,3,2⟩,⟨8192,8192,8192,4⟩,⟨8192,8193,8193,4⟩,
   ⟨18446744073709551616,18446744073709551616,18446744073709551616,4⟩,
   ⟨18446744073709551616,18446744073709551617,18446744073709551617,4⟩]
def jsonNat (key : String) (value : Nat) : String := "\"" ++ key ++ "\":" ++ toString value
def emitVector (x : Input) : IO Unit := IO.println ("{" ++ String.intercalate "," [
  jsonNat "n" x.n, jsonNat "r" x.raw, jsonNat "chars" x.chars, jsonNat "width" x.width,
  jsonNat "cap" (readCapacity x.n), jsonNat "reserve" (compute_settings_file_sha256 x.n),
  jsonNat "required" (required x), "\"size_ok\":" ++ toString (validate_source_size x.n x.raw)] ++ "}")
#eval vectors.forM emitVector
end SettingsSourceBudget

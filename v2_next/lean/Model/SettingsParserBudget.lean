/-!
Source: backend/FacilityData/spot_config_provenance.py, whole 423 lines read.
compute_settings_file_sha25674ff: parser_lines143, diagnostic_chars144,
parser_workspace145, denial146, admission148, parser149 and StringIO152.
Independent source112, normalization165, JSON269 credits; cleanup155-157,191-213.
Python nonnegative arbitrary-size ints map to Nat, without overflow assumptions.
L=LF+1; digits is decimal string length. Native tests must compare that operation.
Normal content <=48M and repr R<=10M+2L are source-based ledger assumptions.
Message <=128+R+(d+12)L implies message<=D=128+10M+(d+14)L.
Actual diagnostic contents <=4*(R+3*message), message<=D, are hypotheses.
This is not proof of CPython ConfigParser, Unicode/repr, codec, StringIO internals,
parser line splitting, allocator/container/regex/accessor overhead, RSS/GC,
error alias cleanup, arbitrary exception args, BaseException/OOM or the whole app.
Runtime scope is stock CPython 3.12.6, interpolation=None, optionxform=str,
strict duplicate rejection, fixed source label <string>, absent foreign aliases.
Independent source/normalization/hash credits remain live by caller contract;
the protocol model owns admission-before-allocation and temporal release.
Native actual-text inputs have LF<=M; the general arithmetic does not require it.
Large vectors are arithmetic-only, not requests to allocate beyond sys.maxsize.
-/
namespace SettingsParserBudget

def parser_lines (lf : Nat) : Nat := lf + 1
def decimalDigits (lines : Nat) : Nat := (toString lines).length
def diagnostic_chars (m lines digits : Nat) : Nat := 128 + 10 * m + (digits + 14) * lines
def diagnosticBudget (m lf : Nat) : Nat :=
  diagnostic_chars m (parser_lines lf) (decimalDigits (parser_lines lf))
/-- Actual preflight expression at source145, not the entire Python function. -/
def compute_settings_file_sha256 (m lf : Nat) : Nat := 48 * m + 16 * diagnosticBudget m lf
def reprBound (m lf : Nat) : Nat := 10 * m + 2 * parser_lines lf
def messageBound (m lf repr : Nat) : Nat :=
  128 + repr + (decimalDigits (parser_lines lf) + 12) * parser_lines lf
def admitted (m lf limit : Nat) : Bool := decide (compute_settings_file_sha256 m lf ≤ limit)
def combinedReservation (m lf source norm hash : Nat) : Nat :=
  source + compute_settings_file_sha256 m lf + norm + hash

structure Input where
  m : Nat
  lf : Nat
  normal : Nat
  repr : Nat
  message : Nat
  diagnostic : Nat
deriving Repr, DecidableEq

def Admissible (x : Input) : Prop :=
  x.normal ≤ 48*x.m ∧ x.repr ≤ reprBound x.m x.lf ∧
  x.message ≤ diagnosticBudget x.m x.lf ∧ x.diagnostic ≤ 4*(x.repr+3*x.message)
instance (x : Input) : Decidable (Admissible x) := by unfold Admissible; infer_instance

def boundedInputs (bound : Nat) : List Input :=
  let sizes := ((List.range (bound+1)).flatMap fun m =>
    (List.range (m+2)).map fun lf => (m,lf)) ++
    [(9,8),(10,9),(99,98),(100,99),(999,998),(1000,999),(64,0),(4096,0)]
  sizes.flatMap fun (m,lf) => [0,48*m].flatMap fun normal =>
    [0,reprBound m lf].flatMap fun repr => [0,messageBound m lf repr].flatMap fun message =>
      [0,4*(repr+3*message)].map fun diagnostic => ⟨m,lf,normal,repr,message,diagnostic⟩
def badLines (bound : Nat) : List Input := (boundedInputs bound).filter fun x =>
  decide (parser_lines x.lf ≠ x.lf+1)
def badRepr (bound : Nat) : List Input := (boundedInputs bound).filter fun x =>
  decide (x.repr ≤ reprBound x.m x.lf) && decide (x.repr > diagnosticBudget x.m x.lf)
def badMessage (bound : Nat) : List Input := (boundedInputs bound).filter fun x =>
  decide (x.repr ≤ reprBound x.m x.lf ∧ x.message ≤ messageBound x.m x.lf x.repr) &&
  decide (x.message > diagnosticBudget x.m x.lf)
def badBudget (bound : Nat) : List Input := (boundedInputs bound).filter fun x =>
  decide (Admissible x) && decide (x.normal+x.diagnostic > compute_settings_file_sha256 x.m x.lf)
def badCombined (bound : Nat) : List (Input × Nat × Nat × Nat) :=
  (boundedInputs bound).flatMap fun x =>
    if Admissible x then [(1,0,0),(0,1,0),(0,0,1),(1,2,3)].filterMap fun (s,n,h) =>
      if s+x.normal+x.diagnostic+n+h ≤ combinedReservation x.m x.lf s n h
      then none else some (x,s,n,h) else []
def badAdmission (bound : Nat) : List (Input × Nat) :=
  (boundedInputs bound).flatMap fun x =>
    let p := compute_settings_file_sha256 x.m x.lf
    [p-1,p,p+1].filterMap fun limit =>
      if admitted x.m x.lf limit == decide (p ≤ limit) then none else some (x,limit)

#eval badLines 5
#eval badRepr 5
#eval badMessage 5
#eval badBudget 5
#eval badCombined 5
#eval badAdmission 5
#guard (badLines 5).isEmpty
#guard (badRepr 5).isEmpty
#guard (badMessage 5).isEmpty
#guard (badBudget 5).isEmpty
#guard (badCombined 5).isEmpty
#guard (badAdmission 5).isEmpty
#guard (boundedInputs 5).length = 560
#guard (boundedInputs 5).any fun x => x.m == 0 && x.lf == 0
#guard (boundedInputs 5).any fun x => x.m == 4096 && x.normal == 48*4096 && x.diagnostic > 0
#guard (boundedInputs 5).any fun x => x.lf == 9
#guard (boundedInputs 5).any fun x => x.lf == 99
#guard (boundedInputs 5).any fun x => x.lf == 999

/-- Added coverage for independent-credit loss exceeding the conservative slack. -/
def badCombinedLarge (bound : Nat) : List (Input × Nat × Nat × Nat) :=
  (boundedInputs bound).flatMap fun x =>
    if Admissible x then [(4096,0,0),(0,4096,0),(0,0,4096)].filterMap fun (s,n,h) =>
      if s+x.normal+x.diagnostic+n+h ≤ combinedReservation x.m x.lf s n h
      then none else some (x,s,n,h) else []
#eval badCombinedLarge 5
#guard (badCombinedLarge 5).isEmpty

theorem lines_exact (lf : Nat) : parser_lines lf = lf+1 := by rfl
theorem repr_fits (m lf repr : Nat) (h : repr ≤ reprBound m lf) :
    repr ≤ diagnosticBudget m lf := by
  have hl : 2 * parser_lines lf ≤
      (decimalDigits (parser_lines lf) + 14) * parser_lines lf :=
    Nat.mul_le_mul_right _ (by omega)
  unfold reprBound at h
  unfold diagnosticBudget diagnostic_chars
  omega
theorem message_fits (m lf repr message : Nat) (hr : repr ≤ reprBound m lf)
    (hc : message ≤ messageBound m lf repr) : message ≤ diagnosticBudget m lf := by
  unfold reprBound at hr
  unfold messageBound at hc
  unfold diagnosticBudget diagnostic_chars
  simp only [Nat.add_mul] at hc ⊢
  omega
theorem parser_covered (x : Input) (h : Admissible x) :
    x.normal+x.diagnostic ≤ compute_settings_file_sha256 x.m x.lf := by
  rcases h with ⟨hn,hr,hc,hd⟩
  have hrd := repr_fits x.m x.lf x.repr hr
  unfold compute_settings_file_sha256
  omega
theorem independent_credits (x : Input) (s n h sp np hp : Nat) (hx : Admissible x)
    (hs : sp≤s) (hn : np≤n) (hh : hp≤h) :
    sp+x.normal+x.diagnostic+np+hp ≤ combinedReservation x.m x.lf s n h := by
  have hp := parser_covered x hx
  unfold combinedReservation
  omega
theorem admission_exact (m lf limit : Nat) :
    admitted m lf limit = true ↔ compute_settings_file_sha256 m lf ≤ limit := by
  simp [admitted]

def vectors : List (Nat × Nat) :=
  [(0,0),(1,0),(1,1),(4,0),(4,4),(9,8),(10,9),(19,3),(37,10),
   (64,0),(99,98),(100,99),(128,127),(256,0),(999,998),(1000,999),
   (1024,1024),(4096,0),(4096,4096),(18446744073709551616,18446744073709551616)]
def jsonNat (key : String) (value : Nat) : String := "\"" ++ key ++ "\":" ++ toString value
def emitVector (v : Nat × Nat) : IO Unit := do
  let (m,lf) := v
  let p := compute_settings_file_sha256 m lf
  IO.println ("{" ++ String.intercalate "," [jsonNat "m" m,jsonNat "lf" lf,
    jsonNat "l" (parser_lines lf),jsonNat "d" (decimalDigits (parser_lines lf)),
    jsonNat "D" (diagnosticBudget m lf),jsonNat "P" p,
    "\"below_admitted\":" ++ toString (admitted m lf (p-1)),
    "\"exact_admitted\":" ++ toString (admitted m lf p),
    "\"above_admitted\":" ++ toString (admitted m lf (p+1)),
    "\"arithmetic_only\":" ++ toString (decide (m > 9223372036854775807))] ++ "}")
#eval vectors.forM emitVector
end SettingsParserBudget

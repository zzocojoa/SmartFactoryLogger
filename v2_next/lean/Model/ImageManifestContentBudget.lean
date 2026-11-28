/-!
Authorized source route: verified base84ed7884b8192e555fc95e2666c7654c0bfd55c8,
repository.py Git bloba36f9bf0ed79769cdb2a587060b7f24d97bceccd + entire current diff.
Current SHA C478D7098572DE9A42E6E346551A4F458435EC26E24E9FB77A5772158CEBE461.
Full current target/callers read: capacity356-363, helper1520-1571, final1573ff,
initial caller2605. spot_image_fact.py58 filename=spot_image_fact.csv (19 chars),
builder1048-1088, spot_api.py552-558 mode normalization and health1561ff read.
Python nonnegative arbitrary integers map to Nat; no overflow assumption.
Assume normalized standard pathlib rendering <=max(1,sum(part lengths+1)),
joining adds at most one separator, absolute capture paths only reduce this bound.
Strip output chars<=raw length; fallback spot_images length11; each owned text
uses <=4 bytes/char. Both getter digest contents <=64 ASCII bytes; owned normalized
mode<=8 ASCII bytes (off/event/interval/all). Long borrowed fallback config/mode and
last_write_at references have no newly owned contents and are not recharged.
Fresh strip, returned fact/capture paths and two getter digests conservatively
count peak owned contents; strip can share its input and some getter data dies
before return, so this is not precise actual allocation or only final dict bytes.
Path/internal normalization, source objects/config parsing, allocator/RSS, getter
internal work, offline scans, arbitrary aliases, BaseException/OOM, and temporal
cleanup are outside this arithmetic proof. Native path tests and TLA are separate.
-/
namespace ImageManifestContentBudget

def partTotal (parts : List Nat) : Nat := (parts.map fun n => n+1).sum
def logBound (parts : List Nat) : Nat := max 1 (partTotal parts)
def factFilenameLength : Nat := 19
def characterBudget (parts : List Nat) (raw : Nat) : Nat :=
  raw + 2*(logBound parts+1) + max raw 11 + factFilenameLength
/-- Exact helper arithmetic at repository.py360-363. -/
def _image_manifest_content_capacity (parts : List Nat) (raw : Nat) : Nat :=
  4*characterBudget parts raw + 128 + 8

structure Input where
  parts : List Nat
  raw : Nat
  stripped : Nat
  factChars : Nat
  captureChars : Nat
  stripWidth : Nat
  factWidth : Nat
  captureWidth : Nat
  digest1 : Nat
  digest2 : Nat
  ownedMode : Nat
deriving Repr, DecidableEq
def TextAdmissible (x : Input) : Prop :=
  x.stripped≤x.raw ∧ x.factChars≤logBound x.parts+1+factFilenameLength ∧
  x.captureChars≤logBound x.parts+1+max x.raw 11
instance (x : Input) : Decidable (TextAdmissible x) := by unfold TextAdmissible; infer_instance
def Admissible (x : Input) : Prop :=
  TextAdmissible x ∧ x.stripWidth≤4 ∧ x.factWidth≤4 ∧ x.captureWidth≤4 ∧
  x.digest1≤64 ∧ x.digest2≤64 ∧ x.ownedMode≤8
instance (x : Input) : Decidable (Admissible x) := by unfold Admissible; infer_instance
def required (x : Input) : Nat :=
  x.stripped*x.stripWidth+x.factChars*x.factWidth+x.captureChars*x.captureWidth+
  x.digest1+x.digest2+x.ownedMode

def boundedInputs : List Input :=
  [[],[1],[1,3],[4096]].flatMap fun parts =>
    [0,1,10,11,12,4096].flatMap fun raw => [1,2,4].flatMap fun w =>
      [0,64].flatMap fun d1 => [0,64].flatMap fun d2 => [0,8].flatMap fun mode =>
        [⟨parts,raw,0,0,0,w,w,w,d1,d2,mode⟩,
         ⟨parts,raw,raw,logBound parts+1+factFilenameLength,logBound parts+1+max raw 11,w,w,w,d1,d2,mode⟩]
def badParts : List Input := boundedInputs.filter fun x =>
  decide (partTotal x.parts ≠ x.parts.sum+x.parts.length)
def badText : List Input := boundedInputs.filter fun x =>
  decide (TextAdmissible x) &&
  decide (x.stripped+x.factChars+x.captureChars>characterBudget x.parts x.raw)
def badContents : List Input := boundedInputs.filter fun x =>
  decide (Admissible x) && decide (required x>_image_manifest_content_capacity x.parts x.raw)
#eval badParts
#eval badText
#eval badContents
#guard badParts.isEmpty
#guard badText.isEmpty
#guard badContents.isEmpty
#guard boundedInputs.length = 1152
#guard boundedInputs.any fun x => x.parts==[] && x.raw==0 && x.captureChars==13
#guard boundedInputs.any fun x => x.raw==10 && x.digest1==64 && x.digest2==64 && x.ownedMode==8
#guard boundedInputs.any fun x => x.raw==11 && x.stripWidth==4
#guard boundedInputs.any fun x => x.raw==12 && x.captureWidth==4
#guard boundedInputs.any fun x => x.parts==[4096] && x.raw==4096 && x.stripped==4096
#guard _image_manifest_content_capacity [] 0 = 272

theorem parts_accounting (parts : List Nat) :
    partTotal parts = parts.sum+parts.length := by
  induction parts with
  | nil => rfl
  | cons n tail ih =>
    simp only [partTotal, List.map_cons, List.sum_cons, List.length_cons] at *
    omega
theorem text_covered (x : Input) (h : TextAdmissible x) :
    x.stripped+x.factChars+x.captureChars≤characterBudget x.parts x.raw := by
  rcases h with ⟨hs, hf, hc⟩
  unfold characterBudget
  omega
theorem contents_covered (x : Input) (h : Admissible x) :
    required x≤_image_manifest_content_capacity x.parts x.raw := by
  rcases h with ⟨ht, hsw, hfw, hcw, hd1, hd2, hm⟩
  have ht' := text_covered x ht
  have hs := Nat.mul_le_mul_left x.stripped hsw
  have hf := Nat.mul_le_mul_left x.factChars hfw
  have hc := Nat.mul_le_mul_left x.captureChars hcw
  unfold required _image_manifest_content_capacity
  omega
theorem empty_fallback : _image_manifest_content_capacity [] 0 = 272 := by decide

def vectors : List (List Nat × Nat) :=
  [([],0),([],10),([],11),([],12),([1],0),([1],11),([1,3],1),([2,3],16),
   ([3,5,4],32),([4096],0),([1],4096),([18446744073709551616],18446744073709551616)]
def jsonNat (key : String) (value : Nat) : String := "\"" ++ key ++ "\":" ++ toString value
def emitVector (v : List Nat × Nat) : IO Unit := do
  let (parts,raw) := v
  IO.println ("{" ++ String.intercalate "," [
    "\"part_lengths\":[" ++ String.intercalate "," (parts.map toString) ++ "]",
    jsonNat "raw_length" raw,jsonNat "log_bound" (logBound parts),
    jsonNat "capture_bound" (max raw 11),jsonNat "filename_length" factFilenameLength,
    jsonNat "capacity" (_image_manifest_content_capacity parts raw),
    "\"arithmetic_only\":" ++ toString (decide (raw>9223372036854775807))] ++ "}")
#eval vectors.forM emitVector
end ImageManifestContentBudget

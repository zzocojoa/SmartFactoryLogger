/-!
backend/FacilityData/changeover_candidate_resolution_fact.py (all 478 lines read):
_manifest_content_capacity95-101; content admission118-119; returned path126,
fact SHA129, source SHA130 and sha256: prefix ID131. Hash scratch148-161 is separate.
Python nonnegative arbitrary-precision integer arithmetic maps to Nat.
Input parts are lengths of standard pathlib's already-normalized path parts.
ASSUME rendered path chars <= max(1,sum(part length+1)), including '.' for empty
relative parts, and Python path string contents width <=4 bytes per code point.
ASSUME distinct fact/source digest contents <=64 ASCII bytes each and source ID
contents <=71 ASCII bytes. Optional fields may be absent/zero; the reservation is
conservative. Constants and required_columns entries remain borrowed references;
the copied list container is not new string content. No source path is returned.
This proves arithmetic under these contracts, NOT pathlib normalization/rendering,
Python str/Unicode/hash implementation, object/container/allocator/RSS accounting,
ordinary cleanup timing or concurrent admission. Native actual-path/content checks
and the protocol model are separate. Big vectors do not request huge allocations.
-/
namespace FactManifestCapacity

def partTotal (parts : List Nat) : Nat := (parts.map fun n => n+1).sum
def pathBound (parts : List Nat) : Nat := max 1 (partTotal parts)
def pathReservation (parts : List Nat) : Nat := 4 * pathBound parts
/-- Transcription of source100-101, with normalized part lengths as the input. -/
def _manifest_content_capacity (parts : List Nat) (hasSource : Bool) : Nat :=
  pathReservation parts + 64 + (if hasSource then 64+71 else 0)

structure Input where
  parts : List Nat
  rendered : Nat
  width : Nat
  factDigest : Nat
  sourceDigest : Nat
  sourceId : Nat
  hasSource : Bool
deriving Repr, DecidableEq
def required (x : Input) : Nat :=
  x.rendered*x.width+x.factDigest+(if x.hasSource then x.sourceDigest+x.sourceId else 0)
def Admissible (x : Input) : Prop :=
  x.rendered≤pathBound x.parts ∧ x.width≤4 ∧ x.factDigest≤64 ∧
  x.sourceDigest≤64 ∧ x.sourceId≤71
instance (x : Input) : Decidable (Admissible x) := by unfold Admissible; infer_instance

def boundedInputs : List Input :=
  let parts := [[]] ++ ((List.range 3).map fun n => [n]) ++
    ((List.range 3).flatMap fun a => (List.range 3).map fun b => [a,b]) ++ [[4096]]
  parts.flatMap fun lengths => [0,pathBound lengths,pathBound lengths+1].flatMap fun rendered =>
    [1,4,5].flatMap fun width => [0,64].flatMap fun fact =>
      [(0,0),(64,71)].flatMap fun (digest,id) =>
        [false,true].map fun hasSource => ⟨lengths,rendered,width,fact,digest,id,hasSource⟩
def badParts : List Input := boundedInputs.filter fun x =>
  decide (partTotal x.parts ≠ x.parts.sum+x.parts.length)
def badPath : List Input := boundedInputs.filter fun x =>
  decide (x.rendered≤pathBound x.parts ∧ x.width≤4) &&
  decide (x.rendered*x.width>pathReservation x.parts)
def badCapacity : List Input := boundedInputs.filter fun x =>
  decide (Admissible x) && decide (required x>_manifest_content_capacity x.parts x.hasSource)
def badDelta : List Input := boundedInputs.filter fun x =>
  decide (_manifest_content_capacity x.parts true ≠ _manifest_content_capacity x.parts false+135)
def badLarger : List (Input × Nat) := boundedInputs.flatMap fun x =>
  if Admissible x then [0,1,4096].filterMap fun extra =>
    let reserved := _manifest_content_capacity x.parts x.hasSource+extra
    if required x≤reserved then none else some (x,extra)
  else []

#eval badParts
#eval badPath
#eval badCapacity
#eval badDelta
#eval badLarger
#guard badParts.isEmpty
#guard badPath.isEmpty
#guard badCapacity.isEmpty
#guard badDelta.isEmpty
#guard badLarger.isEmpty
#guard boundedInputs.length = 1008
#guard boundedInputs.any fun x => x.parts==[] && x.rendered==1 && x.width==4 && x.hasSource==false
#guard boundedInputs.any fun x => x.parts==[] && x.rendered==1 && x.width==4 && x.hasSource==true
#guard boundedInputs.any fun x => x.parts==[1,2] && x.rendered==5 && x.width==4
#guard boundedInputs.any fun x => x.parts==[4096] && x.rendered==4097 && x.sourceId==71
#guard _manifest_content_capacity [] false = 68
#guard _manifest_content_capacity [] true = 203

theorem parts_accounting (parts : List Nat) :
    partTotal parts = parts.sum+parts.length := by
  induction parts with
  | nil => rfl
  | cons n tail ih =>
    simp only [partTotal,List.map_cons,List.sum_cons,List.length_cons] at *
    omega
theorem path_covered (parts : List Nat) (rendered width : Nat)
    (hp : rendered≤pathBound parts) (hw : width≤4) :
    rendered*width≤pathReservation parts := by
  have hm := Nat.mul_le_mul hp hw
  unfold pathReservation
  omega
theorem contents_covered (x : Input) (h : Admissible x) :
    required x≤_manifest_content_capacity x.parts x.hasSource := by
  rcases h with ⟨hp,hw,hf,hs,hi⟩
  have hb := path_covered x.parts x.rendered x.width hp hw
  cases hc : x.hasSource <;> simp [required,_manifest_content_capacity,hc] <;> omega
theorem source_delta (parts : List Nat) :
    _manifest_content_capacity parts true = _manifest_content_capacity parts false+135 := by
  simp [_manifest_content_capacity]
theorem empty_capacity :
    _manifest_content_capacity [] false = 68 ∧ _manifest_content_capacity [] true = 203 := by decide
theorem larger_reservation (x : Input) (reserved : Nat) (h : Admissible x)
    (hb : _manifest_content_capacity x.parts x.hasSource≤reserved) : required x≤reserved := by
  exact Nat.le_trans (contents_covered x h) hb

def vectorParts : List (List Nat) :=
  [[],[1],[3],[1,3],[2,3],[4,3,5],[260],[4096],[18446744073709551616]]
def jsonNat (key : String) (value : Nat) : String := "\"" ++ key ++ "\":" ++ toString value
def emitVector (parts : List Nat) (hasSource : Bool) : IO Unit :=
  IO.println ("{" ++ String.intercalate "," [
    "\"part_lengths\":[" ++ String.intercalate "," (parts.map toString) ++ "]",
    "\"has_source\":" ++ toString hasSource,
    jsonNat "part_total" (partTotal parts),jsonNat "path_bound" (pathBound parts),
    jsonNat "capacity" (_manifest_content_capacity parts hasSource),
    jsonNat "source_delta" (_manifest_content_capacity parts true-_manifest_content_capacity parts false),
    "\"arithmetic_only\":" ++ toString (parts.any fun n => decide (n>9223372036854775807))] ++ "}")
#eval vectorParts.forM fun parts => [false,true].forM (emitVector parts)
end FactManifestCapacity

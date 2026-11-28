import Init.Data.List.Lemmas
import Init.Data.Nat.Lemmas
import Init.Omega
/-!
Source: backend/FacilityData/persistence_payload.py, whole file read; SHA256
911d60032fab353f59eb90d7fe95453f97322c4acc27f965b8d32d3d5c4afd5f.
Helpers35-60, CSV62ff, decoded194ff, JSON prepare215ff Unicode width/budget scan.
Immutable Python strings are lists of Unicode codepoints; native domain0..0x10ffff,
including surrogates. Python nonnegative arbitrary integers map to Nat. Positive
text_copies, valid scalar options and nonnegative quota are caller assumptions.
Range geometry models count/find ranges of at most65536 characters, without
requiring source copies. Chunk content must correspond to that disjoint partition;
count/any concatenation and each position's unique range are proved separately.
String storage width is1/2/4; a first width4 permits an early return. JSON's
prefix width checks must equal the old final-max width check after the initial
ASCII lower bound fits. Deferred surrogate rejection follows width budget
rejection, including surrogate-before-later-wide inputs. UTF8/escape arithmetic
is checked separately; helpers do not change shared-identity accounting callers.
This is not a timing/GIL/fairness, CPython allocator/RSS, filesystem, arbitrary
str-subclass, container-alias, queue ownership or lifecycle proof.
-/
namespace BoundedStringScan

def windowSize : Nat := 65536
def windowStart (position : Nat) : Nat := position / windowSize * windowSize
def windowEnd (length position : Nat) : Nat := min length (windowStart position + windowSize)
def countChar (xs : List Nat) (target : Nat) : Nat := xs.countP (· == target)
def findAny (xs : List Nat) (p : Nat → Bool) : Bool := xs.any p
def partitionCount (chunks : List (List Nat)) (target : Nat) : Nat :=
  (chunks.map fun xs => countChar xs target).sum
def partitionAny (chunks : List (List Nat)) (p : Nat → Bool) : Bool :=
  chunks.any fun xs => findAny xs p

theorem range_coverage (length position : Nat) (h : position < length) :
    windowStart position ≤ position ∧ position < windowEnd length position ∧
    windowEnd length position - windowStart position ≤ windowSize := by
  simp only [windowStart, windowEnd, windowSize]
  omega
theorem range_unique (position i j : Nat)
    (hi : i * windowSize ≤ position ∧ position < (i+1)*windowSize)
    (hj : j * windowSize ≤ position ∧ position < (j+1)*windowSize) : i = j := by
  unfold windowSize at *
  omega
theorem count_append (xs ys : List Nat) (target : Nat) :
    countChar (xs ++ ys) target = countChar xs target + countChar ys target := by
  simp [countChar, List.countP_append]
theorem partition_count (chunks : List (List Nat)) (target : Nat) :
    partitionCount chunks target = countChar chunks.flatten target := by
  induction chunks with
  | nil => simp [partitionCount, countChar]
  | cons xs rest ih => simpa [partitionCount, count_append] using ih
theorem partition_any (chunks : List (List Nat)) (p : Nat → Bool) :
    partitionAny chunks p = findAny chunks.flatten p := by
  induction chunks with
  | nil => simp [partitionAny, findAny]
  | cons xs rest ih => simpa [partitionAny, findAny, List.any_append] using congrArg (fun b => (findAny xs p) || b) ih

def codeWidth (code : Nat) : Nat := if code > 65535 then 4 else if code > 255 then 2 else 1
def referenceWidth : List Nat → Nat
  | [] => 1
  | x::xs => max (codeWidth x) (referenceWidth xs)
def maximumCode : List Nat → Nat
  | [] => 0
  | x::xs => max x (maximumCode xs)
def widthGo (width : Nat) : List Nat → Nat
  | [] => width
  | code::xs => if code > 65535 then 4 else widthGo (if code > 255 then 2 else width) xs
def boundedWidth (xs : List Nat) : Nat := widthGo 1 xs

theorem reference_width_bounds (xs : List Nat) : 1 ≤ referenceWidth xs ∧ referenceWidth xs ≤ 4 := by
  induction xs with
  | nil => simp [referenceWidth]
  | cons x xs ih =>
    have hx : 1 ≤ codeWidth x ∧ codeWidth x ≤ 4 := by
      unfold codeWidth
      split
      · omega
      · split <;> omega
    simp only [referenceWidth]
    omega
theorem code_width_monotone (a b : Nat) (h : a ≤ b) : codeWidth a ≤ codeWidth b := by
  by_cases a4 : a > 65535 <;> by_cases b4 : b > 65535 <;>
    by_cases a2 : a > 255 <;> by_cases b2 : b > 255 <;>
    simp only [codeWidth, a4, b4, a2, b2, ite_true, ite_false] <;> omega
theorem code_width_max (a b : Nat) : codeWidth (max a b) = max (codeWidth a) (codeWidth b) := by
  rcases Nat.le_total a b with h | h
  · simp [Nat.max_eq_right h, Nat.max_eq_right (code_width_monotone a b h)]
  · simp [Nat.max_eq_left h, Nat.max_eq_left (code_width_monotone b a h)]
theorem width_from_original_max (xs : List Nat) : referenceWidth xs = codeWidth (maximumCode xs) := by
  induction xs with
  | nil => simp [referenceWidth, maximumCode, codeWidth]
  | cons x xs ih => simp [referenceWidth, maximumCode, code_width_max, ih]
theorem width_go_reference (xs : List Nat) (width : Nat) (h : width=1 ∨ width=2) :
    widthGo width xs = max width (referenceWidth xs) := by
  induction xs generalizing width with
  | nil => simp [widthGo, referenceWidth]; omega
  | cons code xs ih =>
    have bounds := reference_width_bounds xs
    by_cases wide : code > 65535
    · simp [widthGo, referenceWidth, codeWidth, wide]
      omega
    · by_cases mid : code > 255
      · simp only [widthGo, wide, mid, ite_false, ite_true]
        rw [ih 2 (Or.inr rfl)]
        simp only [referenceWidth, codeWidth, wide, mid, ite_false, ite_true]
        omega
      · simp only [widthGo, wide, mid, ite_false]
        rw [ih width h]
        simp only [referenceWidth, codeWidth, wide, mid, ite_false]
        omega
theorem width_early_four (before after : List Nat) (code : Nat) (h : 65535 < code) :
    boundedWidth (before ++ code::after) = 4 := by
  have hr : referenceWidth (before ++ code::after) = 4 := by
    induction before with
    | nil =>
      have hb := reference_width_bounds after
      simp only [List.nil_append, referenceWidth, codeWidth, h, ite_true]
      omega
    | cons x xs ih =>
      have hx : codeWidth x ≤ 4 := by
        unfold codeWidth
        split
        · omega
        · split <;> omega
      simp only [List.cons_append, referenceWidth, ih]
      omega
  unfold boundedWidth
  rw [width_go_reference _ 1 (Or.inl rfl), hr]
  decide

def widthBudget (length copies width : Nat) : Nat := (length+2) * (1 + copies*width)
def prefixReject (length copies quota width : Nat) : List Nat → Bool
  | [] => false
  | code::xs =>
    let next := max width (codeWidth code)
    if next > width then
      if widthBudget length copies next > quota then true
      else prefixReject length copies quota next xs
    else prefixReject length copies quota next xs

theorem width_budget_monotone (length copies a b : Nat) (h : a ≤ b) :
    widthBudget length copies a ≤ widthBudget length copies b := by
  exact Nat.mul_le_mul_left (length+2) (Nat.add_le_add_left (Nat.mul_le_mul_left copies h) 1)
theorem prefix_equals_final_width (xs : List Nat) (length copies quota width : Nat)
    (hw : 1 ≤ width) (hf : widthBudget length copies width ≤ quota) :
    prefixReject length copies quota width xs =
      decide (widthBudget length copies (max width (referenceWidth xs)) > quota) := by
  induction xs generalizing width with
  | nil =>
    have hm : max width 1 = width := Nat.max_eq_left hw
    simp [prefixReject, referenceWidth, hm, Nat.not_lt_of_ge hf]
  | cons code xs ih =>
    let next := max width (codeWidth code)
    have hn : 1 ≤ next := Nat.le_trans hw (Nat.le_max_left _ _)
    have assoc : max width (referenceWidth (code::xs)) = max next (referenceWidth xs) := by
      simp [referenceWidth, next, Nat.max_assoc]
    rw [assoc]
    change (if next > width then
      (if widthBudget length copies next > quota then true else prefixReject length copies quota next xs)
      else prefixReject length copies quota next xs) = _
    by_cases inc : next > width
    · simp only [inc, ite_true]
      by_cases bad : widthBudget length copies next > quota
      · have hb := width_budget_monotone length copies next (max next (referenceWidth xs)) (Nat.le_max_left _ _)
        have hf' : widthBudget length copies (max next (referenceWidth xs)) > quota := by omega
        simp [bad, hf']
      · have fit : widthBudget length copies next ≤ quota := by omega
        simp only [bad, ite_false]
        exact ih next hn fit
    · have same : next = width := by dsimp [next] at *; omega
      simp only [same, Nat.lt_irrefl, ite_false]
      exact ih width hw hf

def isSurrogate (code : Nat) : Bool := decide (55296 ≤ code ∧ code ≤ 57343)
def hasSurrogate (xs : List Nat) : Bool := xs.any isSurrogate
def priorityStatus (budget invalid : Bool) : String := if budget then "BUDGET" else if invalid then "INVALID" else "OK"
def scannedPriority (xs : List Nat) (copies quota : Nat) : String :=
  priorityStatus (prefixReject xs.length copies quota 1 xs) (hasSurrogate xs)
def originalPriority (xs : List Nat) (copies quota : Nat) : String :=
  priorityStatus (decide (widthBudget xs.length copies (referenceWidth xs) > quota)) (hasSurrogate xs)
theorem deferred_invalid_priority (xs : List Nat) (copies quota : Nat)
    (hf : widthBudget xs.length copies 1 ≤ quota) :
    scannedPriority xs copies quota = originalPriority xs copies quota := by
  have hr := prefix_equals_final_width xs xs.length copies quota 1 (by decide) hf
  have hm : max 1 (referenceWidth xs) = referenceWidth xs := Nat.max_eq_right (reference_width_bounds xs).1
  simp only [hm] at hr
  simp [scannedPriority, originalPriority, hr]

def flag (b : Bool) : Nat := if b then 1 else 0
def utf8Bytes (code : Nat) : Nat :=
  1 + flag (decide (code > 127)) + flag (decide (code > 2047)) + flag (decide (code > 65535))
def originalUtf8Bytes (code : Nat) : Nat :=
  if code ≤ 127 then 1 else if code ≤ 2047 then 2 else if code ≤ 65535 then 3 else 4
theorem utf8_equivalent (code : Nat) : utf8Bytes code = originalUtf8Bytes code := by
  have h0 : (code ≤ 127) ↔ ¬(code > 127) := by omega
  have h1 : (code ≤ 2047) ↔ ¬(code > 2047) := by omega
  have h2 : (code ≤ 65535) ↔ ¬(code > 65535) := by omega
  by_cases a : code > 127 <;> by_cases b : code > 2047 <;> by_cases c : code > 65535 <;>
    simp only [utf8Bytes, originalUtf8Bytes, flag, decide_eq_true_eq, h0, h1, h2,
      a, b, c, not_true_eq_false, not_false_eq_true, ite_true, ite_false] <;> omega
def shortControl (code : Nat) : Bool := [8,9,10,12,13].contains code
def controlCount (xs : List Nat) : Nat := xs.countP (fun code => decide (code < 32))
def shortCount (xs : List Nat) : Nat := xs.countP shortControl
def escapeExtra (xs : List Nat) : Nat :=
  2 + countChar xs 34 + countChar xs 92 + 5*controlCount xs - 4*shortCount xs
theorem short_subset_controls (xs : List Nat) : shortCount xs ≤ controlCount xs := by
  induction xs with
  | nil => simp [shortCount, controlCount]
  | cons x xs ih =>
    have hx : flag (shortControl x) ≤ flag (decide (x < 32)) := by
      by_cases hshort : shortControl x
      · have hlt : x < 32 := by
          simp [shortControl] at hshort
          rcases hshort with h | h | h | h | h <;> omega
        simp [flag, hshort, hlt]
      · simp [flag, hshort]
    simpa only [shortCount, controlCount, flag, List.countP_cons] using Nat.add_le_add ih hx
theorem legacy_escape_nonnegative (controls shorts : Nat) (h : shorts ≤ controls) :
    5*controls - 4*shorts = shorts + 5*(controls-shorts) := by omega

def asciiExpansion (code : Nat) : Nat := if code ≥ 127 then (if code > 65535 then 11 else 5) else 0
def dimensions (xs : List Nat) (ascii : Bool) : Nat × Nat × Nat :=
  let size := (if ascii then xs.length + (xs.map asciiExpansion).sum else (xs.map utf8Bytes).sum) + escapeExtra xs
  (size, if ascii then size else xs.length + escapeExtra xs, if ascii then 1 else referenceWidth xs)
def referenceStatus (xs : List Nat) (copies quota : Nat) (ascii : Bool) : String :=
  let (size,chars,width) := dimensions xs ascii
  if widthBudget xs.length copies 1 > quota then "BUDGET"
  else if !ascii && widthBudget xs.length copies width > quota then "BUDGET"
  else if !ascii && hasSurrogate xs then "INVALID"
  else if size + copies*chars*width > quota then "BUDGET" else "OK"
def scannedStatus (xs : List Nat) (copies quota : Nat) (ascii : Bool) : String :=
  let (size,chars,width) := dimensions xs ascii
  if widthBudget xs.length copies 1 > quota then "BUDGET"
  else if !ascii && prefixReject xs.length copies quota 1 xs then "BUDGET"
  else if !ascii && hasSurrogate xs then "INVALID"
  else if size + copies*chars*width > quota then "BUDGET" else "OK"
theorem complete_string_status (xs : List Nat) (copies quota : Nat) (ascii : Bool) :
    scannedStatus xs copies quota ascii = referenceStatus xs copies quota ascii := by
  unfold scannedStatus referenceStatus
  by_cases low : widthBudget xs.length copies 1 > quota
  · simp [low]
  · have fit : widthBudget xs.length copies 1 ≤ quota := by omega
    have hr := prefix_equals_final_width xs xs.length copies quota 1 (by decide) fit
    have hm : max 1 (referenceWidth xs) = referenceWidth xs := Nat.max_eq_right (reference_width_bounds xs).1
    simp only [hm] at hr
    cases ascii <;> simp [low, hr, dimensions]

def classes : List Nat := [0,8,31,34,92,127,128,256,2048,55296,65535,128578]
def shortInputs : List (List Nat) := [[]] ++ classes.map (fun a => [a]) ++
  classes.flatMap (fun a => classes.map (fun b => [a,b])) ++
  classes.flatMap (fun a => classes.flatMap (fun b => classes.map (fun c => [a,b,c])))
def cases : List (List Nat × Nat × Nat × Bool) := shortInputs.flatMap fun xs =>
  [1,2,3].flatMap fun copies => [false,true].flatMap fun ascii =>
    let (size,chars,width) := dimensions xs ascii
    [widthBudget xs.length copies 1 - 1, widthBudget xs.length copies 1,
     widthBudget xs.length copies width - 1, widthBudget xs.length copies width,
     size+copies*chars*width-1, size+copies*chars*width].map fun q => (xs,copies,q,ascii)
def badCases := cases.filter fun (xs,c,q,a) => scannedStatus xs c q a != referenceStatus xs c q a
#eval badCases.length
#guard badCases.isEmpty
#guard cases.length = 67860
#guard shortInputs.any fun xs => xs == [55296,128578]
#guard shortInputs.any fun xs => xs == [128578,55296]
#guard scannedStatus [55296,128578] 1 12 false == "BUDGET"
#guard scannedStatus [55296,128578] 1 20 false == "INVALID"
#guard windowStart 65535 = 0 && windowEnd 65537 65535 = 65536
#guard windowStart 65536 = 65536 && windowEnd 65537 65536 = 65537
#guard windowStart 65537 = 65536 && windowEnd 65538 65537 = 65538
#guard partitionCount [[1,2],[1],[],[3,1]] 1 = 3
#guard partitionAny [[0,8],[34],[],[128578]] (· == 128578)
#guard boundedWidth [255,256,65535] = 2 && boundedWidth [65535,65536,0] = 4
#guard dimensions [0,8,34,92] false = (14,14,1)
#guard dimensions [128578] true = (14,14,1)
#guard dimensions [127] true = (8,8,1) && dimensions [127] false = (3,3,1)
#guard scannedStatus [57344] 1 100 false = "OK"

def vectorInputs : List (List Nat) := [[],[65],[0,8,9,10,12,13,31,34,92],
  [127,128,255,256,2047,2048,65535,65536,1114111],[55296,128578],[128578,55296],[55296],[57343],
  [233,54620,128578],[34,92,34,10]]
def vectors : List (List Nat × Nat × Nat × Bool) := vectorInputs.flatMap fun xs =>
  [1,2].flatMap fun copies => [false,true].flatMap fun ascii =>
    let (size,chars,width) := dimensions xs ascii
    [widthBudget xs.length copies 1-1,widthBudget xs.length copies 1,
     widthBudget xs.length copies width-1,widthBudget xs.length copies width,
     size+copies*chars*width-1,size+copies*chars*width].map fun q => (xs,copies,q,ascii)
def vectorJson (v : List Nat × Nat × Nat × Bool) : String :=
  let (xs,c,q,a) := v
  let status := scannedStatus xs c q a
  let (size,chars,width) := dimensions xs a
  let dims := if status == "OK" then s!"\"size\":{size},\"chars\":{chars},\"width\":{width}"
    else "\"size\":null,\"chars\":null,\"width\":null"
  "{\"codepoints\":" ++ toString xs ++ s!",\"copies\":{c},\"quota\":{q},\"asciiFlag\":{a}," ++ "\"expected\":{" ++
    "\"status\":\"" ++ status ++ "\"," ++ dims ++ "}}"

def segmentInputs : List (List (Nat × Nat)) :=
  [[(65,65535)],[(65,65536)],[(65,65537)],[(65,65535),(34,1),(92,1)],[(65,65535),(256,1),(65,1)]]
def segmentLength (segments : List (Nat × Nat)) : Nat := (segments.map fun (_,n) => n).sum
def segmentWidth (segments : List (Nat × Nat)) : Nat := referenceWidth (segments.map (·.1))
def segmentEscapes (segments : List (Nat × Nat)) : Nat := 2 +
  (segments.map fun (code,n) => n * (escapeExtra [code] - 2)).sum
def segmentDimensions (segments : List (Nat × Nat)) : Nat × Nat × Nat :=
  ((segments.map fun (code,n) => n*utf8Bytes code).sum + segmentEscapes segments,
   segmentLength segments + segmentEscapes segments,segmentWidth segments)
def segmentVectors : List (List (Nat × Nat) × Nat × Nat) := segmentInputs.flatMap fun segments =>
  [1,2].flatMap fun copies =>
    let (size,chars,width) := segmentDimensions segments
    [size+copies*chars*width-1,size+copies*chars*width].map fun quota => (segments,copies,quota)
def segmentJson (v : List (Nat × Nat) × Nat × Nat) : String :=
  let (segments,copies,quota) := v
  let (size,chars,width) := segmentDimensions segments
  let ok := size+copies*chars*width ≤ quota
  let dims := if ok then s!"\"size\":{size},\"chars\":{chars},\"width\":{width}"
    else "\"size\":null,\"chars\":null,\"width\":null"
  let status := if ok then "OK" else "BUDGET"
  let parts := segments.map fun (code,n) => s!"[{code},{n}]"
  "{\"segments\":[" ++ String.intercalate "," parts ++ s!"],\"copies\":{copies},\"quota\":{quota},\"asciiFlag\":false," ++ "\"expected\":{" ++
    "\"status\":\"" ++ status ++ "\"," ++ dims ++ "}}"
#eval IO.println ("{\"string_scan_vectors\":[" ++
  String.intercalate "," (vectors.map vectorJson ++ segmentVectors.map segmentJson) ++ "]}")

end BoundedStringScan

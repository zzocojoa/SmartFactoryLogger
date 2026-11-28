import Model.BoundedStringScan
/-!
Source read in full: backend/FacilityData/persistence_payload.py (pre-change SHA256
39be7ae8c1133f094ffff25478c6f96a4b8fa15eef9b1aa3fb3be033646dd3f4),
Unicode width/UTF8/JSON string branches; planned external prototype-r2.py (SHA256
26cb6d7fb9c618254d7814718faa4e454146f3fa9f4496122cf4d42a44fe9ae0) in phase
7.4-unicode-preflight-cost-r1. Definitions/types frozen before implementation,
2026-11-04T03:39:18Z. Afterwards the entire implemented file was reread, SHA256
0ecfbd2352d5111f76065b68356357696e425b1f8a7d929ed7bb1e10778f0974:
profile45-64, storage width67-79, CSV91-117, decoded221-242,
JSON294-352 (initial319, selective thresholds331-336, width338,
surrogate342, final406). The final source preserves the frozen status/profile
algorithm and adds selective early threshold refusal, checked by the supplemental
threshold_reject_exact theorem. No frozen definition/type was changed/refrozen.
Python nonnegative arbitrary integers
map to Nat, codepoints range from 0 through 1114111 including surrogates.
The seven classes separate unmatched ASCII and DEL from the five regex groups.
The native offset runs, the separate DEL count and the unmatched ASCII positions
must correspond to the homogeneous disjoint source partition assumed by
compressed_partition and offset_count_partition. ASCII/DEL segments are conceptual;
the five native patterns do not return them. Lean proves this partition arithmetic,
not the CPython engine. Range geometry proves every source position has exactly one
bounded chunk. Native range/no-group-copy and differential tests remain required.
Existing escape counting is reused unchanged. Initial ASCII rejection precedes
the max-width lower bound, which precedes deferred surrogate rejection and final
quota. ensure_ascii ignores source width/surrogates, including DEL expansion.
No claim about GIL, timing, RSS/allocator headers, identity, queue or I/O protocols.
-/
namespace UnicodeRunProfile

inductive Kind where
  | ascii | del | latin | low | bmp | surrogate | supplementary
  deriving DecidableEq, BEq, Repr

def kinds : List Kind := [.ascii,.del,.latin,.low,.bmp,.surrogate,.supplementary]
def validCode (code : Nat) : Prop := code ≤ 1114111
def classify (code : Nat) : Kind :=
  if code < 127 then .ascii else if code = 127 then .del
  else if code ≤ 255 then .latin else if code ≤ 2047 then .low
  else if code < 55296 then .bmp else if code ≤ 57343 then .surrogate
  else if code ≤ 65535 then .bmp else .supplementary
def member (kind : Kind) (code : Nat) : Bool := match kind with
  | .ascii => decide (code < 127)
  | .del => decide (code = 127)
  | .latin => decide (128 ≤ code ∧ code ≤ 255)
  | .low => decide (256 ≤ code ∧ code ≤ 2047)
  | .bmp => decide ((2048 ≤ code ∧ code < 55296) ∨ (57344 ≤ code ∧ code ≤ 65535))
  | .surrogate => decide (55296 ≤ code ∧ code ≤ 57343)
  | .supplementary => decide (65536 ≤ code ∧ code ≤ 1114111)
def delta : Kind → Nat
  | .ascii | .del => 0
  | .latin | .low => 1
  | .bmp | .surrogate => 2
  | .supplementary => 3
def kindWidth : Kind → Nat
  | .ascii | .del | .latin => 1
  | .low | .bmp | .surrogate => 2
  | .supplementary => 4
def kindAsciiExtra : Kind → Nat
  | .ascii => 0
  | .supplementary => 11
  | _ => 5
def kindSurrogate (kind : Kind) : Bool := kind == .surrogate

structure Profile where
  bytes : Nat
  width : Nat
  surrogate : Bool
  asciiExtra : Nat
  deriving DecidableEq, BEq, Repr
def empty : Profile := ⟨0,1,false,0⟩
def merge (a b : Profile) : Profile :=
  ⟨a.bytes+b.bytes,max a.width b.width,a.surrogate || b.surrogate,a.asciiExtra+b.asciiExtra⟩
def unit (kind : Kind) : Profile := ⟨1+delta kind,kindWidth kind,kindSurrogate kind,kindAsciiExtra kind⟩
def profile : List Nat → Profile
  | [] => empty
  | x::xs => merge (unit (classify x)) (profile xs)
def reference (xs : List Nat) : Profile :=
  ⟨(xs.map BoundedStringScan.utf8Bytes).sum,BoundedStringScan.referenceWidth xs,
    BoundedStringScan.hasSurrogate xs,(xs.map BoundedStringScan.asciiExpansion).sum⟩
def runProfile (kind : Kind) (n : Nat) : Profile :=
  ⟨n+n*delta kind,if n=0 then 1 else kindWidth kind,
    n != 0 && kindSurrogate kind,n*kindAsciiExtra kind⟩
def runFold : List (Kind × Nat) → Profile
  | [] => empty
  | (kind,n)::runs => merge (runProfile kind n) (runFold runs)
def chunkFold : List (List Nat) → Profile
  | [] => empty
  | xs::chunks => merge (profile xs) (chunkFold chunks)
def homogeneous (kind : Kind) (xs : List Nat) : Prop := ∀ x ∈ xs, classify x = kind
def runsValid (segments : List (Kind × List Nat)) : Prop :=
  ∀ segment ∈ segments, homogeneous segment.1 segment.2
def compressed (segments : List (Kind × List Nat)) : List (Kind × Nat) :=
  segments.map fun (kind,xs) => (kind,xs.length)
def runLength (runs : List (Kind × Nat)) : Nat := (runs.map (·.2)).sum
def runDelta (runs : List (Kind × Nat)) : Nat := (runs.map fun (kind,n) => n*delta kind).sum
def countKind (xs : List Nat) (kind : Kind) : Nat := xs.countP fun code => classify code == kind
def countProfile (xs : List Nat) : Profile :=
  let a := countKind xs .latin
  let b := countKind xs .low
  let c := countKind xs .bmp
  let d := countKind xs .surrogate
  let e := countKind xs .supplementary
  ⟨xs.length+a+b+2*(c+d)+3*e,if e>0 then 4 else if b+c+d>0 then 2 else 1,
    d != 0,5*(countKind xs .del+a+b+c+d)+11*e⟩

def windowSize : Nat := 65536
def windowStart (position : Nat) : Nat := position / windowSize * windowSize
def windowEnd (length position : Nat) : Nat := min length (windowStart position + windowSize)

@[simp] theorem kind_beq (a b : Kind) : (a == b) = decide (a=b) := by
  cases a <;> cases b <;> rfl
@[simp] theorem nat_nonzero (n : Nat) : (n != 0) = decide (n≠0) := by
  cases n <;> rfl

theorem category_exact (code : Nat) (h : validCode code) (kind : Kind) :
    member kind code = decide (classify code = kind) := by
  unfold validCode at h
  by_cases a : code < 127 <;> by_cases b : code = 127 <;>
    by_cases c : code ≤ 255 <;> by_cases d : code ≤ 2047 <;>
    by_cases e : code < 55296 <;> by_cases f : code ≤ 57343 <;>
    by_cases g : code ≤ 65535
  all_goals try omega
  all_goals cases kind <;> simp [member, classify, a,b,c,d,e,f,g] <;> omega
theorem category_coverage (code : Nat) (h : validCode code) :
    (kinds.filter fun kind => member kind code).length = 1 := by
  simp only [category_exact code h]
  cases classify code <;> decide
theorem category_weights (code : Nat) (h : validCode code) :
    unit (classify code) = reference [code] := by
  unfold validCode at h
  by_cases a : code < 127 <;> by_cases b : code = 127 <;>
    by_cases c : code ≤ 255 <;> by_cases d : code ≤ 2047 <;>
    by_cases e : code < 55296 <;> by_cases f : code ≤ 57343 <;>
    by_cases g : code ≤ 65535
  all_goals try omega
  all_goals simp [unit, classify, a,b,c,d,e,f,g, delta, kindWidth, kindSurrogate, kindAsciiExtra, reference,
      BoundedStringScan.utf8Bytes, BoundedStringScan.flag, BoundedStringScan.referenceWidth,
      BoundedStringScan.codeWidth, BoundedStringScan.hasSurrogate, BoundedStringScan.isSurrogate,
      BoundedStringScan.asciiExpansion]
  all_goals (repeat' first | split | constructor)
  all_goals simp_all
  all_goals omega
theorem merge_associative (a b c : Profile) : merge (merge a b) c = merge a (merge b c) := by
  simp [merge, Nat.add_assoc, Nat.max_assoc, Bool.or_assoc]
theorem profile_widths (xs : List Nat) :
    (profile xs).width = 1 ∨ (profile xs).width = 2 ∨ (profile xs).width = 4 := by
  induction xs with
  | nil => simp [profile,empty]
  | cons x xs ih =>
    rcases ih with ih | ih | ih <;> cases hk : classify x <;>
      simp [profile,merge,unit,kindWidth,ih,hk]
theorem profile_reference (xs : List Nat) (h : ∀ code ∈ xs, validCode code) :
    profile xs = reference xs := by
  induction xs with
  | nil => simp [profile,empty,reference,BoundedStringScan.referenceWidth,BoundedStringScan.hasSurrogate]
  | cons x xs ih =>
    have hx := category_weights x (h x (by simp))
    have ht := ih (fun code hc => h code (by simp [hc]))
    have hb := BoundedStringScan.reference_width_bounds xs
    simp only [profile,hx,ht]
    simp [reference,merge,BoundedStringScan.referenceWidth,BoundedStringScan.hasSurrogate]
    omega
theorem profile_append (xs ys : List Nat) :
    profile (xs++ys) = merge (profile xs) (profile ys) := by
  induction xs with
  | nil =>
    rcases profile_widths ys with h | h | h <;> cases hp : profile ys <;>
      simp_all [profile,empty,merge]
  | cons x xs ih => simp [profile,ih,merge_associative]
theorem chunk_partition (chunks : List (List Nat)) :
    chunkFold chunks = profile chunks.flatten := by
  induction chunks with
  | nil => rfl
  | cons xs chunks ih => simp [chunkFold,ih,profile_append]
theorem run_homogeneous (kind : Kind) (xs : List Nat) (h : homogeneous kind xs) :
    profile xs = runProfile kind xs.length := by
  induction xs with
  | nil => simp [profile,empty,runProfile]
  | cons x xs ih =>
    have hx := h x (by simp)
    have ht := ih (fun code hc => h code (by simp [hc]))
    simp only [profile,hx,ht,List.length_cons]
    by_cases hz : xs.length=0 <;> cases kind <;>
      simp [runProfile,unit,delta,kindWidth,kindSurrogate,kindAsciiExtra,merge,hz,Nat.add_mul] <;> omega
theorem compressed_partition (segments : List (Kind × List Nat)) (h : runsValid segments) :
    runFold (compressed segments) = profile ((segments.map (·.2)).flatten) := by
  induction segments with
  | nil => rfl
  | cons segment segments ih =>
    rcases segment with ⟨kind,xs⟩
    have hx := h (kind,xs) (by simp)
    have ht := ih (fun segment hs => h segment (by simp [hs]))
    simpa [compressed,runFold,profile_append,←run_homogeneous kind xs hx] using
      congrArg (merge (runProfile kind xs.length)) ht
theorem run_split (kind : Kind) (a b : Nat) :
    runProfile kind (a+b) = merge (runProfile kind a) (runProfile kind b) := by
  by_cases ha : a=0 <;> by_cases hb : b=0 <;> cases kind <;>
    simp [runProfile,merge,delta,kindWidth,kindSurrogate,kindAsciiExtra,ha,hb,Nat.add_mul,Nat.add_eq_zero_iff] <;> omega
theorem run_bytes_baseline (runs : List (Kind × Nat)) :
    (runFold runs).bytes = runLength runs + runDelta runs := by
  induction runs with
  | nil => rfl
  | cons run runs ih =>
    rcases run with ⟨kind,n⟩
    simp only [runFold,merge,runProfile]
    simp only [runLength,runDelta,List.map_cons,List.sum_cons] at *
    omega
theorem counted_profile_exact (xs : List Nat) : countProfile xs = profile xs := by
  induction xs with
  | nil => rfl
  | cons code xs ih =>
    rw [profile,←ih]
    by_cases he : countKind xs .supplementary>0 <;>
      by_cases hm : countKind xs .low+countKind xs .bmp+countKind xs .surrogate>0 <;>
      cases hk : classify code <;>
      simp [countProfile,countKind,hk,unit,delta,kindWidth,kindSurrogate,kindAsciiExtra,
        merge,Nat.mul_add]
    all_goals (unfold countKind at he hm)
    all_goals (repeat' first | split | constructor)
    all_goals simp_all
    all_goals omega

theorem countKind_append (xs ys : List Nat) (kind : Kind) :
    countKind (xs++ys) kind = countKind xs kind + countKind ys kind := by
  simp [countKind,List.countP_append]
theorem countKind_homogeneous (kind wanted : Kind) (xs : List Nat) (h : homogeneous kind xs) :
    countKind xs wanted = if kind=wanted then xs.length else 0 := by
  induction xs with
  | nil => simp [countKind]
  | cons x xs ih =>
    have hx := h x (by simp)
    have ht := ih (fun code hc => h code (by simp [hc]))
    by_cases hk : kind=wanted <;> simp_all [countKind]
theorem offset_count_partition (segments : List (Kind × List Nat)) (h : runsValid segments) (wanted : Kind) :
    (segments.map fun (kind,xs) => if kind=wanted then xs.length else 0).sum =
      countKind ((segments.map (·.2)).flatten) wanted := by
  induction segments with
  | nil => rfl
  | cons segment segments ih =>
    rcases segment with ⟨kind,xs⟩
    have hx := h (kind,xs) (by simp)
    have ht := ih (fun segment hs => h segment (by simp [hs]))
    simpa [countKind_append,countKind_homogeneous kind wanted xs hx] using
      congrArg (fun n => (if kind=wanted then xs.length else 0)+n) ht
theorem partition_length (segments : List (Kind × List Nat)) :
    (segments.map fun (_,xs) => xs.length).sum = ((segments.map (·.2)).flatten).length := by
  induction segments with
  | nil => rfl
  | cons segment segments ih => simpa using congrArg (fun n => segment.2.length+n) ih
theorem run_offset_bounds (chunkStart chunkEnd runStart runEnd : Nat)
    (h : chunkStart ≤ runStart ∧ runStart < runEnd ∧ runEnd ≤ chunkEnd ∧
      chunkEnd-chunkStart ≤ windowSize) :
    0 < runEnd-runStart ∧ runEnd-runStart ≤ windowSize ∧ runStart+(runEnd-runStart)=runEnd := by
  omega
theorem range_coverage (length position : Nat) (h : position < length) :
    windowStart position ≤ position ∧ position < windowEnd length position ∧
    windowEnd length position - windowStart position ≤ windowSize := by
  simp only [windowStart,windowEnd,windowSize]
  omega
theorem range_unique (position i j : Nat)
    (hi : i*windowSize ≤ position ∧ position < (i+1)*windowSize)
    (hj : j*windowSize ≤ position ∧ position < (j+1)*windowSize) : i=j := by
  unfold windowSize at *
  omega

/- The preliminary storage-width search can reject a width lower bound before
the full run profile. Each search must use the same bounded source partition. -/
def presenceWidth (xs : List Nat) : Nat :=
  if xs.any (fun code => decide (code>65535)) then 4
  else if xs.any (fun code => decide (code>255)) then 2 else 1
def chunkPresenceWidth (chunks : List (List Nat)) : Nat :=
  if BoundedStringScan.partitionAny chunks (fun code => decide (code>65535)) then 4
  else if BoundedStringScan.partitionAny chunks (fun code => decide (code>255)) then 2 else 1
theorem presence_width_reference (xs : List Nat) : presenceWidth xs = BoundedStringScan.referenceWidth xs := by
  induction xs with
  | nil => simp [presenceWidth,BoundedStringScan.referenceWidth]
  | cons x xs ih =>
    simp only [BoundedStringScan.referenceWidth]
    rw [←ih]
    by_cases hx4 : x>65535 <;> by_cases hx2 : x>255 <;>
      by_cases ht4 : xs.any (fun code => decide (code>65535)) <;>
      by_cases ht2 : xs.any (fun code => decide (code>255)) <;>
      simp [presenceWidth,BoundedStringScan.codeWidth,hx4,hx2,ht4,ht2] <;> omega
theorem chunk_presence_exact (chunks : List (List Nat)) :
    chunkPresenceWidth chunks = presenceWidth chunks.flatten := by
  simp [chunkPresenceWidth,presenceWidth,BoundedStringScan.partition_any,BoundedStringScan.findAny]
theorem presence_width_profile (xs : List Nat) (h : ∀ code ∈ xs, validCode code) :
    presenceWidth xs = (countProfile xs).width := by
  rw [counted_profile_exact,profile_reference xs h]
  exact presence_width_reference xs

/- Selectively search a threshold only when its lower bound fails. Positive
inputs need no redundant preliminary width scan. This changes cost, not status. -/
def thresholdReject (xs : List Nat) (length copies quota : Nat) : Bool :=
  (decide (BoundedStringScan.widthBudget length copies 2 > quota) && xs.any (fun code => decide (code>255))) ||
  (decide (BoundedStringScan.widthBudget length copies 4 > quota) && xs.any (fun code => decide (code>65535)))
theorem threshold_reject_exact (xs : List Nat) (length copies quota : Nat)
    (hf : BoundedStringScan.widthBudget length copies 1 ≤ quota) :
    thresholdReject xs length copies quota =
      decide (BoundedStringScan.widthBudget length copies (presenceWidth xs) > quota) := by
  have h24 := BoundedStringScan.width_budget_monotone length copies 2 4 (by decide)
  cases h4 : xs.any (fun code => decide (code>65535)) <;>
    cases h2 : xs.any (fun code => decide (code>255)) <;>
    by_cases b2 : BoundedStringScan.widthBudget length copies 2 > quota <;>
    by_cases b4 : BoundedStringScan.widthBudget length copies 4 > quota <;>
    simp [thresholdReject,presenceWidth,h4,h2,b2,b4] <;> omega

def dimensions (xs : List Nat) (asciiFlag : Bool) : Nat × Nat × Nat :=
  let p := countProfile xs
  let size := (if asciiFlag then xs.length+p.asciiExtra else p.bytes) + BoundedStringScan.escapeExtra xs
  (size,if asciiFlag then size else xs.length+BoundedStringScan.escapeExtra xs,if asciiFlag then 1 else p.width)
def candidateStatus (xs : List Nat) (copies quota : Nat) (asciiFlag : Bool) : String :=
  let (size,chars,width) := dimensions xs asciiFlag
  if BoundedStringScan.widthBudget xs.length copies 1 > quota then "BUDGET"
  else if !asciiFlag && BoundedStringScan.widthBudget xs.length copies width > quota then "BUDGET"
  else if !asciiFlag && (countProfile xs).surrogate then "INVALID"
  else if size+copies*chars*width > quota then "BUDGET" else "OK"
theorem dimensions_reference (xs : List Nat) (h : ∀ code ∈ xs, validCode code) (a : Bool) :
    dimensions xs a = BoundedStringScan.dimensions xs a := by
  simp only [dimensions,counted_profile_exact,profile_reference xs h]
  rfl
theorem original_precedence (xs : List Nat) (h : ∀ code ∈ xs, validCode code)
    (copies quota : Nat) (a : Bool) :
    candidateStatus xs copies quota a = BoundedStringScan.scannedStatus xs copies quota a := by
  rw [BoundedStringScan.complete_string_status]
  simp only [candidateStatus,dimensions_reference xs h,counted_profile_exact,profile_reference xs h]
  rfl
theorem ascii_width_one (xs : List Nat) : (dimensions xs true).2.2 = 1 := by
  simp [dimensions]

def codes : List Nat := [0,8,31,34,92,126,127,128,255,256,2047,2048,55295,55296,57343,57344,65535,65536,1114111]
def inputs : List (List Nat) := [[]] ++ codes.map (fun a => [a]) ++
  codes.flatMap (fun a => codes.map (fun b => [a,b])) ++ [[127,128,256,2048,55296,65536],[55296,65,65536]]
def badProfiles := inputs.filter fun xs => profile xs != reference xs || countProfile xs != reference xs
def statusCases : List (List Nat × Nat × Nat × Bool) := inputs.flatMap fun xs =>
  [1,2].flatMap fun copies => [false,true].flatMap fun a =>
    let (size,chars,width) := dimensions xs a
    [BoundedStringScan.widthBudget xs.length copies 1-1,BoundedStringScan.widthBudget xs.length copies 1,
      BoundedStringScan.widthBudget xs.length copies width-1,BoundedStringScan.widthBudget xs.length copies width,
      size+copies*chars*width-1,size+copies*chars*width].map fun q => (xs,copies,q,a)
def badStatuses := statusCases.filter fun (xs,c,q,a) => candidateStatus xs c q a != BoundedStringScan.scannedStatus xs c q a
def badRuns := kinds.flatMap fun kind => (List.range 8).flatMap fun a => (List.range 8).filterMap fun b =>
  if runProfile kind (a+b) == merge (runProfile kind a) (runProfile kind b) then none else some (kind,a,b)
#eval (badProfiles.length,badStatuses.length,badRuns.length)
#guard badProfiles.isEmpty && badStatuses.isEmpty && badRuns.isEmpty
#guard inputs.all fun xs => presenceWidth xs == (countProfile xs).width
#guard statusCases.all fun (xs,c,q,_) =>
  if BoundedStringScan.widthBudget xs.length c 1 ≤ q then
    thresholdReject xs xs.length c q == decide (BoundedStringScan.widthBudget xs.length c (presenceWidth xs)>q)
  else true
#guard inputs.length = 383 && statusCases.length = 9192
#guard codes.all fun c => (kinds.filter fun k => member k c).length == 1
#guard inputs.any (· == [55296,65,65536]) && inputs.any (· == [127,128,256,2048,55296,65536])
#guard candidateStatus [55296,65,65536] 1 25 false == "INVALID"
#guard candidateStatus [55296,65,65536] 1 15 false == "BUDGET"
#guard candidateStatus [55296] 1 16 true == "OK" && (dimensions [55296] true).2.2 == 1
#guard candidateStatus [65] 1 6 false == "OK" && candidateStatus [65] 1 5 false == "BUDGET"
#guard profile [127] == ⟨1,1,false,5⟩ && profile [126] == ⟨1,1,false,0⟩
#guard windowStart 65535 = 0 && windowEnd 65537 65535 = 65536
#guard windowStart 65536 = 65536 && windowEnd 65537 65536 = 65537
#guard windowStart 65537 = 65536 && windowEnd 65538 65537 = 65538
#guard chunkFold [[127,128],[256],[],[55296,65536]] == profile [127,128,256,55296,65536]
#guard runProfile .supplementary (2^128+1) == ⟨4*(2^128+1),4,false,11*(2^128+1)⟩

def vectorJson (v : List Nat × Nat × Nat × Bool) : String :=
  let (xs,c,q,a) := v
  let p := profile xs
  let (size,chars,width) := dimensions xs a
  "{\"codepoints\":" ++ toString xs ++ s!",\"copies\":{c},\"quota\":{q},\"asciiFlag\":{a},\"profile\":[{p.bytes},{p.width},{p.surrogate},{p.asciiExtra}],\"dimensions\":[{size},{chars},{width}],\"status\":\"{candidateStatus xs c q a}\"" ++ "}"
def vectorInputs : List (List Nat) := [[],[65],[127],[128,255,256,2047,2048,55295,57344,65535,65536,1114111],
  [55296,65,65536],[65536,55296],[57343],[0,8,31,34,92],[127,128,256,2048,55296,65536]]
def vectors := vectorInputs.flatMap fun xs => [1,2].flatMap fun c => [false,true].flatMap fun a =>
  let (size,chars,width) := dimensions xs a
  [BoundedStringScan.widthBudget xs.length c 1-1,BoundedStringScan.widthBudget xs.length c 1,
    BoundedStringScan.widthBudget xs.length c width-1,BoundedStringScan.widthBudget xs.length c width,
    size+c*chars*width-1,size+c*chars*width].map fun q => (xs,c,q,a)
def recipeJson (kind : Kind) (code n : Nat) : String :=
  let p := runProfile kind n
  "{\"codepoint\":" ++ s!"{code},\"count\":{n},\"profile\":[{p.bytes},{p.width},{p.surrogate},{p.asciiExtra}]" ++ "}"
def recipes : List String := [65535,65536,65537].flatMap fun n =>
  [(Kind.ascii,65),(.del,127),(.latin,128),(.low,256),(.bmp,2048),(.surrogate,55296),(.supplementary,65536)].map
    fun (kind,code) => recipeJson kind code n
#eval IO.println ("{\"unicode_run_profile_vectors\":[" ++ String.intercalate "," (vectors.map vectorJson) ++
  "],\"unicode_run_profile_recipes\":[" ++ String.intercalate "," recipes ++
  "],\"unicode_run_profile_nat_only\":[" ++ recipeJson .supplementary 65536 (2^128+1) ++ "]}")

end UnicodeRunProfile

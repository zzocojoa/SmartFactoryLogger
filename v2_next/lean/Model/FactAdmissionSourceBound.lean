import Init.Data.Nat.Lemmas
import Init.Omega
/-!
Source mapping (whole files read): persistence_payload.py215-264 detach_json_source,
267-380 prepare_json_payload; spot_observation_queue.py404-451 register,
453-538 release/publication, 1160-1226 eventual event count release.
Candidate SHA256: payload39be7ae8c1133f094ffff25478c6f96a4b8fa15eef9b1aa3fb3be033646dd3f4;
queue3b8940a81854eaf15a5c8c80b6990d025601de21f3cf178724edac7749c058b3.

Grammar: builtin immutable str codepoints represented by RLE (point,count),
scalar by its Python json.dumps(allow_nan=False) ASCII token; arrays use nil/cons,
objects use empty/field. A cons tail must be nil/cons, a field tail empty/field;
only finite acyclic builtin JSON-compatible containers map to this grammar.
Tuple maps to array. Ordered object fields have distinct Python keys. Key.scalar
is converted to its scalar token before JSON string quoting, exactly as source.
The scalar-formatting premise is that supplied tokens equal Python's scalar
formatter and contain ASCII without control/quote/backslash; this is checked on
native vectors, not a verified Python parser/float formatter. Scalar inputs must
be None, bool, int or finite float. String codepoints are in 0..0x10ffff;
surrogates may be detached, but cannot pass ensure_ascii=False UTF-8 preflight.
Native vectors explicitly cover that invalid case; arithmetic lower bounds do
not rely on invalid text being encodable. UTF-8/escape and PEP393 rules below are
the specified encoding contracts, not a proof of CPython internals.

minimum uses default spaced JSON, without inspecting string contents; actual
JSON chars add escape costs. Every former bytes+text workspace, and the current
max(two text copies,bytes+text) workspace, is >=2*minimum. Thus strict > rejection
cannot exclude a singleton that fitted its old quota, including exact equality.
Nat models nonnegative arbitrary-size Python ints. Negative limits reject before
these branches. String content counts repeated occurrences, so sharing can only
reduce live unique content; headers/containers, reference counts, exceptions,
allocator/RSS, scheduling/GIL/timing, locking and lifecycle are excluded.
source-content bytes <=4*minimum is not a 16MiB RSS promise.

Ledger arithmetic abstracts the shared lock-protected guards after all external
refusal/queue/worker guards permit registration. Pending includes preparation and
published work. Release requires a real owned lease (preparing>0,n<=characters);
TLA sibling handles identity/owner/FIFO/lifecycle and exactly-once ownership.
The source-character ledger is independently capped at the existing numerical
16MiB limit, not a second serialized allowance. Refusal retains the old state.

Budget: named Lean checks60s, mutations120s. Exhaustive source alphabet includes
Unicode width/escape boundaries; ledger checks enumerate counters through5,
characters and lease through14 with cap3/limit12, plus directed production
cap256/16MiB boundaries. Proofs quantify every Nat size beyond those finite checks.
-/
namespace FactAdmissionSourceBound

abbrev Runs := List (Nat × Nat)

def runCharacters (runs : Runs) : Nat := runs.foldr (fun r n => r.2 + n) 0
def escapeExtra (point : Nat) : Nat :=
  if point = 34 ∨ point = 92 then 1
  else if point = 8 ∨ point = 9 ∨ point = 10 ∨ point = 12 ∨ point = 13 then 1
  else if point < 32 then 5 else 0
def utf8Width (point : Nat) : Nat :=
  1 + (if point > 127 then 1 else 0) + (if point > 2047 then 1 else 0) +
    (if point > 65535 then 1 else 0)
def textWidth (point : Nat) : Nat :=
  if point > 65535 then 4 else if point > 255 then 2 else 1
def runEscapes (runs : Runs) : Nat := runs.foldr (fun r n => r.2 * escapeExtra r.1 + n) 0
def runUtf8 (runs : Runs) : Nat := runs.foldr (fun r n => r.2 * utf8Width r.1 + n) 0
def runWidth (runs : Runs) : Nat :=
  runs.foldr (fun r w => if r.2 = 0 then w else max (textWidth r.1) w) 1
def validUtf8 (runs : Runs) : Bool := runs.all fun r =>
  r.2 == 0 || (r.1 ≤ 1114111 && !(55296 ≤ r.1 && r.1 ≤ 57343))

inductive Key where
  | text (runs : Runs)
  | scalar (token : String)
deriving Repr, DecidableEq

def Key.characters : Key → Nat
  | .text r => runCharacters r
  | .scalar token => token.length
def Key.jsonCharacters : Key → Nat
  | .text r => runCharacters r + 2 + runEscapes r
  | .scalar token => token.length + 2
def Key.jsonBytes : Key → Nat
  | .text r => runUtf8 r + 2 + runEscapes r
  | .scalar token => token.length + 2
def Key.width : Key → Nat
  | .text r => runWidth r
  | .scalar _ => 1
def Key.contentBytes : Key → Nat
  | .text r => runCharacters r * runWidth r
  | .scalar _ => 0
def Key.valid : Key → Bool
  | .text r => validUtf8 r
  | .scalar _ => true

inductive Source where
  | text (runs : Runs)
  | scalar (token : String)
  | nil
  | cons (head tail : Source)
  | empty
  | field (key : Key) (value rest : Source)
deriving Repr, DecidableEq

def arraySeparator : Source → Nat | .nil => 0 | _ => 2
def objectSeparator : Source → Nat | .empty => 0 | _ => 2

/-- detach_json_source: strings len+2; containers start2; commas2/colon2. -/
def detach_json_source : Source → Nat
  | .text r => runCharacters r + 2
  | .scalar token => token.length
  | .nil | .empty => 2
  | .cons h t => detach_json_source h + detach_json_source t + arraySeparator t
  | .field k v t => k.characters + 4 + detach_json_source v + detach_json_source t + objectSeparator t

def jsonCharacters : Source → Nat
  | .text r => runCharacters r + 2 + runEscapes r
  | .scalar token => token.length
  | .nil | .empty => 2
  | .cons h t => jsonCharacters h + jsonCharacters t + arraySeparator t
  | .field k v t => k.jsonCharacters + 2 + jsonCharacters v + jsonCharacters t + objectSeparator t
def jsonBytes : Source → Nat
  | .text r => runUtf8 r + 2 + runEscapes r
  | .scalar token => token.length
  | .nil | .empty => 2
  | .cons h t => jsonBytes h + jsonBytes t + arraySeparator t
  | .field k v t => k.jsonBytes + 2 + jsonBytes v + jsonBytes t + objectSeparator t
def jsonWidth : Source → Nat
  | .text r => runWidth r
  | .scalar _ | .nil | .empty => 1
  | .cons h t => max (jsonWidth h) (jsonWidth t)
  | .field k v t => max k.width (max (jsonWidth v) (jsonWidth t))
def contentBytes : Source → Nat
  | .text r => runCharacters r * runWidth r
  | .scalar _ | .nil | .empty => 0
  | .cons h t => contentBytes h + contentBytes t
  | .field k v t => k.contentBytes + contentBytes v + contentBytes t
def sourceValidUtf8 : Source → Bool
  | .text r => validUtf8 r
  | .scalar _ | .nil | .empty => true
  | .cons h t => sourceValidUtf8 h && sourceValidUtf8 t
  | .field k v t => k.valid && sourceValidUtf8 v && sourceValidUtf8 t

/-- Strict rejection at persistence_payload.py248/256/262, equality admits. -/
def sourceRejected (minimum limit : Nat) : Bool := decide (2 * minimum > limit)
def originalWorkspace (v : Source) : Nat := jsonBytes v + jsonCharacters v * jsonWidth v
def currentWorkspace (v : Source) : Nat :=
  max (2 * (jsonCharacters v * jsonWidth v)) (originalWorkspace v)

structure State where
  pending : Nat
  preparing : Nat
  characters : Nat
deriving Repr, DecidableEq

def Invariant (capacity limit : Nat) (s : State) : Prop :=
  s.preparing ≤ s.pending ∧ s.pending ≤ capacity ∧ s.characters ≤ limit
instance (capacity limit : Nat) (s : State) : Decidable (Invariant capacity limit s) := by
  unfold Invariant; infer_instance

/-- spot_observation_queue.py420-434; no older lease is removed to admit new. -/
def register (capacity limit : Nat) (s : State) (n : Nat) : Option State :=
  if s.pending ≥ capacity ∨ s.characters + n > limit then none
  else some ⟨s.pending + 1, s.preparing + 1, s.characters + n⟩
def attempt (capacity limit : Nat) (s : State) (n : Nat) : Bool × State :=
  match register capacity limit s n with
  | none => (false,s)
  | some t => (true,t)
/-- Publication releases only source/preparing lease; pending transfers to event. -/
def releasePreparation (s : State) (n : Nat) : State :=
  ⟨s.pending, s.preparing - 1, s.characters - n⟩
/-- Failure additionally returns the pending item lease in finally496. -/
def releaseRejected (s : State) (n : Nat) : State :=
  { releasePreparation s n with pending := s.pending - 1 }

def unicodeAlphabet : List Nat :=
  [0,8,9,10,12,13,31,32,34,92,127,128,255,256,2047,2048,55295,57344,65535,65536,1114111]
def boundedSources : List Source :=
  let leaves := unicodeAlphabet.flatMap fun p => (List.range 4).map fun n => Source.text [(p,n)]
  let scalars := ["null","true","false","0","-7","1.25","1e+100"].map Source.scalar
  let small := leaves ++ scalars ++ [.nil,.empty]
  small ++ small.map (fun x => .cons x (.cons (.scalar "0") .nil)) ++
    small.map (fun x => .field (.text [(34,1),(256,1)]) x
      (.field (.scalar "null") (.cons x .nil) .empty))
def sourceGood (v : Source) : Bool := decide (
  detach_json_source v ≤ jsonCharacters v ∧ jsonCharacters v ≤ jsonBytes v ∧
  1 ≤ jsonWidth v ∧ jsonWidth v ≤ 4 ∧
  2 * detach_json_source v ≤ originalWorkspace v ∧
  contentBytes v ≤ 4 * detach_json_source v) &&
  !sourceRejected (detach_json_source v) (2 * detach_json_source v) &&
  sourceRejected (detach_json_source v) (2 * detach_json_source v - 1)
def badSources := boundedSources.filter fun v => !sourceGood v

def boundedLedger : List (State × Nat) :=
  (List.range 6).flatMap fun pending => (List.range 6).flatMap fun preparing =>
    (List.range 15).flatMap fun chars => (List.range 15).map fun n => (⟨pending,preparing,chars⟩,n)
def ledgerGood (s : State) (n : Nat) : Bool :=
  if Invariant 3 12 s then
    (match register 3 12 s n with
     | none => decide (attempt 3 12 s n = (false,s))
     | some t => decide (Invariant 3 12 t ∧ t.pending = s.pending + 1 ∧
         t.preparing = s.preparing + 1 ∧ t.characters = s.characters + n)) &&
    (if 0 < s.preparing ∧ n ≤ s.characters then
      decide (Invariant 3 12 (releasePreparation s n) ∧ Invariant 3 12 (releaseRejected s n)) else true)
  else true
def badLedger := boundedLedger.filter fun (s,n) => !ledgerGood s n
def fullTrace : Option State := do
  let a ← register 3 12 ⟨0,0,0⟩ 4
  let b ← register 3 12 a 4
  register 3 12 b 4

#eval badSources
#eval badLedger
#guard badSources.isEmpty
#guard badLedger.isEmpty
#guard boundedSources.length = 279
#guard boundedLedger.length = 8100
#guard fullTrace = some ⟨3,3,12⟩
#guard attempt 3 12 ⟨3,3,12⟩ 1 = (false,⟨3,3,12⟩)
#guard releaseRejected ⟨3,3,12⟩ 4 = ⟨2,2,8⟩
#guard register 256 16777216 ⟨255,255,16777214⟩ 2 = some ⟨256,256,16777216⟩
#guard register 256 16777216 ⟨255,255,16777214⟩ 3 = none
#guard register 256 16777216 ⟨256,128,0⟩ 0 = none

theorem run_utf8_lower (r : Runs) : runCharacters r ≤ runUtf8 r := by
  induction r with
  | nil => simp [runCharacters, runUtf8]
  | cons head tail ih =>
    rcases head with ⟨point,count⟩
    have hw : 1 ≤ utf8Width point := by unfold utf8Width; omega
    have hm := Nat.mul_le_mul_left count hw
    simp only [Nat.mul_one] at hm
    change count + runCharacters tail ≤ count * utf8Width point + runUtf8 tail
    omega
theorem run_width_bounds (r : Runs) : 1 ≤ runWidth r ∧ runWidth r ≤ 4 := by
  induction r with
  | nil => simp [runWidth]
  | cons head tail ih =>
    rcases head with ⟨point,count⟩
    have hw : 1 ≤ textWidth point ∧ textWidth point ≤ 4 := by
      unfold textWidth
      split
      · omega
      · split <;> omega
    change 1 ≤ (if count = 0 then runWidth tail else max (textWidth point) (runWidth tail)) ∧
      (if count = 0 then runWidth tail else max (textWidth point) (runWidth tail)) ≤ 4
    split <;> omega
theorem key_character_lower (k : Key) : k.characters + 2 ≤ k.jsonCharacters := by
  cases k <;> simp [Key.characters, Key.jsonCharacters]
theorem key_byte_lower (k : Key) : k.jsonCharacters ≤ k.jsonBytes := by
  cases k with
  | text r => have h := run_utf8_lower r; simp only [Key.jsonCharacters, Key.jsonBytes]; omega
  | scalar token => exact Nat.le_refl _
theorem minimum_character_lower (v : Source) : detach_json_source v ≤ jsonCharacters v := by
  induction v with
  | text r => simp only [detach_json_source, jsonCharacters]; omega
  | scalar token => exact Nat.le_refl _
  | nil => exact Nat.le_refl _
  | empty => exact Nat.le_refl _
  | cons h t ih it => simp only [detach_json_source, jsonCharacters]; omega
  | field k v t ih it =>
    have hk := key_character_lower k
    simp only [detach_json_source, jsonCharacters]
    omega
theorem character_byte_lower (v : Source) : jsonCharacters v ≤ jsonBytes v := by
  induction v with
  | text r => have h := run_utf8_lower r; simp only [jsonCharacters, jsonBytes]; omega
  | scalar token => exact Nat.le_refl _
  | nil => exact Nat.le_refl _
  | empty => exact Nat.le_refl _
  | cons h t ih it => simp only [jsonCharacters, jsonBytes]; omega
  | field k v t ih it =>
    have hk := key_byte_lower k
    simp only [jsonCharacters, jsonBytes]
    omega
theorem width_bounds (v : Source) : 1 ≤ jsonWidth v ∧ jsonWidth v ≤ 4 := by
  induction v with
  | text r => exact run_width_bounds r
  | scalar token => simp [jsonWidth]
  | nil => simp [jsonWidth]
  | empty => simp [jsonWidth]
  | cons h t ih it => simp only [jsonWidth]; omega
  | field k v t ih it =>
    have hk : 1 ≤ k.width ∧ k.width ≤ 4 := by
      cases k with
      | text r => exact run_width_bounds r
      | scalar token => simp [Key.width]
    simp only [jsonWidth]
    omega
theorem key_content_bound (k : Key) : k.contentBytes ≤ 4 * k.characters := by
  cases k with
  | text r =>
    have hm := Nat.mul_le_mul_left (runCharacters r) (run_width_bounds r).2
    simpa [Key.contentBytes, Key.characters, Nat.mul_comm] using hm
  | scalar token => simp [Key.contentBytes]
theorem source_content_bound (v : Source) : contentBytes v ≤ 4 * detach_json_source v := by
  induction v with
  | text r =>
    have hm := Nat.mul_le_mul_left (runCharacters r) (run_width_bounds r).2
    simp only [contentBytes, detach_json_source]
    omega
  | scalar token => simp [contentBytes]
  | nil => simp [contentBytes]
  | empty => simp [contentBytes]
  | cons h t ih it => simp only [contentBytes, detach_json_source]; omega
  | field k v t ih it =>
    have hk := key_content_bound k
    simp only [contentBytes, detach_json_source]
    omega
theorem original_workspace_lower (v : Source) : 2 * detach_json_source v ≤ originalWorkspace v := by
  have hc := minimum_character_lower v
  have hb := character_byte_lower v
  have hw := (width_bounds v).1
  have hm := Nat.mul_le_mul_left (jsonCharacters v) hw
  simp only [Nat.mul_one] at hm
  unfold originalWorkspace
  omega
theorem current_workspace_lower (v : Source) : 2 * detach_json_source v ≤ currentWorkspace v := by
  have h := original_workspace_lower v
  unfold currentWorkspace
  omega
theorem no_false_singleton_rejection (v : Source) (limit : Nat)
    (fits : originalWorkspace v ≤ limit) : sourceRejected (detach_json_source v) limit = false := by
  have h := original_workspace_lower v
  simp only [sourceRejected, decide_eq_false_iff_not]
  omega
theorem exact_boundary_admitted (minimum : Nat) : sourceRejected minimum (2 * minimum) = false := by
  simp [sourceRejected]
theorem strictly_below_rejected (minimum limit : Nat) (h : limit < 2 * minimum) :
    sourceRejected minimum limit = true := by
  simpa [sourceRejected] using h
theorem register_preserves (capacity limit : Nat) (s t : State) (n : Nat)
    (hs : Invariant capacity limit s) (h : register capacity limit s n = some t) :
    Invariant capacity limit t ∧ t.pending = s.pending + 1 ∧
      t.preparing = s.preparing + 1 ∧ t.characters = s.characters + n := by
  unfold register at h
  split at h
  · cases h
  · cases h
    simp only [Invariant, and_true] at *
    omega
theorem newest_refusal_keeps_old (capacity limit : Nat) (s : State) (n : Nat)
    (h : s.pending ≥ capacity ∨ s.characters + n > limit) : attempt capacity limit s n = (false,s) := by
  simp [attempt, register, h]
theorem publication_preserves (capacity limit : Nat) (s : State) (n : Nat)
    (hs : Invariant capacity limit s) (owned : 0 < s.preparing ∧ n ≤ s.characters) :
    Invariant capacity limit (releasePreparation s n) ∧
      (releasePreparation s n).pending = s.pending ∧
      (releasePreparation s n).preparing + 1 = s.preparing ∧
      (releasePreparation s n).characters + n = s.characters := by
  simp only [Invariant, releasePreparation, true_and] at *
  omega
theorem rejection_preserves (capacity limit : Nat) (s : State) (n : Nat)
    (hs : Invariant capacity limit s) (owned : 0 < s.preparing ∧ n ≤ s.characters) :
    Invariant capacity limit (releaseRejected s n) ∧
      (releaseRejected s n).pending + 1 = s.pending ∧
      (releaseRejected s n).preparing + 1 = s.preparing ∧
      (releaseRejected s n).characters + n = s.characters := by
  simp only [Invariant, releaseRejected, releasePreparation] at *
  omega
theorem register_reject_inverse (capacity limit : Nat) (s t : State) (n : Nat)
    (h : register capacity limit s n = some t) : releaseRejected t n = s := by
  unfold register at h
  split at h
  · cases h
  · cases h
    cases s
    simp [releaseRejected, releasePreparation]

/-- With a nonzero item capacity, neither the detached-source gate nor the
separate numerical source ledger excludes a singleton fitting the old quota. -/
theorem singleton_ledger_available (v : Source) (capacity limit : Nat)
    (capacity_positive : 0 < capacity) (fits : originalWorkspace v ≤ limit) :
    register capacity limit ⟨0,0,0⟩ (detach_json_source v) =
      some ⟨1,1,detach_json_source v⟩ := by
  have lower := original_workspace_lower v
  simp [register]
  omega

/-- Compact native vector grammar, with RLE rather than allocating huge strings. -/
def renderRuns (runs : Runs) : String := "[" ++ String.intercalate "," (runs.map fun (p,n) =>
  "[" ++ toString p ++ "," ++ toString n ++ "]") ++ "]"
def Key.render : Key → String
  | .text r => "[\"s\"," ++ renderRuns r ++ "]"
  | .scalar token => "[\"v\",\"" ++ token ++ "\"]"
def Source.render : Source → String
  | .text r => "[\"s\"," ++ renderRuns r ++ "]"
  | .scalar token => "[\"v\",\"" ++ token ++ "\"]"
  | .nil => "[\"n\"]"
  | .empty => "[\"e\"]"
  | .cons h t => "[\"c\"," ++ h.render ++ "," ++ t.render ++ "]"
  | .field k v t => "[\"f\"," ++ k.render ++ "," ++ v.render ++ "," ++ t.render ++ "]"
def jsonNat (name : String) (n : Nat) : String := "\"" ++ name ++ "\":" ++ toString n
def jsonBool (name : String) (b : Bool) : String := "\"" ++ name ++ "\":" ++ toString b
def sourceVectorValues : List Source :=
  let texts := unicodeAlphabet.map fun p => Source.text [(p,1)]
  let scalarKeys := ["null","true","false","0","-7","1.25","1e+100"].map fun token =>
    Source.field (.scalar token) (.text [(233,2),(34,1),(10,1)]) .empty
  texts ++ scalarKeys ++ [
    .text [], .text [(1114111,0),(97,3)], .text [(0,1),(34,2),(92,3),(128512,1)],
    .scalar "null", .scalar "true", .scalar "false", .scalar "0", .scalar "-7",
    .scalar "1.25", .scalar "1e+100", .nil, .empty,
    .cons (.text [(97,1)]) (.cons (.cons (.text [(128512,2)]) .nil) .nil),
    .field (.text [(34,1),(92,1),(10,1),(256,1)])
      (.cons (.field (.scalar "null") (.text [(233,4)]) .empty) (.cons .nil .nil))
      (.field (.text []) .empty .empty),
    .text [(97,65535)], .text [(97,65536)], .text [(97,65537)],
    .text [(233,65536)], .text [(256,4096)], .text [(128512,4096)],
    .text [(97,8388606)]]
def sourceVectors : List (Source × Nat) :=
  (sourceVectorValues.flatMap fun v =>
    ([2 * detach_json_source v - 1, 2 * detach_json_source v,
      2 * detach_json_source v + 1, originalWorkspace v - 1,
      originalWorkspace v, currentWorkspace v].eraseDups).map fun q => (v,q)) ++
  [(.text [(55296,1)],1024),(.text [(57343,1),(128512,1)],1024)]
def emitSourceVector (index : Nat) (v : Source) (limit : Nat) : IO Unit :=
  let expected := if sourceValidUtf8 v then
    (if originalWorkspace v ≤ limit then "ok" else "limit") else "invalid"
  IO.println ("{" ++ String.intercalate "," [
    "\"kind\":\"source\"",jsonNat "index" index,"\"source\":" ++ v.render,
    jsonBool "tuple_arrays" (index % 2 == 0),jsonNat "limit" limit,
    jsonNat "minimum" (detach_json_source v),
    jsonBool "detach_rejected" (sourceRejected (detach_json_source v) limit),
    jsonNat "json_characters" (jsonCharacters v),jsonNat "json_bytes" (jsonBytes v),
    jsonNat "json_width" (jsonWidth v),jsonNat "content_bytes_occurrences" (contentBytes v),
    jsonNat "old_workspace" (originalWorkspace v),jsonNat "current_workspace" (currentWorkspace v),
    "\"prepare_expected\":\"" ++ expected ++ "\""] ++ "}")

def ledgerVectors : List (Nat × Nat × State × Nat) := [
  (3,12,⟨0,0,0⟩,4),(3,12,⟨1,1,4⟩,4),(3,12,⟨2,2,8⟩,4),
  (3,12,⟨2,1,8⟩,5),(3,12,⟨3,3,12⟩,1),(3,12,⟨3,1,0⟩,0),
  (3,12,⟨1,1,12⟩,0),(3,12,⟨1,1,12⟩,1),
  (256,16777216,⟨255,255,16777214⟩,1),
  (256,16777216,⟨255,255,16777214⟩,2),
  (256,16777216,⟨255,255,16777214⟩,3),
  (256,16777216,⟨256,128,0⟩,2),
  (256,16777216,⟨0,0,0⟩,8388608),
  (256,16777216,⟨1,1,8388608⟩,8388608),
  (256,16777216,⟨2,2,16777216⟩,2),
  (18446744073709551617,18446744073709551616,⟨18446744073709551616,1,0⟩,18446744073709551616)]
def State.render (s : State) : String := "[" ++ toString s.pending ++ "," ++
  toString s.preparing ++ "," ++ toString s.characters ++ "]"
def emitLedgerVector (input : Nat × Nat × State × Nat) : IO Unit := do
  let (cap,limit,s,n) := input
  let outcome := register cap limit s n
  let registered := match outcome with | none => "null" | some t => t.render
  let published := match outcome with | none => "null" | some t => (releasePreparation t n).render
  let rejected := match outcome with | none => "null" | some t => (releaseRejected t n).render
  IO.println ("{" ++ String.intercalate "," ["\"kind\":\"ledger\"",jsonNat "capacity" cap,
    jsonNat "limit" limit,"\"before\":" ++ s.render,jsonNat "n" n,
    "\"registered\":" ++ registered,"\"published\":" ++ published,
    "\"rejected\":" ++ rejected] ++ "}")

#guard detach_json_source (.text []) = 2
#guard detach_json_source (.field (.scalar "null") (.scalar "0") .empty) = 11
#guard detach_json_source (.cons (.scalar "0") (.cons (.scalar "1") .nil)) = 6
#guard jsonCharacters (.text [(34,1)]) = 4
#guard textWidth 65536 = 4
#guard sourceVectors.any fun (v,q) => v == .text [(97,8388606)] && q == 16777216
#guard sourceVectors.any fun (v,q) => v == .text [(55296,1)] && q == 1024
#eval do
  IO.println s!"SOURCE_VECTOR_COUNT {sourceVectors.length} LEDGER_VECTOR_COUNT {ledgerVectors.length}"
  for ((v,q),index) in sourceVectors.zipIdx do
    emitSourceVector index v q
  ledgerVectors.forM emitLedgerVector

end FactAdmissionSourceBound

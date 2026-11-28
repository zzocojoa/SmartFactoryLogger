/-!
persistence_payload.py94-135 (especially119/131-135), string branch: base len, +11 for
code>FFFF or +5 for code>=7F, then two quotes, quote/backslash/control escapes
and short-control rebates. spot_config_provenance.py159-190 compute_spot_config_fingerprint
reserves 2*characters before dumps(default ensure_ascii=True) and UTF-8 encode.
Both complete source files were read. Python int and Nat counts are unbounded.
Codepoints are Python ord values0..10FFFF, including existing surrogates; the
arithmetic lemmas also extrapolate beyond that range without claiming encoder
semantics there. jsonCharLen is a pure escape-length spec, not a JSON encoder.
Assumptions: Python's ASCII escape layout, one byte per generated ASCII char,
accurate scalar/container punctuation counts, and compact canonical length<=
preflight default-separator length. Recursive JSON/keys/scalars, encoder internal
chunks/objects, source strings, parser, hash allocations, RSS/GC and reservation
lifetime are outside this arithmetic target. No proof of fingerprint semantics.
-/
namespace ConfigFingerprintAsciiSize

def shortControl (c : Nat) : Prop := c = 8 ∨ c = 9 ∨ c = 10 ∨ c = 12 ∨ c = 13
instance (c : Nat) : Decidable (shortControl c) := by unfold shortControl; infer_instance
def quoteSlash (c : Nat) : Prop := c = 34 ∨ c = 92
instance (c : Nat) : Decidable (quoteSlash c) := by unfold quoteSlash; infer_instance

def unicodeExtra (c : Nat) : Nat :=
  if c ≥ 127 then (if c > 65535 then 11 else 5) else 0
def quoteExtra (c : Nat) : Nat := if quoteSlash c then 1 else 0
def controlExtra (c : Nat) : Nat := if c < 32 then 5 else 0
def shortRebate (c : Nat) : Nat := if shortControl c then 4 else 0

/-- Independent escape layout: short escapes, uXXXX, or two uXXXX units. -/
def jsonCharLen (c : Nat) : Nat :=
  if quoteSlash c then 2
  else if c < 32 then (if shortControl c then 2 else 6)
  else if c < 127 then 1
  else if c < 65536 then 6 else 12

def sumChars (f : Nat → Nat) : List Nat → Nat
  | [] => 0
  | c :: cs => f c + sumChars f cs

/-- Source order, including subtraction inside the escapes subtotal. -/
def prepare_json_payload (cs : List Nat) : Nat :=
  cs.length + sumChars unicodeExtra cs +
    (2 + sumChars quoteExtra cs + sumChars controlExtra cs - sumChars shortRebate cs)

def encodedStringLen (cs : List Nat) : Nat := 2 + sumChars jsonCharLen cs
def compute_spot_config_fingerprint (characters : Nat) : Nat := 2 * characters

def CharInvariant (c : Nat) : Prop :=
  1 + unicodeExtra c + quoteExtra c + controlExtra c = jsonCharLen c + shortRebate c ∧
  shortRebate c ≤ controlExtra c
instance (c : Nat) : Decidable (CharInvariant c) := by unfold CharInvariant; infer_instance

def boundedCodes : List Nat := List.range 129 ++
  [255,256,2047,2048,55295,55296,56319,56320,57343,57344,65535,65536,1114111]
def badCodes : List Nat := boundedCodes.filter fun c => !decide (CharInvariant c)
def vectors : List (List Nat) :=
  [[]] ++ [0,7,8,9,10,11,12,13,31,32,34,92,126,127,128,255,256,2047,2048,
           55295,55296,56319,56320,57343,57344,65535,65536,1114111].map (fun c => [c]) ++
  [[34,92,8,10,127,55296,65536], [127,127,127], List.replicate 16 1114111]
def badStrings : List (List Nat) := vectors.filter fun cs =>
  prepare_json_payload cs != encodedStringLen cs ||
  decide (encodedStringLen cs + encodedStringLen cs > compute_spot_config_fingerprint (prepare_json_payload cs))

#eval badCodes
#guard badCodes.isEmpty
#eval badStrings
#guard badStrings.isEmpty
#guard boundedCodes.length = 142
#guard boundedCodes.contains 0 && boundedCodes.contains 8 && boundedCodes.contains 34
#guard boundedCodes.contains 126 && boundedCodes.contains 127 && boundedCodes.contains 128
#guard boundedCodes.contains 55296 && boundedCodes.contains 57343
#guard boundedCodes.contains 65535 && boundedCodes.contains 65536 && boundedCodes.contains 1114111

theorem char_exact (c : Nat) : CharInvariant c := by
  by_cases hs : shortControl c
  · rcases hs with h | h | h | h | h <;> subst c <;> decide
  · by_cases hq : quoteSlash c
    · rcases hq with h | h <;> subst c <;> decide
    · by_cases hc : c < 32
      · have hu : ¬ c ≥ 127 := by omega
        simp [CharInvariant, unicodeExtra, quoteExtra, controlExtra, shortRebate, jsonCharLen, hs, hq, hc, hu]
      · by_cases ha : c < 127
        · have hu : ¬ c ≥ 127 := by omega
          simp [CharInvariant, unicodeExtra, quoteExtra, controlExtra, shortRebate, jsonCharLen, hs, hq, hc, ha, hu]
        · have hu : c ≥ 127 := by omega
          by_cases hb : c < 65536
          · have hn : ¬ c > 65535 := by omega
            simp [CharInvariant, unicodeExtra, quoteExtra, controlExtra, shortRebate, jsonCharLen, hs, hq, hc, ha, hb, hu, hn]
          · have hn : c > 65535 := by omega
            simp [CharInvariant, unicodeExtra, quoteExtra, controlExtra, shortRebate, jsonCharLen, hs, hq, hc, ha, hb, hu, hn]

theorem rebates_covered (cs : List Nat) : sumChars shortRebate cs ≤ sumChars controlExtra cs := by
  induction cs with
  | nil => exact Nat.le_refl _
  | cons c cs ih =>
    have hc := (char_exact c).2
    simp only [sumChars]
    omega

theorem aggregate_balance (cs : List Nat) :
    cs.length + sumChars unicodeExtra cs + sumChars quoteExtra cs + sumChars controlExtra cs =
      sumChars jsonCharLen cs + sumChars shortRebate cs := by
  induction cs with
  | nil => rfl
  | cons c cs ih =>
    have hc := (char_exact c).1
    simp only [List.length_cons, sumChars]
    omega

theorem string_exact (cs : List Nat) : prepare_json_payload cs = encodedStringLen cs := by
  have hb := rebates_covered cs
  have ha := aggregate_balance cs
  unfold prepare_json_payload encodedStringLen
  omega

/-- Caller supplies compact length<=preflight; both generated copies are ASCII. -/
theorem two_copy_bound (preflight actual : Nat) (h : actual ≤ preflight) :
    actual + actual ≤ compute_spot_config_fingerprint preflight := by
  unfold compute_spot_config_fingerprint
  omega

theorem string_workspace (cs : List Nat) :
    encodedStringLen cs + encodedStringLen cs ≤ compute_spot_config_fingerprint (prepare_json_payload cs) := by
  rw [string_exact]
  exact two_copy_bound _ _ (Nat.le_refl _)

def emitVector (cs : List Nat) : IO Unit :=
  IO.println s!"VECTOR codes={repr cs} chars={prepare_json_payload cs} bytes={encodedStringLen cs} workspace={compute_spot_config_fingerprint (prepare_json_payload cs)}"
-- Keep the frozen formatter; this added one avoids repr's line wrapping.
def emitVectorLine (cs : List Nat) : IO Unit :=
  IO.println s!"VECTOR codes=[{String.intercalate "," (cs.map toString)}] chars={prepare_json_payload cs} bytes={encodedStringLen cs} workspace={compute_spot_config_fingerprint (prepare_json_payload cs)}"
#eval vectors.forM emitVectorLine
end ConfigFingerprintAsciiSize

/-!
Arithmetic projection of backend/FacilityData/persistence_payload.py:94-190,
especially indent validation107, recursive depth151/157/170 and padding179-184.
The complete 190-line source was read. Python integers and Lean Nat have no
fixed-width overflow. Model inputs are nonnegative indent/depth/count; depth
nonnegativity is a caller contract (default0 and recursive +1), not a Python
validation claim. None retains the existing ', ' separators, unlike indent zero.
For a nonempty container, pretty output has n child lines plus one closing
line. Its n+1 newlines and ASCII indentation replace n-1 separator spaces;
commas, brackets, colons, child/scalar content are unchanged by this local step.
Each added/removed newline or space is one character and one UTF-8 byte.
This proves only the local padding arithmetic, conditional on that rendering
layout and accurate child/scalar counts. It does not prove the JSON encoder,
escaping, scalar sizes, allow_nan, dictionary-key conversion/collisions,
recursive object snapshotting, budget enforcement, Python text width or RSS.
Runtime differential comparison is performed separately by the parent agent.
No Mathlib, external axioms, native_decide or bounded-integer approximation.
-/
namespace MetadataJsonPadding

structure Input where
  indent : Option Nat
  depth : Nat
  count : Nat
deriving Repr, DecidableEq

/-- Source padding179-184, projected out of prepare_json_payload's counts. -/
def prepare_json_payload (x : Input) : Nat :=
  match x.indent with
  | none => 0
  | some indent =>
    if x.count = 0 then 0
    else 2 + indent * x.depth + indent * (x.depth + 1) * x.count

/-- Independent layout count: each child has newline+indent; so does closing. -/
def addedWhitespace (x : Input) : Nat :=
  match x.indent with
  | none => 0
  | some indent =>
    if x.count = 0 then 0
    else x.count * (1 + indent * (x.depth + 1)) + (1 + indent * x.depth)

/-- The old ', ' contributes one replaced space for every non-first child. -/
def removedSeparatorSpaces (x : Input) : Nat :=
  match x.indent with
  | none => 0
  | some _ => x.count - 1

def actualExtra (x : Input) : Nat :=
  addedWhitespace x - removedSeparatorSpaces x

def Invariant (x : Input) : Prop :=
  prepare_json_payload x + removedSeparatorSpaces x = addedWhitespace x

instance (x : Input) : Decidable (Invariant x) := by
  unfold Invariant
  infer_instance

/-- Both counts receive exactly the ASCII padding at source183-184. -/
def updateCounts (x : Input) (bytes characters : Nat) : Nat × Nat :=
  (bytes + prepare_json_payload x, characters + prepare_json_payload x)

def boundedInputs (bound : Nat) : List Input :=
  (none :: (List.range (bound + 1)).map some).flatMap fun indent =>
    (List.range (bound + 1)).flatMap fun depth =>
      (List.range (bound + 1)).map fun count => ⟨indent, depth, count⟩

def badPairs (bound : Nat) : List (Input × Nat × Nat) :=
  (boundedInputs bound).filterMap fun x =>
    if Invariant x then none else some (x, prepare_json_payload x, actualExtra x)

def badCountPairs (bound : Nat) : List Input :=
  (boundedInputs bound).filter fun x =>
    updateCounts x 3 5 != (3 + actualExtra x, 5 + actualExtra x)

-- 8 indent choices (None,0..6), seven depths and counts: 392 concrete inputs.
#eval badPairs 6
#guard (badPairs 6).isEmpty
#eval badCountPairs 6
#guard (badCountPairs 6).isEmpty
#guard (boundedInputs 6).length = 392
-- Reach is admissible arithmetic-input enumeration, not a state protocol.
#guard (boundedInputs 6).any fun x => x == ⟨none, 6, 6⟩
#guard (boundedInputs 6).any fun x => x == ⟨some 6, 6, 0⟩
#guard (boundedInputs 6).any fun x => x == ⟨some 0, 0, 1⟩
#guard (boundedInputs 6).any fun x => x == ⟨some 0, 3, 3⟩
#guard (boundedInputs 6).any fun x => x == ⟨some 6, 6, 6⟩

theorem padding_balance (x : Input) : Invariant x := by
  cases x with
  | mk indent depth count =>
    cases indent with
    | none => rfl
    | some indent =>
      by_cases h : count = 0
      · simp [Invariant, prepare_json_payload, addedWhitespace, removedSeparatorSpaces, h]
      · simp only [Invariant, prepare_json_payload, addedWhitespace, removedSeparatorSpaces, if_neg h]
        rw [Nat.mul_add count 1 (indent * (depth + 1)), Nat.mul_one count,
            Nat.mul_comm count (indent * (depth + 1))]
        omega

theorem padding_exact (x : Input) : prepare_json_payload x = actualExtra x := by
  have h := padding_balance x
  unfold Invariant at h
  unfold actualExtra
  omega

theorem padding_nonnegative (x : Input) : (0 : Int) ≤ (prepare_json_payload x : Int) := by
  omega

theorem empty_padding (indent : Option Nat) (depth : Nat) :
    prepare_json_payload ⟨indent, depth, 0⟩ = 0 := by
  cases indent <;> rfl

theorem no_indent_padding (depth count : Nat) :
    prepare_json_payload ⟨none, depth, count⟩ = 0 := by
  rfl

theorem counts_exact (x : Input) (bytes characters : Nat) :
    updateCounts x bytes characters = (bytes + actualExtra x, characters + actualExtra x) := by
  simp only [updateCounts, padding_exact]

theorem no_underestimate (x : Input) (bytes characters : Nat) :
    bytes + actualExtra x ≤ (updateCounts x bytes characters).1 ∧
    characters + actualExtra x ≤ (updateCounts x bytes characters).2 := by
  rw [counts_exact]
  exact ⟨Nat.le_refl _, Nat.le_refl _⟩

def vectors : List Input :=
  ([some 0, some 2, some 4, none] : List (Option Nat)).flatMap (fun indent =>
    [0, 1, 3].flatMap fun depth => [0, 1, 3].map fun count => ⟨indent, depth, count⟩) ++
  [⟨some 8, 1000, 1000⟩, ⟨some 4096, 0, 1⟩, ⟨some 4096, 3, 5⟩,
   ⟨some 1048576, 1048576, 3⟩, ⟨some 2, 0, 4096⟩]

def emitVector (x : Input) : IO Unit := do
  let indent := match x.indent with | none => "none" | some i => toString i
  IO.println s!"VECTOR indent={indent} depth={x.depth} count={x.count} padding={prepare_json_payload x}"

#eval vectors.forM emitVector

end MetadataJsonPadding

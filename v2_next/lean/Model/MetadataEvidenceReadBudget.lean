/-!
Source mapping refreshed for backend/FacilityData/repository.py (5553 lines),
SHA256732a6b673a7f3b6871a2b471bd30829ffe2d0dff61f8d2207edfd1a6918a50d7.
_stage_csv_sidecar_update2033ff, reservation2058, retained content2062ff;
_record_csv_metadata_commit1867ff delegates1880 to
_verify_csv_sidecar_recovery_file2930ff: expected_bytes+1 read2943,
raw cleared2949 before close2950. persistence_payload.py prepare_json_payload
267ff supplies characters/width; its source/formula is unchanged from the
previous reviewed mapping. Only this header changed; frozen body/statements
are identical. Metadata size gates now use the existing64MiB CSV bound rather
than the1MiB trace segment bound; neither size was a hypothesis of this proof.
This is only an arithmetic projection of the final staged evidence read.
C is accurate preflight characters=len(rendered content), E is its UTF-8 size,
W is accurate text storage width (runtime1/2/4), B is one reader buffer8192.
Assume C>=1 and E<=4*C. All are nonnegative Python arbitrary-size integers;
Lean Nat introduces no fixed-width overflow/modulo. The theorem allows every
Nat W and B, so includes runtime widths and B=8192 without bounding either.
The requirement overlaps retained C*W text, up to E+1 raw read bytes, one B.
The stage reservation remains live and solely covers this window: ownership,
cleanup order and exception retention are assumptions supplied to the separate
TLA owner model, not proved by this arithmetic model. No claim about full JSON,
shared source/child allocations, hashing allocations, object/index overhead,
RSS, GC, all stage windows, OS allocator buffer size, or API integer conversion.
The production UTF-8/preflight correspondence and differential comparison are
separate runtime checks; this proof assumes their accuracy. Zero C is printed
separately as forbidden and demonstrates why the positive-size premise matters.
-/
namespace MetadataEvidenceReadBudget

structure Input where
  characters : Nat
  width : Nat
  encoded : Nat
  buffer : Nat
deriving Repr, DecidableEq

/-- repository.py1939: unchanged stage reservation expression. -/
def _stage_csv_sidecar_update (x : Input) : Nat :=
  x.characters * (x.width + 8) + 2 * x.buffer

/-- repository.py2787: selected read limit, including the surplus-byte probe. -/
def _verify_csv_sidecar_recovery_file (encoded : Nat) : Nat :=
  encoded + 1

/-- Independently specified physical sum for the permitted read window. -/
def required (x : Input) : Nat :=
  x.characters * x.width + (x.encoded + 1) + x.buffer

def selectedFootprint (x : Input) : Nat :=
  x.characters * x.width + _verify_csv_sidecar_recovery_file x.encoded + x.buffer

def Admissible (x : Input) : Prop :=
  1 ≤ x.characters ∧ x.encoded ≤ 4 * x.characters

instance (x : Input) : Decidable (Admissible x) := by
  unfold Admissible
  infer_instance

/-- Enough lookahead to detect growth, and no larger read than that one byte. -/
def ReadWindow (encoded : Nat) : Prop :=
  encoded < _verify_csv_sidecar_recovery_file encoded ∧
  _verify_csv_sidecar_recovery_file encoded ≤ encoded + 1

instance (encoded : Nat) : Decidable (ReadWindow encoded) := by
  unfold ReadWindow
  infer_instance

def Invariant (x : Input) : Prop :=
  required x ≤ _stage_csv_sidecar_update x ∧
  selectedFootprint x ≤ _stage_csv_sidecar_update x ∧ ReadWindow x.encoded

instance (x : Input) : Decidable (Invariant x) := by
  unfold Invariant
  infer_instance

-- Finite Cartesian search: C0..9; W0,1,2,4,9; E0..4*C+1;
-- B0,1,8,9,8192,8193. E includes the rejected UTF-8-bound boundary.
-- Larger B samples cover actual8192 and its successor; not all B<=8193.
def boundedInputs (bound : Nat) : List Input :=
  (List.range (bound + 1)).flatMap fun characters =>
    [0, 1, 2, 4, 9].flatMap fun width =>
      (List.range (4 * characters + 2)).flatMap fun encoded =>
        [0, 1, 8, 9, 8192, 8193].map fun buffer => ⟨characters, width, encoded, buffer⟩

def badInputs (bound : Nat) : List Input :=
  (boundedInputs bound).filter fun x => decide (Admissible x) && !decide (Invariant x)

#eval badInputs 9
#guard (badInputs 9).isEmpty
#guard (boundedInputs 9).length = 6000
#guard (boundedInputs 9).any fun x => x == ⟨1, 4, 4, 0⟩
#guard (boundedInputs 9).any fun x => x == ⟨9, 4, 36, 8192⟩
#guard (boundedInputs 9).any fun x => x == ⟨9, 9, 37, 8193⟩
#guard (boundedInputs 9).any fun x => x == ⟨0, 1, 0, 0⟩
#guard !decide (Admissible ⟨0, 1, 0, 0⟩)
#guard !decide (Invariant ⟨0, 1, 0, 0⟩)
#guard !decide (Admissible ⟨1, 4, 5, 8192⟩)

theorem required_covered (x : Input) (h : Admissible x) :
    required x ≤ _stage_csv_sidecar_update x := by
  rcases h with ⟨hc, he⟩
  simp only [required, _stage_csv_sidecar_update, Nat.mul_add]
  omega

theorem read_window (encoded : Nat) : ReadWindow encoded := by
  unfold ReadWindow _verify_csv_sidecar_recovery_file
  omega

theorem selected_read_covered (x : Input) (h : Admissible x) :
    selectedFootprint x ≤ _stage_csv_sidecar_update x := by
  have hreq := required_covered x h
  have hlimit := (read_window x.encoded).2
  unfold required at hreq
  unfold selectedFootprint
  omega

theorem staged_read_safe (x : Input) (h : Admissible x) : Invariant x := by
  exact ⟨required_covered x h, selected_read_covered x h, read_window x.encoded⟩

def vectors : List Input :=
  [⟨1, 1, 1, 0⟩, ⟨1, 1, 1, 8192⟩, ⟨1, 2, 3, 0⟩, ⟨1, 2, 3, 8192⟩,
   ⟨1, 4, 4, 0⟩, ⟨1, 4, 4, 8192⟩, ⟨2, 1, 2, 8192⟩,
   ⟨3, 2, 7, 8192⟩, ⟨3, 4, 9, 8192⟩, ⟨9, 9, 36, 8193⟩,
   ⟨1048575, 1, 1048575, 8192⟩, ⟨1048576, 1, 1048576, 8192⟩,
   ⟨1048577, 1, 1048577, 8192⟩, ⟨262144, 4, 1048576, 8192⟩,
   ⟨18446744073709551616, 4, 73786976294838206464, 8192⟩,
   ⟨1, 18446744073709551616, 4, 18446744073709551616⟩]

def emitVector (label : String) (x : Input) : IO Unit :=
  IO.println s!"{label} C={x.characters} W={x.width} E={x.encoded} B={x.buffer} required={required x} reserved={_stage_csv_sidecar_update x} read={_verify_csv_sidecar_recovery_file x.encoded} admissible={decide (Admissible x)}"

#eval vectors.forM (emitVector "VECTOR")
#eval emitVector "FORBIDDEN" ⟨0, 1, 0, 0⟩

end MetadataEvidenceReadBudget

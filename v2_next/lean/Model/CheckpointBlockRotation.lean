import Init.Data.Nat.Lemmas
import Init.Omega

/-!
Arithmetic for the pinned experimental TLC ModelChecker.checkpoint backport.
Sources: ModelChecker.stock.java:705-728 in CHKPT_20261121_70b7c2a1;
HEAPREAD_20261121_d081f635/model-checker-javap.txt:1607-1656;
CHKPT_20261121_70b7c2a1/model-checker-verbose-javap.txt:3547-3623.
The pinned method has Code length124. Rotate R=[33,42), length9, past
B=[42,68), length26. General parameters below are nonnegative Nat byte
offsets/lengths. The native builder uses Python unbounded integers with its
own u2/u4 class-file limits; this model assumes valid parsed offsets and does
not verify parsing, instruction boundaries, byte preservation, JVM verification,
control semantics, IO, worker ordering, or any other method. In particular the
new branch intentionally targets the moved R entry59, not map(old target68).
The frame delta rule assumes previous<next. The range theorem assumes the
rotated blocks end within Code and the input byte is inside Code; the general
proofs use unbounded Nat and do not establish machine overflow behavior.
Bounded search covers every start/left/right length0..4 and every pc0..end+3,
plus the pinned configuration at every pc0..129 (including Code end and beyond).
Reach guards require all partition boundaries, zero-length blocks, and the
largest small instance. After proof closure, print124 byte-pc vectors,16 line-pc
vectors and concrete branch/frame/Code-region vectors for native comparison.
Root owns all compiler/runtime executions. Budget:120s per named check,
600s aggregate proof/mutation verification before reporting any timeout.
-/
namespace CheckpointBlockRotation

set_option maxRecDepth 100000
set_option maxHeartbeats 4000000

/-- Old byte pc to new byte pc for adjacent blocks of lengths r and s. -/
def rotate (a r s p : Nat) : Nat :=
  if p < a then p
  else if p < a + r then p + s
  else if p < a + r + s then p - r
  else p

def unrotate (a r s p : Nat) : Nat := rotate a s r p

def rotatedCodeLength (pre r s suffix : Nat) : Nat := pre + s + r + suffix

/-- JVMS subsequent StackMap frame rule: absolute=previous+offset_delta+1. -/
def frameDelta (previous next : Nat) : Nat := next - previous - 1

def checkpointMap (p : Nat) : Nat := rotate 33 9 26 p
def checkpointInverse (p : Nat) : Nat := unrotate 33 9 26 p
def checkpointBranchTarget : Nat := checkpointMap 56 + 12
def checkpointFrames : Nat × Nat :=
  (checkpointMap 33, frameDelta (checkpointMap 33) 117)

def PointProperty (a r s n p : Nat) : Prop :=
  unrotate a r s (rotate a r s p) = p ∧
  rotate a r s (unrotate a r s p) = p ∧
  (a + r + s ≤ n ∧ p < n → rotate a r s p < n) ∧
  (p < a ∨ a + r + s ≤ p → rotate a r s p = p)

instance (a r s n p : Nat) : Decidable (PointProperty a r s n p) := by
  unfold PointProperty
  infer_instance

def boundedInputs : List (Nat × Nat × Nat × Nat × Nat) :=
  ((List.range 5).flatMap fun a =>
    (List.range 5).flatMap fun r =>
      (List.range 5).flatMap fun s =>
        let n := a + r + s + 2
        (List.range (n + 2)).map fun p => (a, r, s, n, p)) ++
  (List.range 130).map fun p => (33, 9, 26, 124, p)

def badInputs : List (Nat × Nat × Nat × Nat × Nat) :=
  boundedInputs.filter fun (a, r, s, n, p) => !(decide (PointProperty a r s n p))

def pcVectors : List (Nat × Nat × Nat) :=
  (List.range 124).map fun p => (p, checkpointMap p, checkpointInverse (checkpointMap p))

def linePcs : List Nat := [0, 10, 19, 26, 33, 42, 52, 59, 68, 77, 84, 91, 101, 108, 117, 123]

#eval badInputs
#guard badInputs = []
#guard (0, 0, 0, 2, 0) ∈ boundedInputs
#guard (4, 4, 4, 14, 11) ∈ boundedInputs
#guard (33, 9, 26, 124, 32) ∈ boundedInputs
#guard (33, 9, 26, 124, 33) ∈ boundedInputs
#guard (33, 9, 26, 124, 41) ∈ boundedInputs
#guard (33, 9, 26, 124, 42) ∈ boundedInputs
#guard (33, 9, 26, 124, 67) ∈ boundedInputs
#guard (33, 9, 26, 124, 68) ∈ boundedInputs
#guard (33, 9, 26, 124, 124) ∈ boundedInputs
#guard (33, 9, 26, 124, 129) ∈ boundedInputs
#guard pcVectors.length = 124
#guard linePcs.length = 16
#guard (33, 59, 33) ∈ pcVectors
#guard (41, 67, 41) ∈ pcVectors
#guard (42, 33, 42) ∈ pcVectors
#guard (67, 58, 67) ∈ pcVectors
#guard (68, 68, 68) ∈ pcVectors
#guard checkpointMap 56 = 47 ∧ checkpointBranchTarget = 59
#guard checkpointMap 59 = 50 ∧ checkpointMap 68 = 68
#guard checkpointFrames = (59, 57)
#guard frameDelta 68 117 = 48 ∧ 59 + checkpointFrames.2 + 1 = 117
#guard checkpointFrames.2 ≤ 63
#guard rotatedCodeLength 33 9 26 56 = 124
#guard checkpointMap 0 = 0 ∧ checkpointMap 124 = 124

theorem rotated_length (pre r s suffix : Nat) :
    rotatedCodeLength pre r s suffix = pre + r + s + suffix := by
  unfold rotatedCodeLength
  omega

theorem prefix_fixed (a r s p : Nat) (hp : p < a) :
    rotate a r s p = p := by
  simp only [rotate, if_pos hp]

theorem suffix_fixed (a r s p : Nat) (hp : a + r + s ≤ p) :
    rotate a r s p = p := by
  have h0 : ¬ p < a := by omega
  have h1 : ¬ p < a + r := by omega
  have h2 : ¬ p < a + r + s := by omega
  simp only [rotate, if_neg h0, if_neg h1, if_neg h2]

theorem left_translation (a r s p : Nat) (lo : a ≤ p) (hi : p < a + r) :
    rotate a r s p = p + s := by
  have h0 : ¬ p < a := by omega
  simp only [rotate, if_neg h0, if_pos hi]

theorem right_translation (a r s p : Nat) (lo : a + r ≤ p) (hi : p < a + r + s) :
    rotate a r s p = p - r := by
  have h0 : ¬ p < a := by omega
  have h1 : ¬ p < a + r := by omega
  simp only [rotate, if_neg h0, if_neg h1, if_pos hi]

theorem inverse_after_rotation (a r s p : Nat) :
    unrotate a r s (rotate a r s p) = p := by
  unfold unrotate
  by_cases h0 : p < a
  · rw [prefix_fixed a r s p h0]
    exact prefix_fixed a s r p h0
  · by_cases h1 : p < a + r
    · have hlo : a ≤ p := by omega
      rw [left_translation a r s p hlo h1]
      have hnlo : a + s ≤ p + s := by omega
      have hnhi : p + s < a + s + r := by omega
      rw [right_translation a s r (p + s) hnlo hnhi]
      omega
    · by_cases h2 : p < a + r + s
      · have hlo : a + r ≤ p := by omega
        rw [right_translation a r s p hlo h2]
        have hnlo : a ≤ p - r := by omega
        have hnhi : p - r < a + s := by omega
        rw [left_translation a s r (p - r) hnlo hnhi]
        omega
      · have hend : a + r + s ≤ p := by omega
        rw [suffix_fixed a r s p hend]
        exact suffix_fixed a s r p (by omega)

theorem rotation_after_inverse (a r s p : Nat) :
    rotate a r s (unrotate a r s p) = p := by
  simpa only [unrotate] using inverse_after_rotation a s r p

theorem rotation_injective (a r s p q : Nat) (heq : rotate a r s p = rotate a r s q) :
    p = q := by
  have h := congrArg (unrotate a r s) heq
  simpa only [inverse_after_rotation] using h

theorem rotation_in_range (a r s n p : Nat) (hend : a + r + s ≤ n) (hp : p < n) :
    rotate a r s p < n := by
  unfold rotate
  split
  · exact hp
  · split
    · omega
    · split
      · omega
      · exact hp

theorem mapped_pc_fits_u2 (a r s n p : Nat) (hend : a + r + s ≤ n)
    (hp : p < n) (hn : n ≤ 65535) : rotate a r s p < 65535 := by
  have h := rotation_in_range a r s n p hend hp
  omega

theorem frame_decodes (previous next : Nat) (h : previous < next) :
    previous + frameDelta previous next + 1 = next := by
  unfold frameDelta
  omega

theorem checkpoint_map_spec (p : Nat) :
    checkpointMap p =
      if p < 33 then p else if p < 42 then p + 26 else if p < 68 then p - 9 else p := by
  rfl

theorem checkpoint_branch :
    checkpointMap 56 = 47 ∧ checkpointBranchTarget = checkpointMap 33 ∧
    checkpointBranchTarget = 59 ∧ checkpointMap 59 = 50 ∧ checkpointMap 68 = 68 := by
  decide

theorem checkpoint_frames :
    checkpointFrames = (59, 57) ∧ frameDelta 68 117 = 48 ∧
    checkpointFrames.1 + checkpointFrames.2 + 1 = 117 ∧ checkpointFrames.2 ≤ 63 := by
  decide

theorem checkpoint_code_region :
    rotatedCodeLength 33 9 26 56 = 124 ∧ checkpointMap 0 = 0 ∧ checkpointMap 124 = 124 := by
  decide

#eval do
  for (oldPc, newPc, inversePc) in pcVectors do
    IO.println s!"PC old={oldPc} new={newPc} inverse={inversePc}"
  for p in linePcs do
    IO.println s!"LINE old={p} new={checkpointMap p}"
  IO.println s!"BRANCH oldSource=56 oldTarget=68 newSource={checkpointMap 56} newTarget={checkpointBranchTarget} displacement=12 oldFallthrough=59 newFallthrough={checkpointMap 59}"
  IO.println s!"FRAME oldFirst=68 oldSecondDelta={frameDelta 68 117} first={checkpointFrames.1} secondDelta={checkpointFrames.2} secondAbsolute={checkpointFrames.1 + checkpointFrames.2 + 1}"
  IO.println s!"REGION start=0 end=124 newStart={checkpointMap 0} newEnd={checkpointMap 124} codeLength={rotatedCodeLength 33 9 26 56}"

end CheckpointBlockRotation

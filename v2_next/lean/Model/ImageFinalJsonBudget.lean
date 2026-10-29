/-!
Source basis explicitly uses the authorized verified-base + full-current-diff route:
HEAD f4f2e9a1db8d1393f4a42c00ffe40c86c18dde17, repository.py Git blob
908c47dde0a87e3ace550decf3feb8fa0f625a22. Entire current diff read; full target,
manifest caller1498-1535 and atomic reservation967-982 read in base/current context.
Current source SHA256 F33402127A841E8ACA0A11DA32218F73F807A7A81C4D40E59BBB9F120F6A4EA6.
write_spot_image_fact_final_manifest1537-1573: preflight1544-1545, workspace1550,
admission1551, render1554, default-newline write1555, replace1556, cleanup1557-1572.
The source formula is C*(3*W+8)+2*B, B=io.DEFAULT_BUFFER_SIZE in production.
Python nonnegative arbitrary-size integers map to Nat, no overflow assumption.
Rendering: retained chunks<=C*W and aggregate<=C*W. Writing: original<=C*W,
newline-expanded contents<=2*C*W, UTF8<=8*C, each of two buffers<=B.
Newlines at most double codepoints, added CR/LF do not increase content width,
UTF8 uses <=4 bytes/codepoint; these runtime facts and preflight C/W bounds are
hypotheses, not proofs of Python/encoder/I/O implementations. Native W=1/2/4;
the arithmetic theorems hold more generally for every nonnegative Nat W.
Render and write are separate peaks: successful renderer chunks do not remain
owned alongside all write copies. This phase separation is assumed, not proved.
No source-manifest content guarantee, allocator/object/OS/RSS, unclosed-handle,
exception lifetime/foreign aliases, OOM/BaseException or whole-memory proof.
Protocol and real JSON/CRLF integration tests are separate. Huge vectors are
arithmetic-only; B values other than8192 are formula cases, not runtime changes.
-/
namespace ImageFinalJsonBudget

/-- Exact current AST expression at repository.py1550. -/
def write_spot_image_fact_final_manifest (characters width bufferSize : Nat) : Nat :=
  characters * (3 * width + 8) + 2 * bufferSize
structure Input where
  c : Nat
  w : Nat
  b : Nat
  chunks : Nat
  aggregate : Nat
  expanded : Nat
  utf8 : Nat
  buffer1 : Nat
  buffer2 : Nat
deriving Repr, DecidableEq
def renderPeak (x : Input) : Nat := x.chunks+x.aggregate+x.buffer1+x.buffer2
def writePeak (x : Input) : Nat := x.aggregate+x.expanded+x.utf8+x.buffer1+x.buffer2
def RenderAdmissible (x : Input) : Prop :=
  x.chunks≤x.c*x.w ∧ x.aggregate≤x.c*x.w ∧ x.buffer1≤x.b ∧ x.buffer2≤x.b
instance (x : Input) : Decidable (RenderAdmissible x) := by unfold RenderAdmissible; infer_instance
def WriteAdmissible (x : Input) : Prop :=
  x.aggregate≤x.c*x.w ∧ x.expanded≤2*x.c*x.w ∧ x.utf8≤8*x.c ∧
  x.buffer1≤x.b ∧ x.buffer2≤x.b
instance (x : Input) : Decidable (WriteAdmissible x) := by unfold WriteAdmissible; infer_instance

def boundedInputs : List Input :=
  ((List.range 6) ++ [128,65536]).flatMap fun c =>
    [1,2,4].flatMap fun w => [0,1,3,8192].flatMap fun b =>
      ([false,true] : List Bool).flatMap fun full => [0,b].flatMap fun b1 => [0,b].map fun b2 =>
        match full with
        | false => ⟨c,w,b,0,0,0,0,b1,b2⟩
        | true => ⟨c,w,b,c*w,c*w,2*c*w,8*c,b1,b2⟩
def badRender : List Input := boundedInputs.filter fun x =>
  decide (RenderAdmissible x) &&
  decide (renderPeak x>write_spot_image_fact_final_manifest x.c x.w x.b)
def badWrite : List Input := boundedInputs.filter fun x =>
  decide (WriteAdmissible x) &&
  decide (writePeak x>write_spot_image_fact_final_manifest x.c x.w x.b)
#eval badRender
#eval badWrite
#guard badRender.isEmpty
#guard badWrite.isEmpty
#guard boundedInputs.length = 768
#guard boundedInputs.any fun x => x.c==0 && x.b==8192 && x.buffer1==8192 && x.buffer2==8192
#guard boundedInputs.any fun x => x.c==5 && x.w==1 && x.chunks==5 && x.aggregate==5
#guard boundedInputs.any fun x => x.c==5 && x.w==2 && x.expanded==20 && x.utf8==40
#guard boundedInputs.any fun x => x.c==5 && x.w==4 && x.expanded==40 && x.utf8==40
#guard boundedInputs.any fun x => x.c==65536 && x.w==4 && x.b==8192 && x.aggregate==262144

theorem render_covered (x : Input) (h : RenderAdmissible x) :
    renderPeak x≤write_spot_image_fact_final_manifest x.c x.w x.b := by
  rcases h with ⟨hc,ha,hb1,hb2⟩
  have heq : write_spot_image_fact_final_manifest x.c x.w x.b =
      3*(x.c*x.w)+8*x.c+2*x.b := by
    simp [write_spot_image_fact_final_manifest,Nat.mul_add,Nat.mul_assoc,Nat.mul_comm]
  rw [heq]
  unfold renderPeak
  omega
theorem write_covered (x : Input) (h : WriteAdmissible x) :
    writePeak x≤write_spot_image_fact_final_manifest x.c x.w x.b := by
  rcases h with ⟨ha,he,hu,hb1,hb2⟩
  have heq : write_spot_image_fact_final_manifest x.c x.w x.b =
      3*(x.c*x.w)+8*x.c+2*x.b := by
    simp [write_spot_image_fact_final_manifest,Nat.mul_add,Nat.mul_assoc,Nat.mul_comm]
  rw [heq]
  unfold writePeak
  simp only [Nat.mul_assoc] at he
  omega

def vectors : List (Nat × Nat × Nat) :=
  [(0,1,8192),(0,4,0),(1,1,0),(1,2,1),(1,4,3),
   (3,1,8192),(3,2,8192),(3,4,8192),(5,4,8192),
   (128,1,8192),(128,2,8192),(128,4,8192),(8192,4,8192),
   (65536,1,8192),(65536,2,8192),(65536,4,8192),
   (18446744073709551616,1,8192),(18446744073709551616,4,8192)]
def jsonNat (key : String) (value : Nat) : String := "\"" ++ key ++ "\":" ++ toString value
def emitVector (v : Nat × Nat × Nat) : IO Unit := do
  let (c,w,b) := v
  IO.println ("{" ++ String.intercalate "," [jsonNat "characters" c,jsonNat "width" w,
    jsonNat "buffer_size" b,jsonNat "workspace" (write_spot_image_fact_final_manifest c w b),
    jsonNat "render_max" (2*c*w+2*b),jsonNat "write_max" (c*w+2*c*w+8*c+2*b),
    "\"arithmetic_only\":" ++ toString (decide (c>9223372036854775807))] ++ "}")
#eval vectors.forM emitVector
end ImageFinalJsonBudget

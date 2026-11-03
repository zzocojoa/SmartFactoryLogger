import Init.Data.Nat.Lemmas
import Init.Omega
/-!
Arithmetic projection of backend/FacilityData/persistence_payload.py
image_snapshot_encoding_workspace / _image_json_string_chunks /
encode_image_snapshot_payload, and spot_api.py _enqueue_bound_spot_image_capture.
The initial16384 candidate was frozen before native7MiB admission regression
showed its fragment workspace rejected a previously valid second capture.
Production chunk changed to4096; the current record is re-frozen for that
actual source change, with unchanged safety properties and all earlier vectors.
Source payload SHA 70af0b84ca6af84d806869d8415f5a11e198e9300edaff3a0e239443908bfbd0;
spot_api SHA 8900bc08d5d016509de02a0e9802bb22710a59e620bda982e52a009ac4da5b38.
The full payload module and the full spot_api AST/function inventory were read;
the reserve-before-encode caller and encoder bodies were read verbatim.
Python arbitrary-precision nonnegative ints map to Nat. The Python entry point
rejects negative dimensions and width<1; production Unicode widths are 1/2/4.
Assume B bounds actual compact UTF8 bytes, and T=chars*width bounds every live
string's content and the sum of converted scalar-key text retained by frames.
For string source slices/chunks, native source bytes are bounded by min(T,chunk*width),
escaped bytes by min(T,(6*chunk+2)*width), and UTF8 by min(B,6*chunk+2).
Each UTF8 code point or JSON escape contributes at most six bytes, with two
conservative quote bytes. These are explicit encoder premises, not proved
content/parity claims. The fragment-peak theorem permits a prefix, scalar-key
text, two source slices, two escaped strings and one encoded fragment to
coexist; join permits all chunks and immutable output to coexist.
The non-string scalar branch renders the same json.dumps token used by
preflight. Its separate conditional peak uses priorBytes+scalarEncoded<=B
and keyText+scalarText<=T, rather than the string fragment's 6*chunk+2 bound.
These premises bound new scalar text and bytes only; numeric rendering time,
GIL effects and extra temporary allocation inside stdlib are excluded.
The middle old term T+B is redundant once 2T and 2B are present; deleting only
that term is not a semantically meaningful negative variant.
This model proves the scalar upper bounds conditional on the native live-size
premises. It does not prove chunk slicing/termination, exact UTF8/escaping,
Python allocator/GIL/timing, frame or container headers, lifecycle, reservation
ordering or ownership. Native parity/reservation checks are separate evidence.
-/
namespace ImageSnapshotEncodingBudget

def chunkSize : Nat := 4096
def textBytes (chars width : Nat) : Nat := chars * width
def chunkCharacters (chars : Nat) : Nat := min chars chunkSize
def sourceSlice (chars width : Nat) : Nat :=
  min (textBytes chars width) (chunkCharacters chars * width)
def escapedText (chars width : Nat) : Nat :=
  min (textBytes chars width) ((6 * chunkCharacters chars + 2) * width)
def encodedFragment (bytes chars : Nat) : Nat := min bytes (6 * chunkCharacters chars + 2)
def fragmentPeak (bytes chars width : Nat) : Nat :=
  bytes + textBytes chars width + 2 * sourceSlice chars width +
    2 * escapedText chars width + encodedFragment bytes chars
def image_snapshot_encoding_workspace (bytes chars width : Nat) : Nat :=
  max (max (2 * textBytes chars width) (textBytes chars width + bytes))
    (max (2 * bytes) (fragmentPeak bytes chars width))
def admitted (bytes chars width quota : Nat) : Bool :=
  decide (image_snapshot_encoding_workspace bytes chars width <= quota)

theorem chunk_bounded (chars : Nat) :
    chunkCharacters chars <= chars /\ chunkCharacters chars <= chunkSize := by
  unfold chunkCharacters
  exact ⟨Nat.min_le_left _ _, Nat.min_le_right _ _⟩
theorem short_chunk (chars : Nat) (short : chars <= chunkSize) :
    chunkCharacters chars = chars := by
  exact Nat.min_eq_left short
theorem long_chunk (chars : Nat) (long : chunkSize <= chars) :
    chunkCharacters chars = chunkSize := by
  exact Nat.min_eq_right long
theorem source_caps (chars width : Nat) :
    sourceSlice chars width <= textBytes chars width /\
    sourceSlice chars width <= chunkCharacters chars * width := by
  unfold sourceSlice
  exact ⟨Nat.min_le_left _ _, Nat.min_le_right _ _⟩
theorem escaped_caps (chars width : Nat) :
    escapedText chars width <= textBytes chars width /\
    escapedText chars width <= (6 * chunkCharacters chars + 2) * width := by
  unfold escapedText
  exact ⟨Nat.min_le_left _ _, Nat.min_le_right _ _⟩
theorem encoded_caps (bytes chars : Nat) :
    encodedFragment bytes chars <= bytes /\
    encodedFragment bytes chars <= 6 * chunkCharacters chars + 2 := by
  unfold encodedFragment
  exact ⟨Nat.min_le_left _ _, Nat.min_le_right _ _⟩

theorem native_source_bounded (chars width live count : Nat)
    (full : live <= textBytes chars width)
    (size : live <= count * width) (within : count <= chunkCharacters chars) :
    live <= sourceSlice chars width := by
  have hm := Nat.mul_le_mul_right width within
  unfold sourceSlice
  omega
theorem native_escaped_bounded (chars width live count : Nat)
    (full : live <= textBytes chars width)
    (size : live <= (6 * count + 2) * width) (within : count <= chunkCharacters chars) :
    live <= escapedText chars width := by
  have h : 6 * count + 2 <= 6 * chunkCharacters chars + 2 := by omega
  have hm := Nat.mul_le_mul_right width h
  unfold escapedText
  omega
theorem native_encoded_bounded (bytes chars live count : Nat)
    (full : live <= bytes) (size : live <= 6 * count + 2)
    (within : count <= chunkCharacters chars) :
    live <= encodedFragment bytes chars := by
  unfold encodedFragment
  omega

theorem old_text_workspace_dominated (bytes chars width : Nat) :
    2 * textBytes chars width <= image_snapshot_encoding_workspace bytes chars width := by
  unfold image_snapshot_encoding_workspace
  omega
theorem old_encoding_workspace_dominated (bytes chars width : Nat) :
    textBytes chars width + bytes <= image_snapshot_encoding_workspace bytes chars width := by
  unfold image_snapshot_encoding_workspace
  omega
theorem final_join_workspace_dominated (bytes chars width : Nat) :
    2 * bytes <= image_snapshot_encoding_workspace bytes chars width := by
  unfold image_snapshot_encoding_workspace
  omega
theorem fragment_workspace_dominated (bytes chars width : Nat) :
    fragmentPeak bytes chars width <= image_snapshot_encoding_workspace bytes chars width := by
  unfold image_snapshot_encoding_workspace
  omega
theorem old_middle_term_redundant (bytes text : Nat) :
    text + bytes <= max (2 * text) (2 * bytes) := by
  omega

theorem native_fragment_peak (bytes chars width priorBytes keyText sourceOld sourceNew escapedOld escapedNew utf8 : Nat)
    (hp : priorBytes <= bytes) (hk : keyText <= textBytes chars width)
    (hs1 : sourceOld <= sourceSlice chars width) (hs2 : sourceNew <= sourceSlice chars width)
    (he1 : escapedOld <= escapedText chars width) (he2 : escapedNew <= escapedText chars width)
    (hu : utf8 <= encodedFragment bytes chars) :
    priorBytes + keyText + sourceOld + sourceNew + escapedOld + escapedNew + utf8 <=
      image_snapshot_encoding_workspace bytes chars width := by
  have h := fragment_workspace_dominated bytes chars width
  unfold fragmentPeak at h
  omega
theorem native_final_join_peak (bytes chars width chunks output : Nat)
    (hc : chunks <= bytes) (ho : output <= bytes) :
    chunks + output <= image_snapshot_encoding_workspace bytes chars width := by
  have h := final_join_workspace_dominated bytes chars width
  omega
theorem exact_reservation (bytes chars width : Nat) :
    admitted bytes chars width (image_snapshot_encoding_workspace bytes chars width) = true := by
  simp [admitted]
theorem one_below_reservation (bytes chars width : Nat)
    (nonempty : 0 < image_snapshot_encoding_workspace bytes chars width) :
    admitted bytes chars width (image_snapshot_encoding_workspace bytes chars width - 1) = false := by
  have h : ¬ image_snapshot_encoding_workspace bytes chars width <=
      image_snapshot_encoding_workspace bytes chars width - 1 := by omega
  simp [admitted, h]

theorem native_scalar_peak (bytes chars width priorBytes keyText scalarText scalarEncoded : Nat)
    (hb : priorBytes + scalarEncoded <= bytes)
    (ht : keyText + scalarText <= textBytes chars width) :
    priorBytes + keyText + scalarText + scalarEncoded <=
      image_snapshot_encoding_workspace bytes chars width := by
  have h := old_encoding_workspace_dominated bytes chars width
  omega

def Invariant (bytes chars width : Nat) : Prop :=
  chunkCharacters chars <= chars /\ chunkCharacters chars <= chunkSize /\
  sourceSlice chars width <= textBytes chars width /\
  sourceSlice chars width <= chunkCharacters chars * width /\
  escapedText chars width <= textBytes chars width /\
  escapedText chars width <= (6 * chunkCharacters chars + 2) * width /\
  encodedFragment bytes chars <= bytes /\
  encodedFragment bytes chars <= 6 * chunkCharacters chars + 2 /\
  2 * textBytes chars width <= image_snapshot_encoding_workspace bytes chars width /\
  textBytes chars width + bytes <= image_snapshot_encoding_workspace bytes chars width /\
  2 * bytes <= image_snapshot_encoding_workspace bytes chars width /\
  (bytes + textBytes chars width + sourceSlice chars width + sourceSlice chars width +
     escapedText chars width + escapedText chars width + encodedFragment bytes chars <=
     image_snapshot_encoding_workspace bytes chars width)
instance (bytes chars width : Nat) : Decidable (Invariant bytes chars width) := by
  unfold Invariant; infer_instance

-- Keep the complete earlier 16384-bound search after the production chunk
-- shrank to4096; no previous arithmetic input is removed.
def boundedChars : List Nat := List.range (16384 + 2) ++ [49152,1048576]
def boundedInputs : List (Nat × Nat × Nat) := boundedChars.flatMap fun chars =>
  [0,chars+2,6*chars+2].flatMap fun bytes => [1,2,4].map fun width => (bytes,chars,width)
def badInputs := boundedInputs.filter fun (b,c,w) => !(decide (Invariant b c w))
#eval badInputs
#guard badInputs.isEmpty
#guard boundedInputs.length = 147492
#guard chunkCharacters 4095 = 4095 && chunkCharacters 4096 = 4096 && chunkCharacters 4097 = 4096
#guard boundedInputs.any fun (b,c,w) => b=16385 && c=16383 && w=4
#guard boundedInputs.any fun (b,c,w) => b=16386 && c=16384 && w=4
#guard boundedInputs.any fun (b,c,w) => b=16387 && c=16385 && w=4
#guard boundedInputs.any fun (b,c,w) => b=0 && c=1048576 && w=4
#guard boundedInputs.any fun (b,c,w) => b=294914 && c=49152 && w=1

def vectorInputs : List (Nat × Nat × Nat) :=
  [(4097,4095,1),(4098,4096,1),(4099,4097,1),
   (4097,4095,2),(4098,4096,2),(4099,4097,2),
   (4097,4095,4),(4098,4096,4),(4099,4097,4),
   (24572,4095,1),(24578,4096,1),(24584,4097,1),
   (0,0,1),(1,0,1),(0,1,1),(2,2,1),(17,7,2),(31,7,4),
   (16385,16383,1),(16386,16384,1),(16387,16385,1),
   (16385,16383,2),(16386,16384,2),(16387,16385,2),
   (16385,16383,4),(16386,16384,4),(16387,16385,4),
   (98300,16383,1),(98306,16384,1),(98312,16385,1),
   (294914,49152,1),(0,1048576,4),(1048579,1048576,4),
   (52428802,52428802,1),(52428802,52428802,4),
   (4294967296,4294967296,4),(18446744073709551617,18446744073709551617,4)]
#guard vectorInputs.length = 37
#guard vectorInputs.all fun (b,c,w) => decide (Invariant b c w)
#eval do
  let entries := vectorInputs.map fun (b,c,w) =>
    s!"[{b},{c},{w},{image_snapshot_encoding_workspace b c w}]"
  IO.println ("{\"image_chunk_vectors\":[" ++ String.intercalate "," entries ++ "]}")

end ImageSnapshotEncodingBudget

import Init.Data.Nat.Lemmas
import Init.Omega
/-!
Arithmetic projection, not an allocator/codec/concurrency proof.
Sources read: complete backend/FacilityData/fact_output_content.py and
persistence_payload.py, and the complete SpotObservationFactWriter class.
Correspondence: fact_output_content.py:14-24 (_fact_digest_scratch, window2048),
persistence_payload.py:135-154 (image_snapshot_encoding_workspace, window4096),
spot_observation_fact.py:73-84 (_csv_output_reservation and its named dependency
csv_record_sizes). The complete writer may change independently of this function.
Source helper SHA256 e5cd29603e8348b6a4b303ddab5f6b6833025f32851bd133e748146abfbf1eba;
persistence SHA256 19ce71eefc50d7608a0067518ffb8cc7da2b91105a75a0d00560694cead3298b;
reservation canonical Python AST SHA256
1900aa77bae0b0fc5c1e49dc5f3bd9dec2440762b5e398cc45aa57ae3dcedb1f.
Python arbitrary-precision nonnegative ints map to Nat; no machine-width
overflow is introduced. The native workspace rejects width<1. The scratch
bound assumes 0<=c<=2048 and 1<=width<=4, including conservative width3.
CSV arguments are arbitrary nonnegative actual row/header character counts,
their precomputed text_and_encoded maximum, and encoded header size. Its
floor does not require any extra relationship between these four arguments.
The old image function retains every min/max, the sixfold escaped allowance,
both simultaneous source/escaped objects, and its original4096 window.
The 4096/4 witness is outside the scratch-bound premise and is UNSAFE for
262144; the model explicitly checks this rather than extending the bound.
Excluded: SHA collision resistance, JSON/UTF8 content equivalence, CPython C
allocator/object headers/RSS, I/O, resource ownership, threads and full8.3.
Bounded arithmetic searches supplement universal proofs; native differential
comparison remains separate. Budgets: freeze/check each<=600s, mutations
total<=600s, deliberate-copy checks<=120s where supported by the caller.
-/
namespace FactOutputDigestScratch

set_option maxRecDepth 100000
set_option maxHeartbeats 4000000

def image_chunk_characters : Nat := 4096
def fact_chunk_characters : Nat := 2048
def scratch_limit : Nat := 262144

def text_bytes (characters width : Nat) : Nat := characters * width
def chunk_characters (characters : Nat) : Nat := min characters image_chunk_characters
def source_slice (characters width : Nat) : Nat :=
  min (text_bytes characters width) (chunk_characters characters * width)
def escaped_text (characters width : Nat) : Nat :=
  min (text_bytes characters width) ((6 * chunk_characters characters + 2) * width)
def encoded_fragment (payload_bytes characters : Nat) : Nat :=
  min payload_bytes (6 * chunk_characters characters + 2)
def fragment_peak (payload_bytes characters width : Nat) : Nat :=
  payload_bytes + text_bytes characters width + 2 * source_slice characters width +
    2 * escaped_text characters width + encoded_fragment payload_bytes characters

/-- persistence_payload.py:135-154; four-argument max grouped left to right. -/
def image_snapshot_encoding_workspace (payload_bytes characters width : Nat) : Nat :=
  max (max (max (2 * text_bytes characters width)
    (text_bytes characters width + payload_bytes)) (2 * payload_bytes))
    (fragment_peak payload_bytes characters width)

/-- fact_output_content.py:14-21; fragment=6*c+2 is passed twice unchanged. -/
def _fact_digest_scratch (c width : Nat) : Nat :=
  let fragment := 6 * c + 2
  image_snapshot_encoding_workspace fragment fragment width

def record_buffer (characters : Nat) : Nat :=
  (characters / 32768 + 1) * 32768 * 4

/-- spot_observation_fact.py:73-84; text_and_encoded is its already-taken max. -/
def _csv_output_reservation (row_characters header_characters text_and_encoded header_encoded : Nat) : Nat :=
  let record := max (record_buffer row_characters) (record_buffer header_characters)
  2 * record + text_and_encoded + header_encoded + 3 + 8192

def ScratchBound (c width : Nat) : Prop :=
  c <= fact_chunk_characters ∧ 1 <= width ∧ width <= 4 →
    _fact_digest_scratch c width <= scratch_limit
instance (c width : Nat) : Decidable (ScratchBound c width) := by
  unfold ScratchBound; infer_instance

def CsvFloor (r h t e : Nat) : Prop := scratch_limit <= _csv_output_reservation r h t e
instance (r h t e : Nat) : Decidable (CsvFloor r h t e) := by
  unfold CsvFloor; infer_instance

def CsvBuffersCovered (r h t e : Nat) : Prop :=
  2 * record_buffer r + t + e + 3 + 8192 <= _csv_output_reservation r h t e ∧
  2 * record_buffer h + t + e + 3 + 8192 <= _csv_output_reservation r h t e
instance (r h t e : Nat) : Decidable (CsvBuffersCovered r h t e) := by
  unfold CsvBuffersCovered; infer_instance

-- Freeze all definitions and theorem types before replacing these proof stubs.
theorem scratch_bound (c width : Nat) (hc : c <= fact_chunk_characters)
    (hw1 : 1 <= width) (hw4 : width <= 4) :
    _fact_digest_scratch c width <= scratch_limit := by
  have hc' : c <= 2048 := hc
  have hf : 6 * c + 2 <= 12290 := by omega
  have ht : text_bytes (6 * c + 2) width <= 49160 := Nat.mul_le_mul hf hw4
  have hm : chunk_characters (6 * c + 2) <= 4096 := Nat.min_le_right _ _
  have hs : source_slice (6 * c + 2) width <= 16384 :=
    Nat.le_trans (Nat.min_le_right _ _) (Nat.mul_le_mul hm hw4)
  have he : escaped_text (6 * c + 2) width <= 49160 :=
    Nat.le_trans (Nat.min_le_left _ _) ht
  have hu : encoded_fragment (6 * c + 2) (6 * c + 2) <= 12290 :=
    Nat.le_trans (Nat.min_le_left _ _) hf
  unfold _fact_digest_scratch image_snapshot_encoding_workspace fragment_peak scratch_limit
  dsimp only
  omega

theorem actual_scratch_exact : _fact_digest_scratch fact_chunk_characters 4 = 204828 := by
  decide

theorem larger_window_exceeds : scratch_limit < _fact_digest_scratch 4096 4 := by
  decide

theorem csv_floor (r h t e : Nat) : CsvFloor r h t e := by
  have hr : 131072 <= record_buffer r := by
    unfold record_buffer
    omega
  unfold CsvFloor _csv_output_reservation scratch_limit
  dsimp only
  omega

theorem csv_buffers_covered (r h t e : Nat) : CsvBuffersCovered r h t e := by
  unfold CsvBuffersCovered _csv_output_reservation
  dsimp only
  omega

theorem csv_empty_exact : _csv_output_reservation 0 0 0 0 = 270339 := by
  decide

-- Enumerate every c through4097, including the valid-premise boundary and
-- larger excluded inputs. Only ScratchBound's explicit premises assert safety.
def boundedScratchInputs : List (Nat × Nat) :=
  (List.range (4096 + 2)).flatMap fun c => [1,2,3,4].map fun w => (c,w)
def badScratchInputs : List (Nat × Nat) :=
  boundedScratchInputs.filter fun (c,w) => !(decide (ScratchBound c w))
#eval badScratchInputs
#guard badScratchInputs.isEmpty
#guard boundedScratchInputs.length = 16392
#guard (boundedScratchInputs.filter fun (c,_) => c <= fact_chunk_characters).length = 8196
#guard boundedScratchInputs.any fun (c,w) => c=0 && w=1
#guard boundedScratchInputs.any fun (c,w) => c=2048 && w=4
#guard boundedScratchInputs.any fun (c,w) => c=2049 && w=4
#guard boundedScratchInputs.any fun (c,w) => c=4096 && w=4
#guard boundedScratchInputs.any fun (c,w) => c=4097 && w=4
#guard _fact_digest_scratch fact_chunk_characters 4 = 204828
#guard _fact_digest_scratch 4096 4 = 376860
#guard scratch_limit < _fact_digest_scratch 4096 4

-- 26 DISTINCT four-number profiles, first occurrence order from the supplied
-- csv-profiles.json (40 real row recipes are not40 unique arithmetic cases).
def csvVectorInputs : List (Nat × Nat × Nat × Nat) :=
  [(56,1149,3447,1149), (57,1149,3447,1149),
   (32767,1149,98301,1149), (32767,1149,163723,1149),
   (32767,1149,261912,1149), (32767,1149,392868,1149),
   (32768,1149,98304,1149), (32768,1149,163728,1149),
   (32768,1149,261920,1149), (32768,1149,392880,1149),
   (32769,1149,98307,1149), (32769,1149,163733,1149),
   (32769,1149,261928,1149), (32769,1149,392892,1149),
   (65535,1149,196605,1149), (65535,1149,327563,1149),
   (65535,1149,524056,1149), (65535,1149,786084,1149),
   (65536,1149,196608,1149), (65536,1149,327568,1149),
   (65536,1149,524064,1149), (65536,1149,786096,1149),
   (65537,1149,196611,1149), (65537,1149,327573,1149),
   (65537,1149,524072,1149), (65537,1149,786108,1149)]

def csvBoundaryCharacters : List Nat := [0,1,32767,32768,32769,65535,65536,65537]
def boundedCsvInputs : List (Nat × Nat × Nat × Nat) :=
  (csvBoundaryCharacters.flatMap fun r => csvBoundaryCharacters.flatMap fun h =>
    [0,1,8192].flatMap fun t => [0,1,1149].map fun e => (r,h,t,e)) ++ csvVectorInputs
def badCsvFloors : List (Nat × Nat × Nat × Nat) :=
  boundedCsvInputs.filter fun (r,h,t,e) => !(decide (CsvFloor r h t e))
def badCsvBuffers : List (Nat × Nat × Nat × Nat) :=
  boundedCsvInputs.filter fun (r,h,t,e) => !(decide (CsvBuffersCovered r h t e))
#eval badCsvFloors
#eval badCsvBuffers
#guard badCsvFloors.isEmpty
#guard badCsvBuffers.isEmpty
#guard boundedCsvInputs.length = 602
#guard csvVectorInputs.length = 26
#guard csvVectorInputs.eraseDups.length = 26
#guard boundedCsvInputs.any fun (r,h,t,e) => r=0 && h=0 && t=0 && e=0
#guard boundedCsvInputs.any fun (r,h,t,e) => r=32768 && h=0 && t=0 && e=0
#guard boundedCsvInputs.any fun (r,h,t,e) => r=0 && h=32768 && t=0 && e=0
#guard boundedCsvInputs.any fun (r,h,t,e) => r=65537 && h=65537 && t=8192 && e=1149
#guard _csv_output_reservation 0 0 0 0 = 270339

def scratchVectorInputs : List (Nat × Nat) :=
  [0,1,1023,1024,2047,2048,2049,4096].flatMap fun c =>
    [1,2,3,4].map fun w => (c,w)
#guard scratchVectorInputs.length = 32
#eval do
  for (c,w) in scratchVectorInputs do
    IO.println s!"SCRATCH|{c}|{w}|{_fact_digest_scratch c w}"
  for (r,h,t,e) in csvVectorInputs do
    IO.println s!"CSV|{r}|{h}|{t}|{e}|{_csv_output_reservation r h t e}"

end FactOutputDigestScratch

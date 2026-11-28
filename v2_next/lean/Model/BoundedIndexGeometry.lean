import Init.Data.Nat.Lemmas
import Init.Data.BitVec.Lemmas
import Init.Omega

/-!+Experimental verifier storage arithmetic, not a proof of TLC or filesystem IO.
Source: scripts/temperature-pair-verification/index-storage/BoundedIndexStorage.java,
pageOf, byteInPage, fileBytes, encode/decode and Shared.page.
Java loc/capacity are nonnegative signed32, field is 0 or1. Java widens slots to
signed64 BEFORE multiplication. BitVec64 models the bit pattern of Java long.
The active read buffer is allocated only after eviction; the separate1MiB zero
initialization scratch and Java object/OS/native memory are outside page payload.
Bounds: exhaustive locations0..1537 and both fields, plus actual Java boundary
vectors through Int.MAX_VALUE. Six signed64 codec vectors are printed for native
comparison. Whole proof/mutations budget600s, individual command120s. IO, cache
coherence, lookup/rehash, fairness, resource cleanup and model correctness are
not established by this arithmetic model.
-/
namespace BoundedIndexGeometry

set_option maxRecDepth 100000
set_option maxHeartbeats 4000000

def pageOf (loc : Nat) : Nat := loc / 512
def byteInPage (loc field : Nat) : Nat := loc % 512 * 16 + field * 8
def fileBytes (slots : Nat) : Nat := slots * 16
def encode (value : BitVec 64) : BitVec 64 := ~~~value
def decode (value : BitVec 64) : BitVec 64 := ~~~value
def allocationPayload (cached : Nat) : Nat :=
  ((if cached = 8192 then cached - 1 else cached) + 1) * 8192

theorem reconstruct_address (loc field : Nat) :
    pageOf loc * 8192 + byteInPage loc field = loc * 16 + field * 8 := by
  unfold pageOf byteInPage
  omega

theorem word_within_page (loc field : Nat) (hf : field < 2) :
    byteInPage loc field + 8 ≤ 8192 := by
  unfold byteInPage
  omega

theorem fields_disjoint (loc : Nat) : byteInPage loc 0 + 8 ≤ byteInPage loc 1 := by
  unfold byteInPage
  omega

theorem word_within_file (loc field capacity : Nat) (hi : loc < capacity) (hf : field < 2) :
    pageOf loc * 8192 + byteInPage loc field + 8 ≤ fileBytes capacity := by
  rw [reconstruct_address]
  unfold fileBytes
  omega

theorem file_size_fits_long (capacity : Nat) (hc : capacity ≤ 2147483647) :
    fileBytes capacity ≤ 34359738352 ∧ fileBytes capacity < 9223372036854775808 := by
  unfold fileBytes
  omega

theorem next_length_fits_int (length : Nat) (hl : length ≤ 1073741823) :
    2 * length + 1 ≤ 2147483647 := by
  omega

theorem allocation_within_global_payload (cached : Nat) (hc : cached ≤ 8192) :
    allocationPayload cached ≤ 67108864 := by
  unfold allocationPayload
  split <;> omega

theorem codec_roundtrip (value : BitVec 64) : decode (encode value) = value := by
  simp [decode, encode]

theorem zero_is_empty : decode 0 = BitVec.allOnes 64 := by
  simp [decode]

theorem empty_encodes_zero : encode (BitVec.allOnes 64) = 0 := by
  simp [encode]

theorem signed_roundtrip (value : Int)
    (lo : -9223372036854775808 ≤ value) (hi : value < 9223372036854775808) :
    (decode (encode (BitVec.ofInt 64 value))).toInt = value := by
  rw [codec_roundtrip]
  exact BitVec.toInt_ofInt_eq_self (by decide) lo hi

def geometryBad : List (Nat × Nat) :=
  ((List.range 1538).flatMap fun loc => [0, 1].map fun field => (loc, field)).filter fun (loc, field) =>
    !(decide (pageOf loc * 8192 + byteInPage loc field = loc * 16 + field * 8)
      && decide (byteInPage loc field + 8 ≤ 8192))

def allocationBad : List Nat := (List.range 8193).filter fun cached =>
  !(decide (allocationPayload cached ≤ 67108864))

def locations : List Nat := [0, 1, 511, 512, 513, 134217727, 134217728, 2147483646, 2147483647]
def geometryVectors : List (Nat × Nat × Nat × Nat) := locations.flatMap fun loc =>
  [0, 1].map fun field => (loc, field, pageOf loc, byteInPage loc field)
def signedInputs : List Int := [-9223372036854775808, -42, -1, 0, 1, 9223372036854775807]
def codecVectors : List (Int × Int) := signedInputs.map fun n =>
  (n, (encode (BitVec.ofInt 64 n)).toInt)

#eval geometryBad
#eval allocationBad
#guard geometryBad = []
#guard allocationBad = []
#guard geometryVectors.length = 18
#guard (511, 1, 0, 8184) ∈ geometryVectors
#guard (512, 0, 1, 0) ∈ geometryVectors
#guard (513, 1, 1, 24) ∈ geometryVectors
#guard allocationPayload 8192 = 67108864
#guard allocationPayload 0 = 8192
#eval geometryVectors
#eval codecVectors

end BoundedIndexGeometry

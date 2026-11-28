import Init.Data.Nat.Lemmas
import Init.Omega
/-!
Source: backend/FacilityData/persistence_payload.py prepare_json_payload and
backend/FacilityData/drivers/spot_api.py image admission/decode reservation.
Matched source: text_copies guards/recursion at persistence_payload.py94-204;
spot_api.py reserve757-790, worker963ff/decode1053-1084, pool1223-1235,
admission1836ff/publication1940-1971 and terminal refund1126-1138.
Source bodies were reread after the parent implementation's final patch.
Python nonnegative arbitrary precision ints map to Nat. Negative quota and
nonpositive text_copies are rejected before these arithmetic operations.
Assume JSON bytes and characters are >= builtin str length+2, width>=1.
The two decoder text buffers are bounded by 2*preflightCharacters*width.
Only one image writer decodes at a time. Each accepted unfinished event remains
in the decode-demand map through retries. Reader/probe workspace keeps its full
independent charge. Only nonescaping image_fact_append_byte_limit scopes on the
actual registered writer thread may reuse unused pool capacity. Borrowed space
is bounded by pool minus retained decoder content minus existing borrowing;
its reservation is released before the enclosing capture can finish.
Those borrowing bounds, caller identity and nonescaping lifetimes are explicit
protocol assumptions here: this scalar model does not prove the borrow/clamp,
return or alias-clearing implementation. Protocol/native checks cover them.
Serialization credits are included in charged, and serial<=charged; publication
clears producer aliases under the lock before the worker can reclaim capacity.
In the prepare-capacity lemma, bytes denotes the same preflight-bound scalar
used in its admission premise; it does not prove a spaced JSON bound equals
compact wire size. The pool is the largest demand, not a sum or RSS bound.
Decoder/JSON internals, timing, concurrency/cleanup, file writes and arbitrary
str subclasses are not proved here. TLA/native checks are separate evidence.
-/
namespace ImageDecodeBudget

def jsonBudget (bytes chars width copies : Nat) : Nat := bytes + copies * (chars * width)
def earlyReject (n copies limit : Nat) : Bool := decide ((copies + 1) * (n + 2) > limit)
def unicodeReject (n copies width limit : Nat) : Bool :=
  decide ((1 + copies * width) * (n + 2) > limit)
def finalReject (bytes chars width copies limit : Nat) : Bool :=
  decide (jsonBudget bytes chars width copies > limit)

def decodePool (a b : Nat) : Nat := max a b
def poolDelta (pool demand : Nat) : Nat := max pool demand - pool
def admissionIncrement (bytes pool demand : Nat) : Nat := bytes + poolDelta pool demand
def prepareCapacity (free pool : Nat) : Nat := free + pool
def publishCharge (charged serial bytes pool demand : Nat) : Nat :=
  charged - serial + admissionIncrement bytes pool demand
def publishAllowed (charged serial bytes pool demand capacity : Nat) : Bool :=
  decide (publishCharge charged serial bytes pool demand <= capacity)
def admissionFits (bytes pool demand free : Nat) : Bool :=
  decide (admissionIncrement bytes pool demand <= free)
def shrinkRefund (old new : Nat) : Nat := old - new

theorem early_lower_bound (n bytes chars width copies : Nat)
    (hb : n + 2 <= bytes) (hc : n + 2 <= chars) (hw : 1 <= width) :
    (copies + 1) * (n + 2) <= jsonBudget bytes chars width copies := by
  have hm := Nat.mul_le_mul hc hw
  simp only [Nat.mul_one] at hm
  have hm' := Nat.mul_le_mul_left copies hm
  unfold jsonBudget
  rw [Nat.add_mul]
  simp only [Nat.one_mul]
  omega

theorem early_no_false_rejection (n bytes chars width copies limit : Nat)
    (hb : n + 2 <= bytes) (hc : n + 2 <= chars) (hw : 1 <= width)
    (fits : jsonBudget bytes chars width copies <= limit) :
    earlyReject n copies limit = false := by
  have h := early_lower_bound n bytes chars width copies hb hc hw
  simp only [earlyReject, decide_eq_false_iff_not]
  omega

theorem unicode_lower_bound (n bytes chars width copies : Nat)
    (hb : n + 2 <= bytes) (hc : n + 2 <= chars) :
    (1 + copies * width) * (n + 2) <= jsonBudget bytes chars width copies := by
  have hm : (copies * width) * (n + 2) <= copies * (chars * width) := by
    simpa only [Nat.mul_assoc, Nat.mul_left_comm, Nat.mul_comm] using
      Nat.mul_le_mul_left (copies * width) hc
  unfold jsonBudget
  rw [Nat.add_mul]
  simp only [Nat.one_mul]
  omega

theorem unicode_no_false_rejection (n bytes chars width copies limit : Nat)
    (hb : n + 2 <= bytes) (hc : n + 2 <= chars)
    (fits : jsonBudget bytes chars width copies <= limit) :
    unicodeReject n copies width limit = false := by
  have h := unicode_lower_bound n bytes chars width copies hb hc
  simp only [unicodeReject, decide_eq_false_iff_not]
  omega

theorem exact_budget_allowed (bytes chars width copies : Nat) :
    finalReject bytes chars width copies (jsonBudget bytes chars width copies) = false := by
  simp [finalReject]

theorem shortage_rejected (bytes chars width copies : Nat)
    (positive : 0 < jsonBudget bytes chars width copies) :
    finalReject bytes chars width copies (jsonBudget bytes chars width copies - 1) = true := by
  have h : jsonBudget bytes chars width copies > jsonBudget bytes chars width copies - 1 := by omega
  simpa [finalReject] using h

theorem pool_delta_conservation (pool demand : Nat) :
    pool + poolDelta pool demand = max pool demand := by
  unfold poolDelta
  omega

theorem incremental_charge (bytes pool demand : Nat) :
    admissionIncrement bytes pool demand + pool = bytes + max pool demand := by
  unfold admissionIncrement poolDelta
  omega

theorem prepare_check_necessary (bytes pool demand free : Nat)
    (fits : admissionIncrement bytes pool demand <= free) :
    bytes + demand <= prepareCapacity free pool := by
  unfold admissionIncrement poolDelta prepareCapacity at *
  omega

theorem existing_pool_reused (bytes pool demand : Nat) (covered : demand <= pool) :
    admissionIncrement bytes pool demand = bytes := by
  unfold admissionIncrement poolDelta
  omega

theorem current_decoder_covered_left (a b : Nat) : a <= decodePool a b := by
  exact Nat.le_max_left a b

theorem current_decoder_covered_right (a b : Nat) : b <= decodePool a b := by
  exact Nat.le_max_right a b

theorem single_pool_not_sum (a b : Nat) :
    decodePool a b = max a b /\ decodePool a b <= a + b := by
  unfold decodePool
  constructor
  · rfl
  · omega

theorem publication_conservation (charged serial bytes pool demand : Nat)
    (owned : serial <= charged) :
    publishCharge charged serial bytes pool demand + serial + pool =
      charged + bytes + max pool demand := by
  unfold publishCharge admissionIncrement poolDelta
  omega

theorem allowed_publication_within_capacity (charged serial bytes pool demand capacity : Nat)
    (allowed : publishAllowed charged serial bytes pool demand capacity = true) :
    publishCharge charged serial bytes pool demand <= capacity := by
  simpa [publishAllowed] using allowed

theorem shrink_conservation (old new : Nat) (shrinking : new <= old) :
    new + shrinkRefund old new = old := by
  unfold shrinkRefund
  omega

-- Three real JSON string families: ASCII, Hangul/BMP and non-BMP characters.
def stringBytes (n width : Nat) : Nat := (if width = 1 then 1 else if width = 2 then 3 else 4) * n + 2
def JsonInvariant (n width copies limit : Nat) : Prop :=
  let b := stringBytes n width
  let c := n + 2
  jsonBudget b c width copies = b + copies * (c * width) /\
  (jsonBudget b c width copies <= limit -> earlyReject n copies limit = false) /\
  (jsonBudget b c width copies <= limit -> unicodeReject n copies width limit = false) /\
  finalReject b c width copies limit = decide (b + copies * (c * width) > limit)
instance (n width copies limit : Nat) : Decidable (JsonInvariant n width copies limit) := by
  unfold JsonInvariant; infer_instance

def jsonInputs : List (Nat × Nat × Nat × Nat) :=
  (List.range 9).flatMap fun n => [1,2,4].flatMap fun width => [1,2].flatMap fun copies =>
    (List.range (stringBytes n width + copies * ((n+2) * width) + 2)).map fun limit => (n,width,copies,limit)
def badJson := jsonInputs.filter fun (n,w,c,q) => !(decide (JsonInvariant n w c q))
def badEarly := jsonInputs.filter fun (n,_w,c,q) => earlyReject n c q != decide ((c+1)*(n+2)>q)
def badUnicode := jsonInputs.filter fun (n,w,c,q) => unicodeReject n c w q != decide ((1+c*w)*(n+2)>q)
#eval badEarly
#eval badUnicode
#guard badEarly.isEmpty
#guard badUnicode.isEmpty
#eval badJson
#guard badJson.isEmpty
#guard jsonInputs.any fun (n,w,c,q) => n=0 && w=1 && c=2 && q=6
#guard jsonInputs.any fun (n,w,c,q) => n=8 && w=4 && c=2 && q=113
#guard jsonInputs.any fun (n,w,c,q) => n=8 && w=4 && c=2 && q=114
#guard jsonInputs.any fun (n,w,c,q) => n=8 && w=4 && c=2 && q=115

def PoolInvariant (bytes pool demand free : Nat) : Prop :=
  pool + poolDelta pool demand = max pool demand /\
  admissionIncrement bytes pool demand = bytes + (max pool demand - pool) /\
  decodePool pool demand = max pool demand /\
  (admissionFits bytes pool demand free = true -> bytes+demand <= prepareCapacity free pool)
instance (bytes pool demand free : Nat) : Decidable (PoolInvariant bytes pool demand free) := by
  unfold PoolInvariant; infer_instance
def poolInputs : List (Nat × Nat × Nat × Nat) :=
  (List.range 7).flatMap fun b => (List.range 9).flatMap fun p =>
    (List.range 9).flatMap fun d => (List.range 21).map fun f => (b,p,d,f)
def badPools := poolInputs.filter fun (b,p,d,f) => !(decide (PoolInvariant b p d f))
#eval badPools
#guard badPools.isEmpty
#guard poolInputs.any fun (b,p,d,f) => b=4 && p=0 && d=8 && f=12
#guard poolInputs.any fun (b,p,d,f) => b=4 && p=8 && d=3 && f=4
#guard poolInputs.any fun (b,p,d,f) => b=4 && p=3 && d=8 && f=8
#guard poolInputs.any fun (b,p,d,f) => b=4 && p=3 && d=8 && f=9

def jsonVectorInputs : List (Nat × Nat × Nat) :=
  [(0,1,1),(0,1,2),(31,2,2),(129,4,2),(65536,1,1),(52428800,1,2)]
def jsonVectors := jsonVectorInputs.flatMap fun (n,w,c) =>
  let b := stringBytes n w
  let total := jsonBudget b (n+2) w c
  [total-1,total,total+1].map fun q => (n,w,c,q)
#guard jsonVectors.length = 18
#eval jsonVectors.forM fun (n,w,c,q) =>
  IO.println s!"JSON_VECTOR N={n} WIDTH={w} COPIES={c} LIMIT={q} REJECT={finalReject (stringBytes n w) (n+2) w c q} EARLY={earlyReject n c q}"
def poolVectors : List (Nat × Nat × Nat × Nat) :=
  [(4,0,8,11),(4,0,8,12),(4,0,8,13),
   (4,16,8,3),(4,16,8,4),(4,16,8,5),
   (4,3,8,8),(4,3,8,9),(4,3,8,10),
   (0,0,0,0),(52428800,0,104857600,134217728),
   (1048576,67108864,33554432,1048576)]
#guard poolVectors.length = 12
#eval poolVectors.forM fun (b,p,d,f) =>
  IO.println s!"POOL_VECTOR BYTES={b} POOL={p} DEMAND={d} FREE={f} DELTA={poolDelta p d} INCREMENT={admissionIncrement b p d} ALLOWED={admissionFits b p d f}"

end ImageDecodeBudget

/-!
Source: backend/FacilityData/spot_observation_queue.py:53-67, read the entire
file before modelling. Exact pure helpers _fact_decode_capacity,
_fact_decode_transfer_total and _fact_decode_loan. Runtime integration is a
separate protocol/native check. Python unbounded nonnegative ints map to Nat;
Nat subtraction matches max(0, Python subtraction). Transfer additionally names
the real caller invariant encoding <= pending. Full ledger replacement names
encoding+oldCapacity <= pending. Decode peak replacement names retained<=peak
and borrowed=0, because serial decode begins only after loans have returned.
No axiom asserts these caller invariants: every use is a theorem hypothesis.
Claims are a list of demanded byte counts (tokens and ownership are in TLC).
Outstanding loans remain in the capacity floor even after the last claim leaves.
This is arithmetic only: not JSON bounds, object/allocator/RSS, callback aliases,
cleanup timing, thread ownership, rejection reason order or performance.
Bounded search uses scalars 0..6 and claims length 0..2; proofs cover all Nat.
64MiB/16MiB and 2^63 vectors contain byte counts without payload allocation.
-/
namespace FactDecodeCapacityBounds

def claimMax : List Nat → Nat
  | [] => 0
  | d :: rest => max d (claimMax rest)

/-- Python source53-55: max(max(claims,default=0),retained+borrowed). -/
def _fact_decode_capacity (claims : List Nat) (retained borrowed : Nat) : Nat :=
  max (claimMax claims) (retained + borrowed)

/-- Python source58-62; caller invariant pending>=encoding is explicit below. -/
def _fact_decode_transfer_total (pending encoding payload required capacity : Nat) : Nat :=
  pending - encoding + payload + (required - capacity)

/-- Python source65-67: left-associated saturated subtraction is identical. -/
def _fact_decode_loan (size capacity retained borrowed : Nat) : Nat × Nat :=
  let loan := min size (capacity - retained - borrowed)
  (loan, size - loan)

def accepts (pending encoding payload required capacity limit : Nat) : Prop :=
  _fact_decode_transfer_total pending encoding payload required capacity ≤ limit
instance (p e s d c l : Nat) : Decidable (accepts p e s d c l) := by
  unfold accepts; infer_instance

structure CapacityInput where
  claims : List Nat
  retained : Nat
  borrowed : Nat
  demand : Nat
deriving Repr

def claimSets : List (List Nat) :=
  [[]] ++ (List.range 7).map (fun d => [d]) ++
    (List.range 7).flatMap (fun a => (List.range 7).map fun b => [a,b])
def capacityInputs : List CapacityInput :=
  claimSets.flatMap fun claims => (List.range 7).flatMap fun r =>
    (List.range 7).flatMap fun b => (List.range 7).map fun d => ⟨claims,r,b,d⟩
def CapacityGood (x : CapacityInput) : Prop :=
  let c := _fact_decode_capacity x.claims x.retained x.borrowed
  let next := _fact_decode_capacity (x.demand::x.claims) x.retained x.borrowed
  (∀ d ∈ x.claims, d ≤ c) ∧ x.retained+x.borrowed ≤ c ∧
  _fact_decode_capacity [] x.retained x.borrowed = x.retained+x.borrowed ∧
  next = max c x.demand ∧ next-c = x.demand-c ∧
  3+c+(x.demand-c) = 3+next ∧ c ≤ next ∧
  (x.retained ≤ x.demand →
    _fact_decode_capacity x.claims x.retained 0 ≤ _fact_decode_capacity (x.demand::x.claims) 0 0) ∧
  (c = 0 → x.borrowed = 0)
instance (x : CapacityInput) : Decidable (CapacityGood x) := by
  unfold CapacityGood; infer_instance
def LoanGood (x : CapacityInput) : Prop :=
  let c := _fact_decode_capacity x.claims x.retained x.borrowed
  let loan := (_fact_decode_loan x.demand c x.retained x.borrowed).1
  let charged := (_fact_decode_loan x.demand c x.retained x.borrowed).2
  loan+charged = x.demand ∧ loan ≤ c-x.retained-x.borrowed ∧ loan ≤ x.demand ∧
  x.retained+x.borrowed+loan ≤ c ∧ x.retained+x.borrowed+x.demand ≤ c+charged ∧
  _fact_decode_capacity x.claims x.retained (x.borrowed+loan) = c ∧
  x.retained+x.borrowed+loan ≤ _fact_decode_capacity [] x.retained (x.borrowed+loan) ∧
  _fact_decode_capacity x.claims x.retained (x.borrowed-x.demand) ≤ c
instance (x : CapacityInput) : Decidable (LoanGood x) := by unfold LoanGood; infer_instance
def badCapacity : List CapacityInput := capacityInputs.filter fun x => !decide (CapacityGood x)
def badLoans : List CapacityInput := capacityInputs.filter fun x => !decide (LoanGood x)

structure TransferInput where
  pending : Nat
  encoding : Nat
  payload : Nat
  required : Nat
  capacity : Nat
deriving Repr
def transferInputs : List TransferInput :=
  (List.range 7).flatMap fun p => (List.range 7).flatMap fun e =>
    (List.range 7).flatMap fun s => (List.range 7).flatMap fun d =>
      (List.range 7).map fun c => ⟨p,e,s,d,c⟩
def TransferGood (x : TransferInput) : Prop :=
  let t := _fact_decode_transfer_total x.pending x.encoding x.payload x.required x.capacity
  x.encoding ≤ x.pending →
  (t : Int) = (x.pending : Int)-x.encoding+x.payload+max 0 ((x.required : Int)-x.capacity) ∧
  t+x.encoding+x.capacity = x.pending+x.payload+max x.capacity x.required ∧
  (x.encoding+x.capacity ≤ x.pending →
    t = x.pending-x.encoding-x.capacity+x.payload+max x.capacity x.required) ∧
  (∀ limit ∈ [t-1,t,t+1],
    (accepts x.pending x.encoding x.payload x.required x.capacity limit ↔
      x.pending+x.payload+max x.capacity x.required ≤ limit+x.encoding+x.capacity)) ∧
  accepts x.pending x.encoding x.payload x.required x.capacity t ∧
  accepts x.pending x.encoding x.payload x.required x.capacity (t+1) ∧
  (0<t → ¬accepts x.pending x.encoding x.payload x.required x.capacity (t-1))
instance (x : TransferInput) : Decidable (TransferGood x) := by unfold TransferGood; infer_instance
def badTransfers : List TransferInput := transferInputs.filter fun x => !decide (TransferGood x)

-- Bounded checks run before proof construction; no theorem supplies these checks.
#eval (badCapacity.length, badLoans.length, badTransfers.length)
#guard badCapacity.isEmpty
#guard badLoans.isEmpty
#guard badTransfers.isEmpty
#guard capacityInputs.length = 19551
#guard transferInputs.length = 16807
-- Nonvacuous algebraic reach trace from empty owner: add two claims, loan,
-- remove both claims while loan lives, then return the loan to empty capacity.
def reachTrace : List (List Nat × Nat × Nat) :=
  let initial : List Nat := []
  let claims := 6::3::initial
  let loan := (_fact_decode_loan 2 (_fact_decode_capacity claims 0 0) 0 0).1
  [(initial,0,0),(3::initial,0,0),(claims,0,0),
    (claims,0,loan),([3],0,loan),([],0,loan),([],0,loan-loan)]
#guard reachTrace.head? = some ([],0,0)
#guard reachTrace.any fun (claims,r,b) => claims==[6,3] && r==0 && b==2
#guard reachTrace.any fun (claims,r,b) => claims==[] && b==2 && _fact_decode_capacity claims r b==2
#guard reachTrace.getLast? = some ([],0,0)
#guard capacityInputs.any fun x => x.claims==[] && x.retained==3 && x.borrowed==2
#guard capacityInputs.any fun x => x.claims==[6,3] && x.retained==1 && x.borrowed==2 && x.demand==6
#guard transferInputs.any fun x => x.pending==6 && x.encoding==6 && x.required==6 && x.capacity==0

theorem claim_covered (claims : List Nat) (r b d : Nat) (h : d ∈ claims) :
    d ≤ _fact_decode_capacity claims r b := by
  induction claims with
  | nil => simp at h
  | cons a rest ih =>
    simp only [List.mem_cons] at h
    rcases h with h | h
    · subst d
      simp only [_fact_decode_capacity, claimMax]
      omega
    · have ht := ih h
      simp only [_fact_decode_capacity, claimMax] at *
      omega
theorem floor_covered (claims : List Nat) (r b : Nat) :
    r+b ≤ _fact_decode_capacity claims r b := by
  unfold _fact_decode_capacity
  omega
theorem empty_claims_keep_loans (r b : Nat) :
    _fact_decode_capacity [] r b = r+b := by
  simp [_fact_decode_capacity, claimMax]
theorem add_claim_max (claims : List Nat) (r b d : Nat) :
    _fact_decode_capacity (d::claims) r b = max (_fact_decode_capacity claims r b) d := by
  simp only [_fact_decode_capacity, claimMax]
  omega
theorem add_claim_delta (claims : List Nat) (r b d : Nat) :
    _fact_decode_capacity (d::claims) r b - _fact_decode_capacity claims r b =
      d - _fact_decode_capacity claims r b := by
  rw [add_claim_max]
  omega
theorem shared_sum_charge (other : Nat) (claims : List Nat) (r b d : Nat) :
    other + _fact_decode_capacity claims r b + (d - _fact_decode_capacity claims r b) =
      other + _fact_decode_capacity (d::claims) r b := by
  rw [add_claim_max]
  omega
/-- Source invariant: no outstanding borrowed scopes when serial decode begins. -/
theorem replace_peak_shrinks (claims : List Nat) (peak retained borrowed : Nat)
    (hretained : retained ≤ peak) (hborrowed : borrowed = 0) :
    _fact_decode_capacity claims retained borrowed ≤ _fact_decode_capacity (peak::claims) 0 borrowed := by
  simp only [_fact_decode_capacity, claimMax, hborrowed]
  omega
theorem remove_claim_shrinks (claims : List Nat) (r b d : Nat) :
    _fact_decode_capacity claims r b ≤ _fact_decode_capacity (d::claims) r b := by
  rw [add_claim_max]
  omega
theorem remove_claim_covers (claims : List Nat) (r b d : Nat) (h : d ∈ claims) :
    d ≤ _fact_decode_capacity claims r b ∧ r+b ≤ _fact_decode_capacity claims r b := by
  exact ⟨claim_covered claims r b d h, floor_covered claims r b⟩
theorem zero_capacity_no_loan (claims : List Nat) (r b : Nat)
    (h : _fact_decode_capacity claims r b = 0) : b = 0 := by
  have hf := floor_covered claims r b
  omega
theorem transfer_int_exact (p e s d c : Nat) (hencoding : e ≤ p) :
    (_fact_decode_transfer_total p e s d c : Int) =
      (p : Int) - e + s + max 0 ((d : Int) - c) := by
  unfold _fact_decode_transfer_total
  omega
theorem transfer_ledger (p e s d c : Nat) (hencoding : e ≤ p) :
    _fact_decode_transfer_total p e s d c + e + c = p+s+max c d := by
  unfold _fact_decode_transfer_total
  omega
/-- Source invariant: pending includes this owner's old capacity and workspace. -/
theorem transfer_replace_capacity (p e s d c : Nat) (hledger : e+c ≤ p) :
    _fact_decode_transfer_total p e s d c = p-e-c+s+max c d := by
  unfold _fact_decode_transfer_total
  omega
theorem transfer_acceptance_exact (p e s d c limit : Nat) (hencoding : e ≤ p) :
    accepts p e s d c limit ↔ p+s+max c d ≤ limit+e+c := by
  have ht := transfer_ledger p e s d c hencoding
  unfold accepts
  omega
theorem transfer_refusal_exact (p e s d c limit : Nat) (hencoding : e ≤ p) :
    ¬ accepts p e s d c limit ↔ limit+e+c < p+s+max c d := by
  rw [transfer_acceptance_exact p e s d c limit hencoding]
  omega
theorem loan_conserved (size c r b : Nat) :
    (_fact_decode_loan size c r b).1 + (_fact_decode_loan size c r b).2 = size := by
  simp only [_fact_decode_loan]
  omega
theorem loan_free_bound (size c r b : Nat) :
    (_fact_decode_loan size c r b).1 ≤ c-r-b ∧ (_fact_decode_loan size c r b).1 ≤ size := by
  simp only [_fact_decode_loan]
  omega
theorem loan_backed (size c r b : Nat) (hfloor : r+b ≤ c) :
    r+b+(_fact_decode_loan size c r b).1 ≤ c := by
  simp only [_fact_decode_loan]
  omega
theorem loan_full_content_backed (size c r b : Nat) (hfloor : r+b ≤ c) :
    r+b+size ≤ c+(_fact_decode_loan size c r b).2 := by
  simp only [_fact_decode_loan]
  omega
theorem loan_capacity_stable (claims : List Nat) (size r b : Nat) :
    let c := _fact_decode_capacity claims r b
    _fact_decode_capacity claims r (b+(_fact_decode_loan size c r b).1) = c := by
  dsimp
  simp only [_fact_decode_capacity, _fact_decode_loan]
  omega
theorem loan_survives_remove (claims : List Nat) (size r b : Nat) :
    let loan := (_fact_decode_loan size (_fact_decode_capacity claims r b) r b).1
    r+b+loan ≤ _fact_decode_capacity [] r (b+loan) := by
  dsimp
  simp only [_fact_decode_capacity, claimMax]
  omega
theorem loan_return_shrinks (claims : List Nat) (r b returned : Nat) :
    _fact_decode_capacity claims r (b-returned) ≤ _fact_decode_capacity claims r b := by
  unfold _fact_decode_capacity
  omega

/-- JSON Lines contain exact integer byte counts; no payload is allocated. -/
def renderNats (xs : List Nat) : String :=
  "[" ++ String.intercalate "," (xs.map toString) ++ "]"
def natField (key : String) (value : Nat) : String :=
  "\"" ++ key ++ "\":" ++ toString value
def capacityVectorInputs : List (List Nat × Nat × Nat) := [
  ([],0,0),([0],0,0),([],3,2),([6,3],0,0),([6,3],1,2),
  ([3],1,2),([],1,2),([],1,0),([],0,2),([6,3],2,0),
  ([3,2],2,0),([2],2,0),([],2,0),([2,3,6],1,2),
  ([6,6,3],0,0),([3,6],4,3),([6,3],4,2),([6,3],4,3),
  ([16777216,4194304],0,0),([4194304],2097152,1048576),
  ([],2097152,1048576),([67108864,16777216],1,2),
  ([9223372036854775808,16777216],3,2),
  ([],9223372036854775808,9223372036854775808),
  ([18446744073709551616],9223372036854775808,9223372036854775809)]
def transferVectorInputs : List TransferInput := [
  ⟨0,0,0,0,0⟩,⟨6,6,2,4,0⟩,⟨6,0,2,6,6⟩,⟨6,0,2,3,6⟩,
  ⟨6,2,1,6,4⟩,⟨6,2,1,4,4⟩,⟨6,2,1,3,4⟩,⟨5,5,0,0,0⟩,
  ⟨4,4,2,4,0⟩,⟨6,4,2,4,2⟩,⟨7,4,2,4,2⟩,⟨6,0,0,0,6⟩,
  ⟨16777216,4194304,4194304,8388608,8388608⟩,
  ⟨16777216,4194304,4194305,8388608,8388608⟩,
  ⟨16777216,4194304,4194303,8388608,8388608⟩,
  ⟨16777216,4194304,2097152,8388608,4194304⟩,
  ⟨16777216,8388608,4194304,8388608,4194304⟩,
  ⟨67108864,16777216,8388608,16777216,16777216⟩,
  ⟨9223372036854775808,16777216,67108864,67108864,16777216⟩,
  ⟨18446744073709551616,9223372036854775808,9223372036854775809,
    18446744073709551616,9223372036854775808⟩]
def loanVectorInputs : List (Nat × Nat × Nat × Nat) := [
  (0,0,0,0),(1,0,0,0),(0,6,1,2),(1,6,1,2),(2,6,1,2),(3,6,1,2),
  (4,6,1,2),(6,6,0,0),(7,6,0,0),(2,6,3,2),(2,6,3,3),
  (2,6,4,3),(2,2,0,2),(2,0,0,2),(2,6,2,0),(2,6,2,2),
  (2,6,2,4),(2,6,0,0),(16777216,16777216,0,0),
  (16777217,16777216,0,0),(67108864,16777216,4194304,2097152),
  (16777216,67108864,16777216,16777216),
  (9223372036854775808,9223372036854775808,1,2),
  (18446744073709551616,18446744073709551616,9223372036854775808,0),
  (18446744073709551617,18446744073709551616,9223372036854775808,
    9223372036854775809)]
def emitCapacityVector (input : List Nat × Nat × Nat) : IO Unit := do
  let (claims,r,b) := input
  IO.println ("{" ++ String.intercalate "," [
    "\"kind\":\"fact_decode_capacity\"","\"claims\":" ++ renderNats claims,
    natField "retained" r,natField "borrowed" b,
    natField "expected" (_fact_decode_capacity claims r b)] ++ "}")
def emitTransferVectors (x : TransferInput) : IO Unit := do
  let total := _fact_decode_transfer_total x.pending x.encoding x.payload x.required x.capacity
  for limit in [total-1,total,total+1,16777216] do
    IO.println ("{" ++ String.intercalate "," [
      "\"kind\":\"fact_decode_transfer_total\"",natField "pending" x.pending,
      natField "encoding" x.encoding,natField "payload" x.payload,
      natField "required" x.required,natField "capacity" x.capacity,
      natField "expected" total,natField "limit" limit,
      "\"accepted\":" ++ toString (decide (accepts x.pending x.encoding x.payload x.required x.capacity limit))] ++ "}")
def emitLoanVector (input : Nat × Nat × Nat × Nat) : IO Unit := do
  let (size,c,r,b) := input
  let (loan,charged) := _fact_decode_loan size c r b
  IO.println ("{" ++ String.intercalate "," [
    "\"kind\":\"fact_decode_loan\"",natField "size" size,natField "capacity" c,
    natField "retained" r,natField "borrowed" b,
    "\"expected\":" ++ renderNats [loan,charged]] ++ "}")

#guard capacityVectorInputs.length = 25
#guard transferVectorInputs.length = 20
#guard loanVectorInputs.length = 25
#guard capacityVectorInputs.any fun (claims,r,b) => claims==[] && r==3 && b==2
#guard capacityVectorInputs.any fun (claims,r,b) => claims==[6,3] && r==4 && b==3
#guard transferVectorInputs.all fun x => x.encoding+x.capacity ≤ x.pending
#guard transferVectorInputs.any fun x =>
  _fact_decode_transfer_total x.pending x.encoding x.payload x.required x.capacity == 16777216
#guard loanVectorInputs.any fun (size,c,r,b) => size==2 && c==6 && r==2 && b==2
#guard capacityVectorInputs.any fun (claims,r,b) =>
  _fact_decode_capacity claims r b > 18446744073709551616
#eval do
  IO.println s!"FACT_DECODE_VECTOR_COUNT {capacityVectorInputs.length + 4*transferVectorInputs.length + loanVectorInputs.length}"
  capacityVectorInputs.forM emitCapacityVector
  transferVectorInputs.forM emitTransferVectors
  loanVectorInputs.forM emitLoanVector

end FactDecodeCapacityBounds

/-!
Source: backend/version.py (all 181 lines read): reader108-158, W125,
unbuffered bounded read135, exact-size check136 before decode138/JSON139,
validated ASCII commit146, source cleanup154-158. Validation41-47 is a contract.
repository.py: aggregate check/add/subtract967-982; callback2115-2117;
entire _write_v2_sidecar2188-2624 read, output40 admitted2227 before resolve2228,
null output release2230, root/chained-frame cleanup2604-2616, release2624.
Nonnegative arbitrary-precision Python ints map to Nat; no overflow premise.
Ledger hypotheses for r=n+1: raw<=r, decoded<=4r, parsed<=4r,
temporary/diagnostic margin<=4r+512, returned validated ASCII result<=40.
The result is shared, not copied per metadata field. Other payloads have their
own independently live credits, including any retained serialization credit.
These are capacity hypotheses, NOT proofs of CPython JSON/UTF-8/regex semantics,
C allocations, object/path/container overhead, RSS, parser error text maxima,
same-size replacement, foreign aliases, arbitrary exception args, OOM/BaseException.
The parse gate summarizes admission AND exact size, not temporal execution proof.
Lifetime/order and early release on null result belong to the protocol model.
Dev Git subprocess output and unbudgeted import/offline aggregate accounting are
excluded. Huge vectors are arithmetic-only, not feasible allocation requests.
-/
namespace BundledProvenanceBudget

def readCapacity (n : Nat) : Nat := n+1
/-- backend/version.py125 source workspace only. -/
def read_bundled_git_commit (n : Nat) : Nat := 13 * (n+1) + 512
/-- repository.py2227 caller-owned retained ASCII result capacity. -/
def resultCredit : Nat := 40
def combinedReservation (n other : Nat) : Nat := other + read_bundled_git_commit n + resultCredit
def sizeAccepted (n observed : Nat) : Bool := observed == n
def parseAllowed (n observed : Nat) (admission : Bool) : Bool := admission && sizeAccepted n observed
def perCallAccepted (n limit : Nat) : Bool := decide (read_bundled_git_commit n ≤ limit)
def sharedAccepted (n other limit : Nat) : Bool := decide (combinedReservation n other ≤ limit)

structure Input where
  n : Nat
  raw : Nat
  decoded : Nat
  parsed : Nat
  margin : Nat
  result : Nat
deriving Repr, DecidableEq
def required (x : Input) : Nat := x.raw+x.decoded+x.parsed+x.margin
def Admissible (x : Input) : Prop :=
  x.raw≤readCapacity x.n ∧ x.decoded≤4*readCapacity x.n ∧
  x.parsed≤4*readCapacity x.n ∧ x.margin≤4*readCapacity x.n+512
instance (x : Input) : Decidable (Admissible x) := by unfold Admissible; infer_instance

def boundedInputs (bound : Nat) : List Input :=
  ((List.range (bound+1)) ++ [128,1024,65536]).flatMap fun n =>
    [0,n,n+1].flatMap fun raw => [0,4*(n+1)].flatMap fun decoded =>
      [0,4*(n+1)].flatMap fun parsed => [0,4*(n+1)+512].flatMap fun margin =>
        [0,40].map fun result => ⟨n,raw,decoded,parsed,margin,result⟩
def badRead (bound : Nat) : List Input := (boundedInputs bound).filter fun x =>
  decide (readCapacity x.n ≠ x.n+1)
def badLedger (bound : Nat) : List Input := (boundedInputs bound).filter fun x =>
  decide (Admissible x) && decide (required x > read_bundled_git_commit x.n)
def badResult (bound : Nat) : List Input := (boundedInputs bound).filter fun x =>
  decide (x.result≤40) && decide (x.result>resultCredit)
def badOverlap (bound : Nat) : List (Input × Nat) :=
  (boundedInputs bound).flatMap fun x =>
    if Admissible x ∧ x.result≤40 then [0,1,5].filterMap fun other =>
      if required x+x.result+other ≤ combinedReservation x.n other then none else some (x,other)
    else []
def badGate (bound : Nat) : List (Input × Bool) :=
  (boundedInputs bound).flatMap fun x => [false,true].filterMap fun admission =>
    if parseAllowed x.n x.raw admission == (admission && decide (x.raw=x.n))
    then none else some (x,admission)
def badPerCall (bound : Nat) : List (Input × Nat) :=
  (boundedInputs bound).flatMap fun x =>
    let w := read_bundled_git_commit x.n
    [w-1,w,w+1].filterMap fun limit =>
      if perCallAccepted x.n limit == decide (w≤limit) then none else some (x,limit)
def badShared (bound : Nat) : List (Input × Nat × Nat) :=
  (boundedInputs bound).flatMap fun x => [0,1,5].flatMap fun other =>
    let total := other+read_bundled_git_commit x.n+40
    [total-1,total,total+1].filterMap fun limit =>
      if sharedAccepted x.n other limit == decide (total≤limit) then none else some (x,other,limit)
def badSharedContents (bound : Nat) : List (Input × Nat) :=
  (boundedInputs bound).flatMap fun x =>
    if Admissible x ∧ x.result≤40 then [0,1,5].filterMap fun other =>
      let limit := other+read_bundled_git_commit x.n+40-1
      if sharedAccepted x.n other limit && decide (required x+x.result+other>limit)
      then some (x,other) else none
    else []

#eval badRead 5
#eval badLedger 5
#eval badResult 5
#eval badOverlap 5
#eval badGate 5
#eval badPerCall 5
#eval badShared 5
#eval badSharedContents 5
#guard (badRead 5).isEmpty
#guard (badLedger 5).isEmpty
#guard (badResult 5).isEmpty
#guard (badOverlap 5).isEmpty
#guard (badGate 5).isEmpty
#guard (badPerCall 5).isEmpty
#guard (badShared 5).isEmpty
#guard (badSharedContents 5).isEmpty
#guard (boundedInputs 5).length = 432
#guard (boundedInputs 5).any fun x => x.n==0 && x.raw==0
#guard (boundedInputs 5).any fun x => x.n==5 && x.raw==6
#guard (boundedInputs 5).any fun x => x.n==5 && x.raw==0
#guard (boundedInputs 5).any fun x => x.n==65536 && x.raw==65537 && x.result==40

theorem read_window (n : Nat) : readCapacity n = n+1 := by rfl
theorem ledger_covered (x : Input) (h : Admissible x) :
    required x ≤ read_bundled_git_commit x.n := by
  rcases h with ⟨hr,hd,hp,hm⟩
  unfold readCapacity at hr hd hp hm
  unfold required read_bundled_git_commit
  omega
theorem result_covered (result : Nat) (h : result≤40) : result≤resultCredit := by
  simpa [resultCredit] using h
theorem overlap_covered (x : Input) (other ownedOther : Nat) (h : Admissible x)
    (hr : x.result≤40) (ho : ownedOther≤other) :
    required x+x.result+ownedOther ≤ combinedReservation x.n other := by
  have hw := ledger_covered x h
  have hr' := result_covered x.result hr
  unfold combinedReservation
  omega
theorem parse_gate (n observed : Nat) (admission : Bool) :
    parseAllowed n observed admission = true ↔ admission=true ∧ observed=n := by
  simp [parseAllowed,sizeAccepted]
theorem per_call_exact (n limit : Nat) :
    perCallAccepted n limit = true ↔ read_bundled_git_commit n≤limit := by
  simp [perCallAccepted]
theorem shared_exact (n other limit : Nat) :
    sharedAccepted n other limit = true ↔ other+read_bundled_git_commit n+40≤limit := by
  constructor
  · intro h
    have hc : combinedReservation n other ≤ limit := of_decide_eq_true h
    simpa only [combinedReservation,resultCredit] using hc
  · intro h
    apply decide_eq_true
    simpa only [combinedReservation,resultCredit] using h
theorem admitted_contents (x : Input) (other ownedOther limit : Nat) (h : Admissible x)
    (hr : x.result≤40) (ho : ownedOther≤other) (ha : sharedAccepted x.n other limit=true) :
    required x+x.result+ownedOther ≤ limit := by
  have hw := overlap_covered x other ownedOther h hr ho
  have ha' : combinedReservation x.n other ≤ limit := by simpa [sharedAccepted] using ha
  omega

def vectors : List (Nat × Nat × Nat) :=
  [(0,0,0),(0,1,5),(1,0,5),(1,1,5),(1,2,5),(3,3,5),(3,4,5),(5,5,5),
   (128,128,5),(1024,1024,5),(65536,65536,5),(18446744073709551616,18446744073709551616,5)]
def jsonNat (key : String) (value : Nat) : String := "\"" ++ key ++ "\":" ++ toString value
def emitVector (v : Nat × Nat × Nat) : IO Unit := do
  let (n,observed,other) := v
  let w := read_bundled_git_commit n
  let total := combinedReservation n other
  IO.println ("{" ++ String.intercalate "," [jsonNat "n" n,jsonNat "observed" observed,
    jsonNat "r" (readCapacity n),jsonNat "W" w,jsonNat "result_credit" resultCredit,
    jsonNat "other" other,jsonNat "total" total,
    "\"size_ok\":" ++ toString (sizeAccepted n observed),
    "\"parse_allowed\":" ++ toString (parseAllowed n observed true),
    "\"per_below\":" ++ toString (perCallAccepted n (w-1)),
    "\"per_exact\":" ++ toString (perCallAccepted n w),
    "\"shared_below\":" ++ toString (sharedAccepted n other (total-1)),
    "\"shared_exact\":" ++ toString (sharedAccepted n other total),
    "\"arithmetic_only\":" ++ toString (decide (n>9223372036854775807))] ++ "}")
#eval vectors.forM emitVector
end BundledProvenanceBudget

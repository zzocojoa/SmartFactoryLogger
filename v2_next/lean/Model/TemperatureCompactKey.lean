import Lean

/-!
Reconstruction between the normalized branches of `CheckedSetView` and
`CompactView`. The pinned modules are `HealthyReceiptView` (SHA256
`7725af84e0f845fb4a4717607bd0b5f93f9fd06b26f89d61c5f61009e720edaf`),
`CheckedReceiptView` (`fc47323f43dfdc69ad07b4b8f34f34ccaf7113dd7321c7de28ea8f662de578cb`),
and `CompactReceiptView` (`85f43d1c3280dd1a3ee76fd36d4347c178888757a4e61598849bac1654ce031c`).
Original `tla/TemperatureOutputHandover.tla` is
`a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1`.
`Token` and the segment guard are at 119–139. Init, Publish, FlushSuccess,
and control append are at 167–176, 277–291, 371–377, and 392–412. FIFO and
acknowledgment invariants are at 496–520.

`RecordId n` has n data caps and the two distinct control records. Tokens
and counts use nonnegative mathematical naturals from NormalizedFieldTypes.
`Domain` states data publication iff positive token, precisely marked
pending membership above the committed token, distinct pending records, and
the healthy nonempty tail shape. The compact control bits are defined by
positive tokens directly. Empty old tail fields are already normalized to
zero and false, so no raw empty-tail assumption is used. `Core` represents
the unchanged fields, including acknowledgment status. The old key already
keeps only FIFO membership and an empty expected-order set; this theorem
does not recover raw order or numeric token identities.

The two variants must use the same healthy-branch guard and the same raw
fallback. The theorem does not prove that the domain is inductive, that
order reduction preserves actions, or that TLC implements the equivalence.
-/

namespace TemperatureCompactKey

universe u v

inductive RecordId (caps : Nat) where
  | data (cap : Fin caps)
  | stop
  | summary
  deriving DecidableEq, BEq, Repr

inductive Kind where
  | absent | committed | pending
  deriving DecidableEq, BEq, Repr

def records (caps : Nat) : List (RecordId caps) :=
  (List.finRange caps).map RecordId.data ++ [.stop, .summary]

def member {α : Type u} [DecidableEq α] (values : List α) (value : α) : Bool :=
  values.any (fun other => decide (value = other))

def tokenKind (token committed : Nat) : Kind :=
  if token = 0 then .absent else if token ≤ committed then .committed else .pending

def kindFromMembership (present pending : Bool) : Kind :=
  if pending then .pending else if present then .committed else .absent

def kindPresent : Kind → Bool
  | .absent => false
  | .committed | .pending => true

structure Raw (caps : Nat) (Core : Type u) where
  kept : Core
  published : List (Fin caps)
  fifo : List (Fin caps)
  pending : List (RecordId caps)
  token : RecordId caps → Nat
  committed : Nat
  tailToken : Nat
  tailUsed : Nat
  tailSealed : Bool

structure Domain {caps : Nat} {Core : Type u} (s : Raw caps Core) : Prop where
  publishedPositive : ∀ c, c ∈ s.published ↔ 0 < s.token (.data c)
  pendingUncommitted : ∀ r, r ∈ s.pending ↔ s.committed < s.token r
  pendingUnique : s.pending.Nodup
  activeTail : s.pending ≠ [] →
    s.tailToken = s.committed + 1 ∧ s.tailUsed = s.pending.length ∧ s.tailSealed = false

structure Common (caps : Nat) (Core : Type u) where
  kept : Core
  published : Fin caps → Bool
  fifo : Fin caps → Bool
  pending : RecordId caps → Bool

structure Segment where
  nextToken : Nat
  committed : Nat
  tail : Kind
  used : Nat
  sealed : Bool
  deriving DecidableEq, BEq, Repr

structure Compact (caps : Nat) (Core : Type u) where
  common : Common caps Core
  stopPresent : Bool
  summaryPresent : Bool

structure Checked (caps : Nat) (Core : Type u) where
  common : Common caps Core
  kinds : RecordId caps → Kind
  expectedOrder : Fin caps → Bool
  segment : Segment

def common {n : Nat} {Core : Type u} (s : Raw n Core) : Common n Core :=
  ⟨s.kept, member s.published, member s.fifo, member s.pending⟩

def compact {n : Nat} {Core : Type u} (s : Raw n Core) : Compact n Core :=
  ⟨common s, decide (0 < s.token .stop), decide (0 < s.token .summary)⟩

def checked {n : Nat} {Core : Type u} (s : Raw n Core) : Checked n Core :=
  let segment : Segment := if s.pending.isEmpty then ⟨0, 0, .absent, 0, false⟩
    else ⟨0, 0, tokenKind s.tailToken s.committed, s.tailUsed, s.tailSealed⟩
  ⟨common s, (fun r => tokenKind (s.token r) s.committed), (fun _ => false), segment⟩

def present {n : Nat} {Core : Type u} (k : Compact n Core) : RecordId n → Bool
  | .data c => k.common.published c
  | .stop => k.stopPresent
  | .summary => k.summaryPresent

def pendingSize {n : Nat} (pending : RecordId n → Bool) : Nat :=
  ((records n).filter pending).length

def expand {n : Nat} {Core : Type u} (k : Compact n Core) : Checked n Core :=
  let used := pendingSize k.common.pending
  ⟨k.common, (fun r => kindFromMembership (present k r) (k.common.pending r)), (fun _ => false),
    ⟨0, 0, if used = 0 then .absent else .pending, used, false⟩⟩

def shrink {n : Nat} {Core : Type u} (key : Checked n Core) : Compact n Core :=
  ⟨key.common, kindPresent (key.kinds .stop), kindPresent (key.kinds .summary)⟩

def compactView {n : Nat} {Core : Type u} {Fallback : Type v} (valid : Bool) (s : Raw n Core)
    (raw : Fallback) : Sum Fallback (Compact n Core) :=
  if valid then .inr (compact s) else .inl raw

def checkedView {n : Nat} {Core : Type u} {Fallback : Type v} (valid : Bool) (s : Raw n Core)
    (raw : Fallback) : Sum Fallback (Checked n Core) :=
  if valid then .inr (checked s) else .inl raw

def expandView {n : Nat} {Core : Type u} {Fallback : Type v} :
    Sum Fallback (Compact n Core) → Sum Fallback (Checked n Core)
  | .inl raw => .inl raw
  | .inr key => .inr (expand key)

def shrinkView {n : Nat} {Core : Type u} {Fallback : Type v} :
    Sum Fallback (Checked n Core) → Sum Fallback (Compact n Core)
  | .inl raw => .inl raw
  | .inr key => .inr (shrink key)

def tokenVectors : List (Nat × Nat × Kind × Kind) := (List.range 4).flatMap fun committed =>
  (List.range 5).map fun token =>
    (token, committed, tokenKind token committed,
      kindFromMembership (decide (0 < token)) (decide (committed < token)))

def subsets {α : Type u} : List α → List (List α)
  | [] => [[]]
  | r :: rest => let smaller := subsets rest; smaller ++ smaller.map (r :: ·)

def fixture (pending : List (RecordId 2)) : Raw 2 Unit :=
  let token (r : RecordId 2) : Nat :=
    if member pending r then 4 else if r = .stop ∨ r = .data 0 then 3 else 0
  let published := (List.finRange 2).filter (fun c => decide (0 < token (.data c)))
  ⟨(), published, published.reverse, pending, token, 3, if pending.isEmpty then 3 else 4,
    if pending.isEmpty then 7 else pending.length, pending.isEmpty⟩

def segmentVectors : List (List (RecordId 2) × Segment × Segment × List Kind × List Kind) :=
  (subsets (records 2)).flatMap fun pending => [pending, pending.reverse].map fun order =>
    let old := checked (fixture order)
    let new := expand (compact (fixture order))
    (order, old.segment, new.segment, (records 2).map old.kinds, (records 2).map new.kinds)

#guard tokenVectors.length = 20
#guard tokenVectors.all (fun (_, _, original, rebuilt) => original == rebuilt)
#guard segmentVectors.length = 32
#guard segmentVectors.all (fun (_, original, rebuilt, kinds, rebuiltKinds) => original == rebuilt && kinds == rebuiltKinds)
#guard (segmentVectors.filter fun (pending, _, _, _, _) => pending = []).length == 2
#guard (segmentVectors.filter fun (pending, _, _, _, _) => pending.length = 4).length == 2
#eval tokenVectors
#eval segmentVectors.map (fun (pending, original, rebuilt, kinds, rebuiltKinds) =>
  (pending.length, original.tail, rebuilt.tail, original.used, rebuilt.used, kinds, rebuiltKinds))

theorem membership_iff {α : Type u} [DecidableEq α] (xs : List α) (value : α) :
    member xs value = true ↔ value ∈ xs := by
  rw [member, List.any_eq_true]
  constructor
  · rintro ⟨other, found, same⟩
    exact (of_decide_eq_true same : value = other).symm ▸ found
  · exact fun found => ⟨value, found, by simp⟩

theorem records_complete {caps : Nat} (r : RecordId caps) : r ∈ records caps := by
  cases r with
  | data c => exact List.mem_append.mpr (Or.inl (List.mem_map.mpr ⟨c, List.mem_finRange c, rfl⟩))
  | stop => simp [records]
  | summary => simp [records]

theorem records_distinct (caps : Nat) : (records caps).Nodup := by
  apply List.nodup_append.mpr
  refine ⟨List.Pairwise.map RecordId.data (fun _ _ diff eq => diff (RecordId.data.inj eq))
    (List.nodup_finRange caps), by simp, ?_⟩
  intro a ha b hb same
  obtain ⟨c, _, rfl⟩ := List.mem_map.mp ha
  simp at hb
  rcases hb with rfl | rfl <;> cases same

theorem kind_from_membership (token committed : Nat) (presentBit pendingBit : Bool)
    (positive : presentBit = true ↔ 0 < token) (uncommitted : pendingBit = true ↔ committed < token) :
    kindFromMembership presentBit pendingBit = tokenKind token committed := by
  by_cases zero : token = 0
  · have noPresent : presentBit = false := by cases presentBit <;> simp_all
    have noPending : pendingBit = false := by cases pendingBit <;> simp_all
    simp [kindFromMembership, tokenKind, noPresent, noPending, zero]
  · have yes : presentBit = true := positive.mpr (Nat.pos_of_ne_zero zero)
    by_cases pending : committed < token
    · have noCommit : ¬ token ≤ committed := by omega
      simp [kindFromMembership, tokenKind, uncommitted.mpr pending, zero, noCommit]
    · have noPending : pendingBit = false := by cases pendingBit <;> simp_all <;> omega
      simp [kindFromMembership, tokenKind, yes, noPending, zero, Nat.le_of_not_gt pending]

theorem token_classes {n : Nat} {Core : Type u} {s : Raw n Core} (domain : Domain s) (r : RecordId n) :
    (expand (compact s)).kinds r = (checked s).kinds r := by
  change kindFromMembership (present (compact s) r) (member s.pending r) = tokenKind (s.token r) s.committed
  apply kind_from_membership
  · cases r with
    | data c => exact (membership_iff _ _).trans (domain.publishedPositive c)
    | stop => simp [present, compact]
    | summary => simp [present, compact]
  · exact (membership_iff _ _).trans (domain.pendingUncommitted r)

theorem pending_cardinality {n : Nat} (xs : List (RecordId n)) (distinct : xs.Nodup) :
    pendingSize (member xs) = xs.length := by
  have enumerated := List.Pairwise.filter (member xs) (records_distinct n)
  unfold pendingSize
  apply Nat.le_antisymm
  · apply List.Nodup.length_le_of_subset enumerated
    intro r found
    exact (membership_iff xs r).mp (List.mem_filter.mp found).2
  · apply List.Nodup.length_le_of_subset distinct
    intro r found
    exact List.mem_filter.mpr ⟨records_complete r, (membership_iff xs r).mpr found⟩

theorem trace_segments {n : Nat} {Core : Type u} {s : Raw n Core} (domain : Domain s) :
    (expand (compact s)).segment = (checked s).segment := by
  have card := pending_cardinality s.pending domain.pendingUnique
  cases shape : s.pending with
  | nil =>
    have empty : pendingSize (member ([] : List (RecordId n))) = 0 := by simpa [shape] using card
    simp [expand, compact, common, checked, shape, empty]
  | cons first rest =>
    have active := domain.activeTail (by simp [shape])
    have count : pendingSize (member (first :: rest)) = rest.length + 1 := by simpa [shape] using card
    have tail : tokenKind s.tailToken s.committed = .pending := by rw [active.1]; simp [tokenKind]
    simp [expand, compact, common, checked, shape, count, tail, active.2.1, active.2.2]

theorem reconstruct_checked {n : Nat} {Core : Type u} {s : Raw n Core} (domain : Domain s) :
    expand (compact s) = checked s := by
  have kinds := funext (token_classes domain)
  have segment := trace_segments domain
  calc
    expand (compact s) = ⟨(checked s).common, (expand (compact s)).kinds,
        (checked s).expectedOrder, (expand (compact s)).segment⟩ := rfl
    _ = ⟨(checked s).common, (checked s).kinds, (checked s).expectedOrder, (checked s).segment⟩ := by
      rw [kinds, segment]
    _ = checked s := rfl

private theorem presence_from_kind (token committed : Nat) :
    kindPresent (tokenKind token committed) = decide (0 < token) := by
  by_cases zero : token = 0
  · simp [tokenKind, kindPresent, zero]
  · have positive := Nat.pos_of_ne_zero zero
    by_cases past : token ≤ committed <;> simp [tokenKind, kindPresent, zero, positive, past]

theorem shrink_checked {n : Nat} {Core : Type u} (s : Raw n Core) : shrink (checked s) = compact s := by
  simp [shrink, checked, compact, presence_from_kind]

theorem healthy_key_equiv {n : Nat} {Core : Type u} {s t : Raw n Core} (a : Domain s) (b : Domain t) :
    compact s = compact t ↔ checked s = checked t := by
  constructor
  · intro same
    simpa only [reconstruct_checked a, reconstruct_checked b] using congrArg expand same
  · intro same
    simpa only [shrink_checked] using congrArg shrink same

theorem reconstructs_view {n : Nat} {Core : Type u} {Fallback : Type v} {valid : Bool}
    {s : Raw n Core} {raw : Fallback} (domain : valid = true → Domain s) :
    expandView (compactView valid s raw) = checkedView valid s raw := by
  cases valid with
  | false => rfl
  | true => simp [compactView, checkedView, expandView, reconstruct_checked (domain rfl)]

theorem view_key_equiv {n : Nat} {Core : Type u} {Fallback : Type v} {a b : Bool}
    {s t : Raw n Core} {before after : Fallback} (ha : a = true → Domain s) (hb : b = true → Domain t) :
    compactView a s before = compactView b t after ↔ checkedView a s before = checkedView b t after := by
  have shrinkGuard (valid : Bool) (s : Raw n Core) (raw : Fallback) :
      shrinkView (checkedView valid s raw) = compactView valid s raw := by
    cases valid <;> simp [shrinkView, checkedView, compactView, shrink_checked]
  constructor
  · intro same
    simpa only [reconstructs_view ha, reconstructs_view hb] using congrArg expandView same
  · intro same
    simpa only [shrinkGuard] using congrArg shrinkView same

end TemperatureCompactKey

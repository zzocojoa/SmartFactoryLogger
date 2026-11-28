import Lean

/-!
Finite append bound for the pinned original `tla/TemperatureOutputHandover.tla`,
SHA256 a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1.

`Caps` is 1..(2*Items), represented here by zero-based `Fin (2*Items)`. `Init`
sets e.published empty and both control tokens to zero (96–104, 157–178).
`Publish` checks the fresh cap and atomically adds it to e.published and appends
that cap to t.pending (277–291). `StopAppend` and `SummaryAppend` require their
own zero token and set it to AppendToken while appending one control record
(392–414). The other actions preserve this projection. In particular flushing
removes pending records but does not forget publication or reset those tokens.

`AppendToken` is nonzero if the next token is positive and, on the existing-tail
branch, the tail token is positive (135–136). The TLA source establishes the
first from Init and increments, and the second because a nonempty pending list
originates in a positive-token append. Cap membership uses the source invariant
that a handover has an item in Ids. The `Fin` type and the trace-to-step mapping
are explicit premises here. The healthy direct5 refinement additionally assumes
only Original(i) can be published, which requires excluding all recovery actions
in that source configuration and showing no old spool can arise.

Ranks and tokens use mathematical natural numbers. Owner guards, FIFO contents,
segment flushing, source health, publisher scheduling and physical persistence
are outside the projection. The result concerns an entire trace with its exact
append event labeling. It does not assume a bound on delays between appends or
prove DrainTerminates or equivalence with the production implementation.
-/

namespace TemperatureDirect5PublicationBound

inductive Entry (capacity : Nat) where
  | data (cap : Fin capacity)
  | stop
  | summary
  deriving Repr, BEq, DecidableEq

structure Ledger (capacity : Nat) where
  published : List (Fin capacity)
  stopToken : Nat
  summaryToken : Nat
  deriving Repr, BEq, DecidableEq

def Init (capacity : Nat) : Ledger capacity := ⟨[], 0, 0⟩

def AppendToken (newSegment : Bool) (nextToken tailToken : Nat) : Nat :=
  if newSegment then nextToken else tailToken

def Append {capacity : Nat} (s : Ledger capacity) (entry : Entry capacity) (token : Nat) :
    Option (Ledger capacity) :=
  match entry with
  | .data cap => if cap ∈ s.published then none else some { s with published := cap :: s.published }
  | .stop => if s.stopToken = 0 ∧ token > 0 then some { s with stopToken := token } else none
  | .summary => if s.summaryToken = 0 ∧ token > 0 then some { s with summaryToken := token } else none

inductive Step (capacity : Nat) : Ledger capacity → Ledger capacity → Option (Entry capacity) → Prop where
  | append {before after : Ledger capacity} {entry : Entry capacity} {token : Nat}
      (applied : Append before entry token = some after) : Step capacity before after (some entry)
  | frame (s : Ledger capacity) : Step capacity s s none

def tokenCount (token : Nat) : Nat := if token = 0 then 0 else 1

def Rank {capacity : Nat} (s : Ledger capacity) : Nat :=
  s.published.length + tokenCount s.stopToken + tokenCount s.summaryToken

def OriginalCaps (items : Nat) : List (Fin (2 * items)) :=
  (List.finRange items).map fun item => ⟨2 * item.val, by have h := item.isLt; omega⟩

def subsets {α : Type} : List α → List (List α)
  | [] => [[]]
  | first :: rest =>
    let tail := subsets rest
    tail ++ tail.map (first :: ·)

def testLedgers : List (Ledger 10) :=
  (subsets (List.finRange 10)).flatMap fun published =>
    [0, 1].flatMap fun stopToken => [0, 1].map fun summaryToken =>
      ⟨published, stopToken, summaryToken⟩

def proposals : List (Entry 10 × Nat) :=
  ((List.finRange 10).map Entry.data ++ [Entry.stop, Entry.summary]).flatMap fun entry =>
    [0, 1].map fun token => (entry, token)

def guardsMatch (s : Ledger 10) (entry : Entry 10) (token : Nat) : Bool :=
  let expected := match entry with
    | .data cap => decide (cap ∉ s.published)
    | .stop => s.stopToken == 0 && token != 0
    | .summary => s.summaryToken == 0 && token != 0
  (Append s entry token).isSome == expected

def validEdge (s : Ledger 10) (entry : Entry 10) (token : Nat) : Bool :=
  guardsMatch s entry token && match Append s entry token with
    | none => true
    | some s' => decide (s'.published.Nodup ∧ Rank s' = Rank s + 1 ∧ Rank s' ≤ 12)

def appendSequence {capacity : Nat} (s : Ledger capacity) (records : List (Entry capacity)) :
    Option (Ledger capacity) :=
  records.foldlM (fun before entry => Append before entry 1) s

def allDirect5 : List (Entry 10) := (List.finRange 10).map Entry.data ++ [.stop, .summary]

#guard testLedgers.length == 4096
#guard proposals.length == 24
#guard testLedgers.all fun s => proposals.all fun (entry, token) => validEdge s entry token
#guard (appendSequence (Init 10) allDirect5).map Rank == some 12
#guard (appendSequence (Init 10) (allDirect5 ++ [.data 0])).isNone
#guard (appendSequence (Init 10) (allDirect5 ++ [.stop])).isNone
#guard (appendSequence (Init 10) (allDirect5 ++ [.summary])).isNone
#guard (OriginalCaps 5).map Fin.val == [0, 2, 4, 6, 8]
#guard (appendSequence (Init 10) ((OriginalCaps 5).map Entry.data ++ [.stop, .summary])).map Rank == some 7
#eval (testLedgers.length, testLedgers.length * proposals.length)
#eval do
  for mode in [false, true] do
    for next in [1, 2, 6, 13] do
      for tail in [0, 1, 5, 12] do
        IO.println s!"VECTOR {mode} {next} {tail} {AppendToken mode next tail}"

theorem append_token_positive (newSegment : Bool) (nextToken tailToken : Nat)
    (positiveNext : 0 < nextToken) (positiveTail : newSegment = false → 0 < tailToken) :
    0 < AppendToken newSegment nextToken tailToken := by
  cases newSegment with
  | false => exact positiveTail rfl
  | true => exact positiveNext

theorem successful_append_grows {capacity : Nat} {before after : Ledger capacity} {entry : Entry capacity}
    {token : Nat} (applied : Append before entry token = some after) (unique : before.published.Nodup) :
    after.published.Nodup ∧ Rank after = Rank before + 1 := by
  cases entry with
  | data cap =>
    simp only [Append] at applied
    split at applied
    · simp at applied
    · rename_i fresh
      simp only [Option.some.injEq] at applied
      subst after
      refine ⟨List.nodup_cons.mpr ⟨fresh, unique⟩, ?_⟩
      simp only [Rank, List.length_cons]
      omega
  | stop =>
    simp only [Append] at applied
    split at applied
    · rename_i eligible
      simp only [Option.some.injEq] at applied
      subst after
      exact ⟨unique, by simp [Rank, tokenCount, eligible.1, Nat.ne_of_gt eligible.2] <;> omega⟩
    · simp at applied
  | summary =>
    simp only [Append] at applied
    split at applied
    · rename_i eligible
      simp only [Option.some.injEq] at applied
      subst after
      exact ⟨unique, by simp [Rank, tokenCount, eligible.1, Nat.ne_of_gt eligible.2]⟩
    · simp at applied

private theorem token_count_le_one (token : Nat) : tokenCount token ≤ 1 := by
  unfold tokenCount
  split <;> omega

theorem published_fits_universe {capacity : Nat} {s : Ledger capacity} (unique : s.published.Nodup) :
    Rank s ≤ capacity + 2 := by
  have sub : s.published ⊆ List.finRange capacity := fun {_} _ => List.mem_finRange _
  have len := unique.length_le_of_subset sub
  simp only [List.length_finRange] at len
  have stop := token_count_le_one s.stopToken
  have summary := token_count_le_one s.summaryToken
  unfold Rank
  omega

theorem healthy_direct5_budget {s : Ledger 10} (unique : s.published.Nodup)
    (onlyOriginal : ∀ cap ∈ s.published, cap ∈ OriginalCaps 5) :
    s.published.length ≤ 5 ∧ Rank s ≤ 7 ∧ Rank s < 1000 ∧ s.published.length < 2000 := by
  have sub : s.published ⊆ OriginalCaps 5 := fun {_} h => onlyOriginal _ h
  have len := unique.length_le_of_subset sub
  simp [OriginalCaps] at len
  have stop := token_count_le_one s.stopToken
  have summary := token_count_le_one s.summaryToken
  unfold Rank
  omega

private theorem step_facts {capacity : Nat} {before after : Ledger capacity} {event : Option (Entry capacity)}
    (transition : Step capacity before after event) (unique : before.published.Nodup) :
    after.published.Nodup ∧ Rank after = Rank before + if event.isSome then 1 else 0 := by
  cases transition with
  | append applied => exact successful_append_grows applied unique
  | frame => simp [unique]

private theorem original_caps_preserved {before after : Ledger 10} {event : Option (Entry 10)}
    (transition : Step 10 before after event) (prior : before.published ⊆ OriginalCaps 5)
    (onlyOriginal : ∀ cap, event = some (.data cap) → cap ∈ OriginalCaps 5) :
    after.published ⊆ OriginalCaps 5 := by
  cases transition with
  | frame => exact prior
  | @append after entry token applied =>
    cases entry with
    | data cap =>
      simp only [Append] at applied
      split at applied
      · simp at applied
      · simp only [Option.some.injEq] at applied
        subst after
        intro candidate member
        obtain same | priorMember := List.mem_cons.mp member
        · exact same.symm ▸ onlyOriginal cap rfl
        · exact prior priorMember
    | stop =>
      simp only [Append] at applied
      split at applied
      · simp only [Option.some.injEq] at applied
        subst after
        exact prior
      · simp at applied
    | summary =>
      simp only [Append] at applied
      split at applied
      · simp only [Option.some.injEq] at applied
        subst after
        exact prior
      · simp at applied

private theorem trace_caps_unique (capacity : Nat) (run : Nat → Ledger capacity)
    (event : Nat → Option (Entry capacity)) (initial : run 0 = Init capacity)
    (transition : ∀ n, Step capacity (run n) (run (n + 1)) (event n)) (n : Nat) :
    (run n).published.Nodup := by
  induction n with
  | zero => simp [initial, Init]
  | succ n ih => exact (step_facts (transition n) ih).1

theorem healthy_trace_budget (run : Nat → Ledger 10) (event : Nat → Option (Entry 10))
    (initial : run 0 = Init 10) (transition : ∀ n, Step 10 (run n) (run (n + 1)) (event n))
    (onlyOriginal : ∀ n cap, event n = some (.data cap) → cap ∈ OriginalCaps 5) (n : Nat) :
    (run n).published.length ≤ 5 ∧ Rank (run n) ≤ 7 ∧ Rank (run n) < 1000 ∧
    (run n).published.length < 2000 := by
  have scope (i : Nat) : (run i).published ⊆ OriginalCaps 5 := by
    induction i with
    | zero => simp [initial, Init]
    | succ i ih => exact original_caps_preserved (transition i) ih (onlyOriginal i)
  exact healthy_direct5_budget (trace_caps_unique 10 run event initial transition n) (fun _ h => scope n h)

private theorem adjacent_mono (rank : Nat → Nat) (adjacent : ∀ n, rank n ≤ rank (n + 1))
    (a b : Nat) (h : a ≤ b) : rank a ≤ rank b := by
  induction b with
  | zero => exact Nat.le_of_eq (congrArg rank (show a = 0 by omega))
  | succ b ih =>
    by_cases eq : a = b + 1
    · exact Nat.le_of_eq (congrArg rank eq)
    · exact Nat.le_trans (ih (by omega)) (adjacent b)

private theorem bounded_rank_stabilizes (rank : Nat → Nat) (bound : Nat)
    (adjacent : ∀ n, rank n ≤ rank (n + 1)) (bounded : ∀ n, rank n ≤ bound) :
    ∃ k, ∀ n, k ≤ n → rank n = rank k := by
  induction bound with
  | zero =>
    refine ⟨0, ?_⟩
    intro n _
    have a := bounded n
    have b := bounded 0
    omega
  | succ bound ih =>
    by_cases reaches : ∃ k, rank k = bound + 1
    · obtain ⟨k, hk⟩ := reaches
      refine ⟨k, ?_⟩
      intro n hn
      have a := adjacent_mono rank adjacent k n hn
      have b := bounded n
      omega
    · apply ih
      intro n
      have a := bounded n
      have b : rank n ≠ bound + 1 := fun h => reaches ⟨n, h⟩
      omega

theorem eventually_no_append (capacity : Nat) (run : Nat → Ledger capacity)
    (event : Nat → Option (Entry capacity)) (initial : run 0 = Init capacity)
    (transition : ∀ n, Step capacity (run n) (run (n + 1)) (event n)) :
    ∃ n, ∀ m, n ≤ m → event m = none := by
  have unique := trace_caps_unique capacity run event initial transition
  have ranks (n : Nat) : Rank (run (n + 1)) = Rank (run n) + if (event n).isSome then 1 else 0 :=
    (step_facts (transition n) (unique n)).2
  have adjacent (n : Nat) : Rank (run n) ≤ Rank (run (n + 1)) := by rw [ranks]; omega
  obtain ⟨k, stable⟩ := bounded_rank_stabilizes (fun n => Rank (run n)) (capacity + 2) adjacent
    (fun n => published_fits_universe (unique n))
  refine ⟨k, fun m hm => ?_⟩
  have eq := (stable (m + 1) (by omega)).trans (stable m hm).symm
  have growth := ranks m
  cases h : event m with
  | none => rfl
  | some _ => simp [h] at growth; omega

end TemperatureDirect5PublicationBound

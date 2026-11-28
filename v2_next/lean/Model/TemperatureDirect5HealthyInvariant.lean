import Lean

/-!
Healthy source projections of `tla/TemperatureOutputHandover.tla`, SHA256
a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1, and the
original direct5 configuration with no file, native, trace or terminal failures.

Rows/owners: Init has NONE/idle. Accept creates PENDING, Acknowledge may write
COMMITTED, and the ordinary pc assignments do not enter recovery (157–178,
197–244, 277–335, 346–357). OldSpool is a subset of recovery/uncertain rows
(149–151). Data's exact result choices are at 236–246. Recover and
RecoverBeforeData require a nonempty OldSpool, and RecoveredData requires a
previous recovering owner (248–270). Thus a healthy trace cannot enter recovery.

Trace tail: Init has empty pending and nextToken = 1. Publish, StopAppend and
SummaryAppend use NewSegment/AppendToken and append one unsealed token
(135–139, 277–291, 392–414). FlushSuccess removes all records with the head
token and can seal the tail (371–378). FlushFailure cannot run at the exact
healthy flags (359–369). TurnStart clears blocked. FlushEmpty, StopRefuse,
SummaryRefuse and the other actions preserve this projection. Each pending
record is projected to its token. Previously pending records retain their token
during an append because publication uses a fresh cap or a first control token.

The trace's `appended` rank counts all append events. Its at-most-seven premise
comes from at most five original caps and the two one-shot control records.
The FIFO length at most five additionally uses that FIFO entries are unique
published data caps. No ordering or fairness for owners or publishers is proved
here. The integer types are mathematical nonnegative naturals, not machine
word sizes. Successful writes and hardware/runtime correspondence are separate.
-/

namespace TemperatureDirect5HealthyInvariant

inductive Row where
  | absent | pending | data | recovery | uncertain | failed | committed
  deriving Repr, BEq, DecidableEq

inductive OwnerPC where
  | idle | data | handover | recover | recoveryHandover | release | closed | nativeCount | nativeClose
  deriving Repr, BEq, DecidableEq

def HealthyRow (r : Row) : Prop := r ≠ .recovery ∧ r ≠ .uncertain

def HealthyOwner (p : OwnerPC) : Prop := p ≠ .recover ∧ p ≠ .recoveryHandover

structure FileView where
  rows : List Row
  owners : List OwnerPC
  deriving Repr

def HealthyFile (s : FileView) : Prop :=
  (∀ r ∈ s.rows, HealthyRow r) ∧ (∀ p ∈ s.owners, HealthyOwner p)

def FileInit (items owners : Nat) : FileView := ⟨List.replicate items .absent, List.replicate owners .idle⟩

def DataResults (oldSpool failHere : Bool) : List Row :=
  if oldSpool then [.recovery] else if failHere then [.recovery, .uncertain, .failed] else [.data]

inductive FileStep (before after : FileView) : Prop where
  | ordinary (rowWrites : ∀ r ∈ after.rows, r ∈ before.rows ∨ HealthyRow r)
      (ownerWrites : ∀ p ∈ after.owners, p ∈ before.owners ∨ HealthyOwner p)
  | data (oldSpool : Bool) (result : Row)
      (spoolWitness : oldSpool = true → ∃ r ∈ before.rows, ¬ HealthyRow r)
      (resultAllowed : result ∈ DataResults oldSpool false)
      (rowWrites : ∀ r ∈ after.rows, r ∈ before.rows ∨ r = result)
      (ownerWrites : ∀ p ∈ after.owners, p ∈ before.owners ∨ p = .handover)
  | startRecovery (spoolWitness : ∃ r ∈ before.rows, ¬ HealthyRow r)
  | finishRecovery (recoveryPC : .recover ∈ before.owners)

structure Trace where
  pending : List Nat
  nextToken : Nat
  tailToken : Nat
  tailUsed : Nat
  tailSealed : Bool
  blocked : Bool
  appended : Nat
  deriving Repr, BEq, DecidableEq, Hashable

def TraceInit : Trace := ⟨[], 1, 0, 0, false, false, 0⟩

def NewSegment (s : Trace) : Bool := s.pending.isEmpty || decide (1000 ≤ s.tailUsed) || s.tailSealed

def Append (s : Trace) : Trace :=
  let fresh := NewSegment s
  let token := if fresh then s.nextToken else s.tailToken
  { s with
    pending := s.pending ++ [token]
    tailToken := token
    nextToken := if fresh then s.nextToken + 1 else s.nextToken
    tailUsed := if fresh then 1 else s.tailUsed + 1
    tailSealed := false
    appended := s.appended + 1 }

def FlushSuccess (s : Trace) : Option Trace :=
  match s.pending with
  | [] => none
  | token :: _ =>
    if s.blocked then none else some {s with
      pending := s.pending.filter (· != token)
      tailSealed := s.tailSealed || (token == s.tailToken)}

def TurnStart (s : Trace) : Trace := {s with blocked := false}

inductive TraceStep : Trace → Trace → Prop where
  | append (s : Trace) (within : s.appended < 7) : TraceStep s (Append s)
  | flush {before after : Trace} (applied : FlushSuccess before = some after) : TraceStep before after
  | turn (s : Trace) : TraceStep s (TurnStart s)
  | frame (s : Trace) : TraceStep s s

def HealthyTrace (s : Trace) : Prop :=
  0 < s.nextToken ∧ s.blocked = false ∧ s.tailUsed ≤ s.appended ∧ s.appended ≤ 7 ∧
  (s.pending ≠ [] → 0 < s.tailToken ∧ s.tailSealed = false ∧ ∀ token ∈ s.pending, token = s.tailToken)

instance (s : Trace) : Decidable (HealthyTrace s) := by
  unfold HealthyTrace
  infer_instance

def CanControlAppend (s : Trace) : Prop := NewSegment s = false ∨ s.pending.eraseDups.length < 2

def CanAppend (s : Trace) (fifoLength : Nat) : Prop := fifoLength < 2000 ∧ CanControlAppend s

def successors (s : Trace) : List Trace :=
  (if s.appended < 7 then [Append s] else []) ++ (FlushSuccess s).toList

def reachable : Nat → List Trace
  | 0 => [TraceInit]
  | depth + 1 =>
    let prev := reachable depth
    let seen := prev.foldl (fun (seen : Std.HashSet Trace) s => seen.insert s) {}
    (prev.foldl (fun seen s => (successors s).foldl (fun acc t => acc.insert t) seen) seen).toList

#guard (DataResults false false) == [.data]
#guard (DataResults true false) == [.recovery]
#guard (DataResults false true) == [.recovery, .uncertain, .failed]
#guard (reachable 14).all fun s => decide (HealthyTrace s)
#guard (reachable 14).any fun s => s.appended == 7 && s.pending == List.replicate 7 s.tailToken
#guard (reachable 14).any fun s => s.appended == 7 && s.pending.isEmpty && s.tailSealed
#eval ((reachable 14).length, ((reachable 14).map (fun s => (successors s).length)).sum)
#eval do
  for empty in ([true, false] : List Bool) do
    for count in [0, 1, 7, 999, 1000, 1001] do
      for sealed in [true, false] do
        let s := { TraceInit with pending := if empty == true then [] else [1], tailUsed := count, tailSealed := sealed }
        IO.println s!"VECTOR {empty} {count} {sealed} {NewSegment s}"

theorem file_init (items owners : Nat) : HealthyFile (FileInit items owners) := by
  simp [FileInit, HealthyFile, HealthyRow, HealthyOwner, List.mem_replicate]

theorem file_step_preserves {before after : FileView} (edge : FileStep before after)
    (healthy : HealthyFile before) : HealthyFile after := by
  rcases healthy with ⟨rows, owners⟩
  cases edge with
  | ordinary rowWrites ownerWrites =>
    exact ⟨fun r hr => (rowWrites r hr).elim (rows r) id,
           fun p hp => (ownerWrites p hp).elim (owners p) id⟩
  | data oldSpool result witness allowed rowWrites ownerWrites =>
    have noOldSpool : oldSpool = false := by
      cases h : oldSpool with
      | false => rfl
      | true =>
        obtain ⟨r, member, recoverable⟩ := witness h
        exact False.elim (recoverable (rows r member))
    have actual : result = .data := by simpa [DataResults, noOldSpool] using allowed
    refine ⟨fun r hr => ?_, fun p hp => ?_⟩
    · rcases rowWrites r hr with previous | new
      · exact rows r previous
      · simp [new, actual, HealthyRow]
    · rcases ownerWrites p hp with previous | new
      · exact owners p previous
      · simp [new, HealthyOwner]
  | startRecovery witness =>
    obtain ⟨r, member, recoverable⟩ := witness
    exact False.elim (recoverable (rows r member))
  | finishRecovery recoveryPC =>
    exact False.elim ((owners .recover recoveryPC).1 rfl)

theorem healthy_file_trace (items owners : Nat) (run : Nat → FileView) (init : run 0 = FileInit items owners)
    (edge : ∀ n, FileStep (run n) (run (n + 1))) (n : Nat) : HealthyFile (run n) := by
  induction n with
  | zero => rw [init]; exact file_init items owners
  | succ n ih => exact file_step_preserves (edge n) ih

private theorem nonempty_stays_in_segment {s : Trace} (healthy : HealthyTrace s) (nonempty : s.pending ≠ []) :
    NewSegment s = false := by
  have noEmpty : s.pending.isEmpty = false := by cases p : s.pending <;> simp_all
  have used := healthy.2.2.1
  have count := healthy.2.2.2.1
  have notFull : ¬1000 ≤ s.tailUsed := by omega
  simp [NewSegment, noEmpty, notFull, (healthy.2.2.2.2 nonempty).2.1]

private theorem append_preserves {s : Trace} (healthy : HealthyTrace s) (within : s.appended < 7) :
    HealthyTrace (Append s) := by
  rcases healthy with ⟨nextPos, unblocked, usage, count, tail⟩
  have withinNext : s.appended + 1 ≤ 7 := by omega
  by_cases empty : s.pending = []
  · have segment : NewSegment s = true := by simp [NewSegment, empty]
    simp [Append, HealthyTrace, segment, empty, nextPos, unblocked, withinNext]
  · have segment : NewSegment s = false := nonempty_stays_in_segment ⟨nextPos, unblocked, usage, count, tail⟩ empty
    obtain ⟨tailPos, _, uniform⟩ := tail empty
    have usageNext : s.tailUsed + 1 ≤ s.appended + 1 := by omega
    simp [Append, HealthyTrace, segment, nextPos, unblocked, usageNext, withinNext, tailPos, List.mem_append]
    exact fun token member => member.elim (uniform token) id

private theorem filter_removes_tail (records : List Nat) (token : Nat)
    (uniform : ∀ r ∈ records, r = token) : records.filter (· != token) = [] := by
  induction records with
  | nil => rfl
  | cons head rest ih =>
    have headEq := uniform head (by simp)
    have restEq : ∀ r ∈ rest, r = token := fun r hr => uniform r (List.mem_cons_of_mem head hr)
    simp [headEq, ih restEq]

private theorem flush_preserves {before after : Trace} (applied : FlushSuccess before = some after)
    (healthy : HealthyTrace before) : HealthyTrace after := by
  cases p : before.pending with
  | nil => simp [FlushSuccess, p] at applied
  | cons token rest =>
    have h := healthy.2.2.2.2 (by simp [p])
    have headEq := h.2.2 token (by simp [p])
    have filtered : before.pending.filter (· != token) = [] :=
      filter_removes_tail before.pending token (fun r hr => (h.2.2 r hr).trans headEq.symm)
    have filteredCons : (token :: rest).filter (· != token) = [] := by simpa only [p] using filtered
    simp [FlushSuccess, p, healthy.2.1, filteredCons] at applied
    subst after
    simp [HealthyTrace, healthy.1, healthy.2.2.1, healthy.2.2.2.1]

theorem trace_step_preserves {before after : Trace} (edge : TraceStep before after)
    (healthy : HealthyTrace before) : HealthyTrace after := by
  cases edge with
  | append within => exact append_preserves healthy within
  | flush applied => exact flush_preserves applied healthy
  | turn => simpa [TurnStart, HealthyTrace, healthy.2.1] using healthy
  | frame => exact healthy

theorem healthy_segment_trace (run : Nat → Trace) (init : run 0 = TraceInit)
    (edge : ∀ n, TraceStep (run n) (run (n + 1))) (n : Nat) : HealthyTrace (run n) := by
  induction n with
  | zero => simp [init, HealthyTrace, TraceInit]
  | succ n ih => exact trace_step_preserves (edge n) ih

theorem pending_token_unique {s : Trace} (healthy : HealthyTrace s) {left right : Nat}
    (inLeft : left ∈ s.pending) (inRight : right ∈ s.pending) : left = right := by
  have nonempty : s.pending ≠ [] := by intro h; simp [h] at inLeft
  have uniform := (healthy.2.2.2.2 nonempty).2.2
  exact (uniform left inLeft).trans (uniform right inRight).symm

theorem append_capacity_open {s : Trace} (healthy : HealthyTrace s)
    (fifoLength : Nat) (fifoBound : fifoLength ≤ 5) : CanAppend s fifoLength := by
  refine ⟨by omega, ?_⟩
  by_cases empty : s.pending = []
  · exact Or.inr (by simp [empty])
  · exact Or.inl (nonempty_stays_in_segment healthy empty)

end TemperatureDirect5HealthyInvariant

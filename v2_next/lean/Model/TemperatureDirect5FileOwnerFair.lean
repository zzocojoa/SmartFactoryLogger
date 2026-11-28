import Lean

/-!
One healthy file owner after `a.frozen` and `CallbacksSettled` in the
original `tla/TemperatureOutputHandover.tla`, SHA256
`a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1`.

`Take` (228–235) uses the minimum queued index for this owner. The projection
represents that owner's queue as an increasing list. `Data` (236–247) takes
its DATA branch when `FailAt` is empty and there is no old spool. No native
failures or recovery phases occur under the healthy projection. `Publish`
(277–292) and `Release` (293–299) are separate. Release drops owned payload
with `f.resume[s]=0`; it does not wait for the publisher to acknowledge.
`CloseSource` (300–308) enters only from an idle, locally empty owner when
admission is frozen and no prepared row remains. `Refuse` (272–276) consumes
a shared once-only flag and neither releases payload nor publishes evidence.

`room` means all of `CanAppend`, nonterminal, and the active original
receipt has not already been published. `Take`'s nonterminal guard and
phase/file-owner consistency are projection premises: a queued or active
owner is registered and cannot already be terminal while open. External
steps do not add or remove this owner's work. They can consume the shared
refusal flag, and trace flushes and other owners can change `room`.
Only real steps of this file owner are occurrences for its grouped weak
fairness (335–337, 450–452). The same shared refusal is an occurrence for
any handover owner whose original action relation it satisfies. The theorem
assumes publication stays enabled at handover eventually. Establishing that
premise from competing appends and trace/receipt drain, reaching the frozen/settled suffix, and mapping
the Python implementation are outside this proof. The natural-number
rank places no bound on elapsed time.
-/

namespace TemperatureDirect5FileOwnerFair

inductive Phase
  | idle | data | handover | release | closed
  deriving DecidableEq, BEq, Repr

structure State where
  phase : Phase
  item : Nat
  queue : List Nat
  refused : Bool
  deriving DecidableEq, BEq, Repr

/-- FileStep for an exact healthy owner, with external append availability. -/
def fileNext (room : Bool) (s : State) : List State :=
  match s.phase with
  | .idle =>
    match s.queue with
    | [] => [{ s with phase := .closed }]
    | head :: tail => [{ s with phase := .data, item := head, queue := tail }]
  | .data => [{ s with phase := .handover }]
  | .handover =>
    (if room then [{ s with phase := .release }] else []) ++
      (if s.refused then [] else [{ s with refused := true }])
  | .release => [{ s with phase := .idle, item := 0 }]
  | .closed => []

def phaseWork : Phase → Nat
  | .idle => 1
  | .data => 4
  | .handover => 3
  | .release => 2
  | .closed => 0

def rank (s : State) : Nat :=
  if s.phase == .closed then 0
  else 4 * s.queue.length + phaseWork s.phase + (if s.refused then 0 else 1)

def External (before after : State) : Prop :=
  after = before ∨ after = { before with refused := true }

def ProjectedRun (run : Nat → State) (room owned : Nat → Bool) : Prop :=
  ∀ n, if owned n then run (n + 1) ∈ fileNext (room n) (run n) else External (run n) (run (n + 1))

/-- Weak fairness of FileStep(s), including only steps taken by this owner. -/
def Fair (run : Nat → State) (room owned : Nat → Bool) : Prop :=
  (∀ n, ∃ m, n ≤ m ∧ fileNext (room m) (run m) = []) ∨
  (∀ n, ∃ m, n ≤ m ∧ owned m = true)

def RoomEventually (run : Nat → State) (room : Nat → Bool) : Prop :=
  ∃ cutoff, ∀ m, cutoff ≤ m → (run m).phase = .handover → room m = true

def fixture : State := ⟨.idle, 0, [1, 4], false⟩

def statesUntil (n : Nat) : List State :=
  match n with
  | 0 => [fixture]
  | n + 1 =>
    let previous := statesUntil n
    (previous ++ previous.flatMap (fun s => fileNext true s ++ fileNext false s ++
      [{ s with refused := true }])).eraseDups

def bounded : List State := statesUntil 11

def reachCases : List State :=
  [⟨.data, 1, [4], false⟩, ⟨.handover, 1, [4], true⟩, ⟨.release, 1, [4], true⟩,
   ⟨.data, 4, [], false⟩, ⟨.release, 4, [], true⟩, ⟨.closed, 0, [], true⟩]

#guard fileNext true fixture == [⟨.data, 1, [4], false⟩]
#guard fileNext false ⟨.handover, 1, [4], false⟩ == [⟨.handover, 1, [4], true⟩]
#guard fileNext false ⟨.handover, 1, [4], true⟩ == []
#guard fileNext false ⟨.release, 1, [4], false⟩ == [⟨.idle, 0, [4], false⟩]
#guard reachCases.all bounded.contains
#guard bounded.all (fun s => (fileNext true s ++ fileNext false s).all (fun t => decide (rank t < rank s)))
#eval bounded.length

def vector (s : State) : String :=
  let phase := (reprStr s.phase).splitOn "." |>.getLast!
  s!"{phase},{s.item},[{String.intercalate ":" (s.queue.map toString)}],{s.refused}"

#eval IO.println (String.intercalate "\n" (bounded.flatMap fun s =>
  [false, true].map fun room => s!"OWNER_VECTOR {room} {vector s} -> {String.intercalate ";" ((fileNext room s).map vector)}"))

theorem take_smallest {s : State} {head : Nat} {tail : List Nat} (room : Bool)
    (idle : s.phase = .idle) (queue : s.queue = head :: tail)
    (sorted : s.queue.Pairwise (· < ·)) :
    fileNext room s = [{ s with phase := .data, item := head, queue := tail }] ∧
      ∀ i ∈ tail, head < i := by
  constructor
  · simp [fileNext, idle, queue]
  · rw [queue] at sorted
    exact (List.pairwise_cons.mp sorted).1

private theorem beqClosed (phase : Phase) : (phase == .closed) = true ↔ phase = .closed := by
  cases phase <;> decide

theorem file_step_decreases {s t : State} {room : Bool} (h : t ∈ fileNext room s) :
    rank t < rank s := by
  rcases s with ⟨phase, item, queue, refused⟩
  cases phase <;> cases queue <;> cases room <;> cases refused <;>
    simp [fileNext] at h <;> first
    | subst t; simp [rank, phaseWork, beqClosed] <;> omega
    | rcases h with moved | refusedStep <;> subst t <;> simp [rank, phaseWork, beqClosed] <;> omega

theorem close_requires_empty_idle {s t : State} {room : Bool} (h : t ∈ fileNext room s)
    (closed : t.phase = .closed) : s.phase = .idle ∧ s.queue = [] := by
  rcases s with ⟨phase, item, queue, refused⟩
  cases phase <;> cases queue <;> cases room <;> cases refused <;>
    simp [fileNext] at h <;> first
    | subst t; simp_all
    | rcases h with moved | refusedStep <;> subst t <;> simp_all

theorem external_nonincreasing {s t : State} (h : External s t) : rank t ≤ rank s := by
  rcases h with unchanged | refusedElsewhere
  · subst t
    exact Nat.le_refl _
  · subst t
    rcases s with ⟨phase, item, queue, refused⟩
    cases phase <;> cases refused <;> simp [rank, phaseWork, beqClosed] <;> omega

theorem enabled_when_ready {s : State} {room : Bool} (openOwner : s.phase ≠ .closed)
    (ready : s.phase = .handover → room = true) : fileNext room s ≠ [] := by
  cases phase : s.phase with
  | idle => cases q : s.queue <;> simp [fileNext, phase, q]
  | data => simp [fileNext, phase]
  | handover =>
    have available : room = true := ready (by first | rfl | exact phase)
    simp [fileNext, phase, available]
  | release => simp [fileNext, phase]
  | closed => exact False.elim (openOwner (by first | rfl | exact phase))

theorem rank_nonincreasing {run : Nat → State} {room owned : Nat → Bool}
    (path : ProjectedRun run room owned) {i j : Nat} (bound : i ≤ j) :
    rank (run j) ≤ rank (run i) := by
  obtain ⟨offset, rfl⟩ := Nat.exists_eq_add_of_le bound
  induction offset with
  | zero => simp
  | succ offset ih =>
    have step := path (i + offset)
    have advance : rank (run (i + offset + 1)) ≤ rank (run (i + offset)) := by
      cases own : owned (i + offset)
      · exact external_nonincreasing (by simpa [own] using step)
      · exact Nat.le_of_lt (file_step_decreases (room := room (i + offset)) (by simpa [own] using step))
    exact Nat.le_trans advance (ih (by omega))

theorem file_owner_closes (run : Nat → State) (room owned : Nat → Bool)
    (path : ProjectedRun run room owned) (fair : Fair run room owned)
    (roomEventually : RoomEventually run room) : ∃ n, (run n).phase = .closed := by
  by_cases closed : ∃ n, (run n).phase = .closed
  · exact closed
  · exfalso
    rcases fair with disabled | moved
    · obtain ⟨cutoff, ready⟩ := roomEventually
      obtain ⟨m, afterCutoff, empty⟩ := disabled cutoff
      exact enabled_when_ready (fun c => closed ⟨m, c⟩) (ready m afterCutoff) empty
    · have decreases (i : Nat) : ∃ j, rank (run j) < rank (run i) := by
        obtain ⟨m, lower, own⟩ := moved i
        have step : run (m + 1) ∈ fileNext (room m) (run m) := by
          simpa [own] using path m
        exact ⟨m + 1, Nat.lt_of_lt_of_le (file_step_decreases step) (rank_nonincreasing path lower)⟩
      have noRank : ∀ limit i : Nat, rank (run i) ≤ limit → False := by
        intro limit
        induction limit with
        | zero =>
          intro i lower
          obtain ⟨j, lt⟩ := decreases i
          omega
        | succ limit ih =>
          intro i lower
          obtain ⟨j, lt⟩ := decreases i
          exact ih j (by omega)
      exact noRank (rank (run 0)) 0 (Nat.le_refl _)

end TemperatureDirect5FileOwnerFair

import Lean

/-!
Healthy `direct5.cfg`, after the first `Terminal` step entering `stop-append`.
Source `tla/TemperatureOutputHandover.tla`, SHA256
`a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1`.

`Init` (157–178) sets both control tokens and refusal flags to zero/false.
`Terminal` (385–391) enters only with `Closing` and an empty trace. The model
starts at this first entry. `StopAppend` through `Confirm` (392–427) handle
two control records, allowing one refusal per record. `TurnStart`,
`Acknowledge`, and the two healthy flush alternatives (339–384) can recur
on a refusal. `TraceFailure` and `TerminalFailure` are false in direct5,
so `t.blocked` is false. While a stop record and summary wait together,
`SegmentWidth = 1000` holds both in one unsealed segment. Otherwise the stop
has already been flushed when the summary is alone. A single successful
flush makes all pending control records durable in either case. `Confirm`
closes only when the summary token is durable.

The projection requires `Closing` to stay true and no data publication to
interfere after entry. Nonpublisher steps may stutter in this projection.
No claim that the complete TLA+ behaviors reach this entry or meet those
projection assumptions follows from the theorem. Actual measurements and
the current Python implementation are outside its scope. Counts here are
mathematical naturals, and the rank bounds publisher steps, not wall time.
-/

namespace TemperatureDirect5PublisherFair

inductive Phase
  | wait | ack | flush | terminal | stopAppend | summaryAppend | terminalFlush | confirm | closed
  deriving DecidableEq, BEq, Repr

inductive RecordState
  | absent | retained | durable
  deriving DecidableEq, BEq, Repr

structure State where
  phase : Phase
  stop : RecordState
  summary : RecordState
  stopRefused : Bool
  summaryRefused : Bool
  deriving DecidableEq, BEq, Repr

def entry : State := ⟨.stopAppend, .absent, .absent, false, false⟩

def makeDurable : RecordState → RecordState
  | .retained => .durable
  | other => other

/-- Healthy `FlushSuccess` or `FlushEmpty` (lines 371–384). -/
def flushControl (s : State) (phase : Phase) : State :=
  { s with phase := phase, stop := makeDurable s.stop, summary := makeDurable s.summary }

/-- PublisherStep on the post-boundary projected state (lines 339–430). -/
def publisherNext (s : State) : List State :=
  match s.phase with
  | .wait => [{ s with phase := .ack }]
  | .ack => [{ s with phase := .flush }]
  | .flush => [flushControl s .terminal]
  | .terminal => [{ s with phase := .stopAppend }]
  | .stopAppend =>
    if s.stop == .absent then
      { s with phase := .summaryAppend, stop := .retained } ::
        (if s.stopRefused then [] else [{ s with phase := .terminalFlush, stopRefused := true }])
    else [{ s with phase := .summaryAppend }]
  | .summaryAppend =>
    if s.summary == .absent then
      { s with phase := .terminalFlush, summary := .retained } ::
        (if s.summaryRefused then [] else [{ s with phase := .terminalFlush, summaryRefused := true }])
    else [{ s with phase := .terminalFlush }]
  | .terminalFlush => [flushControl s .confirm]
  | .confirm => [{ s with phase := if s.summary == .durable then .closed else .wait }]
  | .closed => []

def phaseCost (s : State) : Nat :=
  match s.phase with
  | .wait => 8
  | .ack => 7
  | .flush => 6
  | .terminal => 5
  | .stopAppend => 4
  | .summaryAppend => 3
  | .terminalFlush => 2 + if s.summary == .absent then 8 else 0
  | .confirm => 1 + if s.summary == .absent then 8 else 0
  | .closed => 0

def rank (s : State) : Nat :=
  if s.phase == .closed then 0
  else phaseCost s + (if s.stopRefused then 0 else 8) + (if s.summaryRefused then 0 else 8)

def statesUntil (n : Nat) : List State :=
  match n with
  | 0 => [entry]
  | n + 1 =>
    let previous := statesUntil n
    (previous ++ previous.flatMap publisherNext).eraseDups

def reachable : List State := statesUntil 20

def goodState (s : State) : Bool :=
  match s.phase with
  | .closed => s.stop == .durable && s.summary == .durable && (publisherNext s).isEmpty
  | _ => !(publisherNext s).isEmpty

def goodEdges (s : State) : Bool :=
  (publisherNext s).all fun t => decide (rank t < rank s) &&
    reachable.any (fun u => decide (t = u))

def certificate : Bool := reachable.all fun s => goodState s && goodEdges s

def reachCases : List State :=
  [⟨.terminalFlush, .absent, .absent, true, false⟩,
   ⟨.terminalFlush, .retained, .absent, false, true⟩,
   ⟨.terminalFlush, .retained, .retained, false, false⟩,
   ⟨.terminalFlush, .durable, .retained, true, true⟩,
   ⟨.closed, .durable, .durable, true, true⟩]

#guard reachable.contains entry
#guard reachCases.all reachable.contains
#guard reachable.filter (fun s => !(goodState s && goodEdges s)) == []
#guard rank entry == 20
#eval reachable.length

def phaseLabel : Phase → String
  | .stopAppend => "stop-append"
  | .summaryAppend => "summary-append"
  | .terminalFlush => "terminal-flush"
  | phase => (reprStr phase).splitOn "." |>.getLast!

def recordLabel : RecordState → String
  | .absent => "absent"
  | .retained => "retained"
  | .durable => "durable"

def vector (s : State) : String :=
  String.intercalate "," [phaseLabel s.phase, recordLabel s.stop, recordLabel s.summary,
    toString s.stopRefused, toString s.summaryRefused]

#eval IO.println (String.intercalate "\n" (reachable.map fun s =>
  s!"BOUNDARY_VECTOR {vector s} -> {String.intercalate ";" ((publisherNext s).map vector)}"))

def Fair (run : Nat → State) : Prop :=
  (∀ n, ∃ m, n ≤ m ∧ publisherNext (run m) = []) ∨
  (∀ n, ∃ m, n ≤ m ∧ run (m + 1) ∈ publisherNext (run m))

def ProjectedRun (run : Nat → State) : Prop :=
  run 0 = entry ∧ ∀ n, run (n + 1) = run n ∨ run (n + 1) ∈ publisherNext (run n)

theorem edge_progress {s t : State} (hs : s ∈ reachable)
    (ht : t ∈ publisherNext s) : rank t < rank s ∧ t ∈ reachable := by
  have checked : certificate = true := by decide
  have stateCheck := List.all_eq_true.mp checked s hs
  have allEdges : goodEdges s = true := by simpa using (show
    goodState s = true ∧ goodEdges s = true from by simpa using stateCheck).2
  have edge := List.all_eq_true.mp allEdges t ht
  have pair : decide (rank t < rank s) = true ∧
      reachable.any (fun u => decide (t = u)) = true := by simpa using edge
  obtain ⟨lt, mem⟩ := pair
  obtain ⟨u, hu, eu⟩ := List.any_eq_true.mp mem
  exact ⟨of_decide_eq_true lt, (of_decide_eq_true eu : t = u) ▸ hu⟩

theorem state_enabled_or_durable {s : State} (hs : s ∈ reachable) :
    (s.phase ≠ .closed → publisherNext s ≠ []) ∧
    (s.phase = .closed → s.stop = .durable ∧ s.summary = .durable) := by
  have checked : certificate = true := by decide
  have pair : goodState s = true ∧ goodEdges s = true := by
    simpa using List.all_eq_true.mp checked s hs
  have stateCheck := pair.1
  constructor
  · intro notClosed empty
    cases phase : s.phase <;> simp [goodState, phase, empty] at stateCheck notClosed
  · intro closed
    have controls : (s.stop == .durable) = true ∧ (s.summary == .durable) = true := by
      simpa [goodState, closed, publisherNext] using stateCheck
    obtain ⟨stop, summary⟩ := controls
    constructor
    · cases eq : s.stop with
      | absent => rw [eq] at stop; contradiction
      | retained => rw [eq] at stop; contradiction
      | durable => rfl
    · cases eq : s.summary with
      | absent => rw [eq] at summary; contradiction
      | retained => rw [eq] at summary; contradiction
      | durable => rfl

theorem reachable_at {run : Nat → State} (path : ProjectedRun run) (n : Nat) :
    run n ∈ reachable := by
  induction n with
  | zero =>
    have found : reachable.any (fun u => decide (entry = u)) = true := by decide
    obtain ⟨u, hu, eu⟩ := List.any_eq_true.mp found
    rw [path.1, of_decide_eq_true eu]
    exact hu
  | succ n ih =>
    rcases path.2 n with same | step
    · rwa [same]
    · exact (edge_progress ih step).2

theorem rank_nonincreasing {run : Nat → State} (path : ProjectedRun run) {i j : Nat}
    (bound : i ≤ j) : rank (run j) ≤ rank (run i) := by
  obtain ⟨offset, rfl⟩ := Nat.exists_eq_add_of_le bound
  induction offset with
  | zero => simp
  | succ offset ih =>
    have advance : rank (run (i + offset + 1)) ≤ rank (run (i + offset)) := by
      rcases path.2 (i + offset) with same | step
      · simp [same]
      · exact Nat.le_of_lt (edge_progress (reachable_at path (i + offset)) step).1
    exact Nat.le_trans advance (ih (by omega))

theorem closes_after_boundary (run : Nat → State) (path : ProjectedRun run) (fair : Fair run) :
    ∃ n, (run n).phase = .closed ∧ (run n).stop = .durable ∧ (run n).summary = .durable := by
  by_cases closed : ∃ n, (run n).phase = .closed
  · obtain ⟨n, hn⟩ := closed
    exact ⟨n, hn, (state_enabled_or_durable (reachable_at path n)).2 hn⟩
  · exfalso
    rcases fair with disabled | moved
    · obtain ⟨n, _, empty⟩ := disabled 0
      have notClosed : (run n).phase ≠ .closed := fun h => closed ⟨n, h⟩
      exact ((state_enabled_or_durable (reachable_at path n)).1 notClosed) empty
    · have decreases (i : Nat) : ∃ j, rank (run j) < rank (run i) := by
        obtain ⟨m, lower, step⟩ := moved i
        have lt := (edge_progress (reachable_at path m) step).1
        exact ⟨m + 1, Nat.lt_of_lt_of_le lt (rank_nonincreasing path lower)⟩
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

end TemperatureDirect5PublisherFair

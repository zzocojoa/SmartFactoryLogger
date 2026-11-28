import Init.Omega

/-!
Experimental verifier-only adapter: TableauRecordStorage.java Arena.store/get/
persist and TableauNodePtrTable.java grow/append. Record identity is (arena,
append-only offset), not a physical hash-table slot. Nat identifiers correspond
to nonnegative, non-overflowing Java long IDs/offsets. Payload Nat represents a
complete array value. Assumptions: every pinned caller mutation invokes persist,
successful page IO is coherent (separate BoundedIndexCache proof), live weak
aliases are reused, and appending allocates a fresh offset. This model checks
detachment and ownership, not Java weak-reference collection, encoding, file IO,
LRU policy, thread scheduling or entire TLC correctness. Bound: two arenas, two
offsets, two keys, payloads 0..2; general theorems cover every identifier/value.
The checker/proof/mutation budget for this model is 120 seconds each.
-/
namespace TableauRecordAlias

abbrev Record := Nat × Nat
structure State where
  disk : Record → Nat
  current : Nat → Record

def readAlias (s : State) (r : Record) : Nat := s.disk r
def writeAlias (s : State) (r : Record) (value : Nat) : State :=
  { s with disk := fun q => if q = r then value else s.disk q }
def append (s : State) (key : Nat) (fresh : Record) (value : Nat) : State :=
  { writeAlias s fresh value with current := fun k => if k = key then fresh else s.current k }
def grow (s : State) : State := s

theorem write_roundtrip (s : State) (r : Record) (v : Nat) :
    readAlias (writeAlias s r v) r = v := by simp [readAlias, writeAlias]
theorem other_record_isolated (s : State) (r q : Record) (v : Nat) (h : q ≠ r) :
    readAlias (writeAlias s r v) q = readAlias s q := by simp [readAlias, writeAlias, h]
theorem append_selects_fresh (s : State) (k : Nat) (r : Record) (v : Nat) :
    (append s k r v).current k = r := by simp [append]
theorem append_detaches_old (s : State) (k : Nat) (fresh : Record) (v later : Nat)
    (h : s.current k ≠ fresh) :
    readAlias (writeAlias (append s k fresh v) (s.current k) later) fresh = v := by
  simp [readAlias, writeAlias, append, Ne.symm h]
theorem grow_preserves_alias (s : State) (r : Record) :
    readAlias (grow s) r = readAlias s r := by rfl
theorem grow_preserves_binding (s : State) (k : Nat) :
    (grow s).current k = s.current k := by rfl

def initial : State := { disk := fun _ => 0, current := fun _ => (0, 0) }
def records : List Record := [(0, 0), (0, 1), (1, 0), (1, 1)]
def bad : List (Record × Record × Nat × Nat) := records.flatMap fun old =>
  records.flatMap fun fresh => (List.range 3).flatMap fun value =>
    (List.range 3).filterMap fun later =>
      let s := { initial with current := fun _ => old }
      if old ≠ fresh && readAlias (writeAlias (append s 0 fresh value) old later) fresh ≠ value
      then some (old, fresh, value, later) else none
#eval bad
#guard bad.isEmpty
#guard (append initial 0 (0, 1) 7).current 0 = (0, 1)
#guard readAlias (writeAlias (append initial 0 (0, 1) 7) (0, 0) 9) (0, 1) = 7

def vectors : List Nat :=
  let s := writeAlias initial (0, 0) 10
  let a := append s 0 (0, 1) 55
  let b := writeAlias a (0, 0) 77
  [readAlias s (0, 0), readAlias a (0, 1), readAlias b (0, 1), readAlias b (0, 0)]
#eval vectors
#guard vectors = [10, 55, 55, 77]
end TableauRecordAlias

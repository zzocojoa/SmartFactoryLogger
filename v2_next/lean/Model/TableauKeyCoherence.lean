import Init.Omega
import Init.Data.BitVec.Lemmas

/-!
PREPARATION / NOT VERIFIED until freeze, proof, mutations and native bridge run.
Candidate sources (sealed receipt bb1397aa...f61b92):
IDXREHASH_PREP_20261119_7a65d19c/candidate-java/TableauNodePtrTable.java:
addKey/addElem/appendElem356-381; reset315-326; payload mutators415-503;
DiskNodes519-552.
TableauRecordStorage.java: Arena.store148-159, liveKey169-184.

This component derives fingerprint-prefix stability from the supported valid
mutators and shows how successful store/flush/copy preserve directory shadow
keys and (arena,record-start) bindings. It does NOT identify arbitrary integers
inside Arena.end as record starts. starts is a predicate populated by successful
append; freshness is required before admitting a new record.

Word is the exact Java int32 bit pattern. Fingerprint is its ordered pair, hence
the exact64 bits combined by getKey, not a nonnegative numeric Java long.
The numeric signed conversion/hash mask, allocation geometry, first-empty probe,
ascending-copy physical placement/termination, weak-reference scheduling, file IO,
global owner and native source correspondence are separate obligations.
Records are total functions only to avoid undefined indexing in the model;
the valid Java array length/index hypotheses must be checked at the call sites.
All payload edits here require at>=2; public malformed indices are NOT covered.
Success assumes one graph owner, complete coherent IO, same Arena and audited
persist. The model does not justify enabling arbitrary external array writes.

Planned checker/mutation budget120s each, whole named target600s. No checker is
started concurrently with the active full Java run. Finite checks below exercise
2arenas,2offsets and fingerprints including zero/high-bit words; they are not the
large native-growth or the original Temperature model obligations.
-/
namespace TableauKeyCoherence

abbrev Word := BitVec 32
abbrev Fingerprint := Word × Word
abbrev Record := Nat → Word
abbrev Ref := Nat × Nat
abbrev Slot := Nat × Nat

def fp (r : Record) : Fingerprint := (r 0, r 1)

def fromWords (hi lo : Word) : Record := fun i =>
  if i = 0 then hi else if i = 1 then lo else 0

def writeWord (r : Record) (index : Nat) (v : Word) : Record := fun i =>
  if i = index then v else r i

def putElem (r : Record) (loc : Nat) (hi lo : Word) : Record :=
  writeWord (writeWord r (loc + 1) hi) (loc + 2) lo

def appendElem (r : Record) (len : Nat) (tail : Record) : Record := fun i =>
  if i < len then r i else tail (i - len)

def resetElems (r : Record) (stride : Nat) : Record := fun i =>
  if 3 ≤ i ∧ (i - 3) % stride = 0 then r i &&& 0x7fffffff else r i

inductive Edit where
  | word (index : Nat) (value : Word)
  | element (loc : Nat) (hi lo : Word)
  | append (len : Nat) (tail : Record)
  | reset (stride : Nat)

def ValidEdit : Edit → Prop
  | .word index _ => 2 ≤ index
  | .element loc _ _ => 2 ≤ loc
  | .append len _ => 2 ≤ len
  | .reset _ => True

def applyEdit (r : Record) : Edit → Record
  | .word index value => writeWord r index value
  | .element loc hi lo => putElem r loc hi lo
  | .append len tail => appendElem r len tail
  | .reset stride => resetElems r stride

def runEdits : Record → List Edit → Record
  | r, [] => r
  | r, edit :: rest => runEdits (applyEdit r edit) rest

structure Binding where
  key : Fingerprint
  ref : Ref

structure State where
  body : Ref → Record
  starts : Ref → Prop
  directoryArena : Nat → Nat
  dir : Slot → Option Binding

def Coherent (s : State) : Prop :=
  ∀ slot b, s.dir slot = some b →
    s.starts b.ref ∧ b.ref.1 = s.directoryArena slot.1 ∧ b.key = fp (s.body b.ref)

def empty (body : Ref → Record) (starts : Ref → Prop) (arenas : Nat → Nat) : State :=
  { body := body, starts := starts, directoryArena := arenas, dir := fun _ => none }

def updateBody (s : State) (r : Ref) (value : Record) : State :=
  { s with body := fun q => if q = r then value else s.body q }

def admit (s : State) (slot : Slot) (r : Ref) (value : Record) : State :=
  { body := fun q => if q = r then value else s.body q
    starts := fun q => q = r ∨ s.starts q
    directoryArena := s.directoryArena
    dir := fun i => if i = slot then some ⟨fp value, r⟩ else s.dir i }

def keyForLookup (stored : Fingerprint) (live : Option Record) : Fingerprint :=
  match live with
  | none => stored
  | some value => fp value

def flushLive (s : State) (r : Ref) (live : Option Record) : State :=
  match live with
  | none => s
  | some value => updateBody s r value

def copyBinding (s : State) (source target : Slot) : State :=
  { s with dir := fun i => if i = target then s.dir source else s.dir i }

theorem constructed_prefix (hi lo : Word) : fp (fromWords hi lo) = (hi, lo) := by
  simp [fp, fromWords]

theorem word_edit_keeps_key (r : Record) (index : Nat) (v : Word) (h : 2 ≤ index) :
    fp (writeWord r index v) = fp r := by
  have zero_ne : (0 : Nat) ≠ index := by omega
  have one_ne : (1 : Nat) ≠ index := by omega
  simp [fp, writeWord, zero_ne, one_ne]

theorem element_edit_keeps_key (r : Record) (loc : Nat) (hi lo : Word) (h : 2 ≤ loc) :
    fp (putElem r loc hi lo) = fp r := by
  unfold putElem
  rw [word_edit_keeps_key _ (loc + 2) lo (by omega)]
  exact word_edit_keeps_key r (loc + 1) hi (by omega)

theorem append_keeps_key (r tail : Record) (len : Nat) (h : 2 ≤ len) :
    fp (appendElem r len tail) = fp r := by
  have zero_lt : (0 : Nat) < len := by omega
  have one_lt : (1 : Nat) < len := by omega
  simp [fp, appendElem, zero_lt, one_lt]

theorem reset_keeps_key (r : Record) (stride : Nat) : fp (resetElems r stride) = fp r := by
  simp [fp, resetElems]

theorem valid_edit_keeps_key (r : Record) (edit : Edit) (valid : ValidEdit edit) :
    fp (applyEdit r edit) = fp r := by
  cases edit with
  | word index value => exact word_edit_keeps_key r index value valid
  | element loc hi lo => exact element_edit_keeps_key r loc hi lo valid
  | append len tail => exact append_keeps_key r tail len valid
  | reset stride => exact reset_keeps_key r stride

theorem valid_history_keeps_key (r : Record) (edits : List Edit)
    (valid : ∀ edit ∈ edits, ValidEdit edit) : fp (runEdits r edits) = fp r := by
  induction edits generalizing r with
  | nil => rfl
  | cons edit rest ih =>
    have he : ValidEdit edit := valid edit (by simp)
    have ht : ∀ e ∈ rest, ValidEdit e := fun e hmem => valid e (by simp [hmem])
    change fp (runEdits (applyEdit r edit) rest) = fp r
    exact (ih (applyEdit r edit) ht).trans (valid_edit_keeps_key r edit he)

theorem empty_is_coherent (body : Ref → Record) (starts : Ref → Prop) (arenas : Nat → Nat) :
    Coherent (empty body starts arenas) := by
  intro slot b h
  simp [empty] at h

theorem body_edit_preserves_coherence (s : State) (r : Ref) (value : Record)
    (coherent : Coherent s) (key_same : fp value = fp (s.body r)) :
    Coherent (updateBody s r value) := by
  intro slot b hd
  obtain ⟨hs, ha, hk⟩ := coherent slot b hd
  refine ⟨hs, ha, ?_⟩
  by_cases h : b.ref = r
  · simpa [updateBody, h, key_same] using hk
  · simpa [updateBody, h] using hk

theorem body_edit_other_ref (s : State) (r other : Ref) (value : Record) (h : other ≠ r) :
    (updateBody s r value).body other = s.body other := by
  simp [updateBody, h]

theorem body_edit_roundtrip (s : State) (r : Ref) (value : Record) :
    (updateBody s r value).body r = value := by
  simp [updateBody]

theorem admit_preserves_coherence (s : State) (slot : Slot) (r : Ref) (value : Record)
    (coherent : Coherent s) (same_arena : r.1 = s.directoryArena slot.1)
    (fresh_or_same : ¬s.starts r ∨ fp value = fp (s.body r)) :
    Coherent (admit s slot r value) := by
  intro i b hd
  by_cases hit : i = slot
  · subst i
    have hb : Binding.mk (fp value) r = b := by simpa [admit] using hd
    subst b
    exact ⟨Or.inl rfl, same_arena, by simp [admit]⟩
  · have hold : s.dir i = some b := by simpa [admit, hit] using hd
    obtain ⟨hs, ha, hk⟩ := coherent i b hold
    refine ⟨Or.inr hs, ha, ?_⟩
    by_cases href : b.ref = r
    · have hknown : s.starts r := href ▸ hs
      have hsame : fp value = fp (s.body r) :=
        fresh_or_same.elim (fun hbad => False.elim (hbad hknown)) id
      simpa [admit, href, hsame] using hk
    · simpa [admit, href] using hk

theorem admit_publishes_exact_start (s : State) (slot : Slot) (r : Ref) (value : Record) :
    (admit s slot r value).starts r ∧
      (admit s slot r value).dir slot = some ⟨fp value, r⟩ := by
  exact ⟨Or.inl rfl, by simp [admit]⟩

theorem admit_start_set_exact (s : State) (slot : Slot) (r other : Ref) (value : Record) :
    (admit s slot r value).starts other ↔ other = r ∨ s.starts other := by
  rfl

theorem admit_body_roundtrip (s : State) (slot : Slot) (r : Ref) (value : Record) :
    (admit s slot r value).body r = value := by
  simp [admit]

theorem admit_other_body (s : State) (slot : Slot) (r other : Ref) (value : Record) (h : other ≠ r) :
    (admit s slot r value).body other = s.body other := by
  simp [admit, h]

theorem admit_other_slot (s : State) (slot other : Slot) (r : Ref) (value : Record) (h : other ≠ slot) :
    (admit s slot r value).dir other = s.dir other := by
  simp [admit, h]

theorem admit_arena_map_unchanged (s : State) (slot : Slot) (r : Ref) (value : Record) :
    (admit s slot r value).directoryArena = s.directoryArena := by
  rfl

theorem lookup_matches_body (stored : Fingerprint) (body : Record) (live : Option Record)
    (shadow : stored = fp body) (live_agrees : ∀ value, live = some value → fp value = fp body) :
    keyForLookup stored live = fp body := by
  cases live with
  | none => simpa [keyForLookup] using shadow
  | some value => simpa [keyForLookup] using live_agrees value rfl

theorem flush_preserves_coherence (s : State) (r : Ref) (live : Option Record)
    (coherent : Coherent s)
    (live_agrees : ∀ value, live = some value → fp value = fp (s.body r)) :
    Coherent (flushLive s r live) := by
  cases live with
  | none => exact coherent
  | some value =>
    exact body_edit_preserves_coherence s r value coherent (live_agrees value rfl)

theorem cold_flush_no_change (s : State) (r : Ref) : flushLive s r none = s := by
  rfl

theorem live_flush_keeps_identity (s : State) (r : Ref) (value : Record) :
    (flushLive s r (some value)).dir = s.dir ∧
      (flushLive s r (some value)).starts = s.starts := by
  exact ⟨rfl, rfl⟩

theorem live_flush_roundtrip (s : State) (r : Ref) (value : Record) :
    (flushLive s r (some value)).body r = value := by
  simp [flushLive, updateBody]

theorem copy_preserves_coherence (s : State) (source target : Slot) (coherent : Coherent s)
    (same_arena : s.directoryArena source.1 = s.directoryArena target.1) :
    Coherent (copyBinding s source target) := by
  intro i b hd
  by_cases hit : i = target
  · subst i
    have hold : s.dir source = some b := by simpa [copyBinding] using hd
    obtain ⟨hs, ha, hk⟩ := coherent source b hold
    exact ⟨hs, ha.trans same_arena, hk⟩
  · have hold : s.dir i = some b := by simpa [copyBinding, hit] using hd
    exact coherent i b hold

theorem copy_keeps_offset_and_key (s : State) (source target : Slot) :
    (copyBinding s source target).dir target = s.dir source := by
  simp [copyBinding]

theorem copy_does_not_reallocate_records (s : State) (source target : Slot) :
    (copyBinding s source target).body = s.body ∧
      (copyBinding s source target).starts = s.starts := by
  exact ⟨rfl, rfl⟩

theorem copy_preserves_other_slot (s : State) (source target other : Slot) (h : other ≠ target) :
    (copyBinding s source target).dir other = s.dir other := by
  simp [copyBinding, h]

def wordPairs : List Fingerprint := [(0,0), (0,1), (0xffffffff,0), (0x80000000,0xffffffff)]

def editBad : List (Fingerprint × Nat) := wordPairs.flatMap fun pair =>
  (List.range 8).filterMap fun offset =>
    let r := fromWords pair.1 pair.2
    let loc := offset + 2
    if fp (putElem r loc 0xffffffff 0x80000000) ≠ pair
      || fp (appendElem r loc (fromWords 77 88)) ≠ pair
      || fp (resetElems r 3) ≠ pair || fp (resetElems r 4) ≠ pair
    then some (pair,loc) else none

def nativePrefixVectors : List (Fingerprint × Fingerprint × Fingerprint) := wordPairs.map fun pair =>
  let r := fromWords pair.1 pair.2
  (pair, fp (putElem r 2 0xffffffff 0x80000000), fp (appendElem r 5 (fromWords 77 88)))

def smallStarts : List Ref := [(0,0), (1,0)]
def smallSlots : List Slot := [(0,0), (0,1), (1,0), (1,1), (2,0), (2,1)]

def sample (pair : Fingerprint) : State :=
  { body := fun _ => fromWords pair.1 pair.2
    starts := fun r => r ∈ smallStarts
    directoryArena := fun store => if store = 2 then 1 else 0
    dir := fun slot => if slot = (0,0) then some ⟨pair,(0,0)⟩
      else if slot = (2,0) then some ⟨pair,(1,0)⟩ else none }

def boundedView (s : State) (knownStarts : List Ref) : Bool := smallSlots.all fun slot =>
  match s.dir slot with
  | none => true
  | some b => knownStarts.contains b.ref && b.ref.1 == s.directoryArena slot.1
      && b.key == fp (s.body b.ref)

def samples (pair : Fingerprint) : List (State × List Ref) :=
  let s := sample pair
  let value := putElem (s.body (0,0)) 2 9 10
  [(s, smallStarts), (updateBody s (0,0) value, smallStarts),
   (admit s (0,1) (0,1) (fromWords 77 88), smallStarts ++ [(0,1)]),
   (flushLive s (0,0) (some value), smallStarts),
   (copyBinding s (0,0) (1,0), smallStarts)]

def bindingView (entry : Option Binding) : Option (Fingerprint × Ref) :=
  entry.map fun b => (b.key,b.ref)

def bindingBad : List Fingerprint := wordPairs.filter fun pair =>
  !((samples pair).all fun item => boundedView item.1 item.2)

#eval editBad
#guard editBad.isEmpty
#eval bindingBad
#guard bindingBad.isEmpty
#guard (samples (0,0)).length = 5
#guard ((sample (0,0)).dir (1,0)).isNone
#guard bindingView ((copyBinding (sample (0,1)) (0,0) (1,0)).dir (1,0)) = some ((0,1),(0,0))
#guard !(boundedView (copyBinding (sample (0,1)) (0,0) (2,1)) smallStarts)
#guard (updateBody (sample (0,0)) (0,0) (putElem (fromWords 0 0) 2 9 10)).body (0,1) 3 = 0
#guard fp (putElem (fromWords 1 2) 0 9 10) ≠ (1,2)
#guard nativePrefixVectors.length = 4
#eval nativePrefixVectors

end TableauKeyCoherence

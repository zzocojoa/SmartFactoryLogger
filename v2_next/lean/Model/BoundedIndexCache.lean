import Init.Data.List.Lemmas
import Init.Omega

/-!
Sequential cache-view abstraction of BoundedIndexStorage.Shared.word/page/flush/
retire. Key=(store identity,page number); payload Nat is an opaque complete page
value, not a proof about Java ByteBuffer or disk sectors. Assumptions: one owner
holds the Shared monitor, no external file mutation, successful IO transfers the
entire valid page and preserves other pages. Partial/error IO aborts the JVM;
failure is modelled separately as a terminal state with no successful reads.
The source's old-store retirement occurs only after the complete rehash; this
model proves isolation and rejection after retirement, not the rehash algorithm.
General coherence theorems quantify over arbitrary cache functions/sizes. They
do not establish LRU order or finite allocation: geometry and actual eviction
tests check the separate payload bound. Bounded checks cover two initial cache
frames, three page keys, two stores sharing a page number, payloads0/1, every
dirty/clean/absent choice, and all corresponding disk bits. Actual cache/IO and
TLC semantic checks remain required. Budget: combined formal checks600s.
-/
namespace BoundedIndexCache

set_option maxRecDepth 100000
set_option maxHeartbeats 4000000

abbrev Key := Nat × Nat
structure Frame where
  value : Nat
  dirty : Bool
  deriving DecidableEq, Repr

structure State where
  disk : Key → Nat
  cache : Key → Option Frame
  running : Bool
  liveStore : Nat → Bool

def update (f : Key → α) (key : Key) (value : α) : Key → α :=
  fun q => if q = key then value else f q

def view (s : State) (key : Key) : Nat :=
  match s.cache key with | none => s.disk key | some frame => frame.value
def Clean (s : State) : Prop := ∀ key,
  match s.cache key with | none => True | some frame => frame.dirty = false → s.disk key = frame.value
def read (s : State) (key : Key) : Option Nat :=
  if s.running && s.liveStore key.1 then some (view s key) else none
def write (s : State) (key : Key) (value : Nat) : State :=
  { s with cache := update s.cache key (some ⟨value, true⟩) }
def load (s : State) (key : Key) : State :=
  match s.cache key with
  | some _ => s
  | none => { s with cache := update s.cache key (some ⟨s.disk key, false⟩) }
def flush (s : State) (key : Key) : State :=
  match s.cache key with
  | none => s
  | some frame => if frame.dirty then
      { s with disk := update s.disk key frame.value,
               cache := update s.cache key (some ⟨frame.value, false⟩) }
    else s
def evict (s : State) (key : Key) : State :=
  let saved := flush s key
  { saved with cache := update saved.cache key none }
def retire (s : State) (store : Nat) : State :=
  { s with cache := fun key => if key.1 = store then none else s.cache key,
           liveStore := fun n => if n = store then false else s.liveStore n }
def failure (s : State) : State := { s with running := false }

theorem view_write (s : State) (key q : Key) (value : Nat) :
    view (write s key value) q = if q = key then value else view s q := by
  by_cases hq : q = key <;> simp [view, write, update, hq]
theorem clean_write (s : State) (key : Key) (value : Nat) (h : Clean s) :
    Clean (write s key value) := by
  intro q
  by_cases hq : q = key
  · subst q; simp [write, update]
  · simpa [write, update, hq] using h q
theorem view_load (s : State) (key q : Key) : view (load s key) q = view s q := by
  cases hc : s.cache key with
  | none => by_cases hq : q = key <;> simp [load, hc, view, update, hq]
  | some frame => simp [load, hc]
theorem clean_load (s : State) (key : Key) (h : Clean s) : Clean (load s key) := by
  cases hc : s.cache key with
  | none =>
    intro q
    by_cases hq : q = key
    · subst q; simp [load, hc, update]
    · simpa [load, hc, update, hq] using h q
  | some frame => simpa [load, hc] using h
theorem view_flush (s : State) (key q : Key) : view (flush s key) q = view s q := by
  cases hc : s.cache key with
  | none => simp [flush, hc]
  | some frame =>
    cases hf : frame.dirty with
    | false => simp [flush, hc, hf]
    | true => by_cases hq : q = key <;> simp [flush, hc, hf, view, update, hq]
theorem clean_flush (s : State) (key : Key) (h : Clean s) : Clean (flush s key) := by
  cases hc : s.cache key with
  | none => simpa [flush, hc] using h
  | some frame =>
    cases hf : frame.dirty with
    | false => simpa [flush, hc, hf] using h
    | true =>
      intro q
      by_cases hq : q = key
      · subst q; simp [flush, hc, hf, update]
      · simpa [flush, hc, hf, update, hq] using h q
theorem view_evict (s : State) (key q : Key) (h : Clean s) :
    view (evict s key) q = view s q := by
  cases hc : s.cache key with
  | none => by_cases hq : q = key <;> simp [evict, flush, hc, view, update, hq]
  | some frame =>
    cases hf : frame.dirty with
    | false =>
      have saved : s.disk key = frame.value := by simpa [hc, hf] using h key
      by_cases hq : q = key <;> simp [evict, flush, hc, hf, view, update, hq, saved]
    | true => by_cases hq : q = key <;> simp [evict, flush, hc, hf, view, update, hq]
theorem clean_evict (s : State) (key : Key) (h : Clean s) : Clean (evict s key) := by
  intro q
  by_cases hq : q = key
  · subst q; simp [evict, update]
  · simpa [evict, update, hq] using (clean_flush s key h) q
theorem retired_read_rejected (s : State) (store page : Nat) :
    read (retire s store) (store, page) = none := by
  simp [read, retire]
theorem other_store_isolated (s : State) (store : Nat) (key : Key) (h : key.1 ≠ store) :
    read (retire s store) key = read s key := by
  simp [read, retire, view, h]
theorem clean_retire (s : State) (store : Nat) (h : Clean s) : Clean (retire s store) := by
  intro q
  by_cases hq : q.1 = store
  · simp [retire, hq]
  · simpa [retire, hq] using h q
theorem failed_read_rejected (s : State) (key : Key) : read (failure s) key = none := by
  simp [read, failure]

def keys : List Key := [(0, 0), (1, 0), (0, 1)]
def choices : List (Option Frame) := [none, some ⟨0, false⟩, some ⟨0, true⟩,
  some ⟨1, false⟩, some ⟨1, true⟩]
def initial : State := ⟨fun _ => 0, fun _ => none, true, fun _ => true⟩
def sampleDisk (bits : Nat) (key : Key) : Nat :=
  if key = (0, 0) then bits % 2
  else if key = (1, 0) then bits / 2 % 2
  else if key = (0, 1) then bits / 4 % 2 else 0
def sampleCache (first second : Option Frame) (key : Key) : Option Frame :=
  if key = (0, 0) then first else if key = (1, 0) then second else none
def samples : List State := (List.range 8).flatMap fun bits => choices.flatMap fun first =>
  choices.map fun second => { initial with disk := sampleDisk bits, cache := sampleCache first second }
def cleanAt (s : State) (key : Key) : Bool := match s.cache key with
  | none => true | some f => f.dirty || decide (s.disk key = f.value)
def sameViews (s t : State) : Bool := keys.all fun q => decide (view s q = view t q)
def bad : List Nat := (samples.zipIdx).filterMap fun (s, number) =>
  if keys.all (cleanAt s) then
    if keys.all (fun key => sameViews (load s key) s && sameViews (flush s key) s
      && sameViews (evict s key) s) then none else some number
  else none
def twoDirty : State := write (write initial (0, 0) 1) (1, 0) 2

#eval bad
#guard bad = []
#guard samples.length = 200
#guard twoDirty.cache (0, 0) = some ⟨1, true⟩
#guard twoDirty.cache (1, 0) = some ⟨2, true⟩
#guard view (evict twoDirty (0, 0)) (0, 0) = 1
#guard view (load (evict twoDirty (0, 0)) (0, 1)) (1, 0) = 2
#guard read (retire twoDirty 0) (0, 0) = none
#guard read (retire twoDirty 0) (1, 0) = some 2
#guard read (failure twoDirty) (1, 0) = none

-- Concrete observation vectors for the separately executed Java cache fixture.
def evicted : State := evict (evict twoDirty (0, 0)) (1, 0)
def thirdWrite : State := write evicted (0, 1) 3
def evictedAll : State := evict (evict (evict thirdWrite (0, 0)) (1, 0)) (0, 1)
def vectorStates : List (String × State) := [("initial", initial), ("twoDirty", twoDirty),
  ("evicted", evicted), ("thirdWrite", thirdWrite), ("evictedAll", evictedAll), ("retired", retire evictedAll 0)]
def cacheVectors : List (String × List (Option Nat)) := vectorStates.map fun (name, s) =>
  (name, keys.map (read s))
#eval cacheVectors
#guard cacheVectors.length = 6

end BoundedIndexCache

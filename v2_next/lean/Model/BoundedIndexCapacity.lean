import Init.Data.List.Lemmas
import Init.Data.Nat.Lemmas
import Init.Omega

/-!
Sequential occupancy arithmetic for the selected verifier-only source
C:/Users/user/Desktop/SmartFactory/IDXCACHE_PREP_20261119_bc24166a/candidate-java/
BoundedIndexStorage.java:16-20,112-151,171-193,206-224,227-233.
Shared.roomForChannel/page evicts one entry at equality BEFORE admitting one;
hits do not admit entries, retire removes some entries, clear removes all.
One Shared monitor serializes these successful operations. Occupancy is a
nonnegative Java signed32 count, initially <= a positive signed32 limit. Nat
models only that nonnegative domain, with explicit signed32 hypotheses below.
Failed IO aborts instead of executing a successful admission; IO atomicity,
dirty-page content, LRU identity/order, aliasing and rehash are separate proofs.
The bound is cache-owned entry payload. It is NOT a claim about GC-retained
objects, JVM/OS/native RAM, all process descriptors or minimum physical RAM.
Bounded search covers limits1..33 and all counts0..limit+1, plus selected32768
with counts0..32769; invalid initial counts are outside the stated invariant.
Reach checks fill from0 through the actual32/32768 boundaries and one extra
miss. Generic proofs quantify over all positive limits and finite histories.
Individual formal command120s; whole shared project600s. No native calls here.
-/
namespace BoundedIndexCapacity

set_option maxRecDepth 100000
set_option maxHeartbeats 8000000

def javaMax : Nat := 2147483647
def pageBytes : Nat := 8192
def maxPages : Nat := 32768
def maxChannels : Nat := 32

/-- Shared.roomForChannel:112-119; Shared.page:176-182, before successful insert. -/
def roomForEntry (count limit : Nat) : Nat :=
  if count = limit then count - 1 else count
def admit (count limit : Nat) : Nat := roomForEntry count limit + 1
def hit (count : Nat) : Nat := count
def retire (count removed : Nat) : Nat := count - removed
def clear (_count : Nat) : Nat := 0
def payload (count : Nat) : Nat := count * pageBytes
def Invariant (limit count : Nat) : Prop := count ≤ limit
instance (limit count : Nat) : Decidable (Invariant limit count) := by
  unfold Invariant
  infer_instance

inductive Event where
  | miss | hit | retire (removed : Nat) | clear
  deriving Repr, DecidableEq

def step (limit count : Nat) (event : Event) : Nat :=
  match event with
  | .miss => admit count limit
  | .hit => hit count
  | .retire removed => retire count removed
  | .clear => clear count
def run (limit initial : Nat) (events : List Event) : Nat :=
  events.foldl (step limit) initial
def filled (limit steps : Nat) : Nat := run limit 0 (List.replicate steps .miss)

theorem room_has_space (count limit : Nat) (positive : 0 < limit)
    (bounded : count ≤ limit) : roomForEntry count limit < limit := by
  unfold roomForEntry
  split <;> omega
theorem admit_bounded (count limit : Nat) (positive : 0 < limit)
    (bounded : Invariant limit count) : Invariant limit (admit count limit) := by
  have space := room_has_space count limit positive bounded
  unfold Invariant admit
  omega
theorem hit_preserves_count (count : Nat) : hit count = count := by
  rfl
theorem retire_never_increases (count removed : Nat) : retire count removed ≤ count := by
  unfold retire
  omega
theorem clear_is_empty (count : Nat) : clear count = 0 := by
  rfl
theorem step_bounded (count limit : Nat) (event : Event) (positive : 0 < limit)
    (bounded : Invariant limit count) : Invariant limit (step limit count event) := by
  cases event with
  | miss => exact admit_bounded count limit positive bounded
  | hit => exact bounded
  | retire removed =>
    exact Nat.le_trans (retire_never_increases count removed) bounded
  | clear => exact Nat.zero_le limit
theorem finite_history_bounded (initial limit : Nat) (events : List Event)
    (positive : 0 < limit) (bounded : Invariant limit initial) :
    Invariant limit (run limit initial events) := by
  induction events generalizing initial with
  | nil => exact bounded
  | cons event events ih =>
    exact ih (step limit initial event) (step_bounded initial limit event positive bounded)
theorem admitted_count_fits_java (count limit : Nat) (positive : 0 < limit)
    (limitFits : limit ≤ javaMax) (bounded : count ≤ limit) :
    admit count limit ≤ javaMax := by
  exact Nat.le_trans (admit_bounded count limit positive bounded) limitFits
theorem selected_page_bound (count : Nat) (bounded : count ≤ maxPages) :
    admit count maxPages ≤ 32768 := by
  exact admit_bounded count maxPages (by decide) bounded
theorem selected_channel_bound (count : Nat) (bounded : count ≤ maxChannels) :
    admit count maxChannels ≤ 32 := by
  exact admit_bounded count maxChannels (by decide) bounded
theorem selected_payload_bound (count : Nat) (bounded : count ≤ maxPages) :
    payload (admit count maxPages) ≤ 268435456 := by
  have bound := selected_page_bound count bounded
  unfold payload pageBytes
  omega
theorem selected_payload_exact : payload maxPages = 268435456 := by
  decide
theorem fixture_slots_fit_java : (maxPages + 37) * (pageBytes / 16) ≤ javaMax := by
  decide

-- Every valid occupancy, not just empty/full examples, is checked at each limit.
def smallInputs : List (Nat × Nat) := (List.range 34).flatMap fun limit =>
  if 0 < limit then (List.range (limit + 2)).map fun count => (limit, count) else []
def selectedInputs : List (Nat × Nat) := (List.range (maxPages + 2)).map fun count =>
  (maxPages, count)
def boundedInputs : List (Nat × Nat) := smallInputs ++ selectedInputs
def badAdmissions : List (Nat × Nat) := boundedInputs.filter fun (limit, count) =>
  decide (count ≤ limit) && !(decide (admit count limit ≤ limit))
def badRemovals : List (Nat × Nat) := boundedInputs.filter fun (count, removed) =>
  !(decide (retire count removed ≤ count))
def badPayloads : List Nat := (List.range (maxPages + 1)).filter fun count =>
  !(decide (payload (admit count maxPages) ≤ 268435456))

#eval badAdmissions
#eval badRemovals
#eval badPayloads
#guard badAdmissions = []
#guard badRemovals = []
#guard badPayloads = []
#guard boundedInputs.any (fun (limit, count) => limit == 32768 && count == 32769)
#guard boundedInputs.any (fun (limit, count) => limit == 33 && count == 34)
#guard filled maxChannels maxChannels = maxChannels
#guard filled maxChannels (maxChannels + 1) = maxChannels
#guard filled maxPages maxPages = maxPages
#guard filled maxPages (maxPages + 1) = maxPages
#guard hit maxPages = maxPages
#guard retire maxPages maxPages = 0
#guard clear maxPages = 0
#guard (maxPages + 37) * (pageBytes / 16) = 16796160
#guard maxChannels + 16 = 48

def vectors : List (Nat × Nat) := [(1,0),(1,1),(8,0),(8,7),(8,8),
  (32,0),(32,1),(32,31),(32,32),(32768,0),(32768,1),(32768,32767),(32768,32768)]
#eval do
  for (limit, count) in vectors do
    IO.println s!"CAPACITY_VECTOR limit={limit},count={count},room={roomForEntry count limit},admitted={admit count limit}"
  for count in [0,1,32767,32768] do
    IO.println s!"PAYLOAD_VECTOR count={count},bytes={payload count}"
  IO.println s!"SELECTED_CAPACITY pages={maxPages},channels={maxChannels},payload={payload maxPages},fixture_slots={(maxPages + 37) * (pageBytes / 16)},fixture_stores={maxChannels + 16}"

end BoundedIndexCapacity

------------------------- MODULE TableauRelocation -------------------------
EXTENDS Naturals, Integers, FiniteSets, Sequences, TLC

(* Bounded sequential-owner model of the sealed experimental adapter:
   Desktop/SmartFactory/IDXREHASH_PREP_20261119_7a65d19c/candidate-java/
   TableauNodePtrTable.java:329-342, 519-550; TableauRecordStorage.java:169-186.
   The directory is PUBLISHED BEFORE copying, as in the Java implementation.
   One graph owner runs grow; no public table calls or alias mutations interleave.
   liveKey's LOCK section is one step. No condition variables or competing lock
   owners exist in this scoped model. Keys/payloads already have valid starts,
   the same Arena, and coherent FP prefixes (TableauKeyCoherence assumptions).
   Empty offset is -1; both key 0 and offset 0 are ordinary occupied values.
   All injective source layouts are explored, even layouts stronger than the
   original table's load/hash constraints. 'live' is the set of offsets whose
   ONE lookup observes a nonnull alias (held, HOT or uncleared weak). Every
   subset is explored; this also overapproximates GC choices between visits.
   Keys are bounded representatives of zero, colliding and wrapping low31 hashes;
   signed/high-word representation, physical offsets, cache/weak-GC timing,
   integer overflow, small/fallback branches and crash durability are NOT proved.
   Each successful IO completes. Failure can stop before any listed phase and
   retains a possibly partial published target; no rollback/clean return follows.
   Torn writes/retire side effects on failure are not modelled as known contents.
   Weak fairness means an enabled owner eventually executes; it is not an OS
   scheduling or runtime bound. The tiny slot counts abstract the >4095 branch;
   the separate native 8191/4194303-slot fixtures cover actual branch selection.
*)

CONSTANTS OldSlots, Items, KeyMode, FailAt
ASSUME /\ OldSlots \in Nat \ {0}
       /\ Items \in 0..OldSlots
       /\ KeyMode \in {"collide", "wrap", "spread"}
       /\ FailAt \subseteq {"allocate", "scan", "flush", "seek", "key", "offset", "advance", "retire"}

Old == 0..(OldSlots - 1)
Ids == 0..(Items - 1)
Capacity == 2 * OldSlots + 1
Slots == 0..(Capacity - 1)
Empty == -1
Arena == 7
Key(id) == CASE KeyMode = "collide" -> id * Capacity
            [] KeyMode = "wrap" -> IF id = 0 THEN 0 ELSE id * Capacity + Capacity - 1
            [] OTHER -> id
Hash(key) == key % Capacity
Keys == {Key(id) : id \in Ids} \cup {0}

VARIABLES source, live, s
vars == <<source, live, s>>

Occupied(dir) == {j \in Slots : dir[j] # Empty}
Values(dir) == {dir[j] : j \in Occupied(dir)}
ExpectedPrefix == ({source[j] : j \in 0..(s.i - 1)} \ {Empty})
                  \cup IF s.pc = "advance" THEN {s.offset} ELSE {}

(* Independent reference: minimum probe distance, not the candidate's loop. *)
FirstEmpty(dir, key) ==
  LET distance == CHOOSE d \in Slots :
        /\ dir[(Hash(key) + d) % Capacity] = Empty
        /\ \A e \in 0..(d - 1) : dir[(Hash(key) + e) % Capacity] # Empty
  IN (Hash(key) + distance) % Capacity

Init ==
  /\ source \in [Old -> Ids \cup {Empty}]
  /\ {source[j] : j \in Old} \ {Empty} = Ids
  /\ \A a,b \in Old : (source[a] # Empty /\ source[a] = source[b]) => a = b
  /\ live \in SUBSET Ids
  /\ s = [pc |-> "allocate", published |-> FALSE, newArena |-> Arena,
           i |-> 0, offset |-> Empty, key |-> 0, probe |-> 0, steps |-> 0,
           keys |-> [j \in Slots |-> 0], elems |-> [j \in Slots |-> Empty],
           reference |-> [j \in Slots |-> Empty], copied |-> {},
           retired |-> FALSE, failed |-> FALSE, count |-> Items,
           writes |-> [id \in Ids |-> 0], body |-> [id \in Ids |-> 0]]

Allocate ==
  /\ s.pc = "allocate"
  /\ s' = [s EXCEPT !.pc = "scan", !.published = TRUE, !.newArena = Arena]

Scan ==
  /\ s.pc = "scan"
  /\ IF s.i = OldSlots
        THEN s' = [s EXCEPT !.pc = "retire"]
        ELSE IF source[s.i] = Empty
          THEN s' = [s EXCEPT !.i = @ + 1]
          ELSE s' = [s EXCEPT !.pc = "flush", !.offset = source[s.i]]

Flush ==
  /\ s.pc = "flush"
  /\ s' = [s EXCEPT !.pc = "seek", !.key = Key(s.offset),
            !.probe = Hash(Key(s.offset)), !.steps = 0,
            !.writes[s.offset] = @ + IF s.offset \in live THEN 1 ELSE 0,
            !.body[s.offset] = IF s.offset \in live THEN 1 ELSE @]

Seek ==
  /\ s.pc = "seek"
  /\ IF s.elems[s.probe] = Empty
        THEN s' = [s EXCEPT !.pc = "key"]
        ELSE s' = [s EXCEPT !.probe = (@ + 1) % Capacity, !.steps = @ + 1]

Destination == s.probe
WriteKey ==
  /\ s.pc = "key"
  /\ s' = [s EXCEPT !.pc = "offset", !.keys[Destination] = s.key]

WriteOffset ==
  /\ s.pc = "offset"
  /\ s' = [s EXCEPT !.pc = "advance", !.elems[Destination] = s.offset,
            !.reference[FirstEmpty(s.reference, Key(s.offset))] = s.offset,
            !.copied = @ \cup {s.offset}]

Advance ==
  /\ s.pc = "advance"
  /\ s' = [s EXCEPT !.pc = "scan", !.i = @ + 1, !.offset = Empty]

Retire ==
  /\ s.pc = "retire"
  /\ s' = [s EXCEPT !.pc = "done", !.retired = TRUE]

OwnerStep ==
  /\ ~s.failed
  /\ (Allocate \/ Scan \/ Flush \/ Seek \/ WriteKey \/ WriteOffset \/ Advance \/ Retire)
  /\ UNCHANGED <<source, live>>

Fail ==
  /\ ~s.failed /\ s.pc \in FailAt
  /\ s' = [s EXCEPT !.failed = TRUE]
  /\ UNCHANGED <<source, live>>

Terminal == (s.failed \/ s.pc = "done") /\ UNCHANGED vars
Next == OwnerStep \/ Fail \/ Terminal
Spec == Init /\ [][Next]_vars /\ WF_vars(OwnerStep)

TypeOK ==
  /\ source \in [Old -> Ids \cup {Empty}] /\ live \subseteq Ids
  /\ s.pc \in {"allocate", "scan", "flush", "seek", "key", "offset", "advance", "retire", "done"}
  /\ s.published \in BOOLEAN /\ s.retired \in BOOLEAN /\ s.failed \in BOOLEAN
  /\ s.i \in 0..OldSlots /\ s.offset \in Ids \cup {Empty}
  /\ s.key \in Keys /\ s.probe \in Slots /\ s.steps \in Nat
  /\ s.keys \in [Slots -> Keys] /\ s.elems \in [Slots -> Ids \cup {Empty}]
  /\ s.reference \in [Slots -> Ids \cup {Empty}] /\ s.copied \subseteq Ids
  /\ s.writes \in [Ids -> Nat] /\ s.body \in [Ids -> {0,1}] /\ s.count \in Nat

SameArena == s.published => s.newArena = Arena
CountPreserved == s.count = Items
PrefixConservation == Values(s.elems) = s.copied /\ s.copied = ExpectedPrefix
NoDuplicateOffsets == Cardinality(Occupied(s.elems)) = Cardinality(s.copied)
DirectoryKeys == \A j \in Occupied(s.elems) : s.keys[j] = Key(s.elems[j])
FirstEmptyOrder == s.elems = s.reference
FlushBeforeBinding == \A id \in (s.copied \cap live) : s.body[id] = 1
WriteBound == \A id \in Ids : s.writes[id] <= 1 /\ (id \notin live => s.writes[id] = 0)
ProbeBound == s.pc \in {"seek", "key", "offset"} =>
  /\ s.steps < Capacity
  /\ s.probe = (Hash(Key(s.offset)) + s.steps) % Capacity
  /\ \A d \in 0..(s.steps - 1) : s.elems[(Hash(Key(s.offset)) + d) % Capacity] # Empty
NoPrematureRetire == s.retired => s.copied = Ids /\ s.i = OldSlots
NoFalseReturn == s.failed => s.pc # "done"
PublishedBeforeCopy == s.pc # "allocate" => s.published
LookupComplete == s.pc = "done" =>
  /\ s.retired /\ s.copied = Ids /\ Cardinality(Occupied(s.elems)) = Items
  /\ \A id \in Ids : \E d \in Slots :
       /\ s.elems[(Hash(Key(id)) + d) % Capacity] = id
       /\ \A e \in 0..(d - 1) : s.elems[(Hash(Key(id)) + e) % Capacity] # Empty
Terminates == <>(s.pc = "done" \/ s.failed)

ZeroCopied == 0 \in s.copied
Collision == s.pc = "seek" /\ s.elems[s.probe] # Empty
Wrapped == s.pc = "seek" /\ s.steps > 0 /\ s.probe < Hash(Key(s.offset))
KeyWithoutOffset == s.pc = "offset" /\ s.elems[s.probe] = Empty
PartialPublishedFailure == s.failed /\ s.published /\ s.copied # {} /\ s.copied # Ids /\ ~s.retired
Completed == s.pc = "done"
=============================================================================

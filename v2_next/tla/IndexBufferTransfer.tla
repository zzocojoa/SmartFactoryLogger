------------------------- MODULE IndexBufferTransfer -------------------------
EXTENDS Naturals, Integers, FiniteSets, Sequences, TLC

(* Hand-written bounded model of the UNADOPTED verifier-only candidate:
   scripts/temperature-pair-verification/index-storage-reuse/
   BoundedIndexStorage.java:46-66 (checked Store access), 69-90 (store/page
   identity and reusable Page), 161-213 (flush, page miss, synchronized word),
   216-239 (unchanged retirement/flushAndClear), 252-258 (fatal IO halt).
   Compared with the WHOLE original index-storage-cache/BoundedIndexStorage.java.

   The Shared monitor encloses ALL page lookup, IO, ownership transfer and word
   access. Explicit IO phases below expose partial progress/error boundaries
   while retaining that SAME monitor; they are NOT unlocked interleavings.
   A single serialized caller represents any ordering of the bounded requests.
   There are no condition variables, parked waiters, escaped Pages or competing
   lock acquisitions in this scope. Calls never access a retired Store.

   A two-cell full page abstracts 8192 bytes; the last page of each of two
   distinct stores has one valid cell. Checked requests cannot address its
   stale suffix. Cells abstract already encoded long values, not byte order or
   Java integer arithmetic. Initial files are completely initialized to zero.
   Writes toggle a cell between 0 and 1; request order/cell/read-or-write are
   arbitrary in Plan="any". Plan="transfer" is an additional five-call fixture.
   Retirement is only after the caller's complete external copy; it discards
   this Store's pages without a flush, exactly as the unchanged method does.
   Cleanup is final flushAndClear or retirement of both stores. Arbitrary
   early cleanup/re-creation, table copying and channel LRU are outside scope.

   Successful IO advances by one representative cell until the COMPLETE valid
   prefix is written/read. FailAt can terminate at every incomplete read/write
   prefix, including before any progress; no successful return follows halt.
   File open/size/progress errors are represented by that fatal transition.
   No OOM, JVM/OS/native memory, filesystem persistence after crash, buffer GC,
   low-level memory ordering, timing bound, full-TLC or whole-program verdict
   is claimed. Dead buffer ids represent unreachable objects, NOT a retained
   free pool; fresh objects may reuse an abstract id. Thus Capacity bounds live
   cache/in-flight owners, not total allocation or committed JVM heap.
   Capacity=1,2,3 are abstractions of the shipped 32768-page cache.
   Weak fairness means an enabled serialized owner eventually executes; no
   fairness is imposed on the optional fault or request selection.
*)

CONSTANTS Capacity, Calls, Cleanup, Plan, FailAt
ASSUME /\ Capacity \in 1..3
       /\ Calls \in 0..5
       /\ Cleanup \in {"clear", "retire"}
       /\ Plan \in {"any", "transfer"}
       /\ FailAt \subseteq {"flush", "read"}

Block == 2
Stores == {1, 2}
Keys == Stores \X {0, 1}
Buffers == 1..(Capacity + 1)
Length(key) == IF key[2] = 0 THEN Block ELSE 1
Cells(key) == 1..Length(key)
(* Uniform integer ownership tags avoid comparing a tuple key to a string in TLC.
   -1 is the in-flight replacement, 0 is unreachable, 1..4 are the four keys. *)
CacheOwner(key) == 1 + 2 * (key[1] - 1) + key[2]
EmptyCache == [key \in Keys |-> 0]
ZeroPage == [i \in 1..Block |-> 0]
AllRequests == {[key |-> key, cell |-> i, write |-> write] :
                   key \in Keys, i \in 1..Block, write \in BOOLEAN}
Requests == {request \in AllRequests : request.cell \in Cells(request.key)}
Script == <<[key |-> <<1,1>>, cell |-> 1, write |-> TRUE],
            [key |-> <<2,0>>, cell |-> 2, write |-> TRUE],
            [key |-> <<1,0>>, cell |-> 1, write |-> FALSE],
            [key |-> <<2,1>>, cell |-> 1, write |-> TRUE],
            [key |-> <<2,0>>, cell |-> 2, write |-> FALSE]>>
Choices(n) == IF Plan = "any" THEN Requests ELSE {Script[n]}

VARIABLE s
vars == <<s>>

CachedKeys == {key \in Keys : s.cache[key] # 0}
CachedBuffers == {s.cache[key] : key \in CachedKeys}
LiveBuffers == CachedBuffers \cup (IF s.pending = 0 THEN {} ELSE {s.pending})
FreshBuffer(excluded) == CHOOSE b \in ((Buffers \ CachedBuffers) \ {excluded}) : TRUE
AcquireBuffer(old) == IF old = 0 THEN FreshBuffer(0) ELSE old
Without(sequence, key) == SelectSeq(sequence, LAMBDA value : value # key)
Touched(key) == Append(Without(s.lru, key), key)
ReadResult == s.memory[s.active][s.cell]
ValueToWrite == 1 - s.shadow[s.request][s.cell]

Init ==
  /\ s = [pc |-> "idle", locked |-> FALSE, calls |-> 0,
           request |-> <<1,0>>, cell |-> 1, write |-> FALSE, active |-> 0,
           pending |-> 0, wasFull |-> FALSE, victim |-> <<1,0>>, victimBuf |-> 0,
           loaded |-> 0, flushKey |-> <<1,0>>, afterFlush |-> "detach",
           todo |-> {}, retired |-> {}, failed |-> FALSE,
           failureReturns |-> 0, failedPhase |-> "none", returned |-> <<>>,
           cache |-> EmptyCache, lru |-> <<>>,
           owner |-> [b \in Buffers |-> 0],
           memory |-> [b \in Buffers |-> ZeroPage],
           position |-> [b \in Buffers |-> 0],
           limit |-> [b \in Buffers |-> Block],
           dirty |-> [key \in Keys |-> FALSE],
           disk |-> [key \in Keys |-> ZeroPage],
           shadow |-> [key \in Keys |-> ZeroPage]]

StartWord ==
  /\ s.pc = "idle" /\ s.calls < Calls
  /\ \E request \in Choices(s.calls + 1) :
       LET hit == s.cache[request.key]
           full == hit = 0 /\ Cardinality(CachedKeys) = Capacity
       IN s' = [s EXCEPT !.locked = TRUE, !.request = request.key,
                 !.cell = request.cell, !.write = request.write,
                 !.active = hit, !.wasFull = full, !.victimBuf = 0,
                 !.pc = IF hit # 0 THEN "word"
                         ELSE IF full THEN "victim" ELSE "allocate",
                 !.lru = IF hit # 0 THEN Touched(request.key) ELSE @]

ChooseVictim ==
  /\ s.pc = "victim"
  /\ LET key == Head(s.lru)
     IN s' = [s EXCEPT !.victim = key, !.victimBuf = s.cache[key],
               !.flushKey = key, !.afterFlush = "detach",
               !.pc = IF s.dirty[key] THEN "flushReset" ELSE "detach"]

ResetFlush ==
  /\ s.pc = "flushReset"
  /\ LET b == s.cache[s.flushKey]
     IN s' = [s EXCEPT !.pc = "flush", !.position[b] = 0,
               !.limit[b] = Length(s.flushKey)]

FlushCell ==
  /\ s.pc = "flush"
  /\ LET b == s.cache[s.flushKey]
         i == s.position[b] + 1
     IN /\ s.position[b] < s.limit[b]
        /\ s' = [s EXCEPT !.disk[s.flushKey][i] = s.memory[b][i],
                  !.position[b] = @ + 1]

FinishFlush ==
  /\ s.pc = "flush"
  /\ s.position[s.cache[s.flushKey]] = Length(s.flushKey)
  /\ s' = [s EXCEPT !.dirty[s.flushKey] = FALSE, !.pc = s.afterFlush]

DetachVictim ==
  /\ s.pc = "detach"
  /\ LET b == AcquireBuffer(s.victimBuf)
     IN s' = [s EXCEPT !.cache[s.victim] = 0,
               !.lru = Without(s.lru, s.victim), !.dirty[s.victim] = FALSE,
               !.owner = [address \in Buffers |->
                 IF address = b THEN -1
                 ELSE IF address = s.victimBuf THEN 0 ELSE s.owner[address]],
               !.pending = b, !.pc = "reset"]

Allocate ==
  /\ s.pc = "allocate"
  /\ LET b == AcquireBuffer(0)
     IN s' = [s EXCEPT !.pending = b, !.owner[b] = -1,
               !.memory[b] = ZeroPage, !.position[b] = 0, !.limit[b] = Block,
               !.pc = "reset"]

ResetForRead ==
  /\ s.pc = "reset"
  /\ LET b == s.pending
     IN s' = [s EXCEPT !.position[b] = 0, !.limit[b] = Length(s.request),
               !.loaded = 0, !.pc = "read"]

ReadCell ==
  /\ s.pc = "read" /\ s.loaded < Length(s.request)
  /\ LET b == s.pending
         i == s.position[b] + 1
     IN /\ s.position[b] < s.limit[b]
        /\ s' = [s EXCEPT !.memory[b][i] = s.disk[s.request][i],
                  !.position[b] = @ + 1, !.loaded = @ + 1]

Publish ==
  /\ s.pc = "read" /\ s.loaded = Length(s.request)
  /\ s' = [s EXCEPT !.cache[s.request] = s.pending,
            !.owner[s.pending] = CacheOwner(s.request), !.lru = Touched(s.request),
            !.active = s.pending, !.pending = 0, !.pc = "word"]

Word ==
  /\ s.pc = "word"
  /\ LET value == IF s.write THEN ValueToWrite ELSE ReadResult
         expected == IF s.write THEN ValueToWrite ELSE s.shadow[s.request][s.cell]
     IN s' = [s EXCEPT
               !.memory[s.active][s.cell] = IF s.write THEN value ELSE @,
               !.shadow[s.request][s.cell] = IF s.write THEN value ELSE @,
               !.dirty[s.request] = s.write \/ @,
               !.returned = Append(@, [value |-> value, expected |-> expected]),
               !.calls = @ + 1, !.active = 0, !.wasFull = FALSE,
               !.locked = FALSE, !.pc = "idle"]

StartCleanup ==
  /\ s.pc = "idle" /\ s.calls = Calls
  /\ s' = [s EXCEPT !.locked = TRUE, !.todo = CachedKeys,
            !.pc = IF Cleanup = "clear" THEN "clearSelect" ELSE "retire"]

SelectClearPage ==
  /\ s.pc = "clearSelect"
  /\ IF s.todo = {}
       THEN s' = [s EXCEPT !.pc = "clearDrop"]
       ELSE \E key \in s.todo :
         s' = [s EXCEPT !.todo = @ \ {key}, !.flushKey = key,
                !.afterFlush = "clearSelect",
                !.pc = IF s.dirty[key] THEN "flushReset" ELSE "clearSelect"]

ClearDrop ==
  /\ s.pc = "clearDrop"
  /\ s' = [s EXCEPT !.cache = EmptyCache, !.lru = <<>>,
            !.owner = [b \in Buffers |-> 0],
            !.dirty = [key \in Keys |-> FALSE],
            !.pc = "done", !.locked = FALSE]

Retire ==
  /\ s.pc = "retire"
  /\ IF s.retired = Stores
       THEN s' = [s EXCEPT !.pc = "done", !.locked = FALSE]
       ELSE \E store \in Stores \ s.retired :
         LET removed == {key \in Keys : key[1] = store}
             kept == CachedKeys \ removed
         IN s' = [s EXCEPT
                   !.cache = [key \in Keys |-> IF key \in removed THEN 0 ELSE s.cache[key]],
                   !.lru = SelectSeq(@, LAMBDA key : key[1] # store),
                   !.owner = [b \in Buffers |->
                     IF b \in {s.cache[key] : key \in kept} THEN s.owner[b] ELSE 0],
                   !.dirty = [key \in Keys |-> IF key \in removed THEN FALSE ELSE s.dirty[key]],
                   !.retired = @ \cup {store}]

OwnerStep == StartWord \/ ChooseVictim \/ ResetFlush \/ FlushCell \/ FinishFlush
             \/ DetachVictim \/ Allocate \/ ResetForRead \/ ReadCell \/ Publish
             \/ Word \/ StartCleanup \/ SelectClearPage \/ ClearDrop \/ Retire

Fail ==
  /\ ~s.failed /\ s.pc \in FailAt
  /\ IF s.pc = "read" THEN s.loaded < Length(s.request)
                         ELSE s.position[s.cache[s.flushKey]] < Length(s.flushKey)
  /\ s' = [s EXCEPT !.failed = TRUE, !.failedPhase = s.pc,
            !.failureReturns = Len(s.returned), !.pc = "fatal"]

Terminal == s.pc \in {"done", "fatal"} /\ UNCHANGED vars
Next == OwnerStep \/ Fail \/ Terminal
Spec == Init /\ [][Next]_vars /\ WF_vars(OwnerStep)

TypeOK ==
  /\ s.pc \in {"idle", "victim", "flushReset", "flush", "detach", "allocate",
                "reset", "read", "word", "clearSelect", "clearDrop", "retire", "done", "fatal"}
  /\ s.locked \in BOOLEAN /\ s.failed \in BOOLEAN /\ s.wasFull \in BOOLEAN
  /\ s.calls \in 0..Calls /\ s.cell \in Cells(s.request) /\ s.write \in BOOLEAN
  /\ s.request \in Keys /\ s.victim \in Keys /\ s.flushKey \in Keys
  /\ s.active \in Buffers \cup {0} /\ s.pending \in Buffers \cup {0}
  /\ s.victimBuf \in Buffers \cup {0} /\ s.loaded \in 0..Block
  /\ s.afterFlush \in {"detach", "clearSelect"} /\ s.todo \subseteq Keys
  /\ s.retired \subseteq Stores /\ s.failedPhase \in {"none", "flush", "read"}
  /\ s.failureReturns \in 0..Calls
  /\ s.cache \in [Keys -> Buffers \cup {0}]
  /\ s.lru \in Seq(Keys) /\ Len(s.lru) <= Capacity
  /\ {s.lru[i] : i \in 1..Len(s.lru)} = CachedKeys
  /\ Len(s.lru) = Cardinality(CachedKeys)
  /\ s.owner \in [Buffers -> -1..4]
  /\ s.memory \in [Buffers -> [1..Block -> {0,1}]]
  /\ s.position \in [Buffers -> 0..Block] /\ s.limit \in [Buffers -> 0..Block]
  /\ s.dirty \in [Keys -> BOOLEAN]
  /\ s.disk \in [Keys -> [1..Block -> {0,1}]]
  /\ s.shadow \in [Keys -> [1..Block -> {0,1}]]
  /\ s.returned \in Seq([value : {0,1}, expected : {0,1}])
  /\ Len(s.returned) = s.calls

MonitorHeld == s.locked = (s.pc \notin {"idle", "done"})
OneBufferOwner ==
  /\ \A key \in CachedKeys : s.owner[s.cache[key]] = CacheOwner(key)
  /\ \A b \in Buffers :
       /\ (s.owner[b] = 0) = (b \notin LiveBuffers)
       /\ (s.owner[b] = -1) = (b = s.pending)
       /\ \A key \in Keys : (s.owner[b] = CacheOwner(key)) = (s.cache[key] = b)
CapacityBound == Cardinality(LiveBuffers) <= Capacity
DirectTransfer == (s.wasFull /\ s.pc \in {"reset", "read"}) => s.pending = s.victimBuf
DurableBeforeRebind == \A key \in Keys :
  (key[1] \notin s.retired /\ s.cache[key] = 0) =>
    \A i \in Cells(key) : s.disk[key][i] = s.shadow[key][i]
PublishedPrefix == \A key \in CachedKeys :
  \A i \in Cells(key) : s.memory[s.cache[key]][i] = s.shadow[key][i]
ReadWindow == s.pc = "read" =>
  /\ s.limit[s.pending] = Length(s.request)
  /\ s.position[s.pending] = s.loaded
DeliveryCorrect == \A i \in 1..Len(s.returned) : s.returned[i].value = s.returned[i].expected
NoSuccessAfterFailure == s.failed =>
  /\ s.pc = "fatal" /\ Len(s.returned) = s.failureReturns
EmptyAfterCleanup == s.pc = "done" =>
  /\ CachedKeys = {} /\ s.pending = 0
  /\ \A b \in Buffers : s.owner[b] = 0
Terminates == <>(s.pc = "done" \/ s.failed)

EmptyCacheReached == CachedKeys = {} /\ s.pending = 0
CacheFull == Cardinality(CachedKeys) = Capacity
DirtyVictim == s.pc = "flush" /\ s.afterFlush = "detach" /\ s.dirty[s.flushKey]
PartialToFullTransfer == s.wasFull /\ s.pc = "read" /\ Length(s.victim) = 1 /\ Length(s.request) = Block
DistinctStoresSamePage == \E a,b \in CachedKeys : a[1] # b[1] /\ a[2] = b[2]
IncompleteRead == s.pc = "read" /\ 0 < s.loaded /\ s.loaded < Length(s.request)
ReadFailure == s.failed /\ s.failedPhase = "read"
DirtyFlushFailure == s.failed /\ s.failedPhase = "flush"
CompletedEmpty == s.pc = "done" /\ CachedKeys = {} /\ s.pending = 0
RetiredEmpty == CompletedEmpty /\ s.retired = Stores
=============================================================================

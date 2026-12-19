------------------------ MODULE ImageIndexAdvisory ------------------------
EXTENDS Naturals, FiniteSets, Sequences, TLC

\* backend/FacilityData/spot_image_index.py:37-215, generation, pinned
\* reader/receipt/database, exact record extent, cache and materialization.
\* backend/FacilityData/spot_image_segments.py:475-665, verified replay,
\* _target, serialized capture, checked miss and final source validation.
\* backend/FacilityData/spot_image_fact.py:484-616, full fact equality
\* and already-committed/new-write output selection.
\* scripts/spot_image_index_maintenance.py:78-246, snapshot, _populate,
\* sealed source verification, one-worker lease, staging bundle/pointer.
\*
\* One serialized capture request, up to five sealed parts, one active part.
\* ExistingAt=0 represents an absent capture, Parts+1 an existing active row.
\* InRange abstracts conservative inclusive bounds. An exact sealed row is
\* always in its candidate set; the model explores overlaps/all candidates.
\* Index metadata gates are abstracted as valid/missing/wrong-generation/
\* wrong-binding/bad-receipt/bad-database or a valid receipt with advisory
\* miss/bad extent/wrong row. Every negative index result falls back to the
\* authoritative source. A hit must select a verified logical source row;
\* CSV byte parsing and hash equality are assumed correct, including quoted
\* multiline records built by _populate. External malicious processes that
\* forge both bytes and their trusted metadata are out of scope.
\* One representative builder part, one to three competing maintenance
\* callers. Nonblocking OS worker lease and its recorded owner are separate;
\* process exit/exception releases it. Immutable bundle visibility precedes
\* atomic pointer replacement, with staging fsync proof recorded.
\* BuildEligible also abstracts the offline default and opt-in live trial:
\* the production default rejects active capture before publication.
\* Source catalog generation can append a successor without invalidating
\* the sealed part; a different source identity is rejected on recheck.
\* Pointer replacement can occur during lookup. An old positive result may
\* still be used after its last pointer check if exact source was verified.
\* Archive use verifies decoded bytes and the physical ref/cache pin before
\* source confirmation, including a warm cache invalidation or change
\* during use. Reader LRU cap=4 and one archive cache; close/error releases
\* model-owned resources. No condition variable or waiting queue is present.
\* Atomic rename visibility, fixed stamp and digest checks, and OS release
\* on exit are assumptions. Byte parser correctness, SHA/SQLite internals,
\* physical fsync durability, scheduler, time, memory estimates are outside
\* this finite state model. One operation per caller; repeat requests
\* re-enter the same states.

CONSTANTS Mode, Workers, Parts, ExistingAt, RangePolicy, SameContent,
          InitialIndex, BuildEligible, Rebuild, DiskOK,
          Archived, ArchiveBytesOK, WarmCache
VARIABLES b, r, e
vars == <<b,r,e>>
W == 1..Workers
Sealed == 1..Parts
Active == Parts + 1
BuilderOn == Mode \in {"builder","all"}
ReaderOn == Mode \in {"reader","all"}
BuilderProof == {"eligible","source-exact","db-sync","receipt-sync","rechecked","bundle-published","pointer-sync"}
MetadataProof == {"generation","binding","receipt","database"}
ReadMetaCases == {"valid","miss","offset-bad","wrong-id"}
IndexCases == ReadMetaCases \cup {"missing","wrong-generation","wrong-binding","bad-receipt","bad-database"}
DoneB == {"created","existing","rejected","aborted"}
ReadActive == {"select","materialize","pin","query","row","scan","confirm-source","active",
                "compare","report","append","final","returned"}
SourceOK == e.sourceOK /\ (~Archived \/ e.archiveOK)
InRange(i) == RangePolicy = "all" \/ (RangePolicy = "target" /\ i = ExistingAt)
PointerFor(i) == IF i = 1 THEN b.pointer ELSE IF InitialIndex = "missing" THEN 0 ELSE 1
CaseFor(i) == IF i = 1 /\ b.pointer > 1 THEN "valid"
              ELSE IF PointerFor(i) = 0 THEN "missing" ELSE InitialIndex
PointerStable == r.pin = PointerFor(r.part)
UsePinOK == SourceOK /\ (~Archived \/ (r.cachePart = r.part /\ r.cacheEpoch = e.tempEpoch))
QueryHit == (r.indexCase = "valid" /\ ExistingAt = r.part)
            \/ r.indexCase \in {"offset-bad","wrong-id"}
ExactIndexedRow == r.indexCase = "valid" /\ ExistingAt = r.part

Init ==
 /\ b = [owner |-> 0, pc |-> "idle", state |-> [w \in W |-> "idle"],
          pointer |-> IF InitialIndex = "missing" THEN 0 ELSE 1,
          ready |-> IF InitialIndex = "missing" THEN {} ELSE {1},
          proof |-> {}, published |-> [n \in 2..(Workers+1) |-> {}]]
 /\ r = [pc |-> "idle", part |-> 1, pin |-> 0, indexCase |-> "missing",
          readers |-> <<>>, cachePart |-> IF Archived /\ WarmCache /\ Parts > 0 THEN 1 ELSE 0,
          cacheEpoch |-> 0, materialized |-> FALSE, materializedProof |-> FALSE, metadata |-> {},
          foundAt |-> 0, rowExact |-> FALSE, route |-> "none", sourceVerified |-> FALSE,
          scanned |-> {}, excluded |-> {}, activeChecked |-> FALSE, contentProof |-> FALSE,
          evidence |-> "none", identity |-> "none", added |-> 0, result |-> "none", finalProof |-> FALSE]
 /\ e = [sourceOK |-> TRUE, archiveOK |-> TRUE, catalogEpoch |-> 0, tempEpoch |-> 0]

FinishBuilder(outcome) ==
 [b EXCEPT !.state[b.owner] = outcome, !.owner = 0, !.pc = "idle", !.proof = {}]
BuilderAcquire(w) ==
 /\ BuilderOn /\ b.state[w] = "idle"
 /\ b' = IF b.owner = 0
          THEN [b EXCEPT !.owner = w, !.state[w] = "working", !.pc = "snapshot", !.proof = {}]
          ELSE [b EXCEPT !.state[w] = "rejected"]
 /\ UNCHANGED <<r,e>>
BuilderSnapshot ==
 /\ b.pc = "snapshot" /\ Parts > 0 /\ BuildEligible /\ SourceOK
 /\ b' = [b EXCEPT !.pc = "existing", !.proof = {"eligible"}]
 /\ UNCHANGED <<r,e>>
BuilderExisting ==
 /\ b.pc = "existing" /\ ~Rebuild /\ CaseFor(1) \in ReadMetaCases
 /\ b' = FinishBuilder("existing")
 /\ UNCHANGED <<r,e>>
BuilderStart ==
 /\ b.pc = "existing" /\ (Rebuild \/ CaseFor(1) \notin ReadMetaCases) /\ DiskOK
 /\ b' = [b EXCEPT !.pc = "populate"]
 /\ UNCHANGED <<r,e>>
BuilderPopulate ==
 /\ b.pc = "populate" /\ SourceOK /\ (~Archived \/ ArchiveBytesOK)
 /\ b' = [b EXCEPT !.pc = "receipt", !.proof = @ \cup {"source-exact","db-sync"}]
 /\ UNCHANGED <<r,e>>
BuilderReceipt ==
 /\ b.pc = "receipt"
 /\ b' = [b EXCEPT !.pc = "recheck", !.proof = @ \cup {"receipt-sync"}]
 /\ UNCHANGED <<r,e>>
BuilderRecheck ==
 /\ b.pc = "recheck" /\ SourceOK
 /\ b' = [b EXCEPT !.pc = "bundle", !.proof = @ \cup {"rechecked"}]
 /\ UNCHANGED <<r,e>>
BuilderPublishBundle ==
 /\ b.pc = "bundle"
 /\ b' = [b EXCEPT !.pc = "pointer", !.ready = @ \cup {b.owner + 1},
           !.proof = @ \cup {"bundle-published"}]
 /\ UNCHANGED <<r,e>>
BuilderWritePointer ==
 /\ b.pc = "pointer"
 /\ b' = [b EXCEPT !.pc = "replace", !.proof = @ \cup {"pointer-sync"}]
 /\ UNCHANGED <<r,e>>
BuilderReplace ==
 /\ b.pc = "replace"
 /\ b' = [b EXCEPT !.pc = "release", !.pointer = b.owner + 1,
           !.published[b.owner + 1] = b.proof]
 /\ UNCHANGED <<r,e>>
BuilderRelease ==
 /\ b.pc = "release"
 /\ b' = FinishBuilder("created")
 /\ UNCHANGED <<r,e>>
BuilderReject ==
 /\ b.owner # 0
 /\ \/ b.pc = "snapshot" /\ ~(Parts > 0 /\ BuildEligible /\ SourceOK)
    \/ b.pc = "existing" /\ (Rebuild \/ CaseFor(1) \notin ReadMetaCases) /\ ~DiskOK
    \/ b.pc = "populate" /\ ~(SourceOK /\ (~Archived \/ ArchiveBytesOK))
    \/ b.pc = "recheck" /\ ~SourceOK
 /\ b' = FinishBuilder("rejected")
 /\ UNCHANGED <<r,e>>
BuilderAbort ==
 /\ b.owner # 0
 /\ b' = FinishBuilder("aborted")
 /\ UNCHANGED <<r,e>>
BuilderWork(w) ==
 BuilderAcquire(w) \/ (b.owner = w /\
  (BuilderSnapshot \/ BuilderExisting \/ BuilderStart \/ BuilderPopulate \/ BuilderReceipt \/
   BuilderRecheck \/ BuilderPublishBundle \/ BuilderWritePointer \/ BuilderReplace \/
   BuilderRelease \/ BuilderReject))

ClearReaders == [r EXCEPT !.pc = "closed", !.readers = <<>>, !.cachePart = 0,
                   !.materialized = FALSE]
ReaderBegin ==
 /\ ReaderOn /\ r.pc = "idle"
 /\ r' = IF SourceOK THEN [r EXCEPT !.pc = "select"]
          ELSE [ClearReaders EXCEPT !.result = "error"]
 /\ UNCHANGED <<b,e>>
ReaderSkip ==
 /\ r.pc = "select" /\ r.part \in Sealed /\ ~InRange(r.part)
 /\ r' = [r EXCEPT !.part = @ + 1, !.excluded = @ \cup {r.part}]
 /\ UNCHANGED <<b,e>>
ReaderCandidate ==
 /\ r.pc = "select" /\ r.part \in Sealed /\ InRange(r.part)
 /\ r' = [r EXCEPT !.pc = "materialize", !.foundAt = 0, !.rowExact = FALSE,
           !.route = "none", !.sourceVerified = FALSE, !.materializedProof = FALSE, !.metadata = {}]
 /\ UNCHANGED <<b,e>>
ReaderMaterialize ==
 /\ r.pc = "materialize" /\ SourceOK /\ (~Archived \/ ArchiveBytesOK)
 /\ r' = [r EXCEPT !.pc = "pin", !.materialized = Archived,
           !.cachePart = IF Archived THEN r.part ELSE 0, !.cacheEpoch = e.tempEpoch]
 /\ UNCHANGED <<b,e>>
Touch(seq,i) == IF Len(seq) < 4 THEN Append(seq,i) ELSE Append(Tail(seq),i)
ReaderIndexPin ==
 /\ r.pc = "pin"
 /\ r' = IF CaseFor(r.part) \in ReadMetaCases
          THEN [r EXCEPT !.pc = "query", !.pin = PointerFor(r.part),
                 !.indexCase = CaseFor(r.part), !.metadata = MetadataProof,
                 !.readers = Touch(r.readers,r.part)]
          ELSE [r EXCEPT !.pc = "scan", !.metadata = {}]
 /\ UNCHANGED <<b,e>>
ReaderQuery ==
 /\ r.pc = "query"
 /\ r' = IF PointerStable /\ QueryHit THEN [r EXCEPT !.pc = "row"]
          ELSE [r EXCEPT !.pc = "scan", !.metadata = {},
                 !.readers = IF PointerStable THEN @ ELSE SubSeq(@,1,Len(@)-1)]
 /\ UNCHANGED <<b,e>>
ReaderIndexRow ==
 /\ r.pc = "row"
 /\ r' = IF PointerStable /\ ExactIndexedRow
          THEN [r EXCEPT !.pc = "confirm-source", !.foundAt = r.part,
                 !.rowExact = ExactIndexedRow, !.route = "index"]
          ELSE [r EXCEPT !.pc = "scan", !.metadata = {}, !.readers = SubSeq(@,1,Len(@)-1)]
 /\ UNCHANGED <<b,e>>
ReaderScan ==
 /\ r.pc = "scan" /\ SourceOK
 /\ r' = [r EXCEPT !.pc = "confirm-source",
           !.foundAt = IF ExistingAt = r.part THEN r.part ELSE 0,
           !.rowExact = ExistingAt = r.part, !.route = "scan"]
 /\ UNCHANGED <<b,e>>
ReaderConfirmSource ==
 /\ r.pc = "confirm-source" /\ UsePinOK
 /\ r' = IF r.foundAt # 0
          THEN [r EXCEPT !.pc = "compare", !.sourceVerified = UsePinOK,
                 !.materializedProof = Archived /\ UsePinOK]
          ELSE [r EXCEPT !.pc = "select", !.part = @ + 1,
                 !.scanned = IF r.route = "scan" THEN @ \cup {r.part} ELSE @]
 /\ UNCHANGED <<b,e>>
ReaderActive ==
 /\ r.pc = "select" /\ r.part = Active /\ SourceOK
 /\ r' = [r EXCEPT !.pc = IF ExistingAt = Active THEN "compare" ELSE "append",
           !.foundAt = IF ExistingAt = Active THEN Active ELSE 0,
           !.route = "active", !.rowExact = ExistingAt = Active,
           !.sourceVerified = TRUE, !.activeChecked = TRUE]
 /\ UNCHANGED <<b,e>>
ReaderCompare ==
 /\ r.pc = "compare" /\ SameContent
 /\ r' = [r EXCEPT !.pc = "report", !.contentProof = SameContent]
 /\ UNCHANGED <<b,e>>
ReaderReplay ==
 /\ r.pc = "report" /\ SourceOK
 /\ r' = [r EXCEPT !.pc = "final", !.evidence = "already", !.identity = "original"]
 /\ UNCHANGED <<b,e>>
ReaderAppend ==
 /\ r.pc = "append" /\ SourceOK
 /\ r' = [r EXCEPT !.pc = "final", !.added = @ + 1, !.evidence = "new"]
 /\ UNCHANGED <<b,e>>
ReaderFinal ==
 /\ r.pc = "final" /\ SourceOK
 /\ r' = [r EXCEPT !.pc = "returned", !.result = r.evidence, !.finalProof = SourceOK]
 /\ UNCHANGED <<b,e>>
ReaderReject ==
 /\ \/ r.pc = "materialize" /\ ~(SourceOK /\ (~Archived \/ ArchiveBytesOK))
    \/ r.pc = "scan" /\ ~SourceOK
    \/ r.pc = "confirm-source" /\ ~UsePinOK
    \/ r.pc = "select" /\ r.part = Active /\ ~SourceOK
    \/ r.pc = "compare" /\ ~SameContent
    \/ r.pc \in {"report","append","final"} /\ ~SourceOK
 /\ r' = [ClearReaders EXCEPT !.result = "error"]
 /\ UNCHANGED <<b,e>>
ReaderClose ==
 /\ ReaderOn /\ r.pc # "closed"
 /\ r' = IF r.pc \in {"idle","returned"} THEN ClearReaders
          ELSE [ClearReaders EXCEPT !.result = "error"]
 /\ UNCHANGED <<b,e>>
ReaderWork == ReaderBegin \/ ReaderSkip \/ ReaderCandidate \/ ReaderMaterialize \/
 ReaderIndexPin \/ ReaderQuery \/ ReaderIndexRow \/ ReaderScan \/ ReaderConfirmSource \/
 ReaderActive \/ ReaderCompare \/ ReaderReplay \/ ReaderAppend \/ ReaderFinal \/
 ReaderReject

ChangeSource ==
 /\ e.sourceOK
 /\ e' = [e EXCEPT !.sourceOK = FALSE]
 /\ UNCHANGED <<b,r>>
ChangeArchive ==
 /\ Archived /\ e.archiveOK
 /\ e' = [e EXCEPT !.archiveOK = FALSE]
 /\ UNCHANGED <<b,r>>
ChangeTemp ==
 /\ Archived /\ r.cachePart # 0 /\ e.tempEpoch = 0
 /\ e' = [e EXCEPT !.tempEpoch = 1]
 /\ UNCHANGED <<b,r>>
RotateCatalog ==
 /\ BuilderOn /\ b.pc = "recheck" /\ e.catalogEpoch = 0
 /\ e' = [e EXCEPT !.catalogEpoch = 1]
 /\ UNCHANGED <<b,r>>
Next == (\E w \in W: BuilderWork(w)) \/ BuilderAbort \/ ReaderWork \/ ReaderClose \/
        ChangeSource \/ ChangeArchive \/ ChangeTemp \/ RotateCatalog
Spec == Init /\ [][Next]_vars /\ (\A w \in W: WF_vars(BuilderWork(w))) /\ WF_vars(ReaderWork)

TypeOK ==
 /\ b.owner \in 0..Workers
 /\ b.pc \in {"idle","snapshot","existing","populate","receipt","recheck","bundle","pointer","replace","release"}
 /\ b.state \in [W -> ({"idle","working"} \cup DoneB)]
 /\ b.pointer \in 0..(Workers+1) /\ b.ready \subseteq 1..(Workers+1)
 /\ b.proof \subseteq BuilderProof /\ b.published \in [2..(Workers+1) -> SUBSET BuilderProof]
 /\ r.pc \in ReadActive \cup {"idle","closed"} /\ r.part \in 1..Active
 /\ r.pin \in 0..(Workers+1) /\ r.indexCase \in IndexCases
 /\ r.cachePart \in 0..Parts /\ r.cacheEpoch \in 0..1 /\ r.materialized \in BOOLEAN /\ r.materializedProof \in BOOLEAN
 /\ r.metadata \subseteq MetadataProof /\ r.foundAt \in 0..Active /\ r.rowExact \in BOOLEAN
 /\ r.route \in {"none","index","scan","active"} /\ r.sourceVerified \in BOOLEAN
 /\ r.scanned \subseteq Sealed /\ r.excluded \subseteq Sealed /\ r.activeChecked \in BOOLEAN
 /\ r.contentProof \in BOOLEAN /\ r.evidence \in {"none","already","new"}
 /\ r.identity \in {"none","original","temporary"} /\ r.added \in 0..2
 /\ r.result \in {"none","error","already","new"} /\ r.finalProof \in BOOLEAN
 /\ e.sourceOK \in BOOLEAN /\ e.archiveOK \in BOOLEAN /\ e.catalogEpoch \in 0..1 /\ e.tempEpoch \in 0..1
BuilderOwner ==
 /\ (b.pc = "idle") = (b.owner = 0)
 /\ {w \in W: b.state[w] = "working"} = IF b.owner = 0 THEN {} ELSE {b.owner}
PointerPublished == b.pointer > 1 => b.pointer \in b.ready /\ b.published[b.pointer] = BuilderProof
MetadataUse == r.pc \in {"query","row"} => r.indexCase \in ReadMetaCases /\ r.metadata = MetadataProof
NoUnsafeIndexHit == r.route = "index" =>
 /\ r.metadata = MetadataProof /\ r.rowExact /\ r.foundAt = ExistingAt /\ r.foundAt \in Sealed
ReplayExact == r.evidence = "already" =>
 /\ r.foundAt = ExistingAt /\ ExistingAt # 0 /\ r.rowExact /\ r.sourceVerified
 /\ SameContent /\ r.contentProof /\ r.identity = "original" /\ r.added = 0
NoDuplicateAppend == r.added > 0 =>
 /\ ExistingAt = 0 /\ r.activeChecked /\ r.scanned \cup r.excluded = Sealed /\ r.added = 1
ArchiveConfirmed == Archived /\ r.foundAt \in Sealed /\ r.pc \in {"compare","report","final","returned"} =>
 r.materialized /\ r.materializedProof
CacheBound ==
 /\ r.readers \in Seq(Sealed) /\ Len(r.readers) <= 4
 /\ Cardinality({r.readers[i]: i \in 1..Len(r.readers)}) = Len(r.readers)
 /\ (~Archived => r.cachePart = 0)
ClosedReleases == r.pc = "closed" => r.readers = <<>> /\ r.cachePart = 0 /\ ~r.materialized
SuccessHasEvidence == r.result \in {"already","new"} => r.result = r.evidence /\ r.finalProof
BuildCompletes == BuilderOn => <>(\A w \in W: b.state[w] \in DoneB)
ReaderCompletes == ReaderOn => <>(r.pc \in {"returned","closed"})

BuilderCreated == \E w \in W: b.state[w] = "created"
BuilderExistingReused == \E w \in W: b.state[w] = "existing"
ContendingBuilderRejected == b.owner # 0 /\ (\E w \in W: b.state[w] = "rejected")
InterruptedUnreferencedBundle == b.pointer \notin 2..(Workers+1) /\
 (\E w \in W: b.state[w] = "aborted" /\ w+1 \in b.ready)
InterruptedBeforeBundle == \E w \in W: b.state[w] = "aborted" /\ w+1 \notin b.ready
PointerChangedDuringRead == r.pc = "row" /\ ~PointerStable
CatalogRotated == b.pc = "recheck" /\ e.catalogEpoch = 1
SourceChangedBeforePublish == b.pc = "recheck" /\ ~SourceOK
IndexedReplay == r.result = "already" /\ r.route = "index"
ScannedReplay == r.result = "already" /\ r.route = "scan"
ActiveReplay == r.result = "already" /\ r.route = "active"
NewAppend == r.result = "new"
OldInvalidFallback == r.pc = "scan" /\ InitialIndex \notin ReadMetaCases
IndexMissFallback == r.pc = "scan" /\ InitialIndex = "miss"
WrongRecordFallback == r.pc = "scan" /\ InitialIndex \in {"offset-bad","wrong-id"}
ContentConflict == r.pc = "closed" /\ r.result = "error" /\ ~SameContent /\ r.foundAt # 0
ArchiveCacheChanged == r.pc = "confirm-source" /\ Archived /\ r.cacheEpoch # e.tempEpoch
WarmCacheRefreshed == r.pc = "pin" /\ WarmCache /\ Archived /\ r.cacheEpoch = 1 /\ e.tempEpoch = 1
ChangedSourceAfterHit == r.pc = "confirm-source" /\ r.route = "index" /\ ~SourceOK
ArchiveUnverifiedRejected == r.pc = "closed" /\ r.result = "error" /\ Archived /\ ~ArchiveBytesOK
FullReaderCache == Len(r.readers) = 4
ClosedBeforeRead == r.pc = "closed" /\ r.evidence = "none" /\ r.part = 1
====

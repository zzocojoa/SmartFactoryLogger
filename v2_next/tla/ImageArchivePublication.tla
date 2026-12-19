---------------------- MODULE ImageArchivePublication ----------------------
EXTENDS Naturals, FiniteSets, TLC

\* scripts/spot_image_archive.py:98-288: verify_bundle, _eligible,
\* _require_live_owner, _verified_ordinary_rows, _one_worker, archive_part, restore_part.
\* scripts/spot_image_archive_view.py:43-189: materialized, read_view,
\* create_archive_view.
\* backend/FacilityData/spot_image_history.py:65-241: closed_history,
\* materialized_part, rows and confirm.
\*
\* One representative logical sealed part and one copy/view/reader. Workers
\* independently attempt a nonblocking file lease; OS close/process exit
\* releases it. The recorded active caller and actual lock owner are separate.
\* A copy is established only after checks against the original catalog,
\* byte count/hash and quality snapshot, then single directory rename.
\* The final SQLite quality read transaction remains held through rename.
\* Under DELETE journal mode, a newer quality decision cannot commit before
\* that transaction closes; quality may change afterwards. The capture
\* catalog may rotate concurrently without altering this sealed part.
\* No native source is removed.
\* Published directory rename visibility and atomic nonreplacement on
\* Windows are assumed; filesystem power-loss durability, byte/hash algorithm,
\* SQLite internals and actual time/memory limits are outside this model.
\* A closed source lease excludes concurrent capture for the view builder.
\* Copy verification and reader confirmation are distinct; a consumer may
\* abandon iteration but cannot report the whole history as confirmed.
\* ReaderCase selects malformed metadata/content or a normal input.
\* A physical change is abstracted as one epoch change. It can occur before
\* or after verification, including between row consumption and confirmation.
\* No condition variable, queue, buffer reuse or mutex waiting exists here.

CONSTANTS Workers, Mode, InitialEligible, DiskOK, SourceClosed, ReaderCase
VARIABLES a, v, r, e
vars == <<a, v, r, e>>

W == 1..Workers
AProof == {"eligible", "data-sync", "receipt-sync", "restored", "rechecked"}
VProof == {"source-closed", "archive-verified", "manifest-bound", "all-rows", "source-confirmed"}
RProof == {"inventory", "bytes", "rows", "confirmed"}
AEnabled == Mode \in {"archive", "all"}
VEnabled == Mode \in {"view", "all"}
REnabled == Mode \in {"reader", "all"}
DoneA == {"created", "existing", "rejected", "aborted"}
DoneV == {"done", "rejected", "aborted"}
DoneR == {"done", "rejected", "aborted"}

Init ==
  /\ a = [owner |-> 0, pc |-> "idle", active |-> [w \in W |-> "idle"],
           proof |-> {}, published |-> Mode = "view",
           publicationProof |-> IF Mode = "view" THEN AProof ELSE {},
           writes |-> IF Mode = "view" THEN 1 ELSE 0,
           healthy |-> Mode = "view", sourcePresent |-> TRUE,
           reuseProof |-> [w \in W |-> FALSE]]
  /\ v = [pc |-> "idle", lease |-> FALSE, proof |-> {}, published |-> FALSE,
           publicationProof |-> {}]
  /\ r = [pc |-> "idle", pin |-> 0, proof |-> {}]
  /\ e = [eligible |-> InitialEligible, epoch |-> 0, catalogEpoch |-> 0]

Acquire(w) ==
  /\ AEnabled /\ a.active[w] = "idle"
  /\ a' = IF a.owner = 0
           THEN [a EXCEPT !.owner = w, !.pc = "select", !.proof = {}, !.active[w] = "working"]
           ELSE [a EXCEPT !.active[w] = "rejected"]
  /\ UNCHANGED <<v,r,e>>

FinishA(outcome, reused) ==
  [a EXCEPT !.active[a.owner] = outcome, !.reuseProof[a.owner] = reused,
             !.owner = 0, !.pc = "idle", !.proof = {}]
SelectPart ==
  /\ a.pc = "select" /\ e.eligible
  /\ a' = [a EXCEPT !.pc = "data", !.proof = @ \cup {"eligible"}]
  /\ UNCHANGED <<v,r,e>>
WriteData ==
  /\ a.pc = "data" /\ ~a.published /\ DiskOK
  /\ a' = [a EXCEPT !.pc = "receipt", !.proof = @ \cup {"data-sync"}]
  /\ UNCHANGED <<v,r,e>>
WriteReceipt ==
  /\ a.pc = "receipt"
  /\ a' = [a EXCEPT !.pc = "verify", !.proof = @ \cup {"receipt-sync"}]
  /\ UNCHANGED <<v,r,e>>
VerifyRestored ==
  /\ a.pc = "verify"
  /\ a' = [a EXCEPT !.pc = "recheck", !.proof = @ \cup {"restored"}]
  /\ UNCHANGED <<v,r,e>>
Recheck ==
  /\ a.pc = "recheck" /\ e.eligible
  /\ a' = [a EXCEPT !.pc = "publish", !.proof = @ \cup {"rechecked"}]
  /\ UNCHANGED <<v,r,e>>
Publish ==
  /\ a.pc = "publish" /\ ~a.published
  /\ a' = [a EXCEPT !.pc = "published", !.published = TRUE,
             !.publicationProof = a.proof, !.healthy = TRUE, !.writes = @ + 1]
  /\ UNCHANGED <<v,r,e>>
Release ==
  /\ a.pc = "published"
  /\ a' = FinishA("created", FALSE)
  /\ UNCHANGED <<v,r,e>>
Reuse ==
  /\ a.pc = "data" /\ a.published /\ a.healthy
  /\ a' = FinishA("existing", a.healthy)
  /\ UNCHANGED <<v,r,e>>
RejectA ==
  /\ \/ a.pc \in {"select","recheck"} /\ ~e.eligible
     \/ a.pc = "data" /\ (IF a.published THEN ~a.healthy ELSE ~DiskOK)
  /\ a' = FinishA("rejected", FALSE)
  /\ UNCHANGED <<v,r,e>>
AbortA ==
  /\ a.owner # 0
  /\ a' = FinishA("aborted", FALSE)
  /\ UNCHANGED <<v,r,e>>
WorkerStep(w) ==
  Acquire(w) \/ (a.owner = w /\
    (SelectPart \/ WriteData \/ WriteReceipt \/ VerifyRestored \/ Recheck \/ Publish \/
     Release \/ Reuse \/ RejectA \/ AbortA))

InvalidateEligibility ==
  /\ AEnabled /\ e.eligible /\ a.pc # "publish"
  /\ e' = [e EXCEPT !.eligible = FALSE]
  /\ UNCHANGED <<a,v,r>>
RotateCatalog ==
  /\ AEnabled /\ a.pc = "publish" /\ e.catalogEpoch = 0
  /\ e' = [e EXCEPT !.catalogEpoch = 1]
  /\ UNCHANGED <<a,v,r>>
CorruptArchive ==
  /\ a.published /\ a.healthy
  /\ a' = [a EXCEPT !.healthy = FALSE]
  /\ UNCHANGED <<v,r,e>>

ViewStart ==
  /\ VEnabled /\ v.pc = "idle" /\ a.published
  /\ v' = IF SourceClosed
           THEN [v EXCEPT !.pc = "copy", !.lease = TRUE, !.proof = {"source-closed"}]
           ELSE [v EXCEPT !.pc = "rejected"]
  /\ UNCHANGED <<a,r,e>>
ViewCopy ==
  /\ v.pc = "copy" /\ a.healthy /\ DiskOK
  /\ v' = [v EXCEPT !.pc = "manifest", !.proof = @ \cup {"archive-verified"}]
  /\ UNCHANGED <<a,r,e>>
ViewManifest ==
  /\ v.pc = "manifest"
  /\ v' = [v EXCEPT !.pc = "rows", !.proof = @ \cup {"manifest-bound"}]
  /\ UNCHANGED <<a,r,e>>
ViewRows ==
  /\ v.pc = "rows"
  /\ v' = [v EXCEPT !.pc = "confirm", !.proof = @ \cup {"all-rows"}]
  /\ UNCHANGED <<a,r,e>>
ViewConfirm ==
  /\ v.pc = "confirm"
  /\ v' = [v EXCEPT !.pc = "publish", !.proof = @ \cup {"source-confirmed"}]
  /\ UNCHANGED <<a,r,e>>
ViewPublish ==
  /\ v.pc = "publish"
  /\ v' = [v EXCEPT !.pc = "published", !.published = TRUE, !.publicationProof = v.proof]
  /\ UNCHANGED <<a,r,e>>
ViewRelease ==
  /\ v.pc = "published"
  /\ v' = [v EXCEPT !.pc = "done", !.lease = FALSE]
  /\ UNCHANGED <<a,r,e>>
ViewReject ==
  /\ v.pc = "copy" /\ (~a.healthy \/ ~DiskOK)
  /\ v' = [v EXCEPT !.pc = "rejected", !.lease = FALSE]
  /\ UNCHANGED <<a,r,e>>
ViewAbort ==
  /\ v.lease
  /\ v' = [v EXCEPT !.pc = "aborted", !.lease = FALSE]
  /\ UNCHANGED <<a,r,e>>
ViewStep == ViewStart \/ ViewCopy \/ ViewManifest \/ ViewRows \/ ViewConfirm \/
            ViewPublish \/ ViewRelease \/ ViewReject \/ ViewAbort

InventoryOK == ReaderCase \in {"native-good", "view-good", "view-bad-bytes", "view-bad-rows"}
BytesOK == ReaderCase # "view-bad-bytes" /\ r.pin = e.epoch
RowsOK == ReaderCase # "view-bad-rows"
ReadStart ==
  /\ REnabled /\ r.pc = "idle" /\ (Mode = "reader" \/ v.published)
  /\ r' = [r EXCEPT !.pc = "inventory", !.pin = e.epoch]
  /\ UNCHANGED <<a,v,e>>
ReadInventory ==
  /\ r.pc = "inventory" /\ InventoryOK
  /\ r' = [r EXCEPT !.pc = "restore", !.proof = @ \cup (IF InventoryOK THEN {"inventory"} ELSE {})]
  /\ UNCHANGED <<a,v,e>>
ReadRestore ==
  /\ r.pc = "restore" /\ BytesOK
  /\ r' = [r EXCEPT !.pc = "rows", !.proof = @ \cup {"bytes"}]
  /\ UNCHANGED <<a,v,e>>
ReadRows ==
  /\ r.pc = "rows" /\ RowsOK
  /\ r' = [r EXCEPT !.pc = "confirm", !.proof = @ \cup {"rows"}]
  /\ UNCHANGED <<a,v,e>>
ReadConfirm ==
  /\ r.pc = "confirm" /\ r.pin = e.epoch
  /\ r' = [r EXCEPT !.pc = "done", !.proof = @ \cup (IF r.pin = e.epoch THEN {"confirmed"} ELSE {})]
  /\ UNCHANGED <<a,v,e>>
ReadReject ==
  /\ \/ r.pc = "inventory" /\ ~InventoryOK
     \/ r.pc = "restore" /\ ~BytesOK
     \/ r.pc = "rows" /\ ~RowsOK
     \/ r.pc = "confirm" /\ r.pin # e.epoch
  /\ r' = [r EXCEPT !.pc = "rejected"]
  /\ UNCHANGED <<a,v,e>>
ReadAbort ==
  /\ r.pc \in {"inventory","restore","rows","confirm"}
  /\ r' = [r EXCEPT !.pc = "aborted"]
  /\ UNCHANGED <<a,v,e>>
ReaderStep == ReadStart \/ ReadInventory \/ ReadRestore \/ ReadRows \/ ReadConfirm \/ ReadReject \/ ReadAbort
ChangePhysicalView ==
  /\ REnabled /\ (Mode = "reader" \/ v.published) /\ e.epoch = 0
  /\ e' = [e EXCEPT !.epoch = 1]
  /\ UNCHANGED <<a,v,r>>

Next == (\E w \in W: WorkerStep(w)) \/ InvalidateEligibility \/ RotateCatalog \/ CorruptArchive \/
        ViewStep \/ ReaderStep \/ ChangePhysicalView
Spec == Init /\ [][Next]_vars /\ (\A w \in W: WF_vars(WorkerStep(w))) /\
        WF_vars(ViewStep) /\ WF_vars(ReaderStep)

TypeOK ==
  /\ a.owner \in 0..Workers
  /\ a.pc \in {"idle","select","data","receipt","verify","recheck","publish","published"}
  /\ a.active \in [W -> ({"idle","working"} \cup DoneA)]
  /\ a.proof \subseteq AProof /\ a.publicationProof \subseteq AProof
  /\ a.published \in BOOLEAN /\ a.healthy \in BOOLEAN /\ a.sourcePresent \in BOOLEAN
  /\ a.writes \in 0..2 /\ a.reuseProof \in [W -> BOOLEAN]
  /\ v.pc \in ({"idle","copy","manifest","rows","confirm","publish","published"} \cup DoneV)
  /\ v.lease \in BOOLEAN /\ v.published \in BOOLEAN
  /\ v.proof \subseteq VProof /\ v.publicationProof \subseteq VProof
  /\ r.pc \in ({"idle","inventory","restore","rows","confirm"} \cup DoneR)
  /\ r.pin \in 0..1 /\ r.proof \subseteq RProof
  /\ e.eligible \in BOOLEAN /\ e.epoch \in 0..1 /\ e.catalogEpoch \in 0..1

LeaseOwnership ==
  /\ {w \in W: a.active[w] = "working"} = IF a.owner = 0 THEN {} ELSE {a.owner}
  /\ (a.pc = "idle") = (a.owner = 0)
  /\ v.lease = (v.pc \in {"copy","manifest","rows","confirm","publish","published"})
  /\ v.lease => SourceClosed
NoSourceRetirement == a.sourcePresent
ArchivePublishedVerified == a.published => a.publicationProof = AProof
FinalQualityHeld == a.pc = "publish" => e.eligible
ArchiveSinglePublication == a.writes = (IF a.published THEN 1 ELSE 0)
ReuseVerified == \A w \in W: a.active[w] = "existing" => a.reuseProof[w]
ViewPublishedVerified == v.published => v.publicationProof = VProof
ReadMetadataGate == r.pc \in {"restore","rows","confirm","done"} => "inventory" \in r.proof
ReadCompletedVerified == r.pc = "done" => r.proof = RProof

WorkersComplete == AEnabled => <>(\A w \in W: a.active[w] \in DoneA)
ViewCompletes == (VEnabled /\ a.published) ~> (v.pc \in DoneV)
ReaderCompletes == (REnabled /\ (Mode = "reader" \/ v.published)) ~> (r.pc \in DoneR)

ArchiveCreated == \E w \in W: a.active[w] = "created"
ArchiveReused == \E w \in W: a.active[w] = "existing"
DuplicateRejected == a.owner # 0 /\ (\E w \in W: a.active[w] = "rejected")
MidstageAbort == ~a.published /\ (\E w \in W: a.active[w] = "aborted")
PostpublishAbort == a.published /\ (\E w \in W: a.active[w] = "aborted")
CatalogRotatedAfterCheck == a.pc = "publish" /\ e.catalogEpoch = 1
QualityChangedAfterPublication == a.published /\ ~e.eligible
CorruptPublished == a.published /\ ~a.healthy
IneligibleRejected == ~e.eligible /\ (\E w \in W: a.active[w] = "rejected")
DiskRejected == ~DiskOK /\ (\E w \in W: a.active[w] = "rejected")
ViewCreated == v.pc = "done"
LiveSourceRejected == ~SourceClosed /\ v.pc = "rejected"
ViewAborted == v.pc = "aborted" /\ ~v.lease
ReaderAccepted == r.pc = "done"
InventoryRejected == r.pc = "rejected" /\ ~InventoryOK
BytesRejected == r.pc = "rejected" /\ ReaderCase = "view-bad-bytes"
RowsRejected == r.pc = "rejected" /\ ReaderCase = "view-bad-rows"
ReaderChangedAtConfirm == r.pc = "confirm" /\ r.pin # e.epoch
ReaderAbandoned == r.pc = "aborted"
====

------------------------ MODULE ImageArchiveRetirement ------------------------
EXTENDS Naturals, FiniteSets, TLC

\* scripts/spot_image_archive_native.py:62-232:
\* native_ref/native_refs, _publish_marker, retire_part, recover_retirement.
\* backend/FacilityData/spot_image_segments.py:84-104,226-323,475-620:
\* exclusive owner, bounded archive/receipt/marker read leases, _load,
\* _ArchivedReplayWriter and exact-row replay in ImageSegmentSession.
\* backend/FacilityData/metadata_publication.py:40-113: Windows file-handle
\* acquisition, FILE_SHARE_READ, delete_on_close and handle closure.
\* scripts/spot_image_archive.py:_verified_ordinary_rows: DELETE-mode quality
\* read transaction prevents a new decision committing while held.
\*
\* One representative sealed middle part. Root and maintenance worker
\* leases are nonblocking. Actual root/worker owners are separate from the
\* thread's recorded handles. Failure/exit closes held resources; an armed
\* delete is performed at the close even if the thread aborts. The pending
\* marker is independently durable before arming the source handle; the
\* complete marker is published only after confirming absence. Recovery
\* attempts never delete a source; a present exact source accounts for the
\* attempt by non-replacing rename of its marker, and an absent source needs
\* the same verified pinned archive and stored approval. Initial pending /
\* complete states allow preexisting valid or invalid evidence. A corrupted
\* bundle can be rejected even when no source remains.
\* A live consumer can reject, hold a lease, release, replay or abort; capped
\* read leases are represented by LivePins; without a read lease, a change
\* is observable by rechecking the recorded physical identity. Metadata
\* admission alone does not prove exact archived bytes; replay must verify
\* them and look up an exact historical row before reporting original identity.
\* Windows handle semantics, atomic marker rename and OS close on process
\* exit are assumptions. No filesystem power-loss/partial fsync proof,
\* hashing/SQLite algorithm proof, scheduler timing, memory or byte budget.
\* One retirement and one recovery request are explored; retry after another
\* failed recovery re-enters the same durable pending states. No queues or
\* blocking/wakeup protocol is present. External damage changes an archive
\* stamp only while not read-leased; an intact pin but invalid decoded
\* payload is a separate test input. External writers to the ledger are
\* assumed to respect the root/worker locks and verified source handle.

CONSTANTS Mode, InitialMarker, InitialSource, SourceSame, InitialArchive,
          MarkerValid, Approved, Eligible, InitialQuality, SourceClosed, ToolReady, BytesValid,
          ExactRow, LivePins, CopyBusy
VARIABLES d, t, l, e
vars == <<d,t,l,e>>
RetireEnabled == Mode \in {"retire","all"}
RecoverEnabled == Mode \in {"recover","all"}
LiveEnabled == Mode \in {"live","all"}
Proofs == {"approved","eligible","quality","archive-pinned","source-exact","archive-exact"}
TActive == {"worker","precheck","pin","source","verify","pending","arm","close","complete","release",
            "rec-worker","rec-check","rec-pin","rec-present","rec-absent","rec-release"}
LActive == {"native","archived","materialized","exact","reported"}
Terminal == {"done","rejected","aborted"}

Init ==
 /\ d = [marker |-> InitialMarker, source |-> InitialSource, archive |-> InitialArchive,
          markerValid |-> MarkerValid,
          pendingProof |-> IF InitialMarker = "pending" /\ MarkerValid THEN Proofs ELSE {},
          issuedPending |-> FALSE, removed |-> 0, deletionProof |-> FALSE,
          issuedRetired |-> FALSE, completionProof |-> FALSE,
          abortedMarker |-> FALSE, abortProof |-> FALSE, recoveryDeletes |-> 0]
 /\ t = [pc |-> "idle", root |-> FALSE, worker |-> FALSE, quality |-> FALSE,
          archivePins |-> FALSE, sourceHandle |-> FALSE, armed |-> FALSE, sourceRead |-> FALSE,
          retireResult |-> "idle", recoverResult |-> "idle", proof |-> {}]
 /\ l = [pc |-> "idle", root |-> FALSE, pins |-> FALSE, admitted |-> "none", proof |-> {},
          result |-> "none", identity |-> "none", addedRows |-> 0]
 /\ e = [rootOwner |-> "free", workerOwner |-> IF CopyBusy THEN "copy" ELSE "free", quality |-> InitialQuality]

ClearMaintenance == [t EXCEPT !.pc = "idle", !.root = FALSE, !.worker = FALSE,
                       !.quality = FALSE, !.archivePins = FALSE, !.sourceHandle = FALSE,
                       !.armed = FALSE, !.sourceRead = FALSE, !.proof = {}]
ReleaseMaintenance == [e EXCEPT !.rootOwner = IF t.root THEN "free" ELSE @,
                         !.workerOwner = IF t.worker THEN "free" ELSE @]
RetireEnd(result) == [ClearMaintenance EXCEPT !.retireResult = result]
RecoverEnd(result) == [ClearMaintenance EXCEPT !.recoverResult = result]
RecoveryPhase == t.pc \in {"rec-worker","rec-check","rec-pin","rec-present","rec-absent","rec-release"}

RequestRetire ==
 /\ RetireEnabled /\ t.pc = "idle" /\ t.retireResult = "idle"
 /\ IF Approved /\ ToolReady /\ e.rootOwner = "free"
    THEN /\ t' = [t EXCEPT !.pc = "worker", !.root = TRUE, !.retireResult = "working"]
         /\ e' = [e EXCEPT !.rootOwner = "maintenance"]
    ELSE /\ t' = [t EXCEPT !.retireResult = "rejected"] /\ e' = e
 /\ UNCHANGED <<d,l>>
TakeWorker ==
 /\ t.pc \in {"worker","rec-worker"} /\ e.workerOwner = "free"
 /\ t' = [t EXCEPT !.worker = TRUE, !.pc = IF t.pc = "worker" THEN "precheck" ELSE "rec-check"]
 /\ e' = [e EXCEPT !.workerOwner = "maintenance"]
 /\ UNCHANGED <<d,l>>
RetirePrecheck ==
 /\ t.pc = "precheck" /\ SourceClosed /\ Eligible /\ d.marker = "none" /\ d.source
 /\ d.archive /\ BytesValid
 /\ t' = [t EXCEPT !.pc = "pin", !.proof = {"approved","eligible"}]
 /\ UNCHANGED <<d,l,e>>
RetirePin ==
 /\ t.pc = "pin" /\ e.quality /\ d.archive
 /\ t' = [t EXCEPT !.pc = "source", !.quality = TRUE, !.archivePins = TRUE,
            !.proof = @ \cup {"quality","archive-pinned"}]
 /\ UNCHANGED <<d,l,e>>
OpenSource ==
 /\ t.pc = "source" /\ d.source
 /\ t' = [t EXCEPT !.pc = "verify", !.sourceHandle = TRUE]
 /\ UNCHANGED <<d,l,e>>
VerifySourceAndBundle ==
 /\ t.pc = "verify" /\ t.sourceHandle /\ d.source /\ SourceSame /\ d.archive /\ BytesValid
 /\ t' = [t EXCEPT !.pc = "pending", !.proof = @ \cup {"source-exact","archive-exact"}]
 /\ UNCHANGED <<d,l,e>>
PublishPending ==
 /\ t.pc = "pending" /\ d.marker = "none"
 /\ d' = [d EXCEPT !.marker = "pending", !.markerValid = TRUE,
            !.issuedPending = TRUE, !.pendingProof = t.proof]
 /\ t' = [t EXCEPT !.pc = "arm"]
 /\ UNCHANGED <<l,e>>
ArmDisposition ==
 /\ t.pc = "arm" /\ t.sourceHandle /\ d.archive /\ d.marker = "pending"
 /\ t' = [t EXCEPT !.pc = "close", !.armed = TRUE]
 /\ UNCHANGED <<d,l,e>>
DeleteProof == d.marker = "pending" /\ d.markerValid /\ d.pendingProof = Proofs /\
               t.sourceHandle /\ t.armed /\ t.quality /\ e.quality /\ t.archivePins /\
               t.root /\ t.worker /\ d.archive /\ d.source /\ Approved /\ ToolReady /\ Eligible /\
               SourceClosed /\ SourceSame /\ BytesValid
DeleteOnClose ==
 [d EXCEPT !.source = FALSE, !.removed = @ + 1, !.deletionProof = DeleteProof]
CloseSource ==
 /\ t.pc = "close" /\ t.sourceHandle /\ t.armed
 /\ d' = DeleteOnClose
 /\ t' = [t EXCEPT !.pc = "complete", !.sourceHandle = FALSE, !.armed = FALSE]
 /\ UNCHANGED <<l,e>>
CompleteRetirement ==
 /\ t.pc = "complete" /\ ~d.source /\ d.marker = "pending"
 /\ d' = [d EXCEPT !.marker = "retired", !.issuedRetired = TRUE,
            !.completionProof = (~d.source /\ d.archive /\ d.markerValid /\ d.pendingProof = Proofs /\
                                 t.archivePins /\ BytesValid /\ Approved /\ ToolReady)]
 /\ t' = [t EXCEPT !.pc = "release"]
 /\ UNCHANGED <<l,e>>
ReleaseRetirement ==
 /\ t.pc = "release"
 /\ t' = RetireEnd("done") /\ e' = ReleaseMaintenance
 /\ UNCHANGED <<d,l>>

RequestRecovery ==
 /\ RecoverEnabled /\ t.pc = "idle" /\ t.recoverResult = "idle"
 /\ (Mode = "recover" \/ t.retireResult \in Terminal)
 /\ d.marker = "pending"
 /\ IF Approved /\ e.rootOwner = "free"
    THEN /\ t' = [t EXCEPT !.pc = "rec-worker", !.root = TRUE, !.recoverResult = "working"]
         /\ e' = [e EXCEPT !.rootOwner = "maintenance"]
    ELSE /\ t' = [t EXCEPT !.recoverResult = "rejected"] /\ e' = e
 /\ UNCHANGED <<d,l>>
RecoveryCheck ==
 /\ t.pc = "rec-check" /\ SourceClosed /\ Eligible /\ d.marker = "pending"
 /\ d.markerValid /\ d.pendingProof = Proofs
 /\ t' = [t EXCEPT !.pc = "rec-pin"]
 /\ UNCHANGED <<d,l,e>>
RecoveryPin ==
 /\ t.pc = "rec-pin" /\ d.archive /\ BytesValid
 /\ t' = [t EXCEPT !.archivePins = TRUE, !.sourceRead = d.source,
            !.pc = IF d.source THEN "rec-present" ELSE "rec-absent"]
 /\ UNCHANGED <<d,l,e>>
RecoverPresent ==
 /\ t.pc = "rec-present" /\ d.source /\ SourceSame /\ t.sourceRead
 /\ d' = [d EXCEPT !.marker = "none", !.abortedMarker = TRUE,
            !.abortProof = (d.source /\ SourceSame /\ t.archivePins /\ t.sourceRead /\ d.archive /\ BytesValid /\ Approved)]
 /\ t' = [t EXCEPT !.pc = "rec-release"]
 /\ UNCHANGED <<l,e>>
RecoverAbsent ==
 /\ t.pc = "rec-absent" /\ ~d.source /\ ToolReady
 /\ d' = [d EXCEPT !.marker = "retired", !.issuedRetired = TRUE,
            !.completionProof = (~d.source /\ d.archive /\ d.markerValid /\ d.pendingProof = Proofs /\
                                 t.archivePins /\ BytesValid /\ Approved /\ ToolReady)]
 /\ t' = [t EXCEPT !.pc = "rec-release"]
 /\ UNCHANGED <<l,e>>
ReleaseRecovery ==
 /\ t.pc = "rec-release"
 /\ t' = RecoverEnd("done") /\ e' = ReleaseMaintenance
 /\ UNCHANGED <<d,l>>

AbortMaintenance ==
 /\ t.root /\ t.pc \in TActive
 /\ d' = IF t.armed THEN DeleteOnClose ELSE d
 /\ t' = IF RecoveryPhase THEN RecoverEnd("aborted") ELSE RetireEnd("aborted")
 /\ e' = ReleaseMaintenance
 /\ UNCHANGED l
RejectMaintenance ==
 /\ t.root /\ ~t.armed
 /\ \/ t.pc \in {"worker","rec-worker"} /\ e.workerOwner # "free"
    \/ t.pc = "precheck" /\ ~(SourceClosed /\ Eligible /\ d.marker = "none" /\ d.source /\ d.archive /\ BytesValid)
    \/ t.pc = "pin" /\ ~(e.quality /\ d.archive)
    \/ t.pc = "source" /\ ~d.source
    \/ t.pc = "verify" /\ ~(d.source /\ SourceSame /\ d.archive /\ BytesValid)
    \/ t.pc = "rec-check" /\ ~(SourceClosed /\ Eligible /\ d.marker = "pending" /\ d.markerValid /\ d.pendingProof = Proofs)
    \/ t.pc = "rec-pin" /\ ~(d.archive /\ BytesValid)
    \/ t.pc = "rec-present" /\ ~(d.source /\ SourceSame /\ t.sourceRead)
    \/ t.pc = "rec-absent" /\ ~(~d.source /\ ToolReady)
 /\ t' = IF RecoveryPhase THEN RecoverEnd("rejected") ELSE RetireEnd("rejected")
 /\ e' = ReleaseMaintenance
 /\ UNCHANGED <<d,l>>
MaintenanceStep == RequestRetire \/ TakeWorker \/ RetirePrecheck \/ RetirePin \/
  OpenSource \/ VerifySourceAndBundle \/ PublishPending \/ ArmDisposition \/ CloseSource \/
  CompleteRetirement \/ ReleaseRetirement \/ RequestRecovery \/ RecoveryCheck \/ RecoveryPin \/
  RecoverPresent \/ RecoverAbsent \/ ReleaseRecovery \/ AbortMaintenance \/ RejectMaintenance

NativeOK == d.marker = "none" /\ d.source /\ SourceSame
ArchiveOK == d.marker = "retired" /\ ~d.source /\ d.markerValid /\ d.archive /\ ToolReady /\ Eligible
StartLive ==
 /\ LiveEnabled /\ l.pc = "idle"
 /\ IF e.rootOwner # "free"
    THEN /\ l' = [l EXCEPT !.pc = "rejected"] /\ e' = e
    ELSE IF NativeOK \/ ArchiveOK
         THEN /\ l' = [l EXCEPT !.pc = IF ArchiveOK THEN "archived" ELSE "native", !.root = TRUE,
                         !.pins = ArchiveOK /\ LivePins, !.admitted = IF ArchiveOK THEN "archive" ELSE "native",
                         !.proof = IF ArchiveOK THEN {"archive-entry"} ELSE IF NativeOK THEN {"native-entry"} ELSE {}]
              /\ e' = [e EXCEPT !.rootOwner = "live"]
         ELSE /\ l' = [l EXCEPT !.pc = "rejected"] /\ e' = e
 /\ UNCHANGED <<d,t>>
LiveMaterialize ==
 /\ l.pc = "archived" /\ d.archive /\ BytesValid
 /\ l' = [l EXCEPT !.pc = "materialized", !.proof = @ \cup {"restored-bytes"}]
 /\ UNCHANGED <<d,t,e>>
LiveFindRow ==
 /\ l.pc = "materialized" /\ ExactRow /\ d.archive
 /\ l' = [l EXCEPT !.pc = "exact", !.proof = @ \cup {"exact-row"}]
 /\ UNCHANGED <<d,t,e>>
LiveReplay ==
 /\ l.pc = "exact" /\ d.archive /\ ~d.source
 /\ l' = [l EXCEPT !.pc = "reported", !.result = "already", !.identity = "original",
            !.proof = @ \cup {"confirmed-original"}]
 /\ UNCHANGED <<d,t,e>>
EndLive ==
 /\ l.root
 /\ l' = [l EXCEPT !.pc = IF l.pc \in {"native","reported"} THEN "done" ELSE "aborted",
            !.root = FALSE, !.pins = FALSE]
 /\ e' = [e EXCEPT !.rootOwner = "free"]
 /\ UNCHANGED <<d,t>>
LiveStep == StartLive \/ LiveMaterialize \/ LiveFindRow \/ LiveReplay \/ EndLive
ChangeQuality ==
 /\ e.quality /\ ~t.quality
 /\ e' = [e EXCEPT !.quality = FALSE]
 /\ UNCHANGED <<d,t,l>>
DamageArchive ==
 /\ d.archive /\ ~t.archivePins /\ ~l.pins
 /\ d' = [d EXCEPT !.archive = FALSE]
 /\ UNCHANGED <<t,l,e>>
Next == MaintenanceStep \/ LiveStep \/ ChangeQuality \/ DamageArchive
Spec == Init /\ [][Next]_vars /\ WF_vars(MaintenanceStep) /\ WF_vars(LiveStep)

TypeOK ==
 /\ d.marker \in {"none","pending","retired"}
 /\ d.source \in BOOLEAN /\ d.archive \in BOOLEAN /\ d.markerValid \in BOOLEAN
 /\ d.pendingProof \subseteq Proofs /\ d.issuedPending \in BOOLEAN
 /\ d.removed \in 0..2 /\ d.deletionProof \in BOOLEAN /\ d.issuedRetired \in BOOLEAN
 /\ d.completionProof \in BOOLEAN /\ d.abortedMarker \in BOOLEAN /\ d.abortProof \in BOOLEAN
 /\ d.recoveryDeletes \in 0..1
 /\ t.pc \in TActive \cup {"idle"}
 /\ t.root \in BOOLEAN /\ t.worker \in BOOLEAN /\ t.quality \in BOOLEAN /\ t.archivePins \in BOOLEAN
 /\ t.sourceHandle \in BOOLEAN /\ t.armed \in BOOLEAN /\ t.sourceRead \in BOOLEAN
 /\ t.retireResult \in Terminal \cup {"idle","working"} /\ t.recoverResult \in Terminal \cup {"idle","working"}
 /\ t.proof \subseteq Proofs
 /\ l.pc \in LActive \cup Terminal \cup {"idle"} /\ l.root \in BOOLEAN /\ l.pins \in BOOLEAN
 /\ l.admitted \in {"none","native","archive"}
 /\ l.proof \subseteq {"archive-entry","native-entry","restored-bytes","exact-row","confirmed-original"}
 /\ l.result \in {"none","already"} /\ l.identity \in {"none","original","temporary"} /\ l.addedRows \in 0..1
 /\ e.rootOwner \in {"free","maintenance","live"} /\ e.workerOwner \in {"free","maintenance","copy"}
 /\ e.quality \in BOOLEAN
LeaseOwnership ==
 /\ t.root = (e.rootOwner = "maintenance") /\ l.root = (e.rootOwner = "live")
 /\ t.worker = (e.workerOwner = "maintenance")
 /\ t.root = (t.pc \in TActive) /\ l.root = (l.pc \in LActive)
 /\ (t.worker \/ t.archivePins \/ t.sourceHandle \/ t.sourceRead \/ t.quality) => t.root
 /\ t.armed => (t.sourceHandle /\ t.root)
QualityLeaseHeld == t.quality => e.quality
PendingEvidence == d.issuedPending => d.pendingProof = Proofs /\ Approved /\ ToolReady /\ Eligible /\ SourceClosed
DeletionAuthorized == d.removed > 0 => d.deletionProof
NoUnaccountedRemoval == d.removed > 0 => ~d.source /\ d.marker \in {"pending","retired"}
OneDisposition == d.removed <= 1 /\ d.recoveryDeletes = 0
RetirementConfirmed == d.issuedRetired => d.marker = "retired" /\ ~d.source /\ d.completionProof
AbortPreservesSource == d.abortedMarker => d.marker = "none" /\ d.source /\ d.abortProof
RuntimeMetadataGate ==
 /\ l.admitted = "native" => "native-entry" \in l.proof
 /\ l.admitted = "archive" => "archive-entry" \in l.proof
 /\ l.root => l.admitted # "none"
 /\ l.root /\ l.admitted = "native" => d.marker = "none" /\ d.source
 /\ l.root /\ l.admitted = "archive" => d.marker = "retired" /\ ~d.source
ReplayExactOriginal == l.result = "already" =>
  /\ {"archive-entry","restored-bytes","exact-row","confirmed-original"} \subseteq l.proof
 /\ l.identity = "original" /\ ~d.source /\ ExactRow /\ BytesValid
NoReplayAppend == l.addedRows = 0

RetireCompletes == RetireEnabled => <>(t.retireResult \in Terminal)
RecoverCompletes == (RecoverEnabled /\ d.marker = "pending" /\
                      (Mode = "recover" \/ t.retireResult \in Terminal)) ~> (t.recoverResult \in Terminal)
LiveCompletes == LiveEnabled => <>(l.pc \in Terminal)

PendingWithSource == d.marker = "pending" /\ d.source /\ t.pc = "arm"
ArmedBeforeClose == t.armed /\ d.source
AbortedPendingPresent == t.retireResult = "aborted" /\ d.marker = "pending" /\ d.source
AbortedPendingAbsent == t.retireResult = "aborted" /\ d.marker = "pending" /\ ~d.source
RetiredSuccessfully == t.retireResult = "done" /\ d.marker = "retired"
RecoveryPreserves == t.recoverResult = "done" /\ d.abortedMarker /\ d.source
RecoveryConfirms == t.recoverResult = "done" /\ d.marker = "retired" /\ ~d.source
RecoveryAfterProtected == RecoveryConfirms /\ ~e.quality
RecoveryRejectedPending == t.recoverResult \in {"rejected","aborted"} /\ d.marker = "pending"
LiveBlocksRetirement == l.root /\ t.retireResult = "rejected"
PendingBlocksLive == d.marker = "pending" /\ l.pc = "rejected"
NativeMissingRejected == d.marker = "none" /\ ~d.source /\ l.pc = "rejected"
ReplayConfirmed == l.result = "already"
DamageAfterMaterialize == l.pc = "materialized" /\ ~d.archive
LiveAbandoned == l.pc = "aborted"
QualityProtectedRejected == ~e.quality /\ t.retireResult = "rejected"
====

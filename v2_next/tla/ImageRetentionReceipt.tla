---- MODULE ImageRetentionReceipt ----
(* Scope: backend/FacilityData/spot_image_retention.py:210-294 (review/protect),
   377-455 (expire_reviewed_capture), 476-565 (observed reuse/exclusive restore),
   587-660 (RetentionReader.assess); spot_image_fact.py:547-611, 1138-1195
   (native output/retention worker), drivers/spot_api.py:868-894 (final guard).
   One immutable capture fact, one native writer, one reviewed image and a
   concurrent reviewer/configuration change or external file operation.
   The DELETE_INTENT transaction and DELETE_COMPLETE transaction are separate.
   Native handle disposition/close and the SQLite commit are modeled separately.
   The final guard locks the configuration and reviews the original identity.
   Restore intent precedes exclusive publication; retry never appends a fact.
   Directory and image handle correctness, fsync, SQLite atomicity, real path
   binding/hash and physical disk behavior are assumptions checked separately.
   An external deletion can occur on any available file. External re-creation
   followed by deletion with no intervening observation is not inferable from
   an absent path and is outside this application's receipt protocol.
   Two generations and two possible file contents suffice for this protocol.
   A protection/config change after a completed policy deletion is not a
   retroactive invalidation of the physical deletion. No liveness assumption
   is made about an operator approving a capture or an OS operation succeeding.
*)
EXTENDS Naturals
CONSTANT Profile
VARIABLE s
vars == <<s>>
Phases == {"idle", "delete-intent", "deleted-before-commit", "restore-intent", "restored-before-commit"}
Kinds == {"none", "delete-intent", "deleted", "restore-intent", "restored"}
Files == {"same", "wrong", "absent"}
Reviews == {"none", "ordinary", "protected"}
Init == s = [phase |-> "idle", latest |-> "none", file |-> "same",
             review |-> "none", generation |-> 0, intentGen |-> 0,
             intentReview |-> "none", genuineDelete |-> FALSE,
             wrongDeletion |-> FALSE, unapprovedDeletion |-> FALSE,
             wrongReplay |-> FALSE, facts |-> 1]

Review == /\ s.phase # "deleted-before-commit"
          /\ \E review \in Reviews : s' = [s EXCEPT !.review = review]

ConfigChange == /\ s.generation = 0
                /\ s' = [s EXCEPT !.generation = 1]

DeleteIntent == /\ s.phase = "idle"
                /\ s.file = "same" /\ s.review = "ordinary"
                /\ s' = [s EXCEPT !.phase = "delete-intent", !.latest = "delete-intent",
                           !.intentGen = s.generation, !.intentReview = s.review]

DeleteFile == /\ s.phase = "delete-intent"
              /\ s.file = "same" /\ s.review = "ordinary" /\ s.intentReview = s.review
              /\ s.intentGen = s.generation
              /\ s' = [s EXCEPT !.phase = "deleted-before-commit", !.file = "absent",
                         !.genuineDelete = TRUE, !.wrongDeletion = @ \/ s.file # "same",
                         !.unapprovedDeletion = @ \/ (s.review # "ordinary" \/ s.intentGen # s.generation)]

DeleteReceipt == /\ s.phase = "deleted-before-commit" /\ s.file = "absent"
                 /\ s' = [s EXCEPT !.phase = "idle", !.latest = "deleted"]

Crash == /\ s.phase # "idle"
         /\ s' = [s EXCEPT !.phase = "idle"]

UserDelete == /\ s.file # "absent" /\ s.phase \notin {"deleted-before-commit", "restored-before-commit"}
              /\ s' = [s EXCEPT !.file = "absent", !.genuineDelete = FALSE]

UserReplace == /\ s.file = "same" /\ s.phase \notin {"deleted-before-commit", "restored-before-commit"}
               /\ s' = [s EXCEPT !.file = "wrong", !.genuineDelete = FALSE]

RestoreIntent == /\ s.phase = "idle" /\ s.file = "absent"
                 /\ s' = [s EXCEPT !.phase = "restore-intent", !.latest = "restore-intent"]

CompetingCreate == /\ s.phase = "restore-intent" /\ s.file = "absent"
                   /\ s' = [s EXCEPT !.file = "wrong", !.genuineDelete = FALSE]

RestoreFile == /\ s.phase = "restore-intent" /\ s.file = "absent"
               /\ s' = [s EXCEPT !.phase = "restored-before-commit", !.file = "same",
                          !.genuineDelete = FALSE, !.wrongReplay = @ \/ s.file # "absent"]

RestoreReceipt == /\ s.phase = "restored-before-commit" /\ s.file = "same"
                  /\ s' = [s EXCEPT !.phase = "idle", !.latest = "restored"]

ObserveExisting == /\ s.phase = "idle" /\ s.file = "same" /\ s.latest = "restore-intent"
                   /\ s' = [s EXCEPT !.latest = "restored"]

(* Wrong payloads have no transition that changes the file or fact. *)
ConflictingReplay == /\ s.phase = "idle" /\ UNCHANGED s

Next == Review \/ ConfigChange \/ DeleteIntent \/ DeleteFile \/ DeleteReceipt \/ Crash \/ UserDelete
        \/ UserReplace \/ RestoreIntent \/ CompetingCreate \/ RestoreFile \/ RestoreReceipt \/ ObserveExisting
        \/ ConflictingReplay
Spec == Init /\ [][Next]_vars

Availability == IF s.file = "same" THEN "AVAILABLE"
                ELSE IF s.file = "wrong" THEN "UNCERTAIN"
                ELSE IF s.latest = "deleted" THEN "EXPIRED"
                ELSE IF s.latest \in {"delete-intent", "restore-intent"} THEN "UNCERTAIN"
                ELSE "MISSING"
TypeOK == /\ s.phase \in Phases /\ s.latest \in Kinds /\ s.file \in Files /\ s.review \in Reviews
          /\ s.generation \in {0,1} /\ s.intentGen \in {0,1} /\ s.intentReview \in Reviews
          /\ s.genuineDelete \in BOOLEAN /\ s.wrongDeletion \in BOOLEAN
          /\ s.unapprovedDeletion \in BOOLEAN /\ s.wrongReplay \in BOOLEAN /\ s.facts \in Nat
NoFalseExpired == Availability = "EXPIRED" => s.genuineDelete
NoWrongDeletion == ~s.wrongDeletion
NoUnapprovedDeletion == ~s.unapprovedDeletion
NoClobber == ~s.wrongReplay
ImmutableFact == s.facts = 1
PendingNotComplete == (s.file = "absent" /\ s.latest \in {"delete-intent", "restore-intent"}) => Availability = "UNCERTAIN"
ManualAfterRestore == (s.file = "absent" /\ s.latest = "restored") => Availability = "MISSING"

ReachedProtectedIntent == s.phase = "delete-intent" /\ s.review = "protected"
ReachedChangedGeneration == s.phase = "delete-intent" /\ s.intentGen # s.generation
ReachedUncommittedDelete == s.phase = "deleted-before-commit" /\ s.latest = "delete-intent"
ReachedExpired == Availability = "EXPIRED"
ReachedRestoreCollision == s.phase = "restore-intent" /\ s.file = "wrong"
ReachedRestoredThenMissing == s.latest = "restored" /\ Availability = "MISSING"
====

---- MODULE ImageGenerationCloseout ----
(* spot_api.py:1246-1248 records the append's snapshot before native task
   completion; 1454-1539 and 1659-1675 define the drained barrier.
   spot_image_fact.py:152-165,390-397 bind the snapshot to the actual file.
   spot_api.py:1571-1594 and repository.py:1720-1774 take a snapshot, stage
   outside the lock, then atomically recheck and publish under the lock.
   spot_api.py:5377-5382 reopens admission and clears the shutdown ID.

   One worker and one staged publication. At most two shutdown epochs and
   one external file replacement. A file's stamp includes its path and a
   distinct version. Freeze disallows new admission; already accepted work
   can drain. I/O finishes in finite steps, represented by weak fairness
   for append, record, drain, and finish. Consumer calls and restarts are
   optional. No condition variable is implemented in the publication
   guard; the existing join is represented by the drained barrier.
   Does not model storage failure, locks outside this protocol, memory
   allocation, hash collisions, or actual filesystem rename/durability.
*)
EXTENDS Naturals
CONSTANTS PathCount, MaxWrites

Paths == 1..PathCount
Stamps == (0..PathCount) \X (0..(MaxWrites + 1))
Empty == <<0, 0>>
Request == [path : 0..PathCount, epoch : 0..2,
            stamp : Stamps, drained : BOOLEAN]
NoRequest == [path |-> 0, epoch |-> 0, stamp |-> Empty, drained |-> FALSE]
NoResult == [kind |-> "none", request |-> NoRequest, epoch |-> 0,
             latest |-> Empty, actual |-> Empty]

VARIABLES phase, epoch, pending, appendStamp, writes, firstPath, external,
          files, snapshots, staged, result
vars == <<phase, epoch, pending, appendStamp, writes, firstPath, external,
          files, snapshots, staged, result>>
control == <<phase, epoch>>
worker == <<pending, appendStamp, writes, firstPath>>
exporter == <<staged, result>>
disk == <<files, external>>
Drained == phase = "stopped" /\ pending = 0
ActiveEpoch == IF phase = "open" THEN 0 ELSE epoch

Init == /\ phase = "open" /\ epoch = 0
        /\ pending = 0 /\ appendStamp = Empty /\ writes = 0 /\ firstPath = 0
        /\ external = FALSE
        /\ files = [path \in Paths |-> Empty]
        /\ snapshots = files
        /\ staged = NoRequest /\ result = NoResult

Admit(path) ==
    /\ phase = "open" /\ pending = 0 /\ writes < MaxWrites
    /\ pending' = path
    /\ UNCHANGED <<control, appendStamp, writes, firstPath, disk, snapshots, exporter>>

Append ==
    /\ pending # 0 /\ appendStamp = Empty
    /\ writes' = writes + 1
    /\ firstPath' = IF writes = 0 THEN pending ELSE firstPath
    /\ appendStamp' = <<pending, writes'>>
    /\ files' = [files EXCEPT ![pending] = appendStamp']
    /\ UNCHANGED <<control, pending, external, snapshots, exporter>>

Record ==
    /\ appendStamp # Empty
    /\ snapshots' = [snapshots EXCEPT ![pending] = appendStamp]
    /\ pending' = 0 /\ appendStamp' = Empty
    /\ UNCHANGED <<control, writes, firstPath, disk, exporter>>

Freeze ==
    /\ phase = "open" /\ epoch < 2
    /\ epoch' = epoch + 1 /\ phase' = "stopping"
    /\ UNCHANGED <<worker, disk, snapshots, exporter>>

Drain ==
    /\ phase = "stopping" /\ pending = 0
    /\ phase' = "stopped"
    /\ UNCHANGED <<epoch, worker, disk, snapshots, exporter>>

Restart ==
    /\ Drained /\ epoch < 2
    /\ phase' = "open"
    /\ UNCHANGED <<epoch, worker, disk, snapshots, exporter>>

ReplaceFile(path) ==
    /\ ~external /\ files[path] # Empty
    /\ external' = TRUE
    /\ files' = [files EXCEPT ![path] = <<path, MaxWrites + 1>>]
    /\ UNCHANGED <<control, worker, snapshots, exporter>>

Stage(path) ==
    /\ Drained /\ staged.path = 0 /\ snapshots[path] # Empty
    /\ staged' = [path |-> path, epoch |-> epoch,
                  stamp |-> snapshots[path], drained |-> Drained]
    /\ UNCHANGED <<control, worker, disk, snapshots, result>>

CanPublish == /\ Drained
              /\ staged.epoch = ActiveEpoch
              /\ staged.stamp = snapshots[staged.path]
              /\ staged.stamp = files[staged.path]

Finish ==
    /\ staged.path # 0
    /\ result' = [kind |-> IF CanPublish THEN "published" ELSE "rejected",
                  request |-> staged, epoch |-> ActiveEpoch,
                  latest |-> snapshots[staged.path], actual |-> files[staged.path]]
    /\ staged' = NoRequest
    /\ UNCHANGED <<control, worker, disk, snapshots>>

Next == Append \/ Record \/ Freeze \/ Drain \/ Restart \/ Finish
        \/ (\E path \in Paths : Admit(path) \/ Stage(path) \/ ReplaceFile(path))
        \/ UNCHANGED vars

Spec == Init /\ [][Next]_vars /\ WF_vars(Append) /\ WF_vars(Record)
             /\ WF_vars(Drain) /\ WF_vars(Finish)

TypeOK ==
    /\ phase \in {"open", "stopping", "stopped"} /\ epoch \in 0..2
    /\ pending \in 0..PathCount /\ appendStamp \in Stamps
    /\ writes \in 0..MaxWrites /\ firstPath \in 0..PathCount /\ external \in BOOLEAN
    /\ files \in [Paths -> Stamps] /\ snapshots \in [Paths -> Stamps]
    /\ staged \in Request
    /\ result \in [kind : {"none", "published", "rejected"}, request : Request,
                    epoch : 0..2, latest : Stamps, actual : Stamps]

AfterDrain == staged.path = 0 \/ staged.drained
CurrentEpoch == result.kind # "published" \/ result.request.epoch = result.epoch
LatestDestination == result.kind # "published"
                     \/ (result.request.stamp = result.latest
                          /\ result.request.stamp[1] = result.request.path)
CurrentFile == result.kind # "published" \/ result.request.stamp = result.actual
DrainCompletes == (phase = "stopping") ~> (phase = "stopped")
PublishReturns == (staged.path # 0) ~> (staged.path = 0)

ClosedWithoutWrites == Drained /\ writes = 0
FreezeWithWork == phase = "stopping" /\ pending # 0
PublishRevisitedPath == result.kind = "published" /\ firstPath = 1 /\ result.request.stamp = <<1, 3>>
                       /\ snapshots[2] = <<2, 2>>
RejectEarlierEpoch == result.kind = "rejected" /\ result.request.epoch = 1 /\ result.epoch = 2
RejectChangedFile == result.kind = "rejected" /\ result.request.epoch = result.epoch
                     /\ result.request.stamp # result.actual
====

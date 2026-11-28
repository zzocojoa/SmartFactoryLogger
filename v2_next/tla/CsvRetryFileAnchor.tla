--------------------------- MODULE CsvRetryFileAnchor ---------------------------
EXTENDS Integers

\* RV01 single CSV worker. backend/FacilityData/repository.py:5420-5435 opens
\* each sink. Lines 5468-5518 and 5540-5594 drain before new settings or dates;
\* 5675-5691 close after an error; 5697-5725 drain at shutdown. Deferred shutdown
\* writes build a fresh suffix at 5750-5781. Lines 1259-1264 pin the admitted root.
\* Lines 4264-4266 reject a different file name. CsvRetryFileExtent.tla checks
\* the byte readback and the extent ownership after this destination check.
\* One old pending row at most per enabled sink. An established file already
\* holds a committed prefix. Its suffix differs from the pending row's time.
\* A recoverable fault closes both handles. Each sink then has one successful
\* retry open. A failed initial open and independently empty buffers are tested.
\* Real filesystem identities are stable here. The timestamp suffix, configured
\* root, date partition and sink together stand for the destination identity.
\* No concurrent writers, pressure accounting, file probes, I/O contents,
\* repeated failures or clean service shutdown verdict are modelled. Fairness
\* assumes the single worker takes an available step after I/O recovers.

CONSTANTS Sinks, OpenedInitially, Buffered, Routes
ASSUME /\ Sinks \subseteq {1, 2} /\ Sinks # {}
       /\ OpenedInitially \subseteq Sinks /\ Buffered \subseteq Sinks
       /\ Routes \subseteq 0..3 /\ Routes # {}

VARIABLES route, pc, active, files
vars == <<route, pc, active, files>>

\* 0 normal flush, 1 settings generation, 2 file-date rollover, 3 shutdown.
OldScope == [generation |-> 1, day |-> 1]
NextScope == CASE route = 1 -> [OldScope EXCEPT !.generation = 2]
               [] route = 2 -> [OldScope EXCEPT !.day = 2]
               [] OTHER -> OldScope
SeedSuffix(s) == 90101 + (s - 1) * 10
PendingSuffix(s) == SeedSuffix(s) + 1
FollowingSuffix(s) == SeedSuffix(s) + 2
SavedName == [scope: [generation: 1..2, day: 1..2], suffix: Nat]
NoName == [scope |-> OldScope, suffix |-> 0]
EmptyFile == [anchor |-> 0, handle |-> 0, pending |-> FALSE, bound |-> NoName,
              saved |-> NoName, following |-> NoName]
Drained == \A s \in Sinks : ~files[s].pending
Terminal == pc \in {"done", "stopped", "manual"}
UsesNewPartition == route \in {1, 2}

Init == /\ route \in Routes /\ pc = "seed" /\ active = OldScope
        /\ files = [s \in Sinks |-> EmptyFile]

OpenInitial == /\ pc = "seed"
               /\ files' = [s \in Sinks |-> IF s \in OpenedInitially
                   THEN [files[s] EXCEPT !.anchor = SeedSuffix(s), !.handle = SeedSuffix(s)]
                   ELSE files[s]]
               /\ pc' = "bound" /\ UNCHANGED <<route, active>>

StagePending == /\ pc = "bound"
                /\ files' = [s \in Sinks |-> [files[s] EXCEPT !.pending = s \in Buffered,
                    !.bound = IF s \in Buffered \cap OpenedInitially
                              THEN [scope |-> active, suffix |-> files[s].handle] ELSE NoName]]
                /\ pc' = "fault" /\ UNCHANGED <<route, active>>

CloseAfterFault == /\ pc = "fault"
                   /\ files' = [s \in Sinks |-> [files[s] EXCEPT !.handle = 0,
                                !.anchor = IF files[s].pending THEN @ ELSE 0]]
                   /\ pc' = "drain" /\ UNCHANGED <<route, active>>

OpenRetry(s) == /\ pc = "drain" /\ files[s].pending /\ files[s].handle = 0
                /\ LET chosen == IF files[s].anchor # 0 THEN files[s].anchor ELSE PendingSuffix(s)
                   IN files' = [files EXCEPT ![s].anchor = chosen, ![s].handle = chosen]
                /\ UNCHANGED <<route, pc, active>>

WriteRetained(s) == /\ pc = "drain" /\ files[s].pending /\ files[s].handle # 0
                    /\ LET currentName == [scope |-> active, suffix |-> files[s].handle]
                       IN IF files[s].bound # NoName /\ currentName # files[s].bound
                          THEN /\ pc' = "manual" /\ UNCHANGED files
                          ELSE /\ pc' = pc
                               /\ files' = [files EXCEPT ![s].pending = FALSE, ![s].saved = currentName]
                    /\ UNCHANGED <<route, active>>

AdoptNext == /\ pc = "drain" /\ route # 3 /\ Drained
             /\ active' = NextScope
             /\ files' = IF UsesNewPartition THEN [s \in Sinks |-> [files[s] EXCEPT !.anchor = 0, !.handle = 0]]
                          ELSE files
             /\ pc' = "next" /\ UNCHANGED route

WriteFollowing == /\ pc = "next"
                  /\ files' = [s \in Sinks |-> LET chosen == IF files[s].anchor # 0 THEN files[s].anchor ELSE FollowingSuffix(s)
                     IN [files[s] EXCEPT !.anchor = chosen, !.handle = chosen,
                         !.following = [scope |-> active, suffix |-> chosen]]]
                  /\ pc' = "done" /\ UNCHANGED <<route, active>>

Stop == /\ pc = "drain" /\ route = 3 /\ Drained
        /\ files' = [s \in Sinks |-> [files[s] EXCEPT !.anchor = 0, !.handle = 0]]
        /\ pc' = "stopped" /\ UNCHANGED <<route, active>>

Next == OpenInitial \/ StagePending \/ CloseAfterFault \/ (\E s \in Sinks : OpenRetry(s) \/ WriteRetained(s))
        \/ AdoptNext \/ WriteFollowing \/ Stop \/ (Terminal /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)

TypeOK == /\ route \in Routes /\ active \in [generation: 1..2, day: 1..2]
          /\ pc \in {"seed", "bound", "fault", "drain", "next", "done", "stopped", "manual"}
          /\ files \in [Sinks -> [anchor: Nat, handle: Nat, pending: BOOLEAN,
                                   bound: SavedName, saved: SavedName, following: SavedName]]

NoFalseRecovery == pc # "manual"
FailedOpenHasNoAnchor == pc = "bound" => \A s \in Sinks \ OpenedInitially : files[s].anchor = 0
IdleSinkReleasesAnchor == pc = "drain" => \A s \in Sinks \ Buffered : files[s].anchor = 0
DrainsBeforeHandoff == pc \in {"next", "done", "stopped"} => Drained
NewScopeGetsNewFile == UsesNewPartition /\ pc = "done" =>
    \A s \in Sinks : files[s].following = [scope |-> NextScope, suffix |-> FollowingSuffix(s)]
ShutdownClosesHandles == pc = "stopped" => \A s \in Sinks : files[s].handle = 0 /\ files[s].anchor = 0
EventuallyDecides == <>Terminal

V1Retry == 1 \in Sinks /\ files[1].saved.suffix = SeedSuffix(1) /\ pc = "done"
V2Retry == 2 \in Sinks /\ files[2].saved.suffix = SeedSuffix(2) /\ pc = "done"
ConfigHandoff == route = 1 /\ active = NextScope /\ pc = "done"
DayHandoff == route = 2 /\ active = NextScope /\ pc = "done"
ShutdownDrain == route = 3 /\ pc = "stopped" /\ Drained
UnopenedFallback == 2 \in Sinks /\ files[2].saved.suffix = PendingSuffix(2) /\ pc = "done"
IdleSinkReleased == 2 \in Sinks /\ 2 \in OpenedInitially /\ 2 \notin Buffered
                    /\ files[2].anchor = 0 /\ pc = "drain"
ZeroRowStop == Buffered = {} /\ pc = "stopped"
===============================================================================

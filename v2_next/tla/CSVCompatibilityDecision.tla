---- MODULE CSVCompatibilityDecision ----
(* Baseline HEAD c66417ca, backend/FacilityData/repository.py SHA256
 732a6b673a7f3b6871a2b471bd30829ffe2d0dff61f8d2207edfd1a6918a50d7.
 Whole source was read in the preceding target plus its exact source diff;
 this unchanged hash was verified and 1333-1465 reread for this target.
 Candidate repository SHA256
 380e73874916d917fbb45a9a431111a4123d3479d80fa290b5ccbe80190f9bb1.
 Source: 1351-1402 opener; 1333-1349 operational/rule suffix selection;
 1404-1419 known-header check; 1422-1466 current header/first-row/metadata
 check. Baseline catch 1447-1449 collapsed read/parse/close errors to False;
 candidate 1447-1451 propagates to the opener's 1399-1402 refusal.
 CurrentDecision's unknown represents that exception propagation, not a new
 enum return in the Python public API. The remaining decision guards match
 the original Python Boolean checks and outer exception boundary.

 One finite writer decision call, optionally one explicit later call after a
 refusal. No queue/CV/mutex/resource handover, waits or liveness requirement
 apply. External read outcomes are constants; no unbounded faulty I/O is
 assumed eventually to succeed. Calls=2 explicitly supplies a later caller
 and a resolved base read; it does not assert automatic retry.
 unknown means an inconclusive read/parse/close failure. A successfully read
 old/missing/legacy rule is MISMATCH, not unknown, and may roll over normally.
 Input constants are not consulted until their actual read phase. The schema
 preflight is short-circuited when base columns are already the same; the
 final selected target is checked independently when it exists/nonempty.
 Absence/empty and observed read results are assumed stable except transient
 read faults. No concurrent file changes, actual append transaction, parser,
 bytes/RSS reservation, close ownership or identity proof is claimed here.
 Registered/reopen read reservation remains OPEN and outside this target.

 selected is an internal candidate; rolloverChosen records the decision to
 choose a different candidate. A later target read error can refuse opening
 without retroactively invalidating an earlier, justified selection. Safety
 checks use only observations made before each authorization, not future
 input knowledge. NoUnknownAuthorization and the proof requirements are
 frozen before the production change and original-capability RED.
*)
EXTENDS Naturals
CONSTANTS BaseExtent, BaseRead, KnownRead, Operational, ColumnsRead,
          SchemaExtent, SchemaRead, RuleExtent, TargetRead, Calls
VARIABLE c
vars == <<c>>
Extents == {"absent","empty","existing"}
Compatibility == {"current","mismatch","unknown"}
Phases == {"begin","baseRead","knownRead","columnsRead","schemaProbe",
           "schemaRead","chooseSchema","chooseRule","targetProbe","targetRead",
           "authorize","refuse","done"}
ASSUME /\ BaseExtent \in Extents /\ SchemaExtent \in Extents /\ RuleExtent \in Extents
       /\ BaseRead \in Compatibility /\ SchemaRead \in Compatibility /\ TargetRead \in Compatibility
       /\ KnownRead \in {"known","foreign","unknown"}
       /\ ColumnsRead \in {"same","different","unknown"} /\ Operational \in BOOLEAN
       /\ Calls \in {1,2}
CurrentDecision(result) == result
Fresh(call, prior) == [pc |-> "begin", call |-> call, priorRefused |-> prior,
 baseObs |-> "unread", knownObs |-> "unread", columnObs |-> "unread",
 schemaObs |-> "unread", targetObs |-> "unread", selected |-> "base",
 rolloverChosen |-> FALSE, selectionClean |-> TRUE, openAuthorized |-> FALSE,
 openClean |-> TRUE, errorSeen |-> FALSE, outcome |-> "pending"]
Init == c=Fresh(1,FALSE)
ObservedClean == "unknown" \notin {c.baseObs,c.knownObs,c.columnObs,c.schemaObs,c.targetObs}
SelectedExtent == IF c.selected="schema" THEN SchemaExtent ELSE RuleExtent
Begin ==
 /\ c.pc="begin"
 /\ c'=[c EXCEPT !.pc=IF BaseExtent="existing" THEN "baseRead" ELSE "authorize"]
ReadBase ==
 /\ c.pc="baseRead"
 /\ LET observed == IF c.call=1 THEN BaseRead ELSE "current"
        decision == CurrentDecision(observed)
    IN c'=[c EXCEPT !.baseObs=observed, !.errorSeen=@ \/ observed="unknown",
          !.pc=CASE decision="current" -> "authorize"
                   [] decision="mismatch" -> "knownRead" [] OTHER -> "refuse"]
ReadKnown ==
 /\ c.pc="knownRead"
 /\ c'=[c EXCEPT !.knownObs=KnownRead, !.errorSeen=@ \/ KnownRead="unknown",
                  !.pc=IF KnownRead="known"
                         THEN IF Operational THEN "columnsRead" ELSE "chooseSchema"
                         ELSE "refuse"]
ReadColumns ==
 /\ c.pc="columnsRead"
 /\ c'=[c EXCEPT !.columnObs=ColumnsRead, !.errorSeen=@ \/ ColumnsRead="unknown",
                  !.pc=CASE ColumnsRead="same" -> "chooseRule"
                           [] ColumnsRead="different" -> "schemaProbe" [] OTHER -> "refuse"]
SchemaProbe ==
 /\ c.pc="schemaProbe"
 /\ c'=[c EXCEPT !.pc=IF SchemaExtent="existing" THEN "schemaRead" ELSE "chooseSchema"]
ReadSchema ==
 /\ c.pc="schemaRead"
 /\ LET decision == CurrentDecision(SchemaRead)
    IN c'=[c EXCEPT !.schemaObs=SchemaRead, !.errorSeen=@ \/ SchemaRead="unknown",
          !.pc=CASE decision="current" -> "chooseSchema"
                   [] decision="mismatch" -> "chooseRule" [] OTHER -> "refuse"]
Choose(path) ==
 /\ c.pc=IF path="schema" THEN "chooseSchema" ELSE "chooseRule"
 /\ c'=[c EXCEPT !.selected=path, !.rolloverChosen=TRUE,
                  !.selectionClean=ObservedClean, !.pc="targetProbe"]
TargetProbe ==
 /\ c.pc="targetProbe"
 /\ c'=[c EXCEPT !.pc=IF SelectedExtent="existing" THEN "targetRead" ELSE "authorize"]
ReadTarget ==
 /\ c.pc="targetRead"
 /\ LET decision == CurrentDecision(TargetRead)
    IN c'=[c EXCEPT !.targetObs=TargetRead, !.errorSeen=@ \/ TargetRead="unknown",
                    !.pc=IF decision="current" THEN "authorize" ELSE "refuse"]
Authorize ==
 /\ c.pc="authorize"
 /\ c'=[c EXCEPT !.pc="done", !.openAuthorized=TRUE,
                  !.openClean=ObservedClean, !.outcome="allowed"]
Refuse ==
 /\ c.pc="refuse"
 /\ c'=[c EXCEPT !.pc="done", !.outcome="refused"]
LaterCall ==
 /\ c.pc="done" /\ c.call<Calls /\ c.outcome="refused"
 /\ c'=Fresh(c.call+1,TRUE)
Done == c.pc="done" /\ UNCHANGED c
Next == Begin \/ ReadBase \/ ReadKnown \/ ReadColumns \/ SchemaProbe \/ ReadSchema
     \/ Choose("schema") \/ Choose("rule") \/ TargetProbe \/ ReadTarget
     \/ Authorize \/ Refuse \/ LaterCall \/ Done
Spec == Init /\ [][Next]_vars
TypeOK == /\ c.pc \in Phases /\ c.call \in 1..Calls
          /\ c.selected \in {"base","schema","rule"}
          /\ c.baseObs \in Compatibility \cup {"unread"}
          /\ c.knownObs \in {"known","foreign","unknown","unread"}
          /\ c.columnObs \in {"same","different","unknown","unread"}
          /\ c.schemaObs \in Compatibility \cup {"unread"}
          /\ c.targetObs \in Compatibility \cup {"unread"}
          /\ c.outcome \in {"pending","refused","allowed"}
          /\ \A key \in {"priorRefused","rolloverChosen","selectionClean","openAuthorized",
                          "openClean","errorSeen"}: c[key] \in BOOLEAN
NoUnknownAuthorization == c.selectionClean /\ c.openClean
RolloverProof == c.rolloverChosen =>
 /\ c.baseObs="mismatch" /\ c.knownObs="known"
 /\ (Operational => c.columnObs \in {"same","different"})
 /\ (c.selected="rule" => Operational /\ (c.columnObs="same"
         \/ (c.columnObs="different" /\ SchemaExtent="existing" /\ c.schemaObs="mismatch")))
OpenProof == c.openAuthorized =>
 /\ c.outcome="allowed"
 /\ IF c.selected="base"
       THEN BaseExtent \in {"absent","empty"} \/ c.baseObs="current"
       ELSE c.rolloverChosen /\ (SelectedExtent \in {"absent","empty"} \/ c.targetObs="current")
ValidAppend == c.openAuthorized /\ c.selected="base" /\ c.baseObs="current"
KnownRollover == c.openAuthorized /\ c.selected="schema" /\ c.knownObs="known"
RuleRollover == c.openAuthorized /\ c.selected="rule"
UnknownRefusal == c.pc="done" /\ c.outcome="refused" /\ c.errorSeen
KnownUnknownRefusal == UnknownRefusal /\ c.knownObs="unknown"
ColumnsUnknownRefusal == UnknownRefusal /\ c.columnObs="unknown"
SchemaUnknownRefusal == UnknownRefusal /\ c.schemaObs="unknown"
TargetUnknownRefusal == UnknownRefusal /\ c.targetObs="unknown"
LaterResolvedAppend == ValidAppend /\ c.call=2 /\ c.priorRefused
====

--------------------- MODULE SummaryDecodeErrorInput ---------------------
EXTENDS Naturals, FiniteSets, Sequences, TLC
(* Bounded ownership protocol, NOT a Python/codec/CSV/RSS proof.
   Source fact.py SHA256 f49e6096bbeed4112c55a237475d5dd2d0083d8f4e7923e94fa7f8f6aa1a64bf.
   Read basis: HEAD fa3af058 whole-file CRLF SHA ab36c05be8437bdefac04cfea5b39a766c877e0f9d1ec7bfadec8516f60eb338;
   entire current diff reviewed. Constants54-63; physical reader1408+, catch1423+;
   helper1467+ closes/detaches reader/lines/text before quota context exit.
   Each invocation creates an error and unique symbolic input IDs. Aliases may
   share content; Distinct adds a decoder/BOM copy. input/data/self.buffer are
   inactive-frame roots; active handle remains after clear_frames. The active
   physical frame cannot be cleared: its finally and helper detach are explicit.
   On the modeled readline UnicodeDecodeError, line is None (assignment failed);
   lineClean records execution of its finally, not a fictitious extra byte copy.
   Foreign context/cause tokens are preserved but foreign-owned bytes excluded.
   One charged lease covers these inputs by the independently checked CSV ledger;
   this model does not prove its arithmetic. Atomic writes, finite returning I/O,
   built-in UnicodeDecodeError, stdlib clear_frames and successful normal cleanup
   are assumptions. Frame aliases are the union over Frames inactive frames;
   Frames1/2 deliberately share the same abstract union, not a traversal proof.
   Reasons0/1/2 identify the three cached known reasons;3 is static fallback.
   No custom codec, OOM/BaseException, stuck I/O/uncertain close,
   arbitrary foreign traceback aliases, offline path or caller/body exception.
   Fairness of Next gives finite-stage progress; environment errors do not retry
   forever: Attempts is fixed1..3. Frames0..2; positions0..2; reasons0..3.
   Native RED combined aliases/encoding retention is reproduced (13 failures);
   object/args omission has native source-copy control correspondence; dropping
   all clear_frames has native correspondence, but its three isolated alias
   controls and remaining mutations are model-only, not current product bugs.
*)
CONSTANTS Attempts, Frames, Distinct, Reason, Position, Foreign
VARIABLE h
vars == <<h>>
Phases == {"start","encoding","reason","object","args","note","frames",
           "raise","line","detach","close","refund","retain","done"}
Primary(i) == 2*i-1
Inputs(i) == IF Distinct THEN {Primary(i),2*i} ELSE {Primary(i)}
FrameAliases(i) == IF Frames=0 THEN {} ELSE Inputs(i)
Owned == h.obj \cup h.args \cup h.input \cup h.data \cup h.selfbuf \cup h.handle \cup h.old
PastSanitize == h.pc \in {"raise","line","detach","close","refund","retain","done"}
Init == h = [pc |-> "start", i |-> 0, lease |-> 0, leases |-> 0, refunds |-> 0,
  obj |-> {}, args |-> {}, input |-> {}, data |-> {}, selfbuf |-> {}, handle |-> {}, old |-> {},
  id |-> 0, kind |-> "UnicodeDecodeError", start |-> Position, end |-> Position+1,
  context |-> Foreign, cause |-> Foreign, enc |-> 0, reason |-> 0, note |-> FALSE,
  lineClean |-> TRUE, closed |-> TRUE, raised |-> FALSE, success |-> FALSE, errors |-> <<>>]
Start == /\ h.pc="start" /\ h.i<Attempts
 /\ LET i == h.i+1 IN h'=[h EXCEPT !.pc="encoding", !.i=i, !.id=i,
     !.lease=1, !.leases=@+1, !.obj={Primary(i)}, !.args={Primary(i)},
     !.input=FrameAliases(i), !.data=FrameAliases(i), !.selfbuf=FrameAliases(i),
     !.handle=Inputs(i), !.enc=1, !.reason=Reason+1, !.note=FALSE,
     !.lineClean=FALSE, !.closed=FALSE, !.raised=FALSE]
Encoding == /\ h.pc="encoding" /\ h'=[h EXCEPT !.enc=0, !.pc="reason"]
ReasonCache == /\ h.pc="reason" /\ h'=[h EXCEPT !.reason=Reason, !.pc="object"]
Object == /\ h.pc="object" /\ h'=[h EXCEPT !.obj={}, !.pc="args"]
Args == /\ h.pc="args" /\ h'=[h EXCEPT !.args={}, !.pc="note"]
Note == /\ h.pc="note" /\ h'=[h EXCEPT !.note=TRUE, !.pc="frames"]
ClearFrames == /\ h.pc="frames" /\ h'=[h EXCEPT !.input={}, !.data={}, !.selfbuf={}, !.pc="raise"]
Raise == /\ h.pc="raise" /\ h'=[h EXCEPT !.raised=TRUE, !.pc="line"]
LineFinally == /\ h.pc="line" /\ h'=[h EXCEPT !.lineClean=TRUE, !.pc="detach"]
Detach == /\ h.pc="detach" /\ h'=[h EXCEPT !.handle={}, !.pc="close"]
Close == /\ h.pc="close" /\ h'=[h EXCEPT !.closed=TRUE, !.pc="refund"]
Refund == /\ h.pc="refund" /\ h'=[h EXCEPT !.lease=0, !.refunds=@+1, !.pc="retain"]
Retain == /\ h.pc="retain" /\ h'=[h EXCEPT !.old=Owned, !.errors=Append(@,h.id),
                                        !.pc=IF h.i=Attempts THEN "done" ELSE "start"]
Next == Start \/ Encoding \/ ReasonCache \/ Object \/ Args \/ Note \/ ClearFrames
 \/ Raise \/ LineFinally \/ Detach \/ Close \/ Refund \/ Retain \/ (h.pc="done" /\ UNCHANGED h)
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
TypeOK == /\ h.pc \in Phases /\ h.i \in 0..Attempts /\ h.lease \in 0..1
 /\ h.refunds \in 0..Attempts /\ h.leases \in 0..Attempts
QuotaCoversOwned == Owned#{} => h.lease=1
AliasesCleared == PastSanitize => h.obj \cup h.args \cup h.input \cup h.data \cup h.selfbuf={}
ActiveCleanup == h.pc \in {"refund","retain","done"} => h.lineClean /\ h.handle={} /\ h.closed
IdentityPreserved == h.kind="UnicodeDecodeError" /\ h.id=h.i
PositionsPreserved == h.start=Position /\ h.end=Position+1
ForeignPreserved == h.context=Foreign /\ h.cause=Foreign
StaticDiagnostics == PastSanitize => h.enc=0 /\ h.reason=Reason /\ h.note
FailurePropagates == /\ ~h.success /\ (h.pc \in {"line","detach","close","refund","retain","done"} => h.raised)
RefundOnce == h.leases=h.refunds+h.lease
RepeatedClean == h.old={} /\ (h.pc="done" => h.errors=[i \in 1..Attempts |-> i])
Progress == <> (h.pc="done")
HasAliases == h.pc="encoding" /\ h.obj#{} /\ h.args#{} /\ (Frames=0 \/ h.input#{})
ObjectOnlyInsufficient == h.pc="args" /\ h.obj={} /\ h.args#{}
DistinctCopy == h.pc="encoding" /\ Cardinality(Owned)=2
InactiveClearedActiveLive == h.pc="raise" /\ h.input={} /\ h.handle#{}
Fallback == h.pc="raise" /\ Reason=3 /\ h.reason=3
ForeignKept == h.pc="done" /\ Foreign /\ h.context /\ h.cause
CleanExit == h.pc="done" /\ h.refunds=Attempts /\ Owned={}
Repeated == h.pc="done" /\ Len(h.errors)=3
CachedKnown == h.pc="raise" /\ Reason \in 0..2 /\ h.reason=Reason
=============================================================================

--------------------- MODULE RealtimeCsvAsciiProfile ---------------------
EXTENDS Naturals, Sequences, FiniteSets
CONSTANTS Calls, Rows, N, H, Ascii, BOM, Chunk, Change, Mode, FailAt,
          StopAfter, Grant, Other, Capacity, Scratch, Q
(* One synchronous retain_consumer_row=True caller; no new racing mutex/CV.
   Complete prior repository5550/c6f6 and fact2268/cabead sources read, then
   complete frozen changes and final relevant bodies read. Whole-file hash
   reversal proves repository differs only by private keyword. Git HEAD fact
   converted to CRLF reproduces prior whole-read cabead; complete current diff
   and changed bodies establish final source correspondence without omitted
   changes. Final repository5551 SHA234fb44898a8ef81cc09dd9dc1502a08bbd3f5df6f677d983a22e35854122572;
   fact2355 SHA041c1462650be28302914e6cc81b9373726e933a4379866256f975713d80192b.
   fact1363-1374 Q;1425-1477 preflight N/H/ASCII/BOM;1480-1513 raw guard;
   1516-1550 physical limits/error input;1553-1574 first H then N;1578-1639
   admission/construction/entry failure/cleanup. repository989-1006 budget,
   1707-1722 outer field-limit/frame/header scope;1769+ join,1821+ fallback.
   Profile N,H,Ascii,BOM correctly describes OriginalBytes: raw lexical CSV
   sizing is a native/other-model obligation. Input rows here are unquoted
   finite newline records, valid wide UTF8 uses C3 A9. Real quoted/multiline
   dialect stays native coverage. At Seek, environment can replace bytes on
   SAME raw handle, including equal-length wide header/body, wrong/truncated
   BOM, header H+1<=N, or body N+1. Reader never writes the source.
   Chunk1/2/3 is a small codec-window boundary, not production8192 sizing.
   Guard checks each full raw chunk BEFORE decoder receives it; BOM prefix can
   cross chunks. decodedRaw is a GHOST history, not retained implementation
   memory. buffer is codec read-ahead and can cross header H; recordLen counts
   one current logical record, and an H+1 probe can exist before rejection.
   NO property bounds all decode/read-ahead by H. Only delivered header<=H,
   delivered body<=N. Fixed codec/probe contents and CPython Q arithmetic are
   EXTERNAL hypotheses checked separately by Lean/native; no numeric/RSS proof.
   Q uses ASCII or generic envelope selected by preflight, never spare SPOT
   budget. Other is fixed CSV occupancy, including existing metadata. None
   callback is full OWNED grant; exact, short and denied entry are explicit.
   previous/current/frameRow can alias the same row; ContentRows uses union.
   Header is one allocation despite its aliases. Reader/guard shells may live
   after detach. Constructor Mode is an injected test substitution before
   TextIO assignment/outer yield; its completed input/transport frames require
   inner clear and explicit transport close when text=None. Raw/body fault
   choices model ordinary returning I/O/consumer exceptions. Invalid FF input
   models generic UnicodeDecodeError cleansing; identity/context are preserved.
   Same-thread nested RLock overrides form one protected interval; numeric
   policy is native integration coverage. Standard close is returning and
   idempotent; clear_frames clears completed frames. No fatal/OOM/BaseException,
   uncertain close, foreign codec, external copied body/header aliases, full
   owner pipeline/SQLite/index, or allocator/object overhead proof. Weak
   fairness applies only helper phases. Progress is conditional on consumer
   returning/continuing calls; an indefinitely parked owner keeps its quota.
   Active budget20min before start; WSL only explicitly granted,90s/512MiB.
*)
ASSUME /\ Calls \in 0..3 /\ Rows \in {0,1,3} /\ N >= H /\ H > 0
       /\ Ascii \in BOOLEAN /\ BOM \in BOOLEAN /\ Chunk \in 1..3
       /\ (~Ascii => H >= (IF BOM THEN 6 ELSE 3))
       /\ (BOM => H >= 4) /\ N >= 3
       /\ StopAfter \in 0..Rows /\ FailAt \subseteq 0..Rows
       /\ Other \in 0..Capacity /\ Q > Scratch /\ Scratch > 0
       /\ Change \in {"none","wideHeader","wideBody","wrongBom","truncBom","headerGrow","bodyGrow","badUtf8"}
       /\ (Change = "headerGrow" => ~BOM /\ H < N)
       /\ (Change = "wideHeader" => H >= (IF BOM THEN 6 ELSE 3))
       /\ (Change \in {"wrongBom","truncBom"} => Ascii /\ BOM)
       /\ (Change \in {"wideBody","bodyGrow","badUtf8"} => Rows > 0)
       /\ Mode \in {"normal","raw","constructor","body","scan"}
       /\ Grant \in {"full","none","shortScan","shortParser","denyScan","denyParser"}
VARIABLES h, charged
vars == <<h, charged>>
Min(a,b) == IF a < b THEN a ELSE b
BomBytes == <<239,187,191>>
Line(n,wide,bad) == [i \in 1..n |-> IF i=n THEN 10 ELSE IF bad /\ i=1 THEN 255
                     ELSE IF wide /\ i=1 THEN 195 ELSE IF wide /\ i=2 THEN 169 ELSE 65]
Prefix == IF BOM THEN BomBytes ELSE <<>>
OriginalHeader == Prefix \o Line(H-Len(Prefix), ~Ascii, FALSE)
ActualHeader == IF Change="truncBom" THEN SubSeq(BomBytes,1,2)
                ELSE (IF Change="wrongBom" THEN <<238,187,191>> ELSE Prefix)
                     \o Line(H-Len(Prefix)+(IF Change="headerGrow" THEN 1 ELSE 0),
                             ~Ascii \/ Change="wideHeader", FALSE)
RECURSIVE Bodies(_,_)
Bodies(k,changed) == IF k=0 THEN <<>> ELSE Bodies(k-1,changed)
 \o Line(N+(IF changed /\ k=1 /\ Change="bodyGrow" THEN 1 ELSE 0),
          changed /\ k=1 /\ Change="wideBody", changed /\ k=1 /\ Change="badUtf8")
OriginalBytes == OriginalHeader \o Bodies(Rows,FALSE)
ActualBytes == IF Change="truncBom" THEN ActualHeader ELSE ActualHeader \o Bodies(Rows,TRUE)
Amount(stage,size) == IF Grant=stage THEN size-1 ELSE size
ContentRows == {h.previous,h.current,h.frameRow} \ {0}
LiveContents == h.transport \/ h.text \/ h.readerLinked \/ h.guardAttached \/ h.header
                \/ h.cbuf \/ ContentRows # {} \/ h.frameBytes \/ (h.frameTransport /\ h.transport) \/ h.errorInput
                \/ h.chunk # <<>> \/ h.buffer # <<>> \/ h.recordLen > 0
ClearedFrames(nextPc) == [h EXCEPT !.frameRow=0, !.frameBytes=FALSE,
                         !.frameTransport=FALSE, !.pc=nextPc]
Init == /\ charged=Other
 /\ h=[pc |-> "between", call |-> 0, raw |-> FALSE, transport |-> FALSE, text |-> FALSE,
        readerLinked |-> FALSE, readerAlias |-> FALSE, guardAttached |-> FALSE, guardAlias |-> FALSE,
        scanCredit |-> 0, quota |-> 0, scanBuf |-> FALSE, profiled |-> FALSE, seeked |-> FALSE,
        admitted |-> FALSE, constructed |-> FALSE, offset |-> 1, chunkStart |-> 1,
        prefixLeft |-> 0, chunk |-> <<>>, buffer |-> <<>>, decodedRaw |-> <<>>, decodedEOF |-> FALSE,
        record |-> 0, recordLen |-> 0, limit |-> H, header |-> FALSE, headerBytes |-> 0, cbuf |-> FALSE,
        previous |-> 0, current |-> 0, frameRow |-> 0, frameBytes |-> FALSE,
        frameTransport |-> FALSE, errorInput |-> FALSE, override |-> FALSE, yielded |-> FALSE,
        rowsDone |-> 0, ids |-> <<>>, sizes |-> <<>>, eof |-> FALSE, early |-> FALSE,
        error |-> "none", raised |-> "none", context |-> "foreign", raisedContext |-> "foreign",
        scanLeases |-> 0, scanRefunds |-> 0, leases |-> 0, refunds |-> 0,
        refunded |-> FALSE, writes |-> 0]
Start == /\ h.pc="between" /\ h.call<Calls
 /\ h'=[h EXCEPT !.call=@+1, !.pc="open", !.profiled=FALSE, !.seeked=FALSE,
        !.admitted=FALSE, !.constructed=FALSE, !.offset=1, !.chunkStart=1,
        !.prefixLeft=IF Ascii /\ BOM THEN 3 ELSE 0,
        !.decodedRaw= <<>>, !.decodedEOF=FALSE, !.record=0, !.limit=H, !.headerBytes=0,
        !.rowsDone=0, !.ids= <<>>, !.sizes= <<>>, !.eof=FALSE, !.early=FALSE,
        !.error="none", !.raised="none", !.refunded=FALSE, !.yielded=FALSE]
 /\ UNCHANGED charged
Open == /\ h.pc="open" /\ h'=[h EXCEPT !.raw=TRUE, !.pc="scanReserve"] /\ UNCHANGED charged
ScanReserve == /\ h.pc="scanReserve"
 /\ LET a==Amount("shortScan",Scratch) IN
    IF Grant#"denyScan" /\ charged+a<=Capacity
    THEN /\ charged'=charged+a
         /\ h'=[h EXCEPT !.scanCredit=a, !.scanLeases=@+1,
                !.pc=IF a=Scratch THEN "scan" ELSE "scanRefund",
                !.error=IF a<Scratch THEN "shortScan" ELSE @]
    ELSE /\ UNCHANGED charged /\ h'=[h EXCEPT !.error="denyScan", !.pc="closeRaw"]
Scan == /\ h.pc="scan"
 /\ h'=[h EXCEPT !.scanBuf=TRUE, !.profiled=Mode#"scan", !.pc="dropScan",
        !.error=IF Mode="scan" THEN "scanError" ELSE @] /\ UNCHANGED charged
DropScan == /\ h.pc="dropScan" /\ h'=[h EXCEPT !.scanBuf=FALSE, !.pc="scanRefund"] /\ UNCHANGED charged
ScanRefund == /\ h.pc="scanRefund" /\ charged'=charged-h.scanCredit
 /\ h'=[h EXCEPT !.scanCredit=0, !.scanRefunds=@+1, !.pc=IF h.error="none" THEN "seek" ELSE "closeRaw"]
Seek == /\ h.pc="seek" /\ h'=[h EXCEPT !.seeked=TRUE, !.pc="reserve"] /\ UNCHANGED charged
Reserve == /\ h.pc="reserve"
 /\ LET a==Amount("shortParser",Q) IN
    IF Grant#"denyParser" /\ charged+a<=Capacity
    THEN /\ charged'=charged+a
         /\ h'=[h EXCEPT !.quota=a, !.leases=@+1, !.admitted=a=Q,
                !.pc=IF a=Q THEN "transport" ELSE "refund",
                !.error=IF a<Q THEN "shortParser" ELSE @]
    ELSE /\ UNCHANGED charged /\ h'=[h EXCEPT !.error="denyParser", !.pc="closeRaw"]
Transport == /\ h.pc="transport"
 /\ h'=[h EXCEPT !.transport=Ascii, !.guardAttached=Ascii,
        !.guardAlias=Ascii, !.pc="construct"] /\ UNCHANGED charged
Construct == /\ h.pc="construct"
 /\ h'=(IF Mode="constructor"
        THEN [h EXCEPT !.frameBytes=TRUE, !.frameTransport=Ascii, !.error="constructorError", !.pc="innerClear"]
        ELSE [h EXCEPT !.text=TRUE, !.readerLinked=TRUE, !.readerAlias=TRUE,
                       !.constructed=TRUE, !.pc="acquire"])
 /\ UNCHANGED charged
Acquire == /\ h.pc="acquire" /\ h'=[h EXCEPT !.override=TRUE, !.yielded=TRUE, !.pc="ready"] /\ UNCHANGED charged
AskNext == /\ h.pc="ready" /\ (h.rowsDone<StopAfter \/ h.rowsDone=Rows)
 /\ h'=[h EXCEPT !.pc="physical"] /\ UNCHANGED charged
EarlyReturn == /\ h.pc="ready" /\ h.rowsDone=StopAfter /\ h.rowsDone<Rows
 /\ h'=[h EXCEPT !.early=TRUE, !.pc="scopeExit"] /\ UNCHANGED charged
NeedRaw == /\ h.pc="physical" /\ h.buffer= <<>> /\ ~h.decodedEOF
 /\ h'=[h EXCEPT !.pc="fetch"] /\ UNCHANGED charged
Fetch == /\ h.pc="fetch"
 /\ LET n==Min(Chunk,Len(ActualBytes)-h.offset+1) IN
    h'=[h EXCEPT !.chunk=SubSeq(ActualBytes,h.offset,h.offset+n-1),
         !.chunkStart=h.offset, !.offset=@+n, !.pc="validate"]
 /\ UNCHANGED charged
RawFault == /\ h.pc="fetch" /\ Mode="raw" /\ h.rowsDone \in FailAt
 /\ h'=[h EXCEPT !.frameBytes=TRUE, !.error="rawError", !.pc="errorRoute"] /\ UNCHANGED charged
Pfx == Min(Len(h.chunk),h.prefixLeft)
BomOK == IF Len(h.chunk)=0 THEN h.prefixLeft=0
         ELSE \A i \in 1..Pfx: h.chunk[i]=BomBytes[3-h.prefixLeft+i]
AsciiOK == \A i \in (Pfx+1)..Len(h.chunk): h.chunk[i]<128
Validate == /\ h.pc="validate"
 /\ (IF Ascii /\ ~BomOK
    THEN h'=[h EXCEPT !.frameBytes=TRUE, !.error="bomChanged", !.pc="errorRoute"]
    ELSE IF Ascii /\ ~AsciiOK
    THEN h'=[h EXCEPT !.frameBytes=TRUE, !.error="asciiChanged", !.pc="errorRoute"]
    ELSE h'=[h EXCEPT !.prefixLeft=IF Ascii THEN h.prefixLeft-Pfx ELSE @, !.pc="decode"])
 /\ UNCHANGED charged
SkipBom == IF BOM /\ h.chunkStart<=3 THEN Min(Len(h.chunk),4-h.chunkStart) ELSE 0
Decode == /\ h.pc="decode"
 /\ (IF ~Ascii /\ (\E i \in 1..Len(h.chunk): h.chunk[i]=255)
    THEN h'=[h EXCEPT !.errorInput=TRUE, !.frameBytes=TRUE, !.error="decodeError", !.pc="cleanDecode"]
    ELSE h'=[h EXCEPT !.decodedRaw=@ \o h.chunk,
                      !.buffer=@ \o SubSeq(h.chunk,SkipBom+1,Len(h.chunk)),
                      !.decodedEOF=Len(h.chunk)=0, !.chunk= <<>>, !.pc="physical"])
 /\ UNCHANGED charged
CleanDecode == /\ h.pc="cleanDecode" /\ h'=[h EXCEPT !.errorInput=FALSE, !.pc="errorRoute"] /\ UNCHANGED charged
PhysicalByte == /\ h.pc="physical" /\ h.buffer#<<>>
 /\ h'=[h EXCEPT !.buffer=Tail(@), !.recordLen=@+1, !.cbuf=TRUE,
        !.pc=IF Head(h.buffer)=10 THEN "checkRecord" ELSE "physical"] /\ UNCHANGED charged
PhysicalEOF == /\ h.pc="physical" /\ h.buffer= <<>> /\ h.decodedEOF
 /\ h'=[h EXCEPT !.pc=IF h.recordLen>0 THEN "checkRecord" ELSE "scopeExit", !.eof=h.recordLen=0]
 /\ UNCHANGED charged
CheckRecord == /\ h.pc="checkRecord"
 /\ (IF h.recordLen>h.limit
    THEN h'=[h EXCEPT !.error=IF h.record=0 THEN "headerGrowth" ELSE "bodyGrowth", !.pc="errorRoute"]
    ELSE IF h.record=0
    THEN h'=[h EXCEPT !.header=TRUE, !.headerBytes=h.recordLen, !.record=1,
                      !.limit=N, !.recordLen=0, !.pc="physical"]
    ELSE h'=[h EXCEPT !.current=h.record, !.rowsDone=@+1, !.ids=Append(@,h.record),
                      !.sizes=Append(@,h.recordLen), !.record=@+1, !.recordLen=0, !.pc="body"])
 /\ UNCHANGED charged
Body == /\ h.pc="body" /\ h'=[h EXCEPT !.previous=h.current, !.current=0, !.pc="ready"] /\ UNCHANGED charged
BodyFault == /\ h.pc="body" /\ Mode="body" /\ h.rowsDone-1 \in FailAt
 /\ h'=[h EXCEPT !.frameRow=h.current, !.error="bodyError", !.pc="errorRoute"] /\ UNCHANGED charged
ErrorRoute == /\ h.pc="errorRoute"
 /\ h'=[h EXCEPT !.pc=IF h.yielded THEN "outerClear" ELSE "innerClear"] /\ UNCHANGED charged
OuterClear == /\ h.pc="outerClear" /\ h'=ClearedFrames("scopeExit") /\ UNCHANGED charged
ScopeExit == /\ h.pc="scopeExit"
 /\ h'=[h EXCEPT !.previous=0, !.current=0, !.pc="detachHeader"] /\ UNCHANGED charged
DetachHeader == /\ h.pc="detachHeader" /\ h'=[h EXCEPT !.header=FALSE, !.pc="restore"] /\ UNCHANGED charged
Restore == /\ h.pc="restore" /\ h'=[h EXCEPT !.override=FALSE, !.pc="innerClear"] /\ UNCHANGED charged
InnerClear == /\ h.pc="innerClear" /\ h'=ClearedFrames("detachC") /\ UNCHANGED charged
DetachC == /\ h.pc="detachC"
 /\ h'=[h EXCEPT !.readerLinked=FALSE, !.cbuf=FALSE, !.recordLen=0, !.chunk= <<>>, !.buffer= <<>>, !.pc="closeText"]
 /\ UNCHANGED charged
CloseText == /\ h.pc="closeText"
 /\ h'=[h EXCEPT !.raw=IF h.text THEN FALSE ELSE @,
        !.transport=IF h.text THEN FALSE ELSE @, !.guardAttached=IF h.text THEN FALSE ELSE @,
        !.text=FALSE, !.pc="closeTransport"] /\ UNCHANGED charged
CloseTransport == /\ h.pc="closeTransport"
 /\ h'=[h EXCEPT !.raw=IF h.transport THEN FALSE ELSE @,
        !.transport=FALSE, !.guardAttached=FALSE, !.pc="refund"] /\ UNCHANGED charged
Refund == /\ h.pc="refund" /\ charged'=charged-h.quota
 /\ h'=[h EXCEPT !.quota=0, !.refunds=@+1, !.refunded=TRUE, !.pc="closeRaw"]
CloseRaw == /\ h.pc="closeRaw"
 /\ h'=[h EXCEPT !.raw=FALSE, !.raised=h.error, !.raisedContext=h.context, !.pc="between"] /\ UNCHANGED charged
Finish == /\ h.pc="between" /\ h.call=Calls /\ h'=[h EXCEPT !.pc="done"] /\ UNCHANGED charged
Helper == Open \/ ScanReserve \/ Scan \/ DropScan \/ ScanRefund \/ Seek \/ Reserve \/ Transport
          \/ Construct \/ Acquire \/ NeedRaw \/ Fetch \/ RawFault \/ Validate \/ Decode \/ CleanDecode
          \/ PhysicalByte \/ PhysicalEOF \/ CheckRecord \/ ErrorRoute \/ OuterClear \/ ScopeExit
          \/ DetachHeader \/ Restore \/ InnerClear \/ DetachC \/ CloseText \/ CloseTransport \/ Refund \/ CloseRaw \/ Finish
Consumer == Start \/ AskNext \/ EarlyReturn \/ Body \/ BodyFault
Next == Helper \/ Consumer \/ (h.pc="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Helper)
TypeOK == /\ h.call \in 0..Calls /\ h.rowsDone \in 0..Rows /\ h.prefixLeft \in 0..3
          /\ h.record \in 0..(Rows+1) /\ h.offset \in 1..(Len(ActualBytes)+1)
          /\ h.previous \in 0..Rows /\ h.current \in 0..Rows /\ h.frameRow \in 0..Rows
          /\ charged \in Nat /\ h.quota \in 0..Q /\ h.scanCredit \in 0..Scratch
Budget == charged=Other+h.scanCredit+h.quota /\ charged<=Capacity
Admission == /\ (h.scanBuf => h.scanCredit=Scratch)
             /\ (LiveContents => h.quota=Q)
             /\ (h.constructed => h.admitted /\ h.profiled /\ h.seeked /\ h.scanCredit=0)
AsciiBeforeDecode == Ascii => \A i \in (IF BOM THEN 4 ELSE 1)..Len(h.decodedRaw): h.decodedRaw[i]<128
BOMBeforeDecode == (Ascii /\ BOM) =>
 /\ (\A i \in 1..Min(3,Len(h.decodedRaw)): h.decodedRaw[i]=BomBytes[i])
 /\ (h.decodedEOF => Len(h.decodedRaw)>=3)
DeliveryBound == /\ h.headerBytes<=H /\ (\A i \in 1..Len(h.sizes): h.sizes[i]<=N)
                 /\ h.ids=[i \in 1..h.rowsDone |-> i]
SourceUntouched == h.writes=0
CleanupBeforeRefund == h.refunded => ~LiveContents /\ ~h.override
RefundOnce == /\ h.scanRefunds<=h.scanLeases /\ h.refunds<=h.leases
              /\ (h.pc="done" => h.scanRefunds=h.scanLeases /\ h.refunds=h.leases)
SameError == h.raised#"none" => h.raised=h.error /\ h.raisedContext=h.context
TerminalOwners == h.pc="done" => ~h.raw /\ ~LiveContents /\ ~h.override
ReturningCaller == /\ []((h.pc="between" /\ h.call<Calls) ~> (h.pc="open"))
                   /\ []((h.pc \in {"ready","body"}) ~> (h.pc \notin {"ready","body"}))
ConditionalProgress == ReturningCaller => <>(h.pc="done")
AsciiPath == h.text /\ Ascii /\ h.quota=Q
GenericPath == h.text /\ ~Ascii /\ ~h.transport /\ h.quota=Q
SplitBOM == Ascii /\ BOM /\ h.prefixLeft \in 1..2 /\ h.pc="decode"
ProfileRefused == h.pc="done" /\ h.error="asciiChanged" /\ Len(ActualBytes)=Len(OriginalBytes)
BOMRefused == h.pc="done" /\ h.error="bomChanged"
HeaderRefused == h.pc="done" /\ h.error="headerGrowth"
BodyRefused == h.pc="done" /\ h.error="bodyGrowth"
ExactEntry == h.text /\ charged=Capacity /\ h.quota=Q
NoneOwned == Grant="none" /\ h.text /\ h.quota=Q
ShortEntry == h.pc="done" /\ h.error \in {"shortScan","shortParser"} /\ ~h.constructed
DeniedEntry == h.pc="done" /\ h.error \in {"denyScan","denyParser"} /\ ~h.constructed
RawError == h.pc="done" /\ h.error="rawError"
ConstructorError == h.pc="innerClear" /\ h.error="constructorError" /\ ~h.text /\ h.frameTransport
ConsumerError == h.pc="errorRoute" /\ h.error="bodyError" /\ h.frameRow>0
DecodeErrorClean == h.pc="done" /\ h.error="decodeError" /\ ~h.errorInput
EOFCharged == h.eof /\ h.pc="scopeExit" /\ h.quota=Q /\ h.cbuf
Early == h.early /\ h.pc="scopeExit" /\ h.quota=Q
AllClean == h.pc="done" /\ h.readerAlias /\ ~LiveContents /\ ~h.raw
ReadAheadBeyondH == h.pc="physical" /\ ~h.header /\ Len(h.decodedRaw)>H /\ h.buffer#<<>>
Repeated == h.pc="done" /\ h.call=3 /\ h.refunds=3
=============================================================================

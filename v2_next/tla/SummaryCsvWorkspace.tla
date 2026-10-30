----------------------- MODULE SummaryCsvWorkspace -----------------------
EXTENDS Naturals, Sequences
CONSTANTS Capacity, Base, Scratch, Workspace, N, Rows, ShortStage, Legacy,
          Mode, FailAt, Growth, StopAfter
(* Whole fact.py2154-line SHA76effd1c read, then complete current diff and
   changed caller/helper reread: SHAab36c05be8437bdefac04cfea5b39a766c877e0f9d1ec7bfadec8516f60eb338.
   backend/FacilityData/spot_observation_fact.py1342-1395: Q arithmetic and
   raw sizing;1398-1442 physical/record iterator;1445-1485 reader context;
   summarize1566-1616: clear per-row and exceptional caller roots before exit.
   Detach includes wrapper.close clearing C reader/lines.handle plus DictReader
   link; Physical exception releases local line in finally. Prior whole queue
   7fea5d98 basis+entire current diff read: queue846-852 now maps only summary
   hash to adaptive grant; both CSV reasons keep exact reservation semantics.
   persistence_payload.py12-28 existing RLock restores csv field limit.
   Synchronous helper; external occupancy Base is fixed. Callback admission
   is atomic exact, or reserved legacy None; ShortStage1/2 yields a charged
   insufficient grant rejected before scan/decode. No new racing mutex/CV.
   Field-limit RLock is abstracted as exclusive override+restore; cooperating
   holders eventually leave, integer/lock bookkeeping cannot fail. Allocations
   within parser lock are covered by Workspace assumption, OOM excluded.
   Scratch scales4099 (4096 window+3 signature); Workspace abstracts Q checked
   separately by Lean. Scan abstracts the finite raw lexical sizing algorithm;
   does not prove dialect/BOM/UTF8 parsing. Empty input is Rows=0,N=0; BOM-only
   can use Rows=0,N>0. Normal abstract records contain N bytes split arbitrarily
   over physical lines. Readline request <=remaining+1 CHARACTERS, then UTF8
   bytes are checked: accepted logical bytes<=N. Growth probe may decode a
   bounded overlong line under Workspace before rejection; no claim every
   decoded/read byte <=N. Concrete UTF8/codec transient bounds belong to Lean
   hypotheses/native checks, not this order model. Growth uses ASCII N+1 witness.
   Mode1 scan,2 physical read,3 CSV parse,4 closed text close,5 closed outer raw
   close,6 consumer interpretation failure; FailAt allows faults at any listed
   row, not only first. StopAfter covers early generator close; normal caller
   consumes all. WF caller and finite returning I/O imply eventual cleanup.
   Root flags mean owned C field buffer and caller row contents; the inert
   DictReader shell/header may survive detachment and are separately accounted.
   No foreign traceback aliases, uncertain close, BaseException/OOM/stuck I/O,
   offline unreserved path, retained header/index/JSON contents, RSS or source
   identity guarantee. File flags model confirmed-close selected exceptions.
*)
ASSUME /\ Base \in 0..Capacity /\ Scratch>0 /\ Workspace>0
       /\ N \in Nat /\ Rows \in Nat /\ (Rows>0 => N>0)
       /\ ShortStage \in 0..2 /\ Legacy \in BOOLEAN /\ (Legacy => ShortStage=0) /\ Mode \in 0..6
       /\ FailAt \subseteq 0..Rows /\ Growth \in BOOLEAN /\ StopAfter \in 0..Rows
VARIABLE h, charged
vars == <<h,charged>>
Input == [i \in 1..Rows |-> i]
Amount(stage,request) == IF ShortStage=stage THEN request-1 ELSE request
Init == /\ h=[pc |-> "openRaw", raw |-> FALSE, text |-> FALSE, parserRoot |-> FALSE,
               rowRoot |-> FALSE, override |-> FALSE, scratch |-> 0, sc |-> 0, csv |-> 0,
               scLeases |-> 0, scRefunds |-> 0, csvLeases |-> 0, csvRefunds |-> 0,
               scanned |-> FALSE, seeked |-> FALSE, decoded |-> FALSE, reads |-> 0,
               count |-> 0, remaining |-> 0, accepted |-> 0, probe |-> 0, prior |-> 0,
               delivered |-> <<>>, error |-> "none", eof |-> FALSE, aborted |-> FALSE,
               success |-> FALSE]
        /\ charged=Base
OpenRaw == /\ h.pc="openRaw" /\ h'=[h EXCEPT !.raw=TRUE, !.pc="reserveScan"] /\ UNCHANGED charged
ReserveScan ==
 /\ h.pc="reserveScan"
 /\ LET a == Amount(1,Scratch) IN
    IF charged+a<=Capacity
    THEN /\ charged'=charged+a
         /\ h'=[h EXCEPT !.sc=a, !.scLeases=1,
                  !.pc=IF Legacy \/ a>=Scratch THEN "scan" ELSE "refundScan",
                  !.error=IF ~Legacy /\ a<Scratch THEN "partialScan" ELSE @]
    ELSE /\ UNCHANGED charged /\ h'=[h EXCEPT !.pc="closeRaw", !.error="denyScan"]
Scan == /\ h.pc="scan"
        /\ h'=[h EXCEPT !.scratch=Scratch, !.reads=@+1, !.pc="dropScratch",
                         !.scanned=(Mode#1), !.error=IF Mode=1 THEN "scan" ELSE @]
        /\ UNCHANGED charged
DropScratch == /\ h.pc="dropScratch" /\ h'=[h EXCEPT !.scratch=0, !.pc="refundScan"] /\ UNCHANGED charged
RefundScan == /\ h.pc="refundScan" /\ charged'=charged-h.sc
              /\ h'=[h EXCEPT !.sc=0, !.scRefunds=@+1, !.pc=IF h.error="none" THEN "seek" ELSE "closeRaw"]
Seek == /\ h.pc="seek" /\ h'=[h EXCEPT !.seeked=TRUE, !.pc="reserveParser"] /\ UNCHANGED charged
ReserveParser ==
 /\ h.pc="reserveParser"
 /\ LET a == Amount(2,Workspace) IN
    IF charged+a<=Capacity
    THEN /\ charged'=charged+a
         /\ h'=[h EXCEPT !.csv=a, !.csvLeases=1,
                  !.pc=IF Legacy \/ a>=Workspace THEN "decode" ELSE "refundParser",
                  !.error=IF ~Legacy /\ a<Workspace THEN "partialParser" ELSE @]
    ELSE /\ UNCHANGED charged /\ h'=[h EXCEPT !.pc="closeRaw", !.error="denyParser"]
Decode == /\ h.pc="decode"
          /\ h'=[h EXCEPT !.text=TRUE, !.parserRoot=TRUE, !.decoded=TRUE, !.override=TRUE, !.pc="begin"]
          /\ UNCHANGED charged
Begin == /\ h.pc="begin"
         /\ h'=IF h.count=Rows THEN [h EXCEPT !.eof=TRUE, !.pc="dropCaller"]
                  ELSE IF h.count=StopAfter THEN [h EXCEPT !.aborted=TRUE, !.pc="dropCaller"]
                  ELSE [h EXCEPT !.remaining=N, !.accepted=0, !.pc="physical"]
         /\ UNCHANGED charged
Physical ==
 /\ h.pc="physical"
 /\ \E n \in (IF Growth THEN {h.remaining+1} ELSE 1..h.remaining):
      h'=[h EXCEPT !.probe=h.remaining+1, !.prior=h.remaining,
                   !.pc=IF n>h.remaining THEN "dropCaller" ELSE IF n=h.remaining THEN "parse" ELSE "physical",
                   !.error=IF n>h.remaining THEN "growth" ELSE @,
                   !.accepted=IF n>h.remaining THEN @ ELSE @+n,
                   !.remaining=IF n>h.remaining THEN @ ELSE @-n]
 /\ UNCHANGED charged
Parse == /\ h.pc="parse"
         /\ h'=[h EXCEPT !.rowRoot=TRUE, !.count=@+1,
                          !.delivered=Append(@,h.count+1), !.pc="consume"]
         /\ UNCHANGED charged
Consume == /\ h.pc="consume" /\ h'=[h EXCEPT !.rowRoot=FALSE, !.pc="begin"] /\ UNCHANGED charged
Fault == /\ ((Mode=2 /\ h.pc="physical" /\ h.count \in FailAt)
              \/ (Mode=3 /\ h.pc="parse" /\ h.count \in FailAt)
              \/ (Mode=6 /\ h.pc="consume" /\ h.count-1 \in FailAt))
         /\ h'=[h EXCEPT !.error="parseOrRead", !.pc="dropCaller"] /\ UNCHANGED charged
DropCaller == /\ h.pc="dropCaller" /\ h'=[h EXCEPT !.rowRoot=FALSE, !.pc="restore"] /\ UNCHANGED charged
Restore == /\ h.pc="restore" /\ h'=[h EXCEPT !.override=FALSE, !.pc="detach"] /\ UNCHANGED charged
Detach == /\ h.pc="detach" /\ h'=[h EXCEPT !.parserRoot=FALSE, !.pc="closeText"] /\ UNCHANGED charged
CloseText == /\ h.pc="closeText"
             /\ h'=[h EXCEPT !.text=FALSE, !.raw=FALSE, !.pc="refundParser",
                              !.error=IF Mode=4 THEN "closeText" ELSE @]
             /\ UNCHANGED charged
RefundParser == /\ h.pc="refundParser" /\ charged'=charged-h.csv
                /\ h'=[h EXCEPT !.csv=0, !.csvRefunds=@+1, !.pc="closeRaw"]
CloseRaw == /\ h.pc="closeRaw"
            /\ h'=[h EXCEPT !.raw=FALSE, !.pc="done", !.error=IF Mode=5 THEN "closeRaw" ELSE @,
                             !.success=(h.error="none" /\ Mode#5 /\ h.eof /\ ~h.aborted)]
            /\ UNCHANGED charged
Step == OpenRaw \/ ReserveScan \/ Scan \/ DropScratch \/ RefundScan \/ Seek \/ ReserveParser
        \/ Decode \/ Begin \/ Physical \/ Parse \/ Consume \/ Fault \/ DropCaller \/ Restore
        \/ Detach \/ CloseText \/ RefundParser \/ CloseRaw
Next == Step \/ (h.pc="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
TypeOK == /\ charged \in Nat /\ h.count \in 0..Rows /\ h.reads \in 0..1
          /\ h.remaining \in 0..N /\ h.sc \in 0..Scratch /\ h.csv \in 0..Workspace
Budget == charged=Base+h.sc+h.csv /\ charged<=Capacity
ScratchCovered == h.scratch<=h.sc /\ (h.reads>0 => h.scanned \/ h.error="scan" \/ h.scLeases=1)
DecodeCovered == (h.text \/ h.parserRoot \/ h.rowRoot \/ h.override) => h.csv>=Workspace
ScanBeforeDecode == h.decoded => h.scanned /\ h.seeked /\ h.sc=0
DeniedNoDecode == h.error \in {"denyScan","partialScan","denyParser","partialParser"} => ~h.decoded
RecordBound == h.accepted<=N /\ h.probe<=h.prior+1
Ordered == h.delivered=SubSeq(Input,1,h.count)
RowReuse == h.pc \in {"begin","physical","parse"} => ~h.rowRoot
NoFalseSuccess == h.success => h.error="none" /\ h.eof /\ h.count=Rows /\ ~h.aborted
CleanupOrder == h.pc="refundParser" => ~h.text /\ ~h.parserRoot /\ ~h.rowRoot /\ ~h.override
                                          /\ (h.decoded => ~h.raw)
CleanDone == h.pc="done" => ~h.raw /\ ~h.text /\ ~h.parserRoot /\ ~h.rowRoot /\ ~h.override
                                      /\ h.sc=0 /\ h.csv=0 /\ h.scratch=0
RefundOnce == /\ h.scRefunds<=h.scLeases /\ h.csvRefunds<=h.csvLeases
              /\ (h.pc="done" => h.scRefunds=h.scLeases /\ h.csvRefunds=h.csvLeases)
Progress == <>(h.pc="done")
Success == h.pc="done" /\ h.success
ScanDenied == h.pc="done" /\ h.error="denyScan"
ParserDenied == h.pc="done" /\ h.error="denyParser"
PartialRejected == h.pc="done" /\ h.error \in {"partialScan","partialParser"}
GrowthRejected == h.pc="done" /\ h.error="growth"
Failed == h.pc="done" /\ h.error \in {"scan","parseOrRead","closeText","closeRaw"}
EarlyClose == h.pc="done" /\ h.aborted
Multiline == h.pc="physical" /\ h.accepted>0
LateFault == Failed /\ h.count>0
===========================================================================

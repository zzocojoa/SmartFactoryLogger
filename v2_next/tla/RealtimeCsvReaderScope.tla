--------------------- MODULE RealtimeCsvReaderScope ---------------------
EXTENDS Naturals, Sequences, FiniteSets
CONSTANTS Calls, Rows, Other, Capacity, Scratch, Q, Mode, FailAt, StopAfter, Caller
(* Frozen complete final sources reread: repository.py5550 lines SHAc6f6acc942f08d5701d7caf4b69cb078c421ed5b0b7991fde62c745061d264eb;
   spot_observation_fact.py2268 lines SHAcabead81e41ea23cc675f13ae37e044142b1f411773480c1edc97e966ce43a9b.
   repository989-1006 atomic CSV admission/refund,1707-1721 outer wrapper,
   1768-1788 join consumer,1820-1832 fallback final-row interpretation/clear;
   fact1511-1552 bounded inner helper; queue526-565 returned summary has no
   realtime body rows. persistence_payload16-28 existing field-limit RLock.
   One synchronous caller, sequential Calls0..3, Rows0..3, fixed CSV Other
   (including already-owned metadata). Scratch scales4099; Q scales the
   selected _summary_csv_workspace envelope. Unchanged arithmetic proof is
   an EXTERNAL HYPOTHESIS: Q covers header, C field buffer, text/read contents
   and active/child row contents. No CPython sizing, RSS, SQLite/index or full
   owner-pipeline proof. SPOT16MiB is a separate root and supplies NO credit.
   Adapter callback yields None, meaning FULL OWNED grant, never zero credit.
   Reader aliases are retained inert object shells. headerAliases refer to
   that object's fieldnames, cBuffers to the C reader. activeRow and childRow
   can name the SAME row; ContentRows uses set union, avoiding double-charge.
   Header alias is not a second header allocation. No external copied/retained
   body/header aliases. Completed consumer frames clear; current refresh frame
   keeps only reader shell; fallback clears final_row before helper exit.
   Raw/TextIO/stdlib cleanup returns and releases actual resources. No OOM,
   BaseException, foreign custom codec, OS-close uncertainty or stuck I/O.
   Ordinary scan/read/decode/body/interpret exceptions retain identity/context.
   Field-limit override/restore abstracts TWO same-thread nested RLock overlays
   as ONE protected interval: fact1538 sets max(1,record_bytes), repository1711
   adds CSV_PENDING_PAYLOAD_BYTE_LIMIT through the consumer. Acquire/Restore
   mean both same-thread entry/restores, in stack order before detach/refund.
   Nested strict fact readers may apply their own bound. Numeric field-size
   policy and small-outer/big-offline compatibility are NATIVE INTEGRATION
   coverage, not a numeric model theorem. _SummaryPhysicalLines1460-1486 still
   enforces realtime logical-record UTF8 bytes despite the wider C-field limit.
   Cooperating holder returns; no new competing acquisition or CV/wakeup.
   Allocation under override: header/C field/text read/row, consumer work.
   Those allocations and standard restore cannot fail outside modelled ordinary
   exceptions. Actual product lock and exception machinery remain native-test
   obligations. Weak fairness applies ONLY helper steps, never consumer choices.
   ConditionalCleanup is CONDITIONAL on a consumer eventually leaving its scope;
   a caller that parks forever while owning the scope may keep its charge.
   Mode0 normal,1 scan error,2 read error,3 decode error,4 child-body error,
   5 fallback conversion error; FailAt covers row boundaries. StopAfter permits
   consumer return before first next, during iteration and after EOF. Caller
   join returns canonical data/counts; fallback retains last row until finally.
   No delivery-order concurrency is present; Ordered checks each scan's prefix.
   Active budget: initial10min consumed by whole-source reads; root explicitly
   renewed10min for modelling/checks. Every WSL command <=90s, heap512MiB.
*)
ASSUME /\ Calls \in 0..3 /\ Rows \in 0..3 /\ Other \in 0..Capacity
       /\ Scratch > 0 /\ Q > Scratch /\ Mode \in 0..5
       /\ FailAt \subseteq 0..Rows /\ StopAfter \in 0..Rows
       /\ Caller \in {"join", "fallback"}
VARIABLES h, charged
vars == <<h, charged>>
Input == [i \in 1..Rows |-> i]
Init == /\ charged = Other
        /\ h = [pc |-> "between", call |-> 0, raw |-> FALSE,
                 scanCredit |-> 0, parserCredit |-> 0, scanBody |-> FALSE,
                 text |-> FALSE, readers |-> {}, headerAliases |-> {}, cBuffers |-> {},
                 activeRow |-> 0, childRow |-> 0, override |-> FALSE,
                 scanned |-> FALSE, granted |-> FALSE, allocated |-> FALSE,
                 reads |-> 0, delivered |-> <<>>, eof |-> FALSE, early |-> FALSE,
                 error |-> "none", raised |-> "none", context |-> "foreign",
                 raisedContext |-> "foreign", scanLeases |-> 0, scanRefunds |-> 0,
                 parserLeases |-> 0, parserRefunds |-> 0, refunded |-> FALSE]
Start == /\ h.pc = "between" /\ h.call < Calls
         /\ h' = [h EXCEPT !.call = @+1, !.pc = "openRaw", !.scanned = FALSE,
                  !.granted = FALSE, !.allocated = FALSE, !.refunded = FALSE,
                  !.reads = 0, !.delivered = <<>>, !.eof = FALSE, !.early = FALSE,
                  !.error = "none", !.raised = "none"]
         /\ UNCHANGED charged
OpenRaw == /\ h.pc = "openRaw" /\ h' = [h EXCEPT !.raw = TRUE, !.pc = "reserveScan"]
           /\ UNCHANGED charged
ReserveScan == /\ h.pc = "reserveScan"
 /\ IF charged + Scratch <= Capacity
    THEN /\ charged' = charged + Scratch
         /\ h' = [h EXCEPT !.scanCredit = Scratch, !.scanLeases = @+1, !.pc = "scan"]
    ELSE /\ UNCHANGED charged
         /\ h' = [h EXCEPT !.error = "denyScan", !.pc = "closeRaw"]
Scan == /\ h.pc = "scan"
        /\ h' = [h EXCEPT !.scanBody = TRUE, !.pc = "dropScan",
                 !.scanned = Mode # 1, !.error = IF Mode = 1 THEN "scanError" ELSE @]
        /\ UNCHANGED charged
DropScan == /\ h.pc = "dropScan" /\ h' = [h EXCEPT !.scanBody = FALSE, !.pc = "refundScan"]
            /\ UNCHANGED charged
RefundScan == /\ h.pc = "refundScan" /\ charged' = charged - h.scanCredit
 /\ h' = [h EXCEPT !.scanCredit = 0, !.scanRefunds = @+1,
          !.pc = IF h.error = "none" THEN "reserveParser" ELSE "closeRaw"]
ReserveParser == /\ h.pc = "reserveParser"
 /\ IF charged + Q <= Capacity
    THEN /\ charged' = charged + Q
         /\ h' = [h EXCEPT !.parserCredit = Q, !.parserLeases = @+1,
                  !.granted = TRUE, !.pc = "construct"]
    ELSE /\ UNCHANGED charged
         /\ h' = [h EXCEPT !.error = "denyParser", !.pc = "closeRaw"]
Construct == /\ h.pc = "construct"
 /\ h' = [h EXCEPT !.text = TRUE, !.readers = @ \cup {h.call}, !.allocated = TRUE, !.pc = "acquire"]
 /\ UNCHANGED charged
Acquire == /\ h.pc = "acquire" /\ h' = [h EXCEPT !.override = TRUE, !.pc = "consume"]
           /\ UNCHANGED charged
NextRow == /\ h.pc = "consume" /\ h.reads < Rows /\ h.reads < StopAfter
 /\ h' = [h EXCEPT !.headerAliases = @ \cup {h.call}, !.cBuffers = @ \cup {h.call},
          !.reads = @+1, !.activeRow = h.reads+1,
          !.delivered = Append(@, h.reads+1), !.pc = "body"]
 /\ UNCHANGED charged
Body == /\ h.pc = "body"
 /\ h' = [h EXCEPT !.pc = "consume"]
 /\ UNCHANGED charged
End == /\ h.pc = "consume" /\ h.reads = Rows
 /\ h' = [h EXCEPT !.headerAliases = @ \cup {h.call}, !.cBuffers = @ \cup {h.call},
          !.eof = TRUE, !.pc = IF Caller = "fallback" THEN "interpret" ELSE "scopeExit"]
 /\ UNCHANGED charged
EarlyReturn == /\ h.pc = "consume" /\ h.reads = StopAfter /\ h.reads < Rows
 /\ h' = [h EXCEPT !.early = TRUE, !.pc = "scopeExit"] /\ UNCHANGED charged
Interpret == /\ h.pc = "interpret" /\ h' = [h EXCEPT !.pc = "scopeExit"] /\ UNCHANGED charged
Fault == /\ ((h.pc = "consume" /\ h.reads \in FailAt /\ Mode \in {2,3})
              \/ (h.pc = "body" /\ h.reads-1 \in FailAt /\ Mode = 4)
              \/ (h.pc = "interpret" /\ Mode = 5 /\ h.reads > 0))
 /\ h' = [h EXCEPT !.error = CASE Mode = 2 -> "readError" [] Mode = 3 -> "decodeError"
                                  [] Mode = 4 -> "bodyError" [] OTHER -> "convertError",
          !.childRow = IF Caller = "join" THEN h.activeRow ELSE 0, !.pc = "scopeExit"]
 /\ UNCHANGED charged
ScopeExit == /\ h.pc = "scopeExit"
 /\ h' = [h EXCEPT !.activeRow = 0, !.pc = "clearFrames"] /\ UNCHANGED charged
ClearFrames == /\ h.pc = "clearFrames"
 /\ h' = [h EXCEPT !.childRow = 0, !.pc = "detachHeader"] /\ UNCHANGED charged
DetachHeader == /\ h.pc = "detachHeader"
 /\ h' = [h EXCEPT !.headerAliases = @ \ {h.call}, !.pc = "restore"] /\ UNCHANGED charged
Restore == /\ h.pc = "restore"
 /\ h' = [h EXCEPT !.override = FALSE, !.pc = "detachC"] /\ UNCHANGED charged
DetachC == /\ h.pc = "detachC"
 /\ h' = [h EXCEPT !.cBuffers = @ \ {h.call}, !.pc = "closeText"] /\ UNCHANGED charged
CloseText == /\ h.pc = "closeText"
 /\ h' = [h EXCEPT !.text = FALSE, !.raw = FALSE, !.pc = "refundParser"] /\ UNCHANGED charged
RefundParser == /\ h.pc = "refundParser" /\ charged' = charged - h.parserCredit
 /\ h' = [h EXCEPT !.parserCredit = 0, !.parserRefunds = @+1,
          !.refunded = TRUE, !.pc = "closeRaw"]
CloseRaw == /\ h.pc = "closeRaw"
 /\ h' = [h EXCEPT !.raw = FALSE, !.raised = h.error,
          !.raisedContext = h.context, !.pc = "between"] /\ UNCHANGED charged
Finish == /\ h.pc = "between" /\ h.call = Calls
          /\ h' = [h EXCEPT !.pc = "done"] /\ UNCHANGED charged
Helper == OpenRaw \/ ReserveScan \/ Scan \/ DropScan \/ RefundScan \/ ReserveParser
          \/ Construct \/ Acquire \/ ScopeExit \/ ClearFrames \/ DetachHeader
          \/ Restore \/ DetachC \/ CloseText \/ RefundParser \/ CloseRaw \/ Finish
Consumer == Start \/ NextRow \/ Body \/ End \/ EarlyReturn \/ Interpret \/ Fault
Next == Helper \/ Consumer \/ (h.pc = "done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Helper)
ContentRows == {h.activeRow, h.childRow} \ {0}
ParserContents == h.text \/ h.headerAliases # {} \/ h.cBuffers # {} \/ ContentRows # {}
TypeOK == /\ h.call \in 0..Calls /\ h.reads \in 0..Rows
          /\ charged \in Nat /\ h.scanCredit \in {0,Scratch} /\ h.parserCredit \in {0,Q}
          /\ h.activeRow \in 0..Rows /\ h.childRow \in 0..Rows
          /\ h.readers \subseteq 1..Calls /\ h.headerAliases \subseteq h.readers
          /\ h.cBuffers \subseteq h.readers
Budget == charged = Other + h.scanCredit + h.parserCredit /\ charged <= Capacity
AdmittedBeforeAllocation == /\ (h.scanBody => h.scanCredit = Scratch)
                            /\ (h.allocated => h.granted /\ h.scanned)
NoUnchargedContents == ParserContents => h.parserCredit = Q
SameError == h.raised # "none" => h.raised = h.error /\ h.raisedContext = h.context
Ordered == h.delivered = SubSeq(Input,1,h.reads)
CleanupOrder == h.refunded => ~ParserContents /\ ~h.override /\ ~h.raw
DetachedRetainedReader == h.pc \in {"between","done"} => h.headerAliases = {} /\ h.cBuffers = {}
RefundOnce == /\ h.scanRefunds <= h.scanLeases /\ h.parserRefunds <= h.parserLeases
              /\ (h.pc = "done" => h.scanRefunds = h.scanLeases /\ h.parserRefunds = h.parserLeases)
ReturningCaller == /\ []((h.pc = "between" /\ h.call < Calls) ~> (h.pc = "openRaw"))
                   /\ []((h.pc \in {"consume","body","interpret"}) ~> (h.pc = "scopeExit"))
ConditionalCleanup == ReturningCaller => <>(h.pc = "done")
EOFCharged == h.eof /\ h.pc = "scopeExit" /\ h.parserCredit = Q /\ h.call \in h.cBuffers
EmptyRead == EOFCharged /\ h.reads = 0
Early == h.early /\ h.pc = "scopeExit"
ChildFrame == h.childRow > 0 /\ h.pc = "scopeExit"
FallbackRow == h.pc = "interpret" /\ h.activeRow > 0 /\ h.parserCredit = Q
ScanDenied == h.pc = "done" /\ h.error = "denyScan"
ParserDenied == h.pc = "done" /\ h.error = "denyParser"
FaultClean == h.pc = "done" /\ h.error \in {"readError","decodeError","bodyError","convertError","scanError"}
RetainedClean == h.pc = "done" /\ h.readers # {} /\ h.headerAliases = {} /\ h.cBuffers = {}
Repeated == h.pc = "done" /\ h.call = 3 /\ h.parserRefunds = 3
=============================================================================

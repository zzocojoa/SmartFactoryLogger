-------------------- MODULE ImageIntervalReceiptDeadline --------------------
EXTENDS Naturals, TLC

(* One existing staged interval exclusion, one later acquisition, two sinks,
   and the head trace segment. Source: image_production_trace.py
   _interval_exclusions_need_force/_turn/_drain_staged_dispositions;
   temperature_production.py begin/resolve; image_output_evidence.py
   accept/publish/acknowledge; persistence_trace.py flush.
   The trace starts after producer-start commitment. Capacity and immediate
   commit requests are represented by urgent. Fault includes one retry or
   manual recovery. The head deadline never changes when another ticket or
   receipt arrives. A receipt arriving after Start has its own later frame;
   this model only checks the head, not its subsequent publication. Existing
   component tests check actual sequence numbers, bytes, and resource bounds.
   Real clock precision, OS scheduling, and exact file durability are outside
   this bounded interleaving model. *)
CONSTANT Fault
ASSUME Fault \in {"none", "retry", "manual"}
VARIABLE s
Sinks == {"fact", "jpeg"}
States == {"none", "pending", "written", "bad"}
BadOutput == \E sink \in Sinks: s.outputs[sink] = "bad"
RequiredForce == s.frozen \/ s.urgent \/ s.ticket = "rejected"
                 \/ s.receipt = "published" \/ BadOutput \/ s.failedOnce
Force == RequiredForce

Init == s = [phase |-> "staged", due |-> FALSE, ticket |-> "unresolved",
             outputs |-> [sink \in Sinks |-> "none"], receipt |-> "none",
             receiptIncluded |-> FALSE, receiptAck |-> FALSE, durable |-> FALSE,
             frozen |-> FALSE, urgent |-> FALSE, failedOnce |-> FALSE,
             retryPending |-> FALSE, manual |-> FALSE, clean |-> FALSE,
             earlyWithoutCause |-> FALSE]
TypeOK == /\ s.phase \in {"staged","writing","written","confirmed","acknowledged"}
          /\ s.ticket \in {"unresolved","excluded","rejected","accepted"}
          /\ s.outputs \in [Sinks -> States]
          /\ s.receipt \in {"none","published"}
          /\ \A flag \in {"due","receiptIncluded","receiptAck","durable","frozen","urgent",
                          "failedOnce","retryPending","manual","clean","earlyWithoutCause"}:
               s[flag] \in BOOLEAN

Tick == /\ ~s.due /\ s'=[s EXCEPT !.due=TRUE]
SettleExcluded == /\ s.ticket="unresolved" /\ s'=[s EXCEPT !.ticket="excluded"]
SettleRejected == /\ s.ticket="unresolved" /\ s'=[s EXCEPT !.ticket="rejected"]
Accept == /\ s.ticket="unresolved"
          /\ s'=[s EXCEPT !.ticket="accepted", !.outputs=[sink \in Sinks |-> "pending"]]
Prepare(sink) == /\ s.ticket="accepted" /\ s.receipt="none" /\ s.outputs[sink]="pending"
                 /\ s'=[s EXCEPT !.outputs[sink]="written"]
OutputFailure(sink) == /\ s.ticket="accepted" /\ s.receipt="none" /\ s.outputs[sink] \in {"pending","written"}
                      /\ s'=[s EXCEPT !.outputs[sink]="bad"]
PublishReceipt == /\ s.ticket="accepted" /\ s.receipt="none"
                 /\ s'=[s EXCEPT !.receipt="published"]
Freeze == /\ ~s.frozen /\ s'=[s EXCEPT !.frozen=TRUE]
RequestCommit == /\ ~s.urgent /\ s'=[s EXCEPT !.urgent=TRUE]

Start == /\ s.phase="staged" /\ ~s.retryPending /\ ~s.manual /\ (s.due \/ Force)
         /\ s'=[s EXCEPT !.phase="writing", !.receiptIncluded=(s.receipt="published"),
                         !.earlyWithoutCause=(~s.due /\ ~RequiredForce)]
Write == /\ s.phase="writing" /\ s'=[s EXCEPT !.phase="written"]
Confirm == /\ s.phase="written" /\ s'=[s EXCEPT !.phase="confirmed", !.durable=TRUE]
Ack == /\ s.phase="confirmed" /\ s.durable
       /\ s'=[s EXCEPT !.phase="acknowledged", !.receiptAck=s.receiptIncluded]
RetryFailure == /\ Fault="retry" /\ s.phase \in {"writing","written"} /\ ~s.failedOnce
                /\ s'=[s EXCEPT !.phase="staged", !.failedOnce=TRUE, !.retryPending=TRUE,
                                !.receiptIncluded=FALSE]
RetryReady == /\ s.retryPending /\ s'=[s EXCEPT !.retryPending=FALSE]
ManualFailure == /\ Fault="manual" /\ s.phase \in {"writing","written"} /\ ~s.manual
                 /\ s'=[s EXCEPT !.phase="staged", !.failedOnce=TRUE, !.manual=TRUE,
                                 !.receiptIncluded=FALSE]
CleanClose == /\ s.frozen /\ s.phase="acknowledged" /\ s.ticket#"unresolved"
              /\ (s.ticket#"accepted" \/ (s.receiptAck /\ \A sink \in Sinks: s.outputs[sink]="written"))
              /\ ~s.failedOnce /\ ~s.clean /\ s'=[s EXCEPT !.clean=TRUE]
(* Completed head or fenced manual recovery can wait for work outside this
   one-head model. No unfinished healthy head can use this idle transition. *)
Quiescent == /\ (s.phase="acknowledged" \/ s.manual) /\ UNCHANGED s
Next == Tick \/ SettleExcluded \/ SettleRejected \/ Accept \/ (\E sink \in Sinks: Prepare(sink) \/ OutputFailure(sink))
        \/ PublishReceipt \/ Freeze \/ RequestCommit \/ Start \/ Write \/ Confirm \/ Ack
        \/ RetryFailure \/ RetryReady \/ ManualFailure \/ CleanClose \/ Quiescent
Spec == Init /\ [][Next]_s /\ WF_s(Tick) /\ WF_s(Start) /\ WF_s(Write) /\ WF_s(Confirm) /\ WF_s(Ack) /\ WF_s(RetryReady)

NoUnnecessaryEarlyCommit == ~s.earlyWithoutCause
AckAfterDurability == s.phase="acknowledged" => s.durable
ReceiptForExactFrame == s.receiptAck => s.durable /\ s.receiptIncluded /\ s.receipt="published"
CleanTruth == s.clean => s.phase="acknowledged" /\ s.durable /\ s.ticket#"unresolved" /\ ~s.failedOnce
                       /\ (s.ticket#"accepted" \/ (s.receiptAck /\ \A sink \in Sinks: s.outputs[sink]="written"))
DueProgress == (s.due /\ ~s.manual) ~> (s.phase="acknowledged" \/ s.manual)
NoHeadDeadlineReset == [][s.due => s'.due]_s

DueWhileUnresolved == s.phase="acknowledged" /\ s.due /\ s.ticket="unresolved"
ReceiptMerged == s.receiptAck /\ s.ticket="accepted" /\ ~s.due
FailedThenAcked == s.failedOnce /\ s.phase="acknowledged"
ManualPreserved == s.manual /\ s.phase="staged" /\ ~s.durable
=============================================================================

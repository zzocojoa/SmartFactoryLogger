--------------------- MODULE UnicodeCsvReaderScope ---------------------
EXTENDS Naturals, Sequences, FiniteSets
CONSTANTS Calls, Rows, L, HC, W, Layout, Order, CRLF, BOM, Split, Window, Multiline, Change, Mode, FailAt,
          StopAfter, Grant, Other, Capacity, RawScratch, UtfScratch, BaseCap, Q
(* One synchronous retained non-ASCII reader; only NEW Unicode protocol.
   Whole prototype fact2487 SHA28cb1e2180db404fd1fb65a48d06821fb83bb4410063e86f645498934ef992b8
   read; truncated outputs retried. Reconstructed prototype patch against HEAD
   reproduces that CRLF hash. COMPLETE prototype-to-final diff read, plus full
   final changed bodies1378-1811. Final2528 SHA4392beea661ef104f423f0d1cc2a02a3e391394feb4a72a84ff1dbf9f2604bf7;
   identical outside fully read diff, no omitted changes. Whole repository5551
   SHA234fb44898a8ef81cc09dd9dc1502a08bbd3f5df6f677d983a22e35854122572
   was read for preceding target, identical hash; current1-1900 reread.
   fact1378-1385 Q;1436-1488 raw profile;1527-1592 scalar record lexer;
   1595-1615 Unicode preflight;1618-1653 guard codec/storage/G/close;
   1656-1659 sizing;1662-1704 dual limits;1707-1732 first-header/reset;
   1736-1811 quota/construction/errors/cleanup. repository989-1006
   shared CSV quota,1707-1722 outer field/header/frame scope,1769+ and1821+.
   Native profile/parser/UTF8 lexical correctness are explicit ORACLES. Tokens
   denote decoded characters with Unicode width, UTF8 size, physical-line and
   logical-record ends. Codec events expose required/remaining prefix and
   completed tokens, including split BOM/codepoint and late completion. This
   models calling code/library boundary, NOT the UTF8 standard. The guard and
   actual TextIO codec own separate prefixes; guard checks completed width
   before handoff, then the SAME scalar record lexer bounds EVERY decoded
   logical prefix by first MH/later M before actual raw handoff. Record endings
   and CRLF/quoted-multiline grouping are native lexer oracle outputs. Guard
   state resets per logical record, not per chunk or physical line. Independent
   actual decoder ghost lexer proves accepted prefixes fit storage bounds.
   Fixed guard output may be width4 even if profile W=1. Mixed ASCII/Latin1
   longest row plus tiny width4 row yields M=max(row storage), global W is ONLY
   a guard and never multiplied by unrelated L in Q. G independently bounds
   2*prefix storage+6*prefix capacity BEFORE actual decode. BaseCap2/4 and
   selected4->8 boundary represent real4096->8192 (native/Lean witness);
   scalar increment/double/reset is explicit, not an assumed P invariant.
   Cached C capacity survives row boundaries until detach, bounded by P(L).
   Q=M+max(2M+4P(L),G)+MH+fixed is EXTERNAL Lean/content obligation.
   Token/event histories and maxAccepted are GHOSTS, not retained copies.
   Actual TextIO readahead is allowed beyond HC. readline is capped by
   min(rawRemaining+1,charRemaining+1); only line accepted by C is bounded.
   Multiline physical pieces share one logical allowance; first header HC/H,
   subsequent L/N. Window1/2/4 represents fixed raw codec windows (production8192 bytes);
   sizing window2 represents production8192 CHARACTERS.
   Raw scratch4099 and Unicode scratch65536 use scaled credits below; Q is
   an external content bound proved separately by Lean, not arithmetic/RSS or
   CPython allocation proof. Other is existing CSV64MiB occupancy including
   metadata; SPOT16MiB is unavailable. None callback means full OWNED credit;
   invalid preflight None is distinct (profile=FALSE, generic fallback).
   Main raw/guard/prefix/buffer/TextIO/C/header/current/previous/error roots
   remain charged through EOF. Aliases share contents once, never copies.
   Constructor failure can precede outer yield: inner clear drops completed
   frames, explicitly closes transport/guard. Standard returning/idempotent
   IO/close and completed-frame clearing assumed. Exception identity/context
   preserved; generic UnicodeDecodeError input cleansing occurs before unwind.
   Same-thread RLock nesting is represented by depth0/1/2 and restored in order;
   no racing acquisition, condition variable, slot queue, worker pool, or new
   lock. Fatal/OOM/BaseException, uncertain close, foreign codec, arbitrary
   external copies, SQL/index/retry/generation/full owner pipeline excluded.
   Weak fairness only helper; progress conditional on returning caller.
   Initial30min active budget;14min used before native mixed-row RED, then
   explicit20min renewal (50min total across revisions), wait excluded; explicit serial WSL grant,90s/check,
   Java512MiB. Deliberate mutants model-only; native RED/GREEN is separate.
*)
ASSUME /\ Calls \in 0..3 /\ Rows \in {0,1,2,3} /\ W \in {1,2,4}
       /\ Layout \in {"uniform","mixedAscii","mixedLatin","slack","growth"} /\ Order \in {"largeFirst","smallFirst"}
       /\ CRLF \in BOOLEAN /\ (CRLF => HC>=4 /\ Change="none")
       /\ BaseCap \in {2,4} /\ (Layout#"uniform" => W=4 /\ Rows>=2)
       /\ Multiline \in BOOLEAN /\ Window \in {1,2,4} /\ HC>=3 /\ L>=HC /\ L<=6 /\ Split \in BOOLEAN /\ BOM \in BOOLEAN
       /\ StopAfter \in 0..Rows /\ FailAt \subseteq 0..Rows
       /\ Other \in 0..Capacity /\ Q>UtfScratch /\ UtfScratch>RawScratch /\ RawScratch>0
       /\ Change \in {"none","wideHeader","wideBody","wide4Header","wide4Body","lateWide","density","headerGrow","rawGrow","weightedHeader","weightedBody","lateWeighted","growthOnly"}
       /\ (Change \in {"wideHeader","wideBody","wide4Header","wide4Body","lateWide"} => W<4)
       /\ (Change \in {"wideBody","wide4Body","lateWide","density","rawGrow"} => Rows>0)
       /\ (Change="rawGrow" => W=1 /\ Layout="uniform")
       /\ (Change="density" => Layout="slack")
       /\ (Change="growthOnly" => Layout="growth" /\ L=6 /\ ~Multiline /\ ~CRLF)
       /\ (Change="headerGrow" => W=2 /\ Layout="uniform")
       /\ (Change \in {"weightedHeader","weightedBody","lateWeighted"} => Layout="mixedLatin")
       /\ (Change="headerGrow" => HC<L)
       /\ Mode \in {"normal","raw","constructor","body","invalidProfile","scanError"}
       /\ Grant \in {"full","none","shortRaw","denyRaw","shortUtf","denyUtf","shortMain","denyMain"}
VARIABLES h, charged
vars == <<h,charged>>
Min(a,b) == IF a<b THEN a ELSE b
Max(a,b) == IF a>b THEN a ELSE b
B(w) == IF w=1 THEN 2 ELSE IF w=2 THEN 3 ELSE 4
T(w,b,p,r) == [w |-> w,b |-> b,p |-> p,r |-> r]
NL == T(1,1,TRUE,TRUE)
End == IF CRLF THEN <<T(1,1,FALSE,FALSE),NL>> ELSE <<NL>>
P == IF Layout="uniform" THEN W ELSE 1
PB == IF Layout \in {"mixedAscii","growth"} THEN 1 ELSE B(P)
Fill(n,w,b) == [i \in 1..n |-> T(w,b,FALSE,FALSE)]
Small == Fill(IF Layout="slack" THEN L-Len(End) ELSE IF Layout="growth" THEN 3 ELSE 1,4,4) \o End
CapFor(n) == IF n<=BaseCap THEN BaseCap ELSE IF n<=2*BaseCap THEN 2*BaseCap ELSE 4*BaseCap
M == IF Layout="uniform" THEN L*W ELSE Max(L,4*Len(Small))
MH == HC*P
G == IF Layout="uniform" THEN 2*L*W+6*CapFor(L) ELSE Max(2*L+6*CapFor(L),8*Len(Small)+6*CapFor(Len(Small)))
Base(n) == Fill(n-Len(End),P,PB) \o End
WideW == IF Change \in {"wide4Header","wide4Body","weightedHeader","weightedBody","lateWeighted"} THEN 4 ELSE IF P=1 THEN 2 ELSE 4
WidePair == <<T(WideW,B(WideW),FALSE,FALSE)>> \o (IF 2*PB>B(WideW) THEN <<T(1,2*PB-B(WideW),FALSE,FALSE)>> ELSE <<>>)
Changed(n,rec) ==
 IF (rec=0 /\ Change \in {"wideHeader","wide4Header","weightedHeader"}) \/ (rec=1 /\ Change \in {"wideBody","wide4Body","weightedBody"})
 THEN WidePair \o Fill(n-Len(End)-2,P,PB) \o End
 ELSE IF rec=1 /\ Change \in {"lateWide","lateWeighted"}
 THEN Fill(n-Len(End)-2,P,PB) \o WidePair \o End
 ELSE IF rec=0 /\ Change="headerGrow"
 THEN Fill(n,1,2) \o <<NL>>
 ELSE IF rec=1 /\ Change="density"
 THEN <<T(1,1,FALSE,FALSE),T(1,1,FALSE,FALSE)>> \o Fill(n-2,P,PB) \o <<NL>>
 ELSE IF rec=1 /\ Change="growthOnly" THEN Fill(n-2,2,3) \o <<NL>>
 ELSE IF rec=1 /\ Change="rawGrow" THEN Base(n)
 ELSE Base(n)
(* In rawGrow the native preflight had one ASCII among Latin1; actual
   replaces that ASCII by Latin1 with identical character count/width. *)
H == (HC-Len(End))*PB+Len(End)+(IF BOM THEN 3 ELSE 0)
N == Max(H,IF Change="rawGrow" THEN 2*L-2 ELSE Max((L-Len(End))*PB+Len(End)-(IF Multiline THEN PB-1 ELSE 0),IF Layout="uniform" THEN 0 ELSE 4*(Len(Small)-Len(End))+Len(End)))
Multi(s,rec) == IF Multiline /\ rec>0 /\ Len(s)>=4
 THEN [i \in 1..Len(s) |-> IF i=(IF Change="density" /\ rec=1 THEN 3 ELSE 2) THEN T(1,1,TRUE,FALSE) ELSE s[i]] ELSE s
RECURSIVE Tokens(_)
Tokens(k) == IF k=0 THEN Multi(Changed(HC,0),0)
             ELSE Tokens(k-1) \o (IF Layout#"uniform" /\ k=(IF Order="largeFirst" THEN 2 ELSE 1) THEN Small ELSE Multi(Changed(L,k),k))
Input == Tokens(Rows)
E(need,after,out) == [need |-> need,after |-> after,out |-> out]
BomEvents == IF BOM THEN <<E(0,1,<<>>),E(1,2,<<>>),E(2,0,<<>>)>> ELSE <<>>
RECURSIVE Events(_)
Events(k) == IF k=0 THEN BomEvents ELSE Events(k-1) \o
 (IF Split /\ Input[k].b>1
  THEN <<E(0,3,<<>>),E(3,0,<<Input[k]>>)>> ELSE <<E(0,0,<<Input[k]>>)>>)
RECURSIVE Windows(_)
Windows(k) == IF k>=Len(Input) THEN <<>> ELSE <<E(0,0,SubSeq(Input,k+1,Min(k+Window,Len(Input))))>> \o Windows(k+Window)
Stream == (IF Split THEN Events(Len(Input)) ELSE BomEvents \o Windows(0)) \o <<E(0,0,<<>>)>>
Limit(rec) == IF rec=0 THEN MH ELSE M
ObservedCap(rec) == IF rec=0 THEN MH ELSE M
EmptyLexer == [rec |-> 0,c |-> 0,w |-> 1,cap |-> BaseCap,bad |-> FALSE,gbad |-> FALSE]
Add(st,t) == LET c==st.c+1 w==Max(st.w,t.w)
 cap==IF c>st.cap THEN 2*st.cap ELSE st.cap IN
 [rec |-> st.rec+(IF t.r THEN 1 ELSE 0),c |-> IF t.r THEN 0 ELSE c,
  w |-> IF t.r THEN 1 ELSE w,cap |-> IF t.r THEN BaseCap ELSE cap,
  bad |-> st.bad \/ c*w>Limit(st.rec),gbad |-> st.gbad \/ 2*c*w+6*cap>G]
RECURSIVE Feed(_,_)
Feed(st,s) == IF s= <<>> THEN st ELSE Feed(Add(st,Head(s)),Tail(s))
ActualAdd(st,t) == LET c==st.c+1 w==Max(st.w,t.w) p==CapFor(c) IN
 [rec |-> st.rec+(IF t.r THEN 1 ELSE 0),c |-> IF t.r THEN 0 ELSE c,
  w |-> IF t.r THEN 1 ELSE w,cap |-> IF t.r THEN BaseCap ELSE p,
  bad |-> st.bad \/ c*w>ObservedCap(st.rec),gbad |-> st.gbad \/ 2*c*w+6*p>G]
RECURSIVE ActualFeed(_,_)
ActualFeed(st,s) == IF s= <<>> THEN st ELSE ActualFeed(ActualAdd(st,Head(s)),Tail(s))
Amount(stage,size) == IF Grant=stage THEN size-1 ELSE size
MaxWidth(s) == IF s= <<>> THEN 0 ELSE CHOOSE m \in {1,2,4}: (\E i \in 1..Len(s): s[i].w=m) /\ (\A i \in 1..Len(s): s[i].w<=m)
ContentRows == {h.previous,h.current,h.frameRow} \ {0}
Live == (h.admitted /\ h.raw) \/ h.transport \/ h.guard \/ h.guardCodec \/ h.guardLex \/ h.cacheCap>BaseCap \/ h.text \/ h.reader \/ h.header \/ h.cbuf
        \/ ContentRows#{} \/ h.frameBytes \/ h.frameTransport \/ h.errorInput
        \/ h.buffer#<<>> \/ h.line#<<>> \/ h.guardOut#<<>> \/ h.gprefix>0 \/ h.tprefix>0
Clear(nextPc) == [h EXCEPT !.frameRow=0,!.frameBytes=FALSE,!.frameTransport=FALSE,!.pc=nextPc]
Init == /\ charged=Other
 /\ h=[pc |-> "between",call |-> 0,raw |-> FALSE,rawCredit |-> 0,utfCredit |-> 0,quota |-> 0,
 rawBuf |-> FALSE,utfBuf |-> FALSE,utfDecoder |-> FALSE,utfString |-> FALSE,utfPrefix |-> 0,
 rawProfile |-> FALSE,profile |-> FALSE,envelope |-> "none",seeked |-> FALSE,admitted |-> FALSE,
 transport |-> FALSE,guard |-> FALSE,guardCodec |-> FALSE,text |-> FALSE,reader |-> FALSE,
 alias |-> FALSE,header |-> FALSE,cbuf |-> FALSE,cacheCap |-> BaseCap,constructed |-> FALSE,yielded |-> FALSE,
 index |-> 1,gprefix |-> 0,tprefix |-> 0,guardOut |-> <<>>,buffer |-> <<>>,line |-> <<>>,
 glexer |-> EmptyLexer,tlexer |-> EmptyLexer,guardLex |-> FALSE,maxAccepted |-> 0,decodedChars |-> 0,prefixMismatch |-> FALSE,decodedEnd |-> FALSE,readLimit |-> 0,probeChars |-> 0,
 record |-> 0,remChars |-> HC,remRaw |-> H,usedChars |-> 0,usedRaw |-> 0,
 acceptedHeader |-> 0,acceptedHeaderRaw |-> 0,acceptedChars |-> <<>>,acceptedRaw |-> <<>>,
 countAt |-> 1,countBytes |-> 0,sizeWindow |-> 0,rowsDone |-> 0,ids |-> <<>>,
 previous |-> 0,current |-> 0,frameRow |-> 0,frameBytes |-> FALSE,frameTransport |-> FALSE,
 errorInput |-> FALSE,error |-> "none",raised |-> "none",context |-> "originalContext",raisedContext |-> "originalContext",
 depth |-> 0,eof |-> FALSE,stoppedRows |-> Rows+1,early |-> FALSE,refunded |-> FALSE,writes |-> 0,
 rawLeases |-> 0,rawRefunds |-> 0,utfLeases |-> 0,utfRefunds |-> 0,leases |-> 0,refunds |-> 0]
Start == /\ h.pc="between" /\ h.call<Calls
 /\ h'=[h EXCEPT !.call=@+1,!.pc="rawReserve",!.raw=TRUE,!.rawProfile=FALSE,!.profile=FALSE,
 !.seeked=FALSE,!.envelope="none",!.admitted=FALSE,!.constructed=FALSE,!.yielded=FALSE,!.index=1,
 !.glexer=EmptyLexer,!.tlexer=EmptyLexer,!.guardLex=FALSE,!.maxAccepted=0,!.decodedChars=0,!.prefixMismatch=FALSE,!.decodedEnd=FALSE,!.record=0,!.remChars=HC,!.remRaw=H,
 !.usedChars=0,!.usedRaw=0,!.acceptedHeader=0,!.acceptedHeaderRaw=0,!.acceptedChars= <<>>,!.acceptedRaw= <<>>,
 !.rowsDone=0,!.stoppedRows=Rows+1,!.ids= <<>>,!.error="none",!.raised="none",!.eof=FALSE,!.early=FALSE,!.refunded=FALSE]
 /\ UNCHANGED charged
RawReserve == /\ h.pc="rawReserve"
 /\ LET a==Amount("shortRaw",RawScratch) IN
 IF Grant#"denyRaw" /\ charged+a<=Capacity
 THEN /\ charged'=charged+a /\ h'=[h EXCEPT !.rawCredit=a,!.rawLeases=@+1,!.pc=IF a=RawScratch THEN "rawScan" ELSE "rawRefund",!.error=IF a<RawScratch THEN "shortRaw" ELSE @]
 ELSE /\ UNCHANGED charged /\ h'=[h EXCEPT !.error="denyRaw",!.pc="closeRaw"]
RawScan == /\ h.pc="rawScan" /\ h'=[h EXCEPT !.rawBuf=TRUE,!.rawProfile=TRUE,!.pc="dropRaw"] /\ UNCHANGED charged
DropRaw == /\ h.pc="dropRaw" /\ h'=[h EXCEPT !.rawBuf=FALSE,!.pc="rawRefund"] /\ UNCHANGED charged
RawRefund == /\ h.pc="rawRefund" /\ charged'=charged-h.rawCredit
 /\ h'=[h EXCEPT !.rawCredit=0,!.rawRefunds=@+1,!.pc=IF h.error="none" THEN "utfReserve" ELSE "closeRaw"]
UtfReserve == /\ h.pc="utfReserve"
 /\ LET a==Amount("shortUtf",UtfScratch) IN
 IF Grant#"denyUtf" /\ charged+a<=Capacity
 THEN /\ charged'=charged+a /\ h'=[h EXCEPT !.utfCredit=a,!.utfLeases=@+1,!.pc=IF a=UtfScratch THEN "utfScan" ELSE "utfRefund",!.error=IF a<UtfScratch THEN "shortUtf" ELSE @]
 ELSE /\ UNCHANGED charged /\ h'=[h EXCEPT !.error="denyUtf",!.pc="closeRaw"]
UtfScan == /\ h.pc="utfScan"
 /\ h'=[h EXCEPT !.utfBuf=TRUE,!.utfDecoder=TRUE,!.utfString=TRUE,!.utfPrefix=3,
 !.profile=Mode#"invalidProfile",!.error=IF Mode="scanError" THEN "scanError" ELSE @,!.pc="dropUtf"] /\ UNCHANGED charged
DropUtf == /\ h.pc="dropUtf" /\ h'=[h EXCEPT !.utfBuf=FALSE,!.utfDecoder=FALSE,!.utfString=FALSE,!.utfPrefix=0,!.pc="utfRefund"] /\ UNCHANGED charged
UtfRefund == /\ h.pc="utfRefund" /\ charged'=charged-h.utfCredit
 /\ h'=[h EXCEPT !.utfCredit=0,!.utfRefunds=@+1,!.pc=IF h.error="none" THEN "seek" ELSE "closeRaw"]
Seek == /\ h.pc="seek" /\ h'=[h EXCEPT !.seeked=TRUE,!.envelope=IF h.profile THEN "unicode" ELSE "generic",!.pc="reserve"] /\ UNCHANGED charged
Reserve == /\ h.pc="reserve"
 /\ LET a==Amount("shortMain",Q) IN
 IF Grant#"denyMain" /\ charged+a<=Capacity
 THEN /\ charged'=charged+a /\ h'=[h EXCEPT !.quota=a,!.leases=@+1,!.admitted=a=Q,!.pc=IF a=Q THEN "transport" ELSE "refund",!.error=IF a<Q THEN "shortMain" ELSE @]
 ELSE /\ UNCHANGED charged /\ h'=[h EXCEPT !.error="denyMain",!.pc="closeRaw"]
Transport == /\ h.pc="transport" /\ h'=[h EXCEPT !.transport=h.profile,!.guard=h.profile,!.guardCodec=h.profile,!.guardLex=h.profile,!.pc="construct"] /\ UNCHANGED charged
Construct == /\ h.pc="construct"
 /\ h'=(IF Mode="constructor" THEN [h EXCEPT !.frameBytes=TRUE,!.frameTransport=h.profile,!.error="constructorError",!.pc="innerClear"]
 ELSE [h EXCEPT !.text=TRUE,!.reader=TRUE,!.alias=TRUE,!.constructed=TRUE,!.depth=1,!.pc="acquire"])
 /\ UNCHANGED charged
Acquire == /\ h.pc="acquire" /\ h'=[h EXCEPT !.depth=2,!.yielded=TRUE,!.pc="ready"] /\ UNCHANGED charged
AskNext == /\ h.pc="ready" /\ (h.rowsDone<StopAfter \/ h.rowsDone=Rows)
 /\ h'=[h EXCEPT !.pc="physical"] /\ UNCHANGED charged
Early == /\ h.pc="ready" /\ h.rowsDone=StopAfter /\ h.rowsDone<Rows
 /\ h'=[h EXCEPT !.early=TRUE,!.pc="scopeExit"] /\ UNCHANGED charged
BeginLine == /\ h.pc="physical" /\ h.line= <<>> /\ h.readLimit=0
 /\ h'=[h EXCEPT !.readLimit=IF h.profile THEN Min(h.remRaw+1,h.remChars+1) ELSE h.remRaw+1,!.probeChars=0,!.pc="line"] /\ UNCHANGED charged
NeedRaw == /\ h.pc="line" /\ h.buffer= <<>> /\ ~h.decodedEnd /\ Len(h.line)<h.readLimit
 /\ h'=[h EXCEPT !.pc="guardDecode"] /\ UNCHANGED charged
GuardDecode == /\ h.pc="guardDecode"
 /\ h'=[h EXCEPT !.prefixMismatch=@ \/ (h.profile /\ h.gprefix#Stream[h.index].need),
 !.gprefix=IF h.profile THEN Stream[h.index].after ELSE @,
 !.guardOut=IF h.profile THEN Stream[h.index].out ELSE <<>>,!.pc="validate"] /\ UNCHANGED charged
RawFault == /\ h.pc="guardDecode" /\ Mode="raw" /\ h.rowsDone \in FailAt
 /\ h'=[h EXCEPT !.frameBytes=TRUE,!.error="rawError",!.pc="errorRoute"] /\ UNCHANGED charged
Validate == /\ h.pc="validate"
 /\ h'=(IF h.profile /\ MaxWidth(h.guardOut)>W
 THEN [h EXCEPT !.frameBytes=TRUE,!.error="widthChanged",!.pc="errorRoute"]
 ELSE [h EXCEPT !.pc=IF h.profile THEN "guardFeed" ELSE "decode"])
 /\ UNCHANGED charged
GuardFeed == /\ h.pc="guardFeed"
 /\ LET st==Feed(h.glexer,h.guardOut) IN
 h'=(IF st.bad THEN [h EXCEPT !.glexer=st,!.frameBytes=TRUE,!.error="storageChanged",!.pc="errorRoute"]
 ELSE IF st.gbad THEN [h EXCEPT !.glexer=st,!.frameBytes=TRUE,!.error="growthChanged",!.pc="errorRoute"]
 ELSE [h EXCEPT !.glexer=st,!.pc="decode"]) /\ UNCHANGED charged
Decode == /\ h.pc="decode"
 /\ h'=(IF ~h.profile /\ Mode="invalidProfile"
 THEN [h EXCEPT !.errorInput=TRUE,!.frameBytes=TRUE,!.error="decodeError",!.pc="cleanDecode"]
 ELSE [h EXCEPT !.prefixMismatch=@ \/ (h.tprefix#Stream[h.index].need),!.tprefix=Stream[h.index].after,
 !.tlexer=ActualFeed(h.tlexer,Stream[h.index].out),!.maxAccepted=Max(@,MaxWidth(Stream[h.index].out)),!.decodedChars=@+Len(Stream[h.index].out),!.buffer=@ \o Stream[h.index].out,
 !.decodedEnd=h.index=Len(Stream),!.guardOut= <<>>,!.index=@+1,!.pc="line"])
 /\ UNCHANGED charged
CleanDecode == /\ h.pc="cleanDecode" /\ h'=[h EXCEPT !.errorInput=FALSE,!.pc="errorRoute"] /\ UNCHANGED charged
LineChar == /\ h.pc="line" /\ h.buffer#<<>> /\ Len(h.line)<h.readLimit
 /\ h'=[h EXCEPT !.line=Append(@,Head(h.buffer)),!.buffer=Tail(@),!.probeChars=@+1,
 !.pc=IF Head(h.buffer).p \/ Len(h.line)+1=h.readLimit THEN "checkChars" ELSE "line"] /\ UNCHANGED charged
LineEOF == /\ h.pc="line" /\ h.buffer= <<>> /\ h.decodedEnd
 /\ h'=[h EXCEPT !.pc=IF h.line#<<>> THEN "checkChars" ELSE "scopeExit",!.eof=h.line= <<>>,!.stoppedRows=IF h.line= <<>> THEN h.rowsDone ELSE @] /\ UNCHANGED charged
CheckChars == /\ h.pc="checkChars"
 /\ h'=(IF h.profile /\ Len(h.line)>h.remChars
 THEN [h EXCEPT !.error=IF h.record=0 THEN "headerGrowth" ELSE "densityGrowth",!.pc="errorRoute"]
 ELSE [h EXCEPT !.countAt=1,!.countBytes=0,!.pc="countBytes"])
 /\ UNCHANGED charged
RECURSIVE Bytes(_)
Bytes(s) == IF s= <<>> THEN 0 ELSE Head(s).b+Bytes(Tail(s))
CountBytes == /\ h.pc="countBytes" /\ h.countAt<=Len(h.line)
 /\ LET n==Min(2,Len(h.line)-h.countAt+1) IN
 h'=[h EXCEPT !.sizeWindow=n,!.countBytes=@+Bytes(SubSeq(h.line,h.countAt,h.countAt+n-1)),!.countAt=@+n,!.pc="dropCount"] /\ UNCHANGED charged
DropCount == /\ h.pc="dropCount" /\ h'=[h EXCEPT !.sizeWindow=0,!.pc=IF h.countAt>Len(h.line) THEN "checkRaw" ELSE "countBytes"] /\ UNCHANGED charged
CheckRaw == /\ h.pc="checkRaw"
 /\ h'=(IF h.countBytes>h.remRaw
 THEN [h EXCEPT !.error="rawGrowth",!.pc="errorRoute"]
 ELSE [h EXCEPT !.remChars=IF h.profile THEN @-Len(h.line) ELSE @,!.remRaw=@-h.countBytes,
 !.usedChars=@+Len(h.line),!.usedRaw=@+h.countBytes,!.cacheCap=Max(@,CapFor(h.usedChars+Len(h.line))),!.cbuf=TRUE,!.pc="acceptPiece"])
 /\ UNCHANGED charged
AcceptPiece == /\ h.pc="acceptPiece"
 /\ h'=(IF h.line[Len(h.line)].r
 THEN IF h.record=0
 THEN [h EXCEPT !.header=TRUE,!.acceptedHeader=h.usedChars,!.acceptedHeaderRaw=h.usedRaw,!.record=1,!.remChars=L,!.remRaw=N,!.usedChars=0,!.usedRaw=0,!.line= <<>>,!.readLimit=0,!.pc="physical"]
 ELSE [h EXCEPT !.current=h.record,!.rowsDone=@+1,!.ids=Append(@,h.record),!.acceptedChars=Append(@,h.usedChars),!.acceptedRaw=Append(@,h.usedRaw),!.record=@+1,!.remChars=L,!.remRaw=N,!.usedChars=0,!.usedRaw=0,!.line= <<>>,!.readLimit=0,!.pc="body"]
 ELSE [h EXCEPT !.line= <<>>,!.readLimit=0,!.pc="physical"])
 /\ UNCHANGED charged
Body == /\ h.pc="body" /\ h'=[h EXCEPT !.previous=h.current,!.current=0,!.pc="ready"] /\ UNCHANGED charged
BodyFault == /\ h.pc="body" /\ Mode="body" /\ h.rowsDone-1 \in FailAt
 /\ h'=[h EXCEPT !.frameRow=h.current,!.error="bodyError",!.pc="errorRoute"] /\ UNCHANGED charged
ErrorRoute == /\ h.pc="errorRoute" /\ h'=[h EXCEPT !.stoppedRows=h.rowsDone,!.pc=IF h.yielded THEN "outerClear" ELSE "innerClear"] /\ UNCHANGED charged
OuterClear == /\ h.pc="outerClear" /\ h'=Clear("scopeExit") /\ UNCHANGED charged
ScopeExit == /\ h.pc="scopeExit" /\ h'=[h EXCEPT !.previous=0,!.current=0,!.pc="detachHeader"] /\ UNCHANGED charged
DetachHeader == /\ h.pc="detachHeader" /\ h'=[h EXCEPT !.header=FALSE,!.depth=1,!.pc="restore"] /\ UNCHANGED charged
Restore == /\ h.pc="restore" /\ h'=[h EXCEPT !.depth=0,!.pc="innerClear"] /\ UNCHANGED charged
InnerClear == /\ h.pc="innerClear" /\ h'=Clear("detachC") /\ UNCHANGED charged
DetachC == /\ h.pc="detachC" /\ h'=[h EXCEPT !.reader=FALSE,!.cbuf=FALSE,!.cacheCap=BaseCap,!.line= <<>>,!.readLimit=0,!.pc="closeText"] /\ UNCHANGED charged
CloseText == /\ h.pc="closeText" /\ h'=[h EXCEPT !.raw=IF h.text THEN FALSE ELSE @,!.text=FALSE,!.buffer= <<>>,!.tprefix=0,!.pc="closeTransport"] /\ UNCHANGED charged
CloseTransport == /\ h.pc="closeTransport" /\ h'=[h EXCEPT !.raw=IF h.transport THEN FALSE ELSE @,!.transport=FALSE,!.guard=FALSE,!.guardCodec=FALSE,!.guardLex=FALSE,!.gprefix=0,!.guardOut= <<>>,!.pc="refund"] /\ UNCHANGED charged
Refund == /\ h.pc="refund" /\ charged'=charged-h.quota
 /\ h'=[h EXCEPT !.quota=0,!.refunds=@+1,!.refunded=TRUE,!.pc="closeRaw"]
CloseRaw == /\ h.pc="closeRaw" /\ h'=[h EXCEPT !.raw=FALSE,!.raised=h.error,!.raisedContext=h.context,!.pc="between"] /\ UNCHANGED charged
Finish == /\ h.pc="between" /\ h.call=Calls /\ h'=[h EXCEPT !.pc="done"] /\ UNCHANGED charged
Helper == RawReserve \/ RawScan \/ DropRaw \/ RawRefund \/ UtfReserve \/ UtfScan \/ DropUtf \/ UtfRefund \/ Seek \/ Reserve \/ Transport \/ Construct \/ Acquire \/ BeginLine \/ NeedRaw \/ GuardDecode \/ RawFault \/ Validate \/ GuardFeed \/ Decode \/ CleanDecode \/ LineChar \/ LineEOF \/ CheckChars \/ CountBytes \/ DropCount \/ CheckRaw \/ AcceptPiece \/ ErrorRoute \/ OuterClear \/ ScopeExit \/ DetachHeader \/ Restore \/ InnerClear \/ DetachC \/ CloseText \/ CloseTransport \/ Refund \/ CloseRaw \/ Finish
Consumer == Start \/ AskNext \/ Early \/ Body \/ BodyFault
Next == Helper \/ Consumer \/ (h.pc="done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Helper)
TypeOK == /\ h.call \in 0..Calls /\ h.rowsDone \in 0..Rows /\ h.record \in 0..(Rows+1)
 /\ h.gprefix \in 0..3 /\ h.tprefix \in 0..3 /\ h.depth \in 0..2
 /\ h.index \in 1..(Len(Stream)+1) /\ charged \in Nat
Budget == charged=Other+h.rawCredit+h.utfCredit+h.quota /\ charged<=Capacity
ScratchAdmission == /\ (h.rawBuf => h.rawCredit=RawScratch)
 /\ ((h.utfBuf \/ h.utfDecoder \/ h.utfString \/ h.utfPrefix>0) => h.utfCredit=UtfScratch)
MainAdmission == /\ (Live => h.quota=Q)
 /\ (h.constructed => h.admitted /\ h.rawProfile /\ h.seeked /\ h.rawCredit=0 /\ h.utfCredit=0)
EnvelopeSelection == h.admitted => h.envelope=(IF h.profile THEN "unicode" ELSE "generic")
WidthBeforeDecode == h.profile => h.maxAccepted<=W
WeightedBeforeDecode == h.profile => ~h.tlexer.bad
GrowthBeforeDecode == h.profile => ~h.tlexer.gbad
CapacitySteps == h.glexer.cap=CapFor(h.glexer.c) /\ h.tlexer.cap=CapFor(h.tlexer.c)
CachedCapacity == h.cbuf => h.cacheCap<=CapFor(L)
PrefixAgreement == ~h.prefixMismatch
ProbeBound == h.profile /\ h.pc \in {"line","guardDecode","validate","guardFeed","decode","checkChars","countBytes","dropCount","checkRaw"} => h.probeChars<=h.readLimit /\ h.readLimit=Min(h.remRaw+1,h.remChars+1)
GuardWindow == Len(h.guardOut)<=Window
CountWindow == h.sizeWindow<=2
CharacterBound == h.profile => h.acceptedHeader<=HC /\ (\A i \in 1..Len(h.acceptedChars): h.acceptedChars[i]<=L)
RawBound == h.acceptedHeaderRaw<=H /\ (\A i \in 1..Len(h.acceptedRaw): h.acceptedRaw[i]<=N)
NoLateDelivery == h.stoppedRows<=Rows => h.rowsDone=h.stoppedRows
DeliveryOrder == h.ids=[i \in 1..h.rowsDone |-> i]
SourceUntouched == h.writes=0
CleanupBeforeRefund == h.refunded => ~Live /\ h.depth=0
ScratchRefund == h.utfCredit=0 => ~h.utfBuf /\ ~h.utfDecoder /\ ~h.utfString /\ h.utfPrefix=0
RefundOnce == /\ h.rawRefunds<=h.rawLeases /\ h.utfRefunds<=h.utfLeases /\ h.refunds<=h.leases
 /\ (h.pc="done" => h.rawRefunds=h.rawLeases /\ h.utfRefunds=h.utfLeases /\ h.refunds=h.leases)
SameError == h.raised#"none" => h.raised=h.error /\ h.raisedContext=h.context
NoFalseRefusal == (Change="none" /\ Mode="normal" /\ Grant \in {"full","none"} /\ Other+Q<=Capacity /\ h.pc="done") => h.error="none"
TerminalOwners == h.pc="done" => ~h.raw /\ ~Live /\ h.depth=0 /\ ~h.errorInput
ReturningCaller == /\ []((h.pc="between" /\ h.call<Calls) ~> (h.pc="rawReserve"))
 /\ []((h.pc \in {"ready","body"}) ~> (h.pc \notin {"ready","body"}))
ConditionalProgress == ReturningCaller => <>(h.pc="done")
ReadAheadBeyondHC == h.profile /\ h.record=0 /\ h.decodedChars>HC /\ h.buffer#<<>>
UnicodePath == h.text /\ h.profile /\ h.guardCodec /\ h.quota=Q
GenericFallback == h.text /\ ~h.profile /\ ~h.guardCodec /\ h.quota=Q
UnicodeScratch == h.utfString /\ h.utfPrefix>0 /\ h.utfCredit=UtfScratch
SplitBOM == h.profile /\ h.gprefix \in 1..2 /\ h.pc="decode"
SplitCodepoint == h.profile /\ h.gprefix=3 /\ h.pc="decode"
LateWidthRefused == h.pc="done" /\ h.error="widthChanged" /\ h.index>HC+3 /\ h.maxAccepted<=W
GrowthRefused == h.pc="done" /\ h.error="growthChanged" /\ ~h.tlexer.gbad
CachedAcrossRows == h.pc="ready" /\ h.rowsDone>0 /\ h.cacheCap>BaseCap /\ h.quota=Q
WeightedRefused == h.pc="done" /\ h.error="storageChanged" /\ ~h.tlexer.bad
MixedAccepted == h.pc="done" /\ Layout#"uniform" /\ h.rowsDone=Rows /\ h.error="none" /\ M<L*W
HeaderRefused == h.pc="done" /\ h.error="headerGrowth"
DensityRefused == h.pc="done" /\ h.error="densityGrowth"
RawRefused == h.pc="done" /\ h.error="rawGrowth"
ExactEntry == h.text /\ charged=Capacity
NoneOwned == Grant="none" /\ h.text /\ h.quota=Q
ShortEntry == h.pc="done" /\ h.error \in {"shortRaw","shortUtf","shortMain"} /\ ~h.constructed
DeniedEntry == h.pc="done" /\ h.error \in {"denyRaw","denyUtf","denyMain"} /\ ~h.constructed
ConstructorError == h.pc="innerClear" /\ h.error="constructorError" /\ ~h.text /\ h.frameTransport
ReadError == h.pc="done" /\ h.error="rawError"
BodyError == h.pc="errorRoute" /\ h.error="bodyError" /\ h.frameRow>0
DecodeCleansed == h.pc="done" /\ h.error="decodeError" /\ ~h.errorInput
EOFCharged == h.eof /\ h.pc="scopeExit" /\ h.quota=Q /\ h.cbuf
EarlyCharged == h.early /\ h.pc="scopeExit" /\ h.quota=Q
MultiPiece == h.pc="physical" /\ h.record>0 /\ h.usedChars>0 /\ h.usedChars<L
AllClean == h.pc="done" /\ h.alias /\ ~Live /\ ~h.raw
Repeated == h.pc="done" /\ h.call=3 /\ h.refunds=3
=============================================================================

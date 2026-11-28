------------------------- MODULE FactDecodeCapacity -------------------------
EXTENDS Naturals, Integers, Sequences, FiniteSets, TLC
(***************************************************************************
Source: backend/FacilityData/spot_observation_queue.py (runtime clear_frames
  followup SHA256 34fc7ee2...; initial whole-file read SHA256 b0a38378...)
  99-109 unique payload-free tokens; 438-485 submitted source/count lease;
  487-572 unlocked preparation/encoding, live locked atomic publication;
  580-599 summed owner maxima; 738-784 same-worker loans/error-frame cleanup;
  646-656,827-847,862-886 truthful drain/close/retirement;
  1155-1217 initialization failure retains backlog; 1218-1310 FIFO worker,
  binding, unlocked JSON, retained replacement, roots-before-refund.
Source: persistence_payload.py 92-102,194-212,267-380: Need=2*text,
  actual retained strings<=Need is an explicit hypothesis (Lean/native
  differential evidence is separate); no JSON grammar/allocator/RSS proof.
Writer callbacks inspected: spot_observation_fact.py 240-580,650-850,
  1200-1255,2088-2145. Known synchronous callback buffers/normal returns and
  completed exception frames are modelled by mutable content roots/frames.
  Foreign exception-argument copies/aliases, arbitrary Python callbacks,
  allocation failures within map/queue/lock bookkeeping, OS handle cleanup,
  CSV/spool grammar and disk recovery are outside this protocol model.

One shared admission worker and 1/2 serial file-owner generations; 0..3
distinct tokens, two finite nested scopes per owner, a separate retained scope
slot per LeakAt event (no alias with a later callback), one finite other-thread
reservation. SlotLimit=1/2/3; shipped256 items/eight generations are NOT
enumerated. All quantities are scaled content bytes, nonnegative integers.
Source input reference lease is separately bounded by native preflight/count;
SourceTotal is the charged immutable admitted JSON byte lease, not RSS.
One action per unlocked phase or critical section, preceded by explicit lock
acquisition. RLock nesting within one critical section is collapsed. Library
queue timeout and finite callbacks return; no new CV/wait/spin is modelled.
Weak fairness of each actor includes acquisition; all competing work is finite.
Close may race at any submitted phase: sealing rejects NEW submission but
does not interrupt an existing preparation (sealed=False). InitFail/Manual
terminate workers with visible unresolved rows; clean cannot hide them.
LeakAt represents an outstanding nested context beyond event cleanup. It
keeps its loan/capacity live and finite independent cleanup releases it.
Attempting the next event before that cleanup records binding failure, as
source1248-1251 does; successful-decode guarantee assumes synchronous scopes
have finished. NoDecodeLoan still forbids decoding with a live loan.
Literal properties below are copied from properties-frozen-r1.tla.txt,
frozen2026-11-04T02:45:51Z before runtime patch; they are NOT refrozen here.
***************************************************************************)
CONSTANTS Owners, Events, Limit, SlotLimit, Base, Recipe, InitFail, Manual,
          FailAt, PrepFail, LeakAt, ErrorAt, CloseEarly, PeerSize, ScopeSize

O == 1..Owners
E == 1..Events
S == (1..(2*Owners))\cup{2*Owners+e:e \in LeakAt}
AdmissionId == Owners+1
PeerId == Owners+2
Owner(e) == IF Owners=1 THEN 1 ELSE 1+((e-1)%Owners)
ScopeOwner(s) == IF s<=2*Owners THEN 1+((s-1)\div 2) ELSE Owner(s-2*Owners)
Scopes(o) == {s \in S:ScopeOwner(s)=o}
Payload(e) == IF Recipe="descending" THEN 4-e ELSE 2
Need(e) == 2*Payload(e)
Kept(e) == Payload(e)
Workspace(e) == Need(e)
Max(v) == CHOOSE n \in v\cup{0}: \A m \in v: m<=n
Min(x,y) == IF x<y THEN x ELSE y
RECURSIVE Sum(_,_)
Sum(f,xs) == IF xs={} THEN 0 ELSE LET x==CHOOSE y \in xs:TRUE
                                       IN f[x]+Sum(f,xs\{x})
SeqSet(xs) == {xs[i]:i \in 1..Len(xs)}
Select(xs,o) == SelectSeq(xs,LAMBDA e:Owner(e)=o)

VARIABLES a,w,queues,completed,accepted,rejected,registered,claims,claimOwner,
          tokenOf,tokenLive,cap,charged,lock,sourceLease,sourceRoot,
          encodingRoot,eventRoot,decodedRoot,eventFrame,loan,extra,grant,
          borrower,scopeLive,scopeRoot,scopeFrame,released,orphan,
          peerExtra,peerLoan,peerPc,peerDenied,failed,failureKey,lateDenied,
          closing,clean

admission == <<a,accepted,rejected,registered,claims,claimOwner,tokenOf,
               tokenLive,cap,charged,sourceLease,sourceRoot,encodingRoot,eventRoot>>
worker == <<w,queues,completed,decodedRoot,eventFrame,failed,failureKey,lateDenied>>
scopes == <<loan,extra,grant,borrower,scopeLive,scopeRoot,scopeFrame,released,orphan>>
peer == <<peerExtra,peerLoan,peerPc,peerDenied>>
vars == <<admission,worker,scopes,peer,lock,closing,clean>>
AcceptedSet == SeqSet(accepted)
DoneSet == UNION {SeqSet(completed[o]):o \in O}
ActiveSeq(o) == IF w[o].active=0 THEN <<>> ELSE <<w[o].active>>
Admitted(o) == Select(accepted,o)
Borrowed(o) == Sum(loan,Scopes(o))
RequiredWith(o,cs,r,ls) == Max({cs[e]:e \in {t \in E:claimOwner[t]=o}}\cup{r+Sum(ls,Scopes(o))})
Required(o) == RequiredWith(o,claims,w[o].retained,loan)
SourceTotal == Sum([e \in E|->IF sourceLease[e] THEN Payload(e) ELSE 0],E)
CapTotal == Sum(cap,O)
ExtraTotal == Sum(extra,S)
AllContentsGone == /\ \A e \in E: ~sourceRoot[e] /\ ~encodingRoot[e] /\ ~eventRoot[e] /\ ~decodedRoot[e] /\ ~eventFrame[e]
                   /\ \A s \in S: ~scopeRoot[s] /\ ~scopeFrame[s]
Terminated == a.pc="done" /\ peerPc="done" /\ (\A o \in O:w[o].pc="stopped") /\ (\A s \in S:~scopeLive[s])
Pending == Cardinality(AcceptedSet\DoneSet)+(IF a.pc \in {"idle","done"} THEN 0 ELSE 1)

Init == /\ a=[pc|->"idle",next|->1,enc|->0]
 /\ w=[o \in O|->[pc|->"init",phase|->"init",active|->0,retained|->0]]
 /\ queues=[o \in O|-> << >>] /\ completed=[o \in O|-> << >>]
 /\ accepted= << >> /\ rejected={} /\ registered={} /\ tokenLive={}
 /\ claims=[e \in E|->0] /\ claimOwner=[e \in E|->Owner(e)] /\ tokenOf=[e \in E|->e]
 /\ cap=[o \in O|->0] /\ charged=Base /\ lock=0
 /\ sourceLease=[e \in E|->FALSE] /\ sourceRoot=[e \in E|->FALSE]
 /\ encodingRoot=[e \in E|->FALSE] /\ eventRoot=[e \in E|->FALSE]
 /\ decodedRoot=[e \in E|->FALSE] /\ eventFrame=[e \in E|->FALSE]
 /\ loan=[s \in S|->0] /\ extra=[s \in S|->0] /\ grant=[s \in S|->0]
 /\ borrower=[s \in S|->ScopeOwner(s)] /\ scopeLive=[s \in S|->FALSE]
 /\ scopeRoot=[s \in S|->FALSE] /\ scopeFrame=[s \in S|->FALSE]
 /\ released=[s \in S|->FALSE] /\ orphan=[s \in S|->FALSE]
 /\ peerExtra=0 /\ peerLoan=0 /\ peerPc="request" /\ peerDenied=FALSE
 /\ failed={} /\ failureKey=[e \in E|->0] /\ lateDenied={}
 /\ closing=FALSE /\ clean=FALSE

Acquire(id) == /\ lock=0 /\ lock'=id
               /\ UNCHANGED <<admission,worker,scopes,peer,closing,clean>>
AdmissionAcquire == /\ a.pc \in {"idle","reserve","commit","rejectRefund"} /\ Acquire(AdmissionId)
AdmissionSubmit == /\ lock=AdmissionId /\ a.pc="idle"
 /\ (IF a.next>Events THEN a'=[a EXCEPT !.pc="done"] /\ UNCHANGED <<rejected,sourceRoot>>
    ELSE IF closing \/ Pending>=SlotLimit \/ w[Owner(a.next)].pc="stopped"
         THEN /\ rejected'=rejected\cup{a.next} /\ a'=[a EXCEPT !.next=@+1] /\ UNCHANGED sourceRoot
         ELSE /\ a'=[a EXCEPT !.pc="preflight"] /\ sourceRoot'=[sourceRoot EXCEPT ![a.next]=TRUE]
              /\ UNCHANGED rejected)
 /\ lock'=0
 /\ UNCHANGED <<accepted,registered,claims,claimOwner,tokenOf,tokenLive,cap,charged,sourceLease,encodingRoot,eventRoot,worker,scopes,peer,closing,clean>>
Preflight == /\ a.pc="preflight" /\ a'=[a EXCEPT !.pc=(IF a.next \in PrepFail THEN "rejectDrop" ELSE "reserve")]
 /\ UNCHANGED <<accepted,rejected,registered,claims,claimOwner,tokenOf,tokenLive,cap,charged,sourceLease,sourceRoot,encodingRoot,eventRoot,worker,scopes,peer,lock,closing,clean>>
ReserveEncoding == /\ lock=AdmissionId /\ a.pc="reserve"
 /\ (IF charged+Workspace(a.next)<=Limit
    THEN /\ a'=[a EXCEPT !.pc="encode",!.enc=Workspace(a.next)] /\ charged'=charged+Workspace(a.next)
         /\ encodingRoot'=[encodingRoot EXCEPT ![a.next]=TRUE]
    ELSE /\ a'=[a EXCEPT !.pc="rejectDrop"] /\ UNCHANGED <<charged,encodingRoot>>)
 /\ lock'=0
 /\ UNCHANGED <<accepted,rejected,registered,claims,claimOwner,tokenOf,tokenLive,cap,sourceLease,sourceRoot,eventRoot,worker,scopes,peer,closing,clean>>
Encode == /\ a.pc="encode" /\ a'=[a EXCEPT !.pc="commit"]
 /\ encodingRoot'=[encodingRoot EXCEPT ![a.next]=FALSE]
 /\ eventRoot'=[eventRoot EXCEPT ![a.next]=TRUE]
 /\ UNCHANGED <<accepted,rejected,registered,claims,claimOwner,tokenOf,tokenLive,cap,charged,sourceLease,sourceRoot,worker,scopes,peer,lock,closing,clean>>
Commit == LET e==a.next o==Owner(e) nc==Max({cap[o],Need(e)})
              total==charged-a.enc+Payload(e)+(nc-cap[o])
 IN /\ lock=AdmissionId /\ a.pc="commit"
 /\ (IF total<=Limit
    THEN /\ accepted'=Append(accepted,e) /\ registered'=registered\cup{e}
         /\ claims'=[claims EXCEPT ![e]=Need(e)] /\ tokenLive'=tokenLive\cup{e}
         /\ cap'=[cap EXCEPT ![o]=nc] /\ charged'=total
         /\ queues'=[queues EXCEPT ![o]=Append(@,e)] /\ sourceLease'=[sourceLease EXCEPT ![e]=TRUE]
         /\ tokenOf'=[tokenOf EXCEPT ![e]=e] /\ a'=[pc|->"idle",next|->e+1,enc|->0]
    ELSE /\ a'=[a EXCEPT !.pc="rejectDrop"]
         /\ UNCHANGED <<accepted,registered,claims,tokenLive,cap,charged,queues,sourceLease,tokenOf>>)
 /\ lock'=0
 /\ UNCHANGED <<rejected,claimOwner,sourceRoot,encodingRoot,eventRoot,w,completed,decodedRoot,eventFrame,failed,failureKey,lateDenied,scopes,peer,closing,clean>>
RejectDrop == /\ a.pc="rejectDrop" /\ a'=[a EXCEPT !.pc="rejectRefund"]
 /\ sourceRoot'=[sourceRoot EXCEPT ![a.next]=FALSE]
 /\ encodingRoot'=[encodingRoot EXCEPT ![a.next]=FALSE]
 /\ eventRoot'=[eventRoot EXCEPT ![a.next]=FALSE]
 /\ UNCHANGED <<accepted,rejected,registered,claims,claimOwner,tokenOf,tokenLive,cap,charged,sourceLease,worker,scopes,peer,lock,closing,clean>>
RejectRefund == /\ lock=AdmissionId /\ a.pc="rejectRefund"
 /\ rejected'=rejected\cup{a.next} /\ charged'=charged-a.enc
 /\ a'=[pc|->"idle",next|->a.next+1,enc|->0] /\ lock'=0
 /\ UNCHANGED <<accepted,registered,claims,claimOwner,tokenOf,tokenLive,cap,sourceLease,sourceRoot,encodingRoot,eventRoot,worker,scopes,peer,closing,clean>>
AdmissionStep == AdmissionAcquire \/ AdmissionSubmit \/ Preflight \/ ReserveEncoding \/ Encode \/ Commit \/ RejectDrop \/ RejectRefund

WorkerAcquire(o) == /\ w[o].pc \in {"init","initRelease","idle","begin","replace","enter1","enter2","release2","release1","finish"}
                    /\ (w[o].pc#"idle" \/ Len(queues[o])>0 \/ (a.pc="done" /\ closing))
                    /\ (w[o].pc#"init" \/ Limit-charged+Max({0,cap[o]-w[o].retained-Borrowed(o)})>0)
                    /\ Acquire(o)
Take(o) == /\ lock=o /\ w[o].pc="idle"
 /\ (IF Len(queues[o])>0
    THEN /\ w'=[w EXCEPT ![o].active=Head(queues[o]),![o].pc="begin"]
         /\ queues'=[queues EXCEPT ![o]=Tail(@)]
    ELSE /\ a.pc="done" /\ closing /\ w'=[w EXCEPT ![o].pc="stopped",![o].phase="stopped"]
         /\ UNCHANGED queues)
 /\ lock'=0
 /\ UNCHANGED <<admission,completed,decodedRoot,eventFrame,failed,failureKey,lateDenied,scopes,peer,closing,clean>>
BeginDecode(o) == LET e==w[o].active IN
 /\ lock=o /\ w[o].pc="begin"
 /\ (IF claims[tokenOf[e]]=Need(e) /\ cap[o]>=Need(e) /\ Borrowed(o)=0
    THEN /\ w'=[w EXCEPT ![o].pc="parse",![o].phase="decode"] /\ UNCHANGED <<failed,failureKey,lateDenied>>
    ELSE /\ w'=[w EXCEPT ![o].pc="eventDrop"] /\ failed'=failed\cup{e} /\ failureKey'=[failureKey EXCEPT ![e]=e]
         /\ lateDenied'=(IF cap[o]<Need(e) \/ claims[tokenOf[e]]#Need(e) THEN lateDenied\cup{e} ELSE lateDenied))
 /\ lock'=0
 /\ UNCHANGED <<admission,queues,completed,decodedRoot,eventFrame,scopes,peer,closing,clean>>
Parse(o) == LET e==w[o].active IN
 /\ w[o].pc="parse" /\ decodedRoot'=[decodedRoot EXCEPT ![e]=TRUE]
 /\ w'=[w EXCEPT ![o].pc=(IF e \in FailAt THEN "eventDrop" ELSE "replace")]
 /\ (IF e \in FailAt THEN /\ failed'=failed\cup{e} /\ failureKey'=[failureKey EXCEPT ![e]=e]
                         /\ eventFrame'=[eventFrame EXCEPT ![e]=TRUE]
    ELSE UNCHANGED <<failed,failureKey,eventFrame>>)
 /\ UNCHANGED <<admission,queues,completed,lateDenied,scopes,peer,lock,closing,clean>>
ReplacePeak(o) == LET e==w[o].active cs==[claims EXCEPT ![tokenOf[e]]=Kept(e)]
                     nc==RequiredWith(o,cs,Kept(e),loan) IN
 /\ lock=o /\ w[o].pc="replace"
 /\ claims'=cs /\ cap'=[cap EXCEPT ![o]=nc] /\ charged'=charged+nc-cap[o]
 /\ w'=[w EXCEPT ![o].retained=Kept(e),![o].phase="write",![o].pc="enter1"] /\ lock'=0
 /\ UNCHANGED <<a,accepted,rejected,registered,claimOwner,tokenOf,tokenLive,sourceLease,sourceRoot,encodingRoot,eventRoot,queues,completed,decodedRoot,eventFrame,failed,failureKey,lateDenied,scopes,peer,closing,clean>>

EnterScope(o,s,initial) == LET spare==Max({0,cap[o]-w[o].retained-Borrowed(o)})
                             size==(IF initial THEN Min(ScopeSize,Limit-charged+spare) ELSE ScopeSize)
                             borrowed==Min(size,spare) cost==size-borrowed IN
 /\ lock=o /\ (IF initial THEN w[o].pc="init" ELSE w[o].pc=(IF s=2*o-1 THEN "enter1" ELSE "enter2"))
 /\ size>0 /\ charged+cost<=Limit /\ ~scopeLive[s]
 /\ loan'=[loan EXCEPT ![s]=borrowed] /\ extra'=[extra EXCEPT ![s]=cost] /\ grant'=[grant EXCEPT ![s]=size]
 /\ scopeLive'=[scopeLive EXCEPT ![s]=TRUE] /\ scopeRoot'=[scopeRoot EXCEPT ![s]=TRUE]
 /\ scopeFrame'=[scopeFrame EXCEPT ![s]=FALSE] /\ released'=[released EXCEPT ![s]=FALSE]
 /\ borrower'=[borrower EXCEPT ![s]=o] /\ charged'=charged+cost
 /\ w'=[w EXCEPT ![o].pc=(IF initial THEN "initUse" ELSE IF s=2*o-1 THEN "enter2" ELSE "scopeUse")]
 /\ lock'=0
 /\ UNCHANGED <<a,accepted,rejected,registered,claims,claimOwner,tokenOf,tokenLive,cap,sourceLease,sourceRoot,encodingRoot,eventRoot,queues,completed,decodedRoot,eventFrame,failed,failureKey,lateDenied,orphan,peer,closing,clean>>
ScopeDenied(o,s) == /\ lock=o /\ w[o].pc=(IF s=2*o-1 THEN "enter1" ELSE "enter2")
 /\ charged+ScopeSize-Min(ScopeSize,Max({0,cap[o]-w[o].retained-Borrowed(o)}))>Limit
 /\ w'=[w EXCEPT ![o].pc=(IF s=2*o-1 THEN "eventDrop" ELSE "drop1")]
 /\ failed'=failed\cup{w[o].active} /\ failureKey'=[failureKey EXCEPT ![w[o].active]=w[o].active]
 /\ eventFrame'=[eventFrame EXCEPT ![w[o].active]=TRUE] /\ lock'=0
 /\ UNCHANGED <<admission,queues,completed,decodedRoot,lateDenied,scopes,peer,closing,clean>>
UseScopes(o) == /\ w[o].pc="scopeUse" /\ w'=[w EXCEPT ![o].pc="drop2"]
 /\ scopeFrame'=[scopeFrame EXCEPT ![2*o]=(w[o].active \in ErrorAt /\ loan[2*o]>0)]
 /\ (IF w[o].active \in ErrorAt
    THEN /\ failed'=failed\cup{w[o].active} /\ failureKey'=[failureKey EXCEPT ![w[o].active]=w[o].active]
         /\ eventFrame'=[eventFrame EXCEPT ![w[o].active]=TRUE]
    ELSE UNCHANGED <<failed,failureKey,eventFrame>>)
 /\ UNCHANGED <<admission,queues,completed,decodedRoot,lateDenied,loan,extra,grant,borrower,scopeLive,scopeRoot,released,orphan,peer,lock,closing,clean>>
InitUse(o) == /\ w[o].pc="initUse" /\ w'=[w EXCEPT ![o].pc="initDrop"]
 /\ scopeFrame'=[scopeFrame EXCEPT ![2*o-1]=InitFail]
 /\ UNCHANGED <<admission,queues,completed,decodedRoot,eventFrame,failed,failureKey,lateDenied,loan,extra,grant,borrower,scopeLive,scopeRoot,released,orphan,peer,lock,closing,clean>>
DropScope(o,s,initial) == /\ w[o].pc=(IF initial THEN "initDrop" ELSE IF s=2*o THEN "drop2" ELSE "drop1")
 /\ scopeRoot'=[scopeRoot EXCEPT ![s]=FALSE] /\ scopeFrame'=[scopeFrame EXCEPT ![s]=FALSE]
 /\ w'=[w EXCEPT ![o].pc=(IF initial THEN "initRelease" ELSE IF s=2*o THEN "release2" ELSE "release1")]
 /\ UNCHANGED <<admission,queues,completed,decodedRoot,eventFrame,failed,failureKey,lateDenied,loan,extra,grant,borrower,scopeLive,released,orphan,peer,lock,closing,clean>>
ReleaseScope(o,s,initial) == LET ls==[loan EXCEPT ![s]=0] nc==RequiredWith(o,claims,w[o].retained,ls) IN
 /\ lock=o /\ w[o].pc=(IF initial THEN "initRelease" ELSE IF s=2*o THEN "release2" ELSE "release1")
 /\ loan'=ls /\ extra'=[extra EXCEPT ![s]=0] /\ grant'=[grant EXCEPT ![s]=0]
 /\ scopeLive'=[scopeLive EXCEPT ![s]=FALSE] /\ released'=[released EXCEPT ![s]=TRUE]
 /\ cap'=[cap EXCEPT ![o]=nc] /\ charged'=charged-extra[s]+nc-cap[o]
 /\ w'=[w EXCEPT ![o].pc=(IF initial THEN (IF InitFail \/ Manual THEN "stopped" ELSE "idle")
                         ELSE IF s=2*o THEN "drop1" ELSE "eventDrop"),
                 ![o].phase=(IF initial THEN (IF InitFail \/ Manual THEN "stopped" ELSE "idle") ELSE @)]
 /\ lock'=0
 /\ UNCHANGED <<a,accepted,rejected,registered,claims,claimOwner,tokenOf,tokenLive,sourceLease,sourceRoot,encodingRoot,eventRoot,queues,completed,decodedRoot,eventFrame,failed,failureKey,lateDenied,borrower,scopeRoot,scopeFrame,orphan,peer,closing,clean>>
KeepScope(o) == LET s==2*o-1 t==2*Owners+w[o].active IN
 /\ w[o].pc="drop1" /\ w[o].active \in LeakAt
 /\ w'=[w EXCEPT ![o].pc="eventDrop"] /\ orphan'=[orphan EXCEPT ![t]=TRUE]
 /\ loan'=[loan EXCEPT ![t]=loan[s],![s]=0] /\ extra'=[extra EXCEPT ![t]=extra[s],![s]=0]
 /\ grant'=[grant EXCEPT ![t]=grant[s],![s]=0] /\ borrower'=[borrower EXCEPT ![t]=borrower[s]]
 /\ scopeLive'=[scopeLive EXCEPT ![t]=TRUE,![s]=FALSE]
 /\ scopeRoot'=[scopeRoot EXCEPT ![t]=scopeRoot[s],![s]=FALSE]
 /\ scopeFrame'=[scopeFrame EXCEPT ![t]=scopeFrame[s],![s]=FALSE]
 /\ released'=[released EXCEPT ![t]=FALSE,![s]=TRUE]
 /\ UNCHANGED <<admission,queues,completed,decodedRoot,eventFrame,failed,failureKey,lateDenied,peer,lock,closing,clean>>
EventDrop(o) == LET e==w[o].active IN
 /\ w[o].pc="eventDrop" /\ w'=[w EXCEPT ![o].pc="finish"]
 /\ sourceRoot'=[sourceRoot EXCEPT ![e]=FALSE] /\ eventRoot'=[eventRoot EXCEPT ![e]=FALSE]
 /\ decodedRoot'=[decodedRoot EXCEPT ![e]=FALSE] /\ eventFrame'=[eventFrame EXCEPT ![e]=FALSE]
 /\ UNCHANGED <<a,accepted,rejected,registered,claims,claimOwner,tokenOf,tokenLive,cap,charged,sourceLease,encodingRoot,queues,completed,failed,failureKey,lateDenied,scopes,peer,lock,closing,clean>>
Finish(o) == LET e==w[o].active cs==[claims EXCEPT ![tokenOf[e]]=0]
                nc==RequiredWith(o,cs,0,loan) IN
 /\ lock=o /\ w[o].pc="finish" /\ completed'=[completed EXCEPT ![o]=Append(@,e)]
 /\ registered'=registered\{e} /\ tokenLive'=tokenLive\{tokenOf[e]} /\ claims'=cs
 /\ sourceLease'=[sourceLease EXCEPT ![e]=FALSE] /\ cap'=[cap EXCEPT ![o]=nc]
 /\ charged'=charged-Payload(e)+nc-cap[o]
 /\ w'=[w EXCEPT ![o].active=0,![o].retained=0,![o].phase="idle",![o].pc="idle"] /\ lock'=0
 /\ UNCHANGED <<a,accepted,rejected,claimOwner,tokenOf,sourceRoot,encodingRoot,eventRoot,queues,decodedRoot,eventFrame,failed,failureKey,lateDenied,scopes,peer,closing,clean>>
WorkerStep(o) == WorkerAcquire(o) \/ Take(o) \/ BeginDecode(o) \/ Parse(o) \/ ReplacePeak(o)
 \/ EnterScope(o,2*o-1,TRUE) \/ InitUse(o) \/ DropScope(o,2*o-1,TRUE) \/ ReleaseScope(o,2*o-1,TRUE)
 \/ EnterScope(o,2*o-1,FALSE) \/ EnterScope(o,2*o,FALSE)
 \/ ScopeDenied(o,2*o-1) \/ ScopeDenied(o,2*o) \/ UseScopes(o)
 \/ DropScope(o,2*o,FALSE) \/ ReleaseScope(o,2*o,FALSE)
 \/ (w[o].active \notin LeakAt /\ DropScope(o,2*o-1,FALSE)) \/ ReleaseScope(o,2*o-1,FALSE)
 \/ KeepScope(o) \/ EventDrop(o) \/ Finish(o)

OrphanDrop(s) == /\ orphan[s] /\ scopeRoot[s] /\ w[ScopeOwner(s)].active=0
 /\ scopeRoot'=[scopeRoot EXCEPT ![s]=FALSE] /\ scopeFrame'=[scopeFrame EXCEPT ![s]=FALSE]
 /\ UNCHANGED <<admission,worker,loan,extra,grant,borrower,scopeLive,released,orphan,peer,lock,closing,clean>>
OrphanRelease(s) == LET o==ScopeOwner(s) ls==[loan EXCEPT ![s]=0] nc==RequiredWith(o,claims,w[o].retained,ls) IN
 /\ orphan[s] /\ ~scopeRoot[s] /\ lock=0
 /\ loan'=ls /\ extra'=[extra EXCEPT ![s]=0] /\ grant'=[grant EXCEPT ![s]=0]
 /\ scopeLive'=[scopeLive EXCEPT ![s]=FALSE] /\ released'=[released EXCEPT ![s]=TRUE]
 /\ orphan'=[orphan EXCEPT ![s]=FALSE] /\ cap'=[cap EXCEPT ![o]=nc]
 /\ charged'=charged-extra[s]+nc-cap[o]
 /\ UNCHANGED <<a,accepted,rejected,registered,claims,claimOwner,tokenOf,tokenLive,sourceLease,sourceRoot,encodingRoot,eventRoot,worker,borrower,scopeRoot,scopeFrame,peer,lock,closing,clean>>
PeerAcquire == /\ peerPc \in {"request","release"} /\ Acquire(PeerId)
PeerEnter == /\ lock=PeerId /\ peerPc="request"
 /\ (IF charged+PeerSize<=Limit
    THEN /\ peerExtra'=PeerSize /\ charged'=charged+PeerSize /\ peerPc'="use" /\ UNCHANGED peerDenied
    ELSE /\ peerPc'="done" /\ peerDenied'=TRUE /\ UNCHANGED <<peerExtra,charged>>)
 /\ lock'=0
 /\ UNCHANGED <<a,accepted,rejected,registered,claims,claimOwner,tokenOf,tokenLive,cap,sourceLease,sourceRoot,encodingRoot,eventRoot,worker,scopes,peerLoan,closing,clean>>
PeerUse == /\ peerPc="use" /\ peerPc'="release"
 /\ UNCHANGED <<admission,worker,scopes,peerExtra,peerLoan,peerDenied,lock,closing,clean>>
PeerRelease == /\ lock=PeerId /\ peerPc="release" /\ charged'=charged-peerExtra
 /\ peerExtra'=0 /\ peerPc'="done" /\ lock'=0
 /\ UNCHANGED <<a,accepted,rejected,registered,claims,claimOwner,tokenOf,tokenLive,cap,sourceLease,sourceRoot,encodingRoot,eventRoot,worker,scopes,peerLoan,peerDenied,closing,clean>>
PeerStep == PeerAcquire \/ PeerEnter \/ PeerUse \/ PeerRelease
Close == /\ ~closing /\ (CloseEarly \/ a.pc="done") /\ lock=0 /\ closing'=TRUE
 /\ UNCHANGED <<admission,worker,scopes,peer,lock,clean>>
PublishClean == /\ Terminated /\ ~clean /\ lock=0
 /\ charged=Base /\ failed={} /\ rejected={} /\ ~InitFail /\ ~Manual
 /\ clean'=TRUE /\ UNCHANGED <<admission,worker,scopes,peer,lock,closing>>
Next == AdmissionStep \/ (\E o \in O:WorkerStep(o)) \/ PeerStep
     \/ (\E s \in S:OrphanDrop(s) \/ OrphanRelease(s)) \/ Close \/ PublishClean
     \/ (Terminated /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(AdmissionStep) /\ (\A o \in O:WF_vars(WorkerStep(o)))
 /\ WF_vars(PeerStep) /\ (\A s \in S:WF_vars(OrphanDrop(s) \/ OrphanRelease(s))) /\ WF_vars(Close) /\ WF_vars(PublishClean)

TypeOK == /\ Owners \in {1,2} /\ Events \in 0..3
 /\ DOMAIN w=O /\ DOMAIN claims=E /\ DOMAIN cap=O /\ DOMAIN tokenOf=E
 /\ charged \in Nat /\ lock \in 0..(Owners+2)
 /\ \A o \in O: cap[o] \in Nat /\ w[o].active \in 0..Events /\ w[o].retained \in Nat
 /\ \A e \in E: claims[e] \in Nat /\ tokenOf[e] \in E
 /\ \A s \in S: loan[s] \in Nat /\ extra[s] \in Nat /\ grant[s] \in Nat
BudgetSafe == charged<=Limit /\ charged=Base+a.enc+SourceTotal+CapTotal+ExtraTotal+peerExtra
CapacitySafe == \A o \in O: cap[o]=Required(o)
AcceptedPeak == \A e \in registered:
 claims[tokenOf[e]] >= (IF w[Owner(e)].active=e /\ w[Owner(e)].phase="write" THEN Kept(e) ELSE Need(e))
TokenOwned == /\ registered \subseteq AcceptedSet \ DoneSet
 /\ Cardinality({tokenOf[e]: e \in registered})=Cardinality(registered)
 /\ \A e \in registered: tokenOf[e] \in tokenLive /\ claimOwner[tokenOf[e]]=Owner(e)
OwnerIsolation == peerLoan=0 /\ \A s \in S: loan[s]>0 => borrower[s]=ScopeOwner(s)
LoanBacked == /\ \A o \in O: w[o].retained+Borrowed(o)<=cap[o]
 /\ \A s \in S: scopeLive[s] => loan[s]+extra[s]=grant[s]
NoDecodeLoan == \A o \in O: w[o].phase="decode" => Borrowed(o)=0
OrderOnce == /\ Cardinality(AcceptedSet)=Len(accepted)
 /\ \A o \in O: completed[o] \o ActiveSeq(o) \o queues[o]=Admitted(o)
 /\ DoneSet \cap rejected={} /\ AcceptedSet \cap rejected={}
FailureIdentity == failed \subseteq AcceptedSet /\ \A e \in failed: failureKey[e]=e
CleanupBeforeRefund == \A e \in DoneSet \cup rejected:
 ~sourceRoot[e] /\ ~encodingRoot[e] /\ ~eventRoot[e] /\ ~decodedRoot[e] /\ ~eventFrame[e]
NoEscape == \A s \in S: released[s] => ~scopeRoot[s] /\ ~scopeFrame[s]
NoPhantomClean == clean => /\ charged=Base /\ registered={} /\ tokenLive={}
 /\ \A o \in O: cap[o]=0 /\ w[o].active=0 /\ w[o].retained=0 /\ Borrowed(o)=0
 /\ DoneSet=AcceptedSet /\ failed={} /\ rejected={} /\ AllContentsGone
NoLateDenial == lateDenied={}
Progress == <>Terminated /\ ((~InitFail /\ ~Manual) => <>(DoneSet=AcceptedSet /\ a.pc="done"))

FullCapacityHash == charged=Limit /\ \E o \in O:w[o].pc="initUse" /\ loan[2*o-1]>0
ConcurrentDecodes == Cardinality({o \in O:w[o].phase="decode"})=2
PeakReplaced == \E o \in O:w[o].phase="write" /\ cap[o]>w[o].retained /\ Len(queues[o])>0
NestedLoan == \E o \in O:scopeLive[2*o-1] /\ scopeLive[2*o] /\ Borrowed(o)>0
ExceptionalFrame == \E s \in S:scopeFrame[s] /\ loan[s]>0
LoanOutlivesEvent == \E o \in O:w[o].active=0 /\ Borrowed(o)>0 /\ (\E s \in Scopes(o):orphan[s])
PeerRefused == peerDenied /\ CapTotal>0
ClosedPreparation == closing /\ a.pc \in {"preflight","reserve","encode","commit"}
RejectedPreparation == rejected#{}
InitializationBacklog == InitFail /\ \E o \in O:w[o].pc="stopped" /\ Len(queues[o])>0
AllFailed == failed#{} /\ failed=AcceptedSet /\ DoneSet=AcceptedSet
CleanReached == clean
PendingFull == a.pc="idle" /\ a.next<=Events /\ Pending>=SlotLimit
CommitRefusal == a.pc="commit" /\ charged-a.enc+Payload(a.next)+Max({0,Need(a.next)-cap[Owner(a.next)]})>Limit
=============================================================================

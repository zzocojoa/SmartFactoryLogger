import Model.TemperatureReceiptOrderCongruence

/-!
Receipt/token envelope projected from `tla/TemperatureOutputHandover.tla`,
SHA256 a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1,
for the healthy constants of the original direct5 run. Relates to the
CandidateDomain conditions of the scratch `HealthyReceiptView.tla`.

IDs 0..4 encode original caps 1,3,5,7,9. IDs 5 and 6 encode StopRecord and
SummaryRecord. The assigned registry is independent of the token map: original
caps are represented by e.published and each control by the append that first
sets its token. The domains exclude recovery caps, by the separate healthy
source invariant. Init corresponds to lines 157–178. Publish and its two
control append siblings update the selected token and append to pending
(277–291, 392–412), and only data appends to FIFO and expectedOrder. ACK uses
the original actual SelectSeq batch and independent expectedOrder (346–357).
FlushSuccess uses the head record token, never an arbitrary chosen number
(371–377). TLA sets are represented by membership of duplicate-free lists.

Preconditions for the projected transitions are explicit: each append is fresh,
the record kind is one of the seven healthy IDs, and a successful flush has
nonempty pending. Source actor availability, file owner IDs, early refusal,
control append ordering, and publisher PC guards are not represented. These
may further restrict traces. FlushFailure is excluded by the healthy flags;
other source steps must frame this projection. This is a mathematical local
invariant over finite traces of these actions. It is not a mechanized TLA-to-Lean
refinement, whole-model equivalence, product liveness or a Python proof.
-/

namespace TemperatureReceiptEnvelope

open TemperatureReceiptOrderCongruence

abbrev RecordId := Fin 7

def IsData (id : RecordId) : Prop := id.val < 5
instance (id : RecordId) : Decidable (IsData id) := inferInstanceAs (Decidable (id.val < 5))

structure Tokens where
  assigned : List RecordId
  token : RecordId → Nat
  pending : List RecordId
  committed : Nat
  tail : Nat
  next : Nat
  tailUsed : Nat
  sealed : Bool

structure Receipts where
  fifo : List RecordId
  expected : List RecordId
  acked : List RecordId
  sticky : Bool

structure State where
  tokens : Tokens
  receipts : Receipts

def Init : State := ⟨⟨[], fun _ => 0, [], 0, 0, 1, 0, false⟩, ⟨[], [], [], true⟩⟩

def NewSegment (s : Tokens) : Bool := s.pending.isEmpty || decide (1000 ≤ s.tailUsed) || s.sealed

def AppendToken (s : Tokens) : Nat := if NewSegment s then s.next else s.tail

def AppendTokens (s : Tokens) (id : RecordId) : Tokens :=
  { s with
    assigned := s.assigned ++ [id]
    token := fun c => if c = id then AppendToken s else s.token c
    pending := s.pending ++ [id]
    tail := AppendToken s
    next := if NewSegment s then s.next + 1 else s.next
    tailUsed := if NewSegment s then 1 else s.tailUsed + 1
    sealed := false }

def AppendRecord (s : State) (id : RecordId) : State :=
  { tokens := AppendTokens s.tokens id
    receipts := if IsData id then
      {s.receipts with
        fifo := s.receipts.fifo ++ [id]
        expected := ReceiptExpectedAppend s.receipts.expected id}
      else s.receipts }

def Acknowledge (s : State) : State :=
  let klass := Classified s.tokens.token s.tokens.committed
  let batch := ReceiptActualAckBatch s.receipts.fifo klass
  { s with receipts := {
    fifo := RetainedAfterAck s.receipts.fifo klass
    expected := ReceiptPendingAfter s.receipts.expected batch
    acked := s.receipts.acked ++ batch
    sticky := ReceiptChecked s.receipts.sticky s.receipts.expected batch } }

def FlushTokens (s : Tokens) : Tokens :=
  match FlushSuccess s.pending s.token with
  | none => s
  | some (pending, committed) =>
    { s with pending := pending, committed := committed, sealed := s.sealed || committed == s.tail }

def Flush (s : State) : State := {s with tokens := FlushTokens s.tokens}

inductive Step : State → State → Prop where
  | publish (s : State) (id : RecordId) (isData : IsData id) (fresh : id ∉ s.tokens.assigned) :
      Step s (AppendRecord s id)
  | stop (s : State) (fresh : (5 : RecordId) ∉ s.tokens.assigned) : Step s (AppendRecord s 5)
  | summary (s : State) (fresh : (6 : RecordId) ∉ s.tokens.assigned) : Step s (AppendRecord s 6)
  | ack (s : State) : Step s (Acknowledge s)
  | flush (s : State) (pending : s.tokens.pending ≠ []) : Step s (Flush s)
  | frame (s : State) : Step s s

structure TokenEnvelope (s : Tokens) : Prop where
  assignedUnique : s.assigned.Nodup
  assignedPositive : ∀ id, id ∈ s.assigned ↔ 0 < s.token id
  pendingUnique : s.pending.Nodup
  pendingExact : ∀ id, id ∈ s.pending ↔ s.committed < s.token id
  tokenBound : ∀ id, s.token id ≤ s.tail
  nextContiguous : s.next = s.tail + 1
  tailBudget : s.tail ≤ s.assigned.length
  emptyTail : s.pending = [] → s.tail = s.committed
  activeTail : s.pending ≠ [] →
    s.tail = s.committed + 1 ∧ s.tailUsed = s.pending.length ∧ s.sealed = false

structure ReceiptEnvelope (s : State) : Prop where
  fifoUnique : s.receipts.fifo.Nodup
  ackedUnique : s.receipts.acked.Nodup
  disjoint : ∀ id ∈ s.receipts.fifo, id ∉ s.receipts.acked
  registered : ∀ id, id ∈ s.receipts.fifo ∨ id ∈ s.receipts.acked → IsData id ∧ id ∈ s.tokens.assigned
  ackedCommitted : ∀ id ∈ s.receipts.acked, s.tokens.token id ≤ s.tokens.committed
  order : s.receipts.expected = s.receipts.fifo
  sticky : s.receipts.sticky = true
  prefixOrdered : PrefixPartition (Classified s.tokens.token s.tokens.committed) s.receipts.fifo
  accounted : ∀ id ∈ s.tokens.assigned, IsData id → id ∈ s.receipts.fifo ∨ id ∈ s.receipts.acked

structure Envelope (s : State) : Prop where
  tokens : TokenEnvelope s.tokens
  receipts : ReceiptEnvelope s

def signature (s : State) : List Nat :=
  let seq := fun (ids : List RecordId) => ids.length :: ids.map Fin.val
  [s.tokens.committed, s.tokens.tail, s.tokens.next, s.tokens.tailUsed, s.tokens.sealed.toNat,
   s.receipts.sticky.toNat] ++ (List.finRange 7).map s.tokens.token ++ seq s.tokens.assigned ++
  seq s.tokens.pending ++ seq s.receipts.fifo ++ seq s.receipts.expected ++ seq s.receipts.acked

def successors (s : State) : List State :=
  (([0,1,5,6] : List RecordId).filterMap fun id => if id ∈ s.tokens.assigned then none else some (AppendRecord s id)) ++
  [Acknowledge s] ++ (if s.tokens.pending.isEmpty then [] else [Flush s])

def reachable : Nat → List State
  | 0 => [Init]
  | depth + 1 =>
    let old := reachable depth
    let seed := old.foldl (fun (acc : Std.HashMap (List Nat) State) s => acc.insert (signature s) s) {}
    (old.foldl (fun acc s => (successors s).foldl (fun m t => m.insert (signature t) t) acc) seed).toList.map Prod.snd

def executableCheck (s : State) : Bool :=
  let t := s.tokens
  let r := s.receipts
  let p := Classified t.token t.committed
  let ids := List.finRange 7
  decide (t.assigned.Nodup ∧ t.pending.Nodup ∧ r.fifo.Nodup ∧ r.acked.Nodup) &&
    ids.all (fun id => decide ((id ∈ t.assigned ↔ 0 < t.token id) ∧
      (id ∈ t.pending ↔ t.committed < t.token id) ∧ t.token id ≤ t.tail)) &&
    decide (t.next = t.tail + 1 ∧ t.tail ≤ t.assigned.length ∧ t.assigned.length ≤ 7 ∧ r.fifo.length ≤ 5) &&
    (if t.pending.isEmpty then decide (t.tail = t.committed)
     else decide (t.tail = t.committed + 1 ∧ t.tailUsed = t.pending.length ∧ t.sealed = false)) &&
    (r.expected == r.fifo) && r.sticky && ((r.fifo.filter p ++ r.fifo.filter (fun id => !p id)) == r.fifo) &&
    r.acked.all (fun id => p id && decide (id ∉ r.fifo)) &&
    ids.all (fun id => decide (id ∈ r.fifo ∨ id ∈ r.acked) == decide (IsData id ∧ id ∈ t.assigned))

def boundary : State := ([0,1,2,3,4,5,6] : List RecordId).foldl AppendRecord Init

#guard (reachable 8).all executableCheck
#guard (reachable 8).any fun s => s.tokens.committed == 2 && s.tokens.pending.isEmpty && s.receipts.acked.length == 2
#guard (reachable 8).any fun s => s.tokens.committed == 1 && s.tokens.pending.length == 2 && s.receipts.fifo.length == 2
#guard boundary.tokens.pending.length == 7 && boundary.receipts.fifo.length == 5 && executableCheck boundary
#guard executableCheck (Acknowledge (Flush boundary)) && (Acknowledge (Flush boundary)).receipts.acked.length == 5
#eval (reachable 8).length
#eval [signature Init, signature boundary, signature (Flush boundary), signature (Acknowledge (Flush boundary))]

theorem initial_envelope : Envelope Init := by
  constructor
  · constructor <;> simp [Init]
  · constructor <;> simp [Init, PrefixPartition]
    exact ⟨[], [], by simp⟩

private theorem universe_bound {n : Nat} {ids : List (Fin n)} (unique : ids.Nodup) : ids.length ≤ n := by
  have sub : ids ⊆ List.finRange n := fun {_} _ => List.mem_finRange _
  simpa using unique.length_le_of_subset sub

private theorem pending_assigned {s : Tokens} (healthy : TokenEnvelope s) : s.pending ⊆ s.assigned := by
  intro id pending
  have late := (healthy.pendingExact id).1 pending
  exact (healthy.assignedPositive id).2 (by omega)

private theorem pending_bound {s : Tokens} (healthy : TokenEnvelope s) : s.pending.length ≤ 7 :=
  universe_bound healthy.pendingUnique

private theorem append_singleton_unique {ids : List RecordId} {id : RecordId}
    (unique : ids.Nodup) (fresh : id ∉ ids) : (ids ++ [id]).Nodup := by
  apply List.nodup_append.mpr
  refine ⟨unique, by simp, fun item member candidate singleton same => ?_⟩
  exact fresh ((same.trans (List.mem_singleton.mp singleton)) ▸ member)

private theorem new_segment_matches_empty {s : Tokens} (healthy : TokenEnvelope s) :
    NewSegment s = s.pending.isEmpty := by
  cases pending : s.pending with
  | nil => simp [NewSegment, pending]
  | cons first rest =>
    obtain ⟨_, used, sealed⟩ := healthy.activeTail (by simp [pending])
    have budget := pending_bound healthy
    have notFull : ¬1000 ≤ s.tailUsed := by omega
    simp [NewSegment, pending, notFull, sealed]

private theorem append_fields {s : Tokens} (healthy : TokenEnvelope s) (id : RecordId) :
    (AppendTokens s id).tail = s.committed + 1 ∧
    (AppendTokens s id).next = (AppendTokens s id).tail + 1 ∧
    (AppendTokens s id).tailUsed = (AppendTokens s id).pending.length ∧
    (AppendTokens s id).tail ≤ (AppendTokens s id).assigned.length ∧
    s.tail ≤ (AppendTokens s id).tail := by
  have new := new_segment_matches_empty healthy
  have budget := healthy.tailBudget
  cases pending : s.pending with
  | nil =>
    have tail := healthy.emptyTail pending
    simp [AppendTokens, AppendToken, new, pending, healthy.nextContiguous, tail] <;> omega
  | cons first rest =>
    obtain ⟨tail, used, _⟩ := healthy.activeTail (by simp [pending])
    simp [AppendTokens, AppendToken, new, pending, healthy.nextContiguous, tail, used] <;> omega

theorem append_token_envelope {s : Tokens} (healthy : TokenEnvelope s) (id : RecordId)
    (fresh : id ∉ s.assigned) : TokenEnvelope (AppendTokens s id) := by
  obtain ⟨tail, next, used, budget, tailGrows⟩ := append_fields healthy id
  have appendedToken : AppendToken s = s.committed + 1 := tail
  have freshPending : id ∉ s.pending := fun membership => fresh (pending_assigned healthy membership)
  constructor
  · exact append_singleton_unique healthy.assignedUnique fresh
  · intro cap
    by_cases same : cap = id
    · subst cap
      simp [AppendTokens, appendedToken]
    · simp [AppendTokens, same, healthy.assignedPositive cap]
  · exact append_singleton_unique healthy.pendingUnique freshPending
  · intro cap
    by_cases same : cap = id
    · subst cap
      simp [AppendTokens, appendedToken]
    · simp [AppendTokens, same, healthy.pendingExact cap]
  · intro cap
    by_cases same : cap = id
    · subst cap
      simp [AppendTokens]
    · have old := healthy.tokenBound cap
      exact (by simpa [AppendTokens, same] using Nat.le_trans old tailGrows)
  · exact next
  · exact budget
  · intro empty
    have present : id ∈ (AppendTokens s id).pending := by simp [AppendTokens]
    simp [empty] at present
  · intro _
    exact ⟨tail, used, rfl⟩

private theorem pending_uses_tail {s : Tokens} (healthy : TokenEnvelope s) (nonempty : s.pending ≠ []) :
    ∀ id ∈ s.pending, s.token id = s.tail := by
  intro id member
  have late := (healthy.pendingExact id).1 member
  have upper := healthy.tokenBound id
  have tail := (healthy.activeTail nonempty).1
  omega

private theorem flush_shape {s : Tokens} (healthy : TokenEnvelope s) (nonempty : s.pending ≠ []) :
    FlushTokens s = {s with pending := [], committed := s.tail, sealed := true} := by
  have tail := (healthy.activeTail nonempty).1
  have result := flush_homogeneous s.pending s.token s.committed s.tail nonempty
    (pending_uses_tail healthy nonempty) (by omega)
  simp [FlushTokens, result.1]

theorem flush_token_envelope {s : Tokens} (healthy : TokenEnvelope s) (nonempty : s.pending ≠ []) :
    TokenEnvelope (FlushTokens s) := by
  rw [flush_shape healthy nonempty]
  constructor
  · exact healthy.assignedUnique
  · exact healthy.assignedPositive
  · simp
  · intro id
    simp [Nat.not_lt_of_ge (healthy.tokenBound id)]
  · exact healthy.tokenBound
  · exact healthy.nextContiguous
  · exact healthy.tailBudget
  · intro _
    rfl
  · simp

private theorem transfer_prefix {classified other : RecordId → Bool} {fifo : List RecordId}
    (partition : PrefixPartition classified fifo) (same : ∀ id ∈ fifo, classified id = other id) :
    PrefixPartition other fifo := by
  obtain ⟨ready, waiting, shape, readyYes, waitingNo⟩ := partition
  refine ⟨ready, waiting, shape, ?_, ?_⟩
  · intro id member
    have inFifo : id ∈ fifo := shape.symm ▸ List.mem_append_left _ member
    exact (same id inFifo).symm.trans (readyYes id member)
  · intro id member
    have inFifo : id ∈ fifo := shape.symm ▸ List.mem_append_right _ member
    exact (same id inFifo).symm.trans (waitingNo id member)

private theorem append_receipt_envelope {s : State} (healthy : Envelope s) (id : RecordId)
    (fresh : id ∉ s.tokens.assigned) : ReceiptEnvelope (AppendRecord s id) := by
  let oldClass := Classified s.tokens.token s.tokens.committed
  let newClass := Classified (AppendTokens s.tokens id).token s.tokens.committed
  have unchanged (cap : RecordId) (existing : cap ∈ s.receipts.fifo ∨ cap ∈ s.receipts.acked) :
      (AppendTokens s.tokens id).token cap = s.tokens.token cap := by
    have distinct : cap ≠ id := fun same => fresh (same ▸ (healthy.receipts.registered cap existing).2)
    simp [AppendTokens, distinct]
  have stable (cap : RecordId) (existing : cap ∈ s.receipts.fifo) : newClass cap = oldClass cap := by
    simp [newClass, oldClass, Classified, unchanged cap (Or.inl existing)]
  have unchangedRegistered (cap : RecordId) (existing : cap ∈ s.receipts.fifo ∨ cap ∈ s.receipts.acked) :
      IsData cap ∧ cap ∈ (AppendTokens s.tokens id).assigned := by
    obtain ⟨isData, member⟩ := healthy.receipts.registered cap existing
    exact ⟨isData, List.mem_append_left _ member⟩
  have unchangedAcked (cap : RecordId) (member : cap ∈ s.receipts.acked) :
      (AppendTokens s.tokens id).token cap ≤ s.tokens.committed := by
    rw [unchanged cap (Or.inr member)]
    exact healthy.receipts.ackedCommitted cap member
  by_cases data : IsData id
  · have newFresh : id ∉ s.receipts.fifo := fun member => fresh (healthy.receipts.registered id (Or.inl member)).2
    have appended : AppendToken s.tokens = s.tokens.committed + 1 := (append_fields healthy.tokens id).1
    have newPending : newClass id = false := by simp [newClass, Classified, AppendTokens, appended]
    obtain ⟨updatedOrder, unique, partition, _⟩ := append_preserves_prefix s.receipts.fifo s.receipts.expected
      oldClass newClass id healthy.receipts.order healthy.receipts.fifoUnique healthy.receipts.prefixOrdered
      newFresh newPending stable
    simp only [AppendRecord, ite_eq_left data]
    constructor
    · exact unique
    · exact healthy.receipts.ackedUnique
    · intro cap member
      rcases List.mem_append.mp member with existing | added
      · exact healthy.receipts.disjoint cap existing
      · have same := List.mem_singleton.mp added
        intro acked
        exact fresh (same ▸ (healthy.receipts.registered cap (Or.inr acked)).2)
    · intro cap existing
      rcases existing with queued | acked
      · rcases List.mem_append.mp queued with previous | added
        · exact unchangedRegistered cap (Or.inl previous)
        · have same := List.mem_singleton.mp added
          subst cap
          exact ⟨data, List.mem_append_right _ (by simp)⟩
      · exact unchangedRegistered cap (Or.inr acked)
    · exact unchangedAcked
    · exact updatedOrder
    · exact healthy.receipts.sticky
    · exact partition
    · intro cap member isData
      rcases List.mem_append.mp member with previous | added
      · rcases healthy.receipts.accounted cap previous isData with queued | acked
        · exact Or.inl (List.mem_append_left _ queued)
        · exact Or.inr acked
      · exact Or.inl (List.mem_append_right _ added)
  · simp only [AppendRecord, ite_eq_right data]
    refine ⟨healthy.receipts.fifoUnique, healthy.receipts.ackedUnique, healthy.receipts.disjoint,
      unchangedRegistered, unchangedAcked, healthy.receipts.order, healthy.receipts.sticky,
      transfer_prefix healthy.receipts.prefixOrdered (fun cap existing => (stable cap existing).symm), ?_⟩
    intro cap member isData
    rcases List.mem_append.mp member with previous | added
    · exact healthy.receipts.accounted cap previous isData
    · exact False.elim (data (List.mem_singleton.mp added ▸ isData))

private theorem ack_receipt_envelope {s : State} (healthy : ReceiptEnvelope s) :
    ReceiptEnvelope (Acknowledge s) := by
  let klass := Classified s.tokens.token s.tokens.committed
  let batch := ReceiptActualAckBatch s.receipts.fifo klass
  let retained := RetainedAfterAck s.receipts.fifo klass
  have selectedIff (cap : RecordId) : cap ∈ batch ↔ cap ∈ s.receipts.fifo ∧ klass cap = true := by
    unfold batch ReceiptActualAckBatch
    rw [List.mem_filter]
    constructor
    · intro h
      exact ⟨h.1, by simpa [Ackable, h.1] using h.2⟩
    · intro h
      exact ⟨h.1, by simp [Ackable, h.1, h.2]⟩
  have selected (cap : RecordId) (member : cap ∈ batch) : cap ∈ s.receipts.fifo ∧ klass cap = true :=
    (selectedIff cap).1 member
  have batchUnique : batch.Nodup := List.Nodup.sublist List.filter_sublist healthy.fifoUnique
  obtain ⟨_, check, updatedOrder, retainedUnique, retainedMem⟩ := ack_prefix_congruence
    s.receipts.fifo s.receipts.expected klass healthy.order healthy.fifoUnique healthy.prefixOrdered
  have newAckedUnique : (s.receipts.acked ++ batch).Nodup := by
    refine List.nodup_append.mpr ⟨healthy.ackedUnique, batchUnique, fun x old y selectedY same => ?_⟩
    exact healthy.disjoint y (selected y selectedY).1 (same ▸ old)
  have retainedFalse (cap : RecordId) (member : cap ∈ retained) : klass cap = false :=
    ((retainedMem cap).1 member).2
  constructor
  · exact retainedUnique
  · exact newAckedUnique
  · intro cap member acked
    change cap ∈ s.receipts.acked ++ batch at acked
    rcases List.mem_append.mp acked with prior | justAcked
    · exact healthy.disjoint cap ((retainedMem cap).1 member).1 prior
    · have a := (selected cap justAcked).2
      rw [retainedFalse cap member] at a
      contradiction
  · intro cap member
    change cap ∈ retained ∨ cap ∈ s.receipts.acked ++ batch at member
    rcases member with kept | acked
    · exact healthy.registered cap (Or.inl ((retainedMem cap).1 kept).1)
    · rcases List.mem_append.mp acked with prior | justAcked
      · exact healthy.registered cap (Or.inr prior)
      · exact healthy.registered cap (Or.inl (selected cap justAcked).1)
  · intro cap member
    change cap ∈ s.receipts.acked ++ batch at member
    rcases List.mem_append.mp member with prior | justAcked
    · exact healthy.ackedCommitted cap prior
    · exact of_decide_eq_true (selected cap justAcked).2
  · exact updatedOrder
  · simpa [Acknowledge, healthy.sticky] using check
  · exact ⟨[], retained, rfl, by simp, retainedFalse⟩
  · intro cap member isData
    rcases healthy.accounted cap member isData with earlierFIFO | earlierACK
    · cases isCommitted : klass cap with
      | false => exact Or.inl ((retainedMem cap).2 ⟨earlierFIFO, isCommitted⟩)
      | true => exact Or.inr (List.mem_append_right _ ((selectedIff cap).2 ⟨earlierFIFO, isCommitted⟩))
    · exact Or.inr (List.mem_append_left _ earlierACK)

private theorem flush_receipt_envelope {s : State} (healthy : Envelope s) (nonempty : s.tokens.pending ≠ []) :
    ReceiptEnvelope (Flush s) := by
  have contiguous := (healthy.tokens.activeTail nonempty).1
  have forward : s.tokens.committed < s.tokens.tail := by omega
  have allYes := flush_covers_uncommitted_fifo s.receipts.fifo s.tokens.pending s.tokens.token s.tokens.committed
    s.tokens.tail (pending_uses_tail healthy.tokens nonempty) forward
    (fun cap _ later => (healthy.tokens.pendingExact cap).2 later)
  simp only [Flush, flush_shape healthy.tokens nonempty]
  refine ⟨healthy.receipts.fifoUnique, healthy.receipts.ackedUnique, healthy.receipts.disjoint,
    healthy.receipts.registered, ?_, healthy.receipts.order, healthy.receipts.sticky, ?_, healthy.receipts.accounted⟩
  · intro cap member
    exact Nat.le_trans (healthy.receipts.ackedCommitted cap member) (Nat.le_of_lt forward)
  · exact ⟨s.receipts.fifo, [], by simp, allYes, by simp⟩

theorem step_preserves_envelope {s t : State} (step : Step s t) (healthy : Envelope s) : Envelope t := by
  cases step with
  | publish id _ fresh => exact ⟨append_token_envelope healthy.tokens id fresh, append_receipt_envelope healthy id fresh⟩
  | stop fresh => exact ⟨append_token_envelope healthy.tokens 5 fresh, append_receipt_envelope healthy 5 fresh⟩
  | summary fresh => exact ⟨append_token_envelope healthy.tokens 6 fresh, append_receipt_envelope healthy 6 fresh⟩
  | ack => exact ⟨healthy.tokens, ack_receipt_envelope healthy.receipts⟩
  | flush nonempty => exact ⟨flush_token_envelope healthy.tokens nonempty, flush_receipt_envelope healthy nonempty⟩
  | frame => exact healthy

theorem acked_grows {s t : State} (step : Step s t) : s.receipts.acked ⊆ t.receipts.acked := by
  cases step
  case publish => unfold AppendRecord; split <;> exact fun {_} member => member
  case stop => exact fun {_} member => member
  case summary => exact fun {_} member => member
  case ack => exact fun {_} member => List.mem_append_left _ member
  case flush => exact fun {_} member => member
  case frame => exact fun {_} member => member

theorem finite_trace_envelope (run : Nat → State) (init : run 0 = Init)
    (step : ∀ n, Step (run n) (run (n + 1))) (n : Nat) : Envelope (run n) := by
  induction n with
  | zero => rw [init]; exact initial_envelope
  | succ n ih => exact step_preserves_envelope (step n) ih

theorem records_and_fifo_bounded {s : State} (healthy : Envelope s) :
    s.tokens.assigned.length ≤ 7 ∧ s.tokens.pending.length ≤ 7 ∧ s.receipts.fifo.length ≤ 5 := by
  refine ⟨universe_bound healthy.tokens.assignedUnique, pending_bound healthy.tokens, ?_⟩
  let dataRecords := (List.finRange 7).filter fun id => decide (IsData id)
  have contained : s.receipts.fifo ⊆ dataRecords := by
    intro id member
    exact List.mem_filter.mpr ⟨List.mem_finRange id, decide_eq_true ((healthy.receipts.registered id (Or.inl member)).1)⟩
  have inequality := healthy.receipts.fifoUnique.length_le_of_subset contained
  have dataLength : dataRecords.length = 5 := by decide
  simpa [dataLength] using inequality

end TemperatureReceiptEnvelope

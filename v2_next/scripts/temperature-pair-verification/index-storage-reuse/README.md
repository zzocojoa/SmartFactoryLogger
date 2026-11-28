# Experimental page-buffer reuse candidate

This is an unadopted verifier-only candidate. It does not replace the R4 overlay,
the TLC JAR, application code, any full-model contract, or prior evidence.

The original selected 256MiB/32-channel implementation allocates an 8192-byte
buffer for each cache miss. A controlled fixed-cache trial reproduced its native
commit-cap stop after 18 of 64 requested scans. The 256MiB live payload count is
not a bound on uncollected Java objects or committed heap. This reproduction
does not establish the allocation source of the earlier full-model failure.

The candidate transfers the flushed victim's buffer directly to its replacement
under the existing Shared monitor. Below capacity it allocates as before. It
does not introduce a retained free pool. Retirement and flushAndClear keep their
original behavior. Cache geometry, slot mapping, signed-long encoding, LRU order,
complete IO, fatal IO handling, table/alias classes and JVM limits are unchanged.

## Verification targets and risk

| Target | Source and scope | Property and extra value |
| --- | --- | --- |
| IndexBufferTransfer (TLA+) | BoundedIndexStorage.java:78–90, 168–213; callers serialized by Shared.word monitor; cache slots and one in-flight replacement own distinct buffers; IO failure terminates | Dirty data reaches disk before rebinding, a removed buffer has one owner, a successful read exposes only a completely loaded new page, bounds and terminal behavior hold across the modeled cache events. Small model checks event combinations beyond a single runtime trace. |
| Existing arithmetic and coherence proofs | Existing BoundedIndexGeometry / BoundedIndexCache / SelectedCacheCapacity models and native differential checks | Reuse does not change arithmetic or the successful-IO coherence abstraction; their prior verdicts are not a proof of this new source. Recheck source correspondence and affected runtime vectors before adoption. |

There are no condition-variable waits or unlocked handovers in this change. A
page never escapes Shared. ByteBuffer position and limit are reset before a
complete read of the new page's valid prefix. Bytes outside a partial page are
not addressable through Store.check. OOM/native/filesystem behavior and whole
TLC correctness remain outside the small protocol model.

Observable success requires reduced allocation in the identical fixed trial,
matching independently read raw store bytes, original cache/channel limits and
empty final ownership. Runtime and reader exit codes, actual OS peak RAM/commit,
elapsed time and GC counters must be retained. An incomplete baseline is reported
as incomplete and compared only over an equal completed prefix.

Before a full-model contract can use this candidate, its native API/alias/IO-fatal
checks, differential model cases, mutations, formal target and source/class
correspondence must pass. The original full state spaces, invariants, temporal
properties and memory protection limits remain mandatory. Minimum full-run RAM
is NOT_VERIFIED until the required full conditions finish.

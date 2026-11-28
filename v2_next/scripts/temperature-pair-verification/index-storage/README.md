# Experimental TLC index storage

This is a verifier-only overlay for the pinned TLC JAR with SHA256
`936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`
(actual banner TLC 2.19 / revision `5a47802`). It is not product runtime code,
an upstream TLC release, or a replacement for the frozen full-r6 verifier.

The real temperature model uses **TableauNodePtrTable / TableauDiskGraph**.
The ordinary NodePtrTable prototype alone did not affect that workload.

Large tableau directories and array records use run-local disk files. Tables
with at most 4,095 directory slots retain the original in-memory representation
to avoid a separate 4MiB file for every tiny SCC. Growth preserves physical slot
order and live array identities. Append allocates a distinct record, so an old
array alias cannot overwrite the appended record. The pinned reverse-path
subclass has an explicit persist hook after its predecessor tableau-index write.

Resource controls:

- `BoundedIndexStorage`: 8,192 pages × 8,192 bytes = **64MiB page payload**, shared
  across all tables; eight open channels; separate 1MiB zero-fill scratch.
- `TableauRecordStorage`: at most 4,096 strong cached arrays / 1MiB accounted
  array bytes, plus at most 262,144 weak alias entries. Metadata is additional
  RAM; neither number is a total JVM RSS limit. At the alias ceiling, request GC,
  remove only demonstrably dead aliases, then fail if live aliases still fill it.
- Arena records are append-only, in 4MiB disk chunks. One record must contain
  2..1,048,575 ints. Chunk descriptors and files remain for the owned run; overall
  disk/time/RAM guards are still required. This is not a constant total-disk claim.
- New files require an explicit existing absolute
  `-Dsfl.index.storageRoot=<new owned run directory>`; there is no fallback path,
  reuse of an old index, or overwrite of the original JAR.
- I/O failure halts with exit **74**. Alias/record ownership or diagnostic bounds
  failure halts with exit **78**. Heap OOM remains fail-fast exit **3**. None is a
  successful model result or a detected model mutation.

The int[] adapter is supported only for the audited pinned callers. Arbitrary
third-party writes into returned arrays are not transparently intercepted.
Original external graph synchronization must remain in force. The registry lock
only acquires the page-cache lock; it never calls back into TLC graph locks.

## Qualification and evidence

The [implementation and measurement report](../../../docs/04-report/verification-bounded-index-20261118.report.md)
lists the frozen input/output bundles and exact commands. Reproduce in a **new**
bundle/work folder with fresh pins; never rerun into these completed folders.

```powershell
# Example of the completed R2 native qualification, shown for audit.
# The launcher intentionally rejects reuse of its nonempty work folder.
& 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe' `
  -NoProfile -NonInteractive -ExecutionPolicy Bypass `
  -File 'C:\Users\user\Desktop\SmartFactory\IDXBOUND_20261118_4d71a908\tableau-qualification-r2\invoke_qualification.ps1' `
  -Plan 'C:\Users\user\Desktop\SmartFactory\IDXBOUND_20261118_4d71a908\tableau-qualification-r2\plan-r1.json' `
  -PlanSha256 'b8b4773e74cc51aa447a9edf69d02d3abac66dd7b14bebe139390677b16c257e'
```

Admission checklist for a new full-checker profile:

1. Preserve original model/configuration/source/tool pins and all properties.
2. Verify the compiled class origin, binary-oracle parity, held/detached/reloaded
   aliases, reverse paths, IO/OOM/metadata failure exits, and owned cleanup.
3. Verify the finite model/state-set and negative-sensitivity results and the
   Lean geometry/cache/alias proofs with native vectors. Small-model parity does
   not substitute for remaining required matrix/reach/mutation obligations.
4. Measure a larger prefix and required full runs under the existing host 3GiB
   floor and process/disk/time guards. The 1-million-state experiment is not a
   full-completion RAM minimum. Do not lower a guard to label a failed run PASS.

See `NOTICE` for the license of the adapted TLC sources.

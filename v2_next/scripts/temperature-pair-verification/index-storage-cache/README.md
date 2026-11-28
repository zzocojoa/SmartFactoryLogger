# Selected checker cache sources

This is the verifier-only256MiB page-cache /32-file-channel candidate. It does
not modify the Smart Factory application or sensor configuration and is not
yet an adopted whole-model checker.

The10Java files are byte-for-byte copies of the actual Q3 compilation inputs:
`IDXCACHE_PREP_20261119_bc24166a/candidate-java` plus
`IDXCACHE_GROW_20261119_30c5e492/LargeRehashProbe.java`, under the user's Desktop
`SmartFactory` folder. The original notice is retained. Exact path/SHA mapping
is in `IDXREHASH_OWNER_20261119_584a1f1a/selected-source-mirror.json`
(`bd172ee9608f417429a7374ad36b6a7689747c77d06178854b2952a2daf94396`).
This copy was not separately recompiled; actual native evidence names the
Desktop compilation paths. Later source/commit binding must match these bytes.

The earlier `index-storage-rehash` directory remains the historical64MiB/8-channel
input because old sealed checker contracts still hash those exact files. It
is not silently edited or relabelled as the selected candidate.

Changes from that historical source are the two cache limits/comment, stronger
channel eviction coverage (`MAX_CHANNELS+16` stores), and generic grow-probe
bound assertions. Key/payload encoding, dirty-write ordering, alias ownership,
rehash, I/O failure termination and file-size guards remain intact.

Original14native conditions and independent readback passed. Cache occupancy
has a separate parametric Lean proof under its stated assumptions. Actual
boundary observations agree with32768pages/32channels and empty final caches;
the printed per-input Lean vectors were not individually invoked against Java.
These results do not establish whole-JVM RAM, whole-model correctness or
minimum physical RAM. The original small-model comparisons, full temporal
checks and source/commit gates must be complete before adoption.

Inspect a source without executing a checker:

```powershell
Get-FileHash -LiteralPath .\BoundedIndexStorage.java -Algorithm SHA256
```

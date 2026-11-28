# Experimental final-check stack buffer budget

This verifier-only candidate is unadopted. It preserves the original TLC JAR,
R5 full contract, model domains, invariants, temporal properties and failure evidence.

The pinned TLC 1.7.4 LiveWorker factory computes a disk-stack buffer as
8,388,608 ints shifted left by min(integer graph/free-memory ratio, 5).
The maximum is 1GiB per stack. Each checker creates a DFS and a component
stack; two checkers could retain four such arrays.

The controlled constructor trial used the unchanged pinned class. With two
strongly held stacks, the maximum parameter used 2GiB of array payload and the
upstream default parameter used 64MiB. Small native buffers also preserved
signed int/long order, reset and independently decoded spill bytes. These are
component results. Actual factory choices at the failed R5 moment were not captured.
The original failure remains NOT VERIFIED.

The builder changes one instruction byte in the original LiveWorker class:
the shift ceiling in the private factory changes from 5 to 0. For the
nonnegative ratios on this path, the buffer stays at the original default
8,388,608 ints (32MiB). No instruction length or stack effect changes.
Other methods, the MemIntStack branch, OOM fallback, synchronous disk-stack
implementation, index cache and upstream JAR remain unchanged.

## Risk and observable acceptance

| Target | Property and verification value |
| --- | --- |
| Factory arithmetic | For nonnegative ratio conversions the selected shift is zero, the explicit disk-stack payload is 32MiB, and four such arrays account for 128MiB. Check the source/bytecode correspondence and actual native factory outputs. |
| Logical stack and IO | Reduced buffers must preserve signed int/long LIFO, buffer-boundary spill/reload and reset. The stack implementation is unchanged, so use native differential and raw-byte checks; do not claim the arithmetic proves file IO. |
| Class transformation | Exactly one byte in the one pinned private method may change. Reject wrong JAR/class bytes, preserve the original JAR and validate the generated class and instruction disassembly independently. |
| Complete verifier | Original native/small/mutation gates and fresh full obligations, resource guards, independent readers, later source/FD and commit binding remain mandatory. A smaller array is not a completed full model or a minimum-RAM result. |

This change does not alter queue acceptance, persistence, Count/sentinel/TTL,
history, cursors or the application. It changes a verifier resource policy.
No new stack protocol is introduced; the existing disk-stack implementation
must be checked under the selected size, including deliberate boundary cases.
The separated arithmetic target is eligible for Lean verification.

Example preparation (fresh output directory; not deployment or adoption):

    python -B build_liveworker.py --jar <pinned-tla2tools-v1.7.4.jar> --output <fresh-candidate-directory>

The actual private factory calls and separate arithmetic proof/source
correspondence have passed their component checks. Deliberate arithmetic
mutations were detected and the shared Lean project passed. The arithmetic
assumes an already converted nonnegative signed32 input; the aggregate bound
also assumes no more than two checkers. It does not prove the exact floating
point conversion, IO, whole JVM memory or a minimum-RAM requirement.

The combined20-class candidate is separately assembled and remains unadopted.
Original small-model qualifications and the fresh full-runner fixture have
passed. The original full exploration has started; its completed temporal
checks, remaining original obligations, later source/FD checks and final
binding are still required. See the
[single verification record](../../../docs/04-report/verification-index-gates-20261118.report.md)
for actual commands, raw receipts, integer-width limits and pending gates.

# Explorer-owned entry for the unchanged native guard

The bounded entry qualification is complete; native full completion is separate.
The previous full attempt reached36,202,260 states but its final temporal check
was interrupted. Preserve it as incomplete; do not synthesize success records.

`invoke-shell-launch.ps1` delegates only the existing, hash-pinned native wrapper
to the current user's existing desktop Explorer. It keeps the original suspended
child start, owned job, kill-on-owner-close, deadlines, resource caps and final
readers. A client transport disconnect must not be treated as a native exit.
An actual owner exit must still terminate its owned descendants.

The manifest is `Desktop/SmartFactory/SHELLLAUNCH_<12hex>/launch.json` with an exact
SHA passed on the command line. Supported native modes are the original
`Lifecycle` and `Run`; action/work/qualification remain bound to the original
contract. `Prepared` validates without dispatch. `Launch` first writes an exclusive
intent record and then dispatches once. An existing intent is never retried.
Neither dispatch return nor a client exit establishes a successful native run.

| Formal target | Actors / shared state | Required properties | Current evidence |
|---|---|---|---|
| `NativeShellLaunch` | client, existing Explorer, guarded owner, owned child, result observer; exclusive intent / dispatch count / owner and child lifetime / verified result | At most one dispatch; client loss preserves an independent live owner; owner loss eventually leaves no active assigned child under the qualified job assumption; acceptance requires completed native evidence | Clients 1/2, valid/invalid, absent/present intent: 8/8 configurations, 9/9 reach checks, 2,999 model states; 15/15 deliberate model mutations detected. Actual client-job termination preserved the live independent owner/child; the original five lifecycle checks and cleanup completed. Full native result remains separate. |

Assumptions: a logged-in desktop of the same user/session, working Explorer COM,
the previously qualified owned-job implementation, trusted local Windows and
unchanged pinned files. Windows logoff, reboot and Explorer failure are outside
the client-disconnect guarantee. This is a caller ownership protocol; it does not
prove Windows internals or the TLC model. Fixed argument quoting rejects quote,
NUL, newline and trailing-backslash inputs. The invocation uses `-File`, literal
arguments, verb `open`, and hidden display; it does not request elevation.

The actual fixture kills only a new owned caller job, not Codex or a user app.
The original lifecycle checks cover normal exit, nonzero exit, deadline,
remaining descendant and abrupt guard-owner exit; all owned active counts end0.
Fourteen prepared/denial cases include exact lifecycle contract/work equality,
duplicate intent, changed hashes and wrong user/session. Keep at most one
Java/WSL runtime. A new full attempt needs a fresh contract/work
and new required qualification. Do not recover or relabel the interrupted graph.

The model explores all orderings within the listed small configurations; it does
not execute the PowerShell comparisons. Weak fairness assumes enabled cleanup,
deadline and result-observer steps eventually run. The successful suspended
creation/job assignment is one qualified acquisition: a crash between those
two Windows calls is outside this model. Raw hashes, actual completion and
source binding remain external reader obligations. Deliberate bugs were planted
only in temporary model copies. These results do not prove Windows/COM internals,
the historical transport-error cause, a completed full model or minimum RAM.

Recheck with the installed skill helpers (prepare their pinned tools first):

```bash
bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/NativeShellLaunch.matrix
python3 <skill-dir>/scripts/mutate.py <repo>/tla/NativeShellLaunch.mutations
# SUMMARY 8 of 8 runs passed, 9 of 9 reach checks passed, 2999 distinct states in total
# SUMMARY 15 of 15 mutations detected
```

Actual commands, raw fixture evidence, failures retained before corrections,
source hashes and independent readbacks have one home in
[the verification record](../../docs/04-report/verification-index-gates-20261118.report.md).

References: [Microsoft's Explorer delegation example](https://devblogs.microsoft.com/oldnewthing/20131118-00/?p=2643),
[ShellExecute parameters](https://learn.microsoft.com/en-us/windows/win32/shell/shell-shellexecute),
[owned job lifetime](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects).

"""Read-only inventory of existing outputs. Never follows links or deletes files."""
import argparse
import csv
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
OUTPUTS = ['artifacts', 'dist', 'build', 'backend/build', 'backend/dist', 'frontend/dist',
           'backend/mac_dist', 'backend/browsers', 'backend/.venv', 'backend/logs',
           'node_modules', 'frontend/node_modules', 'release_artifacts', 'qa_evidence',
           'tmp', '.gstack', 'lean/.lake', 'verification-files.local.json']
VM = {'.vhdx', '.avhdx', '.vhd', '.iso', '.vmcx', '.vmrs', '.vmgs'}


def inventory(out, refs, source=BASE):
    start = time.monotonic()
    out.mkdir(parents=True, exist_ok=False)
    report = json.loads(refs.read_text(encoding='utf-8-sig'))
    if report['errors']:
        raise ValueError('Incomplete reference check')
    live = {Path(r['path']) for r in report['refs']}
    trees = {Path(line[9:]) for line in subprocess.check_output(
        ['git', 'worktree', 'list', '--porcelain'], cwd=source,
        encoding='utf-8').splitlines() if line.startswith('worktree ')}
    seen = set()
    rows, review, issues = [], [], []

    def measure(root, group):
        size = count = 0
        pending = [root]
        while pending:
            p = pending.pop()
            if p in trees:
                continue
            try:
                s = p.lstat()
                if getattr(s, 'st_file_attributes', 0) & 1024 or p.is_symlink():
                    issues.append([str(p), 'LINK'])
                    continue
                if p.is_dir():
                    if (p / '.git').exists():
                        issues.append([str(p), 'NESTED_GIT'])
                        continue
                    pending.extend(p.iterdir())
                    continue
                if s.st_nlink > 1:
                    file_identity = (s.st_dev, s.st_ino)
                    if file_identity in seen:
                        continue
                    seen.add(file_identity)
                size += s.st_size
                count += 1
                if group != 'legacy' or s.st_size < 1000000:
                    continue
                reason = 'HOLD'
                if p.suffix.lower() in VM:
                    reason = 'VM_REVIEW'
                elif (p.name in ('native.csv', 'native-events.csv') and
                      re.fullmatch('p1-[a-z0-9-]+', root.name) and
                      root not in live and s.st_nlink == 1 and
                      any(d.startswith('decoded') or d == 'native' for d in p.parts)):
                    with p.open('rb') as f:
                        header = f.read(180).replace(b' ', b'')
                    if b'EventName,Type,EventID,Version,Channel' in header:
                        reason = 'REVIEW_ETW'
                review.append([str(p), s.st_size, s.st_mtime_ns, reason])
            except OSError as exc:
                issues.append([str(p), str(getattr(exc, "winerror", exc.errno))])
        rows.append([str(root), size, count, 'ACTIVE' if root in live else group])

    for t in sorted(trees):
        v = t / BASE.name
        if not v.is_dir():
            issues.append([str(t), 'UNAVAILABLE'])
            continue
        for name in OUTPUTS:
            if (v / name).exists():
                measure(v / name, 'tool')
        for parent in [v, v / 'backend']:
            if not parent.is_dir():
                continue
            for p in parent.iterdir():
                if p.name == '.tmp' and p.is_dir() and not p.is_junction() and not p.is_symlink():
                    for child in p.iterdir():
                        if not child.is_relative_to(out):
                            measure(child, 'legacy' if v == source else 'other')
                elif re.match(r'^(\.tmp[_-]|_tmp_|_server_stdout|sf-health-|\.pytest_cache|\.mypy_cache|\.ruff_cache)', p.name):
                    measure(p, 'tool')
    for p in source.parent.parent.glob('SmartFactoryLogger*'):
        if p not in trees:
            measure(p, 'external')
    for parent in [Path(tempfile.gettempdir())]:
        if parent.is_dir():
            for p in parent.iterdir():
                if re.match('^(sfl|smartfactory|smart-factory)', p.name, re.I):
                    measure(p, 'external')
    for name, header, data in [('roots', ['path','bytes','files','group'], rows),
                               ('large', ['path','bytes','mtime_ns','reason'], review),
                               ('exceptions', ['path','reason'], issues)]:
        with (out / (name+'.csv')).open('x', encoding='utf-8-sig', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(header)
            writer.writerows(data)
    print(len(rows), len(issues), round(time.monotonic()-start, 2))
    for k in sorted({r[-1] for r in review}):
        sizes = [r[1] for r in review if r[-1] == k]
        print(k, len(sizes), sum(sizes))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('out', type=Path)
    parser.add_argument('references', type=Path)
    parser.add_argument('--source', type=Path, default=BASE)
    args = parser.parse_args()
    inventory(args.out.absolute(), args.references, args.source.resolve())

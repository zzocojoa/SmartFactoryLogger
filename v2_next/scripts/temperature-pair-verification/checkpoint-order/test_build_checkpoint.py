"""Pinned binary/branch contract checks; native JVM checks remain separate."""
import argparse
import io
import json
from pathlib import Path
import struct
import unittest
import zipfile

import build_checkpoint as builder

JAR = OUTPUT = None


def calls(code, liveness):
    """Independent walk of this fixed method's actual conditional instruction paths."""
    names = {186: "resume", 188: "queue.begin", 189: "trace.begin", 190: "fp.begin",
             192: "intern.begin", 193: "live.begin", 194: "queue.commit", 195: "trace.commit",
             196: "fp.commit", 197: "intern.commit", 198: "live.commit", 187: "message", 40: "message"}
    pc, result, seen = 0, [], set()
    while pc < len(code):
        if pc in seen:
            raise ValueError("unexpected checkpoint cycle")
        seen.add(pc)
        op = code[pc]
        if op == 0xB1:
            return result
        if op == 0x99:
            pc += 3 if liveness else struct.unpack_from(">h", code, pc+1)[0]
        elif op in (0xB6, 0xB8, 0xB9):
            result.append(names[int.from_bytes(code[pc+1:pc+3], "big")])
            pc += 5 if op == 0xB9 else 3
        elif op in (0xB2, 0xB4, 0x11):
            pc += 3
        elif op == 0x2A:
            pc += 1
        else:
            raise ValueError(f"unexpected opcode {op:#x}")
    raise ValueError("checkpoint missing return")


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert builder.digest(JAR.read_bytes()) == builder.JAR_SHA256
        with zipfile.ZipFile(JAR) as archive:
            cls.original = archive.read(builder.ENTRY)

    def test_native_candidate_build(self):
        result = builder.build(JAR, OUTPUT/"candidate")
        self.assertFalse(result["full_adoption"])
        self.assertEqual(result["full_conditions_completed"], 0)
        self.assertEqual(result["minimum_ram"], "NOT_VERIFIED")
        self.assertEqual(builder.digest((OUTPUT/"candidate"/builder.ENTRY).read_bytes()), result["candidate_class_sha256"])

    def test_actual_branch_paths(self):
        candidate, _ = builder.transform(self.original)
        start = builder.checkpoint_code(candidate)["start"]
        for enabled in (False, True):
            old = calls(self.original[start:start+124], enabled)
            new = calls(candidate[start:start+124], enabled)
            self.assertLess(old.index("resume"), old.index("intern.begin"))
            self.assertLess(new.index("intern.begin"), new.index("resume"))
            self.assertEqual(new.count("resume"), 1)
            self.assertEqual(sorted(old), sorted(new))
            self.assertLess(new.index("resume"), new.index("queue.commit"))
            if enabled:
                self.assertLess(new.index("live.begin"), new.index("resume"))
            else:
                self.assertNotIn("live.begin", new)

    def test_only_checkpoint_code_and_required_attributes_change(self):
        candidate, detail = builder.transform(self.original)
        layout = builder.checkpoint_code(self.original)
        self.assertEqual(builder.checkpoint_code(candidate), layout)
        allowed = set(range(layout["start"]+33, layout["start"]+68))
        for kind, at, size in layout["attributes"]:
            if kind in ("LineNumberTable", "StackMapTable"):
                allowed.update(range(at, at+size))
        changed = {i for i,(a,b) in enumerate(zip(self.original,candidate)) if a != b}
        self.assertEqual(changed, set(detail["changed_absolute_offsets"]))
        self.assertTrue(changed <= allowed)
        self.assertEqual(len(candidate),len(self.original))

    def test_all_124_instruction_byte_positions_are_permuted(self):
        values = [builder.relocate(pc) for pc in range(124)]
        self.assertEqual(sorted(values), list(range(124)))
        self.assertEqual([builder.relocate(pc) for pc in (32,33,41,42,56,59,67,68,123)],
                         [32,59,67,33,47,50,58,68,123])

    def test_modified_and_already_patched_class_rejected(self):
        candidate, _ = builder.transform(self.original)
        for value in (candidate, self.original[:-1], self.original+b"x"):
            with self.assertRaisesRegex(ValueError,"Pinned original"):
                builder.transform(value)

    def test_truncated_class_parser_rejected(self):
        for length in (0, 7, 80, len(self.original)-1):
            with self.assertRaises(ValueError):
                builder.checkpoint_code(self.original[:length])

    def test_no_existing_or_wrong_jar_output(self):
        existing = OUTPUT/"existing"
        existing.mkdir()
        with self.assertRaisesRegex(ValueError,"fresh canonical"):
            builder.build(JAR, existing)
        bad = OUTPUT/"bad.jar"
        bad.write_bytes(b"unapproved jar")
        with self.assertRaisesRegex(ValueError,"Pinned original TLC JAR"):
            builder.build(bad, OUTPUT/"never-created")
        self.assertFalse((OUTPUT/"never-created").exists())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--jar",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    JAR,OUTPUT = args.jar,args.output
    OUTPUT.mkdir(exist_ok=False)
    log = io.StringIO()
    result = unittest.TextTestRunner(stream=log,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUTPUT/"tests.log").write_text(log.getvalue(),encoding="utf-8")
    report = dict(tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),skipped=len(result.skipped),
                  actual_exit=0 if result.wasSuccessful() else 1,
                  sources={str(p):builder.digest(p.read_bytes()) for p in (Path(__file__),Path(builder.__file__))})
    (OUTPUT/"result.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(log.getvalue())
    print(json.dumps(report))
    raise SystemExit(report["actual_exit"])

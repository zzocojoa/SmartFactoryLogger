"""Unadopted, pinned-TLC-only checkpoint begin/resume ordering backport.

Rotate the original resume block after intern/liveness snapshots. Keep original
class version, pool, other methods, code length, branch bytes, and exceptions.
Relocate only affected line PCs and the two stack-map frame deltas.
"""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

JAR_SHA256 = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"
CLASS_SHA256 = "a5f49038dfc96ecff1f7e325895126215c2e8870006a87f67d8871992ffaec65"
ENTRY = "tlc2/tool/ModelChecker.class"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def relocate(pc):
    if 33 <= pc < 42:
        return pc + 26
    if 42 <= pc < 68:
        return pc - 9
    return pc


class Reader:
    def __init__(self, data, start=0):
        self.data, self.position = data, start

    def take(self, length):
        require(0 <= length <= len(self.data) - self.position, "Truncated class file")
        result = self.data[self.position:self.position + length]
        self.position += length
        return result

    def integer(self, length):
        return int.from_bytes(self.take(length), "big")


def checkpoint_code(data):
    reader = Reader(data)
    require(reader.take(8) == b"\xca\xfe\xba\xbe\x00\x00\x00\x34", "Pinned Java 8 class version required")
    count = reader.integer(2)
    pool = [None] * count
    index = 1
    while index < count:
        tag = reader.integer(1)
        if tag == 1:
            pool[index] = reader.take(reader.integer(2))
        elif tag in (3, 4):
            reader.take(4)
        elif tag in (5, 6):
            reader.take(8)
            index += 1
        elif tag in (7, 8, 16, 19, 20):
            reader.take(2)
        elif tag in (9, 10, 11, 12, 17, 18):
            reader.take(4)
        elif tag == 15:
            reader.take(3)
        else:
            raise ValueError("Unknown constant pool tag")
        index += 1

    def name(at):
        require(0 < at < count and isinstance(pool[at], bytes), "UTF8 constant required")
        return pool[at].decode("utf-8")

    def attributes(source):
        values = []
        for _ in range(source.integer(2)):
            kind = name(source.integer(2))
            length = source.integer(4)
            start = source.position
            source.take(length)
            values.append((kind, start, length))
        return values

    reader.take(6)
    reader.take(reader.integer(2) * 2)
    for _ in range(reader.integer(2)):
        reader.take(6)
        attributes(reader)
    found = []
    for _ in range(reader.integer(2)):
        access, method, descriptor = reader.integer(2), name(reader.integer(2)), name(reader.integer(2))
        attrs = attributes(reader)
        if method == "checkpoint" and descriptor == "()V":
            require(access == 4, "Protected checkpoint required")
            codes = [(at, size) for kind, at, size in attrs if kind == "Code"]
            require(len(codes) == 1, "Exactly one checkpoint Code required")
            at, size = codes[0]
            code = Reader(data, at)
            require(code.integer(2) == 2 and code.integer(2) == 1, "Original stack/local limits required")
            length = code.integer(4)
            require(length == 124, "Original checkpoint Code length required")
            start = code.position
            code.take(length)
            require(code.integer(2) == 0, "No checkpoint exception table expected")
            nested = attributes(code)
            require(code.position == at + size, "Exact Code extent required")
            require({kind for kind, _, _ in nested} == {"LineNumberTable", "LocalVariableTable", "StackMapTable"}
                    and len(nested) == 3, "Exact checkpoint attributes required")
            found.append(dict(start=start, length=length, attributes=nested, attribute_start=at, attribute_size=size))
    attributes(reader)
    require(reader.position == len(data) and len(found) == 1, "Exact class extent and one checkpoint required")
    return found[0]


def transform(data):
    require(digest(data) == CLASS_SHA256, "Pinned original ModelChecker bytes required")
    layout = checkpoint_code(data)
    start = layout["start"]
    original = data[start:start + 124]
    require(original[33:42] == bytes.fromhex("2ab4001bb900ba0100"), "Original resume block required")
    require(original[42:68] == bytes.fromhex("b200bf2ab4000ab600c02ab4002299000c2ab40023b900c10100"),
            "Original intern/live begin block required")
    require(original[105:108] == bytes.fromhex("99000c"), "Original commit branch required")
    candidate = bytearray(data)
    candidate[start + 33:start + 68] = original[42:68] + original[33:42]
    allowed = set(range(start + 33, start + 68))
    for kind, at, length in layout["attributes"]:
        if kind == "LineNumberTable":
            table = Reader(data, at)
            count = table.integer(2)
            entries = [(table.integer(2), table.integer(2)) for _ in range(count)]
            require(table.position == at + length and [pc for pc, _ in entries] ==
                    [0, 10, 19, 26, 33, 42, 52, 59, 68, 77, 84, 91, 101, 108, 117, 123],
                    "Pinned line PCs required")
            moved = sorted((relocate(pc), line) for pc, line in entries)
            body = count.to_bytes(2, "big") + b"".join(pc.to_bytes(2, "big") + line.to_bytes(2, "big") for pc, line in moved)
            require(len(body) == length, "Line table extent changed")
            candidate[at:at + length] = body
            allowed.update(range(at, at + length))
        elif kind == "StackMapTable":
            require(data[at:at + length] == bytes.fromhex("0002fb004430"), "Pinned original stack maps required")
            candidate[at:at + length] = bytes.fromhex("0002fb003b39")
            allowed.update(range(at, at + length))
    candidate = bytes(candidate)
    changed = [pc for pc, (old, new) in enumerate(zip(data, candidate)) if old != new]
    require(len(candidate) == len(data) and changed and set(changed) <= allowed, "Change escaped checkpoint block/attributes")
    require(checkpoint_code(candidate) == layout, "Class/Code structural extent changed")
    require(candidate[:start] == data[:start] and candidate[start + 68:start + 124] == original[68:],
            "Checkpoint surrounding code changed")
    return candidate, dict(changed_absolute_offsets=changed, checkpoint_code_start=start,
                          original_code_sha256=digest(original), candidate_code_sha256=digest(candidate[start:start + 124]),
                          pc_vectors=[[pc, relocate(pc)] for pc in range(124)])


def plain(path):
    for part in (path, *path.parents):
        require(not part.is_symlink(), "Symlink output rejected")
        if part.exists():
            require(not getattr(part.lstat(), "st_file_attributes", 0) & 0x400, "Reparse path rejected")


def build(jar, output):
    require(jar.is_absolute() and output.is_absolute() and output.resolve() == output and not output.exists(),
            "Absolute original input and fresh canonical output required")
    plain(jar)
    plain(output)
    raw = jar.read_bytes()
    require(digest(raw) == JAR_SHA256, "Pinned original TLC JAR required")
    with zipfile.ZipFile(jar) as archive:
        require(archive.namelist().count(ENTRY) == 1, "One ModelChecker entry required")
        original = archive.read(ENTRY)
    candidate, details = transform(original)
    target = output / ENTRY
    target.parent.mkdir(parents=True, exist_ok=False)
    with target.open("xb") as stream:
        stream.write(candidate)
    require(jar.read_bytes() == raw and target.read_bytes() == candidate, "Input/output bytes changed")
    result = dict(schema="sfl-unadopted-checkpoint-order-v1",
                  status="CANDIDATE_ONLY_REQUIRES_NATIVE_FORMAL_AND_FULL_GATES",
                  jar=str(jar), jar_sha256=JAR_SHA256, original_class_sha256=CLASS_SHA256,
                  candidate_class_sha256=digest(candidate), entry=ENTRY, method="checkpoint()V",
                  original_jar_modified=False, other_methods_and_constant_pool_unchanged=True,
                  original_code_length=124, original_class_version=52, **details,
                  full_adoption=False, full_conditions_completed=0, minimum_ram="NOT_VERIFIED")
    with (output / "candidate.json").open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--jar", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.jar, args.output)))

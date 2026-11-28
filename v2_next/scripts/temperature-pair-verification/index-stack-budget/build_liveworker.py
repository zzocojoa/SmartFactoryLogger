"""Build an unadopted, pinned-TLC-only stack buffer policy candidate.

Only the iconst_5 for Math.min((int) ratio, 5) in LiveWorker.getStack is changed
to iconst_0. The instruction length, operand stack effect, all control flow,
other methods, and the upstream JAR remain unchanged.
"""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

JAR_SHA256 = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"
CLASS_SHA256 = "ae151ef14636775e315d24fe1444ac882869a8e361aa920fbd142a631bf76524"
ENTRY = "tlc2/tool/liveness/LiveWorker.class"
DESCRIPTOR = "(Ljava/lang/String;Ljava/lang/String;)Ltlc2/util/IntStack;"
DEFAULT_BUFFER_INTS = 8388608


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Reader:
    def __init__(self, data):
        self.data = data
        self.position = 0

    def take(self, length):
        require(0 <= length <= len(self.data) - self.position, "Truncated class file")
        result = self.data[self.position:self.position + length]
        self.position += length
        return result

    def integer(self, length):
        return int.from_bytes(self.take(length), "big")


def method_code(data):
    """Locate the one pinned private method; skip other attributes by length."""
    reader = Reader(data)
    require(reader.take(4) == b"\xca\xfe\xba\xbe", "Invalid class magic")
    require(reader.integer(2) == 0 and reader.integer(2) == 52, "Pinned Java 8 class version required")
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

    def utf8(at):
        require(0 < at < count and isinstance(pool[at], bytes), "UTF8 constant required")
        return pool[at].decode("utf-8")

    def attributes():
        values = []
        for _ in range(reader.integer(2)):
            name = utf8(reader.integer(2))
            length = reader.integer(4)
            start = reader.position
            reader.take(length)
            values.append((name, start, length))
        return values

    reader.take(6)  # access_flags, this_class, super_class
    reader.take(2 * reader.integer(2))  # interfaces
    for _ in range(reader.integer(2)):
        reader.take(6)
        attributes()
    found = []
    for _ in range(reader.integer(2)):
        access = reader.integer(2)
        name = utf8(reader.integer(2))
        descriptor = utf8(reader.integer(2))
        attrs = attributes()
        if name == "getStack" and descriptor == DESCRIPTOR:
            require(access & 2, "Private original factory required")
            codes = [(start, size) for kind, start, size in attrs if kind == "Code"]
            require(len(codes) == 1, "One original Code attribute required")
            start, size = codes[0]
            require(size >= 8, "Invalid Code attribute")
            code_length = int.from_bytes(data[start + 4:start + 8], "big")
            require(51 < code_length <= size - 8, "Invalid method code length")
            found.append((start + 8, code_length))
    attributes()
    require(reader.position == len(data) and len(found) == 1, "Exact class extent and one factory required")
    return found[0]


def transform(data):
    require(digest(data) == CLASS_SHA256, "Pinned original LiveWorker bytes required")
    start, length = method_code(data)
    code = data[start:start + length]
    require(code[41] == 0x12 and code[43:48] == b"\x18\x07\x8e\x08\xb8"
            and code[50] == 0x78, "Pinned getStack capacity instruction shape required")
    offset = start + 46
    candidate = data[:offset] + b"\x03" + data[offset + 1:]
    require(len(candidate) == len(data)
            and [i for i, pair in enumerate(zip(data, candidate)) if pair[0] != pair[1]] == [offset],
            "Exactly one instruction byte may change")
    require(method_code(candidate) == (start, length), "Candidate class structure changed")
    return candidate, offset


def plain_path(path):
    for part in (path, *path.parents):
        require(not part.is_symlink(), "Plain output path required")
        if part.exists():
            require(not getattr(part.lstat(), "st_file_attributes", 0) & 0x400,
                    "Reparse output path rejected")


def build(jar, output):
    require(jar.is_absolute() and output.is_absolute(), "Absolute input and output paths required")
    require(output.resolve() == output and not output.exists(), "Fresh canonical output required")
    plain_path(jar)
    plain_path(output)
    raw = jar.read_bytes()
    require(digest(raw) == JAR_SHA256, "Pinned original TLC JAR required")
    with zipfile.ZipFile(jar) as archive:
        require(archive.namelist().count(ENTRY) == 1, "One original LiveWorker entry required")
        source = archive.read(ENTRY)
    candidate, offset = transform(source)
    target = output / ENTRY
    target.parent.mkdir(parents=True, exist_ok=False)
    with target.open("xb") as stream:
        stream.write(candidate)
    require(jar.read_bytes() == raw and target.read_bytes() == candidate, "Input or written bytes changed")
    result = dict(schema="sfl-unadopted-liveworker-stack-budget-v1",
        status="CANDIDATE_BYTES_ONLY_REQUIRES_NATIVE_AND_FORMAL_QUALIFICATION",
        jar=str(jar), jar_sha256=JAR_SHA256, entry=ENTRY, original_class_sha256=CLASS_SHA256,
        candidate_class_sha256=digest(candidate), absolute_class_byte_offset=offset,
        method="getStack", descriptor=DESCRIPTOR, code_byte_offset=46,
        old_opcode=8, new_opcode=3, instruction="iconst_5 -> iconst_0",
        default_buffer_ints=DEFAULT_BUFFER_INTS, maximum_disk_stack_payload_bytes=4 * DEFAULT_BUFFER_INTS,
        assumptions=["Nonnegative graph bytes and free-memory ratio; positive worker count.",
            "Unmodified upstream synchronous disk stack implements the same logical stack across buffer sizes.",
            "MemIntStack branch and OOM fallback remain unchanged; this is not a global JVM memory bound."],
        original_jar_modified=False, model_result="NOT_EVALUATED", full_conditions_completed=0,
        minimum_ram="NOT_VERIFIED", full_adoption=False)
    with (output / "candidate.json").open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--jar", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.jar, args.output)))

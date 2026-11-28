"""Keep the source/FD audit and bind it to the two actual run contracts."""
import json
from pathlib import Path

from materialize_runner import BINDING, REPO, replace_one
from verify_binding import DESKTOP, checked_bytes, require


BASE = REPO / "scripts/temperature-checkpoint-postcheck-r2/postcheck.py"
BASE_SHA = "bf0dec567faace5b617a410d0eea0921b3af1fc0ae2b234f900abcd36766fca5"
PAIR_ROOT = DESKTOP / "IDXFULL_4f34524d1a29"
PAIR_SHA = "c411c139c3f79487e0d02558492d485d30c3735e691c56be5ba986509ebb7de3"
OUTPUT = BASE.with_name("postcheck.py").parents[1] / "temperature-checkpoint-postcheck-r3" / "postcheck.py"


def main():
    pair = json.loads(checked_bytes(PAIR_ROOT / "contract.json", PAIR_SHA))
    require(pair["policy_binding"] == BINDING, "Unexpected pair policy binding")
    for role in ("active", "historical", "evidence"):
        checked_bytes(Path(BINDING[f"{role}_path"]), BINDING[f"{role}_sha256"])
    text = checked_bytes(BASE, BASE_SHA).decode().replace("\r\n", "\n")
    text = replace_one(text, "IDXFULL_b5a26e1390b6", PAIR_ROOT.name)
    text = replace_one(text, "804c70abb41a5af3c75494374986a0f391e2dfcce63a06f670a2b293b38c141e", PAIR_SHA)
    text = replace_one(text, "PIN_SECTIONS = (", f"POLICY_BINDING = {BINDING!r}\nPIN_SECTIONS = (")
    text = replace_one(
        text, "    body = READER.read_bytes()",
        "    original = READER.read_bytes()",
    )
    text = replace_one(
        text, "    require(hashlib.sha256(body).hexdigest() == READER_SHA, 'Reviewed reader bytes changed')\n"
        "    code = compile(body, str(READER), 'exec', dont_inherit=True)",
        """    require(hashlib.sha256(original).hexdigest() == READER_SHA, 'Reviewed reader bytes changed')
    source = original.decode()
    old_path = 'candidate_checkpoint_r1/'
    old_schema = "'sfl-experimental-checkpoint-full-v1'"
    require(source.count(old_path) == 3 and source.count(old_schema) == 1, 'Expected reader source anchors changed')
    pair_source = source.replace(old_path, 'candidate_checkpoint_policy_r2/')
    pair_source = pair_source.replace(old_schema, "'sfl-experimental-checkpoint-policy-bound-v2'")
    codes = {'shipped': original, 'pair': pair_source}
""".rstrip(),
    )
    text = replace_one(text, "        exec(code, vars(reader))",
                       "        exec(compile(codes[action], str(READER), 'exec', dont_inherit=True), vars(reader))")
    text = replace_one(text, "    return normalized", """    return normalized


def equivalent_search(shipped, pair):
    old, new = comparable_contract(shipped, SHIPPED_ROOT), comparable_contract(pair, PAIR_ROOT)
    require(old.pop('schema') == 'sfl-experimental-checkpoint-full-v1'
            and new.pop('schema') == 'sfl-experimental-checkpoint-policy-bound-v2'
            and new.pop('policy_binding') == POLICY_BINDING, 'Run policy identities differ')
    for source in ('audit_rehash.py', 'rehash_memory_capture.py', 'run_rehash.py'):
        require(old['closed_trees']['code']['files'][source] == new['closed_trees']['code']['files'][source],
                'Evidence or checker execution implementation differs: ' + source)
    for plan in (old, new):
        plan['closed_trees'].pop('code')
        del plan['source_pins'], plan['source_snapshots']
    record = new['evidence_pins'].pop(POLICY_BINDING['evidence_path'])
    require(record == POLICY_BINDING['evidence_sha256'], 'Final archive-rule evidence differs')
    for name in ('stock-direct1-complete.log', 'stock-shipped-complete.log'):
        relative = PureWindowsPath('references') / name
        preserved = str(DESKTOP / 'IDXFULL_b5a26e1390b6' / relative)
        new['evidence_pins'][str(relative)] = new['evidence_pins'].pop(preserved)
    require(json.dumps(old, sort_keys=True) == json.dumps(new, sort_keys=True),
            'The model, execution bounds, or shared evidence differ')""")
    text = replace_one(text,
        "    old = comparable_contract(plans['shipped'], SHIPPED_ROOT)\n"
        "    new = comparable_contract(plans['pair'], PAIR_ROOT)\n"
        "    require(json.dumps(old, sort_keys=True) == json.dumps(new, sort_keys=True),\n"
        "            'Contract differences exceed run and input paths')",
        "    equivalent_search(plans['shipped'], plans['pair'])")
    text = replace_one(text,
        "    for name, digest in all_pins.items():\n"
        "        require(reader.sha(reader.win_path(name)) == digest, 'Bound source/evidence changed: ' + name)",
        """    for role in ('active', 'historical', 'evidence'):
        path = POLICY_BINDING[role + '_path']
        require(reader.sha(reader.win_path(path)) == POLICY_BINDING[role + '_sha256'],
                'Repository policy binding changed: ' + role)
    old_policy = POLICY_BINDING['active_path']
    require(all_pins.get(old_policy) == POLICY_BINDING['historical_sha256'], 'Original policy pin differs')
    for name, digest in all_pins.items():
        path = POLICY_BINDING['historical_path'] if name == old_policy else name
        require(reader.sha(reader.win_path(path)) == digest, 'Bound source/evidence changed: ' + name)""")
    text = replace_one(text, "schema='sfl-checkpoint-two-contract-source-postcheck-v1',",
                       "schema='sfl-checkpoint-policy-bound-source-postcheck-v1',\n        policy_binding=POLICY_BINDING,")
    compile(text, str(OUTPUT), "exec")
    OUTPUT.parent.mkdir()
    with OUTPUT.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
    print(OUTPUT)


if __name__ == "__main__":
    main()

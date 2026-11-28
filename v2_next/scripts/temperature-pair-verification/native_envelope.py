"""Scoped execution-resource revision around the immutable native collector.

Only its explicit prelaunch floor and process caps are translated. Runtime paging/UTC,
ownership, terminal coverage, deadlines and storage checks remain original.
Calls are serial; nesting or another floor is an error, not a fallback.
"""
import full_contract as c


def fixture_policy():
    """Fixed small-fixture ceiling, not a full-search resource qualification."""
    return dict(scope='BOUNDED_JVM_FIXTURES_ONLY',heap='15g',
                resident_cap_bytes=2*c.GIB,private_commit_cap_bytes=2*c.GIB,
                runtime_margin_bytes=3*c.GIB,java_prelaunch_bytes=11*c.GIB//2)


def fixture_policy_valid(value):
    expected=fixture_policy()
    return (type(value) is dict and set(value)==set(expected)
            and all(type(value[k]) is type(v) and value[k]==v for k,v in expected.items()))


def run_java(native, pins, argv, work, name, budget, resources, base, previous):
    return _run_java(native,pins,argv,work,name,budget,resources,base,previous,c.POLICY)


def run_fixture_java(native, pins, argv, work, name, budget, resources, base, previous):
    c.require(name in ('compiler','flags','sizing','probe') and type(budget) is int and budget==30,
              'Only bounded runtime fixture phases may use the fixture envelope')
    return _run_java(native,pins,argv,work,name,budget,resources,base,previous,fixture_policy())


def _run_java(native, pins, argv, work, name, budget, resources, base, previous, policy):
    c.require(pins['mode'] == 'full-direct5', 'Original full mode required')
    c.require(pins['resident_cap_bytes'] == pins['private_commit_cap_bytes'] == 12*c.GIB,
              'Original resource pins changed')
    original = native.resource_guard
    c.require(not getattr(original, '_paired_envelope', False), 'Nested resource envelope')
    prelaunch_calls = 0

    def guard(base, previous, sample, *, host_floor=3*c.GIB):
        nonlocal prelaunch_calls
        if host_floor == 31*c.GIB//2:
            prelaunch_calls += 1
            c.require(prelaunch_calls == 1, 'Duplicate native prelaunch guard')
            host_floor = policy['java_prelaunch_bytes']
        else:
            c.require(host_floor == policy['runtime_margin_bytes'] and prelaunch_calls == 1,
                      'Unexpected native resource floor or guard order')
        return original(base, previous, sample, host_floor=host_floor)

    guard._paired_envelope = True
    child_pins = dict(pins, heap=policy['heap'],
                      resident_cap_bytes=policy['resident_cap_bytes'],
                      private_commit_cap_bytes=policy['private_commit_cap_bytes'])
    native.resource_guard = guard
    try:
        result = native.run_java(child_pins, argv, work, name, budget,
                                 policy['resident_cap_bytes'], resources, base, previous)
        c.require(prelaunch_calls == 1, 'Native prelaunch guard was not executed')
        return result
    finally:
        native.resource_guard = original

from zen_env import Storage, MutationJournal

def put(journal, storage, name, value, constant=None):
    journal.record(storage, name)
    storage.values[name] = value

    if constant is not None:
        if constant:
            storage.constants.add(name)
        else:
            storage.constants.discard(name)

def run():
    journal = MutationJournal()

    a = Storage()
    b = Storage()

    # Initial state
    a.values.update({"x": 1, "y": 2})
    a.constants.add("y")
    b.values.update({"x": 3})

    alias_a = a
    assert alias_a is a

    # OUTER
    journal.begin()
    put(journal, a, "x", 10)
    put(journal, b, "x", 20)
    put(journal, a, "y", 12, False)

    # MIDDLE
    journal.begin()
    put(journal, alias_a, "x", 30)
    put(journal, a, "z", 13)
    put(journal, b, "y", 21, True)
    put(journal, a, "y", 22, True)

    # INNER
    journal.begin()
    put(journal, a, "x", 40)
    put(journal, b, "x", 50)
    put(journal, a, "z", 14, True)
    put(journal, b, "y", 23, False)
    put(journal, a, "y", 42, False)

    print(f"entries.before_inner_rollback={journal.entry_count()}")

    # INNER ROLLBACK
    journal.rollback()

    print(f"entries.after_inner_rollback={journal.entry_count()}")

    inner_ok = (
        a.values.get("x") == 30
        and a.values.get("y") == 22
        and a.values.get("z") == 13
        and "y" in a.constants
        and "z" not in a.constants
        and b.values.get("x") == 20
        and b.values.get("y") == 21
        and "y" in b.constants
        and "z" not in b.values
    )

    print(f"inner.state_ok={str(inner_ok).lower()}")

    assert inner_ok

    # MIDDLE COMMIT
    journal.commit()

    print(f"entries.after_middle_commit={journal.entry_count()}")

    # OUTER ROLLBACK
    journal.rollback()

    final_ok = (
        a.values == {"x": 1, "y": 2}
        and a.constants == {"y"}
        and b.values == {"x": 3}
        and not b.constants
    )

    print(f"final.state_ok={str(final_ok).lower()}")
    print(f"final.a.x={a.values['x']}")
    print(f"final.a.y={a.values['y']}")
    print(f"final.a.z_exists={str('z' in a.values).lower()}")
    print(f"final.a.y_const={str('y' in a.constants).lower()}")
    print(f"final.b.x={b.values['x']}")
    print(f"final.b.y_exists={str('y' in b.values).lower()}")
    print(f"final.b.y_const={str('y' in b.constants).lower()}")
    print(f"final.depth={journal.depth}")
    print(f"final.entries={journal.entry_count()}")

    assert final_ok
    assert journal.depth == 0
    assert journal.entry_count() == 0

if __name__ == "__main__":
    run()

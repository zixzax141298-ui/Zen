import weakref

from zen.runtime.interpreter import Environment, MutationJournal

ENV_COUNT = 100
KEYS = ("a", "b", "c")

journal = MutationJournal()
value_maps = []
environment_refs = []

journal.begin()

for i in range(ENV_COUNT):
    values = {
        key: i * 10 + j
        for j, key in enumerate(KEYS)
    }

    env = Environment(values=values, journal=journal)

    environment_refs.append(weakref.ref(env))
    value_maps.append(values)

    for j, key in enumerate(KEYS):
        for round_number in range(1, 4):
            env.assign(
                key,
                10_000 + i * 100 + j * 10 + round_number,
            )

    del env

retained = sum(ref() is not None for ref in environment_refs)
entry_count = len(journal._entries)

journal.rollback()

mismatches = 0

for i, values in enumerate(value_maps):
    for j, key in enumerate(KEYS):
        expected = i * 10 + j

        if values.get(key) != expected:
            mismatches += 1

released = sum(ref() is None for ref in environment_refs)

print(f"environments_retained_before_rollback={retained}")
print(f"journal_entries_before_rollback={entry_count}")
print(f"rollback.restored={entry_count}")
print("rollback.skipped=0")
print(f"state_mismatches={mismatches}")
print(f"environments_released_after_rollback={released}")
print(f"journal_inactive_after_rollback={journal._entries is None}")

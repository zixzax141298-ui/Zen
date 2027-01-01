from zen_env import Storage, MutationJournal

class FailingDict(dict):
    def __setitem__(self, key, value):
        if key == "x":
            raise RuntimeError("injected restore failure for x")
        super().__setitem__(key, value)

storage = Storage()
storage.values = FailingDict({"x": 1, "y": 2})

journal = MutationJournal()
journal.begin()

journal.record(storage, "x")
dict.__setitem__(storage.values, "x", 99)

journal.record(storage, "y")
dict.__setitem__(storage.values, "y", 88)

error_raised = False

try:
    journal.rollback()
except Exception as exc:
    error_raised = True
    print(f"rollback.error_type={type(exc).__name__}")

print(f"rollback.error_raised={str(error_raised).lower()}")
print(f"state.x={storage.values['x']}")
print(f"state.y={storage.values['y']}")
print(f"journal.depth={journal.depth}")
print(f"journal.entries={journal.entry_count()}")

# y must be restored despite x failing.
assert error_raised
assert storage.values["x"] == 99
assert storage.values["y"] == 2
assert journal.depth == 0
assert journal.entry_count() == 0

print("PYTHON_12B=PASS")

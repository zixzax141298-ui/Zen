use f01_rust_prototype::{Environment, JournalMode, MutationJournal};
use std::panic::{catch_unwind, AssertUnwindSafe};

fn run(mode: JournalMode, label: &str) {
    let env = Environment::new();
    let mut setup = MutationJournal::new(mode);
    env.define_var(&mut setup, "x", 1).unwrap();
    env.define_var(&mut setup, "y", 2).unwrap();

    let mut journal = MutationJournal::new(mode);
    journal.begin().unwrap();
    env.set(&mut journal, "x", 10).unwrap();
    env.set(&mut journal, "y", 20).unwrap();

    let failed = catch_unwind(AssertUnwindSafe(|| {
        let _ = journal.rollback_with_inspector(|state| {
            assert_eq!(state.get("x"), Some(10));
            assert_eq!(state.get("y"), Some(2));
            panic!("injected rollback failure");
        });
    }));
    assert!(failed.is_err());
    assert_eq!(journal.depth(), 1);
    assert_eq!(journal.entry_count(), 2);
    assert!(journal.commit().is_err());
    assert_eq!(journal.depth(), 1);
    assert_eq!(journal.entry_count(), 2);
    println!("{label}.commit_after_failed_rollback_rejected=true");
    println!("{label}.pending_layer_preserved=true");
    println!("{label}.partial_state_correct=true");
    println!("{label}.TEST_12D=PASS");
}

fn main() {
    run(JournalMode::StrongPerEntry, "strong");
    run(JournalMode::TransactionRegistry, "registry");
    println!("PENDING_ROLLBACK_COMMIT_GUARD=PASS");
}

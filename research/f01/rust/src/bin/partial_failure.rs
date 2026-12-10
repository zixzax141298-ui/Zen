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

    let mut inspector_calls = 0;
    let result = catch_unwind(AssertUnwindSafe(|| {
        let _ = journal.rollback_with_inspector(|state| {
            inspector_calls += 1;
            assert_eq!(state.get("x"), Some(10));
            assert_eq!(state.get("y"), Some(2));
            panic!("injected inspector failure");
        });
    }));
    assert!(result.is_err());
    assert_eq!(inspector_calls, 1);
    assert_eq!(journal.depth(), 1);
    assert_eq!(journal.entry_count(), 2);
    println!("{label}.inspector_panic_caught=true");
    println!("{label}.pending_depth={}", journal.depth());
    println!("{label}.pending_entries={}", journal.entry_count());
    println!("{label}.partial_state_correct=true");

    let retry = journal.rollback().unwrap();
    assert_eq!(retry, (2, 0));
    assert_eq!(env.get("x"), Ok(1));
    assert_eq!(env.get("y"), Ok(2));
    assert_eq!(journal.depth(), 0);
    assert_eq!(journal.entry_count(), 0);

    println!("{label}.retry_restored={},{}", retry.0, retry.1);
    println!("{label}.final_state_correct=true");
    println!("{label}.result=PASS");
}

fn main() {
    run(JournalMode::StrongPerEntry, "strong");
    run(JournalMode::TransactionRegistry, "registry");
    println!("PARTIAL_ROLLBACK_RECOVERY=PASS");
}

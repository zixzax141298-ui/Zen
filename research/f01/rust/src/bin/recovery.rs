use f01_rust_prototype::{Environment, JournalMode, MutationJournal};
use std::panic::{catch_unwind, AssertUnwindSafe};

fn setup(mode: JournalMode) -> (Environment, MutationJournal) {
    let env = Environment::new();
    let mut initial = MutationJournal::new(mode);
    env.define_var(&mut initial, "x", 1).unwrap();
    env.define_var(&mut initial, "y", 2).unwrap();
    let mut journal = MutationJournal::new(mode);
    journal.begin().unwrap();
    env.set(&mut journal, "x", 10).unwrap();
    env.set(&mut journal, "y", 20).unwrap();
    (env, journal)
}

fn inspector_panic_retry(mode: JournalMode, label: &str) {
    let (env, mut journal) = setup(mode);
    let mut calls = 0;
    let first = catch_unwind(AssertUnwindSafe(|| {
        let _ = journal.rollback_with_inspector(|state| {
            calls += 1;
            assert_eq!(state.get("x"), Some(10));
            assert_eq!(state.get("y"), Some(2));
            panic!("injected inspector panic");
        });
    }));
    assert!(first.is_err());
    assert_eq!(calls, 1);
    assert_eq!(journal.depth(), 1);
    assert_eq!(journal.entry_count(), 2);
    let retry = journal.rollback().unwrap();
    assert_eq!(retry, (2, 0));
    assert_eq!(env.get("x"), Ok(1));
    assert_eq!(env.get("y"), Ok(2));
    assert_eq!(journal.depth(), 0);
    assert_eq!(journal.entry_count(), 0);

    println!("{label}.inspector_panic_caught=true");
    println!("{label}.layer_retained_after_panic=true");
    println!("{label}.retry_restored={},{}", retry.0, retry.1);
    println!("{label}.final_state_correct=true");
    println!("{label}.inspector_retry=PASS");
}

fn borrow_conflict_retry(mode: JournalMode, label: &str) {
    let (env, mut journal) = setup(mode);
    let first = env
        .inspect(|state| {
            assert_eq!(state.get("x"), Some(10));
            assert_eq!(state.get("y"), Some(20));
            journal.rollback()
        })
        .unwrap();
    assert!(first.is_err());
    assert_eq!(journal.depth(), 1);
    assert_eq!(journal.entry_count(), 2);

    let retry = journal.rollback().unwrap();
    assert_eq!(retry, (2, 0));
    assert_eq!(env.get("x"), Ok(1));
    assert_eq!(env.get("y"), Ok(2));
    assert_eq!(journal.depth(), 0);
    assert_eq!(journal.entry_count(), 0);

    println!("{label}.borrow_conflict_returned_error=true");
    println!("{label}.layer_retained_after_conflict=true");
    println!("{label}.retry_restored={},{}", retry.0, retry.1);
    println!("{label}.final_state_correct=true");
    println!("{label}.borrow_retry=PASS");
}

fn main() {
    for (mode, label) in [
        (JournalMode::StrongPerEntry, "strong"),
        (JournalMode::TransactionRegistry, "registry"),
    ] {
        inspector_panic_retry(mode, label);
        borrow_conflict_retry(mode, label);
    }
    println!("ROLLBACK_RECOVERY=PASS");
}

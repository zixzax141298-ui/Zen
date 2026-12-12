use f01_rust_prototype::{Environment, JournalMode, MutationJournal};

fn run(mode: JournalMode, label: &str) {
    let env = Environment::new();
    let mut setup = MutationJournal::new(mode);
    env.define_var(&mut setup, "x", 1).unwrap();
    env.define_var(&mut setup, "y", 2).unwrap();

    let mut journal = MutationJournal::new(mode);
    journal.begin().unwrap();
    env.set(&mut journal, "x", 10).unwrap();
    journal.begin().unwrap();
    env.set(&mut journal, "y", 20).unwrap();

    let failed = env
        .inspect(|state| {
            assert_eq!(state.get("x"), Some(10));
            assert_eq!(state.get("y"), Some(20));
            journal.rollback()
        })
        .unwrap();
    assert!(failed.is_err());
    assert_eq!(journal.depth(), 2);
    assert_eq!(journal.entry_count(), 2);

    println!("{label}.borrow_conflict_rejected=true");
    println!("{label}.pending_depth={}", journal.depth());
    println!("{label}.pending_entries={}", journal.entry_count());

    let child_retry = journal.rollback().unwrap();
    assert_eq!(child_retry, (1, 0));
    assert_eq!(journal.depth(), 1);
    assert_eq!(journal.entry_count(), 1);
    assert_eq!(env.get("x"), Ok(10));
    assert_eq!(env.get("y"), Ok(2));

    let parent_retry = journal.rollback().unwrap();
    assert_eq!(parent_retry, (1, 0));
    assert_eq!(env.get("x"), Ok(1));
    assert_eq!(env.get("y"), Ok(2));
    assert_eq!(journal.depth(), 0);
    assert_eq!(journal.entry_count(), 0);

    println!("{label}.child_retry=PASS");
    println!("{label}.parent_retry=PASS");
    println!("{label}.final_state_correct=true");
}

fn main() {
    run(JournalMode::StrongPerEntry, "strong");
    run(JournalMode::TransactionRegistry, "registry");
    println!("BORROW_CONFLICT_NESTED_RECOVERY=PASS");
}

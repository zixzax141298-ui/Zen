use f01_rust_prototype::{Environment, JournalMode, MutationJournal};

#[test]
fn public_api_mutations_are_journaled_and_aliases_share_state() {
    for mode in [
        JournalMode::Weak,
        JournalMode::StrongPerEntry,
        JournalMode::TransactionRegistry,
    ] {
        let env = Environment::new();
        let alias = env.alias();
        let mut journal = MutationJournal::new(mode);

        env.define_var(&mut journal, "x", 10).unwrap();
        env.define_const(&mut journal, "fixed", 7).unwrap();
        assert_eq!(alias.get("x"), Ok(10));
        assert_eq!(alias.get("fixed"), Ok(7));
        assert_eq!(alias.is_const("fixed"), Ok(true));

        journal.begin().unwrap();
        alias.assign(&mut journal, "x", 20).unwrap();
        assert_eq!(env.get("x"), Ok(20));
        assert_eq!(journal.entry_count(), 1);

        assert_eq!(journal.rollback().unwrap(), (1, 0));
        assert_eq!(env.get("x"), Ok(10));
        assert_eq!(alias.get("x"), Ok(10));
        assert_eq!(env.get("fixed"), Ok(7));
    }
}

#[test]
fn inspection_is_read_only_but_can_hold_a_borrow_for_conflict_tests() {
    let env = Environment::new();
    let mut journal = MutationJournal::new(JournalMode::StrongPerEntry);
    env.define_var(&mut journal, "x", 1).unwrap();
    journal.begin().unwrap();
    env.set(&mut journal, "x", 2).unwrap();

    let conflict = env
        .inspect(|view| {
            assert_eq!(view.get("x"), Some(2));
            journal.rollback()
        })
        .unwrap();
    assert_eq!(conflict, Err("Storage is currently borrowed"));
    assert_eq!(journal.depth(), 1);
    assert_eq!(journal.rollback().unwrap(), (1, 0));
    assert_eq!(env.get("x"), Ok(1));
}

#[test]
fn weak_handle_exposes_liveness_without_storage_access() {
    let env = Environment::new();
    let weak = env.weak_storage();
    assert!(weak.is_alive());
    drop(env);
    assert!(!weak.is_alive());
}

#[test]
fn failed_rollback_fails_closed_through_public_api_until_retry() {
    use std::panic::{catch_unwind, AssertUnwindSafe};

    let env = Environment::new();
    let mut journal = MutationJournal::new(JournalMode::StrongPerEntry);
    env.define_var(&mut journal, "x", 1).unwrap();
    journal.begin().unwrap();
    env.set(&mut journal, "x", 2).unwrap();

    let failed = catch_unwind(AssertUnwindSafe(|| {
        let _ = journal.rollback_with_inspector(|state| {
            assert_eq!(state.get("x"), Some(1));
            panic!("injected inspector panic");
        });
    }));
    assert!(failed.is_err());
    assert_eq!(journal.depth(), 1);
    assert_eq!(env.get("x"), Err("Storage is currently rolling back"));
    assert_eq!(
        env.inspect(|state| state.get("x")),
        Err("Storage is currently rolling back")
    );
    assert!(env.set(&mut journal, "x", 3).is_err());
    assert!(journal.commit().is_err());

    assert_eq!(journal.rollback().unwrap(), (1, 0));
    assert_eq!(env.get("x"), Ok(1));
}

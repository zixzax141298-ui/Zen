use f01_rust_prototype::{Environment, JournalMode, MutationJournal};
use std::panic::{catch_unwind, AssertUnwindSafe};

fn modes() -> [JournalMode; 3] {
    [
        JournalMode::Weak,
        JournalMode::StrongPerEntry,
        JournalMode::TransactionRegistry,
    ]
}

#[test]
fn repeated_panic_at_every_rollback_position_is_recoverable() {
    const STORAGE_COUNT: usize = 4;
    const ENTRIES_PER_STORAGE: usize = 2;
    const TOTAL_ENTRIES: usize = STORAGE_COUNT * ENTRIES_PER_STORAGE;

    for mode in modes() {
        for fail_at in 1..=TOTAL_ENTRIES {
            let envs: Vec<Environment> = (0..STORAGE_COUNT).map(|_| Environment::new()).collect();

            for (index, env) in envs.iter().enumerate() {
                env.define_const(&mut MutationJournal::new(mode), "fixed", index as i64)
                    .unwrap();
            }

            let mut journal = MutationJournal::new(mode);
            journal.begin().unwrap();

            for (index, env) in envs.iter().enumerate() {
                env.define_var(&mut journal, "fixed", 100 + index as i64)
                    .unwrap();
                env.define_var(&mut journal, "fresh", 200 + index as i64)
                    .unwrap();
            }

            assert_eq!(journal.entry_count(), TOTAL_ENTRIES);

            let mut inspected = 0usize;

            let failed = catch_unwind(AssertUnwindSafe(|| {
                let _ = journal.rollback_with_inspector(|_| {
                    inspected += 1;

                    if inspected == fail_at {
                        panic!("injected panic at rollback position {fail_at}");
                    }
                });
            }));

            assert!(failed.is_err());
            assert_eq!(inspected, fail_at);
            assert_eq!(journal.depth(), 1);

            for env in &envs {
                assert_eq!(env.get("fixed"), Err("Storage is currently rolling back"));

                assert_eq!(
                    env.define_var(&mut journal, "blocked", 1),
                    Err("Storage is currently rolling back")
                );
            }

            assert!(journal.commit().is_err());
            assert!(journal.begin().is_err());

            let (restored, skipped) = journal.rollback().unwrap();

            assert_eq!((restored, skipped), (TOTAL_ENTRIES, 0));
            assert_eq!(journal.depth(), 0);

            for (index, env) in envs.iter().enumerate() {
                assert_eq!(env.get("fixed"), Ok(index as i64));
                assert_eq!(env.is_const("fixed"), Ok(true));
                assert_eq!(env.get("fresh"), Err("Undefined variable"));
                assert_eq!(env.contains("fresh"), Ok(false));
            }
        }
    }
}

#[test]
fn competing_journals_cannot_mutate_storage_until_owner_finishes() {
    for mode in modes() {
        let env = Environment::new();

        env.define_var(&mut MutationJournal::new(mode), "x", 1)
            .unwrap();

        let mut first = MutationJournal::new(mode);
        let mut second = MutationJournal::new(mode);

        first.begin().unwrap();
        env.assign(&mut first, "x", 10).unwrap();

        second.begin().unwrap();

        assert_eq!(
            env.assign(&mut second, "x", 20),
            Err("Storage is owned by another active journal")
        );

        assert_eq!(first.rollback().unwrap(), (1, 0));
        assert_eq!(env.get("x"), Ok(1));

        env.assign(&mut second, "x", 30).unwrap();
        assert_eq!(env.get("x"), Ok(30));

        assert_eq!(second.rollback().unwrap(), (1, 0));
        assert_eq!(env.get("x"), Ok(1));
    }
}

#[test]
fn dropping_journal_during_active_transaction_keeps_storage_fail_closed() {
    for mode in modes() {
        let env = Environment::new();

        env.define_var(&mut MutationJournal::new(mode), "x", 1)
            .unwrap();

        let mut abandoned = MutationJournal::new(mode);
        abandoned.begin().unwrap();

        env.assign(&mut abandoned, "x", 2).unwrap();

        drop(abandoned);

        assert_eq!(env.get("x"), Err("Storage is currently rolling back"));

        let mut replacement = MutationJournal::new(mode);
        replacement.begin().unwrap();

        assert_eq!(
            env.assign(&mut replacement, "x", 3),
            Err("Storage is currently rolling back")
        );

        assert_eq!(replacement.depth(), 1);
        assert_eq!(replacement.rollback().unwrap(), (0, 0));

        assert_eq!(env.get("x"), Err("Storage is currently rolling back"));
    }
}

#[test]
fn strong_ownership_is_released_after_all_storages_are_recovered() {
    for mode in [
        JournalMode::StrongPerEntry,
        JournalMode::TransactionRegistry,
    ] {
        let mut journal = MutationJournal::new(mode);

        let env_a = Environment::new();
        let env_b = Environment::new();

        let weak_a = env_a.weak_storage();
        let weak_b = env_b.weak_storage();

        env_a.define_var(&mut journal, "a", 1).unwrap();
        env_b.define_var(&mut journal, "b", 2).unwrap();

        journal.begin().unwrap();

        env_a.assign(&mut journal, "a", 10).unwrap();
        env_b.assign(&mut journal, "b", 20).unwrap();

        drop(env_a);
        drop(env_b);

        assert!(weak_a.is_alive());
        assert!(weak_b.is_alive());

        assert_eq!(journal.rollback().unwrap(), (2, 0));

        assert!(!weak_a.is_alive());
        assert!(!weak_b.is_alive());
    }
}

#[test]
fn repeated_panics_in_one_transaction_resume_without_replaying_entries() {
    const STORAGE_COUNT: usize = 4;
    const TOTAL_ENTRIES: usize = STORAGE_COUNT * 2;

    for mode in modes() {
        let envs: Vec<Environment> = (0..STORAGE_COUNT).map(|_| Environment::new()).collect();

        for (index, env) in envs.iter().enumerate() {
            env.define_const(&mut MutationJournal::new(mode), "fixed", index as i64)
                .unwrap();
        }

        let mut journal = MutationJournal::new(mode);
        journal.begin().unwrap();

        for (index, env) in envs.iter().enumerate() {
            env.define_var(&mut journal, "fixed", 100 + index as i64)
                .unwrap();
            env.define_var(&mut journal, "fresh", 200 + index as i64)
                .unwrap();
        }

        assert_eq!(journal.entry_count(), TOTAL_ENTRIES);

        let mut total_inspections = 0usize;

        for panic_number in 1..=TOTAL_ENTRIES {
            let mut inspections_this_attempt = 0usize;

            let failed = catch_unwind(AssertUnwindSafe(|| {
                let _ = journal.rollback_with_inspector(|_| {
                    inspections_this_attempt += 1;
                    total_inspections += 1;

                    panic!("injected repeated panic #{panic_number}");
                });
            }));

            assert!(failed.is_err(), "panic #{panic_number} was not caught");
            assert_eq!(inspections_this_attempt, 1);
            assert_eq!(total_inspections, panic_number);
            assert_eq!(journal.depth(), 1);

            for env in &envs {
                assert_eq!(env.get("fixed"), Err("Storage is currently rolling back"));
            }

            assert!(journal.commit().is_err());
        }

        assert_eq!(total_inspections, TOTAL_ENTRIES);

        let (restored, skipped) = journal.rollback().unwrap();

        assert_eq!((restored, skipped), (TOTAL_ENTRIES, 0));
        assert_eq!(journal.depth(), 0);

        for (index, env) in envs.iter().enumerate() {
            assert_eq!(env.get("fixed"), Ok(index as i64));
            assert_eq!(env.is_const("fixed"), Ok(true));
            assert_eq!(env.get("fresh"), Err("Undefined variable"));
            assert_eq!(env.contains("fresh"), Ok(false));
        }
    }
}

#[test]
fn nested_child_rollback_panic_preserves_parent_transaction() {
    for mode in modes() {
        let env = Environment::new();

        env.define_var(&mut MutationJournal::new(mode), "x", 1)
            .unwrap();

        let mut journal = MutationJournal::new(mode);

        // Parent transaction.
        journal.begin().unwrap();
        env.set(&mut journal, "x", 10).unwrap();
        env.define_var(&mut journal, "parent_only", 100).unwrap();

        assert_eq!(journal.depth(), 1);
        assert_eq!(journal.entry_count(), 2);

        // Nested child transaction.
        journal.begin().unwrap();
        env.set(&mut journal, "x", 20).unwrap();
        env.define_var(&mut journal, "child_only", 200).unwrap();

        assert_eq!(journal.depth(), 2);
        assert_eq!(journal.entry_count(), 4);
        assert_eq!(env.get("x"), Ok(20));

        // Interrupt child rollback with an inspector panic.
        let failed = catch_unwind(AssertUnwindSafe(|| {
            let _ = journal.rollback_with_inspector(|_| {
                panic!("injected nested rollback panic");
            });
        }));

        assert!(failed.is_err());

        // Child remains pending. Parent must not bypass recovery.
        assert_eq!(journal.depth(), 2);
        assert!(journal.commit().is_err());
        assert!(journal.begin().is_err());

        assert_eq!(env.get("x"), Err("Storage is currently rolling back"));

        assert!(env.set(&mut journal, "x", 999).is_err());

        // Retry child rollback.
        let (child_restored, child_skipped) = journal.rollback().unwrap();

        assert_eq!((child_restored, child_skipped), (2, 0));
        assert_eq!(journal.depth(), 1);
        assert_eq!(journal.entry_count(), 2);

        // Child state is gone, parent state is still intact.
        assert_eq!(env.get("x"), Ok(10));
        assert_eq!(env.get("parent_only"), Ok(100));
        assert_eq!(env.get("child_only"), Err("Undefined variable"));

        // Parent still owns the storage and can continue.
        env.set(&mut journal, "x", 11).unwrap();
        assert_eq!(env.get("x"), Ok(11));

        // Roll back parent to the original state.
        let (parent_restored, parent_skipped) = journal.rollback().unwrap();

        assert_eq!((parent_restored, parent_skipped), (2, 0));
        assert_eq!(journal.depth(), 0);

        assert_eq!(env.get("x"), Ok(1));
        assert_eq!(env.get("parent_only"), Err("Undefined variable"));
        assert_eq!(env.get("child_only"), Err("Undefined variable"));
    }
}

#[test]
fn nested_pending_rollback_abandonment_keeps_all_storage_fail_closed() {
    for mode in modes() {
        let parent_env = Environment::new();
        let child_env = Environment::new();

        parent_env
            .define_var(&mut MutationJournal::new(mode), "parent_x", 1)
            .unwrap();

        child_env
            .define_var(&mut MutationJournal::new(mode), "child_y", 2)
            .unwrap();

        let mut journal = MutationJournal::new(mode);

        // Parent owns the first storage.
        journal.begin().unwrap();
        parent_env.assign(&mut journal, "parent_x", 10).unwrap();

        // Child owns the second storage.
        journal.begin().unwrap();
        child_env.assign(&mut journal, "child_y", 20).unwrap();

        assert_eq!(journal.depth(), 2);
        assert_eq!(journal.entry_count(), 2);

        // Interrupt child rollback.
        let failed = catch_unwind(AssertUnwindSafe(|| {
            let _ = journal.rollback_with_inspector(|_| {
                panic!("abandon nested rollback");
            });
        }));

        assert!(failed.is_err());
        assert_eq!(journal.depth(), 2);

        // Abandon the only recovery handle.
        drop(journal);

        // Both parent and child storage must remain fail-closed.
        assert_eq!(
            parent_env.get("parent_x"),
            Err("Storage is currently rolling back")
        );

        assert_eq!(
            child_env.get("child_y"),
            Err("Storage is currently rolling back")
        );

        // A replacement journal must not bypass the pending state.
        let mut replacement = MutationJournal::new(mode);
        replacement.begin().unwrap();

        assert_eq!(
            parent_env.assign(&mut replacement, "parent_x", 100),
            Err("Storage is currently rolling back")
        );

        assert_eq!(
            child_env.assign(&mut replacement, "child_y", 200),
            Err("Storage is currently rolling back")
        );

        // Empty replacement rollback cannot recover abandoned entries.
        assert_eq!(replacement.rollback().unwrap(), (0, 0));

        // The original pending state must remain protected.
        assert_eq!(
            parent_env.get("parent_x"),
            Err("Storage is currently rolling back")
        );

        assert_eq!(
            child_env.get("child_y"),
            Err("Storage is currently rolling back")
        );
    }
}

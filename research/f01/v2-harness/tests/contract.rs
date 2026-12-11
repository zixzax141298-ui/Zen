use f01_v2_harness::{MutationTarget, RecoveryAuthority, RecoveryError};

fn binding(name: &str) -> MutationTarget {
    MutationTarget::Binding {
        storage_id: 1,
        name: name.to_owned(),
    }
}

fn array_element(object_id: u64, index: usize) -> MutationTarget {
    MutationTarget::ArrayElement { object_id, index }
}

fn object_field(object_id: u64, field: &str) -> MutationTarget {
    MutationTarget::ObjectField {
        object_id,
        field: field.to_owned(),
    }
}

#[test]
fn first_write_snapshot_is_deduplicated() {
    let authority = RecoveryAuthority::new();
    let target = binding("counter");

    authority.begin().unwrap();
    authority.write(target.clone(), 10).unwrap();
    authority.write(target.clone(), 20).unwrap();
    authority.write(target.clone(), 30).unwrap();

    assert_eq!(authority.journal_len(), 1);
    assert_eq!(authority.read(&target).unwrap(), Some(30));

    assert_eq!(authority.rollback().unwrap(), 1);
    assert_eq!(authority.read(&target).unwrap(), None);
}

#[test]
fn rollback_restores_original_value() {
    let authority = RecoveryAuthority::new();
    let target = binding("counter");

    authority.begin().unwrap();
    authority.write(target.clone(), 5).unwrap();
    authority.commit().unwrap();

    authority.begin().unwrap();
    authority.write(target.clone(), 99).unwrap();

    assert_eq!(authority.rollback().unwrap(), 1);
    assert_eq!(authority.read(&target).unwrap(), Some(5));
}

#[test]
fn selective_recovery_restores_only_requested_target() {
    let authority = RecoveryAuthority::new();
    let a = binding("a");
    let b = binding("b");

    authority.begin().unwrap();
    authority.write(a.clone(), 1).unwrap();
    authority.write(b.clone(), 2).unwrap();
    authority.commit().unwrap();

    authority.begin().unwrap();
    authority.write(a.clone(), 10).unwrap();
    authority.write(b.clone(), 20).unwrap();

    assert_eq!(authority.recover_selected(&[a.clone()]).unwrap(), 1);
    assert_eq!(authority.read(&a).unwrap(), Some(1));
    assert_eq!(authority.read(&b).unwrap(), Some(20));
    assert_eq!(authority.journal_len(), 1);

    assert_eq!(authority.rollback().unwrap(), 1);
    assert_eq!(authority.read(&a).unwrap(), Some(1));
    assert_eq!(authority.read(&b).unwrap(), Some(2));
}

#[test]
fn selected_target_can_be_mutated_again_after_recovery() {
    let authority = RecoveryAuthority::new();
    let target = binding("value");

    authority.begin().unwrap();
    authority.write(target.clone(), 1).unwrap();
    authority.commit().unwrap();

    authority.begin().unwrap();
    authority.write(target.clone(), 2).unwrap();

    assert_eq!(authority.recover_selected(&[target.clone()]).unwrap(), 1);
    assert_eq!(authority.read(&target).unwrap(), Some(1));

    authority.write(target.clone(), 3).unwrap();
    assert_eq!(authority.rollback().unwrap(), 1);
    assert_eq!(authority.read(&target).unwrap(), Some(1));
}

#[test]
fn child_commit_preserves_parent_original_snapshot() {
    let authority = RecoveryAuthority::new();
    let target = binding("value");

    authority.begin().unwrap();
    authority.write(target.clone(), 10).unwrap();

    authority.begin().unwrap();
    authority.write(target.clone(), 20).unwrap();
    authority.commit().unwrap();

    assert_eq!(authority.read(&target).unwrap(), Some(20));
    assert_eq!(authority.depth(), 1);

    authority.rollback().unwrap();
    assert_eq!(authority.read(&target).unwrap(), None);
}

#[test]
fn child_rollback_restores_child_savepoint() {
    let authority = RecoveryAuthority::new();
    let target = binding("value");

    authority.begin().unwrap();
    authority.write(target.clone(), 10).unwrap();

    authority.begin().unwrap();
    authority.write(target.clone(), 20).unwrap();
    authority.rollback().unwrap();

    assert_eq!(authority.read(&target).unwrap(), Some(10));
    assert_eq!(authority.depth(), 1);

    authority.rollback().unwrap();
    assert_eq!(authority.read(&target).unwrap(), None);
}

#[test]
fn authority_survives_transaction_handle_drop() {
    let authority = RecoveryAuthority::new();
    let target = binding("value");

    let handle = authority.begin().unwrap();
    assert_eq!(authority.current_transaction_id(), Some(handle.id()));

    authority.write(target.clone(), 42).unwrap();
    drop(handle);

    assert_eq!(authority.depth(), 1);
    assert_eq!(authority.rollback().unwrap(), 1);
    assert_eq!(authority.read(&target).unwrap(), None);
}

#[test]
fn failed_rollback_can_resume_without_replaying_completed_entries() {
    let authority = RecoveryAuthority::new();
    let a = binding("a");
    let b = binding("b");

    authority.begin().unwrap();
    authority.write(a.clone(), 1).unwrap();
    authority.write(b.clone(), 2).unwrap();
    authority.commit().unwrap();

    authority.begin().unwrap();
    authority.write(a.clone(), 10).unwrap();
    authority.write(b.clone(), 20).unwrap();

    let mut calls = 0usize;
    let first = authority.rollback_with(|_, _| {
        calls += 1;
        if calls == 2 {
            return Err(RecoveryError::InjectedFailure);
        }
        Ok(())
    });

    assert_eq!(first, Err(RecoveryError::InjectedFailure));
    assert_eq!(calls, 2);
    assert_eq!(authority.depth(), 1);

    // Partial recovery must not expose the intermediate state.
    assert_eq!(authority.read(&a), Err(RecoveryError::RollbackPending));
    assert_eq!(authority.read(&b), Err(RecoveryError::RollbackPending));
    assert_eq!(authority.journal_len(), 1);

    // Retry must restore only the remaining target.
    assert_eq!(authority.rollback().unwrap(), 1);

    // State becomes readable only after recovery has completed.
    assert_eq!(authority.read(&a).unwrap(), Some(1));
    assert_eq!(authority.read(&b).unwrap(), Some(2));
    assert_eq!(authority.depth(), 0);
}

#[test]
fn rollback_removes_new_binding() {
    let authority = RecoveryAuthority::new();
    let target = binding("new");

    authority.begin().unwrap();
    authority.write(target.clone(), 123).unwrap();

    assert_eq!(authority.read(&target).unwrap(), Some(123));
    authority.rollback().unwrap();
    assert_eq!(authority.read(&target).unwrap(), None);
}

#[test]
fn stable_target_types_cover_future_mutation_categories() {
    let binding_target = binding("x");
    let array_target = array_element(700, 3);
    let field_target = object_field(900, "name");

    assert_ne!(binding_target, array_target);
    assert_ne!(array_target, field_target);
    assert_ne!(binding_target, field_target);
}

#[test]
fn mutation_without_transaction_is_rejected() {
    let authority = RecoveryAuthority::new();

    assert_eq!(
        authority.write(binding("x"), 1),
        Err(RecoveryError::NoActiveTransaction)
    );
}

#[test]
fn recovery_pending_blocks_all_access_until_retry() {
    let authority = RecoveryAuthority::new();
    let a = binding("a");
    let b = binding("b");

    authority.begin().unwrap();
    authority.write(a.clone(), 1).unwrap();
    authority.write(b.clone(), 2).unwrap();
    authority.commit().unwrap();

    authority.begin().unwrap();
    authority.write(a.clone(), 10).unwrap();
    authority.write(b.clone(), 20).unwrap();

    let mut calls = 0usize;
    let failed = authority.rollback_with(|_, _| {
        calls += 1;
        if calls == 2 {
            return Err(RecoveryError::InjectedFailure);
        }
        Ok(())
    });

    assert_eq!(failed, Err(RecoveryError::InjectedFailure));
    assert_eq!(authority.depth(), 1);
    assert_eq!(authority.journal_len(), 1);

    // Reads cannot expose a partially recovered state.
    assert_eq!(authority.read(&a), Err(RecoveryError::RollbackPending));
    assert_eq!(authority.read(&b), Err(RecoveryError::RollbackPending));

    // All operations that can change state or transaction structure are blocked.
    assert_eq!(
        authority.write(a.clone(), 100),
        Err(RecoveryError::RollbackPending)
    );
    assert!(matches!(
        authority.begin(),
        Err(RecoveryError::RollbackPending)
    ));
    assert_eq!(authority.commit(), Err(RecoveryError::RollbackPending));
    assert_eq!(
        authority.recover_selected(&[a.clone()]),
        Err(RecoveryError::RollbackPending)
    );

    // Retry is the only permitted state operation.
    assert_eq!(authority.rollback().unwrap(), 1);
    assert_eq!(authority.depth(), 0);
    assert_eq!(authority.journal_len(), 0);

    assert_eq!(authority.read(&a).unwrap(), Some(1));
    assert_eq!(authority.read(&b).unwrap(), Some(2));
}

#[test]
fn reentrant_rollback_is_rejected_without_consuming_the_layer() {
    let authority = RecoveryAuthority::new();
    let target = binding("value");
    let nested_authority = authority.clone();

    authority.begin().unwrap();
    authority.write(target.clone(), 1).unwrap();
    authority.commit().unwrap();

    authority.begin().unwrap();
    authority.write(target.clone(), 2).unwrap();

    let outer = authority.rollback_with(|_, _| {
        assert_eq!(
            nested_authority.rollback(),
            Err(RecoveryError::RollbackInProgress)
        );
        Ok(())
    });

    assert_eq!(outer, Ok(1));
    assert_eq!(authority.depth(), 0);
    assert_eq!(authority.read(&target).unwrap(), Some(1));
}

#[test]
fn panic_during_rollback_preserves_pending_state_and_allows_retry() {
    use std::panic::{catch_unwind, AssertUnwindSafe};

    let authority = RecoveryAuthority::new();
    let a = binding("a");
    let b = binding("b");

    authority.begin().unwrap();
    authority.write(a.clone(), 1).unwrap();
    authority.write(b.clone(), 2).unwrap();
    authority.commit().unwrap();

    authority.begin().unwrap();
    authority.write(a.clone(), 10).unwrap();
    authority.write(b.clone(), 20).unwrap();

    let mut calls = 0usize;
    let panic_result = catch_unwind(AssertUnwindSafe(|| {
        let _ = authority.rollback_with(|_, _| {
            calls += 1;
            if calls == 2 {
                panic!("injected rollback callback panic");
            }
            Ok(())
        });
    }));

    assert!(panic_result.is_err());
    assert_eq!(authority.depth(), 1);
    assert_eq!(authority.journal_len(), 1);

    assert_eq!(authority.read(&a), Err(RecoveryError::RollbackPending));
    assert_eq!(authority.read(&b), Err(RecoveryError::RollbackPending));

    // The running guard must have reset during unwind.
    // Pending remains active, but a fresh rollback attempt is permitted.
    assert_eq!(authority.rollback(), Ok(1));

    assert_eq!(authority.depth(), 0);
    assert_eq!(authority.read(&a).unwrap(), Some(1));
    assert_eq!(authority.read(&b).unwrap(), Some(2));
}

#[test]
fn rollback_retries_correctly_after_every_failure_position() {
    for fail_after in 0usize..3 {
        let authority = RecoveryAuthority::new();
        let a = binding("a");
        let b = binding("b");
        let c = binding("c");

        // Establish committed baseline state.
        authority.begin().unwrap();
        authority.write(a.clone(), 1).unwrap();
        authority.write(b.clone(), 2).unwrap();
        authority.write(c.clone(), 3).unwrap();
        authority.commit().unwrap();

        // Mutate all three targets in a new transaction.
        authority.begin().unwrap();
        authority.write(a.clone(), 10).unwrap();
        authority.write(b.clone(), 20).unwrap();
        authority.write(c.clone(), 30).unwrap();

        let result = authority.rollback_with(|index, _target| {
            if index == fail_after {
                Err(RecoveryError::InjectedFailure)
            } else {
                Ok(())
            }
        });

        assert_eq!(
            result,
            Err(RecoveryError::InjectedFailure),
            "failure position {fail_after}"
        );

        let remaining = 3 - fail_after;
        assert_eq!(authority.depth(), 1, "failure position {fail_after}");
        assert_eq!(
            authority.journal_len(),
            remaining,
            "failure position {fail_after}"
        );

        assert_eq!(authority.read(&a), Err(RecoveryError::RollbackPending));
        assert_eq!(authority.read(&b), Err(RecoveryError::RollbackPending));
        assert_eq!(authority.read(&c), Err(RecoveryError::RollbackPending));

        assert_eq!(
            authority.rollback(),
            Ok(remaining),
            "retry at failure position {fail_after}"
        );

        assert_eq!(authority.depth(), 0);
        assert_eq!(authority.journal_len(), 0);
        assert_eq!(authority.read(&a).unwrap(), Some(1));
        assert_eq!(authority.read(&b).unwrap(), Some(2));
        assert_eq!(authority.read(&c).unwrap(), Some(3));
    }
}

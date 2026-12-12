use f01_v2_harness::graph::{GraphValue, ObjectId};
use f01_v2_harness::unified::{UnifiedAuthority, UnifiedError};
use f01_v2_harness::MutationTarget;

fn binding(name: &str) -> MutationTarget {
    MutationTarget::Binding {
        storage_id: 1,
        name: name.to_owned(),
    }
}

fn field_target(object_id: ObjectId, field: &str) -> MutationTarget {
    MutationTarget::ObjectField {
        object_id,
        field: field.to_owned(),
    }
}

fn establish_integer(auth: &UnifiedAuthority, name: &str, value: i64) {
    let handle = auth.begin().unwrap();
    auth.bind(binding(name), GraphValue::Integer(value))
        .unwrap();
    auth.commit().unwrap();
    assert_eq!(auth.depth(), 0);
    let _ = handle;
}

#[test]
fn binding_create_update_remove_and_restore_absent() {
    let auth = UnifiedAuthority::new();
    establish_integer(&auth, "kept", 1);

    let handle = auth.begin().unwrap();
    auth.bind(binding("kept"), GraphValue::Integer(9)).unwrap();
    auth.bind(binding("fresh"), GraphValue::Integer(4)).unwrap();
    auth.bind(binding("kept"), GraphValue::Integer(8)).unwrap();
    assert_eq!(auth.journal_len(), 2);

    auth.unbind(&binding("kept")).unwrap();
    assert_eq!(auth.read_binding(&binding("kept")).unwrap(), None);
    assert_eq!(auth.journal_len(), 2, "first before-image must stay");

    assert!(auth.rollback().unwrap() >= 2);
    assert_eq!(
        auth.read_binding(&binding("kept")).unwrap(),
        Some(GraphValue::Integer(1))
    );
    assert_eq!(auth.read_binding(&binding("fresh")).unwrap(), None);
    assert_eq!(auth.depth(), 0);
    drop(handle);
    assert_eq!(auth.depth(), 0);
}

#[test]
fn dropped_transaction_handle_does_not_roll_back() {
    let auth = UnifiedAuthority::new();
    establish_integer(&auth, "value", 1);
    {
        let handle = auth.begin().unwrap();
        auth.bind(binding("value"), GraphValue::Integer(2)).unwrap();
        drop(handle);
    }
    assert_eq!(auth.depth(), 1);
    assert_eq!(
        auth.read_binding(&binding("value")).unwrap(),
        Some(GraphValue::Integer(2))
    );
    auth.rollback().unwrap();
    assert_eq!(
        auth.read_binding(&binding("value")).unwrap(),
        Some(GraphValue::Integer(1))
    );
}

#[test]
fn first_write_keeps_original_before_image() {
    let auth = UnifiedAuthority::new();
    establish_integer(&auth, "counter", 1);

    auth.begin().unwrap();
    auth.bind(binding("counter"), GraphValue::Integer(2))
        .unwrap();
    auth.bind(binding("counter"), GraphValue::Integer(3))
        .unwrap();
    auth.bind(binding("counter"), GraphValue::Integer(4))
        .unwrap();
    assert_eq!(auth.journal_len(), 1);
    auth.rollback().unwrap();
    assert_eq!(
        auth.read_binding(&binding("counter")).unwrap(),
        Some(GraphValue::Integer(1))
    );
}

#[test]
fn array_update_preserves_identity_and_aliases() {
    let auth = UnifiedAuthority::new();
    let array = auth
        .create_array(vec![GraphValue::Integer(1), GraphValue::Integer(2)])
        .unwrap();
    auth.begin().unwrap();
    auth.bind(binding("left"), GraphValue::Object(array))
        .unwrap();
    auth.bind(binding("right"), GraphValue::Object(array))
        .unwrap();
    auth.commit().unwrap();

    auth.begin().unwrap();
    auth.set_array_element(array, 0, GraphValue::Integer(9))
        .unwrap();
    auth.set_array_element(array, 0, GraphValue::Integer(8))
        .unwrap();
    assert_eq!(auth.journal_len(), 1);
    assert_eq!(
        auth.read_binding(&binding("left")).unwrap(),
        Some(GraphValue::Object(array))
    );
    assert_eq!(
        auth.read_binding(&binding("right")).unwrap(),
        Some(GraphValue::Object(array))
    );
    assert_eq!(
        auth.read_array_element(array, 0).unwrap(),
        GraphValue::Integer(8)
    );

    auth.rollback().unwrap();
    assert_eq!(
        auth.read_array_element(array, 0).unwrap(),
        GraphValue::Integer(1)
    );
    assert_eq!(
        auth.read_array_element(array, 1).unwrap(),
        GraphValue::Integer(2)
    );
    assert_eq!(auth.contains_object(array).unwrap(), true);
    assert_eq!(
        auth.read_binding(&binding("left")).unwrap(),
        Some(GraphValue::Object(array))
    );
    assert_eq!(
        auth.read_binding(&binding("right")).unwrap(),
        Some(GraphValue::Object(array))
    );
}

#[test]
fn record_field_update_remove_and_restore() {
    let auth = UnifiedAuthority::new();
    let record = auth.create_record().unwrap();
    auth.begin().unwrap();
    auth.set_field(record, "kept", GraphValue::Integer(1))
        .unwrap();
    auth.set_field(record, "gone", GraphValue::Integer(2))
        .unwrap();
    auth.commit().unwrap();

    auth.begin().unwrap();
    auth.set_field(record, "kept", GraphValue::Integer(9))
        .unwrap();
    auth.set_field(record, "kept", GraphValue::Integer(8))
        .unwrap();
    auth.remove_field(record, "gone").unwrap();
    auth.set_field(record, "fresh", GraphValue::Integer(3))
        .unwrap();
    assert_eq!(auth.read_field(record, "gone").unwrap(), None);
    assert_eq!(auth.journal_len(), 3);

    auth.rollback().unwrap();
    assert_eq!(
        auth.read_field(record, "kept").unwrap(),
        Some(GraphValue::Integer(1))
    );
    assert_eq!(
        auth.read_field(record, "gone").unwrap(),
        Some(GraphValue::Integer(2))
    );
    assert_eq!(auth.read_field(record, "fresh").unwrap(), None);
    assert_eq!(auth.contains_object(record).unwrap(), true);
}

#[test]
fn nested_child_rollback_preserves_parent_savepoint() {
    let auth = UnifiedAuthority::new();
    establish_integer(&auth, "value", 1);
    let record = auth.create_record().unwrap();

    auth.begin().unwrap();
    auth.bind(binding("value"), GraphValue::Integer(2)).unwrap();
    auth.set_field(record, "n", GraphValue::Integer(2)).unwrap();
    let parent_journal = auth.journal_len();

    auth.begin().unwrap();
    auth.bind(binding("value"), GraphValue::Integer(3)).unwrap();
    auth.set_field(record, "n", GraphValue::Integer(3)).unwrap();
    auth.set_field(record, "child_only", GraphValue::Integer(1))
        .unwrap();
    let child_array = auth.create_array(vec![GraphValue::Integer(7)]).unwrap();
    assert_eq!(auth.depth(), 2);
    auth.rollback().unwrap();

    assert_eq!(auth.depth(), 1);
    assert_eq!(auth.journal_len(), parent_journal);
    assert_eq!(
        auth.read_binding(&binding("value")).unwrap(),
        Some(GraphValue::Integer(2))
    );
    assert_eq!(
        auth.read_field(record, "n").unwrap(),
        Some(GraphValue::Integer(2))
    );
    assert_eq!(auth.read_field(record, "child_only").unwrap(), None);
    assert_eq!(auth.contains_object(child_array).unwrap(), false);
    assert_eq!(auth.contains_object(record).unwrap(), true);

    auth.rollback().unwrap();
    assert_eq!(
        auth.read_binding(&binding("value")).unwrap(),
        Some(GraphValue::Integer(1))
    );
    assert_eq!(auth.read_field(record, "n").unwrap(), None);
    assert_eq!(auth.depth(), 0);
}

#[test]
fn nested_commit_then_parent_rollback_restores_parent_begin() {
    let auth = UnifiedAuthority::new();
    establish_integer(&auth, "value", 1);

    auth.begin().unwrap();
    let parent_record = auth.create_record().unwrap();
    auth.bind(binding("value"), GraphValue::Integer(10))
        .unwrap();
    auth.set_field(parent_record, "n", GraphValue::Integer(10))
        .unwrap();

    auth.begin().unwrap();
    let child_record = auth.create_record().unwrap();
    auth.bind(binding("value"), GraphValue::Integer(20))
        .unwrap();
    auth.bind(binding("child"), GraphValue::Object(child_record))
        .unwrap();
    auth.set_field(parent_record, "n", GraphValue::Integer(20))
        .unwrap();
    auth.set_field(child_record, "x", GraphValue::Integer(1))
        .unwrap();
    auth.commit().unwrap();

    assert_eq!(auth.depth(), 1);
    assert_eq!(
        auth.read_binding(&binding("value")).unwrap(),
        Some(GraphValue::Integer(20))
    );
    assert!(auth.journal_len() >= 3);
    assert_eq!(auth.contains_object(child_record).unwrap(), true);

    auth.rollback().unwrap();
    assert_eq!(auth.depth(), 0);
    assert_eq!(
        auth.read_binding(&binding("value")).unwrap(),
        Some(GraphValue::Integer(1))
    );
    assert_eq!(auth.read_binding(&binding("child")).unwrap(), None);
    assert_eq!(auth.contains_object(parent_record).unwrap(), false);
    assert_eq!(auth.contains_object(child_record).unwrap(), false);
    assert_eq!(auth.object_count(), 0);

    let next = auth.create_record().unwrap();
    assert_ne!(next, parent_record);
    assert_ne!(next, child_record);
}

#[test]
fn allocation_ownership_transfers_and_ids_are_not_reused() {
    let auth = UnifiedAuthority::new();
    let outside = auth.create_record().unwrap();

    auth.begin().unwrap();
    let parent_owned = auth.create_record().unwrap();
    auth.begin().unwrap();
    let child_owned = auth
        .create_array(vec![GraphValue::Object(parent_owned)])
        .unwrap();
    auth.rollback().unwrap();
    assert_eq!(auth.contains_object(parent_owned).unwrap(), true);
    assert_eq!(auth.contains_object(child_owned).unwrap(), false);
    assert_eq!(auth.contains_object(outside).unwrap(), true);

    auth.begin().unwrap();
    let transferred = auth.create_record().unwrap();
    auth.commit().unwrap();
    assert_eq!(auth.contains_object(transferred).unwrap(), true);
    auth.rollback().unwrap();
    assert_eq!(auth.contains_object(parent_owned).unwrap(), false);
    assert_eq!(auth.contains_object(transferred).unwrap(), false);
    assert_eq!(auth.contains_object(outside).unwrap(), true);

    let fresh = auth.create_record().unwrap();
    assert_ne!(fresh, parent_owned);
    assert_ne!(fresh, child_owned);
    assert_ne!(fresh, transferred);
}

#[test]
fn selective_recovery_preserves_journal_and_unrelated_mutations() {
    let auth = UnifiedAuthority::new();
    establish_integer(&auth, "a", 1);
    establish_integer(&auth, "b", 2);
    let record = auth.create_record().unwrap();
    auth.begin().unwrap();
    auth.set_field(record, "kept", GraphValue::Integer(1))
        .unwrap();
    auth.commit().unwrap();

    auth.begin().unwrap();
    auth.bind(binding("a"), GraphValue::Integer(10)).unwrap();
    auth.bind(binding("b"), GraphValue::Integer(20)).unwrap();
    auth.set_field(record, "kept", GraphValue::Integer(10))
        .unwrap();
    auth.set_field(record, "extra", GraphValue::Integer(5))
        .unwrap();
    let before_len = auth.journal_len();
    assert_eq!(before_len, 4);

    let a = binding("a");
    let unknown = MutationTarget::ArrayElement {
        object_id: record,
        index: 99,
    };
    let restored = auth
        .recover_selected(&[a.clone(), a.clone(), unknown, binding("missing")])
        .unwrap();
    assert_eq!(restored, 1);
    assert_eq!(auth.journal_len(), before_len);
    assert_eq!(
        auth.read_binding(&binding("a")).unwrap(),
        Some(GraphValue::Integer(1))
    );
    assert_eq!(
        auth.read_binding(&binding("b")).unwrap(),
        Some(GraphValue::Integer(20))
    );
    assert_eq!(
        auth.read_field(record, "kept").unwrap(),
        Some(GraphValue::Integer(10))
    );

    auth.bind(binding("a"), GraphValue::Integer(30)).unwrap();
    assert_eq!(auth.journal_len(), before_len);
    auth.rollback().unwrap();
    assert_eq!(
        auth.read_binding(&binding("a")).unwrap(),
        Some(GraphValue::Integer(1))
    );
    assert_eq!(
        auth.read_binding(&binding("b")).unwrap(),
        Some(GraphValue::Integer(2))
    );
    assert_eq!(
        auth.read_field(record, "kept").unwrap(),
        Some(GraphValue::Integer(1))
    );
    assert_eq!(auth.read_field(record, "extra").unwrap(), None);
}

#[test]
fn selective_recovery_handles_absent_fields_removed_fields_and_new_objects() {
    let auth = UnifiedAuthority::new();
    let record = auth.create_record().unwrap();
    auth.begin().unwrap();
    auth.set_field(record, "stable", GraphValue::Integer(1))
        .unwrap();
    auth.set_field(record, "drop", GraphValue::Integer(2))
        .unwrap();
    auth.commit().unwrap();

    auth.begin().unwrap();
    let created = auth.create_record().unwrap();
    auth.set_field(created, "temp", GraphValue::Integer(7))
        .unwrap();
    auth.bind(binding("created"), GraphValue::Object(created))
        .unwrap();
    auth.remove_field(record, "drop").unwrap();
    auth.set_field(record, "added", GraphValue::Integer(3))
        .unwrap();
    auth.set_field(record, "stable", GraphValue::Integer(9))
        .unwrap();

    let journal = auth.journal_len();
    let restored = auth
        .recover_selected(&[
            field_target(record, "drop"),
            field_target(record, "added"),
            field_target(created, "temp"),
        ])
        .unwrap();
    assert_eq!(restored, 3);
    assert_eq!(auth.journal_len(), journal);
    assert_eq!(
        auth.read_field(record, "drop").unwrap(),
        Some(GraphValue::Integer(2))
    );
    assert_eq!(auth.read_field(record, "added").unwrap(), None);
    assert_eq!(auth.read_field(created, "temp").unwrap(), None);
    assert_eq!(
        auth.read_field(record, "stable").unwrap(),
        Some(GraphValue::Integer(9)),
        "unrelated field mutation stays"
    );
    assert_eq!(auth.contains_object(created).unwrap(), true);

    auth.rollback().unwrap();
    assert_eq!(auth.contains_object(created).unwrap(), false);
    assert_eq!(auth.read_binding(&binding("created")).unwrap(), None);
    assert_eq!(
        auth.read_field(record, "stable").unwrap(),
        Some(GraphValue::Integer(1))
    );
    assert_eq!(
        auth.read_field(record, "drop").unwrap(),
        Some(GraphValue::Integer(2))
    );
    assert_eq!(auth.read_field(record, "added").unwrap(), None);
}

#[test]
fn gc_preserves_reachable_cycles_and_rejects_active_transaction() {
    let auth = UnifiedAuthority::new();
    let left = auth.create_record().unwrap();
    let right = auth.create_record().unwrap();
    let kept = auth.create_record().unwrap();

    auth.begin().unwrap();
    auth.set_field(left, "next", GraphValue::Object(right))
        .unwrap();
    auth.set_field(right, "next", GraphValue::Object(left))
        .unwrap();
    auth.set_field(kept, "n", GraphValue::Integer(4)).unwrap();
    auth.bind(binding("root"), GraphValue::Object(kept))
        .unwrap();
    assert_eq!(auth.collect_garbage(), Err(UnifiedError::TransactionActive));
    assert_eq!(auth.object_count(), 3);
    auth.commit().unwrap();

    let collected = auth.collect_garbage().unwrap();
    assert_eq!(collected, 2);
    assert_eq!(auth.contains_object(left).unwrap(), false);
    assert_eq!(auth.contains_object(right).unwrap(), false);
    assert_eq!(auth.contains_object(kept).unwrap(), true);
    assert_eq!(
        auth.read_field(kept, "n").unwrap(),
        Some(GraphValue::Integer(4))
    );

    auth.begin().unwrap();
    let provisional = auth.create_record().unwrap();
    auth.set_field(provisional, "n", GraphValue::Integer(1))
        .unwrap();
    assert_eq!(auth.collect_garbage(), Err(UnifiedError::TransactionActive));
    assert_eq!(auth.contains_object(provisional).unwrap(), true);
    auth.rollback().unwrap();
    assert_eq!(auth.contains_object(provisional).unwrap(), false);
    assert_eq!(auth.contains_object(kept).unwrap(), true);
}

#[cfg(feature = "test-hooks")]
#[test]
fn rollback_failure_preserves_pending_journal_and_retry_completes() {
    let auth = UnifiedAuthority::new();
    let record = auth.create_record().unwrap();
    let array = auth.create_array(vec![GraphValue::Integer(5)]).unwrap();
    establish_integer(&auth, "a", 1);
    establish_integer(&auth, "b", 2);
    establish_integer(&auth, "c", 3);

    auth.begin().unwrap();
    auth.set_field(record, "n", GraphValue::Integer(1)).unwrap();
    auth.commit().unwrap();

    auth.begin().unwrap();
    let allocated = auth.create_record().unwrap();
    auth.bind(binding("a"), GraphValue::Integer(10)).unwrap();
    auth.bind(binding("b"), GraphValue::Integer(20)).unwrap();
    auth.bind(binding("c"), GraphValue::Integer(30)).unwrap();
    auth.set_field(record, "n", GraphValue::Integer(99))
        .unwrap();
    auth.set_array_element(array, 0, GraphValue::Integer(99))
        .unwrap();
    auth.bind(binding("temp"), GraphValue::Object(allocated))
        .unwrap();
    let journal_before = auth.journal_len();
    assert_eq!(journal_before, 6);
    let objects_before = auth.object_count();
    assert_eq!(objects_before, 3);

    let failed = auth.rollback_with_failure_after(1);
    assert_eq!(failed, Err(UnifiedError::InjectedFailure));
    assert_eq!(auth.depth(), 1);
    assert_eq!(auth.journal_len(), journal_before - 1);
    assert_eq!(
        auth.object_count(),
        objects_before,
        "allocations stay until every before-image is restored"
    );

    assert_eq!(
        auth.read_binding(&binding("a")),
        Err(UnifiedError::RollbackPending)
    );
    assert_eq!(
        auth.bind(binding("a"), GraphValue::Integer(0)),
        Err(UnifiedError::RollbackPending)
    );
    assert_eq!(auth.begin().map(|_| ()), Err(UnifiedError::RollbackPending));
    assert_eq!(auth.commit(), Err(UnifiedError::RollbackPending));
    assert_eq!(auth.create_record(), Err(UnifiedError::RollbackPending));
    assert_eq!(
        auth.recover_selected(&[binding("a")]),
        Err(UnifiedError::RollbackPending)
    );
    assert_eq!(auth.collect_garbage(), Err(UnifiedError::RollbackPending));
    assert_eq!(
        auth.set_field(record, "n", GraphValue::Integer(0)),
        Err(UnifiedError::RollbackPending)
    );
    assert_eq!(auth.depth(), 1);

    let remaining = auth.rollback().unwrap();
    assert_eq!(remaining, journal_before - 1);
    assert_eq!(auth.depth(), 0);
    assert_eq!(auth.journal_len(), 0);
    assert_eq!(
        auth.read_binding(&binding("a")).unwrap(),
        Some(GraphValue::Integer(1))
    );
    assert_eq!(
        auth.read_binding(&binding("b")).unwrap(),
        Some(GraphValue::Integer(2))
    );
    assert_eq!(
        auth.read_binding(&binding("c")).unwrap(),
        Some(GraphValue::Integer(3))
    );
    assert_eq!(auth.read_binding(&binding("temp")).unwrap(), None);
    assert_eq!(
        auth.read_field(record, "n").unwrap(),
        Some(GraphValue::Integer(1))
    );
    assert_eq!(
        auth.read_array_element(array, 0).unwrap(),
        GraphValue::Integer(5)
    );
    assert_eq!(auth.contains_object(allocated).unwrap(), false);
    assert_eq!(auth.contains_object(record).unwrap(), true);
    assert_eq!(auth.contains_object(array).unwrap(), true);
    assert_eq!(auth.object_count(), 2);
}

use f01_v2_harness::graph::{GraphAuthority, GraphError, GraphValue};
use f01_v2_harness::MutationTarget;

fn binding(name: &str) -> MutationTarget {
    MutationTarget::Binding {
        storage_id: 1,
        name: name.to_owned(),
    }
}

fn object(value: Option<GraphValue>) -> u64 {
    match value {
        Some(GraphValue::Object(id)) => id,
        other => panic!("expected object reference, got {other:?}"),
    }
}

#[test]
fn aliases_share_one_object_identity_and_mutation() {
    let graph = GraphAuthority::new();
    let array = graph.create_array(vec![GraphValue::Integer(10)]).unwrap();

    graph.begin().unwrap();
    graph
        .bind(binding("left"), GraphValue::Object(array))
        .unwrap();
    graph
        .bind(binding("right"), GraphValue::Object(array))
        .unwrap();
    graph.commit().unwrap();

    assert_eq!(
        object(graph.read_binding(&binding("left")).unwrap()),
        object(graph.read_binding(&binding("right")).unwrap())
    );

    graph.begin().unwrap();
    graph
        .set_array_element(array, 0, GraphValue::Integer(99))
        .unwrap();
    graph.commit().unwrap();

    assert_eq!(
        graph.read_array_element(array, 0).unwrap(),
        GraphValue::Integer(99)
    );
}

#[test]
fn nested_arrays_restore_element_mutations() {
    let graph = GraphAuthority::new();
    let inner = graph.create_array(vec![GraphValue::Integer(7)]).unwrap();
    let outer = graph.create_array(vec![GraphValue::Object(inner)]).unwrap();

    graph.begin().unwrap();
    graph
        .bind(binding("root"), GraphValue::Object(outer))
        .unwrap();
    graph.commit().unwrap();

    graph.begin().unwrap();
    graph
        .set_array_element(inner, 0, GraphValue::Integer(70))
        .unwrap();

    assert_eq!(
        graph.read_array_element(inner, 0).unwrap(),
        GraphValue::Integer(70)
    );

    assert_eq!(graph.rollback().unwrap(), 1);
    assert_eq!(
        graph.read_array_element(inner, 0).unwrap(),
        GraphValue::Integer(7)
    );
}

#[test]
fn record_field_mutation_is_restored() {
    let graph = GraphAuthority::new();
    let record = graph.create_record().unwrap();

    graph.begin().unwrap();
    graph
        .bind(binding("record"), GraphValue::Object(record))
        .unwrap();
    graph
        .set_field(record, "score", GraphValue::Integer(10))
        .unwrap();
    graph.commit().unwrap();

    graph.begin().unwrap();
    graph
        .set_field(record, "score", GraphValue::Integer(100))
        .unwrap();

    assert_eq!(
        graph.read_field(record, "score").unwrap(),
        Some(GraphValue::Integer(100))
    );

    graph.rollback().unwrap();
    assert_eq!(
        graph.read_field(record, "score").unwrap(),
        Some(GraphValue::Integer(10))
    );
}

#[test]
fn replacing_binding_restores_original_object_identity() {
    let graph = GraphAuthority::new();
    let original = graph.create_record().unwrap();
    let replacement = graph.create_record().unwrap();

    graph.begin().unwrap();
    graph
        .bind(binding("root"), GraphValue::Object(original))
        .unwrap();
    graph.commit().unwrap();

    graph.begin().unwrap();
    graph
        .bind(binding("root"), GraphValue::Object(replacement))
        .unwrap();

    assert_eq!(
        object(graph.read_binding(&binding("root")).unwrap()),
        replacement
    );

    graph.rollback().unwrap();

    assert_eq!(
        object(graph.read_binding(&binding("root")).unwrap()),
        original
    );
}

#[test]
fn indirect_cycle_is_retained_while_reachable_and_reclaimed_after_root_removal() {
    let graph = GraphAuthority::new();
    let a = graph.create_record().unwrap();
    let b = graph.create_record().unwrap();

    graph.begin().unwrap();
    graph.bind(binding("root"), GraphValue::Object(a)).unwrap();
    graph.set_field(a, "next", GraphValue::Object(b)).unwrap();
    graph.set_field(b, "next", GraphValue::Object(a)).unwrap();
    graph.commit().unwrap();

    assert_eq!(graph.object_count(), 2);
    assert_eq!(graph.collect_garbage().unwrap(), 0);

    graph.begin().unwrap();
    graph.unbind(&binding("root")).unwrap();
    graph.commit().unwrap();

    assert_eq!(graph.collect_garbage().unwrap(), 2);
    assert!(!graph.contains_object(a).unwrap());
    assert!(!graph.contains_object(b).unwrap());
}

#[test]
fn second_external_root_keeps_entire_cycle_alive() {
    let graph = GraphAuthority::new();
    let a = graph.create_record().unwrap();
    let b = graph.create_record().unwrap();

    graph.begin().unwrap();
    graph
        .bind(binding("root_a"), GraphValue::Object(a))
        .unwrap();
    graph
        .bind(binding("root_b"), GraphValue::Object(b))
        .unwrap();
    graph.set_field(a, "next", GraphValue::Object(b)).unwrap();
    graph.set_field(b, "next", GraphValue::Object(a)).unwrap();
    graph.commit().unwrap();

    graph.begin().unwrap();
    graph.unbind(&binding("root_a")).unwrap();
    graph.commit().unwrap();

    assert_eq!(graph.collect_garbage().unwrap(), 0);
    assert!(graph.contains_object(a).unwrap());
    assert!(graph.contains_object(b).unwrap());

    graph.begin().unwrap();
    graph.unbind(&binding("root_b")).unwrap();
    graph.commit().unwrap();

    assert_eq!(graph.collect_garbage().unwrap(), 2);
}

#[test]
fn garbage_collection_is_blocked_during_active_transaction() {
    let graph = GraphAuthority::new();
    let object_id = graph.create_record().unwrap();

    graph.begin().unwrap();
    graph
        .bind(binding("root"), GraphValue::Object(object_id))
        .unwrap();

    assert_eq!(graph.collect_garbage(), Err(GraphError::TransactionActive));

    graph.rollback().unwrap();
    assert_eq!(graph.collect_garbage().unwrap(), 1);
}

#[test]
fn nested_commit_and_outer_rollback_restore_graph_mutations() {
    let graph = GraphAuthority::new();
    let record = graph.create_record().unwrap();

    graph.begin().unwrap();
    graph
        .bind(binding("root"), GraphValue::Object(record))
        .unwrap();
    graph
        .set_field(record, "value", GraphValue::Integer(1))
        .unwrap();
    graph.commit().unwrap();

    graph.begin().unwrap();
    graph
        .set_field(record, "value", GraphValue::Integer(2))
        .unwrap();

    graph.begin().unwrap();
    graph
        .set_field(record, "value", GraphValue::Integer(3))
        .unwrap();
    graph.commit().unwrap();

    assert_eq!(
        graph.read_field(record, "value").unwrap(),
        Some(GraphValue::Integer(3))
    );

    graph.rollback().unwrap();

    assert_eq!(
        graph.read_field(record, "value").unwrap(),
        Some(GraphValue::Integer(1))
    );
}

#[test]
fn missing_object_reference_is_rejected() {
    let graph = GraphAuthority::new();

    graph.begin().unwrap();
    assert_eq!(
        graph.bind(binding("bad"), GraphValue::Object(999)),
        Err(GraphError::MissingObject(999))
    );
    graph.rollback().unwrap();
}

#[test]
fn array_and_record_operations_reject_wrong_object_kind() {
    let graph = GraphAuthority::new();
    let array = graph.create_array(vec![]).unwrap();
    let record = graph.create_record().unwrap();

    graph.begin().unwrap();

    assert_eq!(
        graph.set_field(array, "x", GraphValue::Integer(1)),
        Err(GraphError::WrongObjectKind(array))
    );

    assert_eq!(
        graph.set_array_element(record, 0, GraphValue::Integer(1)),
        Err(GraphError::WrongObjectKind(record))
    );

    graph.rollback().unwrap();
}

#[cfg(feature = "test-hooks")]
#[test]
fn partial_rollback_failure_retries_only_unfinished_snapshots() {
    let graph = GraphAuthority::new();
    let record = graph.create_record().unwrap();
    let array = graph.create_array(vec![GraphValue::Integer(10)]).unwrap();

    graph.begin().unwrap();
    graph
        .bind(binding("root"), GraphValue::Object(record))
        .unwrap();
    graph
        .set_field(record, "score", GraphValue::Integer(1))
        .unwrap();
    graph
        .set_array_element(array, 0, GraphValue::Integer(10))
        .unwrap();
    graph.commit().unwrap();

    graph.begin().unwrap();
    graph
        .bind(binding("root"), GraphValue::Object(array))
        .unwrap();
    graph
        .set_field(record, "score", GraphValue::Integer(99))
        .unwrap();
    graph
        .set_array_element(array, 0, GraphValue::Integer(99))
        .unwrap();

    // Reverse key order restores ObjectField first, then injects failure.
    assert_eq!(
        graph.rollback_with_failure_after(1),
        Err(GraphError::InjectedFailure)
    );

    // Retry must process only the two snapshots not yet completed.
    assert_eq!(graph.rollback().unwrap(), 2);

    assert_eq!(
        graph.read_binding(&binding("root")).unwrap(),
        Some(GraphValue::Object(record))
    );
    assert_eq!(
        graph.read_field(record, "score").unwrap(),
        Some(GraphValue::Integer(1))
    );
    assert_eq!(
        graph.read_array_element(array, 0).unwrap(),
        GraphValue::Integer(10)
    );
    assert_eq!(graph.depth(), 0);
}

#[cfg(feature = "test-hooks")]
#[test]
fn rollback_pending_blocks_reads_mutations_and_new_transactions() {
    let graph = GraphAuthority::new();
    let record = graph.create_record().unwrap();
    let array = graph.create_array(vec![GraphValue::Integer(5)]).unwrap();

    graph.begin().unwrap();
    graph
        .bind(binding("root"), GraphValue::Object(record))
        .unwrap();
    graph
        .set_field(record, "value", GraphValue::Integer(1))
        .unwrap();

    assert_eq!(
        graph.rollback_with_failure_after(0),
        Err(GraphError::InjectedFailure)
    );

    // Reads must not disguise a locked graph as absent or empty.
    assert_eq!(
        graph.read_binding(&binding("root")),
        Err(GraphError::RollbackPending)
    );
    assert_eq!(
        graph.read_field(record, "value"),
        Err(GraphError::RollbackPending)
    );
    assert_eq!(
        graph.read_array_element(array, 0),
        Err(GraphError::RollbackPending)
    );
    assert_eq!(
        graph.contains_object(record),
        Err(GraphError::RollbackPending)
    );

    // Every operation that could change or collect graph state is blocked.
    assert_eq!(graph.begin(), Err(GraphError::RollbackPending));
    assert_eq!(graph.create_record(), Err(GraphError::RollbackPending));
    assert_eq!(graph.create_array(vec![]), Err(GraphError::RollbackPending));
    assert_eq!(graph.commit(), Err(GraphError::RollbackPending));
    assert_eq!(
        graph.bind(binding("other"), GraphValue::Integer(2)),
        Err(GraphError::RollbackPending)
    );
    assert_eq!(
        graph.unbind(&binding("root")),
        Err(GraphError::RollbackPending)
    );

    // Recovery state takes precedence over target validation.
    let invalid_binding_target = MutationTarget::ArrayElement {
        object_id: record,
        index: 0,
    };
    assert_eq!(
        graph.bind(invalid_binding_target.clone(), GraphValue::Integer(3)),
        Err(GraphError::RollbackPending)
    );
    assert_eq!(
        graph.unbind(&invalid_binding_target),
        Err(GraphError::RollbackPending)
    );
    assert_eq!(
        graph.set_field(u64::MAX, "value", GraphValue::Integer(2)),
        Err(GraphError::RollbackPending)
    );

    assert_eq!(
        graph.set_field(record, "value", GraphValue::Integer(2)),
        Err(GraphError::RollbackPending)
    );
    assert_eq!(
        graph.set_array_element(array, 0, GraphValue::Integer(2)),
        Err(GraphError::RollbackPending)
    );
    assert_eq!(graph.collect_garbage(), Err(GraphError::RollbackPending));

    // The authority remains recoverable. Once retry succeeds, access resumes.
    assert_eq!(graph.rollback().unwrap(), 2);
    assert_eq!(graph.depth(), 0);
    assert_eq!(graph.read_binding(&binding("root")).unwrap(), None);
    assert_eq!(graph.read_field(record, "value").unwrap(), None);
    assert!(graph.contains_object(record).unwrap());
}

#[cfg(feature = "test-hooks")]
#[test]
fn graph_rollback_recovers_from_every_failure_position() {
    // Positions 0, 1, and 2 inject failure.
    // Position 3 is the complete-success control.
    for fail_after in 0usize..=3 {
        let graph = GraphAuthority::new();
        let record = graph.create_record().unwrap();
        let array = graph.create_array(vec![GraphValue::Integer(10)]).unwrap();

        // Establish the baseline graph.
        graph.begin().unwrap();
        graph
            .bind(binding("root"), GraphValue::Object(record))
            .unwrap();
        graph
            .set_field(record, "score", GraphValue::Integer(1))
            .unwrap();
        graph
            .set_array_element(array, 0, GraphValue::Integer(10))
            .unwrap();
        graph.commit().unwrap();

        // Mutate all three target categories.
        graph.begin().unwrap();
        graph
            .bind(binding("root"), GraphValue::Object(array))
            .unwrap();
        graph
            .set_field(record, "score", GraphValue::Integer(99))
            .unwrap();
        graph
            .set_array_element(array, 0, GraphValue::Integer(99))
            .unwrap();

        let result = graph.rollback_with_failure_after(fail_after);

        if fail_after < 3 {
            assert_eq!(
                result,
                Err(GraphError::InjectedFailure),
                "failure position {fail_after}"
            );

            assert_eq!(graph.depth(), 1, "failure position {fail_after}");

            // Pending recovery must block all graph reads.
            assert_eq!(
                graph.read_binding(&binding("root")),
                Err(GraphError::RollbackPending)
            );
            assert_eq!(
                graph.read_field(record, "score"),
                Err(GraphError::RollbackPending)
            );
            assert_eq!(
                graph.read_array_element(array, 0),
                Err(GraphError::RollbackPending)
            );

            // Retry must restore only the unfinished snapshots.
            let remaining = 3 - fail_after;
            assert_eq!(
                graph.rollback(),
                Ok(remaining),
                "retry at failure position {fail_after}"
            );
        } else {
            assert_eq!(result, Ok(3));
        }

        // All three targets must match the original baseline.
        assert_eq!(graph.depth(), 0);
        assert_eq!(
            graph.read_binding(&binding("root")).unwrap(),
            Some(GraphValue::Object(record))
        );
        assert_eq!(
            graph.read_field(record, "score").unwrap(),
            Some(GraphValue::Integer(1))
        );
        assert_eq!(
            graph.read_array_element(array, 0).unwrap(),
            GraphValue::Integer(10)
        );

        // Both objects must still exist after restoration.
        assert!(graph.contains_object(record).unwrap());
        assert!(graph.contains_object(array).unwrap());
    }
}

#[test]
fn rollback_deletes_unrooted_objects_allocated_by_transaction() {
    let graph = GraphAuthority::new();

    graph.begin().unwrap();
    let array = graph.create_array(vec![GraphValue::Integer(1)]).unwrap();
    let record = graph.create_record().unwrap();

    assert_eq!(graph.object_count(), 2);
    assert!(graph.contains_object(array).unwrap());
    assert!(graph.contains_object(record).unwrap());

    assert_eq!(graph.rollback().unwrap(), 0);

    assert_eq!(graph.object_count(), 0);
    assert!(!graph.contains_object(array).unwrap());
    assert!(!graph.contains_object(record).unwrap());
}

#[test]
fn rollback_restores_root_before_deleting_new_object() {
    let graph = GraphAuthority::new();

    graph.begin().unwrap();
    let array = graph.create_array(vec![]).unwrap();
    graph
        .bind(binding("root"), GraphValue::Object(array))
        .unwrap();

    assert_eq!(graph.rollback().unwrap(), 1);

    assert_eq!(graph.read_binding(&binding("root")).unwrap(), None);
    assert!(!graph.contains_object(array).unwrap());
}

#[test]
fn rollback_restores_existing_object_reference_before_deleting_new_object() {
    let graph = GraphAuthority::new();
    let existing = graph.create_record().unwrap();

    graph.begin().unwrap();
    let created = graph.create_array(vec![]).unwrap();
    graph
        .set_field(existing, "child", GraphValue::Object(created))
        .unwrap();

    assert_eq!(graph.rollback().unwrap(), 1);

    assert_eq!(graph.read_field(existing, "child").unwrap(), None);
    assert!(graph.contains_object(existing).unwrap());
    assert!(!graph.contains_object(created).unwrap());
}

#[test]
fn rollback_deletes_unrooted_cycles_created_by_transaction() {
    let graph = GraphAuthority::new();

    graph.begin().unwrap();
    let a = graph.create_record().unwrap();
    let b = graph.create_record().unwrap();

    graph.set_field(a, "next", GraphValue::Object(b)).unwrap();
    graph.set_field(b, "next", GraphValue::Object(a)).unwrap();

    assert_eq!(graph.object_count(), 2);
    assert_eq!(graph.rollback().unwrap(), 2);

    assert!(!graph.contains_object(a).unwrap());
    assert!(!graph.contains_object(b).unwrap());
    assert_eq!(graph.object_count(), 0);
}

#[test]
fn child_rollback_deletes_only_child_allocations() {
    let graph = GraphAuthority::new();

    graph.begin().unwrap();
    let parent_object = graph.create_record().unwrap();
    graph
        .bind(binding("parent"), GraphValue::Object(parent_object))
        .unwrap();

    graph.begin().unwrap();
    let child_object = graph.create_array(vec![]).unwrap();

    assert!(graph.contains_object(parent_object).unwrap());
    assert!(graph.contains_object(child_object).unwrap());

    assert_eq!(graph.rollback().unwrap(), 0);

    assert!(graph.contains_object(parent_object).unwrap());
    assert!(!graph.contains_object(child_object).unwrap());

    graph.commit().unwrap();

    assert_eq!(
        graph.read_binding(&binding("parent")).unwrap(),
        Some(GraphValue::Object(parent_object))
    );
}

#[test]
fn child_commit_transfers_allocations_to_parent_rollback() {
    let graph = GraphAuthority::new();

    graph.begin().unwrap();
    graph.begin().unwrap();

    let child_object = graph.create_record().unwrap();
    graph
        .bind(binding("child"), GraphValue::Object(child_object))
        .unwrap();

    graph.commit().unwrap();

    assert!(graph.contains_object(child_object).unwrap());
    assert_eq!(
        graph.read_binding(&binding("child")).unwrap(),
        Some(GraphValue::Object(child_object))
    );

    assert_eq!(graph.rollback().unwrap(), 1);

    assert_eq!(graph.read_binding(&binding("child")).unwrap(), None);
    assert!(!graph.contains_object(child_object).unwrap());
}

#[cfg(feature = "test-hooks")]
#[test]
fn failed_rollback_keeps_allocations_until_all_snapshots_are_restored() {
    let graph = GraphAuthority::new();
    let existing = graph.create_record().unwrap();

    graph.begin().unwrap();
    let created = graph.create_array(vec![]).unwrap();

    graph
        .bind(binding("root"), GraphValue::Object(created))
        .unwrap();
    graph
        .set_field(existing, "child", GraphValue::Object(created))
        .unwrap();

    // Reverse target order restores ObjectField first, then fails
    // before the Binding snapshot is restored.
    assert_eq!(
        graph.rollback_with_failure_after(1),
        Err(GraphError::InjectedFailure)
    );

    assert_eq!(graph.depth(), 1);
    assert_eq!(
        graph.contains_object(created),
        Err(GraphError::RollbackPending)
    );
    // Metadata proves the transaction allocation remains in the heap
    // until every before-image has been restored.
    assert_eq!(graph.object_count(), 2);

    // Retry restores the remaining binding and only then deletes the object.
    assert_eq!(graph.rollback().unwrap(), 1);

    assert_eq!(graph.read_binding(&binding("root")).unwrap(), None);
    assert_eq!(graph.read_field(existing, "child").unwrap(), None);
    assert!(!graph.contains_object(created).unwrap());
    assert!(graph.contains_object(existing).unwrap());
}

#[test]
fn committed_unrooted_allocation_is_reclaimed_by_later_gc() {
    let graph = GraphAuthority::new();

    graph.begin().unwrap();
    let object_id = graph.create_record().unwrap();
    graph.commit().unwrap();

    // Commit preserves the object; it does not run garbage collection.
    assert!(graph.contains_object(object_id).unwrap());
    assert_eq!(graph.object_count(), 1);

    assert_eq!(graph.collect_garbage().unwrap(), 1);
    assert!(!graph.contains_object(object_id).unwrap());
}

#[test]
fn deleted_object_id_is_not_reused_after_rollback() {
    let graph = GraphAuthority::new();

    graph.begin().unwrap();
    let old_id = graph.create_record().unwrap();
    graph.rollback().unwrap();

    let new_id = graph.create_record().unwrap();

    assert_ne!(old_id, new_id);
    assert!(!graph.contains_object(old_id).unwrap());
    assert!(graph.contains_object(new_id).unwrap());
}

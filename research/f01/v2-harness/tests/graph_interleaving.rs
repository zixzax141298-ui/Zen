use f01_v2_harness::graph::{GraphAuthority, GraphError, GraphValue};
use f01_v2_harness::MutationTarget;

fn binding(name: &str) -> MutationTarget {
    MutationTarget::Binding {
        storage_id: 1,
        name: name.to_owned(),
    }
}

fn object(id: u64) -> GraphValue {
    GraphValue::Object(id)
}

fn integer(value: i64) -> GraphValue {
    GraphValue::Integer(value)
}

#[test]
fn aliases_preserve_identity_across_unbind_and_rollback() {
    let graph = GraphAuthority::new();

    let record = graph.create_record().unwrap();

    graph.begin().unwrap();
    graph.bind(binding("primary"), object(record)).unwrap();
    graph.bind(binding("alias"), object(record)).unwrap();
    graph.commit().unwrap();

    assert_eq!(
        graph.read_binding(&binding("primary")).unwrap(),
        Some(object(record))
    );
    assert_eq!(
        graph.read_binding(&binding("alias")).unwrap(),
        Some(object(record))
    );

    graph.begin().unwrap();

    graph.set_field(record, "value", integer(42)).unwrap();

    graph.unbind(&binding("primary")).unwrap();

    assert_eq!(graph.read_binding(&binding("primary")).unwrap(), None);

    assert_eq!(
        graph.read_binding(&binding("alias")).unwrap(),
        Some(object(record))
    );

    assert_eq!(graph.rollback().unwrap(), 2);

    assert_eq!(
        graph.read_binding(&binding("primary")).unwrap(),
        Some(object(record))
    );

    assert_eq!(
        graph.read_binding(&binding("alias")).unwrap(),
        Some(object(record))
    );

    assert_eq!(graph.read_field(record, "value").unwrap(), None);
    assert!(graph.contains_object(record).unwrap());
}

#[test]
fn nested_commit_preserves_outer_alias_and_field_before_images() {
    let graph = GraphAuthority::new();

    let record = graph.create_record().unwrap();

    graph.begin().unwrap();

    graph.bind(binding("root"), object(record)).unwrap();
    graph.set_field(record, "state", integer(1)).unwrap();

    graph.begin().unwrap();

    graph.set_field(record, "state", integer(2)).unwrap();

    graph.bind(binding("nested_alias"), object(record)).unwrap();

    graph.commit().unwrap();

    assert_eq!(graph.depth(), 1);
    assert_eq!(graph.read_field(record, "state").unwrap(), Some(integer(2)));

    graph.rollback().unwrap();

    assert_eq!(graph.depth(), 0);
    assert_eq!(graph.object_count(), 1);

    assert_eq!(graph.read_binding(&binding("root")).unwrap(), None);
    assert_eq!(graph.read_binding(&binding("nested_alias")).unwrap(), None);
    assert!(graph.contains_object(record).unwrap());
}

#[test]
fn reachable_cycles_survive_gc_and_unreachable_cycles_are_reclaimed() {
    let graph = GraphAuthority::new();

    let first = graph.create_record().unwrap();
    let second = graph.create_record().unwrap();

    graph.begin().unwrap();

    graph.set_field(first, "next", object(second)).unwrap();

    graph.set_field(second, "next", object(first)).unwrap();

    graph.bind(binding("cycle_root"), object(first)).unwrap();

    graph.commit().unwrap();

    assert_eq!(graph.object_count(), 2);
    assert_eq!(graph.collect_garbage().unwrap(), 0);

    assert!(graph.contains_object(first).unwrap());
    assert!(graph.contains_object(second).unwrap());

    graph.begin().unwrap();
    graph.unbind(&binding("cycle_root")).unwrap();
    graph.commit().unwrap();

    assert_eq!(graph.collect_garbage().unwrap(), 2);
    assert_eq!(graph.object_count(), 0);

    assert!(!graph.contains_object(first).unwrap());
    assert!(!graph.contains_object(second).unwrap());
}

#[test]
fn array_record_reference_interleaving_rolls_back_consistently() {
    let graph = GraphAuthority::new();

    let record = graph.create_record().unwrap();
    let array = graph.create_array(vec![integer(10)]).unwrap();

    graph.begin().unwrap();

    graph.set_field(record, "items", object(array)).unwrap();

    graph.set_array_element(array, 0, object(record)).unwrap();

    graph.bind(binding("root"), object(record)).unwrap();

    assert_eq!(
        graph.read_field(record, "items").unwrap(),
        Some(object(array))
    );

    assert_eq!(graph.read_array_element(array, 0).unwrap(), object(record));

    graph.rollback().unwrap();

    assert_eq!(graph.read_field(record, "items").unwrap(), None);

    assert_eq!(graph.read_array_element(array, 0).unwrap(), integer(10));

    assert_eq!(graph.read_binding(&binding("root")).unwrap(), None);

    assert_eq!(graph.object_count(), 2);
    assert!(graph.contains_object(record).unwrap());
    assert!(graph.contains_object(array).unwrap());
}

#[test]
fn independent_authorities_can_interleave_transactions_without_identity_collision() {
    let authority_a = GraphAuthority::new();
    let authority_b = GraphAuthority::new();

    let record_a = authority_a.create_record().unwrap();
    let record_b = authority_b.create_record().unwrap();

    assert_ne!(record_a, record_b);

    authority_a.begin().unwrap();
    authority_b.begin().unwrap();

    let array_a = authority_a.create_array(vec![integer(11)]).unwrap();

    let array_b = authority_b.create_array(vec![integer(22)]).unwrap();

    assert_ne!(array_a, array_b);

    authority_a
        .set_field(record_a, "array", object(array_a))
        .unwrap();

    authority_b
        .set_field(record_b, "array", object(array_b))
        .unwrap();

    authority_b.commit().unwrap();
    authority_a.rollback().unwrap();

    assert_eq!(authority_a.depth(), 0);
    assert_eq!(authority_b.depth(), 0);

    assert_eq!(authority_a.object_count(), 1);
    assert_eq!(authority_b.object_count(), 2);

    assert!(!authority_a.contains_object(array_a).unwrap());
    assert!(authority_b.contains_object(array_b).unwrap());

    assert_eq!(authority_a.read_field(record_a, "array").unwrap(), None);

    assert_eq!(
        authority_b.read_field(record_b, "array").unwrap(),
        Some(object(array_b))
    );

    assert_eq!(
        authority_a.bind(binding("foreign"), object(record_b)),
        Err(GraphError::MissingObject(record_b))
    );

    assert_eq!(authority_b.depth(), 0);
    assert_eq!(authority_a.depth(), 0);
}

#[test]
fn garbage_collection_is_rejected_while_transaction_is_active() {
    let graph = GraphAuthority::new();

    let record = graph.create_record().unwrap();

    graph.begin().unwrap();

    assert_eq!(graph.collect_garbage(), Err(GraphError::TransactionActive));

    assert_eq!(graph.object_count(), 1);
    assert!(graph.contains_object(record).unwrap());

    graph.rollback().unwrap();

    assert_eq!(graph.collect_garbage().unwrap(), 1);
    assert_eq!(graph.object_count(), 0);
}

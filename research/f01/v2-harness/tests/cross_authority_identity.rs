use f01_v2_harness::graph::{GraphAuthority, GraphError, GraphValue};
use f01_v2_harness::MutationTarget;

fn binding(name: &str) -> MutationTarget {
    MutationTarget::Binding {
        storage_id: 1,
        name: name.to_owned(),
    }
}

#[test]
fn object_ids_are_unique_across_authorities() {
    let authority_a = GraphAuthority::new();
    let authority_b = GraphAuthority::new();

    let object_a = authority_a.create_record().unwrap();
    let object_b = authority_b.create_record().unwrap();

    assert_ne!(object_a, object_b);

    // A foreign ID must never resolve to an unrelated local object.
    assert_eq!(authority_a.contains_object(object_b), Ok(false));
    assert_eq!(authority_b.contains_object(object_a), Ok(false));

    // The rejection must work in both directions.
    authority_a.begin().unwrap();
    assert_eq!(
        authority_a.bind(binding("foreign_b"), GraphValue::Object(object_b)),
        Err(GraphError::MissingObject(object_b))
    );
    assert_eq!(authority_a.rollback(), Ok(0));

    authority_b.begin().unwrap();
    assert_eq!(
        authority_b.bind(binding("foreign_a"), GraphValue::Object(object_a)),
        Err(GraphError::MissingObject(object_a))
    );
    assert_eq!(authority_b.rollback(), Ok(0));
}

#[test]
fn foreign_object_references_are_rejected_atomically() {
    let foreign_authority = GraphAuthority::new();
    let local_authority = GraphAuthority::new();

    let foreign_object = foreign_authority.create_record().unwrap();
    let local_record = local_authority.create_record().unwrap();
    let local_array = local_authority
        .create_array(vec![GraphValue::Integer(7)])
        .unwrap();

    let object_count_before = local_authority.object_count();

    local_authority.begin().unwrap();

    // bind must reject a foreign reference before journaling a mutation.
    assert_eq!(
        local_authority.bind(binding("foreign"), GraphValue::Object(foreign_object)),
        Err(GraphError::MissingObject(foreign_object))
    );

    // create_array must validate all references before allocating an object.
    assert_eq!(
        local_authority.create_array(vec![GraphValue::Object(foreign_object)]),
        Err(GraphError::MissingObject(foreign_object))
    );

    // set_field must reject before capturing a before-image.
    assert_eq!(
        local_authority.set_field(local_record, "foreign", GraphValue::Object(foreign_object)),
        Err(GraphError::MissingObject(foreign_object))
    );

    // set_array_element must reject before capturing a before-image.
    assert_eq!(
        local_authority.set_array_element(local_array, 0, GraphValue::Object(foreign_object)),
        Err(GraphError::MissingObject(foreign_object))
    );

    // No failed operation may mutate the heap.
    assert_eq!(local_authority.object_count(), object_count_before);

    // No failed operation may mutate the target objects.
    assert_eq!(
        local_authority.read_field(local_record, "foreign"),
        Ok(None)
    );
    assert_eq!(
        local_authority.read_array_element(local_array, 0),
        Ok(GraphValue::Integer(7))
    );

    // Zero restored entries proves these rejected operations did not
    // insert any journal before-images.
    assert_eq!(local_authority.rollback(), Ok(0));
    assert_eq!(local_authority.depth(), 0);

    // The local authority remains usable after the rejected operations.
    local_authority.begin().unwrap();
    local_authority
        .set_field(local_record, "local", GraphValue::Integer(42))
        .unwrap();
    assert_eq!(local_authority.rollback(), Ok(1));

    assert_eq!(local_authority.read_field(local_record, "local"), Ok(None));
}

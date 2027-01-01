use f01_v2_harness::graph::{GraphAuthority, GraphValue};
use f01_v2_harness::MutationTarget;
use std::collections::BTreeMap;

#[derive(Default)]
struct SnapshotOracle {
    state: BTreeMap<MutationTarget, GraphValue>,
    layers: Vec<BTreeMap<MutationTarget, Option<GraphValue>>>,
}

impl SnapshotOracle {
    fn begin(&mut self) {
        self.layers.push(BTreeMap::new());
    }

    fn write(&mut self, target: MutationTarget, value: GraphValue) {
        let before = self.state.get(&target).cloned();

        self.layers
            .last_mut()
            .expect("write requires an active transaction")
            .entry(target.clone())
            .or_insert(before);

        self.state.insert(target, value);
    }

    fn remove(&mut self, target: &MutationTarget) {
        let before = self.state.get(target).cloned();

        self.layers
            .last_mut()
            .expect("remove requires an active transaction")
            .entry(target.clone())
            .or_insert(before);

        self.state.remove(target);
    }

    fn commit(&mut self) {
        let child = self.layers.pop().expect("active transaction");

        if let Some(parent) = self.layers.last_mut() {
            for (target, before) in child {
                parent.entry(target).or_insert(before);
            }
        }
    }

    fn rollback(&mut self) -> usize {
        let layer = self.layers.pop().expect("active transaction");
        let restored = layer.len();

        for (target, before) in layer {
            match before {
                Some(value) => {
                    self.state.insert(target, value);
                }
                None => {
                    self.state.remove(&target);
                }
            }
        }

        restored
    }

    fn depth(&self) -> usize {
        self.layers.len()
    }
}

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

fn assert_equivalent(
    graph: &GraphAuthority,
    oracle: &SnapshotOracle,
    array_id: u64,
    record_id: u64,
    context: &str,
) {
    for name in ["root_a", "root_b"] {
        let target = binding(name);

        assert_eq!(
            graph.read_binding(&target).unwrap(),
            oracle.state.get(&target).cloned(),
            "{context}: binding {name}"
        );
    }

    for index in 0..2 {
        let target = array_element(array_id, index);

        assert_eq!(
            graph.read_array_element(array_id, index).unwrap(),
            oracle.state.get(&target).cloned().expect("array slot"),
            "{context}: array index {index}"
        );
    }

    let field = object_field(record_id, "value");

    assert_eq!(
        graph.read_field(record_id, "value").unwrap(),
        oracle.state.get(&field).cloned(),
        "{context}: record field"
    );

    assert_eq!(
        graph.depth(),
        oracle.depth(),
        "{context}: transaction depth"
    );
}

fn run_sequence(case_id: usize) {
    let graph = GraphAuthority::new();
    let record_id = graph.create_record().unwrap();

    // Array slot zero and both roots initially refer to the same record.
    let array_id = graph
        .create_array(vec![GraphValue::Object(record_id), GraphValue::Integer(1)])
        .unwrap();

    let root_a = binding("root_a");
    let root_b = binding("root_b");
    let field = object_field(record_id, "value");

    graph.begin().unwrap();
    graph
        .set_field(record_id, "value", GraphValue::Integer(0))
        .unwrap();
    graph
        .bind(root_a.clone(), GraphValue::Object(record_id))
        .unwrap();
    graph
        .bind(root_b.clone(), GraphValue::Object(record_id))
        .unwrap();
    graph.commit().unwrap();

    let mut oracle = SnapshotOracle::default();

    oracle
        .state
        .insert(root_a.clone(), GraphValue::Object(record_id));
    oracle
        .state
        .insert(root_b.clone(), GraphValue::Object(record_id));
    oracle
        .state
        .insert(array_element(array_id, 0), GraphValue::Object(record_id));
    oracle
        .state
        .insert(array_element(array_id, 1), GraphValue::Integer(1));
    oracle.state.insert(field.clone(), GraphValue::Integer(0));

    // Exhaustive sequences of four operations over this finite alphabet.
    // 10 operations ^ 4 positions = 10,000 deterministic sequences.
    let mut encoded = case_id;
    let mut operations = [0usize; 4];

    for operation in &mut operations {
        *operation = encoded % 10;
        encoded /= 10;
    }

    for (step, operation) in operations.into_iter().enumerate() {
        let value =
            GraphValue::Integer(((case_id * 31 + step * 7 + operation) % 10_000) as i64 + 2);

        match operation {
            0 => {
                graph.begin().unwrap();
                oracle.begin();
            }
            1 if oracle.depth() > 0 => {
                graph.commit().unwrap();
                oracle.commit();
            }
            2 if oracle.depth() > 0 => {
                let actual = graph.rollback().unwrap();
                let expected = oracle.rollback();

                assert_eq!(
                    actual, expected,
                    "case {case_id}, step {step}: rollback count"
                );
            }
            3 if oracle.depth() > 0 => {
                graph.bind(root_a.clone(), value.clone()).unwrap();
                oracle.write(root_a.clone(), value);
            }
            4 if oracle.depth() > 0 && oracle.state.contains_key(&root_a) => {
                graph.unbind(&root_a).unwrap();
                oracle.remove(&root_a);
            }
            5 if oracle.depth() > 0 => {
                graph.bind(root_b.clone(), value.clone()).unwrap();
                oracle.write(root_b.clone(), value);
            }
            6 if oracle.depth() > 0 && oracle.state.contains_key(&root_b) => {
                graph.unbind(&root_b).unwrap();
                oracle.remove(&root_b);
            }
            7 if oracle.depth() > 0 => {
                graph.set_array_element(array_id, 0, value.clone()).unwrap();
                oracle.write(array_element(array_id, 0), value);
            }
            8 if oracle.depth() > 0 => {
                graph.set_array_element(array_id, 1, value.clone()).unwrap();
                oracle.write(array_element(array_id, 1), value);
            }
            9 if oracle.depth() > 0 => {
                graph.set_field(record_id, "value", value.clone()).unwrap();
                oracle.write(field.clone(), value);
            }
            _ => {
                // Invalid operations for the current transaction state
                // are intentionally skipped by both models.
            }
        }

        assert_equivalent(
            &graph,
            &oracle,
            array_id,
            record_id,
            &format!("case {case_id}, step {step}, operation {operation}"),
        );
    }

    // Close all remaining transactions and verify final recovery.
    while oracle.depth() > 0 {
        let actual = graph.rollback().unwrap();
        let expected = oracle.rollback();

        assert_eq!(actual, expected, "case {case_id}: final rollback");
    }

    assert_equivalent(
        &graph,
        &oracle,
        array_id,
        record_id,
        &format!("case {case_id}: final state"),
    );

    assert_eq!(graph.object_count(), 2);
}

#[test]
fn bounded_graph_operation_sequences_match_snapshot_oracle() {
    for case_id in 0..10_000 {
        run_sequence(case_id);
    }
}

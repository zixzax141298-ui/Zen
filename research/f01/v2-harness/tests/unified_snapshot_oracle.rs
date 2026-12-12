//! Independent snapshot oracle for `UnifiedAuthority`.
//!
//! Full rollback restores a layer snapshot captured at `begin`.
//! Selective recovery copies one target from that snapshot, or from the
//! initial image of an object allocated inside the layer.
//! It does not read `UnifiedAuthority`'s journal and it does not replay
//! `GraphAuthority` rollback.

use f01_v2_harness::graph::{GraphObject, GraphValue, ObjectId};
use f01_v2_harness::unified::{LogicalState, UnifiedAuthority, UnifiedError};
use f01_v2_harness::MutationTarget;
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Debug, PartialEq, Eq)]
struct OracleState {
    bindings: BTreeMap<MutationTarget, GraphValue>,
    objects: BTreeMap<ObjectId, GraphObject>,
}

#[derive(Clone, Debug)]
struct OracleLayer {
    snapshot: OracleState,
    /// Targets mutated in this layer. Membership only; values live in images.
    touched: BTreeSet<MutationTarget>,
    /// Initial contents of objects allocated by this layer.
    created: BTreeMap<ObjectId, GraphObject>,
}

#[derive(Debug)]
struct Oracle {
    next_id: ObjectId,
    state: OracleState,
    layers: Vec<OracleLayer>,
}

impl Oracle {
    fn new() -> Self {
        Self {
            next_id: 0,
            state: OracleState {
                bindings: BTreeMap::new(),
                objects: BTreeMap::new(),
            },
            layers: Vec::new(),
        }
    }

    fn depth(&self) -> usize {
        self.layers.len()
    }

    fn bindings(&self) -> &BTreeMap<MutationTarget, GraphValue> {
        &self.state.bindings
    }

    fn objects(&self) -> &BTreeMap<ObjectId, GraphObject> {
        &self.state.objects
    }

    fn logical_state(&self) -> LogicalState {
        LogicalState {
            depth: self.depth(),
            bindings: self.state.bindings.clone(),
            objects: self.state.objects.clone(),
        }
    }

    fn alloc(&mut self) -> Result<ObjectId, UnifiedError> {
        self.next_id = self
            .next_id
            .checked_add(1)
            .ok_or(UnifiedError::IdExhausted)?;
        Ok(self.next_id)
    }

    fn validate_value(&self, value: &GraphValue) -> Result<(), UnifiedError> {
        if let GraphValue::Object(id) = value {
            if !self.state.objects.contains_key(id) {
                return Err(UnifiedError::MissingObject(*id));
            }
        }
        Ok(())
    }

    fn touch(&mut self, target: MutationTarget) -> Result<(), UnifiedError> {
        self.layers
            .last_mut()
            .ok_or(UnifiedError::NoActiveTransaction)?
            .touched
            .insert(target);
        Ok(())
    }

    fn note_created(&mut self, id: ObjectId, object: GraphObject) {
        if let Some(layer) = self.layers.last_mut() {
            layer.created.insert(id, object);
        }
    }

    fn begin(&mut self) {
        self.layers.push(OracleLayer {
            snapshot: self.state.clone(),
            touched: BTreeSet::new(),
            created: BTreeMap::new(),
        });
    }

    fn create_record(&mut self) -> Result<ObjectId, UnifiedError> {
        let id = self.alloc()?;
        let object = GraphObject::Record(BTreeMap::new());
        self.note_created(id, object.clone());
        self.state.objects.insert(id, object);
        Ok(id)
    }

    fn create_array(&mut self, values: Vec<GraphValue>) -> Result<ObjectId, UnifiedError> {
        for value in &values {
            self.validate_value(value)?;
        }
        let id = self.alloc()?;
        let object = GraphObject::Array(values);
        self.note_created(id, object.clone());
        self.state.objects.insert(id, object);
        Ok(id)
    }

    fn bind(&mut self, target: MutationTarget, value: GraphValue) -> Result<(), UnifiedError> {
        if !matches!(target, MutationTarget::Binding { .. }) {
            return Err(UnifiedError::InvalidTarget);
        }
        self.validate_value(&value)?;
        self.touch(target.clone())?;
        self.state.bindings.insert(target, value);
        Ok(())
    }

    fn unbind(&mut self, target: &MutationTarget) -> Result<(), UnifiedError> {
        if !matches!(target, MutationTarget::Binding { .. }) {
            return Err(UnifiedError::InvalidTarget);
        }
        if !self.state.bindings.contains_key(target) {
            return Err(UnifiedError::MissingBinding);
        }
        self.touch(target.clone())?;
        self.state.bindings.remove(target);
        Ok(())
    }

    fn set_array_element(
        &mut self,
        object_id: ObjectId,
        index: usize,
        value: GraphValue,
    ) -> Result<(), UnifiedError> {
        self.validate_value(&value)?;
        match self.state.objects.get(&object_id) {
            None => return Err(UnifiedError::MissingObject(object_id)),
            Some(GraphObject::Record(_)) => {
                return Err(UnifiedError::WrongObjectKind(object_id));
            }
            Some(GraphObject::Array(values)) if index >= values.len() => {
                return Err(UnifiedError::ArrayIndexOutOfBounds { object_id, index });
            }
            Some(GraphObject::Array(_)) => {}
        }
        self.touch(MutationTarget::ArrayElement { object_id, index })?;
        match self.state.objects.get_mut(&object_id) {
            Some(GraphObject::Array(values)) => {
                values[index] = value;
                Ok(())
            }
            _ => unreachable!("array validated"),
        }
    }

    fn set_field(
        &mut self,
        object_id: ObjectId,
        field: &str,
        value: GraphValue,
    ) -> Result<(), UnifiedError> {
        self.validate_value(&value)?;
        match self.state.objects.get(&object_id) {
            None => return Err(UnifiedError::MissingObject(object_id)),
            Some(GraphObject::Array(_)) => {
                return Err(UnifiedError::WrongObjectKind(object_id));
            }
            Some(GraphObject::Record(_)) => {}
        }
        self.touch(MutationTarget::ObjectField {
            object_id,
            field: field.to_owned(),
        })?;
        match self.state.objects.get_mut(&object_id) {
            Some(GraphObject::Record(fields)) => {
                fields.insert(field.to_owned(), value);
                Ok(())
            }
            _ => unreachable!("record validated"),
        }
    }

    fn remove_field(&mut self, object_id: ObjectId, field: &str) -> Result<(), UnifiedError> {
        match self.state.objects.get(&object_id) {
            None => return Err(UnifiedError::MissingObject(object_id)),
            Some(GraphObject::Array(_)) => {
                return Err(UnifiedError::WrongObjectKind(object_id));
            }
            Some(GraphObject::Record(fields)) => {
                if !fields.contains_key(field) {
                    return Err(UnifiedError::MissingField {
                        object_id,
                        field: field.to_owned(),
                    });
                }
            }
        }
        self.touch(MutationTarget::ObjectField {
            object_id,
            field: field.to_owned(),
        })?;
        match self.state.objects.get_mut(&object_id) {
            Some(GraphObject::Record(fields)) => {
                fields.remove(field);
                Ok(())
            }
            _ => unreachable!("record validated"),
        }
    }

    fn commit(&mut self) -> Result<(), UnifiedError> {
        let child = self.layers.pop().ok_or(UnifiedError::NoActiveTransaction)?;
        if let Some(parent) = self.layers.last_mut() {
            parent.touched.extend(child.touched);
            for (id, image) in child.created {
                parent.created.entry(id).or_insert(image);
            }
        }
        Ok(())
    }

    fn rollback(&mut self) -> Result<usize, UnifiedError> {
        let layer = self.layers.pop().ok_or(UnifiedError::NoActiveTransaction)?;
        let restored = layer.touched.len();
        self.state = layer.snapshot;
        Ok(restored)
    }

    fn recover_selected(&mut self, targets: &[MutationTarget]) -> Result<usize, UnifiedError> {
        if self.layers.is_empty() {
            return Err(UnifiedError::NoActiveTransaction);
        }

        let mut seen = BTreeSet::new();
        let mut planned = Vec::new();
        for target in targets {
            if !seen.insert(target.clone()) {
                continue;
            }
            if self
                .layers
                .last()
                .expect("layer checked")
                .touched
                .contains(target)
            {
                planned.push(target.clone());
            }
        }

        let mut images = Vec::with_capacity(planned.len());
        for target in &planned {
            images.push(self.image_of(target)?);
        }
        for (target, before) in planned.iter().zip(images) {
            self.apply_image(target, before)?;
        }
        Ok(planned.len())
    }

    fn image_object<'a>(
        &'a self,
        layer: &'a OracleLayer,
        object_id: ObjectId,
    ) -> Result<&'a GraphObject, UnifiedError> {
        if let Some(object) = layer.created.get(&object_id) {
            return Ok(object);
        }
        layer
            .snapshot
            .objects
            .get(&object_id)
            .ok_or(UnifiedError::MissingObject(object_id))
    }

    fn image_of(&self, target: &MutationTarget) -> Result<Option<GraphValue>, UnifiedError> {
        let layer = self.layers.last().expect("layer checked");
        match target {
            MutationTarget::Binding { .. } => Ok(layer.snapshot.bindings.get(target).cloned()),
            MutationTarget::ArrayElement { object_id, index } => {
                match self.image_object(layer, *object_id)? {
                    GraphObject::Record(_) => Err(UnifiedError::WrongObjectKind(*object_id)),
                    GraphObject::Array(values) => values.get(*index).cloned().map(Some).ok_or(
                        UnifiedError::ArrayIndexOutOfBounds {
                            object_id: *object_id,
                            index: *index,
                        },
                    ),
                }
            }
            MutationTarget::ObjectField { object_id, field } => {
                match self.image_object(layer, *object_id)? {
                    GraphObject::Array(_) => Err(UnifiedError::WrongObjectKind(*object_id)),
                    GraphObject::Record(fields) => Ok(fields.get(field).cloned()),
                }
            }
        }
    }

    fn apply_image(
        &mut self,
        target: &MutationTarget,
        before: Option<GraphValue>,
    ) -> Result<(), UnifiedError> {
        match target {
            MutationTarget::Binding { .. } => match before {
                Some(value) => {
                    self.state.bindings.insert(target.clone(), value);
                }
                None => {
                    self.state.bindings.remove(target);
                }
            },
            MutationTarget::ArrayElement { object_id, index } => {
                let value = before.ok_or(UnifiedError::InvalidTarget)?;
                match self.state.objects.get_mut(object_id) {
                    Some(GraphObject::Array(values)) => {
                        let slot =
                            values
                                .get_mut(*index)
                                .ok_or(UnifiedError::ArrayIndexOutOfBounds {
                                    object_id: *object_id,
                                    index: *index,
                                })?;
                        *slot = value;
                    }
                    Some(GraphObject::Record(_)) => {
                        return Err(UnifiedError::WrongObjectKind(*object_id));
                    }
                    None => return Err(UnifiedError::MissingObject(*object_id)),
                }
            }
            MutationTarget::ObjectField { object_id, field } => {
                match self.state.objects.get_mut(object_id) {
                    Some(GraphObject::Record(fields)) => match before {
                        Some(value) => {
                            fields.insert(field.clone(), value);
                        }
                        None => {
                            fields.remove(field);
                        }
                    },
                    Some(GraphObject::Array(_)) => {
                        return Err(UnifiedError::WrongObjectKind(*object_id));
                    }
                    None => return Err(UnifiedError::MissingObject(*object_id)),
                }
            }
        }
        Ok(())
    }

    fn collect_garbage(&mut self) -> Result<usize, UnifiedError> {
        if !self.layers.is_empty() {
            return Err(UnifiedError::TransactionActive);
        }
        let live = reachable(self.bindings(), self.objects());
        let before = self.state.objects.len();
        self.state.objects.retain(|id, _| live.contains(id));
        Ok(before - self.state.objects.len())
    }
}

fn reachable(
    bindings: &BTreeMap<MutationTarget, GraphValue>,
    objects: &BTreeMap<ObjectId, GraphObject>,
) -> BTreeSet<ObjectId> {
    let mut live = BTreeSet::new();
    let mut pending = Vec::new();
    for value in bindings.values() {
        if let GraphValue::Object(id) = value {
            pending.push(*id);
        }
    }
    while let Some(id) = pending.pop() {
        if !live.insert(id) {
            continue;
        }
        match objects.get(&id) {
            Some(GraphObject::Array(values)) => {
                for value in values {
                    if let GraphValue::Object(child) = value {
                        pending.push(*child);
                    }
                }
            }
            Some(GraphObject::Record(fields)) => {
                for value in fields.values() {
                    if let GraphValue::Object(child) = value {
                        pending.push(*child);
                    }
                }
            }
            None => {}
        }
    }
    live
}

fn binding(name: &str) -> MutationTarget {
    MutationTarget::Binding {
        storage_id: 1,
        name: name.to_owned(),
    }
}

struct Pair {
    auth: UnifiedAuthority,
    oracle: Oracle,
    to_oracle: BTreeMap<ObjectId, ObjectId>,
}

impl Pair {
    fn new() -> Self {
        Self {
            auth: UnifiedAuthority::new(),
            oracle: Oracle::new(),
            to_oracle: BTreeMap::new(),
        }
    }

    fn map_value(&self, value: &GraphValue) -> GraphValue {
        match value {
            GraphValue::Integer(value) => GraphValue::Integer(*value),
            GraphValue::Object(id) => GraphValue::Object(self.to_oracle[id]),
        }
    }

    fn map_target(&self, target: &MutationTarget) -> MutationTarget {
        match target {
            MutationTarget::Binding { storage_id, name } => MutationTarget::Binding {
                storage_id: *storage_id,
                name: name.clone(),
            },
            MutationTarget::ArrayElement { object_id, index } => MutationTarget::ArrayElement {
                object_id: self.to_oracle[object_id],
                index: *index,
            },
            MutationTarget::ObjectField { object_id, field } => MutationTarget::ObjectField {
                object_id: self.to_oracle[object_id],
                field: field.clone(),
            },
        }
    }

    fn map_object(&self, object: &GraphObject) -> GraphObject {
        match object {
            GraphObject::Array(values) => {
                GraphObject::Array(values.iter().map(|value| self.map_value(value)).collect())
            }
            GraphObject::Record(fields) => GraphObject::Record(
                fields
                    .iter()
                    .map(|(field, value)| (field.clone(), self.map_value(value)))
                    .collect(),
            ),
        }
    }

    fn assert_parity(&self) {
        let actual = self.auth.logical_state().expect("authority is readable");
        let mut bindings = BTreeMap::new();
        for (target, value) in &actual.bindings {
            bindings.insert(self.map_target(target), self.map_value(value));
        }
        let mut objects = BTreeMap::new();
        for (id, object) in &actual.objects {
            objects.insert(self.to_oracle[id], self.map_object(object));
        }
        let expected = self.oracle.logical_state();
        assert_eq!(actual.depth, expected.depth, "transaction depth");
        assert_eq!(bindings, expected.bindings, "bindings");
        assert_eq!(objects, expected.objects, "objects");
        assert_eq!(
            objects.keys().copied().collect::<BTreeSet<_>>(),
            expected.objects.keys().copied().collect::<BTreeSet<_>>(),
            "allocation existence"
        );
        assert_eq!(
            reachable(&bindings, &objects),
            reachable(&expected.bindings, &expected.objects),
            "reachability"
        );
    }

    fn begin(&mut self) {
        self.auth.begin().unwrap();
        self.oracle.begin();
        self.assert_parity();
    }

    fn commit(&mut self) {
        self.auth.commit().unwrap();
        self.oracle.commit().unwrap();
        self.assert_parity();
    }

    fn rollback(&mut self) {
        let actual = self.auth.rollback().unwrap();
        let expected = self.oracle.rollback().unwrap();
        assert_eq!(actual, expected, "rollback restored-target count");
        self.assert_parity();
    }

    fn create_record(&mut self) -> ObjectId {
        let auth_id = self.auth.create_record().unwrap();
        let oracle_id = self.oracle.create_record().unwrap();
        self.to_oracle.insert(auth_id, oracle_id);
        self.assert_parity();
        auth_id
    }

    fn create_array(&mut self, values: Vec<GraphValue>) -> ObjectId {
        let oracle_values = values.iter().map(|value| self.map_value(value)).collect();
        let auth_id = self.auth.create_array(values).unwrap();
        let oracle_id = self.oracle.create_array(oracle_values).unwrap();
        self.to_oracle.insert(auth_id, oracle_id);
        self.assert_parity();
        auth_id
    }

    fn bind(&mut self, target: MutationTarget, value: GraphValue) {
        let oracle_value = self.map_value(&value);
        self.auth.bind(target.clone(), value).unwrap();
        self.oracle.bind(target, oracle_value).unwrap();
        self.assert_parity();
    }

    fn unbind(&mut self, target: &MutationTarget) {
        self.auth.unbind(target).unwrap();
        self.oracle.unbind(target).unwrap();
        self.assert_parity();
    }

    fn set_array_element(&mut self, object_id: ObjectId, index: usize, value: GraphValue) {
        let oracle_id = self.to_oracle[&object_id];
        let oracle_value = self.map_value(&value);
        self.auth
            .set_array_element(object_id, index, value)
            .unwrap();
        self.oracle
            .set_array_element(oracle_id, index, oracle_value)
            .unwrap();
        self.assert_parity();
    }

    fn set_field(&mut self, object_id: ObjectId, field: &str, value: GraphValue) {
        let oracle_id = self.to_oracle[&object_id];
        let oracle_value = self.map_value(&value);
        self.auth.set_field(object_id, field, value).unwrap();
        self.oracle
            .set_field(oracle_id, field, oracle_value)
            .unwrap();
        self.assert_parity();
    }

    fn remove_field(&mut self, object_id: ObjectId, field: &str) {
        let oracle_id = self.to_oracle[&object_id];
        self.auth.remove_field(object_id, field).unwrap();
        self.oracle.remove_field(oracle_id, field).unwrap();
        self.assert_parity();
    }

    fn recover_selected(&mut self, targets: &[MutationTarget]) {
        let oracle_targets: Vec<_> = targets
            .iter()
            .map(|target| self.map_target(target))
            .collect();
        let actual = self.auth.recover_selected(targets).unwrap();
        let expected = self.oracle.recover_selected(&oracle_targets).unwrap();
        assert_eq!(actual, expected, "selective restore count");
        self.assert_parity();
    }

    fn collect_garbage(&mut self) {
        let actual = self.auth.collect_garbage().unwrap();
        let expected = self.oracle.collect_garbage().unwrap();
        assert_eq!(actual, expected, "collected object count");
        self.assert_parity();
    }
}

#[test]
fn binding_only_transaction_matches_oracle() {
    let mut pair = Pair::new();
    pair.begin();
    pair.bind(binding("a"), GraphValue::Integer(1));
    pair.bind(binding("b"), GraphValue::Integer(2));
    pair.bind(binding("a"), GraphValue::Integer(3));
    pair.unbind(&binding("b"));
    pair.commit();

    pair.begin();
    pair.bind(binding("a"), GraphValue::Integer(9));
    pair.bind(binding("fresh"), GraphValue::Integer(4));
    pair.rollback();
    assert_eq!(pair.auth.depth(), 0);
    assert_eq!(
        pair.auth.read_binding(&binding("a")).unwrap(),
        Some(GraphValue::Integer(3))
    );
    assert_eq!(pair.auth.read_binding(&binding("fresh")).unwrap(), None);
}

#[test]
fn array_mutation_matches_oracle() {
    let mut pair = Pair::new();
    let array = pair.create_array(vec![GraphValue::Integer(1), GraphValue::Integer(2)]);
    pair.begin();
    pair.set_array_element(array, 0, GraphValue::Integer(9));
    pair.set_array_element(array, 0, GraphValue::Integer(8));
    pair.set_array_element(array, 1, GraphValue::Integer(7));
    pair.rollback();
    assert_eq!(
        pair.auth.read_array_element(array, 0).unwrap(),
        GraphValue::Integer(1)
    );

    pair.begin();
    pair.set_array_element(array, 1, GraphValue::Integer(4));
    pair.commit();
    assert_eq!(
        pair.auth.read_array_element(array, 1).unwrap(),
        GraphValue::Integer(4)
    );
    assert_eq!(pair.auth.contains_object(array).unwrap(), true);
}

#[test]
fn record_mutation_matches_oracle() {
    let mut pair = Pair::new();
    let record = pair.create_record();
    pair.begin();
    pair.set_field(record, "kept", GraphValue::Integer(1));
    pair.set_field(record, "drop", GraphValue::Integer(2));
    pair.commit();

    pair.begin();
    pair.set_field(record, "kept", GraphValue::Integer(9));
    pair.remove_field(record, "drop");
    pair.set_field(record, "added", GraphValue::Integer(3));
    pair.rollback();
    assert_eq!(
        pair.auth.read_field(record, "kept").unwrap(),
        Some(GraphValue::Integer(1))
    );
    assert_eq!(
        pair.auth.read_field(record, "drop").unwrap(),
        Some(GraphValue::Integer(2))
    );
    assert_eq!(pair.auth.read_field(record, "added").unwrap(), None);
}

#[test]
fn mixed_binding_and_object_mutation_matches_oracle() {
    let mut pair = Pair::new();
    let record = pair.create_record();
    let array = pair.create_array(vec![GraphValue::Integer(1)]);
    pair.begin();
    pair.bind(binding("root"), GraphValue::Object(record));
    pair.set_field(record, "child", GraphValue::Object(array));
    pair.set_array_element(array, 0, GraphValue::Integer(6));
    pair.bind(binding("n"), GraphValue::Integer(4));
    pair.commit();

    pair.begin();
    pair.bind(binding("root"), GraphValue::Object(array));
    pair.set_field(record, "child", GraphValue::Integer(1));
    pair.set_array_element(array, 0, GraphValue::Integer(7));
    pair.rollback();

    assert_eq!(
        pair.auth.read_binding(&binding("root")).unwrap(),
        Some(GraphValue::Object(record))
    );
    assert_eq!(
        pair.auth.read_field(record, "child").unwrap(),
        Some(GraphValue::Object(array))
    );

    let missing = u64::MAX;
    assert_eq!(
        pair.auth.create_array(vec![GraphValue::Object(missing)]),
        Err(UnifiedError::MissingObject(missing))
    );
    assert_eq!(
        pair.oracle.create_array(vec![GraphValue::Object(missing)]),
        Err(UnifiedError::MissingObject(missing))
    );
    assert_eq!(
        pair.auth.set_field(array, "nope", GraphValue::Integer(1)),
        Err(UnifiedError::WrongObjectKind(array))
    );
    assert_eq!(
        pair.oracle
            .set_field(pair.to_oracle[&array], "nope", GraphValue::Integer(1)),
        Err(UnifiedError::WrongObjectKind(pair.to_oracle[&array]))
    );
    assert_eq!(
        pair.auth
            .set_array_element(record, 0, GraphValue::Integer(1)),
        Err(UnifiedError::WrongObjectKind(record))
    );
    assert_eq!(
        pair.auth
            .set_array_element(array, 3, GraphValue::Integer(1)),
        Err(UnifiedError::ArrayIndexOutOfBounds {
            object_id: array,
            index: 3
        })
    );
    let invalid = MutationTarget::ArrayElement {
        object_id: array,
        index: 0,
    };
    assert_eq!(
        pair.auth.bind(invalid.clone(), GraphValue::Integer(1)),
        Err(UnifiedError::InvalidTarget)
    );
    assert_eq!(
        pair.oracle.bind(invalid, GraphValue::Integer(1)),
        Err(UnifiedError::InvalidTarget)
    );
    assert_eq!(
        pair.auth.bind(binding("outside"), GraphValue::Integer(1)),
        Err(UnifiedError::NoActiveTransaction)
    );
    assert_eq!(
        pair.oracle.bind(binding("outside"), GraphValue::Integer(1)),
        Err(UnifiedError::NoActiveTransaction)
    );
    pair.assert_parity();
}

#[test]
fn nested_rollback_matches_oracle() {
    let mut pair = Pair::new();
    pair.begin();
    pair.bind(binding("a"), GraphValue::Integer(2));
    let record = pair.create_record();
    pair.set_field(record, "n", GraphValue::Integer(2));

    pair.begin();
    pair.bind(binding("a"), GraphValue::Integer(3));
    pair.set_field(record, "n", GraphValue::Integer(3));
    pair.set_field(record, "child", GraphValue::Integer(1));
    let child_array = pair.create_array(vec![GraphValue::Object(record)]);
    pair.rollback();

    assert_eq!(pair.auth.depth(), 1);
    assert_eq!(pair.auth.contains_object(child_array).unwrap(), false);
    assert_eq!(
        pair.auth.read_binding(&binding("a")).unwrap(),
        Some(GraphValue::Integer(2))
    );
    assert_eq!(pair.auth.read_field(record, "child").unwrap(), None);

    pair.rollback();
    assert_eq!(pair.auth.read_binding(&binding("a")).unwrap(), None);
    assert_eq!(pair.auth.contains_object(record).unwrap(), false);
}

#[test]
fn nested_commit_then_parent_rollback_matches_oracle() {
    let mut pair = Pair::new();
    pair.begin();
    pair.bind(binding("a"), GraphValue::Integer(1));
    let parent_record = pair.create_record();
    pair.set_field(parent_record, "n", GraphValue::Integer(1));

    pair.begin();
    pair.bind(binding("a"), GraphValue::Integer(2));
    let child_record = pair.create_record();
    pair.bind(binding("child"), GraphValue::Object(child_record));
    pair.set_field(parent_record, "n", GraphValue::Integer(9));
    pair.set_field(child_record, "x", GraphValue::Integer(4));
    pair.commit();

    assert_eq!(pair.auth.depth(), 1);
    assert_eq!(pair.auth.contains_object(child_record).unwrap(), true);
    assert_eq!(
        pair.auth.read_field(parent_record, "n").unwrap(),
        Some(GraphValue::Integer(9))
    );

    pair.rollback();
    assert_eq!(pair.auth.depth(), 0);
    assert_eq!(pair.auth.read_binding(&binding("a")).unwrap(), None);
    assert_eq!(pair.auth.read_binding(&binding("child")).unwrap(), None);
    assert_eq!(pair.auth.contains_object(parent_record).unwrap(), false);
    assert_eq!(pair.auth.contains_object(child_record).unwrap(), false);
}

#[test]
fn selective_recovery_then_mutation_then_rollback_matches_oracle() {
    let mut pair = Pair::new();
    pair.begin();
    pair.bind(binding("a"), GraphValue::Integer(1));
    pair.bind(binding("b"), GraphValue::Integer(2));
    let record = pair.create_record();
    pair.set_field(record, "kept", GraphValue::Integer(1));
    pair.set_field(record, "drop", GraphValue::Integer(2));
    pair.commit();

    pair.begin();
    pair.bind(binding("a"), GraphValue::Integer(10));
    pair.bind(binding("b"), GraphValue::Integer(20));
    pair.set_field(record, "kept", GraphValue::Integer(10));
    pair.remove_field(record, "drop");
    pair.set_field(record, "added", GraphValue::Integer(3));
    let created = pair.create_record();
    pair.set_field(created, "temp", GraphValue::Integer(7));
    pair.bind(binding("created"), GraphValue::Object(created));

    pair.recover_selected(&[
        binding("a"),
        binding("a"),
        MutationTarget::ObjectField {
            object_id: record,
            field: "drop".to_owned(),
        },
        MutationTarget::ObjectField {
            object_id: record,
            field: "added".to_owned(),
        },
        MutationTarget::ArrayElement {
            object_id: record,
            index: 0,
        },
    ]);
    assert_eq!(
        pair.auth.read_binding(&binding("b")).unwrap(),
        Some(GraphValue::Integer(20))
    );
    assert_eq!(
        pair.auth.read_field(record, "kept").unwrap(),
        Some(GraphValue::Integer(10))
    );

    pair.bind(binding("a"), GraphValue::Integer(30));
    pair.set_field(record, "later", GraphValue::Integer(5));
    pair.rollback();

    assert_eq!(
        pair.auth.read_binding(&binding("a")).unwrap(),
        Some(GraphValue::Integer(1))
    );
    assert_eq!(
        pair.auth.read_binding(&binding("b")).unwrap(),
        Some(GraphValue::Integer(2))
    );
    assert_eq!(pair.auth.read_binding(&binding("created")).unwrap(), None);
    assert_eq!(pair.auth.contains_object(created).unwrap(), false);
    assert_eq!(
        pair.auth.read_field(record, "drop").unwrap(),
        Some(GraphValue::Integer(2))
    );
    assert_eq!(pair.auth.read_field(record, "added").unwrap(), None);
    assert_eq!(pair.auth.read_field(record, "later").unwrap(), None);
}

#[test]
fn allocation_rollback_matches_oracle() {
    let mut pair = Pair::new();
    pair.begin();
    let parent_record = pair.create_record();
    pair.begin();
    let child_record = pair.create_record();
    let child_array = pair.create_array(vec![GraphValue::Object(child_record)]);
    pair.rollback();
    assert_eq!(pair.auth.contains_object(parent_record).unwrap(), true);
    assert_eq!(pair.auth.contains_object(child_record).unwrap(), false);
    assert_eq!(pair.auth.contains_object(child_array).unwrap(), false);

    pair.begin();
    let transferred = pair.create_record();
    pair.commit();
    assert_eq!(pair.auth.contains_object(transferred).unwrap(), true);
    pair.rollback();
    assert_eq!(pair.auth.object_count(), 0);
    assert_eq!(pair.auth.contains_object(parent_record).unwrap(), false);
    assert_eq!(pair.auth.contains_object(transferred).unwrap(), false);

    let fresh = pair.create_record();
    assert_ne!(fresh, parent_record);
    assert_ne!(fresh, transferred);
    pair.begin();
    pair.bind(binding("root"), GraphValue::Object(fresh));
    pair.commit();
    pair.collect_garbage();
    assert_eq!(pair.auth.contains_object(fresh).unwrap(), true);
    pair.begin();
    pair.unbind(&binding("root"));
    pair.commit();
    pair.collect_garbage();
    assert_eq!(pair.auth.contains_object(fresh).unwrap(), false);
}

#[test]
fn alias_and_object_identity_match_oracle() {
    let mut pair = Pair::new();
    let array = pair.create_array(vec![GraphValue::Integer(1)]);
    let left = pair.create_record();
    let right = pair.create_record();
    pair.begin();
    pair.bind(binding("left"), GraphValue::Object(array));
    pair.bind(binding("right"), GraphValue::Object(array));
    pair.set_field(left, "next", GraphValue::Object(right));
    pair.set_field(right, "next", GraphValue::Object(left));
    pair.set_field(left, "item", GraphValue::Object(array));
    pair.bind(binding("cycle"), GraphValue::Object(left));
    pair.commit();

    let auth_left = pair.auth.read_binding(&binding("left")).unwrap();
    let auth_right = pair.auth.read_binding(&binding("right")).unwrap();
    assert_eq!(auth_left, auth_right);
    assert_eq!(auth_left, Some(GraphValue::Object(array)));

    let oracle_array = pair.to_oracle[&array];
    assert_eq!(
        pair.oracle.bindings().get(&binding("left")),
        pair.oracle.bindings().get(&binding("right"))
    );
    assert_eq!(
        pair.oracle.bindings().get(&binding("left")),
        Some(&GraphValue::Object(oracle_array))
    );

    pair.begin();
    pair.set_array_element(array, 0, GraphValue::Integer(9));
    assert_eq!(
        pair.auth.read_array_element(array, 0).unwrap(),
        GraphValue::Integer(9)
    );
    pair.rollback();
    assert_eq!(
        pair.auth.read_array_element(array, 0).unwrap(),
        GraphValue::Integer(1)
    );

    let orphan = pair.create_record();
    pair.begin();
    pair.set_field(orphan, "n", GraphValue::Integer(1));
    pair.set_field(orphan, "self", GraphValue::Object(orphan));
    pair.commit();
    pair.collect_garbage();
    assert_eq!(pair.auth.contains_object(orphan).unwrap(), false);
    assert_eq!(pair.auth.contains_object(left).unwrap(), true);
    assert_eq!(pair.auth.contains_object(right).unwrap(), true);
    assert_eq!(pair.auth.contains_object(array).unwrap(), true);
}

#[cfg(feature = "test-hooks")]
#[test]
fn failure_retry_final_state_matches_oracle_rollback() {
    let mut pair = Pair::new();
    let record = pair.create_record();
    let array = pair.create_array(vec![GraphValue::Integer(5)]);
    pair.begin();
    pair.bind(binding("a"), GraphValue::Integer(1));
    pair.set_field(record, "n", GraphValue::Integer(1));
    pair.commit();

    pair.begin();
    let allocated = pair.create_record();
    pair.bind(binding("a"), GraphValue::Integer(10));
    pair.bind(binding("temp"), GraphValue::Object(allocated));
    pair.set_field(record, "n", GraphValue::Integer(99));
    pair.set_array_element(array, 0, GraphValue::Integer(99));
    pair.set_field(allocated, "x", GraphValue::Integer(4));

    assert_eq!(
        pair.auth.rollback_with_failure_after(1),
        Err(UnifiedError::InjectedFailure)
    );
    assert_eq!(pair.auth.depth(), 1);
    assert!(pair.auth.journal_len() > 0);
    assert_eq!(pair.auth.object_count(), 3);

    let remaining = pair.auth.rollback().unwrap();
    assert!(remaining >= 1);
    let expected = pair.oracle.rollback().unwrap();
    assert!(expected > remaining);
    pair.assert_parity();
    assert_eq!(
        pair.auth.read_binding(&binding("a")).unwrap(),
        Some(GraphValue::Integer(1))
    );
    assert_eq!(pair.auth.read_binding(&binding("temp")).unwrap(), None);
    assert_eq!(pair.auth.contains_object(allocated).unwrap(), false);
    assert_eq!(
        pair.auth.read_array_element(array, 0).unwrap(),
        GraphValue::Integer(5)
    );
    assert_eq!(
        pair.auth.read_field(record, "n").unwrap(),
        Some(GraphValue::Integer(1))
    );
}

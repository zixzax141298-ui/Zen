use crate::MutationTarget;
use std::cell::RefCell;
use std::collections::{BTreeMap, BTreeSet};
use std::rc::Rc;

pub type ObjectId = u64;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum GraphValue {
    Integer(i64),
    Object(ObjectId),
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum GraphObject {
    Array(Vec<GraphValue>),
    Record(BTreeMap<String, GraphValue>),
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum GraphError {
    NoActiveTransaction,
    TransactionActive,
    RollbackPending,
    InjectedFailure,
    InvalidTarget,
    MissingObject(ObjectId),
    WrongObjectKind(ObjectId),
    ArrayIndexOutOfBounds { object_id: ObjectId, index: usize },
    MissingBinding,
    ObjectIdExhausted,
}

#[derive(Debug, Default)]
struct GraphLayer {
    before: BTreeMap<MutationTarget, Option<GraphValue>>,
    // Objects allocated by this transaction. Child commit transfers these
    // allocations to the parent; rollback deletes them after state recovery.
    allocations: Vec<ObjectId>,
    rollback_pending: bool,
}

#[derive(Debug, Default)]
struct GraphCore {
    next_object_id: ObjectId,
    objects: BTreeMap<ObjectId, GraphObject>,
    roots: BTreeMap<MutationTarget, GraphValue>,
    layers: Vec<GraphLayer>,
}

#[derive(Clone, Debug, Default)]
pub struct GraphAuthority {
    core: Rc<RefCell<GraphCore>>,
}

impl GraphAuthority {
    pub fn new() -> Self {
        Self::default()
    }

    fn ensure_available(core: &GraphCore) -> Result<(), GraphError> {
        if core.layers.iter().any(|layer| layer.rollback_pending) {
            return Err(GraphError::RollbackPending);
        }
        Ok(())
    }

    pub fn begin(&self) -> Result<(), GraphError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;
        core.layers.push(GraphLayer::default());
        Ok(())
    }

    // Metadata only: these methods do not expose graph values.
    pub fn depth(&self) -> usize {
        self.core.borrow().layers.len()
    }

    pub fn object_count(&self) -> usize {
        self.core.borrow().objects.len()
    }

    fn allocate_id(core: &mut GraphCore) -> Result<ObjectId, GraphError> {
        core.next_object_id = core
            .next_object_id
            .checked_add(1)
            .ok_or(GraphError::ObjectIdExhausted)?;
        Ok(core.next_object_id)
    }

    pub fn create_array(&self, values: Vec<GraphValue>) -> Result<ObjectId, GraphError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;
        Self::validate_references(&core, &values)?;

        let id = Self::allocate_id(&mut core)?;
        core.objects.insert(id, GraphObject::Array(values));

        if let Some(layer) = core.layers.last_mut() {
            layer.allocations.push(id);
        }

        Ok(id)
    }

    pub fn create_record(&self) -> Result<ObjectId, GraphError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;

        let id = Self::allocate_id(&mut core)?;
        core.objects
            .insert(id, GraphObject::Record(BTreeMap::new()));

        if let Some(layer) = core.layers.last_mut() {
            layer.allocations.push(id);
        }

        Ok(id)
    }

    fn validate_references(core: &GraphCore, values: &[GraphValue]) -> Result<(), GraphError> {
        for value in values {
            Self::validate_value(core, value)?;
        }
        Ok(())
    }

    fn validate_value(core: &GraphCore, value: &GraphValue) -> Result<(), GraphError> {
        if let GraphValue::Object(id) = value {
            if !core.objects.contains_key(id) {
                return Err(GraphError::MissingObject(*id));
            }
        }
        Ok(())
    }

    fn capture(
        core: &mut GraphCore,
        target: MutationTarget,
        before: Option<GraphValue>,
    ) -> Result<(), GraphError> {
        let layer = core
            .layers
            .last_mut()
            .ok_or(GraphError::NoActiveTransaction)?;

        layer.before.entry(target).or_insert(before);
        Ok(())
    }

    fn validate_binding_target(target: &MutationTarget) -> Result<(), GraphError> {
        match target {
            MutationTarget::Binding { .. } => Ok(()),
            _ => Err(GraphError::InvalidTarget),
        }
    }

    pub fn bind(&self, target: MutationTarget, value: GraphValue) -> Result<(), GraphError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;
        Self::validate_binding_target(&target)?;
        Self::validate_value(&core, &value)?;

        let before = core.roots.get(&target).cloned();
        Self::capture(&mut core, target.clone(), before)?;
        core.roots.insert(target, value);
        Ok(())
    }

    pub fn unbind(&self, target: &MutationTarget) -> Result<(), GraphError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;
        Self::validate_binding_target(target)?;

        let target = target.clone();
        let before = core
            .roots
            .get(&target)
            .cloned()
            .ok_or(GraphError::MissingBinding)?;

        Self::capture(&mut core, target.clone(), Some(before))?;
        core.roots.remove(&target);
        Ok(())
    }

    pub fn read_binding(&self, target: &MutationTarget) -> Result<Option<GraphValue>, GraphError> {
        let core = self.core.borrow();
        Self::ensure_available(&core)?;
        Self::validate_binding_target(target)?;
        Ok(core.roots.get(target).cloned())
    }

    pub fn read_array_element(
        &self,
        object_id: ObjectId,
        index: usize,
    ) -> Result<GraphValue, GraphError> {
        let core = self.core.borrow();
        Self::ensure_available(&core)?;

        match core.objects.get(&object_id) {
            None => Err(GraphError::MissingObject(object_id)),
            Some(GraphObject::Record(_)) => Err(GraphError::WrongObjectKind(object_id)),
            Some(GraphObject::Array(values)) => values
                .get(index)
                .cloned()
                .ok_or(GraphError::ArrayIndexOutOfBounds { object_id, index }),
        }
    }

    pub fn read_field(
        &self,
        object_id: ObjectId,
        field: &str,
    ) -> Result<Option<GraphValue>, GraphError> {
        let core = self.core.borrow();
        Self::ensure_available(&core)?;

        match core.objects.get(&object_id) {
            None => Err(GraphError::MissingObject(object_id)),
            Some(GraphObject::Array(_)) => Err(GraphError::WrongObjectKind(object_id)),
            Some(GraphObject::Record(fields)) => Ok(fields.get(field).cloned()),
        }
    }

    pub fn set_array_element(
        &self,
        object_id: ObjectId,
        index: usize,
        value: GraphValue,
    ) -> Result<(), GraphError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;
        Self::validate_value(&core, &value)?;

        let before = match core.objects.get(&object_id) {
            None => return Err(GraphError::MissingObject(object_id)),
            Some(GraphObject::Record(_)) => {
                return Err(GraphError::WrongObjectKind(object_id));
            }
            Some(GraphObject::Array(values)) => values
                .get(index)
                .cloned()
                .ok_or(GraphError::ArrayIndexOutOfBounds { object_id, index })?,
        };

        let target = MutationTarget::ArrayElement { object_id, index };
        Self::capture(&mut core, target, Some(before))?;

        match core.objects.get_mut(&object_id) {
            Some(GraphObject::Array(values)) => {
                values[index] = value;
                Ok(())
            }
            Some(GraphObject::Record(_)) => Err(GraphError::WrongObjectKind(object_id)),
            None => Err(GraphError::MissingObject(object_id)),
        }
    }

    pub fn set_field(
        &self,
        object_id: ObjectId,
        field: &str,
        value: GraphValue,
    ) -> Result<(), GraphError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;

        let field = field.to_owned();
        Self::validate_value(&core, &value)?;

        let before = match core.objects.get(&object_id) {
            None => return Err(GraphError::MissingObject(object_id)),
            Some(GraphObject::Array(_)) => {
                return Err(GraphError::WrongObjectKind(object_id));
            }
            Some(GraphObject::Record(fields)) => fields.get(&field).cloned(),
        };

        let target = MutationTarget::ObjectField {
            object_id,
            field: field.clone(),
        };
        Self::capture(&mut core, target, before)?;

        match core.objects.get_mut(&object_id) {
            Some(GraphObject::Record(fields)) => {
                fields.insert(field, value);
                Ok(())
            }
            Some(GraphObject::Array(_)) => Err(GraphError::WrongObjectKind(object_id)),
            None => Err(GraphError::MissingObject(object_id)),
        }
    }

    pub fn commit(&self) -> Result<(), GraphError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;

        let child = core.layers.pop().ok_or(GraphError::NoActiveTransaction)?;

        if let Some(parent) = core.layers.last_mut() {
            for (target, before) in child.before {
                parent.before.entry(target).or_insert(before);
            }

            // A committed child's allocations remain provisional until the
            // outermost transaction commits.
            parent.allocations.extend(child.allocations);
        }

        // With no parent, this is a top-level commit. The objects become
        // ordinary heap objects and may later be reclaimed by garbage collection.
        Ok(())
    }

    pub fn rollback(&self) -> Result<usize, GraphError> {
        self.rollback_impl(None)
    }

    /// Deterministic failure hook for acceptance tests.
    /// Fails after `successful_restores` entries have been restored.
    pub fn rollback_with_failure_after(
        &self,
        successful_restores: usize,
    ) -> Result<usize, GraphError> {
        self.rollback_impl(Some(successful_restores))
    }

    fn rollback_impl(&self, fail_after: Option<usize>) -> Result<usize, GraphError> {
        let mut core = self.core.borrow_mut();

        if core.layers.is_empty() {
            return Err(GraphError::NoActiveTransaction);
        }

        // Keep the layer in the journal until every snapshot is restored.
        // Once pending, every public graph operation except rollback is blocked.
        core.layers
            .last_mut()
            .expect("layer existence checked")
            .rollback_pending = true;

        let mut restored = 0usize;

        loop {
            let next = {
                let layer = core.layers.last().expect("pending layer must exist");
                layer
                    .before
                    .last_key_value()
                    .map(|(target, before)| (target.clone(), before.clone()))
            };

            let Some((target, before)) = next else {
                // State restoration is complete. Only now may allocations
                // owned by this transaction be removed.
                //
                // Remove the object before removing its journal entry. If an
                // unwind occurs between these operations, retrying the removal
                // is harmless because BTreeMap::remove is idempotent here.
                let allocation = core
                    .layers
                    .last()
                    .and_then(|layer| layer.allocations.last())
                    .copied();

                if let Some(object_id) = allocation {
                    core.objects.remove(&object_id);

                    core.layers
                        .last_mut()
                        .expect("pending layer must exist")
                        .allocations
                        .pop();

                    continue;
                }

                core.layers.pop();
                return Ok(restored);
            };

            if fail_after == Some(restored) {
                return Err(GraphError::InjectedFailure);
            }

            // Do not remove the snapshot until restoration has succeeded.
            Self::restore_one(&mut core, &target, before)?;

            let layer = core.layers.last_mut().expect("pending layer must exist");
            layer.before.remove(&target);
            restored += 1;
        }
    }

    fn restore_one(
        core: &mut GraphCore,
        target: &MutationTarget,
        before: Option<GraphValue>,
    ) -> Result<(), GraphError> {
        match target {
            MutationTarget::Binding { .. } => {
                match before {
                    Some(value) => {
                        Self::validate_value(core, &value)?;
                        core.roots.insert(target.clone(), value);
                    }
                    None => {
                        core.roots.remove(target);
                    }
                }
                Ok(())
            }
            MutationTarget::ArrayElement { object_id, index } => {
                let value = before.ok_or(GraphError::InvalidTarget)?;
                Self::validate_value(core, &value)?;

                match core.objects.get_mut(object_id) {
                    None => Err(GraphError::MissingObject(*object_id)),
                    Some(GraphObject::Record(_)) => Err(GraphError::WrongObjectKind(*object_id)),
                    Some(GraphObject::Array(values)) => {
                        let slot =
                            values
                                .get_mut(*index)
                                .ok_or(GraphError::ArrayIndexOutOfBounds {
                                    object_id: *object_id,
                                    index: *index,
                                })?;
                        *slot = value;
                        Ok(())
                    }
                }
            }
            MutationTarget::ObjectField { object_id, field } => {
                if let Some(value) = &before {
                    Self::validate_value(core, value)?;
                }

                match core.objects.get_mut(object_id) {
                    None => Err(GraphError::MissingObject(*object_id)),
                    Some(GraphObject::Array(_)) => Err(GraphError::WrongObjectKind(*object_id)),
                    Some(GraphObject::Record(fields)) => {
                        match before {
                            Some(value) => {
                                fields.insert(field.clone(), value);
                            }
                            None => {
                                fields.remove(field);
                            }
                        }
                        Ok(())
                    }
                }
            }
        }
    }

    pub fn collect_garbage(&self) -> Result<usize, GraphError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;

        if !core.layers.is_empty() {
            return Err(GraphError::TransactionActive);
        }

        let mut reachable = BTreeSet::new();
        let mut pending = Vec::new();

        for value in core.roots.values() {
            if let GraphValue::Object(id) = value {
                pending.push(*id);
            }
        }

        while let Some(id) = pending.pop() {
            if !reachable.insert(id) {
                continue;
            }

            let object = core.objects.get(&id).ok_or(GraphError::MissingObject(id))?;

            match object {
                GraphObject::Array(values) => {
                    for value in values {
                        if let GraphValue::Object(child) = value {
                            pending.push(*child);
                        }
                    }
                }
                GraphObject::Record(fields) => {
                    for value in fields.values() {
                        if let GraphValue::Object(child) = value {
                            pending.push(*child);
                        }
                    }
                }
            }
        }

        let before = core.objects.len();
        core.objects.retain(|id, _| reachable.contains(id));
        Ok(before - core.objects.len())
    }

    pub fn contains_object(&self, id: ObjectId) -> Result<bool, GraphError> {
        let core = self.core.borrow();
        Self::ensure_available(&core)?;
        Ok(core.objects.contains_key(&id))
    }
}

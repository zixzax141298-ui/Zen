//! One transaction authority for bindings and the object graph.
//!
//! Recovery and graph state share a single layer stack and a single
//! before-image journal. This module does not wrap `RecoveryAuthority`
//! or `GraphAuthority`.

use crate::graph::{GraphObject, GraphValue, ObjectId};
use crate::MutationTarget;
use std::cell::RefCell;
use std::collections::{BTreeMap, BTreeSet};
use std::rc::Rc;
use std::sync::atomic::{AtomicU64, Ordering};

// Object IDs are unique across UnifiedAuthority instances and are never reused.
static NEXT_OBJECT_ID: AtomicU64 = AtomicU64::new(0);

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum UnifiedError {
    NoActiveTransaction,
    TransactionActive,
    RollbackPending,
    #[cfg(feature = "test-hooks")]
    InjectedFailure,
    InvalidTarget,
    MissingObject(ObjectId),
    WrongObjectKind(ObjectId),
    ArrayIndexOutOfBounds {
        object_id: ObjectId,
        index: usize,
    },
    MissingBinding,
    MissingField {
        object_id: ObjectId,
        field: String,
    },
    IdExhausted,
}

/// Observable bindings, heap, and transaction depth.
/// This is not the journal.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct LogicalState {
    pub depth: usize,
    pub bindings: BTreeMap<MutationTarget, GraphValue>,
    pub objects: BTreeMap<ObjectId, GraphObject>,
}

#[derive(Clone, Debug)]
struct Layer {
    id: u64,
    before: BTreeMap<MutationTarget, Option<GraphValue>>,
    allocations: Vec<ObjectId>,
    rollback_pending: bool,
}

#[derive(Debug, Default)]
struct Core {
    next_layer_id: u64,
    bindings: BTreeMap<MutationTarget, GraphValue>,
    objects: BTreeMap<ObjectId, GraphObject>,
    layers: Vec<Layer>,
}

#[derive(Clone, Debug, Default)]
pub struct UnifiedAuthority {
    core: Rc<RefCell<Core>>,
}

/// Dropping a handle does not commit, roll back, or discard the journal.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TransactionHandle {
    id: u64,
}

impl TransactionHandle {
    pub fn id(&self) -> u64 {
        self.id
    }
}

impl UnifiedAuthority {
    pub fn new() -> Self {
        Self::default()
    }

    fn ensure_available(core: &Core) -> Result<(), UnifiedError> {
        if core.layers.iter().any(|layer| layer.rollback_pending) {
            return Err(UnifiedError::RollbackPending);
        }
        Ok(())
    }

    pub fn begin(&self) -> Result<TransactionHandle, UnifiedError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;

        core.next_layer_id = core
            .next_layer_id
            .checked_add(1)
            .ok_or(UnifiedError::IdExhausted)?;
        let id = core.next_layer_id;
        core.layers.push(Layer {
            id,
            before: BTreeMap::new(),
            allocations: Vec::new(),
            rollback_pending: false,
        });
        Ok(TransactionHandle { id })
    }

    pub fn depth(&self) -> usize {
        self.core.borrow().layers.len()
    }

    pub fn current_transaction_id(&self) -> Option<u64> {
        self.core.borrow().layers.last().map(|layer| layer.id)
    }

    pub fn object_count(&self) -> usize {
        self.core.borrow().objects.len()
    }

    pub fn journal_len(&self) -> usize {
        self.core
            .borrow()
            .layers
            .last()
            .map(|layer| layer.before.len())
            .unwrap_or(0)
    }

    pub fn logical_state(&self) -> Result<LogicalState, UnifiedError> {
        let core = self.core.borrow();
        Self::ensure_available(&core)?;
        Ok(LogicalState {
            depth: core.layers.len(),
            bindings: core.bindings.clone(),
            objects: core.objects.clone(),
        })
    }

    fn allocate_id() -> Result<ObjectId, UnifiedError> {
        NEXT_OBJECT_ID
            .try_update(Ordering::Relaxed, Ordering::Relaxed, |current| {
                current.checked_add(1)
            })
            .map(|previous| previous + 1)
            .map_err(|_| UnifiedError::IdExhausted)
    }

    fn validate_value(core: &Core, value: &GraphValue) -> Result<(), UnifiedError> {
        if let GraphValue::Object(id) = value {
            if !core.objects.contains_key(id) {
                return Err(UnifiedError::MissingObject(*id));
            }
        }
        Ok(())
    }

    fn validate_references(core: &Core, values: &[GraphValue]) -> Result<(), UnifiedError> {
        for value in values {
            Self::validate_value(core, value)?;
        }
        Ok(())
    }

    fn capture(
        core: &mut Core,
        target: MutationTarget,
        before: Option<GraphValue>,
    ) -> Result<(), UnifiedError> {
        let layer = core
            .layers
            .last_mut()
            .ok_or(UnifiedError::NoActiveTransaction)?;
        layer.before.entry(target).or_insert(before);
        Ok(())
    }

    fn validate_binding_target(target: &MutationTarget) -> Result<(), UnifiedError> {
        match target {
            MutationTarget::Binding { .. } => Ok(()),
            _ => Err(UnifiedError::InvalidTarget),
        }
    }

    pub fn create_array(&self, values: Vec<GraphValue>) -> Result<ObjectId, UnifiedError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;
        Self::validate_references(&core, &values)?;

        let id = Self::allocate_id()?;
        core.objects.insert(id, GraphObject::Array(values));
        if let Some(layer) = core.layers.last_mut() {
            layer.allocations.push(id);
        }
        Ok(id)
    }

    pub fn create_record(&self) -> Result<ObjectId, UnifiedError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;

        let id = Self::allocate_id()?;
        core.objects
            .insert(id, GraphObject::Record(BTreeMap::new()));
        if let Some(layer) = core.layers.last_mut() {
            layer.allocations.push(id);
        }
        Ok(id)
    }

    pub fn bind(&self, target: MutationTarget, value: GraphValue) -> Result<(), UnifiedError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;
        Self::validate_binding_target(&target)?;
        Self::validate_value(&core, &value)?;

        let before = core.bindings.get(&target).cloned();
        Self::capture(&mut core, target.clone(), before)?;
        core.bindings.insert(target, value);
        Ok(())
    }

    pub fn unbind(&self, target: &MutationTarget) -> Result<(), UnifiedError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;
        Self::validate_binding_target(target)?;

        let before = core
            .bindings
            .get(target)
            .cloned()
            .ok_or(UnifiedError::MissingBinding)?;
        let target = target.clone();
        Self::capture(&mut core, target.clone(), Some(before))?;
        core.bindings.remove(&target);
        Ok(())
    }

    pub fn read_binding(
        &self,
        target: &MutationTarget,
    ) -> Result<Option<GraphValue>, UnifiedError> {
        let core = self.core.borrow();
        Self::ensure_available(&core)?;
        Self::validate_binding_target(target)?;
        Ok(core.bindings.get(target).cloned())
    }

    pub fn read_array_element(
        &self,
        object_id: ObjectId,
        index: usize,
    ) -> Result<GraphValue, UnifiedError> {
        let core = self.core.borrow();
        Self::ensure_available(&core)?;
        match core.objects.get(&object_id) {
            None => Err(UnifiedError::MissingObject(object_id)),
            Some(GraphObject::Record(_)) => Err(UnifiedError::WrongObjectKind(object_id)),
            Some(GraphObject::Array(values)) => values
                .get(index)
                .cloned()
                .ok_or(UnifiedError::ArrayIndexOutOfBounds { object_id, index }),
        }
    }

    pub fn read_field(
        &self,
        object_id: ObjectId,
        field: &str,
    ) -> Result<Option<GraphValue>, UnifiedError> {
        let core = self.core.borrow();
        Self::ensure_available(&core)?;
        match core.objects.get(&object_id) {
            None => Err(UnifiedError::MissingObject(object_id)),
            Some(GraphObject::Array(_)) => Err(UnifiedError::WrongObjectKind(object_id)),
            Some(GraphObject::Record(fields)) => Ok(fields.get(field).cloned()),
        }
    }

    pub fn set_array_element(
        &self,
        object_id: ObjectId,
        index: usize,
        value: GraphValue,
    ) -> Result<(), UnifiedError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;
        Self::validate_value(&core, &value)?;

        let before = match core.objects.get(&object_id) {
            None => return Err(UnifiedError::MissingObject(object_id)),
            Some(GraphObject::Record(_)) => {
                return Err(UnifiedError::WrongObjectKind(object_id));
            }
            Some(GraphObject::Array(values)) => values
                .get(index)
                .cloned()
                .ok_or(UnifiedError::ArrayIndexOutOfBounds { object_id, index })?,
        };

        Self::capture(
            &mut core,
            MutationTarget::ArrayElement { object_id, index },
            Some(before),
        )?;

        match core.objects.get_mut(&object_id) {
            Some(GraphObject::Array(values)) => {
                values[index] = value;
                Ok(())
            }
            Some(GraphObject::Record(_)) => Err(UnifiedError::WrongObjectKind(object_id)),
            None => Err(UnifiedError::MissingObject(object_id)),
        }
    }

    pub fn set_field(
        &self,
        object_id: ObjectId,
        field: &str,
        value: GraphValue,
    ) -> Result<(), UnifiedError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;
        let field = field.to_owned();
        Self::validate_value(&core, &value)?;

        let before = match core.objects.get(&object_id) {
            None => return Err(UnifiedError::MissingObject(object_id)),
            Some(GraphObject::Array(_)) => {
                return Err(UnifiedError::WrongObjectKind(object_id));
            }
            Some(GraphObject::Record(fields)) => fields.get(&field).cloned(),
        };

        Self::capture(
            &mut core,
            MutationTarget::ObjectField {
                object_id,
                field: field.clone(),
            },
            before,
        )?;

        match core.objects.get_mut(&object_id) {
            Some(GraphObject::Record(fields)) => {
                fields.insert(field, value);
                Ok(())
            }
            Some(GraphObject::Array(_)) => Err(UnifiedError::WrongObjectKind(object_id)),
            None => Err(UnifiedError::MissingObject(object_id)),
        }
    }

    pub fn remove_field(&self, object_id: ObjectId, field: &str) -> Result<(), UnifiedError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;
        let field = field.to_owned();

        let before = match core.objects.get(&object_id) {
            None => return Err(UnifiedError::MissingObject(object_id)),
            Some(GraphObject::Array(_)) => {
                return Err(UnifiedError::WrongObjectKind(object_id));
            }
            Some(GraphObject::Record(fields)) => {
                fields
                    .get(&field)
                    .cloned()
                    .ok_or_else(|| UnifiedError::MissingField {
                        object_id,
                        field: field.clone(),
                    })?
            }
        };

        Self::capture(
            &mut core,
            MutationTarget::ObjectField {
                object_id,
                field: field.clone(),
            },
            Some(before),
        )?;

        match core.objects.get_mut(&object_id) {
            Some(GraphObject::Record(fields)) => {
                fields.remove(&field);
                Ok(())
            }
            Some(GraphObject::Array(_)) => Err(UnifiedError::WrongObjectKind(object_id)),
            None => Err(UnifiedError::MissingObject(object_id)),
        }
    }

    pub fn commit(&self) -> Result<(), UnifiedError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;

        let layer_count = core.layers.len();
        if layer_count == 0 {
            return Err(UnifiedError::NoActiveTransaction);
        }
        if layer_count == 1 {
            core.layers.pop();
            return Ok(());
        }

        let child_index = layer_count - 1;
        let parent_index = child_index - 1;
        let child = core.layers[child_index].clone();
        let mut merged_parent = core.layers[parent_index].clone();

        for (target, before) in &child.before {
            merged_parent
                .before
                .entry(target.clone())
                .or_insert_with(|| before.clone());
        }
        merge_sorted_unique_allocations(&mut merged_parent.allocations, &child.allocations);

        core.layers[parent_index] = merged_parent;
        core.layers.pop();
        Ok(())
    }

    pub fn rollback(&self) -> Result<usize, UnifiedError> {
        self.rollback_impl(None)
    }

    /// Fail after `successful_restores` before-images have been restored.
    /// Completed entries are dropped. Unfinished entries and allocations stay.
    #[cfg(feature = "test-hooks")]
    pub fn rollback_with_failure_after(
        &self,
        successful_restores: usize,
    ) -> Result<usize, UnifiedError> {
        self.rollback_impl(Some(successful_restores))
    }

    #[cfg_attr(not(feature = "test-hooks"), allow(unused_variables))]
    fn rollback_impl(&self, fail_after: Option<usize>) -> Result<usize, UnifiedError> {
        let mut core = self.core.borrow_mut();
        if core.layers.is_empty() {
            return Err(UnifiedError::NoActiveTransaction);
        }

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
                while let Some(object_id) = core
                    .layers
                    .last()
                    .and_then(|layer| layer.allocations.last())
                    .copied()
                {
                    core.objects.remove(&object_id);
                    core.layers
                        .last_mut()
                        .expect("pending layer must exist")
                        .allocations
                        .pop();
                }
                core.layers.pop();
                return Ok(restored);
            };

            #[cfg(feature = "test-hooks")]
            if fail_after == Some(restored) {
                return Err(UnifiedError::InjectedFailure);
            }

            Self::restore_one(&mut core, &target, before)?;
            let layer = core.layers.last_mut().expect("pending layer must exist");
            layer.before.remove(&target);
            restored += 1;
        }
    }

    /// Restore requested targets from the current layer's before-images.
    ///
    /// Journal entries are kept, so a later full rollback still restores the
    /// transaction-start state. Unknown targets are ignored. Repeated targets
    /// are restored once. Validation runs before any target is written.
    pub fn recover_selected(&self, targets: &[MutationTarget]) -> Result<usize, UnifiedError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;
        if core.layers.is_empty() {
            return Err(UnifiedError::NoActiveTransaction);
        }

        let mut seen = BTreeSet::new();
        let mut planned = Vec::new();
        for target in targets {
            if !seen.insert(target.clone()) {
                continue;
            }
            let Some(before) = core
                .layers
                .last()
                .expect("layer existence checked")
                .before
                .get(target)
                .cloned()
            else {
                continue;
            };
            Self::validate_restore(&core, target, &before)?;
            planned.push((target.clone(), before));
        }

        let mut trial = Core {
            next_layer_id: core.next_layer_id,
            bindings: core.bindings.clone(),
            objects: core.objects.clone(),
            layers: Vec::new(),
        };
        for (target, before) in &planned {
            Self::restore_one(&mut trial, target, before.clone())?;
        }
        core.bindings = trial.bindings;
        core.objects = trial.objects;
        Ok(planned.len())
    }

    fn validate_restore(
        core: &Core,
        target: &MutationTarget,
        before: &Option<GraphValue>,
    ) -> Result<(), UnifiedError> {
        match target {
            MutationTarget::Binding { .. } => {
                if let Some(value) = before {
                    Self::validate_value(core, value)?;
                }
                Ok(())
            }
            MutationTarget::ArrayElement { object_id, index } => {
                let value = before.as_ref().ok_or(UnifiedError::InvalidTarget)?;
                Self::validate_value(core, value)?;
                match core.objects.get(object_id) {
                    None => Err(UnifiedError::MissingObject(*object_id)),
                    Some(GraphObject::Record(_)) => Err(UnifiedError::WrongObjectKind(*object_id)),
                    Some(GraphObject::Array(values)) => {
                        if *index >= values.len() {
                            Err(UnifiedError::ArrayIndexOutOfBounds {
                                object_id: *object_id,
                                index: *index,
                            })
                        } else {
                            Ok(())
                        }
                    }
                }
            }
            MutationTarget::ObjectField {
                object_id,
                field: _,
            } => {
                if let Some(value) = before {
                    Self::validate_value(core, value)?;
                }
                match core.objects.get(object_id) {
                    None => Err(UnifiedError::MissingObject(*object_id)),
                    Some(GraphObject::Array(_)) => Err(UnifiedError::WrongObjectKind(*object_id)),
                    Some(GraphObject::Record(_)) => Ok(()),
                }
            }
        }
    }

    fn restore_one(
        core: &mut Core,
        target: &MutationTarget,
        before: Option<GraphValue>,
    ) -> Result<(), UnifiedError> {
        Self::validate_restore(core, target, &before)?;
        match target {
            MutationTarget::Binding { .. } => match before {
                Some(value) => {
                    core.bindings.insert(target.clone(), value);
                }
                None => {
                    core.bindings.remove(target);
                }
            },
            MutationTarget::ArrayElement { object_id, index } => {
                let value = before.ok_or(UnifiedError::InvalidTarget)?;
                match core.objects.get_mut(object_id) {
                    Some(GraphObject::Array(values)) => {
                        values[*index] = value;
                    }
                    Some(GraphObject::Record(_)) => {
                        return Err(UnifiedError::WrongObjectKind(*object_id));
                    }
                    None => return Err(UnifiedError::MissingObject(*object_id)),
                }
            }
            MutationTarget::ObjectField { object_id, field } => {
                match core.objects.get_mut(object_id) {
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

    pub fn collect_garbage(&self) -> Result<usize, UnifiedError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;
        if !core.layers.is_empty() {
            return Err(UnifiedError::TransactionActive);
        }

        let reachable = reachable_ids(&core.bindings, &core.objects)?;
        let before = core.objects.len();
        core.objects.retain(|id, _| reachable.contains(id));
        Ok(before - core.objects.len())
    }

    pub fn contains_object(&self, id: ObjectId) -> Result<bool, UnifiedError> {
        let core = self.core.borrow();
        Self::ensure_available(&core)?;
        Ok(core.objects.contains_key(&id))
    }
}

fn reachable_ids(
    bindings: &BTreeMap<MutationTarget, GraphValue>,
    objects: &BTreeMap<ObjectId, GraphObject>,
) -> Result<BTreeSet<ObjectId>, UnifiedError> {
    let mut reachable = BTreeSet::new();
    let mut pending = Vec::new();
    for value in bindings.values() {
        if let GraphValue::Object(id) = value {
            pending.push(*id);
        }
    }
    while let Some(id) = pending.pop() {
        if !reachable.insert(id) {
            continue;
        }
        let object = objects.get(&id).ok_or(UnifiedError::MissingObject(id))?;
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
    Ok(reachable)
}

fn merge_sorted_unique_allocations(parent: &mut Vec<ObjectId>, child: &[ObjectId]) {
    if child.is_empty() {
        return;
    }
    if parent.last().map_or(true, |last| *last < child[0]) {
        parent.extend_from_slice(child);
        return;
    }
    if parent.ends_with(child) {
        return;
    }

    let mut merged = Vec::with_capacity(parent.len() + child.len());
    let (mut p, mut c) = (0, 0);
    while p < parent.len() && c < child.len() {
        match parent[p].cmp(&child[c]) {
            std::cmp::Ordering::Less => {
                merged.push(parent[p]);
                p += 1;
            }
            std::cmp::Ordering::Greater => {
                merged.push(child[c]);
                c += 1;
            }
            std::cmp::Ordering::Equal => {
                merged.push(parent[p]);
                p += 1;
                c += 1;
            }
        }
    }
    merged.extend_from_slice(&parent[p..]);
    merged.extend_from_slice(&child[c..]);
    *parent = merged;
}

use crate::MutationTarget;
use std::cell::RefCell;
use std::collections::{BTreeMap, BTreeSet};
use std::rc::Rc;
use std::sync::atomic::{AtomicU64, Ordering};

// Object IDs are unique across all GraphAuthority instances in this process.
static NEXT_OBJECT_ID: AtomicU64 = AtomicU64::new(0);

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
    ObjectIdExhausted,
}

#[derive(Clone, Debug, Default)]
struct GraphLayer {
    before: BTreeMap<MutationTarget, Option<GraphValue>>,
    // Objects allocated by this transaction. Child commit transfers these
    // allocations to the parent; rollback deletes them after state recovery.
    allocations: Vec<ObjectId>,
    rollback_pending: bool,
}

// Both journals contain monotonically increasing, unique ObjectIds.
// Normal nested commit appends newer child IDs. A retry after parent
// installation finds the child journal already present as a suffix.
fn merge_sorted_unique_allocations<T: Copy + Ord>(parent: &mut Vec<T>, child: &[T]) {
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

    // Defensive fallback for sorted inputs with partial overlap.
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

#[derive(Debug, Default)]
struct GraphCore {
    objects: BTreeMap<ObjectId, GraphObject>,
    roots: BTreeMap<MutationTarget, GraphValue>,
    layers: Vec<GraphLayer>,
}

#[cfg(test)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum RollbackPanicPoint {
    AfterPendingSet,
    AfterSnapshotRestore,
    AfterObjectRemoval,
}

#[cfg(test)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum CommitPanicPoint {
    AfterSnapshotMerge,
    AfterAllocationMerge,
    AfterParentInstallBeforeChildPop,
}

#[derive(Clone, Debug, Default)]
pub struct GraphAuthority {
    core: Rc<RefCell<GraphCore>>,
    #[cfg(test)]
    panic_point: std::cell::Cell<Option<RollbackPanicPoint>>,
    #[cfg(test)]
    commit_panic_point: std::cell::Cell<Option<CommitPanicPoint>>,
}

impl GraphAuthority {
    pub fn new() -> Self {
        Self::default()
    }

    #[cfg(test)]
    fn panic_if_requested(&self, point: RollbackPanicPoint) {
        if self.panic_point.get() == Some(point) {
            // Disarm before panicking so the recovery retry can proceed.
            self.panic_point.set(None);
            panic!("injected rollback panic at {point:?}");
        }
    }

    #[cfg(test)]
    fn panic_if_commit_requested(&self, point: CommitPanicPoint) {
        if self.commit_panic_point.get() == Some(point) {
            self.commit_panic_point.set(None);
            panic!("injected commit panic at {point:?}");
        }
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

    fn allocate_id() -> Result<ObjectId, GraphError> {
        NEXT_OBJECT_ID
            .try_update(Ordering::Relaxed, Ordering::Relaxed, |current| {
                current.checked_add(1)
            })
            .map(|previous| previous + 1)
            .map_err(|_| GraphError::ObjectIdExhausted)
    }

    pub fn create_array(&self, values: Vec<GraphValue>) -> Result<ObjectId, GraphError> {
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

    pub fn create_record(&self) -> Result<ObjectId, GraphError> {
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

        let layer_count = core.layers.len();
        if layer_count == 0 {
            return Err(GraphError::NoActiveTransaction);
        }

        // A top-level commit has no parent to merge into.
        if layer_count == 1 {
            core.layers.pop();
            return Ok(());
        }

        let child_index = layer_count - 1;
        let parent_index = child_index - 1;

        // Build a candidate parent without modifying the live parent or child.
        // If this stage unwinds, both original layers remain available.
        let child = core.layers[child_index].clone();
        let mut merged_parent = core.layers[parent_index].clone();

        // Preserve the parent's earliest before-image.
        for (target, before) in &child.before {
            merged_parent
                .before
                .entry(target.clone())
                .or_insert_with(|| before.clone());

            #[cfg(test)]
            self.panic_if_commit_requested(CommitPanicPoint::AfterSnapshotMerge);
        }

        // Allocation IDs are unique. The membership check makes retry safe
        // if a panic happens after installing the candidate parent.
        merge_sorted_unique_allocations(&mut merged_parent.allocations, &child.allocations);

        #[cfg(test)]
        if !child.allocations.is_empty() {
            self.panic_if_commit_requested(CommitPanicPoint::AfterAllocationMerge);
        }

        // Install the complete candidate first. If unwinding occurs before
        // the child is popped, retrying the merge remains idempotent.
        core.layers[parent_index] = merged_parent;

        #[cfg(test)]
        self.panic_if_commit_requested(CommitPanicPoint::AfterParentInstallBeforeChildPop);

        core.layers.pop();
        Ok(())
    }

    pub fn rollback(&self) -> Result<usize, GraphError> {
        self.rollback_impl(None)
    }

    /// Deterministic failure hook for acceptance tests.
    /// Fails after `successful_restores` entries have been restored.
    #[cfg(feature = "test-hooks")]
    pub fn rollback_with_failure_after(
        &self,
        successful_restores: usize,
    ) -> Result<usize, GraphError> {
        self.rollback_impl(Some(successful_restores))
    }

    fn rollback_impl(&self, _fail_after: Option<usize>) -> Result<usize, GraphError> {
        let mut core = self.core.borrow_mut();

        if core.layers.is_empty() {
            return Err(GraphError::NoActiveTransaction);
        }

        // Keep the layer in the journal until every snapshot is restored.
        // While pending, graph-value operations are blocked. Metadata queries depth() and object_count() remain available; rollback() alone advances recovery.
        core.layers
            .last_mut()
            .expect("layer existence checked")
            .rollback_pending = true;

        #[cfg(test)]
        self.panic_if_requested(RollbackPanicPoint::AfterPendingSet);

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

                    #[cfg(test)]
                    self.panic_if_requested(RollbackPanicPoint::AfterObjectRemoval);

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

            #[cfg(feature = "test-hooks")]
            if _fail_after == Some(restored) {
                return Err(GraphError::InjectedFailure);
            }

            // Do not remove the snapshot until restoration has succeeded.
            Self::restore_one(&mut core, &target, before)?;

            #[cfg(test)]
            self.panic_if_requested(RollbackPanicPoint::AfterSnapshotRestore);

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

#[cfg(test)]
mod panic_safety_tests {
    use super::*;
    use std::panic::{catch_unwind, AssertUnwindSafe};

    fn binding(name: &str) -> MutationTarget {
        MutationTarget::Binding {
            storage_id: 1,
            name: name.to_owned(),
        }
    }

    fn establish_binding(graph: &GraphAuthority, name: &str, value: i64) {
        graph.begin().unwrap();
        graph
            .bind(binding(name), GraphValue::Integer(value))
            .unwrap();
        graph.commit().unwrap();
    }

    #[test]
    fn panic_after_pending_set_leaves_graph_retryable() {
        let graph = GraphAuthority::new();
        establish_binding(&graph, "value", 10);

        graph.begin().unwrap();
        graph
            .bind(binding("value"), GraphValue::Integer(20))
            .unwrap();

        graph
            .panic_point
            .set(Some(RollbackPanicPoint::AfterPendingSet));

        let panic = catch_unwind(AssertUnwindSafe(|| graph.rollback()));
        assert!(panic.is_err());
        assert_eq!(graph.depth(), 1);

        assert_eq!(graph.rollback(), Ok(1));
        assert_eq!(
            graph.read_binding(&binding("value")).unwrap(),
            Some(GraphValue::Integer(10))
        );
        assert_eq!(graph.depth(), 0);
    }

    #[test]
    fn panic_after_snapshot_restore_can_retry_idempotently() {
        let graph = GraphAuthority::new();
        establish_binding(&graph, "value", 10);

        graph.begin().unwrap();
        graph
            .bind(binding("value"), GraphValue::Integer(20))
            .unwrap();

        graph
            .panic_point
            .set(Some(RollbackPanicPoint::AfterSnapshotRestore));

        let panic = catch_unwind(AssertUnwindSafe(|| graph.rollback()));
        assert!(panic.is_err());
        assert_eq!(graph.depth(), 1);

        // The pending layer must prevent observation of an intermediate state.
        assert_eq!(
            graph.read_binding(&binding("value")),
            Err(GraphError::RollbackPending)
        );

        // The same before-image is applied again, then its journal entry is consumed.
        assert_eq!(graph.rollback(), Ok(1));
        assert_eq!(
            graph.read_binding(&binding("value")).unwrap(),
            Some(GraphValue::Integer(10))
        );
        assert_eq!(graph.depth(), 0);
    }

    #[test]
    fn panic_after_object_removal_can_retry_allocation_cleanup() {
        let graph = GraphAuthority::new();

        graph.begin().unwrap();
        let object = graph.create_record().unwrap();
        assert_eq!(graph.object_count(), 1);

        graph
            .panic_point
            .set(Some(RollbackPanicPoint::AfterObjectRemoval));

        let panic = catch_unwind(AssertUnwindSafe(|| graph.rollback()));
        assert!(panic.is_err());

        // The object was removed, but the allocation journal entry remains.
        assert_eq!(graph.depth(), 1);
        assert_eq!(graph.object_count(), 0);

        // Retrying the idempotent removal must consume the allocation entry.
        assert_eq!(graph.rollback(), Ok(0));
        assert_eq!(graph.depth(), 0);
        assert_eq!(graph.object_count(), 0);
        assert!(!graph.contains_object(object).unwrap());
    }
}

#[cfg(test)]
mod commit_panic_safety_tests {
    use super::*;
    use std::panic::{catch_unwind, AssertUnwindSafe};

    fn binding(name: &str) -> MutationTarget {
        MutationTarget::Binding {
            storage_id: 1,
            name: name.to_owned(),
        }
    }

    #[test]
    fn panic_during_snapshot_merge_preserves_child_and_parent() {
        let graph = GraphAuthority::new();
        let record = graph.create_record().unwrap();

        // Establish the original state.
        graph.begin().unwrap();
        graph
            .set_field(record, "score", GraphValue::Integer(1))
            .unwrap();
        graph.commit().unwrap();

        // Parent owns the earliest before-image.
        graph.begin().unwrap();
        graph
            .set_field(record, "score", GraphValue::Integer(2))
            .unwrap();

        // Child changes the same field and introduces another field.
        graph.begin().unwrap();
        graph
            .set_field(record, "score", GraphValue::Integer(3))
            .unwrap();
        graph
            .set_field(record, "extra", GraphValue::Integer(4))
            .unwrap();

        graph
            .commit_panic_point
            .set(Some(CommitPanicPoint::AfterSnapshotMerge));

        let panic = catch_unwind(AssertUnwindSafe(|| graph.commit()));
        assert!(panic.is_err());
        assert_eq!(graph.depth(), 2);

        // Staged merge must not have changed the live parent.
        assert_eq!(graph.core.borrow().layers[0].before.len(), 1);

        // Retry must finish the merge.
        assert_eq!(graph.commit(), Ok(()));
        assert_eq!(graph.depth(), 1);

        // Parent rollback must restore its own earliest state.
        assert_eq!(graph.rollback(), Ok(2));
        assert_eq!(
            graph.read_field(record, "score").unwrap(),
            Some(GraphValue::Integer(1))
        );
        assert_eq!(graph.read_field(record, "extra").unwrap(), None);
        assert_eq!(graph.depth(), 0);
    }

    #[test]
    fn panic_during_allocation_merge_preserves_allocation_ownership() {
        let graph = GraphAuthority::new();

        graph.begin().unwrap();
        let parent_object = graph.create_record().unwrap();

        graph.begin().unwrap();
        let child_a = graph.create_record().unwrap();
        let child_b = graph.create_record().unwrap();

        graph
            .commit_panic_point
            .set(Some(CommitPanicPoint::AfterAllocationMerge));

        let panic = catch_unwind(AssertUnwindSafe(|| graph.commit()));
        assert!(panic.is_err());
        assert_eq!(graph.depth(), 2);

        // Candidate allocation changes must not leak into the live parent.
        assert_eq!(graph.core.borrow().layers[0].allocations.len(), 1);
        assert_eq!(graph.core.borrow().layers[1].allocations.len(), 2);

        assert_eq!(graph.commit(), Ok(()));
        assert_eq!(graph.depth(), 1);

        {
            let core = graph.core.borrow();
            let allocations = &core.layers[0].allocations;
            assert_eq!(allocations.len(), 3);
            assert!(allocations.contains(&parent_object));
            assert!(allocations.contains(&child_a));
            assert!(allocations.contains(&child_b));
        }

        // The parent now owns all three allocations.
        assert_eq!(graph.rollback(), Ok(0));
        assert_eq!(graph.object_count(), 0);
        assert_eq!(graph.depth(), 0);
    }

    #[test]
    fn retry_after_parent_install_does_not_duplicate_child_allocations() {
        let graph = GraphAuthority::new();

        graph.begin().unwrap();
        graph.begin().unwrap();

        let child_object = graph.create_record().unwrap();
        graph
            .bind(binding("child"), GraphValue::Object(child_object))
            .unwrap();

        graph
            .commit_panic_point
            .set(Some(CommitPanicPoint::AfterParentInstallBeforeChildPop));

        let panic = catch_unwind(AssertUnwindSafe(|| graph.commit()));
        assert!(panic.is_err());

        // Parent is installed, but child remains until commit is retried.
        assert_eq!(graph.depth(), 2);
        assert_eq!(graph.core.borrow().layers[0].allocations.len(), 1);

        assert_eq!(graph.commit(), Ok(()));
        assert_eq!(graph.depth(), 1);

        {
            let core = graph.core.borrow();
            assert_eq!(core.layers[0].allocations.len(), 1);
            assert_eq!(core.layers[0].before.len(), 1);
        }

        // Rollback must restore the binding and remove the allocation once.
        assert_eq!(graph.rollback(), Ok(1));
        assert_eq!(graph.object_count(), 0);
        assert_eq!(graph.read_binding(&binding("child")).unwrap(), None);
        assert_eq!(graph.depth(), 0);
    }
}

#[cfg(test)]
mod allocation_merge_invariant_tests {
    use super::*;

    #[test]
    fn sorted_merge_appends_newer_child_ids() {
        let mut parent = vec![1, 2, 3];
        merge_sorted_unique_allocations(&mut parent, &[4, 5, 6]);
        assert_eq!(parent, vec![1, 2, 3, 4, 5, 6]);
    }

    #[test]
    fn sorted_merge_retry_is_idempotent() {
        let mut parent = vec![1, 2, 3, 4, 5];
        let child = [4, 5];

        merge_sorted_unique_allocations(&mut parent, &child);
        merge_sorted_unique_allocations(&mut parent, &child);

        assert_eq!(parent, vec![1, 2, 3, 4, 5]);
    }

    #[test]
    fn sorted_merge_handles_partial_overlap() {
        let mut parent = vec![1, 3, 5, 7];
        let child = [2, 3, 4, 6, 7, 8];

        merge_sorted_unique_allocations(&mut parent, &child);

        assert_eq!(parent, vec![1, 2, 3, 4, 5, 6, 7, 8]);
    }

    #[test]
    fn sorted_merge_handles_empty_inputs() {
        let mut parent = vec![1, 2, 3];
        merge_sorted_unique_allocations(&mut parent, &[]);
        assert_eq!(parent, vec![1, 2, 3]);

        let mut empty = Vec::<u64>::new();
        merge_sorted_unique_allocations(&mut empty, &[4, 5]);
        assert_eq!(empty, vec![4, 5]);
    }

    #[test]
    fn nested_allocation_journals_remain_sorted() {
        let graph = GraphAuthority::new();

        graph.begin().unwrap();
        let first = graph.create_record().unwrap();

        graph.begin().unwrap();
        let second = graph.create_record().unwrap();

        graph.begin().unwrap();
        let third = graph.create_record().unwrap();

        graph.commit().unwrap();
        graph.commit().unwrap();

        let fourth = graph.create_record().unwrap();

        let core = graph.core.borrow();
        assert_eq!(
            core.layers[0].allocations,
            vec![first, second, third, fourth]
        );
    }
}

#[cfg(test)]
mod interrupted_commit_state_tests {
    use super::*;
    use std::panic::{catch_unwind, AssertUnwindSafe};

    fn interrupted_graph() -> (GraphAuthority, ObjectId) {
        let graph = GraphAuthority::new();
        let record = graph.create_record().unwrap();

        graph.begin().unwrap();
        graph
            .set_field(record, "score", GraphValue::Integer(1))
            .unwrap();
        graph.commit().unwrap();

        graph.begin().unwrap();
        graph
            .set_field(record, "score", GraphValue::Integer(2))
            .unwrap();

        graph.begin().unwrap();
        graph
            .set_field(record, "score", GraphValue::Integer(3))
            .unwrap();
        graph
            .set_field(record, "extra", GraphValue::Integer(4))
            .unwrap();

        graph
            .commit_panic_point
            .set(Some(CommitPanicPoint::AfterParentInstallBeforeChildPop));

        let panic = catch_unwind(AssertUnwindSafe(|| graph.commit()));
        assert!(panic.is_err());
        assert_eq!(graph.depth(), 2);

        (graph, record)
    }

    #[test]
    fn interrupted_commit_allows_read_and_child_mutation_before_retry() {
        let (graph, record) = interrupted_graph();

        assert_eq!(
            graph.read_field(record, "score").unwrap(),
            Some(GraphValue::Integer(3))
        );
        assert_eq!(
            graph.read_field(record, "extra").unwrap(),
            Some(GraphValue::Integer(4))
        );

        graph
            .set_field(record, "score", GraphValue::Integer(5))
            .unwrap();

        assert_eq!(graph.commit(), Ok(()));
        assert_eq!(graph.depth(), 1);
        assert_eq!(graph.rollback(), Ok(2));

        assert_eq!(
            graph.read_field(record, "score").unwrap(),
            Some(GraphValue::Integer(1))
        );
        assert_eq!(graph.read_field(record, "extra").unwrap(), None);
        assert_eq!(graph.depth(), 0);
    }

    #[test]
    fn interrupted_commit_allows_child_rollback_then_parent_rollback() {
        let (graph, record) = interrupted_graph();

        assert_eq!(graph.rollback(), Ok(2));
        assert_eq!(graph.depth(), 1);
        assert_eq!(
            graph.read_field(record, "score").unwrap(),
            Some(GraphValue::Integer(2))
        );
        assert_eq!(graph.read_field(record, "extra").unwrap(), None);

        assert_eq!(graph.rollback(), Ok(2));
        assert_eq!(
            graph.read_field(record, "score").unwrap(),
            Some(GraphValue::Integer(1))
        );
        assert_eq!(graph.read_field(record, "extra").unwrap(), None);
        assert_eq!(graph.depth(), 0);
    }

    #[test]
    fn interrupted_commit_allows_nested_begin_and_commit() {
        let (graph, record) = interrupted_graph();

        graph.begin().unwrap();
        assert_eq!(graph.depth(), 3);

        graph
            .set_field(record, "score", GraphValue::Integer(5))
            .unwrap();
        let nested_object = graph.create_record().unwrap();
        assert!(graph.contains_object(nested_object).unwrap());

        assert_eq!(graph.commit(), Ok(()));
        assert_eq!(graph.depth(), 2);

        assert_eq!(graph.commit(), Ok(()));
        assert_eq!(graph.depth(), 1);

        assert_eq!(graph.rollback(), Ok(2));
        assert_eq!(
            graph.read_field(record, "score").unwrap(),
            Some(GraphValue::Integer(1))
        );
        assert!(!graph.contains_object(nested_object).unwrap());
        assert_eq!(graph.object_count(), 1);
        assert_eq!(graph.depth(), 0);
    }

    #[test]
    fn interrupted_commit_rejects_gc_until_transactions_finish() {
        let (graph, record) = interrupted_graph();
        let count_before = graph.object_count();

        assert_eq!(graph.collect_garbage(), Err(GraphError::TransactionActive));
        assert_eq!(graph.object_count(), count_before);
        assert!(graph.contains_object(record).unwrap());

        assert_eq!(graph.commit(), Ok(()));
        assert_eq!(graph.depth(), 1);
        assert_eq!(graph.rollback(), Ok(2));

        assert_eq!(graph.depth(), 0);
        assert_eq!(graph.object_count(), count_before);
        assert!(graph.contains_object(record).unwrap());
    }
}

#[cfg(test)]
mod interrupted_commit_interleaving_tests {
    use super::*;
    use std::panic::{catch_unwind, AssertUnwindSafe};

    fn interrupted_graph() -> (GraphAuthority, ObjectId) {
        let graph = GraphAuthority::new();
        let record = graph.create_record().unwrap();

        graph.begin().unwrap();
        graph
            .set_field(record, "score", GraphValue::Integer(1))
            .unwrap();
        graph.commit().unwrap();

        graph.begin().unwrap();
        graph
            .set_field(record, "score", GraphValue::Integer(2))
            .unwrap();

        graph.begin().unwrap();
        graph
            .set_field(record, "score", GraphValue::Integer(3))
            .unwrap();
        graph
            .set_field(record, "extra", GraphValue::Integer(4))
            .unwrap();

        graph
            .commit_panic_point
            .set(Some(CommitPanicPoint::AfterParentInstallBeforeChildPop));

        let panic = catch_unwind(AssertUnwindSafe(|| graph.commit()));
        assert!(panic.is_err());
        assert_eq!(graph.depth(), 2);

        (graph, record)
    }

    #[test]
    fn new_transaction_rollback_then_interrupted_commit_retry() {
        let (graph, record) = interrupted_graph();

        graph.begin().unwrap();
        graph
            .set_field(record, "score", GraphValue::Integer(5))
            .unwrap();

        assert_eq!(graph.rollback(), Ok(1));
        assert_eq!(graph.depth(), 2);
        assert_eq!(
            graph.read_field(record, "score").unwrap(),
            Some(GraphValue::Integer(3))
        );

        assert_eq!(graph.commit(), Ok(()));
        assert_eq!(graph.depth(), 1);

        assert_eq!(graph.rollback(), Ok(2));
        assert_eq!(
            graph.read_field(record, "score").unwrap(),
            Some(GraphValue::Integer(1))
        );
        assert_eq!(graph.read_field(record, "extra").unwrap(), None);
        assert_eq!(graph.depth(), 0);
    }

    #[test]
    fn new_transaction_rollback_then_child_and_parent_rollback() {
        let (graph, record) = interrupted_graph();

        graph.begin().unwrap();
        graph
            .set_field(record, "score", GraphValue::Integer(5))
            .unwrap();

        assert_eq!(graph.rollback(), Ok(1));
        assert_eq!(graph.rollback(), Ok(2));

        assert_eq!(
            graph.read_field(record, "score").unwrap(),
            Some(GraphValue::Integer(2))
        );
        assert_eq!(graph.read_field(record, "extra").unwrap(), None);

        assert_eq!(graph.rollback(), Ok(2));
        assert_eq!(
            graph.read_field(record, "score").unwrap(),
            Some(GraphValue::Integer(1))
        );
        assert_eq!(graph.depth(), 0);
    }

    #[test]
    fn child_rollback_then_new_transaction_commit_then_parent_rollback() {
        let (graph, record) = interrupted_graph();

        assert_eq!(graph.rollback(), Ok(2));
        assert_eq!(graph.depth(), 1);
        assert_eq!(
            graph.read_field(record, "score").unwrap(),
            Some(GraphValue::Integer(2))
        );

        graph.begin().unwrap();
        graph
            .set_field(record, "score", GraphValue::Integer(6))
            .unwrap();
        graph
            .set_field(record, "extra", GraphValue::Integer(7))
            .unwrap();

        assert_eq!(graph.commit(), Ok(()));
        assert_eq!(graph.depth(), 1);

        assert_eq!(graph.rollback(), Ok(2));
        assert_eq!(
            graph.read_field(record, "score").unwrap(),
            Some(GraphValue::Integer(1))
        );
        assert_eq!(graph.read_field(record, "extra").unwrap(), None);
        assert_eq!(graph.depth(), 0);
    }

    #[test]
    fn new_transaction_allocation_rollback_preserves_interrupted_child() {
        let (graph, record) = interrupted_graph();

        assert_eq!(graph.object_count(), 1);

        graph.begin().unwrap();
        let temporary = graph.create_record().unwrap();

        assert_eq!(graph.object_count(), 2);
        assert!(graph.contains_object(temporary).unwrap());

        graph.rollback().unwrap();

        assert_eq!(graph.depth(), 2);
        assert_eq!(graph.object_count(), 1);
        assert!(!graph.contains_object(temporary).unwrap());
        assert!(graph.contains_object(record).unwrap());

        // The interrupted child must still be recoverable.
        assert_eq!(graph.commit(), Ok(()));
        assert_eq!(graph.depth(), 1);

        assert_eq!(graph.rollback(), Ok(2));
        assert_eq!(graph.object_count(), 1);
        assert!(graph.contains_object(record).unwrap());
        assert_eq!(graph.depth(), 0);
    }
}

#[cfg(test)]
mod state_machine_oracle_tests {
    use super::*;

    // Independent model: full state snapshots, not GraphLayer.before.
    #[derive(Clone, Debug, PartialEq, Eq)]
    struct OracleState {
        objects: BTreeMap<ObjectId, GraphObject>,
        roots: BTreeMap<MutationTarget, GraphValue>,
    }

    #[derive(Clone)]
    struct OracleLayer {
        snapshot: OracleState,
        touched: BTreeSet<MutationTarget>,
    }

    struct SnapshotOracle {
        state: OracleState,
        layers: Vec<OracleLayer>,
    }

    impl SnapshotOracle {
        fn new(record: ObjectId, array: ObjectId) -> Self {
            let mut objects = BTreeMap::new();
            objects.insert(record, GraphObject::Record(BTreeMap::new()));
            objects.insert(array, GraphObject::Array(vec![GraphValue::Integer(0)]));

            Self {
                state: OracleState {
                    objects,
                    roots: BTreeMap::new(),
                },
                layers: Vec::new(),
            }
        }

        fn begin(&mut self) {
            self.layers.push(OracleLayer {
                snapshot: self.state.clone(),
                touched: BTreeSet::new(),
            });
        }

        fn touch(&mut self, target: MutationTarget) -> Result<(), GraphError> {
            let layer = self
                .layers
                .last_mut()
                .ok_or(GraphError::NoActiveTransaction)?;
            layer.touched.insert(target);
            Ok(())
        }

        fn bind(&mut self, target: MutationTarget, value: GraphValue) -> Result<(), GraphError> {
            if !matches!(target, MutationTarget::Binding { .. }) {
                return Err(GraphError::InvalidTarget);
            }

            if let GraphValue::Object(id) = value {
                if !self.state.objects.contains_key(&id) {
                    return Err(GraphError::MissingObject(id));
                }
            }

            self.touch(target.clone())?;
            self.state.roots.insert(target, value);
            Ok(())
        }

        fn unbind(&mut self, target: &MutationTarget) -> Result<(), GraphError> {
            if !matches!(target, MutationTarget::Binding { .. }) {
                return Err(GraphError::InvalidTarget);
            }

            if !self.state.roots.contains_key(target) {
                return Err(GraphError::MissingBinding);
            }

            self.touch(target.clone())?;
            self.state.roots.remove(target);
            Ok(())
        }

        fn set_field(
            &mut self,
            object_id: ObjectId,
            field: &str,
            value: GraphValue,
        ) -> Result<(), GraphError> {
            if let GraphValue::Object(id) = value {
                if !self.state.objects.contains_key(&id) {
                    return Err(GraphError::MissingObject(id));
                }
            }

            let object = self
                .state
                .objects
                .get(&object_id)
                .ok_or(GraphError::MissingObject(object_id))?;

            let fields = match object {
                GraphObject::Record(fields) => fields,
                GraphObject::Array(_) => {
                    return Err(GraphError::WrongObjectKind(object_id));
                }
            };

            let _ = fields;
            let target = MutationTarget::ObjectField {
                object_id,
                field: field.to_owned(),
            };

            self.touch(target)?;
            match self.state.objects.get_mut(&object_id) {
                Some(GraphObject::Record(fields)) => {
                    fields.insert(field.to_owned(), value);
                    Ok(())
                }
                _ => unreachable!(),
            }
        }

        fn set_array_element(
            &mut self,
            object_id: ObjectId,
            index: usize,
            value: GraphValue,
        ) -> Result<(), GraphError> {
            if let GraphValue::Object(id) = value {
                if !self.state.objects.contains_key(&id) {
                    return Err(GraphError::MissingObject(id));
                }
            }

            let array = self
                .state
                .objects
                .get(&object_id)
                .ok_or(GraphError::MissingObject(object_id))?;

            let values = match array {
                GraphObject::Array(values) => values,
                GraphObject::Record(_) => {
                    return Err(GraphError::WrongObjectKind(object_id));
                }
            };

            if index >= values.len() {
                return Err(GraphError::ArrayIndexOutOfBounds { object_id, index });
            }

            self.touch(MutationTarget::ArrayElement { object_id, index })?;

            match self.state.objects.get_mut(&object_id) {
                Some(GraphObject::Array(values)) => {
                    values[index] = value;
                    Ok(())
                }
                _ => unreachable!(),
            }
        }

        fn commit(&mut self) -> Result<(), GraphError> {
            let child = self.layers.pop().ok_or(GraphError::NoActiveTransaction)?;

            if let Some(parent) = self.layers.last_mut() {
                parent.touched.extend(child.touched);
            }

            Ok(())
        }

        fn rollback(&mut self) -> Result<usize, GraphError> {
            let layer = self.layers.pop().ok_or(GraphError::NoActiveTransaction)?;

            let restored = layer.touched.len();
            self.state = layer.snapshot;
            Ok(restored)
        }

        fn assert_matches(&self, graph: &GraphAuthority) {
            let core = graph.core.borrow();

            assert_eq!(
                core.objects, self.state.objects,
                "object graph differs from snapshot oracle"
            );
            assert_eq!(
                core.roots, self.state.roots,
                "roots differ from snapshot oracle"
            );
            assert_eq!(
                core.layers.len(),
                self.layers.len(),
                "transaction depth differs from snapshot oracle"
            );
        }
    }

    fn binding() -> MutationTarget {
        MutationTarget::Binding {
            storage_id: 1,
            name: "root".to_owned(),
        }
    }

    #[derive(Clone, Copy, Debug)]
    enum Step {
        Begin,
        BindZero,
        BindOne,
        Unbind,
        SetFieldZero,
        SetFieldOne,
        SetArrayZero,
        Commit,
        Rollback,
    }

    const STEPS: [Step; 9] = [
        Step::Begin,
        Step::BindZero,
        Step::BindOne,
        Step::Unbind,
        Step::SetFieldZero,
        Step::SetFieldOne,
        Step::SetArrayZero,
        Step::Commit,
        Step::Rollback,
    ];

    fn execute(
        graph: &GraphAuthority,
        oracle: &mut SnapshotOracle,
        step: Step,
        record: ObjectId,
        array: ObjectId,
    ) {
        let (actual, expected): (Result<usize, GraphError>, Result<usize, GraphError>) = match step
        {
            Step::Begin => {
                let actual = graph.begin().map(|_| 0);
                oracle.begin();
                (actual, Ok(0))
            }
            Step::BindZero => (
                graph.bind(binding(), GraphValue::Integer(0)).map(|_| 0),
                oracle.bind(binding(), GraphValue::Integer(0)).map(|_| 0),
            ),
            Step::BindOne => (
                graph.bind(binding(), GraphValue::Integer(1)).map(|_| 0),
                oracle.bind(binding(), GraphValue::Integer(1)).map(|_| 0),
            ),
            Step::Unbind => (
                graph.unbind(&binding()).map(|_| 0),
                oracle.unbind(&binding()).map(|_| 0),
            ),
            Step::SetFieldZero => (
                graph
                    .set_field(record, "value", GraphValue::Integer(0))
                    .map(|_| 0),
                oracle
                    .set_field(record, "value", GraphValue::Integer(0))
                    .map(|_| 0),
            ),
            Step::SetFieldOne => (
                graph
                    .set_field(record, "value", GraphValue::Integer(1))
                    .map(|_| 0),
                oracle
                    .set_field(record, "value", GraphValue::Integer(1))
                    .map(|_| 0),
            ),
            Step::SetArrayZero => (
                graph
                    .set_array_element(array, 0, GraphValue::Integer(0))
                    .map(|_| 0),
                oracle
                    .set_array_element(array, 0, GraphValue::Integer(0))
                    .map(|_| 0),
            ),
            Step::Commit => (graph.commit().map(|_| 0), oracle.commit().map(|_| 0)),
            Step::Rollback => (graph.rollback(), oracle.rollback()),
        };

        assert_eq!(
            actual, expected,
            "operation result mismatch at step {step:?}"
        );

        oracle.assert_matches(graph);
    }

    fn fresh_pair() -> (GraphAuthority, SnapshotOracle, ObjectId, ObjectId) {
        let graph = GraphAuthority::new();
        let record = graph.create_record().unwrap();
        let array = graph.create_array(vec![GraphValue::Integer(0)]).unwrap();

        let oracle = SnapshotOracle::new(record, array);
        oracle.assert_matches(&graph);

        (graph, oracle, record, array)
    }

    #[test]
    fn bounded_sequences_match_independent_snapshot_oracle() {
        const RADIX: usize = STEPS.len();
        const LENGTH: usize = 4;

        let sequence_count = RADIX.pow(LENGTH as u32);

        for encoded in 0..sequence_count {
            let (graph, mut oracle, record, array) = fresh_pair();
            let mut value = encoded;
            let mut sequence = Vec::with_capacity(LENGTH);

            for _ in 0..LENGTH {
                sequence.push(STEPS[value % RADIX]);
                value /= RADIX;
            }

            for (position, step) in sequence.iter().copied().enumerate() {
                let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                    execute(&graph, &mut oracle, step, record, array);
                }));

                assert!(
                    result.is_ok(),
                    "counterexample: encoded={encoded}, position={position}, sequence={sequence:?}"
                );
            }
        }

        assert_eq!(sequence_count, 6561);
    }

    #[test]
    fn interrupted_commit_interleaving_matches_snapshot_oracle() {
        use std::panic::{catch_unwind, AssertUnwindSafe};

        let graph = GraphAuthority::new();
        let record = graph.create_record().unwrap();

        graph.begin().unwrap();
        graph
            .set_field(record, "score", GraphValue::Integer(1))
            .unwrap();
        graph.commit().unwrap();

        let mut oracle = SnapshotOracle::new(record, 0);
        oracle.state.objects.remove(&0);
        oracle.state.objects.insert(
            record,
            GraphObject::Record(
                [("score".to_owned(), GraphValue::Integer(1))]
                    .into_iter()
                    .collect(),
            ),
        );

        graph.begin().unwrap();
        oracle.begin();
        graph
            .set_field(record, "score", GraphValue::Integer(2))
            .unwrap();
        oracle
            .set_field(record, "score", GraphValue::Integer(2))
            .unwrap();

        graph.begin().unwrap();
        oracle.begin();
        graph
            .set_field(record, "score", GraphValue::Integer(3))
            .unwrap();
        oracle
            .set_field(record, "score", GraphValue::Integer(3))
            .unwrap();
        graph
            .set_field(record, "extra", GraphValue::Integer(4))
            .unwrap();
        oracle
            .set_field(record, "extra", GraphValue::Integer(4))
            .unwrap();

        graph
            .commit_panic_point
            .set(Some(CommitPanicPoint::AfterParentInstallBeforeChildPop));

        let panic = catch_unwind(AssertUnwindSafe(|| graph.commit()));
        assert!(panic.is_err());
        assert_eq!(graph.depth(), 2);

        // Abstractly the child is still active. Its snapshot is unchanged.
        // The parent has already absorbed the child's touched-target set.
        let child_touched = oracle.layers.last().unwrap().touched.clone();
        let parent_index = oracle.layers.len() - 2;
        oracle.layers[parent_index].touched.extend(child_touched);

        oracle.assert_matches(&graph);

        // New transaction after interrupted commit.
        graph.begin().unwrap();
        oracle.begin();

        graph
            .set_field(record, "score", GraphValue::Integer(5))
            .unwrap();
        oracle
            .set_field(record, "score", GraphValue::Integer(5))
            .unwrap();

        assert_eq!(graph.rollback(), oracle.rollback());
        oracle.assert_matches(&graph);

        // Retry the interrupted child commit.
        assert_eq!(graph.commit(), oracle.commit());
        oracle.assert_matches(&graph);

        assert_eq!(graph.rollback(), oracle.rollback());
        oracle.assert_matches(&graph);

        assert_eq!(graph.depth(), 0);
        assert_eq!(
            graph.read_field(record, "score").unwrap(),
            Some(GraphValue::Integer(1))
        );
        assert_eq!(graph.read_field(record, "extra").unwrap(), None);
    }
}

#[cfg(test)]
mod allocation_gc_oracle_tests {
    use super::*;

    #[derive(Clone, Debug, PartialEq, Eq)]
    struct OracleState {
        objects: BTreeMap<ObjectId, GraphObject>,
        roots: BTreeMap<MutationTarget, GraphValue>,
    }

    #[derive(Clone)]
    struct OracleLayer {
        snapshot: OracleState,
        touched: BTreeSet<MutationTarget>,
        allocations: Vec<ObjectId>,
    }

    // The oracle deliberately has no allocator. It records IDs issued by
    // GraphAuthority and independently checks that no ID is ever reused.
    struct Oracle {
        state: OracleState,
        allocated_ids: BTreeSet<ObjectId>,
        layers: Vec<OracleLayer>,
    }

    impl Oracle {
        fn new() -> Self {
            Self {
                state: OracleState {
                    objects: BTreeMap::new(),
                    roots: BTreeMap::new(),
                },
                allocated_ids: BTreeSet::new(),
                layers: Vec::new(),
            }
        }

        fn begin(&mut self) {
            self.layers.push(OracleLayer {
                snapshot: self.state.clone(),
                touched: BTreeSet::new(),
                allocations: Vec::new(),
            });
        }

        fn missing_object_id(&self) -> ObjectId {
            let mut candidate = 0;
            while self.state.objects.contains_key(&candidate)
                || self.allocated_ids.contains(&candidate)
            {
                candidate = candidate
                    .checked_add(1)
                    .expect("test oracle exhausted ObjectId space");
            }
            candidate
        }

        fn first_record_id(&self) -> Option<ObjectId> {
            self.state
                .objects
                .iter()
                .find_map(|(id, object)| matches!(object, GraphObject::Record(_)).then_some(*id))
        }

        fn first_array_id(&self) -> Option<ObjectId> {
            self.state
                .objects
                .iter()
                .find_map(|(id, object)| matches!(object, GraphObject::Array(_)).then_some(*id))
        }

        fn validate_values(&self, values: &[GraphValue]) -> Result<(), GraphError> {
            for value in values {
                if let GraphValue::Object(id) = value {
                    if !self.state.objects.contains_key(id) {
                        return Err(GraphError::MissingObject(*id));
                    }
                }
            }
            Ok(())
        }

        fn record_allocation(&mut self, id: ObjectId) {
            assert!(
                self.allocated_ids.insert(id),
                "GraphAuthority reused an ObjectId: {id}"
            );
            assert!(
                !self.state.objects.contains_key(&id),
                "GraphAuthority allocated an ID already present in oracle heap: {id}"
            );

            if let Some(layer) = self.layers.last_mut() {
                layer.allocations.push(id);
            }
        }

        fn create_record(&mut self, id: ObjectId) {
            self.record_allocation(id);
            self.state
                .objects
                .insert(id, GraphObject::Record(BTreeMap::new()));
        }

        fn create_array(
            &mut self,
            id: ObjectId,
            values: Vec<GraphValue>,
        ) -> Result<(), GraphError> {
            self.validate_values(&values)?;
            self.record_allocation(id);
            self.state.objects.insert(id, GraphObject::Array(values));
            Ok(())
        }

        fn touch(&mut self, target: MutationTarget) -> Result<(), GraphError> {
            self.layers
                .last_mut()
                .ok_or(GraphError::NoActiveTransaction)?
                .touched
                .insert(target);
            Ok(())
        }

        fn validate_value(&self, value: &GraphValue) -> Result<(), GraphError> {
            if let GraphValue::Object(id) = value {
                if !self.state.objects.contains_key(id) {
                    return Err(GraphError::MissingObject(*id));
                }
            }
            Ok(())
        }

        fn bind(&mut self, target: MutationTarget, value: GraphValue) -> Result<(), GraphError> {
            if !matches!(target, MutationTarget::Binding { .. }) {
                return Err(GraphError::InvalidTarget);
            }
            self.validate_value(&value)?;
            self.touch(target.clone())?;
            self.state.roots.insert(target, value);
            Ok(())
        }

        fn unbind(&mut self, target: &MutationTarget) -> Result<(), GraphError> {
            if !matches!(target, MutationTarget::Binding { .. }) {
                return Err(GraphError::InvalidTarget);
            }
            if !self.state.roots.contains_key(target) {
                return Err(GraphError::MissingBinding);
            }
            self.touch(target.clone())?;
            self.state.roots.remove(target);
            Ok(())
        }

        fn set_array_element(
            &mut self,
            object_id: ObjectId,
            index: usize,
            value: GraphValue,
        ) -> Result<(), GraphError> {
            self.validate_value(&value)?;

            let values = match self.state.objects.get(&object_id) {
                None => return Err(GraphError::MissingObject(object_id)),
                Some(GraphObject::Record(_)) => {
                    return Err(GraphError::WrongObjectKind(object_id));
                }
                Some(GraphObject::Array(values)) => values,
            };

            if index >= values.len() {
                return Err(GraphError::ArrayIndexOutOfBounds { object_id, index });
            }

            self.touch(MutationTarget::ArrayElement { object_id, index })?;

            match self.state.objects.get_mut(&object_id) {
                Some(GraphObject::Array(values)) => {
                    values[index] = value;
                    Ok(())
                }
                _ => unreachable!("validated array disappeared"),
            }
        }

        fn set_field(
            &mut self,
            object_id: ObjectId,
            field: &str,
            value: GraphValue,
        ) -> Result<(), GraphError> {
            self.validate_value(&value)?;

            match self.state.objects.get(&object_id) {
                None => return Err(GraphError::MissingObject(object_id)),
                Some(GraphObject::Array(_)) => {
                    return Err(GraphError::WrongObjectKind(object_id));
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
                _ => unreachable!("validated record disappeared"),
            }
        }

        fn commit(&mut self) -> Result<(), GraphError> {
            let child = self.layers.pop().ok_or(GraphError::NoActiveTransaction)?;

            if let Some(parent) = self.layers.last_mut() {
                parent.touched.extend(child.touched);
                for id in child.allocations {
                    if !parent.allocations.contains(&id) {
                        parent.allocations.push(id);
                    }
                }
                parent.allocations.sort_unstable();
            }
            Ok(())
        }

        fn rollback(&mut self) -> Result<usize, GraphError> {
            let layer = self.layers.pop().ok_or(GraphError::NoActiveTransaction)?;
            let restored = layer.touched.len();
            self.state = layer.snapshot;

            // allocated_ids is deliberately not restored. IDs are never reused.
            Ok(restored)
        }

        fn collect_garbage(&mut self) -> Result<usize, GraphError> {
            if !self.layers.is_empty() {
                return Err(GraphError::TransactionActive);
            }

            let mut reachable = BTreeSet::new();
            let mut pending = Vec::new();

            for value in self.state.roots.values() {
                if let GraphValue::Object(id) = value {
                    pending.push(*id);
                }
            }

            while let Some(id) = pending.pop() {
                if !reachable.insert(id) {
                    continue;
                }

                let object = self
                    .state
                    .objects
                    .get(&id)
                    .ok_or(GraphError::MissingObject(id))?;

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

            let before = self.state.objects.len();
            self.state.objects.retain(|id, _| reachable.contains(id));
            Ok(before - self.state.objects.len())
        }

        fn interrupt_commit_after_parent_install(&mut self) {
            assert!(self.layers.len() >= 2);

            let child_index = self.layers.len() - 1;
            let parent_index = child_index - 1;

            let child_touched = self.layers[child_index].touched.clone();
            let child_allocations = self.layers[child_index].allocations.clone();

            self.layers[parent_index].touched.extend(child_touched);

            for id in child_allocations {
                if !self.layers[parent_index].allocations.contains(&id) {
                    self.layers[parent_index].allocations.push(id);
                }
            }

            self.layers[parent_index].allocations.sort_unstable();
        }

        fn assert_matches(&self, graph: &GraphAuthority) {
            let core = graph.core.borrow();

            assert_eq!(core.objects, self.state.objects, "heap mismatch");
            assert_eq!(core.roots, self.state.roots, "root mismatch");
            assert_eq!(core.layers.len(), self.layers.len(), "depth mismatch");

            for id in self.state.objects.keys() {
                assert!(
                    self.allocated_ids.contains(id),
                    "live object missing from allocation history: {id}"
                );
            }

            for (actual, expected) in core.layers.iter().zip(&self.layers) {
                assert_eq!(
                    actual.before.keys().cloned().collect::<BTreeSet<_>>(),
                    expected.touched,
                    "journal target mismatch"
                );
                assert_eq!(
                    actual.allocations, expected.allocations,
                    "allocation journal mismatch"
                );
            }
        }
    }

    fn root() -> MutationTarget {
        MutationTarget::Binding {
            storage_id: 1,
            name: "root".to_owned(),
        }
    }

    fn pair() -> (GraphAuthority, Oracle) {
        (GraphAuthority::new(), Oracle::new())
    }

    fn model_create_record(
        graph: &GraphAuthority,
        oracle: &mut Oracle,
    ) -> Result<ObjectId, GraphError> {
        let actual = graph.create_record();
        match actual {
            Ok(id) => {
                oracle.create_record(id);
                Ok(id)
            }
            Err(error) => Err(error),
        }
    }

    fn model_create_array(
        graph: &GraphAuthority,
        oracle: &mut Oracle,
        values: Vec<GraphValue>,
    ) -> Result<ObjectId, GraphError> {
        // Oracle validates independently before observing Graph's allocation.
        let expected_validation = oracle.validate_values(&values);
        let actual = graph.create_array(values.clone());

        match expected_validation {
            Err(expected_error) => {
                assert_eq!(actual, Err(expected_error.clone()));
                Err(expected_error)
            }
            Ok(()) => match actual {
                Ok(id) => {
                    oracle.create_array(id, values)?;
                    Ok(id)
                }
                Err(error) => Err(error),
            },
        }
    }

    fn model_begin(graph: &GraphAuthority, oracle: &mut Oracle) -> Result<(), GraphError> {
        let actual = graph.begin();
        if actual.is_ok() {
            oracle.begin();
        }
        actual
    }

    fn model_commit(graph: &GraphAuthority, oracle: &mut Oracle) -> Result<(), GraphError> {
        let actual = graph.commit();
        let expected = oracle.commit();
        assert_eq!(actual, expected);
        actual
    }

    fn model_rollback(graph: &GraphAuthority, oracle: &mut Oracle) -> Result<usize, GraphError> {
        let actual = graph.rollback();
        let expected = oracle.rollback();
        assert_eq!(actual, expected);
        actual
    }

    #[test]
    fn rollback_removes_allocations_without_reusing_object_ids() {
        let (graph, mut oracle) = pair();

        graph.begin().unwrap();
        oracle.begin();

        let record = model_create_record(&graph, &mut oracle).unwrap();
        let array =
            model_create_array(&graph, &mut oracle, vec![GraphValue::Object(record)]).unwrap();

        graph.bind(root(), GraphValue::Object(array)).unwrap();
        oracle.bind(root(), GraphValue::Object(array)).unwrap();
        oracle.assert_matches(&graph);

        assert_eq!(model_rollback(&graph, &mut oracle), Ok(1));
        oracle.assert_matches(&graph);

        assert_eq!(graph.contains_object(record), Ok(false));
        assert_eq!(graph.contains_object(array), Ok(false));

        let next = model_create_record(&graph, &mut oracle).unwrap();
        assert_ne!(next, record);
        assert_ne!(next, array);
        oracle.assert_matches(&graph);
    }

    #[test]
    fn nested_commit_transfers_allocations_to_parent_rollback() {
        let (graph, mut oracle) = pair();

        graph.begin().unwrap();
        oracle.begin();

        let parent_id = model_create_record(&graph, &mut oracle).unwrap();

        graph.begin().unwrap();
        oracle.begin();

        let child_id =
            model_create_array(&graph, &mut oracle, vec![GraphValue::Object(parent_id)]).unwrap();

        graph.bind(root(), GraphValue::Object(child_id)).unwrap();
        oracle.bind(root(), GraphValue::Object(child_id)).unwrap();

        assert_eq!(model_commit(&graph, &mut oracle), Ok(()));
        oracle.assert_matches(&graph);

        model_rollback(&graph, &mut oracle).unwrap();
        oracle.assert_matches(&graph);

        assert_eq!(graph.object_count(), 0);
        assert_eq!(graph.contains_object(parent_id), Ok(false));
        assert_eq!(graph.contains_object(child_id), Ok(false));

        let next = model_create_record(&graph, &mut oracle).unwrap();
        assert_ne!(next, parent_id);
        assert_ne!(next, child_id);
        oracle.assert_matches(&graph);
    }

    #[test]
    fn invalid_reference_does_not_allocate_an_object_id() {
        let (graph, mut oracle) = pair();
        let missing = oracle.missing_object_id();
        let values = vec![GraphValue::Object(missing)];

        assert_eq!(
            model_create_array(&graph, &mut oracle, values),
            Err(GraphError::MissingObject(missing))
        );

        let created = model_create_record(&graph, &mut oracle).unwrap();
        assert!(!oracle.allocated_ids.contains(&missing));
        oracle.assert_matches(&graph);

        assert_eq!(graph.contains_object(created), Ok(true));
    }

    #[test]
    fn gc_reclaims_unreachable_cycles_and_preserves_reachable_graph() {
        let (graph, mut oracle) = pair();

        let a = model_create_record(&graph, &mut oracle).unwrap();
        let b = model_create_record(&graph, &mut oracle).unwrap();
        let keep = model_create_record(&graph, &mut oracle).unwrap();
        let root_array =
            model_create_array(&graph, &mut oracle, vec![GraphValue::Object(keep)]).unwrap();

        graph.begin().unwrap();
        oracle.begin();

        graph.set_field(a, "next", GraphValue::Object(b)).unwrap();
        oracle.set_field(a, "next", GraphValue::Object(b)).unwrap();

        graph.set_field(b, "next", GraphValue::Object(a)).unwrap();
        oracle.set_field(b, "next", GraphValue::Object(a)).unwrap();

        graph
            .set_field(keep, "value", GraphValue::Integer(7))
            .unwrap();
        oracle
            .set_field(keep, "value", GraphValue::Integer(7))
            .unwrap();

        graph.bind(root(), GraphValue::Object(root_array)).unwrap();
        oracle.bind(root(), GraphValue::Object(root_array)).unwrap();

        assert_eq!(model_commit(&graph, &mut oracle), Ok(()));
        oracle.assert_matches(&graph);

        assert_eq!(graph.collect_garbage(), oracle.collect_garbage());
        oracle.assert_matches(&graph);

        assert_eq!(graph.contains_object(a), Ok(false));
        assert_eq!(graph.contains_object(b), Ok(false));
        assert_eq!(graph.contains_object(keep), Ok(true));
        assert_eq!(graph.contains_object(root_array), Ok(true));
        assert_eq!(
            graph.read_field(keep, "value"),
            Ok(Some(GraphValue::Integer(7)))
        );
    }

    #[test]
    fn gc_is_rejected_during_transaction_without_mutating_heap() {
        let (graph, mut oracle) = pair();
        let record = model_create_record(&graph, &mut oracle).unwrap();

        graph.begin().unwrap();
        oracle.begin();

        assert_eq!(graph.collect_garbage(), Err(GraphError::TransactionActive));
        assert_eq!(oracle.collect_garbage(), Err(GraphError::TransactionActive));
        oracle.assert_matches(&graph);

        model_rollback(&graph, &mut oracle).unwrap();
        oracle.assert_matches(&graph);

        assert_eq!(graph.collect_garbage(), oracle.collect_garbage());
        oracle.assert_matches(&graph);
        assert_eq!(graph.contains_object(record), Ok(false));
    }

    #[derive(Clone, Copy, Debug)]
    enum GraphStep {
        Begin,
        CreateRecord,
        CreateArrayInteger,
        CreateArrayWithRecord,
        BindRecord,
        BindArray,
        UnbindRoot,
        SetFieldInteger,
        SetFieldArray,
        SetArrayInteger,
        SetArrayRecord,
        Commit,
        Rollback,
        CollectGarbage,
        SetMissingField,
    }

    const GRAPH_STEPS: [GraphStep; 15] = [
        GraphStep::Begin,
        GraphStep::CreateRecord,
        GraphStep::CreateArrayInteger,
        GraphStep::CreateArrayWithRecord,
        GraphStep::BindRecord,
        GraphStep::BindArray,
        GraphStep::UnbindRoot,
        GraphStep::SetFieldInteger,
        GraphStep::SetFieldArray,
        GraphStep::SetArrayInteger,
        GraphStep::SetArrayRecord,
        GraphStep::Commit,
        GraphStep::Rollback,
        GraphStep::CollectGarbage,
        GraphStep::SetMissingField,
    ];

    fn execute_graph_step(graph: &GraphAuthority, oracle: &mut Oracle, step: GraphStep) {
        let target = root();
        let record = oracle.first_record_id();
        let array = oracle.first_array_id();
        let missing = oracle.missing_object_id();

        match step {
            GraphStep::Begin => {
                let actual = model_begin(graph, oracle);
                assert!(actual.is_ok() || actual == Err(GraphError::RollbackPending));
            }
            GraphStep::CreateRecord => {
                model_create_record(graph, oracle).unwrap();
            }
            GraphStep::CreateArrayInteger => {
                model_create_array(graph, oracle, vec![GraphValue::Integer(7)]).unwrap();
            }
            GraphStep::CreateArrayWithRecord => {
                let id = record.unwrap_or(missing);
                let result = model_create_array(graph, oracle, vec![GraphValue::Object(id)]);
                if record.is_none() {
                    assert_eq!(result, Err(GraphError::MissingObject(id)));
                } else {
                    result.unwrap();
                }
            }
            GraphStep::BindRecord => {
                let id = record.unwrap_or(missing);
                let actual = graph.bind(target.clone(), GraphValue::Object(id));
                let expected = oracle.bind(target, GraphValue::Object(id));
                assert_eq!(actual, expected);
            }
            GraphStep::BindArray => {
                let id = array.unwrap_or(missing);
                let actual = graph.bind(target.clone(), GraphValue::Object(id));
                let expected = oracle.bind(target, GraphValue::Object(id));
                assert_eq!(actual, expected);
            }
            GraphStep::UnbindRoot => {
                let actual = graph.unbind(&target);
                let expected = oracle.unbind(&target);
                assert_eq!(actual, expected);
            }
            GraphStep::SetFieldInteger => {
                let id = record.unwrap_or(missing);
                let actual = graph.set_field(id, "value", GraphValue::Integer(9));
                let expected = oracle.set_field(id, "value", GraphValue::Integer(9));
                assert_eq!(actual, expected);
            }
            GraphStep::SetFieldArray => {
                let id = record.unwrap_or(missing);
                let value = GraphValue::Object(array.unwrap_or(missing));
                let actual = graph.set_field(id, "array", value.clone());
                let expected = oracle.set_field(id, "array", value);
                assert_eq!(actual, expected);
            }
            GraphStep::SetArrayInteger => {
                let id = array.unwrap_or(missing);
                let actual = graph.set_array_element(id, 0, GraphValue::Integer(9));
                let expected = oracle.set_array_element(id, 0, GraphValue::Integer(9));
                assert_eq!(actual, expected);
            }
            GraphStep::SetArrayRecord => {
                let id = array.unwrap_or(missing);
                let value = GraphValue::Object(record.unwrap_or(missing));
                let actual = graph.set_array_element(id, 0, value.clone());
                let expected = oracle.set_array_element(id, 0, value);
                assert_eq!(actual, expected);
            }
            GraphStep::Commit => {
                let actual = graph.commit();
                let expected = oracle.commit();
                assert_eq!(actual, expected);
            }
            GraphStep::Rollback => {
                let actual = graph.rollback();
                let expected = oracle.rollback();
                assert_eq!(actual, expected);
            }
            GraphStep::CollectGarbage => {
                let actual = graph.collect_garbage();
                let expected = oracle.collect_garbage();
                assert_eq!(actual, expected);
            }
            GraphStep::SetMissingField => {
                let actual = graph.set_field(missing, "missing", GraphValue::Integer(1));
                let expected = oracle.set_field(missing, "missing", GraphValue::Integer(1));
                assert_eq!(actual, expected);
            }
        }

        oracle.assert_matches(graph);
    }

    fn fresh_graph_pair() -> (GraphAuthority, Oracle) {
        let (graph, mut oracle) = pair();

        model_create_record(&graph, &mut oracle).unwrap();
        model_create_array(&graph, &mut oracle, vec![GraphValue::Integer(0)]).unwrap();

        oracle.assert_matches(&graph);
        (graph, oracle)
    }

    #[test]
    fn bounded_graph_sequences_match_snapshot_oracle() {
        const RADIX: usize = GRAPH_STEPS.len();
        const LENGTH: usize = 4;
        let sequence_count = RADIX.pow(LENGTH as u32);

        for encoded in 0..sequence_count {
            let (graph, mut oracle) = fresh_graph_pair();
            let mut value = encoded;
            let mut sequence = Vec::with_capacity(LENGTH);

            for _ in 0..LENGTH {
                sequence.push(GRAPH_STEPS[value % RADIX]);
                value /= RADIX;
            }

            for (position, step) in sequence.iter().copied().enumerate() {
                let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                    execute_graph_step(&graph, &mut oracle, step);
                }));

                assert!(
                    result.is_ok(),
                    "counterexample: encoded={encoded}, position={position}, sequence={sequence:?}"
                );
            }
        }

        assert_eq!(sequence_count, 50_625);
    }

    fn dynamic_next_random(state: &mut u64) -> u64 {
        let mut value = *state;
        value ^= value >> 12;
        value ^= value << 25;
        value ^= value >> 27;
        *state = value;
        value.wrapping_mul(0x2545_F491_4F6C_DD1D)
    }

    fn dynamic_choose<T: Clone>(items: &[T], state: &mut u64) -> Option<T> {
        if items.is_empty() {
            return None;
        }
        let index = (dynamic_next_random(state) as usize) % items.len();
        Some(items[index].clone())
    }

    fn execute_dynamic_graph_step(
        graph: &GraphAuthority,
        oracle: &mut Oracle,
        rng: &mut u64,
        kind: u64,
    ) {
        let object_ids: Vec<ObjectId> = oracle.state.objects.keys().copied().collect();
        let record_ids: Vec<ObjectId> = oracle
            .state
            .objects
            .iter()
            .filter_map(|(id, object)| matches!(object, GraphObject::Record(_)).then_some(*id))
            .collect();
        let array_ids: Vec<ObjectId> = oracle
            .state
            .objects
            .iter()
            .filter_map(|(id, object)| matches!(object, GraphObject::Array(_)).then_some(*id))
            .collect();
        let root_targets: Vec<MutationTarget> = oracle.state.roots.keys().cloned().collect();

        let selected_object = dynamic_choose(&object_ids, rng);
        let selected_record = dynamic_choose(&record_ids, rng);
        let selected_array = dynamic_choose(&array_ids, rng);
        let missing = oracle.missing_object_id();

        let selected_value = match selected_object {
            Some(id) if dynamic_next_random(rng) % 2 == 0 => GraphValue::Object(id),
            _ => GraphValue::Integer((dynamic_next_random(rng) % 101) as i64 - 50),
        };

        let root_target = MutationTarget::Binding {
            storage_id: 1,
            name: format!("dynamic-root-{}", dynamic_next_random(rng) % 4),
        };

        match kind % 14 {
            0 => {
                let actual = model_begin(graph, oracle);
                assert!(actual.is_ok() || actual == Err(GraphError::RollbackPending));
            }
            1 => {
                let actual = graph.commit();
                let expected = oracle.commit();
                assert_eq!(actual, expected);
            }
            2 => {
                let actual = graph.rollback();
                let expected = oracle.rollback();
                assert_eq!(actual, expected);
            }
            3 => {
                model_create_record(graph, oracle).unwrap();
            }
            4 => {
                model_create_array(
                    graph,
                    oracle,
                    vec![GraphValue::Integer((dynamic_next_random(rng) % 101) as i64)],
                )
                .unwrap();
            }
            5 => {
                let id = selected_object.unwrap_or(missing);
                let result = model_create_array(graph, oracle, vec![GraphValue::Object(id)]);
                if selected_object.is_none() {
                    assert_eq!(result, Err(GraphError::MissingObject(id)));
                } else {
                    result.unwrap();
                }
            }
            6 => {
                let actual = graph.bind(root_target.clone(), selected_value.clone());
                let expected = oracle.bind(root_target, selected_value);
                assert_eq!(actual, expected);
            }
            7 => {
                let target = dynamic_choose(&root_targets, rng).unwrap_or(root_target);
                let actual = graph.unbind(&target);
                let expected = oracle.unbind(&target);
                assert_eq!(actual, expected);
            }
            8 => {
                let id = selected_record.unwrap_or(missing);
                let field = format!("field-{}", dynamic_next_random(rng) % 3);
                let actual = graph.set_field(id, &field, selected_value.clone());
                let expected = oracle.set_field(id, &field, selected_value);
                assert_eq!(actual, expected);
            }
            9 => {
                let id = selected_array.unwrap_or(missing);
                let actual = graph.set_array_element(id, 0, selected_value.clone());
                let expected = oracle.set_array_element(id, 0, selected_value);
                assert_eq!(actual, expected);
            }
            10 => {
                let id = selected_array.unwrap_or(missing);
                let actual = graph.set_field(id, "wrong-kind", GraphValue::Integer(1));
                let expected = oracle.set_field(id, "wrong-kind", GraphValue::Integer(1));
                assert_eq!(actual, expected);
            }
            11 => {
                let id = selected_record.unwrap_or(missing);
                let actual = graph.set_array_element(id, 0, GraphValue::Integer(1));
                let expected = oracle.set_array_element(id, 0, GraphValue::Integer(1));
                assert_eq!(actual, expected);
            }
            12 => {
                let actual = graph.bind(root_target.clone(), GraphValue::Object(missing));
                let expected = oracle.bind(root_target, GraphValue::Object(missing));
                assert_eq!(actual, expected);
            }
            _ => {
                let actual = graph.collect_garbage();
                let expected = oracle.collect_garbage();
                assert_eq!(actual, expected);
            }
        }

        oracle.assert_matches(graph);
    }

    #[test]
    fn dynamic_object_identity_traces_match_snapshot_oracle() {
        const SEED_COUNT: u64 = 64;
        const STEPS_PER_SEED: usize = 128;
        let mut executed_steps = 0usize;

        for seed in 1..=SEED_COUNT {
            let (graph, mut oracle) = pair();
            let mut rng = seed ^ 0xA076_1D64_78BD_642F;
            let mut trace = Vec::with_capacity(STEPS_PER_SEED);

            for position in 0..STEPS_PER_SEED {
                let kind = dynamic_next_random(&mut rng) % 14;
                trace.push(kind);

                let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                    execute_dynamic_graph_step(&graph, &mut oracle, &mut rng, kind);
                }));

                assert!(
                    result.is_ok(),
                    "dynamic graph counterexample: seed={seed}, position={position}, \
                     operation={kind}, trace={trace:?}"
                );
                executed_steps += 1;
            }
        }

        assert_eq!(executed_steps, (SEED_COUNT as usize) * STEPS_PER_SEED);
    }

    #[test]
    fn gc_does_not_reuse_reclaimed_object_ids() {
        let (graph, mut oracle) = pair();

        let reclaimed = model_create_record(&graph, &mut oracle).unwrap();
        assert_eq!(graph.collect_garbage(), oracle.collect_garbage());
        oracle.assert_matches(&graph);
        assert_eq!(graph.contains_object(reclaimed), Ok(false));

        let next = model_create_record(&graph, &mut oracle).unwrap();
        assert_ne!(next, reclaimed);
        assert!(oracle.allocated_ids.contains(&reclaimed));
        assert!(oracle.allocated_ids.contains(&next));
        oracle.assert_matches(&graph);
    }

    #[test]
    fn allocation_interleaving_after_interrupted_commit_matches_oracle() {
        use std::panic::{catch_unwind, AssertUnwindSafe};

        let (graph, mut oracle) = pair();

        graph.begin().unwrap();
        oracle.begin();

        let parent_object = model_create_record(&graph, &mut oracle).unwrap();

        graph.begin().unwrap();
        oracle.begin();

        let child_object = model_create_record(&graph, &mut oracle).unwrap();

        graph
            .bind(root(), GraphValue::Object(child_object))
            .unwrap();
        oracle
            .bind(root(), GraphValue::Object(child_object))
            .unwrap();

        graph
            .commit_panic_point
            .set(Some(CommitPanicPoint::AfterParentInstallBeforeChildPop));

        let panic = catch_unwind(AssertUnwindSafe(|| graph.commit()));
        assert!(panic.is_err());
        assert_eq!(graph.depth(), 2);

        oracle.interrupt_commit_after_parent_install();
        oracle.assert_matches(&graph);

        graph.begin().unwrap();
        oracle.begin();

        let later_object = model_create_record(&graph, &mut oracle).unwrap();
        let later_root = MutationTarget::Binding {
            storage_id: 1,
            name: "later".to_owned(),
        };

        graph
            .bind(later_root.clone(), GraphValue::Object(later_object))
            .unwrap();
        oracle
            .bind(later_root.clone(), GraphValue::Object(later_object))
            .unwrap();

        assert_eq!(model_commit(&graph, &mut oracle), Ok(()));
        oracle.assert_matches(&graph);

        assert_eq!(model_commit(&graph, &mut oracle), Ok(()));
        oracle.assert_matches(&graph);

        model_rollback(&graph, &mut oracle).unwrap();
        oracle.assert_matches(&graph);

        assert_eq!(graph.depth(), 0);
        assert_eq!(graph.object_count(), 0);
        assert_eq!(graph.read_binding(&root()).unwrap(), None);
        assert_eq!(graph.read_binding(&later_root).unwrap(), None);

        let next = model_create_record(&graph, &mut oracle).unwrap();
        assert_ne!(next, parent_object);
        assert_ne!(next, child_object);
        assert_ne!(next, later_object);
        oracle.assert_matches(&graph);
    }
}

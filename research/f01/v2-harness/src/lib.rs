//! F-01 v2 acceptance harness.
//!
//! `RecoveryAuthority` is the integer transaction model.
//! `graph::GraphAuthority` is the separate object-graph model.
//! `unified::UnifiedAuthority` is one authority over both domains.
//! The integer and graph models are left in place and are not wrapped.

pub mod graph;
pub mod unified;

use std::cell::RefCell;
use std::collections::BTreeMap;
use std::rc::Rc;

#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum MutationTarget {
    Binding { storage_id: u64, name: String },
    ArrayElement { object_id: u64, index: usize },
    ObjectField { object_id: u64, field: String },
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum RecoveryError {
    NoActiveTransaction,
    RollbackPending,
    RollbackInProgress,
    InjectedFailure,
}

#[derive(Debug, Default)]
struct Layer {
    id: u64,
    // None means the target did not exist before its first mutation.
    before: BTreeMap<MutationTarget, Option<i64>>,
    rollback_pending: bool,
    rollback_running: bool,
}

#[derive(Debug, Default)]
struct Core {
    next_layer_id: u64,
    state: BTreeMap<MutationTarget, i64>,
    layers: Vec<Layer>,
}

#[derive(Clone, Debug, Default)]
pub struct RecoveryAuthority {
    core: Rc<RefCell<Core>>,
}

/// A transaction handle is intentionally not the owner of recovery state.
/// Dropping it does not destroy the authority's journal.
#[derive(Debug)]
pub struct TransactionHandle {
    id: u64,
}

impl TransactionHandle {
    pub fn id(&self) -> u64 {
        self.id
    }
}

struct RollbackRunGuard {
    core: Rc<RefCell<Core>>,
}

impl Drop for RollbackRunGuard {
    fn drop(&mut self) {
        // The active RefCell borrow must have ended before this guard drops.
        // try_borrow_mut avoids a second panic during unwinding.
        if let Ok(mut core) = self.core.try_borrow_mut() {
            if let Some(layer) = core.layers.last_mut() {
                layer.rollback_running = false;
            }
        }
    }
}

impl RecoveryAuthority {
    pub fn new() -> Self {
        Self::default()
    }

    fn ensure_available(core: &Core) -> Result<(), RecoveryError> {
        if core.layers.iter().any(|layer| layer.rollback_pending) {
            return Err(RecoveryError::RollbackPending);
        }
        Ok(())
    }

    pub fn begin(&self) -> Result<TransactionHandle, RecoveryError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;

        core.next_layer_id = core
            .next_layer_id
            .checked_add(1)
            .ok_or(RecoveryError::NoActiveTransaction)?;

        let id = core.next_layer_id;
        core.layers.push(Layer {
            id,
            before: BTreeMap::new(),
            rollback_pending: false,
            rollback_running: false,
        });
        Ok(TransactionHandle { id })
    }

    pub fn depth(&self) -> usize {
        self.core.borrow().layers.len()
    }

    pub fn current_transaction_id(&self) -> Option<u64> {
        self.core.borrow().layers.last().map(|layer| layer.id)
    }

    pub fn read(&self, target: &MutationTarget) -> Result<Option<i64>, RecoveryError> {
        let core = self.core.borrow();
        Self::ensure_available(&core)?;
        Ok(core.state.get(target).copied())
    }

    /// All writes pass through the authority.
    /// The first write to a target in the current layer records its prior value.
    pub fn write(&self, target: MutationTarget, value: i64) -> Result<(), RecoveryError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;

        let previous = core.state.get(&target).copied();
        let layer = core
            .layers
            .last_mut()
            .ok_or(RecoveryError::NoActiveTransaction)?;

        layer.before.entry(target.clone()).or_insert(previous);
        core.state.insert(target, value);
        Ok(())
    }

    /// Child commit merges only missing snapshots into its parent.
    /// Therefore the parent's earliest before-image remains authoritative.
    pub fn commit(&self) -> Result<(), RecoveryError> {
        let mut core = self.core.borrow_mut();
        Self::ensure_available(&core)?;

        let child = core
            .layers
            .pop()
            .ok_or(RecoveryError::NoActiveTransaction)?;

        if let Some(parent) = core.layers.last_mut() {
            for (target, before) in child.before {
                parent.before.entry(target).or_insert(before);
            }
        }

        Ok(())
    }

    /// Restore every remaining snapshot in the current layer.
    pub fn rollback(&self) -> Result<usize, RecoveryError> {
        self.rollback_with(|_, _| Ok(()))
    }

    /// A failed entry remains journaled. Successfully restored entries are
    /// removed, so retry does not replay completed work.
    pub fn rollback_with<F>(&self, mut before_restore: F) -> Result<usize, RecoveryError>
    where
        F: FnMut(usize, &MutationTarget) -> Result<(), RecoveryError>,
    {
        {
            let mut core = self.core.borrow_mut();
            let layer = core
                .layers
                .last_mut()
                .ok_or(RecoveryError::NoActiveTransaction)?;

            if layer.rollback_running {
                return Err(RecoveryError::RollbackInProgress);
            }

            layer.rollback_pending = true;
            layer.rollback_running = true;
        }

        let _run_guard = RollbackRunGuard {
            core: Rc::clone(&self.core),
        };

        let mut restored = 0usize;
        let mut index = 0usize;

        loop {
            let next = {
                let core = self.core.borrow();
                let layer = core
                    .layers
                    .last()
                    .ok_or(RecoveryError::NoActiveTransaction)?;

                layer
                    .before
                    .iter()
                    .next()
                    .map(|(target, before)| (target.clone(), *before))
            };

            let Some((target, before)) = next else {
                self.core.borrow_mut().layers.pop();
                return Ok(restored);
            };

            before_restore(index, &target)?;

            {
                let mut core = self.core.borrow_mut();

                match before {
                    Some(value) => {
                        core.state.insert(target.clone(), value);
                    }
                    None => {
                        core.state.remove(&target);
                    }
                }

                let layer = core
                    .layers
                    .last_mut()
                    .ok_or(RecoveryError::NoActiveTransaction)?;

                layer.before.remove(&target);
            }

            restored += 1;
            index += 1;
        }
    }

    /// Recover only the selected targets from the current layer.
    /// Their snapshots are consumed; a later write records a new snapshot.
    pub fn recover_selected(&self, targets: &[MutationTarget]) -> Result<usize, RecoveryError> {
        {
            let core = self.core.borrow();
            Self::ensure_available(&core)?;
            if core.layers.is_empty() {
                return Err(RecoveryError::NoActiveTransaction);
            }
        }

        let mut restored = 0usize;

        for target in targets {
            let before = {
                let core = self.core.borrow();
                let layer = core
                    .layers
                    .last()
                    .ok_or(RecoveryError::NoActiveTransaction)?;

                layer.before.get(target).copied()
            };

            let Some(before) = before else {
                continue;
            };

            {
                let mut core = self.core.borrow_mut();

                match before {
                    Some(value) => {
                        core.state.insert(target.clone(), value);
                    }
                    None => {
                        core.state.remove(target);
                    }
                }

                if let Some(layer) = core.layers.last_mut() {
                    layer.before.remove(target);
                }
            }

            restored += 1;
        }

        Ok(restored)
    }

    pub fn journal_len(&self) -> usize {
        self.core
            .borrow()
            .layers
            .last()
            .map(|layer| layer.before.len())
            .unwrap_or(0)
    }
}

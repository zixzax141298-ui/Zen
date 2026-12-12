use std::cell::{Cell, RefCell};
use std::collections::{HashMap, HashSet};
use std::rc::{Rc, Weak};
use std::sync::atomic::{AtomicU64, Ordering};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum JournalMode {
    Weak,
    StrongPerEntry,
    TransactionRegistry,
}

static NEXT_STORAGE_ID: AtomicU64 = AtomicU64::new(1);
static NEXT_JOURNAL_ID: AtomicU64 = AtomicU64::new(1);

#[derive(Debug)]
struct StorageControl {
    id: u64,
    owner: Cell<Option<u64>>,
    rollback_pending: Cell<bool>,
}

impl Default for StorageControl {
    fn default() -> Self {
        let id = NEXT_STORAGE_ID
            .try_update(Ordering::Relaxed, Ordering::Relaxed, |current| {
                current.checked_add(1)
            })
            .expect("Storage identity space exhausted");

        Self {
            id,
            owner: Cell::new(None),
            rollback_pending: Cell::new(false),
        }
    }
}

/// Read-only view of storage state. Its backing collections are not public.
/// ```compile_fail
/// use f01_rust_prototype::Storage;
/// let mut storage = Storage::default();
/// storage.values.insert("x".into(), 1);
/// storage.constants.insert("x".into());
/// ```
#[derive(Debug, Default)]
pub struct Storage {
    values: HashMap<String, i64>,
    constants: HashSet<String>,
    control: Rc<StorageControl>,
}

impl Storage {
    /// Returns the current value without exposing the mutable backing map.
    pub fn get(&self, name: &str) -> Option<i64> {
        self.values.get(name).copied()
    }

    pub fn contains(&self, name: &str) -> bool {
        self.values.contains_key(name)
    }

    pub fn is_const(&self, name: &str) -> bool {
        self.constants.contains(name)
    }

    pub fn len(&self) -> usize {
        self.values.len()
    }

    pub fn is_empty(&self) -> bool {
        self.values.is_empty()
    }

    pub fn identity(&self) -> u64 {
        self.control.id
    }
}

/// A non-owning observation handle. It exposes liveness only, never Storage.
#[derive(Clone)]
pub struct StorageWeak(Weak<RefCell<Storage>>);

impl StorageWeak {
    pub fn is_alive(&self) -> bool {
        self.0.strong_count() != 0
    }
}

/// Environment deliberately keeps its storage handle private. All mutations
/// must pass through journal-aware methods on this type.
///
/// Direct storage access is intentionally unavailable:
/// ```compile_fail
/// use f01_rust_prototype::Environment;
/// let env = Environment::new();
/// let _ = &env.storage;
/// ```
/// Journal snapshots cannot be injected by callers:
/// ```compile_fail
/// use f01_rust_prototype::{Environment, JournalMode, MutationJournal};
/// let env = Environment::new();
/// let mut journal = MutationJournal::new(JournalMode::StrongPerEntry);
/// journal.begin().unwrap();
/// journal.record(&env.storage, "x").unwrap();
/// ```
pub struct Environment {
    storage: Rc<RefCell<Storage>>,
}

impl Environment {
    pub fn new() -> Self {
        Self {
            storage: Rc::new(RefCell::new(Storage::default())),
        }
    }

    /// Creates another Environment view over the same backing storage.
    pub fn alias(&self) -> Self {
        Self {
            storage: Rc::clone(&self.storage),
        }
    }

    /// Returns a liveness-only weak handle for lifecycle measurements.
    pub fn weak_storage(&self) -> StorageWeak {
        StorageWeak(Rc::downgrade(&self.storage))
    }

    /// Runs a read-only inspection while retaining the RefCell borrow for the
    /// duration of the callback. This also permits deterministic borrow-conflict
    /// tests without exposing the backing handle.
    pub fn inspect<R>(&self, inspect: impl FnOnce(&Storage) -> R) -> Result<R, &'static str> {
        let storage = self
            .storage
            .try_borrow()
            .map_err(|_| "Storage is currently borrowed")?;
        if storage.control.rollback_pending.get() {
            return Err("Storage is currently rolling back");
        }
        Ok(inspect(&storage))
    }

    pub fn storage_id(&self) -> Result<u64, &'static str> {
        self.inspect(Storage::identity)
    }

    pub fn contains(&self, name: &str) -> Result<bool, &'static str> {
        self.inspect(|storage| storage.contains(name))
    }

    pub fn is_const(&self, name: &str) -> Result<bool, &'static str> {
        self.inspect(|storage| storage.is_const(name))
    }

    pub fn len(&self) -> Result<usize, &'static str> {
        self.inspect(Storage::len)
    }

    pub fn set(
        &self,
        journal: &mut MutationJournal,
        name: &str,
        value: i64,
    ) -> Result<(), &'static str> {
        let mut storage = self
            .storage
            .try_borrow_mut()
            .map_err(|_| "Storage is currently borrowed")?;

        if storage.control.rollback_pending.get() {
            return Err("Storage is currently rolling back");
        }

        journal.record_snapshot(&self.storage, &storage, name)?;

        storage.values.insert(name.to_string(), value);
        Ok(())
    }

    /// Defines or redefines a mutable binding and clears constant membership.
    /// This is distinct from `assign`, which rejects writes to constants.
    pub fn define_var(
        &self,
        journal: &mut MutationJournal,
        name: &str,
        value: i64,
    ) -> Result<(), &'static str> {
        let mut storage = self
            .storage
            .try_borrow_mut()
            .map_err(|_| "Storage is currently borrowed")?;
        if storage.control.rollback_pending.get() {
            return Err("Storage is currently rolling back");
        }
        journal.record_snapshot(&self.storage, &storage, name)?;
        storage.values.insert(name.to_string(), value);
        storage.constants.remove(name);
        Ok(())
    }

    pub fn define_const(
        &self,
        journal: &mut MutationJournal,
        name: &str,
        value: i64,
    ) -> Result<(), &'static str> {
        let mut storage = self
            .storage
            .try_borrow_mut()
            .map_err(|_| "Storage is currently borrowed")?;

        if storage.control.rollback_pending.get() {
            return Err("Storage is currently rolling back");
        }

        journal.record_snapshot(&self.storage, &storage, name)?;

        storage.values.insert(name.to_string(), value);
        storage.constants.insert(name.to_string());
        Ok(())
    }

    pub fn assign(
        &self,
        journal: &mut MutationJournal,
        name: &str,
        value: i64,
    ) -> Result<(), &'static str> {
        let mut storage = self
            .storage
            .try_borrow_mut()
            .map_err(|_| "Storage is currently borrowed")?;

        if storage.control.rollback_pending.get() {
            return Err("Storage is currently rolling back");
        }

        if !storage.values.contains_key(name) {
            return Err("Undefined variable");
        }

        if storage.constants.contains(name) {
            return Err("Cannot assign to a constant");
        }

        journal.record_snapshot(&self.storage, &storage, name)?;

        storage.values.insert(name.to_string(), value);
        Ok(())
    }

    pub fn get(&self, name: &str) -> Result<i64, &'static str> {
        let storage = self
            .storage
            .try_borrow()
            .map_err(|_| "Storage is currently borrowed")?;

        if storage.control.rollback_pending.get() {
            return Err("Storage is currently rolling back");
        }

        storage
            .values
            .get(name)
            .copied()
            .ok_or("Undefined variable")
    }
}

#[derive(Clone)]
enum Owner {
    Weak(Weak<RefCell<Storage>>),
    Strong(Rc<RefCell<Storage>>),
    Registry,
}

#[derive(Clone)]
struct Entry {
    storage_id: u64,
    name: String,
    existed: bool,
    old_value: Option<i64>,
    was_const: bool,
    owner: Owner,
    control: Rc<StorageControl>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum LayerState {
    Active,
    RollbackPending,
}

struct Layer {
    entries: Vec<Entry>,
    seen: HashSet<(u64, String)>,
    registry: HashMap<u64, Rc<RefCell<Storage>>>,
    state: LayerState,
    rollback_cursor: Option<usize>,
    restored_total: usize,
    skipped_total: usize,
}

impl Layer {
    fn new() -> Self {
        Self {
            entries: Vec::new(),
            seen: HashSet::new(),
            registry: HashMap::new(),
            state: LayerState::Active,
            rollback_cursor: None,
            restored_total: 0,
            skipped_total: 0,
        }
    }
}

pub struct MutationJournal {
    id: u64,
    mode: JournalMode,
    layers: Vec<Layer>,
}

impl MutationJournal {
    pub fn new(mode: JournalMode) -> Self {
        let id = NEXT_JOURNAL_ID
            .try_update(Ordering::Relaxed, Ordering::Relaxed, |current| {
                current.checked_add(1)
            })
            .expect("Journal identity space exhausted");

        Self {
            id,
            mode,
            layers: Vec::new(),
        }
    }

    pub fn begin(&mut self) -> Result<(), &'static str> {
        if self
            .layers
            .iter()
            .any(|layer| layer.state == LayerState::RollbackPending)
        {
            return Err("Cannot begin while rollback recovery is pending");
        }

        self.layers.push(Layer::new());
        Ok(())
    }

    pub fn depth(&self) -> usize {
        self.layers.len()
    }

    pub fn entry_count(&self) -> usize {
        self.layers.iter().map(|layer| layer.entries.len()).sum()
    }

    fn record_snapshot(
        &mut self,
        storage: &Rc<RefCell<Storage>>,
        state: &Storage,
        name: &str,
    ) -> Result<(), &'static str> {
        if state.control.rollback_pending.get() {
            return Err("Storage is currently rolling back");
        }

        let storage_id = state.control.id;
        let Some(layer) = self.layers.last_mut() else {
            if state.control.owner.get().is_some() {
                return Err("Storage is owned by another active journal");
            }
            return Ok(());
        };

        if layer.state == LayerState::RollbackPending {
            return Err("Cannot record while rollback recovery is pending");
        }

        if let Some(owner_id) = state.control.owner.get() {
            if owner_id != self.id {
                return Err("Storage is owned by another active journal");
            }
        }

        let key = (storage_id, name.to_string());

        if layer.seen.contains(&key) {
            return Ok(());
        }

        let existed = state.values.contains_key(name);
        let old_value = state.values.get(name).copied();
        let was_const = state.constants.contains(name);

        let owner = match self.mode {
            JournalMode::Weak => Owner::Weak(Rc::downgrade(storage)),
            JournalMode::StrongPerEntry => Owner::Strong(Rc::clone(storage)),
            JournalMode::TransactionRegistry => {
                layer
                    .registry
                    .entry(storage_id)
                    .or_insert_with(|| Rc::clone(storage));
                Owner::Registry
            }
        };

        layer.seen.insert(key);
        layer.entries.push(Entry {
            storage_id,
            name: name.to_string(),
            existed,
            old_value,
            was_const,
            owner,
            control: Rc::clone(&state.control),
        });
        state.control.owner.set(Some(self.id));

        Ok(())
    }

    pub fn commit(&mut self) -> Result<(), &'static str> {
        let layer = self.layers.last().ok_or("No active transaction")?;

        if layer.state == LayerState::RollbackPending {
            return Err("Cannot commit while rollback recovery is pending");
        }

        let child = self.layers.pop().ok_or("No active transaction")?;

        if let Some(parent) = self.layers.last_mut() {
            for entry in child.entries {
                let key = (entry.storage_id, entry.name.clone());

                if parent.seen.insert(key) {
                    parent.entries.push(entry);
                }
            }

            for (id, storage) in child.registry {
                parent.registry.entry(id).or_insert(storage);
            }
        } else {
            for entry in child.entries {
                entry.control.rollback_pending.set(false);
                if entry.control.owner.get() == Some(self.id) {
                    entry.control.owner.set(None);
                }
            }
        }

        Ok(())
    }

    pub fn rollback(&mut self) -> Result<(usize, usize), &'static str> {
        self.rollback_with_inspector(|_| {})
    }

    pub fn rollback_with_inspector<F>(
        &mut self,
        mut inspect: F,
    ) -> Result<(usize, usize), &'static str>
    where
        F: FnMut(&Storage),
    {
        {
            let layer = self.layers.last_mut().ok_or("No active transaction")?;
            if layer.state == LayerState::Active {
                layer.state = LayerState::RollbackPending;
                layer.rollback_cursor = Some(layer.entries.len());
                layer.restored_total = 0;
                layer.skipped_total = 0;
                for entry in &layer.entries {
                    entry.control.rollback_pending.set(true);
                }
            }
        }

        loop {
            let (entry, cursor) = {
                let layer = self.layers.last().ok_or("No active transaction")?;
                let cursor = layer
                    .rollback_cursor
                    .ok_or("Rollback progress is not initialized")?;
                if cursor == 0 {
                    break;
                }
                (layer.entries[cursor - 1].clone(), cursor)
            };

            let storage = match &entry.owner {
                Owner::Weak(reference) => reference.upgrade(),
                Owner::Strong(reference) => Some(Rc::clone(reference)),
                Owner::Registry => self
                    .layers
                    .last()
                    .and_then(|layer| layer.registry.get(&entry.storage_id))
                    .cloned(),
            };

            let Some(storage) = storage else {
                let layer = self.layers.last_mut().ok_or("No active transaction")?;
                layer.rollback_cursor = Some(cursor - 1);
                layer.skipped_total += 1;
                continue;
            };

            {
                let mut state = storage
                    .try_borrow_mut()
                    .map_err(|_| "Storage is currently borrowed")?;

                if state.control.id != entry.storage_id {
                    return Err("Storage identity changed during transaction");
                }

                if entry.existed {
                    let old_value = entry
                        .old_value
                        .ok_or("Existing value is missing its snapshot")?;
                    state.values.insert(entry.name.clone(), old_value);
                } else {
                    state.values.remove(&entry.name);
                }

                if entry.was_const {
                    state.constants.insert(entry.name.clone());
                } else {
                    state.constants.remove(&entry.name);
                }
            }

            // Advance durable progress before invoking user code. If the inspector
            // panics, retry resumes at the next entry and does not replay this one.
            {
                let layer = self.layers.last_mut().ok_or("No active transaction")?;
                layer.rollback_cursor = Some(cursor - 1);
                layer.restored_total += 1;
            }

            let state = storage
                .try_borrow()
                .map_err(|_| "Storage is currently borrowed")?;
            inspect(&state);
        }

        let completed_index = self.layers.len() - 1;
        let (restored, skipped) = {
            let completed = self.layers.last().ok_or("No active transaction")?;
            (completed.restored_total, completed.skipped_total)
        };

        for entry in &self.layers[completed_index].entries {
            let retained_by_parent = self.layers[..completed_index].iter().any(|layer| {
                layer
                    .entries
                    .iter()
                    .any(|parent_entry| parent_entry.storage_id == entry.storage_id)
            });

            entry.control.rollback_pending.set(false);
            if !retained_by_parent && entry.control.owner.get() == Some(self.id) {
                entry.control.owner.set(None);
            }
        }

        self.layers.pop();
        Ok((restored, skipped))
    }
}

impl Drop for MutationJournal {
    fn drop(&mut self) {
        // An abandoned active transaction has no recovery handle. Keep its
        // storage fail-closed rather than exposing an uncommitted partial state.
        for layer in &self.layers {
            for entry in &layer.entries {
                entry.control.rollback_pending.set(true);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn modes() -> [JournalMode; 3] {
        [
            JournalMode::Weak,
            JournalMode::StrongPerEntry,
            JournalMode::TransactionRegistry,
        ]
    }

    #[test]
    fn weak_mode_exposes_missing_owner() {
        let mut journal = MutationJournal::new(JournalMode::Weak);
        let env = Environment::new();

        env.storage.borrow_mut().values.insert("x".into(), 10);
        let storage_weak = Rc::downgrade(&env.storage);

        journal.begin().unwrap();
        env.set(&mut journal, "x", 20).unwrap();

        drop(env);

        assert!(storage_weak.upgrade().is_none());

        let (restored, skipped) = journal.rollback().unwrap();
        assert_eq!(restored, 0);
        assert_eq!(skipped, 1);
    }

    #[test]
    fn strong_and_registry_keep_storage_alive() {
        for mode in [
            JournalMode::StrongPerEntry,
            JournalMode::TransactionRegistry,
        ] {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();

            env.storage.borrow_mut().values.insert("x".into(), 10);
            let storage_weak = Rc::downgrade(&env.storage);

            journal.begin().unwrap();
            env.set(&mut journal, "x", 20).unwrap();
            drop(env);

            let retained = storage_weak.upgrade().unwrap();
            assert_eq!(retained.borrow().values["x"], 20);

            let (restored, skipped) = journal.rollback().unwrap();
            assert_eq!((restored, skipped), (1, 0));
            assert_eq!(retained.borrow().values["x"], 10);
            drop(retained);

            assert!(storage_weak.upgrade().is_none());
        }
    }

    #[test]
    fn first_write_deduplication() {
        for mode in modes() {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();

            env.storage.borrow_mut().values.insert("x".into(), 10);

            journal.begin().unwrap();
            env.set(&mut journal, "x", 20).unwrap();
            env.set(&mut journal, "x", 30).unwrap();

            assert_eq!(journal.entry_count(), 1);

            journal.rollback().unwrap();
            assert_eq!(env.storage.borrow().values["x"], 10);
        }
    }

    #[test]
    fn nested_commit_outer_rollback() {
        for mode in modes() {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();

            env.storage.borrow_mut().values.insert("x".into(), 10);

            journal.begin().unwrap();
            env.set(&mut journal, "x", 20).unwrap();

            journal.begin().unwrap();
            env.set(&mut journal, "x", 30).unwrap();
            journal.commit().unwrap();

            journal.rollback().unwrap();
            assert_eq!(env.storage.borrow().values["x"], 10);
            assert_eq!(journal.depth(), 0);
        }
    }

    #[test]
    fn nested_rollback_outer_commit() {
        for mode in modes() {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();

            env.storage.borrow_mut().values.insert("x".into(), 10);

            journal.begin().unwrap();
            env.set(&mut journal, "x", 20).unwrap();

            journal.begin().unwrap();
            env.set(&mut journal, "x", 30).unwrap();
            journal.rollback().unwrap();

            assert_eq!(env.storage.borrow().values["x"], 20);

            journal.commit().unwrap();
            assert_eq!(env.storage.borrow().values["x"], 20);
        }
    }

    #[test]
    fn restores_constant_membership() {
        for mode in modes() {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();

            env.storage.borrow_mut().values.insert("x".into(), 10);

            journal.begin().unwrap();
            env.define_const(&mut journal, "x", 20).unwrap();

            assert!(env.storage.borrow().constants.contains("x"));

            journal.rollback().unwrap();

            let state = env.storage.borrow();
            assert_eq!(state.values["x"], 10);
            assert!(!state.constants.contains("x"));
        }
    }

    #[test]
    fn rollback_removes_new_binding() {
        for mode in modes() {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();

            journal.begin().unwrap();
            env.set(&mut journal, "new", 99).unwrap();
            journal.rollback().unwrap();

            assert!(!env.storage.borrow().values.contains_key("new"));
        }
    }

    #[test]
    fn shared_storage_aliasing() {
        for mode in modes() {
            let mut journal = MutationJournal::new(mode);
            let env_a = Environment::new();
            let env_b = env_a.alias();

            env_a.storage.borrow_mut().values.insert("x".into(), 10);

            journal.begin().unwrap();
            env_a.set(&mut journal, "x", 20).unwrap();

            assert_eq!(env_b.storage.borrow().values["x"], 20);
            assert_eq!(journal.entry_count(), 1);

            env_b.set(&mut journal, "x", 30).unwrap();
            assert_eq!(journal.entry_count(), 1);

            journal.rollback().unwrap();
            assert_eq!(env_a.storage.borrow().values["x"], 10);
            assert_eq!(env_b.storage.borrow().values["x"], 10);
        }
    }

    #[test]
    fn registry_keeps_multiple_storages_across_nested_commit() {
        for mode in [
            JournalMode::StrongPerEntry,
            JournalMode::TransactionRegistry,
        ] {
            let mut journal = MutationJournal::new(mode);
            let env_a = Environment::new();
            let env_b = Environment::new();

            env_a.storage.borrow_mut().values.insert("a".into(), 1);
            env_b.storage.borrow_mut().values.insert("b".into(), 2);

            let weak_a = Rc::downgrade(&env_a.storage);
            let weak_b = Rc::downgrade(&env_b.storage);

            journal.begin().unwrap();
            env_a.set(&mut journal, "a", 10).unwrap();

            journal.begin().unwrap();
            env_b.set(&mut journal, "b", 20).unwrap();
            journal.commit().unwrap();

            drop(env_a);
            drop(env_b);

            assert!(weak_a.upgrade().is_some());
            assert!(weak_b.upgrade().is_some());

            let (restored, skipped) = journal.rollback().unwrap();
            assert_eq!((restored, skipped), (2, 0));

            assert!(weak_a.upgrade().is_none());
            assert!(weak_b.upgrade().is_none());
        }
    }

    #[test]
    fn commit_releases_journal_ownership() {
        for mode in [
            JournalMode::StrongPerEntry,
            JournalMode::TransactionRegistry,
        ] {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();
            let weak = Rc::downgrade(&env.storage);

            journal.begin().unwrap();
            env.set(&mut journal, "x", 1).unwrap();
            drop(env);

            assert!(weak.upgrade().is_some());

            journal.commit().unwrap();
            assert!(weak.upgrade().is_none());
        }
    }

    #[test]
    fn rollback_releases_journal_ownership() {
        for mode in [
            JournalMode::StrongPerEntry,
            JournalMode::TransactionRegistry,
        ] {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();
            let weak = Rc::downgrade(&env.storage);

            journal.begin().unwrap();
            env.set(&mut journal, "x", 1).unwrap();
            drop(env);

            assert!(weak.upgrade().is_some());

            journal.rollback().unwrap();
            assert!(weak.upgrade().is_none());
        }
    }

    #[test]
    fn three_level_nested_commit_then_outer_rollback() {
        for mode in modes() {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();

            env.storage.borrow_mut().values.insert("x".into(), 10);

            journal.begin().unwrap();
            env.set(&mut journal, "x", 20).unwrap();

            journal.begin().unwrap();
            env.set(&mut journal, "x", 30).unwrap();

            journal.begin().unwrap();
            env.set(&mut journal, "x", 40).unwrap();

            journal.commit().unwrap();
            assert_eq!(env.storage.borrow().values["x"], 40);

            journal.commit().unwrap();
            assert_eq!(env.storage.borrow().values["x"], 40);

            journal.rollback().unwrap();
            assert_eq!(env.storage.borrow().values["x"], 10);
            assert_eq!(journal.depth(), 0);
        }
    }

    #[test]
    fn multi_storage_multi_variable_rollback() {
        for mode in modes() {
            let mut journal = MutationJournal::new(mode);
            let env_a = Environment::new();
            let env_b = Environment::new();

            {
                let mut state = env_a.storage.borrow_mut();
                state.values.insert("x".into(), 1);
                state.values.insert("y".into(), 2);
            }

            {
                let mut state = env_b.storage.borrow_mut();
                state.values.insert("x".into(), 3);
                state.values.insert("z".into(), 4);
            }

            journal.begin().unwrap();

            env_a.set(&mut journal, "x", 10).unwrap();
            env_a.set(&mut journal, "y", 20).unwrap();
            env_b.set(&mut journal, "x", 30).unwrap();
            env_b.set(&mut journal, "z", 40).unwrap();

            // Repeated write must not replace the first snapshot.
            env_a.set(&mut journal, "x", 50).unwrap();

            assert_eq!(journal.entry_count(), 4);

            let (restored, skipped) = journal.rollback().unwrap();
            assert_eq!((restored, skipped), (4, 0));

            {
                let state = env_a.storage.borrow();
                assert_eq!(state.values["x"], 1);
                assert_eq!(state.values["y"], 2);
            }

            {
                let state = env_b.storage.borrow();
                assert_eq!(state.values["x"], 3);
                assert_eq!(state.values["z"], 4);
            }
        }
    }

    #[test]
    fn shared_storage_alias_across_three_transaction_levels() {
        for mode in modes() {
            let mut journal = MutationJournal::new(mode);
            let env_a = Environment::new();
            let env_b = env_a.alias();

            env_a.storage.borrow_mut().values.insert("x".into(), 10);

            journal.begin().unwrap();
            env_a.set(&mut journal, "x", 20).unwrap();

            journal.begin().unwrap();
            env_b.set(&mut journal, "x", 30).unwrap();

            journal.begin().unwrap();
            env_a.set(&mut journal, "x", 40).unwrap();

            journal.commit().unwrap();
            assert_eq!(env_b.storage.borrow().values["x"], 40);

            // Child rollback must restore the state visible at child begin.
            journal.rollback().unwrap();
            assert_eq!(env_a.storage.borrow().values["x"], 20);

            // Parent commit preserves the parent's mutation.
            journal.commit().unwrap();
            assert_eq!(env_b.storage.borrow().values["x"], 20);
            assert_eq!(journal.depth(), 0);
        }
    }

    #[test]
    fn child_commit_environment_drop_parent_rollback() {
        for mode in [
            JournalMode::StrongPerEntry,
            JournalMode::TransactionRegistry,
        ] {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();

            env.storage.borrow_mut().values.insert("x".into(), 10);
            let weak = Rc::downgrade(&env.storage);

            journal.begin().unwrap();
            env.set(&mut journal, "x", 20).unwrap();

            journal.begin().unwrap();
            env.set(&mut journal, "x", 30).unwrap();
            journal.commit().unwrap();

            drop(env);

            // Journal ownership must preserve Storage until rollback.
            let retained = weak.upgrade().expect("Storage must remain alive");
            assert_eq!(retained.borrow().values["x"], 30);
            drop(retained);

            // Inspect the restored state while rollback still owns the layer.
            let mut inspected = false;
            let (restored, skipped) = journal
                .rollback_with_inspector(|storage| {
                    assert_eq!(storage.values["x"], 10);
                    inspected = true;
                })
                .unwrap();

            assert_eq!((restored, skipped), (1, 0));
            assert!(inspected, "rollback inspector was not called");

            // Ownership must be released after rollback returns.
            assert!(
                weak.upgrade().is_none(),
                "Storage should be released after rollback"
            );
        }
    }

    #[test]
    fn child_rollback_releases_child_only_storage() {
        for mode in [
            JournalMode::StrongPerEntry,
            JournalMode::TransactionRegistry,
        ] {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();

            let weak = Rc::downgrade(&env.storage);

            journal.begin().unwrap();

            // Parent transaction has no entry for this Storage.
            journal.begin().unwrap();
            env.set(&mut journal, "temporary", 99).unwrap();

            drop(env);

            assert!(weak.upgrade().is_some());

            let (restored, skipped) = journal.rollback().unwrap();
            assert_eq!((restored, skipped), (1, 0));

            // Child rollback must release its exclusive ownership.
            assert!(weak.upgrade().is_none());

            // Parent remains active and can still commit.
            assert_eq!(journal.depth(), 1);
            journal.commit().unwrap();
            assert_eq!(journal.depth(), 0);
        }
    }

    #[test]
    fn parent_child_distinct_names_rollback_correctly() {
        for mode in modes() {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();

            {
                let mut state = env.storage.borrow_mut();
                state.values.insert("x".into(), 10);
                state.values.insert("y".into(), 100);
            }

            journal.begin().unwrap();
            env.set(&mut journal, "x", 20).unwrap();

            journal.begin().unwrap();
            env.set(&mut journal, "y", 200).unwrap();
            journal.commit().unwrap();

            {
                let state = env.storage.borrow();
                assert_eq!(state.values["x"], 20);
                assert_eq!(state.values["y"], 200);
            }

            let (restored, skipped) = journal.rollback().unwrap();
            assert_eq!((restored, skipped), (2, 0));

            let state = env.storage.borrow();
            assert_eq!(state.values["x"], 10);
            assert_eq!(state.values["y"], 100);
        }
    }

    #[test]
    fn failed_rollback_blocks_operations_until_retry() {
        use std::panic::{catch_unwind, AssertUnwindSafe};

        for mode in [
            JournalMode::StrongPerEntry,
            JournalMode::TransactionRegistry,
        ] {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();

            {
                let mut state = env.storage.borrow_mut();
                state.values.insert("x".into(), 1);
                state.values.insert("y".into(), 2);
            }

            journal.begin().unwrap();
            env.set(&mut journal, "x", 10).unwrap();
            env.set(&mut journal, "y", 20).unwrap();

            let failed = catch_unwind(AssertUnwindSafe(|| {
                let _ = journal.rollback_with_inspector(|_| {
                    panic!("injected inspector failure");
                });
            }));

            assert!(failed.is_err());
            assert_eq!(journal.depth(), 1);
            assert_eq!(journal.entry_count(), 2);

            assert!(journal.commit().is_err());
            assert!(journal.begin().is_err());
            // There is no public snapshot-injection API; journal-aware mutation
            // is the only external write path and remains blocked while pending.
            assert!(env.set(&mut journal, "x", 99).is_err());
            assert!(env.define_const(&mut journal, "z", 99).is_err());

            {
                let state = env.storage.borrow();
                assert_eq!(state.values["x"], 10);
                assert_eq!(state.values["y"], 2);
                assert!(!state.values.contains_key("z"));
            }

            assert_eq!(journal.rollback().unwrap(), (2, 0));

            {
                let state = env.storage.borrow();
                assert_eq!(state.values["x"], 1);
                assert_eq!(state.values["y"], 2);
            }

            assert_eq!(journal.depth(), 0);
            assert_eq!(journal.entry_count(), 0);
        }
    }

    #[test]
    fn borrow_conflict_keeps_rollback_recoverable() {
        for mode in [
            JournalMode::StrongPerEntry,
            JournalMode::TransactionRegistry,
        ] {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();

            env.storage.borrow_mut().values.insert("x".into(), 1);

            journal.begin().unwrap();
            env.set(&mut journal, "x", 10).unwrap();

            let held_borrow = env.storage.borrow_mut();

            assert!(journal.rollback().is_err());
            assert_eq!(journal.depth(), 1);
            assert_eq!(journal.entry_count(), 1);
            assert!(journal.commit().is_err());
            assert!(journal.begin().is_err());

            drop(held_borrow);

            assert_eq!(
                env.get("x"),
                Err("Storage is currently rolling back"),
                "reads must remain blocked after the borrow is released: mode={mode:?}"
            );
            assert_eq!(journal.rollback().unwrap(), (1, 0));
            assert_eq!(env.storage.borrow().values["x"], 1);
            assert_eq!(journal.depth(), 0);
        }
    }

    #[test]
    fn nested_rollback_failure_blocks_outer_operations_until_retry() {
        use std::panic::{catch_unwind, AssertUnwindSafe};

        for mode in [
            JournalMode::StrongPerEntry,
            JournalMode::TransactionRegistry,
        ] {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();

            env.storage.borrow_mut().values.insert("x".into(), 1);

            journal.begin().unwrap();
            env.set(&mut journal, "x", 10).unwrap();

            journal.begin().unwrap();
            env.set(&mut journal, "x", 20).unwrap();

            let failed = catch_unwind(AssertUnwindSafe(|| {
                let _ = journal.rollback_with_inspector(|_| {
                    panic!("injected nested rollback failure");
                });
            }));

            assert!(failed.is_err());
            assert_eq!(journal.depth(), 2);
            assert_eq!(journal.entry_count(), 2);
            assert_eq!(env.storage.borrow().values["x"], 10);

            // Pending child must block operations that could affect
            // the outer transaction or bypass the failed child.
            assert!(journal.begin().is_err());
            // There is no public snapshot-injection API; journal-aware mutation
            // is the only external write path and remains blocked while pending.
            assert!(env.set(&mut journal, "x", 99).is_err());
            assert!(journal.commit().is_err());

            // Retry child rollback, then roll back the outer layer.
            assert_eq!(journal.rollback().unwrap(), (1, 0));
            assert_eq!(journal.depth(), 1);
            assert_eq!(env.storage.borrow().values["x"], 10);

            assert_eq!(journal.rollback().unwrap(), (1, 0));
            assert_eq!(journal.depth(), 0);
            assert_eq!(env.storage.borrow().values["x"], 1);
        }
    }

    #[test]
    fn partial_rollback_failure_can_be_retried_safely() {
        use std::panic::{catch_unwind, AssertUnwindSafe};

        for mode in [
            JournalMode::StrongPerEntry,
            JournalMode::TransactionRegistry,
        ] {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();

            {
                let mut state = env.storage.borrow_mut();
                state.values.insert("x".into(), 1);
                state.values.insert("y".into(), 2);
            }

            journal.begin().unwrap();
            env.set(&mut journal, "x", 10).unwrap();
            env.set(&mut journal, "y", 20).unwrap();

            // Rollback visits entries in reverse order.
            // The first entry is restored, then the inspector panics.
            let failed = catch_unwind(AssertUnwindSafe(|| {
                let _ = journal.rollback_with_inspector(|_| {
                    panic!("injected failure after partial restoration");
                });
            }));

            assert!(failed.is_err());
            assert_eq!(journal.depth(), 1);
            assert_eq!(journal.entry_count(), 2);

            {
                let state = env.storage.borrow();
                assert_eq!(state.values["x"], 10);
                assert_eq!(state.values["y"], 2);
            }

            // A retry resumes after the already-restored entry.
            assert_eq!(journal.rollback().unwrap(), (2, 0));

            {
                let state = env.storage.borrow();
                assert_eq!(state.values["x"], 1);
                assert_eq!(state.values["y"], 2);
            }

            assert_eq!(journal.depth(), 0);
            assert_eq!(journal.entry_count(), 0);
        }
    }

    #[test]
    fn failed_mutation_does_not_create_journal_entry() {
        let mut journal = MutationJournal::new(JournalMode::StrongPerEntry);
        let env = Environment::new();

        env.storage.borrow_mut().values.insert("x".into(), 1);
        journal.begin().unwrap();

        let held = env.storage.borrow();

        let result = env.set(&mut journal, "x", 10);

        assert!(result.is_err());
        assert_eq!(
            journal.entry_count(),
            0,
            "Failed mutation must not leave a journal entry"
        );

        drop(held);
        assert_eq!(env.storage.borrow().values["x"], 1);

        journal.rollback().unwrap();
        assert_eq!(journal.depth(), 0);
    }

    #[test]
    fn failed_record_does_not_poison_first_write_snapshot() {
        for mode in modes() {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();

            env.storage.borrow_mut().values.insert("x".into(), 1);

            journal.begin().unwrap();

            // Force record() to fail while a mutable borrow is held.
            let held_borrow = env.storage.borrow_mut();

            assert!(env.set(&mut journal, "x", 10).is_err());
            assert_eq!(journal.entry_count(), 0);

            drop(held_borrow);

            // The failed attempt must not have inserted the key into
            // `seen`; this successful write must capture the original 1.
            env.set(&mut journal, "x", 20).unwrap();
            assert_eq!(journal.entry_count(), 1);

            assert_eq!(journal.rollback().unwrap(), (1, 0));
            assert_eq!(env.storage.borrow().values["x"], 1);
            assert_eq!(journal.depth(), 0);
        }
    }

    #[test]
    fn define_semantics_match_python_reference() {
        for mode in modes() {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();

            // Initial mutable binding.
            env.set(&mut journal, "x", 1).unwrap();

            journal.begin().unwrap();

            // define_const corresponds to Python define(..., is_const=true).
            env.define_const(&mut journal, "x", 2).unwrap();

            assert_eq!(env.storage.borrow().values["x"], 2);
            assert!(env.storage.borrow().constants.contains("x"));

            // set currently corresponds to Python define(..., is_const=false).
            // Redefining a constant must not silently remove const membership.
            env.set(&mut journal, "x", 3).unwrap();

            {
                let state = env.storage.borrow();
                assert_eq!(state.values["x"], 3, "mode={mode:?}");
                assert!(
                    state.constants.contains("x"),
                    "define must preserve existing const membership: mode={mode:?}"
                );
            }

            // First-write deduplication must preserve the original snapshot.
            assert_eq!(journal.entry_count(), 1, "mode={mode:?}");

            journal.rollback().unwrap();

            {
                let state = env.storage.borrow();
                assert_eq!(state.values["x"], 1, "mode={mode:?}");
                assert!(
                    !state.constants.contains("x"),
                    "rollback must restore original const membership: mode={mode:?}"
                );
            }
        }
    }

    #[test]
    fn assign_updates_existing_binding_and_rolls_back() {
        for mode in modes() {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();

            env.set(&mut journal, "x", 10).unwrap();

            journal.begin().unwrap();

            env.assign(&mut journal, "x", 20).unwrap();

            assert_eq!(env.get("x").unwrap(), 20);
            assert_eq!(journal.entry_count(), 1);

            env.assign(&mut journal, "x", 30).unwrap();

            assert_eq!(env.get("x").unwrap(), 30);
            assert_eq!(
                journal.entry_count(),
                1,
                "assign must preserve first-write deduplication: mode={mode:?}"
            );

            journal.rollback().unwrap();

            assert_eq!(env.get("x").unwrap(), 10);
            assert_eq!(journal.depth(), 0);
        }
    }

    #[test]
    fn assign_rejects_constant_and_undefined_without_journaling() {
        for mode in modes() {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();

            env.set(&mut journal, "mutable", 10).unwrap();
            env.define_const(&mut journal, "fixed", 20).unwrap();

            journal.begin().unwrap();

            let constant_result = env.assign(&mut journal, "fixed", 99);
            assert_eq!(
                constant_result,
                Err("Cannot assign to a constant"),
                "mode={mode:?}"
            );

            let undefined_result = env.assign(&mut journal, "missing", 99);
            assert_eq!(undefined_result, Err("Undefined variable"), "mode={mode:?}");

            assert_eq!(
                journal.entry_count(),
                0,
                "failed assignments must not create entries: mode={mode:?}"
            );

            assert_eq!(env.get("mutable").unwrap(), 10);
            assert_eq!(env.get("fixed").unwrap(), 20);

            journal.rollback().unwrap();

            assert_eq!(env.get("mutable").unwrap(), 10);
            assert_eq!(env.get("fixed").unwrap(), 20);
            assert_eq!(journal.depth(), 0);
        }
    }

    #[test]
    fn get_reads_existing_binding_and_rejects_undefined() {
        let env = Environment::new();
        let mut journal = MutationJournal::new(JournalMode::StrongPerEntry);

        env.set(&mut journal, "x", 42).unwrap();

        assert_eq!(env.get("x"), Ok(42));
        assert_eq!(env.get("missing"), Err("Undefined variable"));
        assert_eq!(journal.entry_count(), 0);
    }

    #[test]
    fn assign_nested_transactions_preserve_each_savepoint() {
        for mode in modes() {
            let mut journal = MutationJournal::new(mode);
            let env = Environment::new();

            env.set(&mut journal, "x", 10).unwrap();

            // Parent transaction records its first snapshot.
            journal.begin().unwrap();
            env.assign(&mut journal, "x", 20).unwrap();
            assert_eq!(env.get("x").unwrap(), 20);

            // Child rollback must restore the parent's value.
            journal.begin().unwrap();
            env.assign(&mut journal, "x", 30).unwrap();
            assert_eq!(env.get("x").unwrap(), 30);

            journal.rollback().unwrap();
            assert_eq!(env.get("x").unwrap(), 20, "child rollback: {mode:?}");
            assert_eq!(journal.depth(), 1, "child rollback depth: {mode:?}");

            // Parent commit preserves the committed value.
            journal.commit().unwrap();
            assert_eq!(env.get("x").unwrap(), 20);
            assert_eq!(journal.depth(), 0);

            // A committed child must still be reversible by its parent.
            journal.begin().unwrap();
            env.assign(&mut journal, "x", 40).unwrap();

            journal.begin().unwrap();
            env.assign(&mut journal, "x", 50).unwrap();
            journal.commit().unwrap();

            assert_eq!(env.get("x").unwrap(), 50);
            assert_eq!(journal.depth(), 1);

            journal.rollback().unwrap();
            assert_eq!(env.get("x").unwrap(), 20, "outer rollback: {mode:?}");
            assert_eq!(journal.depth(), 0);
            assert_eq!(journal.entry_count(), 0);
        }
    }

    #[test]
    fn assign_shared_storage_aliases_share_one_snapshot() {
        for mode in modes() {
            let mut journal = MutationJournal::new(mode);
            let env_a = Environment::new();
            let env_b = env_a.alias();

            env_a.set(&mut journal, "x", 10).unwrap();

            journal.begin().unwrap();

            env_a.assign(&mut journal, "x", 20).unwrap();
            env_b.assign(&mut journal, "x", 30).unwrap();

            assert_eq!(env_a.get("x").unwrap(), 30, "env_a: {mode:?}");
            assert_eq!(env_b.get("x").unwrap(), 30, "env_b: {mode:?}");
            assert_eq!(
                journal.entry_count(),
                1,
                "shared Storage must have one first-write snapshot: {mode:?}"
            );

            journal.rollback().unwrap();

            assert_eq!(env_a.get("x").unwrap(), 10, "rollback env_a: {mode:?}");
            assert_eq!(env_b.get("x").unwrap(), 10, "rollback env_b: {mode:?}");
            assert_eq!(journal.depth(), 0);
            assert_eq!(journal.entry_count(), 0);
        }
    }

    #[test]
    fn partial_rollback_borrow_conflict_across_storages() {
        for mode in modes() {
            let mut journal = MutationJournal::new(mode);
            let env_a = Environment::new();
            let env_b = Environment::new();

            env_a.storage.borrow_mut().values.insert("a".into(), 1);
            env_b.storage.borrow_mut().values.insert("b".into(), 2);

            journal.begin().unwrap();

            // Entry order: A first, B second.
            // Rollback order is therefore B first, then A.
            env_a.set(&mut journal, "a", 10).unwrap();
            env_b.set(&mut journal, "b", 20).unwrap();

            // Prevent rollback from borrowing A after B has been restored.
            let held_borrow_a = env_a.storage.borrow_mut();

            let result = journal.rollback();

            assert!(result.is_err(), "mode={mode:?}");
            assert_eq!(journal.depth(), 1, "mode={mode:?}");
            assert_eq!(journal.entry_count(), 2, "mode={mode:?}");

            // B must already be restored; A must remain unchanged.
            assert_eq!(
                env_b.storage.borrow().values["b"],
                2,
                "B should be restored before the borrow conflict: mode={mode:?}"
            );
            assert_eq!(
                held_borrow_a.values["a"], 10,
                "A should not be restored while its mutable borrow is held: mode={mode:?}"
            );

            // The failed rollback must prevent commit until recovery.
            assert!(
                journal.commit().is_err(),
                "pending rollback must reject commit: mode={mode:?}"
            );

            drop(held_borrow_a);

            // Retry resumes at A without replaying the already-restored B entry.
            assert_eq!(
                journal.rollback().unwrap(),
                (2, 0),
                "retry should restore both entries: mode={mode:?}"
            );

            assert_eq!(env_a.storage.borrow().values["a"], 1);
            assert_eq!(env_b.storage.borrow().values["b"], 2);
            assert_eq!(journal.depth(), 0);
            assert_eq!(journal.entry_count(), 0);
        }
    }

    #[test]
    fn independent_journal_cannot_mutate_storage_owned_by_another_journal() {
        for mode in modes() {
            let env = Environment::new();
            env.set(&mut MutationJournal::new(mode), "seed", 1).unwrap();

            let mut journal_a = MutationJournal::new(mode);
            let mut journal_b = MutationJournal::new(mode);

            journal_a.begin().unwrap();
            env.set(&mut journal_a, "x", 10).unwrap();

            journal_b.begin().unwrap();
            let conflicting_write = env.set(&mut journal_b, "x", 20);
            assert_eq!(
                conflicting_write,
                Err("Storage is owned by another active journal"),
                "mode={mode:?}"
            );

            assert_eq!(env.get("x"), Ok(10), "mode={mode:?}");
            assert_eq!(journal_a.rollback().unwrap(), (1, 0), "mode={mode:?}");
            assert_eq!(env.get("x"), Err("Undefined variable"), "mode={mode:?}");

            // The second journal can acquire ownership after the first releases it.
            env.set(&mut journal_b, "x", 30).unwrap();
            assert_eq!(journal_b.rollback().unwrap(), (1, 0), "mode={mode:?}");
            assert_eq!(env.get("x"), Err("Undefined variable"), "mode={mode:?}");
        }
    }

    #[test]
    fn storage_identity_is_stable_and_shared_by_aliases() {
        let env = Environment::new();
        let alias = env.alias();
        assert_eq!(env.storage_id().unwrap(), alias.storage_id().unwrap());

        let mut journal = MutationJournal::new(JournalMode::StrongPerEntry);
        journal.begin().unwrap();
        env.set(&mut journal, "x", 1).unwrap();
        assert_eq!(env.get("x"), Ok(1));
        assert_eq!(alias.get("x"), Ok(1));
        assert_eq!(journal.rollback().unwrap(), (1, 0));
        assert_eq!(env.get("x"), Err("Undefined variable"));
    }

    #[test]
    fn rollback_detects_internal_storage_replacement() {
        let env = Environment::new();
        env.set(
            &mut MutationJournal::new(JournalMode::StrongPerEntry),
            "x",
            1,
        )
        .unwrap();

        let mut journal = MutationJournal::new(JournalMode::StrongPerEntry);
        journal.begin().unwrap();
        env.set(&mut journal, "x", 2).unwrap();

        // This is deliberately crate-internal adversarial access. The public
        // API cannot replace the storage handle or mutate Storage directly.
        *env.storage.borrow_mut() = Storage::default();

        assert_eq!(
            journal.rollback(),
            Err("Storage identity changed during transaction")
        );
        assert_eq!(journal.depth(), 1);
        assert_eq!(journal.entry_count(), 1);
    }

    #[test]
    fn journal_ownership_is_released_after_outer_commit() {
        let env = Environment::new();
        env.set(
            &mut MutationJournal::new(JournalMode::StrongPerEntry),
            "x",
            1,
        )
        .unwrap();

        let mut journal_a = MutationJournal::new(JournalMode::StrongPerEntry);
        journal_a.begin().unwrap();
        env.set(&mut journal_a, "x", 2).unwrap();
        journal_a.commit().unwrap();

        let mut journal_b = MutationJournal::new(JournalMode::StrongPerEntry);
        journal_b.begin().unwrap();
        env.set(&mut journal_b, "x", 3).unwrap();
        assert_eq!(journal_b.rollback().unwrap(), (1, 0));
        assert_eq!(env.get("x"), Ok(2));
    }

    #[test]
    fn nested_rollback_retains_parent_storage_ownership() {
        let env = Environment::new();
        env.set(
            &mut MutationJournal::new(JournalMode::StrongPerEntry),
            "x",
            1,
        )
        .unwrap();

        let mut journal_a = MutationJournal::new(JournalMode::StrongPerEntry);
        journal_a.begin().unwrap();
        env.set(&mut journal_a, "x", 2).unwrap();
        journal_a.begin().unwrap();
        env.set(&mut journal_a, "y", 3).unwrap();
        assert_eq!(journal_a.rollback().unwrap(), (1, 0));

        let mut journal_b = MutationJournal::new(JournalMode::StrongPerEntry);
        journal_b.begin().unwrap();
        assert_eq!(
            env.set(&mut journal_b, "z", 4),
            Err("Storage is owned by another active journal")
        );
        assert_eq!(journal_b.rollback().unwrap(), (0, 0));

        assert_eq!(journal_a.rollback().unwrap(), (1, 0));
        let mut journal_c = MutationJournal::new(JournalMode::StrongPerEntry);
        journal_c.begin().unwrap();
        env.set(&mut journal_c, "z", 4).unwrap();
        assert_eq!(journal_c.rollback().unwrap(), (1, 0));
    }

    #[test]
    fn dropping_active_journal_fails_closed() {
        let env = Environment::new();
        env.set(
            &mut MutationJournal::new(JournalMode::StrongPerEntry),
            "x",
            1,
        )
        .unwrap();

        {
            let mut journal = MutationJournal::new(JournalMode::StrongPerEntry);
            journal.begin().unwrap();
            env.set(&mut journal, "x", 2).unwrap();
        }

        assert_eq!(env.get("x"), Err("Storage is currently rolling back"));
        let mut another_journal = MutationJournal::new(JournalMode::StrongPerEntry);
        another_journal.begin().unwrap();
        assert_eq!(
            env.set(&mut another_journal, "x", 3),
            Err("Storage is currently rolling back")
        );
        assert_eq!(another_journal.rollback().unwrap(), (0, 0));
    }

    #[test]
    fn rollback_retry_does_not_reinspect_completed_entries() {
        use std::panic::{catch_unwind, AssertUnwindSafe};

        let env = Environment::new();
        env.set(
            &mut MutationJournal::new(JournalMode::StrongPerEntry),
            "x",
            1,
        )
        .unwrap();
        env.set(
            &mut MutationJournal::new(JournalMode::StrongPerEntry),
            "y",
            2,
        )
        .unwrap();

        let mut journal = MutationJournal::new(JournalMode::StrongPerEntry);
        journal.begin().unwrap();
        env.set(&mut journal, "x", 10).unwrap();
        env.set(&mut journal, "y", 20).unwrap();

        let mut first_attempt_calls = 0;
        let failed = catch_unwind(AssertUnwindSafe(|| {
            let _ = journal.rollback_with_inspector(|_| {
                first_attempt_calls += 1;
                panic!("stop after first restored entry");
            });
        }));
        assert!(failed.is_err());
        assert_eq!(first_attempt_calls, 1);

        let mut retry_calls = 0;
        assert_eq!(
            journal.rollback_with_inspector(|_| retry_calls += 1),
            Ok((2, 0))
        );
        assert_eq!(retry_calls, 1);
        assert_eq!(env.get("x"), Ok(1));
        assert_eq!(env.get("y"), Ok(2));
    }

    #[test]
    fn reads_are_rejected_while_rollback_is_pending() {
        use std::panic::{catch_unwind, AssertUnwindSafe};

        let env = Environment::new();
        env.set(
            &mut MutationJournal::new(JournalMode::StrongPerEntry),
            "x",
            1,
        )
        .unwrap();
        env.set(
            &mut MutationJournal::new(JournalMode::StrongPerEntry),
            "y",
            2,
        )
        .unwrap();

        let mut journal = MutationJournal::new(JournalMode::StrongPerEntry);
        journal.begin().unwrap();
        env.set(&mut journal, "x", 10).unwrap();
        env.set(&mut journal, "y", 20).unwrap();

        let panic_result = catch_unwind(AssertUnwindSafe(|| {
            let _ = journal.rollback_with_inspector(|_| {
                panic!("injected inspector panic");
            });
        }));
        assert!(panic_result.is_err());
        assert_eq!(journal.depth(), 1);
        assert_eq!(env.get("x"), Err("Storage is currently rolling back"));
        assert_eq!(env.get("y"), Err("Storage is currently rolling back"));

        assert_eq!(journal.rollback().unwrap(), (2, 0));
        assert_eq!(env.get("x"), Ok(1));
        assert_eq!(env.get("y"), Ok(2));
    }
}

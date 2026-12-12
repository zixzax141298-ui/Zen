use f01_rust_prototype::{Environment, JournalMode, MutationJournal};

fn run(mode: JournalMode, label: &str) {
    let mut journal = MutationJournal::new(mode);
    journal.begin().unwrap();

    // First Environment: record, mutate, then drop its owning handle.
    let a = Environment::new();
    let id_a = a.storage_id().unwrap();
    let weak_a = a.weak_storage();
    a.define_var(&mut MutationJournal::new(mode), "x", 1)
        .unwrap();
    a.set(&mut journal, "x", 10).unwrap();
    drop(a);

    let retained_before_b = weak_a.is_alive();

    // Second Environment has a distinct storage identity but the same name.
    let b = Environment::new();
    let id_b = b.storage_id().unwrap();
    println!("{label}.id_a={id_a}");
    println!("{label}.id_b={id_b}");
    println!("{label}.ids_distinct={}", id_a != id_b);
    println!("{label}.a_retained_before_rollback={retained_before_b}");
    assert_ne!(id_a, id_b);

    b.define_var(&mut MutationJournal::new(mode), "x", 2)
        .unwrap();
    b.set(&mut journal, "x", 20).unwrap();

    let result = journal.rollback().unwrap();
    println!("{label}.restored={}", result.0);
    println!("{label}.skipped={}", result.1);
    println!("{label}.b_final_x={}", b.get("x").unwrap());
    println!("{label}.a_alive_after_rollback={}", weak_a.is_alive());

    match mode {
        JournalMode::Weak => {
            assert!(!retained_before_b);
            assert_eq!(result, (1, 1));
            assert_eq!(b.get("x"), Ok(2));
        }
        JournalMode::StrongPerEntry | JournalMode::TransactionRegistry => {
            assert!(retained_before_b);
            assert_eq!(result, (2, 0));
            assert_eq!(b.get("x"), Ok(2));
            assert!(!weak_a.is_alive());
        }
    }
    assert_eq!(journal.depth(), 0);
    assert_eq!(journal.entry_count(), 0);
    println!("{label}.result=PASS");
}

fn main() {
    run(JournalMode::Weak, "weak");
    run(JournalMode::StrongPerEntry, "strong");
    run(JournalMode::TransactionRegistry, "registry");
    println!("TEST_12C=PASS");
}

use f01_rust_prototype::{Environment, JournalMode, MutationJournal};

fn put(
    journal: &mut MutationJournal,
    env: &Environment,
    name: &str,
    value: i64,
    constant: Option<bool>,
) {
    match constant {
        Some(true) => env.define_const(journal, name, value).unwrap(),
        Some(false) => env.define_var(journal, name, value).unwrap(),
        None => env.set(journal, name, value).unwrap(),
    }
}

fn run() {
    let mut journal = MutationJournal::new(JournalMode::StrongPerEntry);
    let a = Environment::new();
    let alias_a = a.alias();
    let b = Environment::new();
    let mut setup = MutationJournal::new(JournalMode::StrongPerEntry);
    a.define_var(&mut setup, "x", 1).unwrap();
    a.define_const(&mut setup, "y", 2).unwrap();
    b.define_var(&mut setup, "x", 3).unwrap();

    // OUTER
    journal.begin().unwrap();
    put(&mut journal, &a, "x", 10, None);
    put(&mut journal, &b, "x", 20, None);
    put(&mut journal, &a, "y", 12, Some(false));

    // MIDDLE
    journal.begin().unwrap();
    put(&mut journal, &alias_a, "x", 30, None);
    put(&mut journal, &a, "z", 13, None);
    put(&mut journal, &b, "y", 21, Some(true));
    put(&mut journal, &a, "y", 22, Some(true));

    // INNER
    journal.begin().unwrap();
    put(&mut journal, &a, "x", 40, None);
    put(&mut journal, &b, "x", 50, None);
    put(&mut journal, &a, "z", 14, Some(true));
    put(&mut journal, &b, "y", 23, Some(false));
    put(&mut journal, &a, "y", 42, Some(false));

    println!("entries.before_inner_rollback={}", journal.entry_count());
    journal.rollback().unwrap();
    println!("entries.after_inner_rollback={}", journal.entry_count());

    let inner_ok = a.get("x") == Ok(30)
        && a.get("y") == Ok(22)
        && a.get("z") == Ok(13)
        && a.is_const("y") == Ok(true)
        && a.is_const("z") == Ok(false)
        && b.get("x") == Ok(20)
        && b.get("y") == Ok(21)
        && b.is_const("y") == Ok(true)
        && b.contains("z") == Ok(false);
    println!("inner.state_ok={inner_ok}");
    assert!(inner_ok);

    journal.commit().unwrap();
    println!("entries.after_middle_commit={}", journal.entry_count());
    journal.rollback().unwrap();

    let final_ok = a.len() == Ok(2)
        && a.get("x") == Ok(1)
        && a.get("y") == Ok(2)
        && a.is_const("y") == Ok(true)
        && b.len() == Ok(1)
        && b.get("x") == Ok(3)
        && b.is_const("y") == Ok(false);
    println!("final.state_ok={final_ok}");
    println!("final.a.x={}", a.get("x").unwrap());
    println!("final.a.y={}", a.get("y").unwrap());
    println!("final.a.z_exists={}", a.contains("z").unwrap());
    println!("final.a.y_const={}", a.is_const("y").unwrap());
    println!("final.b.x={}", b.get("x").unwrap());
    println!("final.b.y_exists={}", b.contains("y").unwrap());
    println!("final.b.y_const={}", b.is_const("y").unwrap());
    println!("final.depth={}", journal.depth());
    println!("final.entries={}", journal.entry_count());
    assert!(final_ok);
    assert_eq!(journal.depth(), 0);
    assert_eq!(journal.entry_count(), 0);
}

fn main() {
    run();
}

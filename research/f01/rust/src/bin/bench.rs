use f01_rust_prototype::{Environment, JournalMode, MutationJournal};
use std::alloc::{GlobalAlloc, Layout, System};
use std::hint::black_box;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::Instant;

struct CountingAllocator;

static LIVE: AtomicUsize = AtomicUsize::new(0);
static PEAK: AtomicUsize = AtomicUsize::new(0);
static ALLOCS: AtomicUsize = AtomicUsize::new(0);
static BYTES: AtomicUsize = AtomicUsize::new(0);

fn update_peak(value: usize) {
    let mut old = PEAK.load(Ordering::Relaxed);
    while value > old {
        match PEAK.compare_exchange_weak(old, value, Ordering::Relaxed, Ordering::Relaxed) {
            Ok(_) => break,
            Err(actual) => old = actual,
        }
    }
}

unsafe impl GlobalAlloc for CountingAllocator {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let ptr = unsafe { System.alloc(layout) };
        if !ptr.is_null() {
            let live = LIVE.fetch_add(layout.size(), Ordering::Relaxed) + layout.size();
            ALLOCS.fetch_add(1, Ordering::Relaxed);
            BYTES.fetch_add(layout.size(), Ordering::Relaxed);
            update_peak(live);
        }
        ptr
    }

    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        if !ptr.is_null() {
            LIVE.fetch_sub(layout.size(), Ordering::Relaxed);
        }
        unsafe { System.dealloc(ptr, layout) };
    }

    unsafe fn realloc(&self, ptr: *mut u8, old_layout: Layout, new_size: usize) -> *mut u8 {
        let new_ptr = unsafe { System.realloc(ptr, old_layout, new_size) };

        if !new_ptr.is_null() {
            if new_size >= old_layout.size() {
                let delta = new_size - old_layout.size();
                let live = LIVE.fetch_add(delta, Ordering::Relaxed) + delta;
                BYTES.fetch_add(delta, Ordering::Relaxed);
                update_peak(live);
            } else {
                LIVE.fetch_sub(old_layout.size() - new_size, Ordering::Relaxed);
            }
            ALLOCS.fetch_add(1, Ordering::Relaxed);
        }

        new_ptr
    }
}

#[global_allocator]
static GLOBAL: CountingAllocator = CountingAllocator;

#[derive(Clone, Copy, Debug)]
enum Shape {
    OneStorage,
    ManyStorages,
}

#[derive(Clone, Copy, Debug)]
enum Action {
    Commit,
    Rollback,
}

#[derive(Clone, Copy)]
struct ResultRow {
    mutation_ms: f64,
    terminal_ms: f64,
    allocation_calls: usize,
    allocated_growth: usize,
    active_delta: usize,
    peak_delta: usize,
    correct: bool,
}

fn median(values: &mut [f64]) -> f64 {
    values.sort_by(f64::total_cmp);
    values[values.len() / 2]
}

fn median_usize(values: &mut [usize]) -> usize {
    values.sort_unstable();
    values[values.len() / 2]
}

fn build_environments(shape: Shape, n: usize) -> (Vec<Environment>, Vec<String>) {
    match shape {
        Shape::OneStorage => {
            let env = Environment::new();
            let mut names = Vec::with_capacity(n);

            let mut setup = MutationJournal::new(JournalMode::StrongPerEntry);
            for i in 0..n {
                let name = format!("v{i}");
                env.define_var(&mut setup, &name, 1).unwrap();
                names.push(name);
            }

            (vec![env], names)
        }

        Shape::ManyStorages => {
            let mut environments = Vec::with_capacity(n);

            for _ in 0..n {
                let env = Environment::new();
                env.define_var(
                    &mut MutationJournal::new(JournalMode::StrongPerEntry),
                    "x",
                    1,
                )
                .unwrap();
                environments.push(env);
            }

            (environments, Vec::new())
        }
    }
}

fn verify(shape: Shape, action: Action, environments: &[Environment], names: &[String]) -> bool {
    let expected = match action {
        Action::Commit => 2,
        Action::Rollback => 1,
    };

    match shape {
        Shape::OneStorage => names
            .iter()
            .all(|name| environments[0].get(name) == Ok(expected)),

        Shape::ManyStorages => environments.iter().all(|env| env.get("x") == Ok(expected)),
    }
}

fn trial(mode: JournalMode, shape: Shape, action: Action, n: usize) -> ResultRow {
    // Setup is deliberately outside the timed region.
    let (environments, names) = build_environments(shape, n);
    let mut journal = MutationJournal::new(mode);

    let baseline_live = LIVE.load(Ordering::Relaxed);
    PEAK.store(baseline_live, Ordering::Relaxed);
    ALLOCS.store(0, Ordering::Relaxed);
    BYTES.store(0, Ordering::Relaxed);

    let start_mutation = Instant::now();
    journal.begin().unwrap();

    match shape {
        Shape::OneStorage => {
            let env = &environments[0];
            for name in &names {
                black_box(env)
                    .set(&mut journal, black_box(name), black_box(2))
                    .unwrap();
            }
        }

        Shape::ManyStorages => {
            for env in &environments {
                black_box(env)
                    .set(&mut journal, black_box("x"), black_box(2))
                    .unwrap();
            }
        }
    }

    let mutation_ms = start_mutation.elapsed().as_secs_f64() * 1000.0;
    let entries = journal.entry_count();

    let start_terminal = Instant::now();

    match action {
        Action::Commit => {
            journal.commit().unwrap();
        }

        Action::Rollback => {
            let (restored, skipped) = journal.rollback().unwrap();
            assert_eq!(restored, entries);
            assert_eq!(skipped, 0);
        }
    }

    let terminal_ms = start_terminal.elapsed().as_secs_f64() * 1000.0;

    let correct = verify(shape, action, &environments, &names);
    assert!(
        correct,
        "correctness failure: {mode:?} {shape:?} {action:?} n={n}"
    );

    let allocation_calls = ALLOCS.load(Ordering::Relaxed);
    let allocated_growth = BYTES.load(Ordering::Relaxed);
    let active_now = LIVE.load(Ordering::Relaxed);
    let peak_now = PEAK.load(Ordering::Relaxed);

    let result = ResultRow {
        mutation_ms,
        terminal_ms,
        allocation_calls,
        allocated_growth,
        active_delta: active_now.saturating_sub(baseline_live),
        peak_delta: peak_now.saturating_sub(baseline_live),
        correct,
    };

    drop(journal);
    drop(environments);

    result
}

fn report(mode: JournalMode, shape: Shape, action: Action, n: usize) {
    const WARMUPS: usize = 1;
    const REPEATS: usize = 7;

    for _ in 0..WARMUPS {
        let _ = trial(mode, shape, action, n);
    }

    let mut rows = Vec::with_capacity(REPEATS);

    for _ in 0..REPEATS {
        rows.push(trial(mode, shape, action, n));
    }

    let mut mutation: Vec<f64> = rows.iter().map(|r| r.mutation_ms).collect();
    let mut terminal: Vec<f64> = rows.iter().map(|r| r.terminal_ms).collect();

    let mut allocations: Vec<usize> = rows.iter().map(|r| r.allocation_calls).collect();
    let mut bytes: Vec<usize> = rows.iter().map(|r| r.allocated_growth).collect();
    let mut active: Vec<usize> = rows.iter().map(|r| r.active_delta).collect();
    let mut peak: Vec<usize> = rows.iter().map(|r| r.peak_delta).collect();

    let mutation_median = median(&mut mutation);
    let terminal_median = median(&mut terminal);
    let allocation_median = median_usize(&mut allocations);
    let bytes_median = median_usize(&mut bytes);
    let active_median = median_usize(&mut active);
    let peak_median = median_usize(&mut peak);

    let mut mutation_min = f64::INFINITY;
    let mut mutation_max: f64 = 0.0;
    let mut terminal_min = f64::INFINITY;
    let mut terminal_max: f64 = 0.0;

    for row in &rows {
        mutation_min = mutation_min.min(row.mutation_ms);
        mutation_max = mutation_max.max(row.mutation_ms);
        terminal_min = terminal_min.min(row.terminal_ms);
        terminal_max = terminal_max.max(row.terminal_ms);
    }

    let correct = rows.iter().all(|r| r.correct);

    println!(
        "RESULT mode={mode:?} shape={shape:?} action={action:?} n={n} \
         repeats={REPEATS} \
         mutation_median_ms={mutation_median:.3} \
         mutation_min_ms={mutation_min:.3} \
         mutation_max_ms={mutation_max:.3} \
         terminal_median_ms={terminal_median:.3} \
         terminal_min_ms={terminal_min:.3} \
         terminal_max_ms={terminal_max:.3} \
         allocator_calls_median={allocation_median} \
         allocated_growth_median_mib={:.3} \
         active_delta_median_mib={:.3} \
         peak_delta_median_mib={:.3} correct={correct}",
        bytes_median as f64 / 1_048_576.0,
        active_median as f64 / 1_048_576.0,
        peak_median as f64 / 1_048_576.0,
    );

    assert!(correct);
}

fn main() {
    let modes = [
        JournalMode::Weak,
        JournalMode::StrongPerEntry,
        JournalMode::TransactionRegistry,
    ];

    let sizes = [1_000, 10_000, 50_000];

    println!("F-01 REPEATED RUST MICROBENCHMARK");
    println!("Warmups: 1 | Repeats: 7");
    println!("Statistics: median, min, max");
    println!("Setup and correctness checks excluded from timing");
    println!("Allocator: instrumented System allocator");
    println!("Memory metrics are allocator-observed, not process RSS");
    println!("allocated_growth is net positive allocation growth");
    println!();

    for n in sizes {
        for shape in [Shape::OneStorage, Shape::ManyStorages] {
            for action in [Action::Commit, Action::Rollback] {
                for mode in modes {
                    report(mode, shape, action, n);
                }
            }
        }
    }
}

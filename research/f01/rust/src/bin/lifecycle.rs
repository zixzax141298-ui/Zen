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

        unsafe {
            System.dealloc(ptr, layout);
        }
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

use f01_rust_prototype::StorageWeak;

#[derive(Clone, Copy)]
struct ResultRow {
    mutation_ms: f64,
    environment_drop_ms: f64,
    rollback_ms: f64,

    retained_before_rollback: usize,
    restored: usize,
    skipped: usize,

    baseline_live: usize,
    after_mutation_live: usize,
    after_environment_drop_live: usize,
    after_rollback_live: usize,

    allocation_calls: usize,
    allocated_growth: usize,
    peak_delta: usize,

    correct: bool,
}

fn median_f64(values: &mut [f64]) -> f64 {
    values.sort_by(f64::total_cmp);
    values[values.len() / 2]
}

fn median_usize(values: &mut [usize]) -> usize {
    values.sort_unstable();
    values[values.len() / 2]
}

fn median_i128(values: &mut [i128]) -> i128 {
    values.sort_unstable();
    values[values.len() / 2]
}

fn signed_delta(current: usize, baseline: usize) -> i128 {
    current as i128 - baseline as i128
}

fn mib(value: i128) -> f64 {
    value as f64 / 1_048_576.0
}

fn trial(mode: JournalMode, n: usize) -> ResultRow {
    // Setup: intentionally excluded from transaction allocation metrics.
    let mut environments = Vec::with_capacity(n);
    let mut weak_refs: Vec<StorageWeak> = Vec::with_capacity(n);

    for _ in 0..n {
        let env = Environment::new();

        env.define_var(&mut MutationJournal::new(mode), "x", 1)
            .unwrap();

        weak_refs.push(env.weak_storage());
        environments.push(env);
    }

    let mut journal = MutationJournal::new(mode);
    let baseline_live = LIVE.load(Ordering::Relaxed);

    PEAK.store(baseline_live, Ordering::Relaxed);
    ALLOCS.store(0, Ordering::Relaxed);
    BYTES.store(0, Ordering::Relaxed);

    // Phase 1: mutate and journal.
    let start_mutation = Instant::now();

    journal.begin().unwrap();

    for env in &environments {
        black_box(env)
            .set(&mut journal, black_box("x"), black_box(2))
            .unwrap();
    }

    let mutation_ms = start_mutation.elapsed().as_secs_f64() * 1000.0;

    let entries = journal.entry_count();
    assert_eq!(entries, n, "unexpected journal entry count");

    let after_mutation_live = LIVE.load(Ordering::Relaxed);

    // Phase 2: destroy every Environment before rollback.
    let start_drop = Instant::now();

    drop(environments);

    let environment_drop_ms = start_drop.elapsed().as_secs_f64() * 1000.0;

    let after_environment_drop_live = LIVE.load(Ordering::Relaxed);

    let retained_before_rollback = weak_refs.iter().filter(|weak| weak.is_alive()).count();

    // Phase 3: rollback and inspect restored values.
    let mut inspected = 0usize;
    let mut values_correct = true;

    let start_rollback = Instant::now();

    let (restored, skipped) = journal
        .rollback_with_inspector(|storage| {
            inspected += 1;

            if storage.get("x") != Some(1) {
                values_correct = false;
            }
        })
        .expect("rollback must succeed");

    let rollback_ms = start_rollback.elapsed().as_secs_f64() * 1000.0;

    let after_rollback_live = LIVE.load(Ordering::Relaxed);

    let expected_restored = match mode {
        JournalMode::Weak => 0,
        JournalMode::StrongPerEntry | JournalMode::TransactionRegistry => n,
    };

    let expected_skipped = n - expected_restored;

    let expected_retained = match mode {
        JournalMode::Weak => 0,
        JournalMode::StrongPerEntry | JournalMode::TransactionRegistry => n,
    };

    let all_released = weak_refs.iter().all(|weak| !weak.is_alive());

    let correct = entries == n
        && restored == expected_restored
        && skipped == expected_skipped
        && inspected == expected_restored
        && values_correct
        && retained_before_rollback == expected_retained
        && all_released
        && journal.depth() == 0;

    assert!(
        correct,
        "lifecycle correctness failure: mode={mode:?}, n={n}, \
         entries={entries}, retained={retained_before_rollback}, \
         restored={restored}, skipped={skipped}, \
         inspected={inspected}, released={all_released}"
    );

    let allocation_calls = ALLOCS.load(Ordering::Relaxed);
    let allocated_growth = BYTES.load(Ordering::Relaxed);

    let peak_delta = PEAK.load(Ordering::Relaxed).saturating_sub(baseline_live);

    let result = ResultRow {
        mutation_ms,
        environment_drop_ms,
        rollback_ms,

        retained_before_rollback,
        restored,
        skipped,

        baseline_live,
        after_mutation_live,
        after_environment_drop_live,
        after_rollback_live,

        allocation_calls,
        allocated_growth,
        peak_delta,

        correct,
    };

    drop(journal);
    drop(weak_refs);

    result
}

fn report(mode: JournalMode, n: usize) {
    const WARMUPS: usize = 1;
    const REPEATS: usize = 7;

    for _ in 0..WARMUPS {
        let _ = trial(mode, n);
    }

    let mut rows = Vec::with_capacity(REPEATS);

    for _ in 0..REPEATS {
        rows.push(trial(mode, n));
    }

    let mut mutation: Vec<f64> = rows.iter().map(|r| r.mutation_ms).collect();

    let mut drop_time: Vec<f64> = rows.iter().map(|r| r.environment_drop_ms).collect();

    let mut rollback: Vec<f64> = rows.iter().map(|r| r.rollback_ms).collect();

    let mut allocations: Vec<usize> = rows.iter().map(|r| r.allocation_calls).collect();

    let mut bytes: Vec<usize> = rows.iter().map(|r| r.allocated_growth).collect();

    let mut peaks: Vec<usize> = rows.iter().map(|r| r.peak_delta).collect();

    let mut mutation_delta: Vec<i128> = rows
        .iter()
        .map(|r| signed_delta(r.after_mutation_live, r.baseline_live))
        .collect();

    let mut drop_delta: Vec<i128> = rows
        .iter()
        .map(|r| signed_delta(r.after_environment_drop_live, r.baseline_live))
        .collect();

    let mut rollback_delta: Vec<i128> = rows
        .iter()
        .map(|r| signed_delta(r.after_rollback_live, r.baseline_live))
        .collect();

    let mut rollback_release: Vec<i128> = rows
        .iter()
        .map(|r| signed_delta(r.after_environment_drop_live, r.after_rollback_live))
        .collect();

    let mutation_median = median_f64(&mut mutation);
    let drop_median = median_f64(&mut drop_time);
    let rollback_median = median_f64(&mut rollback);

    let allocation_median = median_usize(&mut allocations);
    let bytes_median = median_usize(&mut bytes);
    let peak_median = median_usize(&mut peaks);

    let mutation_delta_median = median_i128(&mut mutation_delta);

    let drop_delta_median = median_i128(&mut drop_delta);

    let rollback_delta_median = median_i128(&mut rollback_delta);

    let rollback_release_median = median_i128(&mut rollback_release);

    let retained = rows[0].retained_before_rollback;
    let restored = rows[0].restored;
    let skipped = rows[0].skipped;
    let correct = rows.iter().all(|r| r.correct);

    println!(
        "LIFECYCLE mode={mode:?} n={n} repeats={REPEATS} \
         mutation_ms={mutation_median:.3} \
         environment_drop_ms={drop_median:.3} \
         rollback_ms={rollback_median:.3} \
         retained={retained} restored={restored} skipped={skipped} \
         live_after_mutation_vs_baseline_mib={:.3} \
         live_after_env_drop_vs_baseline_mib={:.3} \
         live_after_rollback_vs_baseline_mib={:.3} \
         rollback_release_mib={:.3} \
         allocation_calls={allocation_median} \
         allocated_growth_mib={:.3} \
         peak_delta_mib={:.3} correct={correct}",
        mib(mutation_delta_median),
        mib(drop_delta_median),
        mib(rollback_delta_median),
        mib(rollback_release_median),
        bytes_median as f64 / 1_048_576.0,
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

    println!("F-01 RUST LIFECYCLE BENCHMARK V2");
    println!("Warmups: 1 | Repeats: 7");
    println!("All Environments are dropped before rollback");
    println!("LIVE snapshots: baseline / mutation / env drop / rollback");
    println!("Weak mode is an expected negative control");
    println!("Allocator metrics are not process RSS");
    println!("Negative deltas mean live allocator bytes fell below baseline");
    println!();

    for n in sizes {
        for mode in modes {
            report(mode, n);
        }
    }
}

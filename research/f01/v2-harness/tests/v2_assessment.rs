#[cfg(feature = "test-hooks")]
use f01_v2_harness::graph::GraphError;
use f01_v2_harness::graph::{GraphAuthority, GraphValue};
use f01_v2_harness::{MutationTarget, RecoveryAuthority, RecoveryError};
use std::time::{Duration, Instant};

fn binding(name: &str) -> MutationTarget {
    MutationTarget::Binding {
        storage_id: 1,
        name: name.to_owned(),
    }
}

fn seed_recovery(count: usize) -> (RecoveryAuthority, Vec<MutationTarget>) {
    let authority = RecoveryAuthority::new();
    let targets: Vec<_> = (0..count).map(|i| binding(&format!("value_{i}"))).collect();

    authority.begin().unwrap();

    for (i, target) in targets.iter().enumerate() {
        authority.write(target.clone(), i as i64).unwrap();
    }

    authority.commit().unwrap();
    (authority, targets)
}

fn median(mut values: Vec<Duration>) -> Duration {
    values.sort_unstable();
    values[values.len() / 2]
}

#[test]
fn assessment_recovery_first_write_and_high_write_count() {
    let (authority, targets) = seed_recovery(1);
    let target = targets[0].clone();

    authority.begin().unwrap();

    for value in 0..10_000 {
        authority.write(target.clone(), value).unwrap();
    }

    assert_eq!(authority.journal_len(), 1);
    assert_eq!(authority.read(&target).unwrap(), Some(9_999));
    assert_eq!(authority.rollback().unwrap(), 1);
    assert_eq!(authority.read(&target).unwrap(), Some(0));
    assert_eq!(authority.depth(), 0);
}

#[test]
fn assessment_recovery_high_target_cardinality() {
    const COUNT: usize = 2_048;

    let (authority, targets) = seed_recovery(COUNT);
    authority.begin().unwrap();

    for (i, target) in targets.iter().enumerate() {
        authority.write(target.clone(), 100_000 + i as i64).unwrap();
    }

    assert_eq!(authority.journal_len(), COUNT);
    assert_eq!(authority.rollback().unwrap(), COUNT);

    for (i, target) in targets.iter().enumerate() {
        assert_eq!(
            authority.read(target).unwrap(),
            Some(i as i64),
            "target index {i}"
        );
    }

    assert_eq!(authority.depth(), 0);
    assert_eq!(authority.journal_len(), 0);
}

#[test]
fn assessment_recovery_deep_nested_commit_preserves_outer_before_image() {
    const DEPTH: usize = 64;

    let (authority, targets) = seed_recovery(1);
    let target = targets[0].clone();

    authority.begin().unwrap();
    authority.write(target.clone(), 10).unwrap();

    for level in 0..DEPTH {
        authority.begin().unwrap();
        authority.write(target.clone(), 100 + level as i64).unwrap();
    }

    assert_eq!(authority.depth(), DEPTH + 1);

    for _ in 0..DEPTH {
        authority.commit().unwrap();
    }

    assert_eq!(authority.depth(), 1);
    assert_eq!(
        authority.read(&target).unwrap(),
        Some(100 + (DEPTH - 1) as i64)
    );

    assert_eq!(authority.rollback().unwrap(), 1);
    assert_eq!(authority.read(&target).unwrap(), Some(0));
    assert_eq!(authority.depth(), 0);
}

#[test]
fn assessment_recovery_selective_then_full_rollback() {
    const COUNT: usize = 64;

    let (authority, targets) = seed_recovery(COUNT);
    authority.begin().unwrap();

    for (i, target) in targets.iter().enumerate() {
        authority.write(target.clone(), 10_000 + i as i64).unwrap();
    }

    let selected: Vec<_> = targets
        .iter()
        .enumerate()
        .filter(|(i, _)| i % 2 == 0)
        .map(|(_, target)| target.clone())
        .collect();

    assert_eq!(authority.recover_selected(&selected).unwrap(), COUNT / 2);
    assert_eq!(authority.journal_len(), COUNT / 2);

    for (i, target) in targets.iter().enumerate() {
        let expected = if i % 2 == 0 {
            i as i64
        } else {
            10_000 + i as i64
        };
        assert_eq!(authority.read(target).unwrap(), Some(expected));
    }

    assert_eq!(authority.rollback().unwrap(), COUNT / 2);

    for (i, target) in targets.iter().enumerate() {
        assert_eq!(authority.read(target).unwrap(), Some(i as i64));
    }

    assert_eq!(authority.depth(), 0);
}

#[test]
fn assessment_recovery_retry_at_every_failure_position() {
    const COUNT: usize = 8;

    for fail_after in 0..COUNT {
        let (authority, targets) = seed_recovery(COUNT);
        authority.begin().unwrap();

        for (i, target) in targets.iter().enumerate() {
            authority.write(target.clone(), 50_000 + i as i64).unwrap();
        }

        let first = authority.rollback_with(|index, _target| {
            if index == fail_after {
                Err(RecoveryError::InjectedFailure)
            } else {
                Ok(())
            }
        });

        assert_eq!(
            first,
            Err(RecoveryError::InjectedFailure),
            "failure position {fail_after}"
        );
        assert_eq!(authority.depth(), 1);
        assert_eq!(authority.journal_len(), COUNT - fail_after);

        for target in &targets {
            assert_eq!(authority.read(target), Err(RecoveryError::RollbackPending));
        }

        assert_eq!(
            authority.rollback().unwrap(),
            COUNT - fail_after,
            "retry position {fail_after}"
        );

        for (i, target) in targets.iter().enumerate() {
            assert_eq!(
                authority.read(target).unwrap(),
                Some(i as i64),
                "final target index {i}, failure position {fail_after}"
            );
        }

        assert_eq!(authority.depth(), 0);
        assert_eq!(authority.journal_len(), 0);
    }
}

#[test]
fn assessment_graph_large_array_mutation_and_rollback() {
    const COUNT: usize = 256;

    let graph = GraphAuthority::new();
    let initial: Vec<_> = (0..COUNT).map(|i| GraphValue::Integer(i as i64)).collect();

    let array = graph.create_array(initial).unwrap();

    graph.begin().unwrap();

    for i in 0..COUNT {
        graph
            .set_array_element(array, i, GraphValue::Integer(1_000_000 + i as i64))
            .unwrap();
    }

    assert_eq!(graph.rollback().unwrap(), COUNT);

    for i in 0..COUNT {
        assert_eq!(
            graph.read_array_element(array, i).unwrap(),
            GraphValue::Integer(i as i64),
            "array index {i}"
        );
    }

    assert_eq!(graph.depth(), 0);
    assert_eq!(graph.object_count(), 1);
}

#[test]
fn assessment_graph_nested_allocation_transfer_and_outer_rollback() {
    let graph = GraphAuthority::new();

    graph.begin().unwrap();
    let parent_record = graph.create_record().unwrap();

    graph.begin().unwrap();
    let child_array = graph.create_array(vec![GraphValue::Integer(7)]).unwrap();

    graph
        .set_field(parent_record, "child", GraphValue::Object(child_array))
        .unwrap();

    graph.commit().unwrap();

    assert_eq!(graph.depth(), 1);
    assert_eq!(graph.object_count(), 2);
    assert!(graph.contains_object(parent_record).unwrap());
    assert!(graph.contains_object(child_array).unwrap());

    assert_eq!(graph.rollback().unwrap(), 1);

    assert_eq!(graph.depth(), 0);
    assert_eq!(graph.object_count(), 0);
    assert!(!graph.contains_object(parent_record).unwrap());
    assert!(!graph.contains_object(child_array).unwrap());
}

#[test]
fn assessment_graph_reachability_chain_and_collection() {
    const COUNT: usize = 128;

    let graph = GraphAuthority::new();
    let nodes: Vec<_> = (0..COUNT).map(|_| graph.create_record().unwrap()).collect();

    graph.begin().unwrap();
    graph
        .bind(binding("chain_root"), GraphValue::Object(nodes[0]))
        .unwrap();

    for i in 0..(COUNT - 1) {
        graph
            .set_field(nodes[i], "next", GraphValue::Object(nodes[i + 1]))
            .unwrap();
    }

    graph.commit().unwrap();

    assert_eq!(graph.object_count(), COUNT);
    assert_eq!(graph.collect_garbage().unwrap(), 0);

    graph.begin().unwrap();
    graph.unbind(&binding("chain_root")).unwrap();
    graph.commit().unwrap();

    assert_eq!(graph.collect_garbage().unwrap(), COUNT);
    assert_eq!(graph.object_count(), 0);

    for id in nodes {
        assert!(!graph.contains_object(id).unwrap());
    }
}

#[cfg(feature = "test-hooks")]
#[test]
fn assessment_graph_retry_after_failure_preserves_allocation_until_complete() {
    let graph = GraphAuthority::new();
    let existing = graph.create_record().unwrap();

    graph.begin().unwrap();
    let created = graph.create_array(vec![GraphValue::Integer(5)]).unwrap();

    graph
        .bind(binding("temporary"), GraphValue::Object(created))
        .unwrap();

    graph
        .set_field(existing, "temporary", GraphValue::Object(created))
        .unwrap();

    assert_eq!(graph.object_count(), 2);

    assert_eq!(
        graph.rollback_with_failure_after(0),
        Err(GraphError::InjectedFailure)
    );

    assert_eq!(graph.depth(), 1);
    assert_eq!(graph.object_count(), 2);
    assert_eq!(
        graph.read_binding(&binding("temporary")),
        Err(GraphError::RollbackPending)
    );

    assert_eq!(graph.rollback().unwrap(), 2);

    assert_eq!(graph.depth(), 0);
    assert_eq!(graph.object_count(), 1);
    assert_eq!(graph.read_binding(&binding("temporary")).unwrap(), None);
    assert_eq!(graph.read_field(existing, "temporary").unwrap(), None);
    assert!(!graph.contains_object(created).unwrap());
    assert!(graph.contains_object(existing).unwrap());
}

#[test]
fn assessment_timing_recovery_512_targets_seven_samples() {
    const COUNT: usize = 512;
    const SAMPLES: usize = 7;

    let mut durations = Vec::with_capacity(SAMPLES);

    for sample in 0..SAMPLES {
        let (authority, targets) = seed_recovery(COUNT);

        let started = Instant::now();

        authority.begin().unwrap();

        for (i, target) in targets.iter().enumerate() {
            authority
                .write(target.clone(), 900_000 + sample as i64 + i as i64)
                .unwrap();
        }

        assert_eq!(authority.rollback().unwrap(), COUNT);

        let elapsed = started.elapsed();
        durations.push(elapsed);

        for (i, target) in targets.iter().enumerate() {
            assert_eq!(authority.read(target).unwrap(), Some(i as i64));
        }
    }

    let min = *durations.iter().min().unwrap();
    let max = *durations.iter().max().unwrap();
    let med = median(durations);

    eprintln!(
        "V2_METRIC recovery_targets={} samples={} median_us={} min_us={} max_us={}",
        COUNT,
        SAMPLES,
        med.as_micros(),
        min.as_micros(),
        max.as_micros()
    );
}

#[test]
fn assessment_timing_graph_128_elements_seven_samples() {
    const COUNT: usize = 128;
    const SAMPLES: usize = 7;

    let mut durations = Vec::with_capacity(SAMPLES);

    for sample in 0..SAMPLES {
        let graph = GraphAuthority::new();
        let initial: Vec<_> = (0..COUNT).map(|i| GraphValue::Integer(i as i64)).collect();
        let array = graph.create_array(initial).unwrap();

        let started = Instant::now();

        graph.begin().unwrap();

        for i in 0..COUNT {
            graph
                .set_array_element(
                    array,
                    i,
                    GraphValue::Integer(700_000 + sample as i64 + i as i64),
                )
                .unwrap();
        }

        assert_eq!(graph.rollback().unwrap(), COUNT);

        let elapsed = started.elapsed();
        durations.push(elapsed);

        for i in 0..COUNT {
            assert_eq!(
                graph.read_array_element(array, i).unwrap(),
                GraphValue::Integer(i as i64)
            );
        }
    }

    let min = *durations.iter().min().unwrap();
    let max = *durations.iter().max().unwrap();
    let med = median(durations);

    eprintln!(
        "V2_METRIC graph_array_elements={} samples={} median_us={} min_us={} max_us={}",
        COUNT,
        SAMPLES,
        med.as_micros(),
        min.as_micros(),
        max.as_micros()
    );
}

#[cfg(test)]
mod commit_merge_benchmark_assessment {
    use super::*;
    use std::collections::BTreeMap;
    use std::hint::black_box;
    use std::time::{Duration, Instant};

    #[derive(Clone)]
    struct BenchLayer {
        before: BTreeMap<MutationTarget, Option<GraphValue>>,
        allocations: Vec<u64>,
    }

    fn make_snapshot_layers(count: usize) -> (BenchLayer, BenchLayer) {
        let mut parent = BTreeMap::new();
        let mut child = BTreeMap::new();

        for i in 0..count {
            parent.insert(
                binding(&format!("snapshot_{i}")),
                Some(GraphValue::Integer(i as i64)),
            );
        }

        // Half of the child's keys overlap with the parent.
        // The other half are new targets.
        for i in (count / 2)..(count + count / 2) {
            child.insert(
                binding(&format!("snapshot_{i}")),
                Some(GraphValue::Integer((i as i64) + 100)),
            );
        }

        (
            BenchLayer {
                before: parent,
                allocations: Vec::new(),
            },
            BenchLayer {
                before: child,
                allocations: Vec::new(),
            },
        )
    }

    fn make_allocation_layers(count: usize) -> (BenchLayer, BenchLayer) {
        (
            BenchLayer {
                before: BTreeMap::new(),
                allocations: (0..count as u64).collect(),
            },
            BenchLayer {
                before: BTreeMap::new(),
                // IDs are disjoint, as they are for separately allocated objects.
                allocations: (count as u64..(count as u64 * 2)).collect(),
            },
        )
    }

    // Baseline: the previous implementation moved child entries into parent.
    fn baseline_merge(mut parent: BenchLayer, child: BenchLayer) -> BenchLayer {
        for (target, before) in child.before {
            parent.before.entry(target).or_insert(before);
        }
        parent.allocations.extend(child.allocations);
        parent
    }

    // Candidate: the current staged merge clones both layers and checks
    // allocation IDs before appending them.

    fn merge_sorted_unique_bench<T: Copy + Ord>(parent: &mut Vec<T>, child: &[T]) {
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

    // Candidate: borrow the original inputs and clone each layer exactly
    // once inside the timed region, matching the staged commit strategy.
    fn staged_merge(parent: &BenchLayer, child: &BenchLayer) -> BenchLayer {
        let child = child.clone();
        let mut merged_parent = parent.clone();

        for (target, before) in &child.before {
            merged_parent
                .before
                .entry(target.clone())
                .or_insert_with(|| before.clone());
        }

        merge_sorted_unique_bench(&mut merged_parent.allocations, &child.allocations);

        merged_parent
    }

    fn median(mut samples: Vec<Duration>) -> Duration {
        samples.sort_unstable();
        samples[samples.len() / 2]
    }

    fn measure_snapshot_merge(count: usize, repeats: usize) {
        let mut baseline_samples = Vec::with_capacity(repeats);
        let mut staged_samples = Vec::with_capacity(repeats);

        for _ in 0..repeats {
            let (parent, child) = make_snapshot_layers(count);
            let started = Instant::now();
            let result = black_box(baseline_merge(black_box(parent), black_box(child)));
            let elapsed = started.elapsed();
            baseline_samples.push(elapsed);
            drop(result);

            let (parent, child) = make_snapshot_layers(count);
            let started = Instant::now();
            let result = black_box(staged_merge(black_box(&parent), black_box(&child)));
            let elapsed = started.elapsed();
            staged_samples.push(elapsed);
            drop(result);
        }

        println!(
            "SNAPSHOTS count={count} overlap={} repeats={repeats} baseline_median_us={} staged_median_us={} baseline_min_us={} baseline_max_us={} staged_min_us={} staged_max_us={}",
            count / 2,
            median(baseline_samples.clone()).as_micros(),
            median(staged_samples.clone()).as_micros(),
            baseline_samples.iter().min().unwrap().as_micros(),
            baseline_samples.iter().max().unwrap().as_micros(),
            staged_samples.iter().min().unwrap().as_micros(),
            staged_samples.iter().max().unwrap().as_micros(),
        );
    }

    fn measure_allocation_merge(count: usize, repeats: usize) {
        let mut baseline_samples = Vec::with_capacity(repeats);
        let mut staged_samples = Vec::with_capacity(repeats);

        for _ in 0..repeats {
            let (parent, child) = make_allocation_layers(count);
            let started = Instant::now();
            let result = black_box(baseline_merge(black_box(parent), black_box(child)));
            let elapsed = started.elapsed();
            baseline_samples.push(elapsed);
            drop(result);

            let (parent, child) = make_allocation_layers(count);
            let started = Instant::now();
            let result = black_box(staged_merge(black_box(&parent), black_box(&child)));
            let elapsed = started.elapsed();
            staged_samples.push(elapsed);
            drop(result);
        }

        println!(
            "ALLOCATIONS count_per_layer={count} repeats={repeats} baseline_median_us={} staged_median_us={} baseline_min_us={} baseline_max_us={} staged_min_us={} staged_max_us={}",
            median(baseline_samples.clone()).as_micros(),
            median(staged_samples.clone()).as_micros(),
            baseline_samples.iter().min().unwrap().as_micros(),
            baseline_samples.iter().max().unwrap().as_micros(),
            staged_samples.iter().min().unwrap().as_micros(),
            staged_samples.iter().max().unwrap().as_micros(),
        );
    }

    #[test]
    fn assessment_commit_merge_baseline_vs_staged() {
        const REPEATS: usize = 7;

        println!("===== SNAPSHOT MERGE: baseline vs staged =====");
        for count in [100, 1_000, 10_000, 50_000] {
            measure_snapshot_merge(count, REPEATS);
        }

        println!("===== ALLOCATION MERGE: baseline vs staged =====");
        for count in [100, 500, 1_000, 2_000] {
            measure_allocation_merge(count, REPEATS);
        }
    }
}

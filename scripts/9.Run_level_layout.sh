#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
work=$PWD/CppTrader/temp/level-layout
input=$PWD/CppTrader/tools/itch/sample.itch
results=${1:?Specify a new output directory}
export LC_ALL=C

test "$(cat /sys/devices/system/cpu/isolated)" = 1
test "$(cat /sys/devices/system/cpu/nohz_full)" = 1
for limit in min max; do
    test "$(cat "/sys/devices/system/cpu/cpu1/cpufreq/scaling_${limit}_freq")" = 3300000
done
mkdir -- "$results"
{
    uname -r
    cat /proc/cmdline
    cat /sys/devices/system/cpu/cpu1/cpufreq/{scaling_min_freq,scaling_max_freq,scaling_governor,energy_performance_preference}
    sysctl kernel.perf_event_paranoid
    perf --version
    clang_build/bin/clang++ --version
} > "$results/environment.txt"

cat "$input" >/dev/null
for variant in baseline aligned; do
    ctest --test-dir "$work/$variant" --no-tests=error --output-on-failure > "$results/tests-$variant.txt"
    for benchmark in market_manager market_manager_optimized market_manager_optimized_aggressive; do
        taskset -c 1 "$work/$variant/cpptrader-performance-$benchmark" < "$input" \
            > "$results/smoke-$variant-$benchmark.txt"
    done
done
for variant in checkpoints checkpoints-aligned; do
    taskset -c 1 "$work/$variant/cpptrader-performance-market_manager" < "$input" \
        | sed -nE 's/^ITCH processing\.\.\.//; /^(checkpoint|book|level|order) /p' \
        > "$results/$variant.txt"
done
test "$(grep -c '^checkpoint ' "$results/checkpoints.txt")" = 7
cmp "$results/checkpoints.txt" "$results/checkpoints-aligned.txt"

for variant in baseline aligned; do
    for run in 1 2 3; do
        taskset -c 1 "$work/$variant/cpptrader-performance-market_manager" < "$input" >/dev/null
    done
done
events=cpu_core/cycles/u,cpu_core/ref-cycles/u,cpu_core/mem_load_retired.l3_miss/u,cpu_core/dtlb_load_misses.walk_completed/u
for n in {1..100}; do
    variants=(baseline aligned)
    if (( n % 2 == 0 )); then
        variants=(aligned baseline)
    fi
    for variant in "${variants[@]}"; do
        stem="$results/$variant-$n"
        taskset -c 1 perf stat --no-big-num -x ';' -e "$events" -o "$stem.perf" -- \
            "$work/$variant/cpptrader-performance-market_manager" < "$input" > "$stem.bench"
    done
done

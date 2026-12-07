#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C
cd "$(dirname "$0")/../.."
work=${1:?Supply the absolute directory produced by build.sh}
out=${2:?Supply a new absolute results directory}
input=$PWD/CppTrader/tools/itch/sample.itch
name=cpptrader-performance-market_manager
mkdir "$out"
check_host() {
    for knob in isolated nohz_full; do test "$(cat /sys/devices/system/cpu/$knob)" = 1; done
    for limit in min max; do
        test "$(cat /sys/devices/system/cpu/cpu1/cpufreq/scaling_${limit}_freq)" = 3300000
    done
}
check_host
{
    date -Iseconds
    cat /proc/cmdline
    uname -r
    cat /sys/devices/system/cpu/cpu1/cpufreq/{scaling_min_freq,scaling_max_freq,energy_performance_preference}
    sysctl kernel.perf_event_paranoid
    perf --version
    clang_build/bin/clang++ --version
} > "$out/environment.txt"
cat "$input" >/dev/null
for variant in baseline reorder split; do
    for suffix in '' _optimized _optimized_aggressive; do
        taskset -c 1 "$work/$variant/$name$suffix" < "$input" > "$out/$variant-smoke$suffix.txt"
        grep -Fxq 'Errors: 0' "$out/$variant-smoke$suffix.txt"
    done
    taskset -c 1 "$work/$variant/${name}_diagnostic" < "$input" \
        > "$out/$variant-diagnostic.txt" 2> "$out/$variant-live.txt"
    sed -nE 's/^ITCH processing\.\.\.//; /^(checkpoint|book|level|order) /p' \
        "$out/$variant-diagnostic.txt" > "$out/$variant-books.txt"
    test "$(grep -c '^checkpoint ' "$out/$variant-books.txt")" -eq 7
    cmp "$out/baseline-books.txt" "$out/$variant-books.txt"
    gdb -nx -batch -ex 'ptype /o CppTrader::Matching::Order' -ex 'ptype /o CppTrader::Matching::OrderNode' \
        "$work/$variant/$name" > "$out/$variant-layout.txt"
    for warmup in 1 2 3; do taskset -c 1 "$work/$variant/$name" < "$input" >/dev/null; done
done
events=cpu_core/cycles/u,cpu_core/ref-cycles/u,cpu_core/mem_load_retired.l3_miss/u,cpu_core/dtlb_load_misses.walk_completed/u
orders=('baseline reorder split' 'reorder split baseline' 'split baseline reorder'
        'split reorder baseline' 'reorder baseline split' 'baseline split reorder')
for series in 1 2; do
    mkdir "$out/series-$series"
    for n in {1..102}; do
        index=$(((n-1)%6))
        if ((series == 2)); then index=$((5-index)); fi
        for variant in ${orders[index]}; do
            stem="$out/series-$series/$variant-$n"
            taskset -c 1 perf stat -x ';' --no-big-num -e "$events" -o "$stem.perf" -- \
                "$work/$variant/$name" < "$input" > "$stem.bench"
        done
    done
    check_host
done

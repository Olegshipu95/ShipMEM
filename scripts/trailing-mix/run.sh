#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C
cd "$(dirname "$0")/../.."
work=${1:?Supply the absolute directory produced by build.sh}
out=${2:?Supply a new absolute results directory}
shift 2
mixes=("$@")
if (( ${#mixes[@]} == 0 )); then mixes=(0 1 2 5 10 20 50 100); fi
input=$PWD/CppTrader/tools/itch/sample.itch
check_host() {
    for knob in isolated nohz_full; do test "$(cat /sys/devices/system/cpu/$knob)" = 1; done
    for limit in min max; do
        test "$(cat /sys/devices/system/cpu/cpu1/cpufreq/scaling_${limit}_freq)" = 3300000
    done
}
check_host
mkdir "$out"
printf '%s\n' "${mixes[@]}" > "$out/mixes.txt"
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
for pct in "${mixes[@]}"; do
    for variant in baseline split; do
        stem="$out/$variant-$pct"
        taskset -c 1 "$work/$variant/probe" --percent "$pct" < "$input" 2> "$stem.pages" \
            | sed -nE 's/^ITCH processing\.\.\.//; /^(snapshot|book|level|order) /p' | gzip -n -1 > "$stem.books.gz"
        test "$(grep -c '^footprint ' "$stem.pages")" = 7
    done
    cmp "$out/baseline-$pct.books.gz" "$out/split-$pct.books.gz"
    taskset -c 1 "$work/counted/bench" --percent "$pct" < "$input" > "$out/counted-$pct.bench" 2> "$out/counted-$pct.log"
    for n in 1 2 3; do
        for variant in baseline split; do
            taskset -c 1 "$work/$variant/bench" --percent "$pct" < "$input" >/dev/null
        done
    done
done
events=cpu_core/cycles/u,cpu_core/ref-cycles/u,cpu_core/mem_load_retired.l3_miss/u,cpu_core/dtlb_load_misses.walk_completed/u
for series in 1 2; do
    dest="$out/series-$series"
    mkdir "$dest"
    for n in {1..64}; do
        for (( j=0; j<${#mixes[@]}; ++j )); do
            index=$(((n-1+j) % ${#mixes[@]}))
            if (( series == 2 )); then index=$(( ${#mixes[@]} - 1 - index )); fi
            pct=${mixes[index]}
            variants=(baseline split)
            if (( (n + index + series) % 2 )); then variants=(split baseline); fi
            for variant in "${variants[@]}"; do
                stem="$dest/$pct-$n-$variant"
                taskset -c 1 perf stat -x ';' --no-big-num -e "$events" -o "$stem.perf" -- \
                    "$work/$variant/bench" --percent "$pct" < "$input" > "$stem.bench"
            done
        done
    done
    check_host
done

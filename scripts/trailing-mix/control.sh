#!/usr/bin/env bash
# Compare the two original binaries and the zero-trailing mix on the same boot.
set -euo pipefail
export LC_ALL=C
cd "$(dirname "$0")/../.."
original=${1:?Original order-layout experiment directory}
mixed=${2:?Directory produced by trailing-mix/build.sh}
out=${3:?New directory for control runs}
mkdir "$out"
input=$PWD/CppTrader/tools/itch/sample.itch
for knob in isolated nohz_full; do test "$(cat /sys/devices/system/cpu/$knob)" = 1; done
for limit in min max; do test "$(cat /sys/devices/system/cpu/cpu1/cpufreq/scaling_${limit}_freq)" = 3300000; done
cat "$input" >/dev/null
for (( n=-2; n<=64; ++n )); do
    drivers=(original mixed)
    if (( n % 4 >= 2 )); then drivers=(mixed original); fi
    for driver in "${drivers[@]}"; do
        variants=(baseline split)
        if (( n % 2 )); then variants=(split baseline); fi
        for variant in "${variants[@]}"; do
            cmd=("$original/$variant/cpptrader-performance-market_manager")
            if [[ $driver == mixed ]]; then cmd=("$mixed/$variant/bench" --percent 0); fi
            if (( n <= 0 )); then taskset -c 1 "${cmd[@]}" < "$input" >/dev/null; continue; fi
            stem="$out/$driver-$n-$variant"
            taskset -c 1 perf stat -x ';' --no-big-num -e cpu_core/cycles/u -o "$stem.perf" -- \
                "${cmd[@]}" < "$input" > "$stem.bench"
        done
    done
done

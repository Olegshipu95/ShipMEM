#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C
cd "$(dirname "$0")/../.."
work=${1:?Supply the absolute directory produced by build.sh}
out=${2:?Supply a new profile directory}
mkdir "$out"
bin=$work/trace/cpptrader-performance-market_manager
input=$PWD/CppTrader/tools/itch/sample.itch
cat "$input" >/dev/null
for n in 1 2 3; do taskset -c 1 "$work/baseline/cpptrader-performance-market_manager" < "$input" >/dev/null; done
objdump -d -C -M intel "$bin" > "$out/assembly.txt"
for n in 1 2 3 4 5; do
    stem=$out/run-$n
    taskset -c 0 perf mem -t load record -U --ldlat 5 -c 257 --clockid mono \
        --sample-cpu -o "$stem.data" -- taskset -c 1 bash -c 'exec "$1" 2>"$2"' \
        bash "$bin" "$stem.csv" < "$input" > "$stem.bench" 2> "$stem.record"
    perf script -G --ns -i "$stem.data" -F cpu,time,event,ip,sym,dso,dsoff,addr > "$stem.flat"
    perf evlist -v -i "$stem.data" > "$stem.evlist"
    perf report --stdio --header-only -i "$stem.data" > "$stem.header"
    perf script -D -i "$stem.data" | awk '/PERF_RECORD_LOST(_SAMPLES)?[ :]/' > "$stem.lost"
done

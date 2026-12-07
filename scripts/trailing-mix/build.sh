#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
root=$PWD
work=${1:?Supply new absolute work directory}
mkdir "$work"
src="$work/source"
rsync -a --exclude=.git --exclude=/temp --exclude=/bin --exclude=/tools CppTrader/ "$src/"
ln -s "$root/CppTrader/tools" "$work/tools"
patch -s -d "$src" -p1 < scripts/trailing-mix/benchmark.patch
cp scripts/trailing-mix/snapshots.h "$src/performance/"
printf '#define MIX_DIAGNOSTIC\n#include "market_manager.cpp"\n' > "$src/performance/mix_probe.cpp"
cmake -S "$src" -B "$work/build" -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_C_COMPILER="$root/clang_build/bin/clang" -DCMAKE_CXX_COMPILER="$root/clang_build/bin/clang++" \
    -DCMAKE_C_FLAGS_RELEASE='-O3 -DNDEBUG -g' -DCMAKE_CXX_FLAGS_RELEASE='-O3 -DNDEBUG -g' \
    -DCMAKE_CXX_FLAGS="-isystem $root/libc_install/include/c++/v1" \
    -DCMAKE_EXE_LINKER_FLAGS="-L$root/libc_install/lib -Wl,--disable-new-dtags,-rpath,$root/libc_install/lib"
for variant in baseline split counted; do
    mkdir "$work/$variant"
    targets=(cpptrader-performance-market_manager cpptrader-performance-mix_probe cpptrader-tests)
    if [[ $variant == split ]]; then
        patch -s -d "$src" -p1 < scripts/order-layout/split.patch
    elif [[ $variant == counted ]]; then
        patch -s -d "$src" -p1 < scripts/trailing-mix/count.patch
        printf '\ntarget_compile_definitions(cpptrader PUBLIC MIX_COUNT)\n' >> "$src/CMakeLists.txt"
        targets=(cpptrader-performance-market_manager)
    fi
    cmake --build "$work/build" --parallel "${JOBS:-8}" --target "${targets[@]}"
    cp "$work/build/cpptrader-performance-market_manager" "$work/$variant/bench"
    if [[ $variant != counted ]]; then
        cp "$work/build/cpptrader-performance-mix_probe" "$work/$variant/probe"
        ctest --test-dir "$work/build" --no-tests=error -V > "$work/$variant/tests.txt"
    fi
done

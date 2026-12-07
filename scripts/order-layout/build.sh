#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
root=$PWD
work=${1:?Supply a new absolute experiment directory under CppTrader/temp}
mkdir "$work"
src="$work/source"
rsync -a --exclude=.git --exclude=/temp --exclude=/bin --exclude=/tools CppTrader/ "$src/"
ln -s "$root/CppTrader/tools" "$work/tools"
patch -s -d "$src" -p1 < scripts/level-layout/cpptrader.patch
patch -s -d "$src" -p1 < scripts/order-layout/diagnostic.patch
cat > "$src/performance/market_manager_diagnostic.cpp" <<'CPP'
#define SHIPMEM_CHECKPOINTS
#include "market_manager.cpp"
CPP
cmake -S "$src" -B "$work/build" -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_C_COMPILER="$root/clang_build/bin/clang" \
    -DCMAKE_CXX_COMPILER="$root/clang_build/bin/clang++" \
    -DCMAKE_C_FLAGS_RELEASE='-O3 -DNDEBUG -g' -DCMAKE_CXX_FLAGS_RELEASE='-O3 -DNDEBUG -g' \
    -DCMAKE_CXX_FLAGS="-isystem $root/libc_install/include/c++/v1" \
    -DCMAKE_EXE_LINKER_FLAGS="-L$root/libc_install/lib -Wl,--disable-new-dtags,-rpath,$root/libc_install/lib"
targets=(cpptrader-tests cpptrader-performance-market_manager cpptrader-performance-market_manager_diagnostic
    cpptrader-performance-market_manager_optimized cpptrader-performance-market_manager_optimized_aggressive)
for variant in baseline split reorder trace; do
    if [[ $variant == split ]]; then
        patch -s -d "$src" -p1 < scripts/order-layout/split.patch
    elif [[ $variant == reorder ]]; then
        patch -s -R -d "$src" -p1 < scripts/order-layout/split.patch
        patch -s -d "$src" -p1 < scripts/order-layout/reorder.patch
    elif [[ $variant == trace ]]; then
        patch -s -R -d "$src" -p1 < scripts/order-layout/reorder.patch
        patch -s -d "$src" -p1 < scripts/order-layout/lifetime.patch
        targets=(cpptrader-performance-market_manager)
    fi
    cmake --build "$work/build" --parallel "${JOBS:-8}" --target "${targets[@]}"
    mkdir "$work/$variant"
    for target in "${targets[@]}"; do
        cp "$work/build/$target" "$work/$variant/"
    done
    if [[ $variant == trace ]]; then continue; fi
    ctest --test-dir "$work/build" --no-tests=error -V > "$work/$variant/tests.txt"
done

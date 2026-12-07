#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
root=$PWD
work=$root/CppTrader/temp/level-layout
source_copy=$work/source
mkdir -p "$work"
if [[ ! -e $work/tools ]]; then
    ln -s "$root/CppTrader/tools" "$work/tools"
fi
if [[ ! -d $source_copy ]]; then
    rsync -a --exclude=.git --exclude=/temp --exclude=/bin --exclude=/tools \
        CppTrader/ "$source_copy/"
    patch -d "$source_copy" -p1 < scripts/level-layout/cpptrader.patch
fi

for variant in "$@"; do
    case $variant in
        baseline) flags=();;
        aligned) flags=(-DSHIPMEM_ALIGN_LEVEL);;
        trace) flags=(-DSHIPMEM_TRACE);;
        trace-aligned) flags=(-DSHIPMEM_TRACE -DSHIPMEM_ALIGN_LEVEL);;
        checkpoints) flags=(-DSHIPMEM_CHECKPOINTS);;
        checkpoints-aligned) flags=(-DSHIPMEM_CHECKPOINTS -DSHIPMEM_ALIGN_LEVEL);;
        *) printf 'Unknown build variant: %s\n' "$variant" >&2; exit 2;;
    esac
    targets=(cpptrader-performance-market_manager)
    if [[ $variant == baseline || $variant == aligned ]]; then
        targets+=(cpptrader-tests cpptrader-performance-market_manager_optimized
            cpptrader-performance-market_manager_optimized_aggressive)
    fi
    cmake -S "$source_copy" -B "$work/$variant" -G 'Unix Makefiles' \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_C_COMPILER="$root/clang_build/bin/clang" \
        -DCMAKE_CXX_COMPILER="$root/clang_build/bin/clang++" \
        -DCMAKE_C_FLAGS_RELEASE='-O3 -DNDEBUG -g' \
        -DCMAKE_CXX_FLAGS_RELEASE='-O3 -DNDEBUG -g' \
        -DCMAKE_CXX_FLAGS="-isystem $root/libc_install/include/c++/v1 ${flags[*]}" \
        -DCMAKE_EXE_LINKER_FLAGS="-L$root/libc_install/lib -Wl,--disable-new-dtags,-rpath,$root/libc_install/lib"
    cmake --build "$work/$variant" --parallel "${JOBS:-8}" --target "${targets[@]}"
done

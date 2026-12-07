"""Summarize LevelNode traces and paired CppTrader benchmarks."""

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
import csv
from itertools import combinations
from pathlib import Path
import re
from statistics import median, quantiles


FIELDS = {
    "Type": (0, 1),
    "Price": (8, 8),
    "TotalVolume": (16, 8),
    "HiddenVolume": (24, 8),
    "VisibleVolume": (32, 8),
    "Orders": (40, 8),
    "size": (80, 8),
    "front": (88, 8),
    "back": (96, 8),
}
LINE = 64
PAGE = 4096
EVENTS = (
    "cpu_core/cycles/u",
    "cpu_core/ref-cycles/u",
    "cpu_core/mem_load_retired.l3_miss/u",
    "cpu_core/dtlb_load_misses.walk_completed/u",
)
EXPECTED = {"Errors: 0", "Total ITCH messages: 1563071", "Total market updates: 254853"}


def blocks(base, ranges, size):
    result = set()
    for offset, width in ranges:
        result.update(range((base + offset) // size, (base + offset + width - 1) // size + 1))
    return result


def trace(path):
    layouts = Counter()
    pairs = Counter()
    colocated = Counter()
    simultaneous_pages = Counter()
    pool_objects = Counter()
    pool_pages = set()
    live = {}
    last_stamp = 0
    peak = 0
    operations = 0
    for kind, *row in csv.reader(path.open()):
        if kind in {"create", "release"}:
            stamp, address, size = int(row[0]), int(row[1], 16), int(row[2])
            assert stamp >= last_stamp
            last_stamp = stamp
            if kind == "create":
                assert address not in live
                live[address] = size
                peak = max(peak, len(live))
                pool_objects[size, address % LINE] += 1
                pool_pages.update(blocks(address, [(0, size)], PAGE))
            else:
                assert live.pop(address) == size
            continue

        assert kind in {"add", "delete"}, kind
        level, order, prev, following = (0 if v == "(nil)" else int(v, 16) for v in row[:4])
        front, back, level_change = map(int, row[4:])
        assert level in live
        operations += 1
        names = set(FIELDS) - {"front", "back"}
        # push_back reads both ends even when it writes only the back.
        if kind == "add" or front:
            names.add("front")
        if kind == "add" or back:
            names.add("back")
        for first, second in combinations(sorted(names), 2):
            key = kind, first, second
            pairs[key] += 1
            for placement, base in (("current", level), ("aligned", 0)):
                if blocks(base, [FIELDS[first]], LINE) & blocks(base, [FIELDS[second]], LINE):
                    colocated[placement, kind] += 1
        ranges = [FIELDS[name] for name in names] + [(0, 48)]
        original = len(blocks(level, ranges, LINE))
        aligned = len(blocks(0, ranges, LINE))
        layouts[kind, level_change, level % LINE, front, back, original, aligned] += 1
        # Page footprint of these direct accesses, plus touched linkage in neighbors.
        pages = blocks(level, ranges, PAGE)
        if kind == "delete":
            pages.update(blocks(order, [(96, 24)], PAGE))
            if prev:
                pages.update(blocks(prev, [(96, 8)], PAGE))
            if following:
                pages.update(blocks(following, [(104, 8)], PAGE))
        simultaneous_pages[kind, level_change, len(pages)] += 1

    assert not live, f"{len(live)} unclosed object lifetimes"
    print("operations", operations, "created", sorted(pool_objects.items()),
          "peak live", peak, "pages touched by live-region ranges", len(pool_pages))
    print("op,level_added_or_removed,base_mod_64,front,back,lines_if_original,lines_if_aligned,count")
    for group, n in sorted(layouts.items()):
        print(*group, n, sep=",")
    for kind in ("delete", "add"):
        for changed in (0, 1):
            counts = Counter()
            for (operation, branch, _, _, _, original, aligned), count in layouts.items():
                if operation == kind and branch == changed:
                    counts[original, aligned] += count
            print("transitions", kind, changed, sorted(counts.items()))
        print("affinity", kind, sorted((a, b, count) for (op, a, b), count in pairs.items()
                                      if op == kind))
    for kind in ("delete", "add"):
        total = sum(n for (operation, *_), n in pairs.items() if operation == kind)
        print("same-line field pairs", kind, colocated["current", kind],
              colocated["aligned", kind], "out of", total)
    print("operation page counts", sorted(simultaneous_pages.items()))


def compare_paths(directory):
    totals = Counter()
    for n in range(1, 6):
        flat = (directory / f"flat-{n:02}.txt").read_text().splitlines()
        stacks = (directory / f"stacks-{n:02}.txt").read_text().strip().split("\n\n")
        count = Counter()
        for line, stack in zip(flat, stacks, strict=True):
            if not line.startswith("[001]"):
                continue
            assert line.split()[1] in stack.splitlines()[0]
            assert "cpu_core/mem-loads," in line
            count["all"] += 1
            for name in ("MarketManager::DeleteOrder(", "OrderBook::DeleteOrder(",
                         "OrderBook::AddOrder(", ">::emplace_internal<"):
                count[name] += name in stack
            if line.endswith(("+0x28d03)", "+0x28d43)")) and "MarketManager::DeleteOrder(" in stack:
                count["two HashMap lookup loads"] += 1
        print(n, dict(count))
        totals.update(count)
    print("total", dict(totals))


def match_samples(flat, journal, instructions):
    lifetimes = defaultdict(list)
    active = {}
    with journal.open() as source:
        for kind, *row in csv.reader(source):
            if kind not in {"create", "release"}:
                continue
            stamp, base, size = int(row[0]), int(row[1], 16), int(row[2])
            if kind == "create":
                assert base not in active
                active[base] = (stamp, size)
            else:
                start, allocated = active.pop(base)
                assert allocated == size and start <= stamp
                lifetimes[base].append((start, stamp, size))
    assert not active
    starts = {base: [span[0] for span in spans] for base, spans in lifetimes.items()}
    offsets = {int(ip, 16): int(delta, 16) for ip, delta in
               (argument.split(":") for argument in instructions)}
    matching = Counter()
    seen = Counter()
    row_pattern = re.compile(
        r"^\[001\]\s+(\d+)\.(\d{9}): cpu_core/mem-loads,ldlat=\d+/P:\s+"
        r"([0-9a-f]+).*OrderBook::DeleteOrder\(.*\+0x([0-9a-f]+)\)$")
    with flat.open() as source:
        for line in source:
            match = row_pattern.match(line)
            if match is None:
                continue
            seconds, nanos, address, ip = match.groups()
            ip = int(ip, 16)
            if ip not in offsets:
                continue
            seen[ip] += 1
            timestamp = int(seconds) * 10**9 + int(nanos)
            base = int(address, 16) - offsets[ip]
            if base not in lifetimes:
                continue
            index = bisect_right(starts[base], timestamp) - 1
            if index >= 0:
                start, stop, size = lifetimes[base][index]
                if start <= timestamp < stop and offsets[ip] + 16 <= size:
                    matching[ip] += 1
    for ip, delta in offsets.items():
        fields = [name for name, (offset, width) in FIELDS.items()
                  if offset < delta + 16 and offset + width > delta]
        print(hex(ip), hex(delta), matching[ip], "/", seen[ip], ",".join(fields))


def distribution(values):
    q1, _, q3 = quantiles(values, n=4, method="inclusive")
    return f"{median(values):.6g} [{q1:.6g}; {q3:.6g}]"


def measure(path):
    results = {}
    for variant in ("baseline", "aligned"):
        rows = []
        for n in range(1, 101):
            stem = path / f"{variant}-{n}"
            bench = stem.with_suffix(".bench").read_text().splitlines()
            assert EXPECTED <= set(bench), stem
            counters = {}
            with stem.with_suffix(".perf").open() as source:
                for row in csv.reader(source, delimiter=";"):
                    if not row or row[0].startswith("#"):
                        continue
                    value, _, event, _, running, *_ = row
                    assert float(running) >= 99.99, (stem, event, running)
                    counters[event] = int(value)
            cycles, reference, l3, tlb = (counters[event] for event in EVENTS)
            throughput = next(int(line.split()[3]) / 1e6 for line in bench if line.startswith("Market update throughput:"))
            rows.append((cycles / 254853, l3 / 254853, tlb / 254853, throughput, cycles / reference))
        results[variant] = rows
    for name, baseline, aligned in zip(
        ("cycles/update", "L3 miss loads/update", "dTLB walks/update", "Mupdates/s", "cycles/ref-cycles"),
        zip(*results["baseline"]), zip(*results["aligned"]), strict=True,
    ):
        changes = [100 * (b / a - 1) for a, b in zip(baseline, aligned, strict=True)]
        print(name, distribution(baseline), distribution(aligned), distribution(changes),
              f"decreased {sum(change < 0 for change in changes)}/100")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="kind", required=True)
    for name in ("trace", "measure", "paths"):
        subparsers.add_parser(name).add_argument("path", type=Path)
    matcher = subparsers.add_parser("match")
    matcher.add_argument("flat", type=Path)
    matcher.add_argument("journal", type=Path)
    matcher.add_argument("instructions", nargs="+", help="IP offset : object-relative offset, both hex")
    args = parser.parse_args()
    if args.kind == "match":
        match_samples(args.flat, args.journal, args.instructions)
    else:
        {"trace": trace, "measure": measure, "paths": compare_paths}[args.kind](args.path)

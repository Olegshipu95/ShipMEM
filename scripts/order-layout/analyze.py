"""Reproduce the OrderNode layout model and the paired workload statistics."""
import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
import csv
from itertools import pairwise
from pathlib import Path
import re
from statistics import median, quantiles

VARIANTS = ('baseline', 'reorder', 'split')
EXPECTED = {'Errors: 0', 'Total ITCH messages: 1563071', 'Total market updates: 254853'}
EVENTS = ('cpu_core/cycles/u', 'cpu_core/ref-cycles/u', 'cpu_core/mem_load_retired.l3_miss/u',
          'cpu_core/dtlb_load_misses.walk_completed/u')
# The width of each field is in bytes. Layouts were checked through DWARF.
FIELDS = {'side': (13, 69, 1), 'price': (16, 72, 8), 'leaves': (48, 80, 8),
          'max': (64, 88, 8), 'next': (96, 96, 8), 'prev': (104, 104, 8),
          'level': (112, 112, 8), 'executed': (40, 16, 8), 'symbol': (8, 64, 4),
          'type': (12, 68, 1), 'id': (0, 56, 8)}


def line_count(base, names, variant):
    lines = set()
    for name in names:
        old, reordered, size = FIELDS[name]
        offset = reordered if variant == 'reorder' else old
        if variant == 'swap' and name in ('max', 'executed'):
            offset = 40 if name == 'max' else 64
        lines.update(range((base + offset) // 64, (base + offset + size - 1) // 64 + 1))
    return len(lines)


def model(old_journal, journal):
    operations = Counter()
    with old_journal.open() as stream:
        for row in csv.reader(stream):
            if row[0] in ('add', 'delete'):
                operations[row[0], int(row[2], 16) % 64, False] += 1
    with journal.open() as stream:
        for event, _, address, _, _, leaves, qty, _, _ in csv.reader(stream):
            if event in ('execute', 'execute-price', 'reduce'):
                operations[event, int(address, 16) % 64, int(qty) >= int(leaves)] += 1
    counts = defaultdict(Counter)
    for (event, base, full), n in operations.items():
        fields = ['side', 'leaves', 'max', 'level']
        if event in ('add', 'delete') or full:
            fields += ['next', 'prev']
        if event in ('add', 'execute'):
            fields.append('price')
        if event not in ('add', 'delete'):
            fields += ['symbol', 'type']
            if full:
                fields.append('id')
            if event.startswith('execute'):
                fields.append('executed')
        for window, names in [('volumes', ['leaves', 'max']), ('operation', fields)]:
            old = line_count(base, names, 'baseline')
            for variant in ('swap', 'reorder'):
                new = line_count(base, names, variant)
                counts[event, window, variant][old, new] += n
    for key, counts_i in sorted(counts.items()):
        total = sum(counts_i.values())
        fewer = sum(n for (old, new), n in counts_i.items() if new < old)
        equal = sum(n for (old, new), n in counts_i.items() if new == old)
        means = [sum(pair[i] * n for pair, n in counts_i.items()) / total for i in (0, 1)]
        print(*key, 'n', total, 'fewer/equal/more', fewer, equal, total - equal - fewer,
              'mean lines', *(round(mean, 3) for mean in means))



def sample_map(assembly):
    mapping = {}
    operation = None
    for line in assembly.splitlines():
        if re.match(r'^\w+ <', line):
            symbol = re.fullmatch(r'\w+ <CppTrader::Matching::OrderBook::(AddOrder|DeleteOrder)\(CppTrader::Matching::OrderNode\*\)>:', line)
            operation = symbol[1] if symbol else None
        if operation:
            reg = 'r15' if operation == 'AddOrder' else 'rdx'
            # Only loads (including the memory operand of sub) from the order pointer.
            load = re.search(r'^\s*([0-9a-f]+):.*\b(?:mov|sub)\s+\w+,QWORD PTR \['+reg+r'\+0x(30|40)\]$', line)
            if load:
                mapping[int(load[1], 16)] = (operation, int(load[2], 16))
    if len(mapping) != 8:
        raise ValueError('Inspect disassembly: the eight verified scalar loads have changed')
    return mapping


def samples(directory):
    mapping = sample_map((directory/'assembly.txt').read_text())
    seen, matched = Counter(), Counter()
    for i in range(1, 6):
        stem = directory / f'run-{i}'
        assert EXPECTED <= set(stem.with_suffix('.bench').read_text().splitlines())
        assert not stem.with_suffix('.lost').read_text().strip()
        live, lives, inserts = {}, defaultdict(list), Counter()
        peak = 0
        with stem.with_suffix('.csv').open() as stream:
            for event, ns, addr, typ, oid, leaves, qty, dist, step in csv.reader(stream):
                addr, ns = int(addr, 16), int(ns)
                if event == 'create':
                    assert addr not in live
                    live[addr] = ns
                    inserts[typ, dist, step] += 1
                    peak = max(peak, len(live))
                elif event == 'free':
                    start = live.pop(addr)
                    # ReplaceOrder may modify the public id during an allocation.
                    lives[addr].append((start, ns))
                else:
                    assert addr in live
        assert not live
        print('lifetimes', i, 'types/distance/step', inserts, 'peak', peak)
        for line in stem.with_suffix('.flat').read_text().splitlines():
            if not line.startswith('[001]') or 'cpu_core/mem-loads,ldlat=5/P:' not in line:
                continue
            offset = re.search(r'/cpptrader-performance-market_manager\+0x([0-9a-f]+)\)$', line)
            if not offset or int(offset[1], 16) not in mapping:
                continue
            op, delta = mapping[int(offset[1], 16)]
            columns = line.split()
            stamp = int(columns[1].rstrip(':').replace('.', ''))
            base = int(columns[3], 16) - delta
            seen[op, delta] += 1
            intervals = lives.get(base, [])
            n = bisect_right(intervals, (stamp, float('inf'))) - 1
            if n >= 0 and intervals[n][0] <= stamp < intervals[n][1] and delta + 8 <= 120:
                matched[op, delta] += 1
    for key in sorted(set(mapping.values())):
        print('matches', *key, matched[key], '/', seen[key])


def checkpoints(directory):
    for variant in VARIANTS:
        checkpoint_file = directory / f'{variant}-books.txt'
        with checkpoint_file.open() as stream:
            groups = {int(line.split()[1]): [] for line in stream if line.startswith('checkpoint ')}
        with (directory/f'{variant}-live.txt').open() as stream:
            for _, mark, oid, base, width, typ in map(str.split, stream):
                assert typ == '1'
                groups[int(mark)].append((int(base, 16), int(width)))
        for mark, nodes in sorted(groups.items()):
            pages = {p for base, size in nodes for p in range(base//4096, (base+size-1)//4096+1)}
            addresses = sorted(base for base, _ in nodes)
            stride = median(b-a for a, b in pairwise(addresses)) if len(addresses)>1 else None
            print('snapshot', variant, mark, len(nodes), 'pages', len(pages), 'median gap', stride)


def distribution(values):
    q1, _, q3 = quantiles(values, n=4, method='inclusive')
    return f'{median(values):.5f} [{q1:.5f}, {q3:.5f}]'


def reference_samples(directory):
    offsets = {0x2c47f, 0x2c489, 0x2c495, 0x2c499, 0x2c62b, 0x2c647, 0x2c653, 0x2c657}
    counts = Counter()
    total = 0
    for run in range(1, 6):
        lines = (directory / f'flat-{run:02d}.txt').read_text().splitlines()
        for line in lines:
            if not line.startswith('[001]') or 'cpu_core/mem-loads,ldlat=30/P:' not in line:
                continue
            total += 1
            module = re.search(r'/cpptrader-performance-market_manager\+0x([0-9a-f]+)\)$', line)
            if module and int(module[1], 16) in offsets:
                counts[int(module[1], 16)] += 1
    print('original profile on CPU 1', total, [(hex(ip), counts[ip]) for ip in sorted(offsets)])


def measurements(directory):
    for series in (1, 2):
        metrics = defaultdict(list)
        for n in range(1, 103):
            for variant in VARIANTS:
                stem = directory/f'series-{series}'/f'{variant}-{n}'
                lines = stem.with_suffix('.bench').read_text().splitlines()
                assert EXPECTED <= set(lines), stem
                counters = {}
                for row in csv.reader(stem.with_suffix('.perf').read_text().splitlines(), delimiter=';'):
                    if row and not row[0].startswith('#'):
                        assert float(row[4]) >= 99.99, (stem, row)
                        counters[row[2]] = int(row[0])
                cy, ref, l3, tlb = (counters[x] for x in EVENTS)
                rate = next(int(x.split()[3]) for x in lines if x.startswith('Market update throughput:'))
                metrics[variant].append((cy/254853, l3/254853, tlb/254853, rate/1e6, cy/ref))
        for index, name in enumerate(('cycles', 'L3', 'dTLB', 'Mupd/s', 'cycles/ref')):
            base = [r[index] for r in metrics['baseline']]
            print(series, name, 'baseline', distribution(base))
            for variant in VARIANTS[1:]:
                v = [r[index] for r in metrics[variant]]
                changes = [(b/a-1)*100 for a,b in zip(base,v,strict=True)]
                print(series, name, variant, distribution(v), 'paired %', distribution(changes),
                      'lower', sum(x < 0 for x in changes), '/102')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('old_profiles', type=Path)
    parser.add_argument('old_trace', type=Path)
    parser.add_argument('profiles', type=Path)
    parser.add_argument('results', type=Path)
    args = parser.parse_args()
    reference_samples(args.old_profiles)
    model(args.old_trace, args.profiles/'run-1.csv')
    samples(args.profiles)
    checkpoints(args.results)
    measurements(args.results)

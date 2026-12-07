"""Summarize within-pair changes for the trailing-order mix experiment."""
import argparse
import csv
from math import comb
from pathlib import Path
from statistics import median, quantiles

EVENTS = ('cpu_core/cycles/u', 'cpu_core/ref-cycles/u', 'cpu_core/mem_load_retired.l3_miss/u',
          'cpu_core/dtlb_load_misses.walk_completed/u')


def workload(path):
    values = {}
    for line in path.read_text().splitlines():
        if ': ' in line:
            key, raw = line.split(': ', 1)
            if raw and raw.split()[0].isdigit():
                values[key] = int(raw.split()[0])
    expected = {'Errors': 0, 'Final live': 0, 'Max orders': 56245, 'Total ITCH messages': 1563071,
                'Add order operations': 58915, 'Delete order operations': 58915, 'Execute order operations': 2435}
    for key, value in expected.items():
        if values.get(key) != value:
            raise ValueError(f'{path}: {key} {values.get(key)} != {value}')
    return values


def measured(path, reference):
    values = workload(path.with_suffix('.bench'))
    for key in ('Trailing adds', 'Total market updates', 'Update order operations'):
        if values[key] != reference[key]:
            raise ValueError(f'{path}: inconsistent {key}')
    counters = {}
    with path.with_suffix('.perf').open() as stream:
        for row in csv.reader(stream, delimiter=';'):
            if row and row[0] and not row[0].startswith('#'):
                if float(row[4]) < 99.99:
                    raise ValueError(f'{path}: multiplexed {row}')
                counters[row[2]] = int(row[0])
    cy, ref, l3, tlb = (counters[event] for event in EVENTS)
    updates = values['Total market updates']
    return {'cycles/update': cy/updates, 'L3/update': l3/updates, 'dTLB/update': tlb/updates,
            'msg/s': values['ITCH message throughput'], 'cycles/ref': cy/ref}


def bounds(values):
    # Distribution-free median interval under independent pairs, by binomial ranks.
    n = len(values)
    rank = max(k for k in range(1, n//2 + 1)
               if 2*sum(comb(n,j) for j in range(k))/2**n <= 0.05)
    ordered = sorted(values)
    return ordered[rank-1], ordered[-rank]


def run(directory):
    mixes = [int(x) for x in (directory/'mixes.txt').read_text().split()]
    for p in mixes:
        reference = workload(directory/f'counted-{p}.bench')
        adds = reference['Trailing adds']
        tag, fresh, copies = (directory/f'counted-{p}.log').read_text().split()
        if tag != 'cold' or (int(fresh), int(copies)) != (adds, 2*adds):
            raise ValueError(f'{p}: unexpected cold allocation counts')
        snapshots = {}
        for variant in ('baseline', 'split'):
            rows = [list(map(int, line.split()[1:])) for line in
                    (directory/f'{variant}-{p}.pages').read_text().splitlines()]
            if len(rows) != 7 or rows[-1][:3] != [1563071, 0, 0]:
                raise ValueError('incomplete snapshots')
            snapshots[variant] = {r[0]:r[1:] for r in rows}
        if [(k,v[:2]) for k,v in snapshots['baseline'].items()] != [(k,v[:2]) for k,v in snapshots['split'].items()]:
            raise ValueError(f'{p}: differing active orders')
        mark = 1250088
        live, active_trailing, base_hot, _, _ = snapshots['baseline'][mark]
        _, _, split_hot, cold, union = snapshots['split'][mark]
        print('mix', p, 'trailing adds', adds, 'real %', round(100*adds/58915,3),
              'updates', reference['Total market updates'], 'new/copy', fresh, copies,
              'snapshot live/trailing', live, active_trailing, 'pages base/split-hot/cold/union',
              base_hot, split_hot, cold, union)
        for series in (1, 2):
            rows = []
            folder = directory/f'series-{series}'
            for n in range(1,65):
                pair = [measured(folder/f'{p}-{n}-{v}', reference) for v in ('baseline', 'split')]
                rows.append(pair)
            for key in rows[0][0]:
                a, b = ([r[i][key] for r in rows] for i in (0,1))
                changes = [100*(y/x-1) for x,y in zip(a,b,strict=True)]
                q1, _, q3 = quantiles(changes, n=4, method='inclusive')
                lo, hi = bounds(changes)
                print(f'  {series} {key} {median(a):.4f} {median(b):.4f} '
                      f'delta {median(changes):+.3f} IQR [{q1:+.3f}, {q3:+.3f}] '
                      f'median CI [{lo:+.3f}, {hi:+.3f}] lower {sum(c<0 for c in changes)}/64')


def control(directory):
    for driver in ('original', 'mixed'):
        pairs = []
        for n in range(1, 65):
            values = []
            for v in ('baseline', 'split'):
                stem = directory/f'{driver}-{n}-{v}'
                lines = set(stem.with_suffix('.bench').read_text().splitlines())
                expected = {'Errors: 0', 'Total ITCH messages: 1563071', 'Total market updates: 254853',
                            'Max orders: 56245'}
                if not expected <= lines:
                    raise ValueError(f'{stem}: control workload changed')
                with stem.with_suffix('.perf').open() as stream:
                    row, = [r for r in csv.reader(stream, delimiter=';') if len(r) >= 5]
                if row[2] != EVENTS[0] or float(row[4]) < 99.99:
                    raise ValueError(f'{stem}: bad control event')
                values.append(int(row[0])/254853)
            pairs.append(values)
        base, split = zip(*pairs, strict=True)
        changes = [100*(b/a-1) for a,b in pairs]
        q1, _, q3 = quantiles(changes, n=4, method='inclusive')
        print(f'{driver} median cycles/update {median(base):.3f} {median(split):.3f} '
              f'paired {median(changes):+.3f}% IQR [{q1:+.3f}, {q3:+.3f}] '
              f'lower {sum(x < 0 for x in changes)}/64')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--control', action='store_true', help='summarize the zero-trailing driver comparison')
    args = parser.parse_args()
    if args.control:
        control(args.directory)
    else:
        run(args.directory)

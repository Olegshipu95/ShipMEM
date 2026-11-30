#!/usr/bin/env python3
"""Отобрать сэмплы чтений на пути MarketManager::DeleteOrder."""

import argparse
from pathlib import Path
import re


SAMPLE_HEADER = re.compile(
    r"\[001\]\s+(?P<time>\d+\.\d+):\s+cpu_core/mem-loads[^:\s]*:"
)
FLAT_SAMPLE = re.compile(
    r"^\s*" + SAMPLE_HEADER.pattern
    + r"\s+(?P<address>[0-9a-fA-F]+)\s+(?P<ip>[0-9a-fA-F]+)(?:\s|$)"
)


def read_delete_order_times(stack_file):
    timestamps = set()
    for block in re.split(r"\n[ \t]*\n", stack_file.read_text()):
        header, _, frames = block.partition("\n")
        sample = SAMPLE_HEADER.search(header)
        if sample is None or "MarketManager::DeleteOrder(" not in frames:
            continue

        timestamp = sample["time"]
        if timestamp in timestamps:
            raise ValueError(f"{stack_file}: повтор метки {timestamp}")
        timestamps.add(timestamp)
    return timestamps


def filter_loads(flat_file, timestamps):
    matched_times = set()
    loads = []
    for line in flat_file.read_text().splitlines():
        sample = FLAT_SAMPLE.match(line)
        if sample is None or sample["time"] not in timestamps:
            continue

        timestamp = sample["time"]
        if timestamp in matched_times:
            raise ValueError(f"{flat_file}: неоднозначная метка {timestamp}")
        matched_times.add(timestamp)

        if int(sample["address"], 16) and int(sample["ip"], 16):
            loads.append(line)

    missing = timestamps - matched_times
    if missing:
        raise ValueError(f"{flat_file}: нет строки для метки {min(missing)}")
    return loads


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile_dir", type=Path, help="каталог выгрузок одного прогона")
    directory = parser.parse_args().profile_dir

    try:
        timestamps = read_delete_order_times(directory / "samples-with-stacks.txt")
        loads = filter_loads(directory / "samples-flat.txt", timestamps)
        output_file = directory / "delete-order-loads.txt"
        output_file.write_text("".join(line + "\n" for line in loads))
    except (OSError, ValueError) as error:
        parser.exit(1, f"Ошибка: {error}\n")

    print(f"Сэмплов со стеком DeleteOrder: {len(timestamps)}")
    print(f"Сэмплов с ненулевыми IP и адресом данных: {len(loads)}")
    print(output_file)


if __name__ == "__main__":
    main()

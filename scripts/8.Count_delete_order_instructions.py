#!/usr/bin/env python3
"""Сгруппировать отобранные чтения по модулю и смещению инструкции."""

import argparse
from collections import Counter
from pathlib import Path
import re


MODULE_OFFSET = re.compile(r"\((?P<module>[^()]+)\+0x(?P<offset>[0-9a-fA-F]+)\)\s*$")


def count_instructions(loads_file):
    counts = Counter()
    unresolved = 0
    for line in loads_file.read_text().splitlines():
        if not line.strip():
            continue
        location = MODULE_OFFSET.search(line)
        if location is None:
            unresolved += 1
            continue

        module = location["module"]
        offset = int(location["offset"], 16)
        counts[module, offset] += 1
    return counts, unresolved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile_dir", type=Path, help="каталог выгрузок одного прогона")
    directory = parser.parse_args().profile_dir

    try:
        counts, unresolved = count_instructions(directory / "delete-order-loads.txt")
        output_file = directory / "delete-order-instruction-counts.txt"
        ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        with output_file.open("w") as output:
            for (module, offset), count in ranked:
                print(f"{count:>6} {module}+0x{offset:x}", file=output)
    except OSError as error:
        parser.exit(1, f"Ошибка: {error}\n")

    print(f"Учтено сэмплов: {sum(counts.values())}")
    print(f"Сэмплов без модуля или смещения: {unresolved}")
    print(output_file)


if __name__ == "__main__":
    main()

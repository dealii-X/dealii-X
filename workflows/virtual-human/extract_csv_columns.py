#!/usr/bin/env python3
"""Select, rename and scale CSV columns, optionally on an exact time window."""

import argparse
from bisect import bisect_left, bisect_right
import csv
import json
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile


def assignment(argument):
    source, separator, value = argument.partition("=")
    if not source or (separator and not value):
        raise argparse.ArgumentTypeError("expected COLUMN or COLUMN=VALUE")
    return source, value if separator else source


def finite_number(value):
    number = float(value)
    if not isfinite(number):
        raise ValueError(f"expected a finite number, got {value!r}")
    return number


def setting(path, key):
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    for member in key.split("."):
        if not isinstance(value, dict) or member not in value:
            raise ValueError(f"{path}: missing numeric setting {key}")
        value = value[member]
    if isinstance(value, dict):
        value = value.get("value")
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError(f"{path}: invalid numeric setting {key}")
    return finite_number(value)


def read_selected(source, columns):
    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = next(reader, [])
        if not header or len(set(header)) != len(header):
            raise ValueError("CSV needs a header with unique column names")
        missing = columns - set(header)
        if missing:
            raise ValueError(f"missing CSV columns: {', '.join(sorted(missing))}")
        positions = {name: index for index, name in enumerate(header) if name in columns}
        for row in reader:
            if len(row) != len(header):
                raise ValueError(f"CSV line {reader.line_num} has {len(row)} fields, expected {len(header)}")
            yield {name: row[index] for name, index in positions.items()}


def window_records(records, names, time_column, start, end, rebase_time):
    samples = [tuple(finite_number(record[name]) for name in names) for record in records]
    time_index = names.index(time_column)
    times = [sample[time_index] for sample in samples]
    if len(times) < 2 or any(left >= right for left, right in zip(times, times[1:])):
        raise ValueError("time column needs at least two strictly increasing samples")
    if not times[0] <= start < end <= times[-1]:
        raise ValueError(f"window must be increasing and inside [{times[0]}, {times[-1]}]")

    def boundary(time):
        index = bisect_left(times, time)
        if times[index] == time:
            return samples[index]
        fraction = (time - times[index - 1]) / (times[index] - times[index - 1])
        values = [left * (1 - fraction) + right * fraction
                  for left, right in zip(samples[index - 1], samples[index])]
        values[time_index] = time
        return values

    selected = [
        boundary(start),
        *samples[bisect_right(times, start):bisect_left(times, end)],
        boundary(end),
    ]
    for sample in selected:
        record = dict(zip(names, sample))
        if rebase_time:
            record[time_column] -= start
        yield record


def extract(args):
    tables = [(args.destination, args.column)]
    for path, *columns in args.also:
        if not columns:
            raise ValueError("--also requires an output path and at least one column")
        tables.append((Path(path), [assignment(column) for column in columns]))
    if len({path.resolve() for path, _ in tables}) != len(tables):
        raise ValueError("output paths must be unique")
    for destination, columns in tables:
        if len({target for _, target in columns}) != len(columns):
            raise ValueError(f"{destination}: output column names must be unique")
    names = list(dict.fromkeys(source for _, columns in tables for source, _ in columns))
    scales = {}
    for entry in args.scale:
        name, separator, factor = entry.partition("=")
        if not separator:
            raise ValueError("--scale expects SOURCE=FACTOR")
        if name not in names or name in scales:
            raise ValueError(f"scale must be specified once per selected column: {name}")
        scales[name] = finite_number(factor)
    for name, path, key in args.scale_from:
        if name not in names or name in scales:
            raise ValueError(f"scale must be specified once per selected column: {name}")
        scales[name] = setting(path, key)

    records = read_selected(args.source, set(names))
    if args.window or args.window_from:
        if args.time_column not in names:
            raise ValueError("the time window requires a selected --time-column")
        if args.window_from:
            path, start_key, end_key = args.window_from
            start, end = setting(path, start_key), setting(path, end_key)
        else:
            start, end = map(finite_number, args.window)
        records = window_records(records, names, args.time_column, start, end, args.rebase_time)
    elif args.rebase_time or args.time_column is not None:
        raise ValueError("--time-column and --rebase-time require a time window")

    # Publish only after all rows have been validated and written.
    prepared = []
    try:
        for destination, columns in tables:
            stream = NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="", dir=destination.parent, delete=False
            )
            writer = csv.writer(stream, lineterminator="\n")
            prepared.append((destination, columns, stream, writer))
            writer.writerow(target for _, target in columns)
        for record in records:
            for name, factor in scales.items():
                record[name] = finite_number(finite_number(record[name]) * factor)
            for _, columns, _, writer in prepared:
                writer.writerow(record[source] for source, _ in columns)
        for _, _, stream, _ in prepared:
            stream.close()
        for destination, _, stream, _ in prepared:
            Path(stream.name).replace(destination)
    finally:
        for _, _, stream, _ in prepared:
            stream.close()
            Path(stream.name).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--column", type=assignment, action="append", required=True,
                        metavar="SOURCE[=OUTPUT]", help="repeat in output column order")
    parser.add_argument("--also", nargs="+", action="append", default=[],
                        metavar="DESTINATION OR COLUMN",
                        help="write an additional table: DESTINATION SOURCE[=OUTPUT] ...")
    parser.add_argument("--scale", action="append", default=[],
                        metavar="SOURCE=FACTOR", help="multiply a selected column by a factor")
    parser.add_argument("--scale-from", nargs=3, action="append", default=[],
                        metavar=("SOURCE", "SETTINGS", "KEY"),
                        help="read a column's multiplier from a numeric JSON setting")
    window = parser.add_mutually_exclusive_group()
    window.add_argument("--window", nargs=2, metavar=("START", "END"),
                        help="include linearly interpolated endpoints; selected columns must be numeric")
    window.add_argument("--window-from", nargs=3, metavar=("SETTINGS", "START_KEY", "END_KEY"),
                        help="read the window endpoints from numeric JSON settings")
    parser.add_argument("--time-column", help="source column used for the time window")
    parser.add_argument("--rebase-time", action="store_true", help="start the output clock at zero")
    args = parser.parse_args()
    try:
        extract(args)
    except (argparse.ArgumentTypeError, csv.Error, OSError, ValueError) as error:
        parser.exit(2, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    main()

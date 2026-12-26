"""Publish the selected interval of the archived iHeart anatomical replay."""

import argparse
import math
import os
from pathlib import Path
import xml.etree.ElementTree as ET

from demo_runtime import configuration


def publish(settings, archive, output):
    request = configuration(settings)
    condition = request["condition"]
    archive = archive.resolve(strict=True) / condition
    source = ET.parse(archive / "cycle.pvd")
    samples = source.findall("./Collection/DataSet")
    times = [float(entry.attrib["timestep"]) for entry in samples]
    if len(times) < 2:
        raise ValueError(f"{archive}: expected at least two samples")
    step = times[1] - times[0]
    if times[0] != 0 or step <= 0 or any(
        not math.isclose(value, index * step, abs_tol=1e-10)
        for index, value in enumerate(times)
    ):
        raise ValueError(f"{archive}: expected a uniformly sampled cycle starting at zero")
    paths = [(archive / entry.attrib["file"]).resolve(strict=True) for entry in samples]
    start, end = request["start_s"], request["end_s"]
    first = math.floor(start / step + 1e-10)
    last = math.ceil(end / step - 1e-10)
    # Preserve the exact user interval, using the closest available archived
    # shape at each endpoint and original frame times in the interior.
    frames = [(start, round(start / step))]
    frames += [
        (index * step, index)
        for index in range(first + 1, last)
        if start < index * step < end
    ]
    frames.append((end, round(end / step)))
    collection = ET.Element("VTKFile", type="Collection", version="0.1",
                            byte_order="LittleEndian")
    datasets = ET.SubElement(collection, "Collection")
    for time, index in frames:
        ET.SubElement(datasets, "DataSet", timestep=format(time, ".17g"), group="",
                      part="0", file=os.path.relpath(paths[index % len(paths)], output.parent))
    temporary = output.with_suffix(".pvd.tmp")
    ET.ElementTree(collection).write(temporary, encoding="utf-8", xml_declaration=True)
    temporary.replace(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("settings", type=Path)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    publish(args.settings, args.archive, args.output)


if __name__ == "__main__":
    main()

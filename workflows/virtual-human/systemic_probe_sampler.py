"""Export an ordered table of requested MetricFlowX endpoint quantities."""

import csv
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET

import meshio


NATIVE_QUANTITIES = {"pressure_Pa", "area_m2", "flow_m3_s", "velocity_m_s"}


def extraction_plan(atlas_ports, settings):
    settings = settings or Path(__file__).with_name("systemic-probes.json")
    payload = json.loads(settings.read_text())
    probes = payload.get("parameters", payload).get("probes")
    if not isinstance(probes, dict) or not probes or "time_s" in probes:
        raise ValueError("Configure at least one distinct probe column besides time_s")

    locations = {}
    columns = {}
    for column, probe in probes.items():
        if not column.strip() or not isinstance(probe, dict):
            raise ValueError(f"{column!r}: expected a named probe object")
        atlas_name = probe.get("location")
        if atlas_name is not None:
            if not isinstance(atlas_name, str) or atlas_name not in atlas_ports:
                raise ValueError(f"{column}: unknown atlas location {atlas_name!r}")
            if "vessel_id" in probe or "side" in probe:
                raise ValueError(f"{column}: choose an atlas location or a vessel_id and side")
            point = atlas_ports[atlas_name]
        else:
            try:
                vessel, side = (int(str(probe[key])) for key in ("vessel_id", "side"))
            except (KeyError, ValueError) as error:
                raise ValueError(f"{column}: provide vessel_id and side") from error
            if vessel < 0 or side not in (0, 1):
                raise ValueError(f"{column}: choose a nonnegative vessel_id and side 0 or 1")
            point = {"vessel_id": vessel, "side": side}
        quantity = probe.get("quantity")
        if not isinstance(quantity, str) or not (
            quantity in NATIVE_QUANTITIES or
            (quantity.startswith("field:") and quantity.removeprefix("field:").strip())
        ):
            raise ValueError(f"{column}: unsupported quantity {quantity!r}")

        key = (point["vessel_id"], point["side"])
        previous = locations.get(key, {})
        if ("vertex_id" in previous and "vertex_id" in point and
            previous["vertex_id"] != point["vertex_id"]):
            raise ValueError(f"{column}: conflicting definitions for vessel endpoint {key}")
        locations[key] = {**previous, **point}
        columns[column] = (key, quantity)
    return locations, columns


def measured_quantities(frame, vertex, sign, fields):
    pressure, area, velocity = (
        float(frame.point_data[field].reshape(-1)[vertex])
        for field in ("pressure", "area", "velocity")
    )
    if area <= 0 or not all(map(math.isfinite, (pressure, area, velocity))):
        raise ValueError("Invalid native pressure, area or velocity")
    values = {
        "pressure_Pa": pressure,
        "area_m2": area,
        "flow_m3_s": sign * area * velocity,
        "velocity_m_s": sign * velocity,
    }
    for quantity in fields:
        name = quantity.removeprefix("field:")
        array = frame.point_data.get(name)
        if array is None or array.size != len(frame.points):
            raise ValueError(f"Expected a scalar point field named {name!r}")
        value = float(array.reshape(-1)[vertex])
        if not math.isfinite(value):
            raise ValueError(f"Nonfinite value for {name}")
        values[quantity] = value
    return values


def extract_series(result, output_csv, geometry, columns, find_sample, begin, end):
    entries = ET.parse(result).findall("./Collection/DataSet")
    times = [float(entry.attrib["timestep"]) for entry in entries]
    if (len(times) < 2 or not all(map(math.isfinite, times)) or
        not math.isclose(times[0], 0.0, abs_tol=1e-10) or
        not math.isclose(times[-1], end - begin, abs_tol=1e-9) or
        any(later <= earlier for earlier, later in zip(times, times[1:]))):
        raise ValueError(f"Unexpected MetricFlowX timeline: {times[:1]} through {times[-1:]}")
    fields = {point: set() for point in geometry}
    for point, quantity in columns.values():
        if quantity.startswith("field:"):
            fields[point].add(quantity)

    cache = {}
    rows = []
    for index, (entry, tick) in enumerate(zip(entries, times)):
        collection = result.parent / entry.attrib["file"]
        pieces = ET.parse(collection).findall(".//Piece[@Source]")
        if not pieces:
            raise ValueError(f"Missing native VTK partitions in {collection}")
        values = {}
        for rank, piece in enumerate(pieces):
            frame = meshio.read(collection.parent / piece.attrib["Source"])
            if rank not in cache:
                cache[rank] = find_sample(frame, geometry)
            for point, (vertex, sign) in cache[rank].items():
                if point in values:
                    raise ValueError(f"{point}: duplicated native probe across output partitions")
                values[point] = measured_quantities(frame, vertex, sign, fields[point])
        if values.keys() != geometry.keys():
            raise ValueError(f"Native results omit probes {geometry.keys() - values.keys()}")
        absolute = end if index == len(times) - 1 else begin + tick
        rows.append((absolute, *(values[point][quantity] for point, quantity in columns.values())))

    with output_csv.open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("time_s", *columns))
        writer.writerows((format(value, ".17g") for value in row) for row in rows)
    return len(rows)

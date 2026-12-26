#!/usr/bin/env python3
"""Render a ParaView state against a workflow dataset."""

import argparse
from contextlib import ExitStack
import importlib.util
import json
import math
import os
import shutil
from pathlib import Path
import sys
import subprocess
import tempfile
import xml.etree.ElementTree as ET


def pvd_references(state):
    """List the filenames from the state before declaring workflow output ports."""
    root = ET.parse(state).getroot()
    return sorted({
        element.attrib["value"]
        for proxy in root.iter("Proxy")
        if proxy.get("group") == "sources" and proxy.get("type") == "PVDReader"
        for element in proxy.findall("./Property[@name='FileName']/Element[@value]")
    })


def bind_state(source, destination, bindings, relative=False):
    """Replace reader files by basename, preserving the saved pipeline."""
    state = ET.parse(source)
    matched = set()
    for proxy in state.getroot().iter("Proxy"):
        if proxy.get("group") != "sources":
            continue
        for property in proxy.findall("./Property"):
            if property.get("name") not in {"FileName", "FileNames"}:
                continue
            for element in property.findall("./Element[@value]"):
                original = Path(element.attrib["value"])
                key = original.name
                if key in bindings:
                    dataset = bindings[key]
                    matched.add(key)
                else:
                    dataset = source.parent / original
                if relative:
                    value = os.path.relpath(dataset, start=relative)
                else:
                    value = str(dataset.resolve())
                element.set("value", value)
    if missing := bindings.keys() - matched:
        raise RuntimeError(f"No state reader for {', '.join(sorted(missing))}")
    state.write(destination, encoding="utf-8", xml_declaration=True)


def set_time(pv, scene, layout, view, time):
    scene.AnimationTime = time
    for current_view in pv.GetViewsInLayout(layout) if layout else [view]:
        current_view.ViewTime = time
    pv.Render(view)


def render_movie(pv, scene, layout, view, times, path, poster):
    with tempfile.TemporaryDirectory() as frame_dir:
        frames = Path(frame_dir)
        for index, time in enumerate(times):
            frame = frames / f"{index:06d}.png"
            if index == 0 and poster:
                shutil.copyfile(poster, frame)
                continue
            set_time(pv, scene, layout, view, time)
            pv.SaveScreenshot(str(frame), layout or view)
        # Keep a short interval playable, including when it contains a single mesh.
        fps = min(24, max(1, len(times) // 3))
        command = [
            os.environ.get("FFMPEG", "ffmpeg"), "-nostdin", "-loglevel", "error",
            "-framerate", str(fps), "-i", str(frames / "%06d.png"),
            "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2,tpad=stop_mode=clone:stop_duration=1",
            "-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(path),
        ]
        subprocess.run(command, check=True)


def rebase_pvd(source, destination, temporary, shared_data_root):
    """Keep collection entries relative so the worker and viewer can share them."""
    collection = ET.parse(source)
    entries = collection.findall("./Collection/DataSet")
    if not entries:
        raise RuntimeError(f"No datasets in {source}")
    for entry in entries:
        filename = entry.get("file")
        if not filename:
            raise RuntimeError(f"Dataset in {source} has no file")
        dataset = (source.parent / filename).resolve(strict=True)
        if not dataset.is_file() or not dataset.is_relative_to(shared_data_root):
            raise RuntimeError(f"Dataset is outside the shared data root or is not a file: {dataset}")
        entry.set("file", os.path.relpath(dataset, start=destination.parent))
    collection.write(temporary, encoding="utf-8", xml_declaration=True)


def render(state, requested_time, output, data_directory, transparent_background,
           pvd_outputs, shared_data_root, bindings, movie, state_output, start, end, poster):
    from paraview import simple as pv
    from paraview.vtk import VTK_STRING, vtkOutputWindow, vtkStringOutputWindow
    from paraview.vtk.util.misc import calldata_type

    options = {}
    if data_directory is not None:
        options = {
            "data_directory": str(data_directory),
            "restrict_to_data_directory": True,
        }
    errors = []

    @calldata_type(VTK_STRING)
    def capture_error(_caller, _event, message):
        if not errors:
            errors.append(message.strip() if message else "VTK pipeline error")

    previous_window = vtkOutputWindow.GetInstance()
    diagnostics = vtkStringOutputWindow()
    observer = diagnostics.AddObserver("ErrorEvent", capture_error)
    vtkOutputWindow.SetInstance(diagnostics)
    try:
        with tempfile.TemporaryDirectory() as loading:
            load_path = state
            if bindings:
                load_path = Path(loading) / state.name
                bind_state(state, load_path, bindings)
            pv.LoadState(str(load_path), **options)
        if errors:
            raise RuntimeError(errors[0])
        views = pv.GetViews()
        if not views:
            raise RuntimeError("The ParaView state contains no views")
        view = pv.GetActiveView() or views[0]
        layout = pv.GetLayout(view)

        scene = pv.GetAnimationScene()
        times = [value for value in scene.TimeKeeper.TimestepValues if math.isfinite(value)]
        times = sorted({value for value in times if start <= value <= end})
        if not times:
            if math.isfinite(start) or math.isfinite(end) or requested_time == "last":
                raise RuntimeError("The ParaView state has no data in the requested interval")
            times = [requested_time]
        time = (
            times[-1] if requested_time == "last"
            else min(times, key=lambda value: (abs(value - requested_time), value))
        )
        set_time(pv, scene, layout, view, time)

        pvd_sources = {
            Path(source.FileName).resolve(strict=True)
            for source in pv.GetSources().values()
            if pvd_outputs and source.GetXMLName() == "PVDReader"
        }
        with ExitStack() as scratch:
            def staged_path(destination):
                destination.parent.mkdir(parents=True, exist_ok=True)
                directory = scratch.enter_context(tempfile.TemporaryDirectory(dir=destination.parent))
                return Path(directory) / destination.name

            pending = []
            for destination in pvd_outputs:
                matching = [path for path in pvd_sources if path.name == destination.name]
                if len(matching) != 1:
                    raise RuntimeError(f"Expected one PVD reader for {destination.name}, found {len(matching)}")
                if matching[0] == destination:
                    raise RuntimeError(f"The published PVD would replace the input: {destination}")
                series = staged_path(destination)
                rebase_pvd(matching[0], destination, series, shared_data_root)
                pending.append((series, destination))
            if state_output:
                saved = staged_path(state_output)
                raw = saved.with_name("original.pvsm")
                pv.SaveState(str(raw))
                bind_state(raw, saved, {}, relative=state_output.parent)
                pending.append((saved, state_output))
            if output:
                image = staged_path(output)
                pv.SaveScreenshot(
                    str(image), layout or view, TransparentBackground=transparent_background,
                )
                with image.open("rb") as stream:
                    if stream.read(8) != b"\x89PNG\r\n\x1a\n":
                        raise RuntimeError("ParaView did not write a PNG")
                pending.append((image, output))
            if errors:
                raise RuntimeError(errors[0])
            for temporary, destination in pending:
                temporary.replace(destination)
            if movie:
                video = staged_path(movie)
                render_movie(pv, scene, layout, view, times, video, poster)
                if errors:
                    raise RuntimeError(errors[0])
                video.replace(movie)
    finally:
        diagnostics.RemoveObserver(observer)
        vtkOutputWindow.SetInstance(previous_window)
    return time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", type=Path, help="ParaView .pvsm state")
    parser.add_argument("time", nargs="?", help="Requested time in the state's units, or last")
    parser.add_argument("output", type=Path, nargs="?", help="Destination .png image")
    parser.add_argument("--data-directory", type=Path, help="Directory holding relocated state data")
    parser.add_argument("--transparent-background", choices=("false", "true"), default="false",
                        help="Write the PNG with a transparent background")
    parser.add_argument("--bind", action="append", nargs=2, default=[],
                        metavar=("READER_FILENAME", "DATASET"))
    parser.add_argument("--start", type=float, default=-math.inf)
    parser.add_argument("--end", type=float, default=math.inf)
    parser.add_argument("--movie", type=Path, help="Destination MP4")
    parser.add_argument("--poster", type=Path, help="Reuse the first PNG frame in the movie")
    parser.add_argument("--save-state", type=Path, help="Destination relocatable PVSM")
    parser.add_argument("--list-pvd", action="store_true", help="List PVD paths declared in the state as JSON")
    parser.add_argument("--publish-pvd", action="append", type=Path, default=[],
                        help="Publish a PVD with a basename matching one of the state's readers")
    parser.add_argument("--shared-data-root", type=Path, help="Shared directory visible to the worker and viewer")
    args = parser.parse_args()
    if args.state.suffix.lower() != ".pvsm" or not args.state.is_file():
        parser.error("state must be an existing .pvsm file")
    if args.list_pvd:
        try:
            print(json.dumps(pvd_references(args.state)))
        except (OSError, ET.ParseError) as error:
            parser.exit(1, f"Could not inspect ParaView state: {error}\n")
        return
    if args.time != "last":
        try:
            args.time = float(args.time)
        except (TypeError, ValueError):
            parser.error("time must be finite or last")
        if not math.isfinite(args.time):
            parser.error("time must be finite or last")
    if not (args.output or args.movie or args.save_state):
        parser.error("provide a PNG, MP4 or PVSM destination")
    for path, suffix in ((args.output, ".png"), (args.movie, ".mp4"),
                         (args.save_state, ".pvsm")):
        if path and path.suffix.lower() != suffix:
            parser.error(f"{path} must end in {suffix}")
    if args.poster and (not args.movie or not args.poster.is_file()):
        parser.error("--poster requires a movie and an existing first frame PNG")
    if not args.start <= args.end:
        parser.error("--start must be less than or equal to --end")
    bindings = {key: Path(path).resolve() for key, path in args.bind}
    if len(bindings) != len(args.bind) or any(not path.is_file() for path in bindings.values()):
        parser.error("each --bind must give a unique reader filename and an existing dataset")
    if args.data_directory is not None and not args.data_directory.is_dir():
        parser.error("--data-directory must be an existing directory")
    pvd_outputs = [path.resolve() for path in args.publish_pvd]
    shared_data_root = args.shared_data_root.resolve() if args.shared_data_root else None
    if pvd_outputs and (shared_data_root is None or not shared_data_root.is_dir()):
        parser.error("--publish-pvd requires an existing --shared-data-root")
    if pvd_outputs and (
        len(set(pvd_outputs)) != len(pvd_outputs)
        or any(path.suffix.lower() != ".pvd" or not path.is_relative_to(shared_data_root)
               for path in pvd_outputs)
    ):
        parser.error("--publish-pvd requires distinct .pvd paths inside --shared-data-root")

    runtime = Path("/opt/conda/envs/coral/bin")
    if sys.platform == "linux" and (runtime / "pvpython").is_file():
        os.environ.setdefault("VTK_DEFAULT_OPENGL_WINDOW", "vtkOSOpenGLRenderWindow")
        os.environ["PATH"] = str(runtime) + os.pathsep + os.environ.get("PATH", "")
    paraview = importlib.util.find_spec("paraview")
    if paraview is None or importlib.util.find_spec("paraview.simple") is None:
        pvpython = os.environ.get("PVPYTHON", "pvpython")
        try:
            os.execvp(pvpython, [pvpython, "--force-offscreen-rendering", __file__, *sys.argv[1:]])
        except OSError as error:
            parser.exit(1, f"Could not start ParaView with {pvpython!r}: {error}\n")

    try:
        time = render(
            args.state.resolve(), args.time, args.output and args.output.resolve(), args.data_directory,
            args.transparent_background == "true", pvd_outputs, shared_data_root,
            bindings, args.movie and args.movie.resolve(),
            args.save_state and args.save_state.resolve(), args.start, args.end, args.poster,
        )
    except (OSError, RuntimeError, ET.ParseError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Could not render ParaView state: {error}\n")
    print(json.dumps({"requested_time": args.time, "rendered_time": time, "output": str(args.output)}))


if __name__ == "__main__":
    main()

"""Run each demo stage on the chosen atlas inputs and the same MOX time window."""

import argparse
import csv
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET


SIZES = ('tiny', 'small', 'medium', 'large', 'exascale')
CASE_END = {'normal_pressure': 8.0, 'severe_hypertension': 11.636}
REQUIRED = {
    'cardiosystemic': ('z-anatomy-systemic.pvd', 'downstream.csv', 'mox-heart.csv'),
    'liver': ('liver-solid.pvd', 'liver-flow.pvd', 'liver-pressure-jump.pvd'),
    'brain': ('brain-solid.pvd', 'brain-flow.pvd', 'brain-pressure-jump.pvd'),
    'pulmonary': ('lungs-tissue.pvd', 'alveolar-cell.pvd'),
}
ASSETS = Path(os.environ.get('DEALIIX_DEMO_ASSETS', '/app/demo-assets'))
WORKER_SOLVERS = {
    'cardiosystemic': ('VH_METRICFLOWX_EXECUTABLE', '/opt/metric-flow-x/bin/blood_flow'),
    'liver': ('DEALIIX_LIVER_BINARY', '/opt/immersx/bin/metric_flow_x_elastodynamics'),
}


def data(path):
    return json.loads(path.read_text())


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def configuration(path):
    values = {key: value['value'] if isinstance(value, dict) else value
              for key, value in data(path).items()}
    case = values['condition']
    size = values['size']
    start, end = float(values['start_s']), float(values['end_s'])
    if case not in CASE_END or size not in SIZES:
        raise ValueError(f'Unsupported demo condition or size: {case}, {size}')
    if not all(map(math.isfinite, (start, end))) or not 0 <= start < end <= CASE_END[case]:
        raise ValueError(f'Choose a time window with 0 <= start < end <= {CASE_END[case]:g} s for {case}')
    return {'condition': case, 'size': size, 'start_s': start, 'end_s': end}


def member(root, relative):
    path = (root / relative).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file() or not path.stat().st_size:
        raise ValueError(f'Invalid produced file: {relative} in {root}')
    return path


def replay_iheart(output, request, assets):
    from extract_csv_columns import read_selected, window_records

    source = assets / 'cardiosystemic' / request['size'] / request['condition'] / 'heart-record.csv'
    with source.open(newline='') as stream:
        columns = next(csv.reader(stream))
    records = window_records(
        read_selected(source, set(columns)), columns, 'time',
        request['start_s'], request['end_s'], False,
    )
    with (output / 'mox-heart.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, columns, lineterminator='\n')
        writer.writeheader()
        writer.writerows(records)


def iheart_signal(path, request, column):
    from extract_csv_columns import finite_number, read_selected

    signal = [
        (finite_number(row['time']), finite_number(row[column]))
        for row in read_selected(path, {'time', column})
    ]
    times = [time for time, _ in signal]
    if (len(times) < 2 or times[0] != request['start_s'] or times[-1] != request['end_s']
            or any(left >= right for left, right in zip(times, times[1:]))):
        raise ValueError(f'{path}: iHeart trace does not cover the requested time window')
    return signal


def align_pvd(source, destination, bounds, start, end):
    tree = ET.parse(source)
    rows = list(tree.iter('DataSet'))
    times = [float(row.get('timestep')) for row in rows]
    if not times or not all(map(math.isfinite, times)) or any(a > b for a, b in zip(times, times[1:])):
        raise ValueError(f'{source}: invalid native timestamps')
    if abs(times[0]) < 1e-8 and abs(times[-1] - (end - start)) < 1e-8:
        offset = start
    elif abs(times[0] - start) < 1e-8 and abs(times[-1] - end) < 1e-8:
        offset = 0.0
    else:
        raise ValueError(f'{source}: native collection lacks the selected window [{start}, {end}]')
    for row, time in zip(rows, times, strict=True):
        native = member(bounds, source.parent / row.attrib['file'])
        row.set('timestep', format(time + offset, '.17g'))
        if native.suffix == '.pvtu':
            parts = list(ET.parse(native).iter('Piece'))
            if not parts:
                raise ValueError(f'{native}: missing native pieces')
            for part in parts:
                member(bounds, native.parent / part.attrib['Source'])
        row.set('file', os.path.relpath(native, destination.parent))
    tree.write(destination, encoding='utf-8', xml_declaration=True)


def run_adapter(stage, output, request, assets, ports=None):
    stage_root = assets / stage
    selected = stage_root / request['size']
    profile = selected / ('tier.json' if stage in ('cardiosystemic', 'liver') else 'manifest.json')
    if not profile.is_file():
        raise FileNotFoundError(f'Missing {stage}/{request["size"]} asset manifest: {profile}')
    adapter = selected / 'run.py'
    if not adapter.is_file():
        adapter = stage_root / 'run.py'
    adapter = member(stage_root.resolve(), adapter)
    native = output / 'native'
    native.mkdir()
    args = [sys.executable, str(adapter), '--asset-dir', str(selected), '--run-dir', str(native),
            '--case', request['condition'], '--start', str(request['start_s']), '--end', str(request['end_s'])]
    if ports is not None:
        args.extend(('--ports', str(ports.resolve(strict=True))))
    environment = os.environ.copy()
    if stage in WORKER_SOLVERS:
        setting, executable = WORKER_SOLVERS[stage]
        if os.access(executable, os.X_OK):
            environment.setdefault(setting, executable)
    pulmonary_hosts = Path('/run/tutorial-pulmonary')
    if stage == 'pulmonary' and pulmonary_hosts.is_dir():
        scripts = Path(__file__).resolve().parent
        environment.update(DEALIIX_MPI=str(scripts / 'pulmonary-mpi.sh'),
                           FOURC_EXECUTABLE=str(scripts / 'solve-fourc.sh'),
                           EXADG_ALVEOLAR_EXECUTABLE=str(scripts / 'solve-alveolar.sh'))
    subprocess.run(args, cwd=native, env=environment, check=True)
    files = data(native / 'outputs.json')
    for name in REQUIRED[stage]:
        source = member(native, files[name])
        destination = output / name
        if source.suffix == '.pvd':
            align_pvd(source, destination, native, request['start_s'], request['end_s'])
        else:
            shutil.copyfile(source, destination)
    if stage == 'cardiosystemic':
        with (output / 'downstream.csv').open(newline='') as stream:
            times = [float(row['time_s']) for row in csv.DictReader(stream)]
        if (len(times) < 2 or abs(times[0]-request['start_s']) > 1e-8 or
                abs(times[-1]-request['end_s']) > 1e-8 or
                any(not a < b for a,b in zip(times,times[1:]))):
            raise ValueError('The solver-created systemic trace must cover the selected absolute MOX window')
    save(output / f'{stage}-execution.json', {**request, 'stage': stage, 'assets_manifest': data(profile),
                                              'produced_files': files})


def mounts(assets, output, brain_source=None, brain_image=None):
    if not all((assets / stage).is_dir() for stage in REQUIRED):
        raise FileNotFoundError(f'Expected the four extracted demo datasets in {assets}')
    services = {'coral-ssh-slurm': {'volumes': [{'type': 'bind', 'source': str(assets),
                                               'target': str(ASSETS), 'read_only': True,
                                               'bind': {'create_host_path': False}}]}}
    if brain_image is not None:
        services['coral-ssh-slurm']['image'] = brain_image
    elif brain_source is not None:
        source = brain_source.resolve(strict=True)
        for name in ('app.cc', 'metric_flow_x_kinsol.h', 'steady_checkpoint.h'):
            member(source, name)
        services['coral-ssh-slurm'].update({
            'image': 'dealiix/virtual-human-execution:z-anatomy-paper-brain-coral',
            'build': {'target': 'brain-coral-execution', 'additional_contexts': {'brain-native-source': str(source)}},
        })
    save(output, {'services': services})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--assets', type=Path, default=ASSETS)
    cmds = parser.add_subparsers(dest='action', required=True)
    choice = cmds.add_parser('request')
    choice.add_argument('output', type=Path)
    choice.add_argument('parameters', type=Path)
    iheart = cmds.add_parser('iheart')
    iheart.add_argument('output', type=Path)
    iheart.add_argument('settings', type=Path)
    mount = cmds.add_parser('mounts')
    mount.add_argument('output', type=Path)
    brain = mount.add_mutually_exclusive_group()
    brain.add_argument('--brain-source', type=Path)
    brain.add_argument('--brain-image')
    for key in REQUIRED:
        stage = cmds.add_parser(key)
        stage.add_argument('output', type=Path)
        stage.add_argument('request', type=Path)
        if key in ('brain', 'liver'):
            stage.add_argument('ports', type=Path)
    args = parser.parse_args()
    if args.action == 'mounts':
        mounts(args.assets.resolve(strict=True), args.output, args.brain_source, args.brain_image)
    elif args.action == 'iheart':
        replay_iheart(args.output, configuration(args.settings), args.assets.resolve(strict=True))
    elif args.action == 'request':
        save(args.output / 'demo-request.json', configuration(args.parameters))
    else:
        run_adapter(args.action, args.output.resolve(), configuration(args.request),
                    args.assets.resolve(strict=True), getattr(args, 'ports', None))


if __name__ == '__main__':
    main()

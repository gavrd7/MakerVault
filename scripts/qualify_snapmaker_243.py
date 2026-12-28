"""Exact-source stable Snapmaker U1 acceptance: no printer or production store.

The caller first verifies the official 2.4.3 AppImage and immutable profile
commit. Compare all indexed vendor records byte-for-byte before slicing.
"""
import argparse
import json
import math
from pathlib import Path
import re
import shutil
import tempfile

from core.slicer_preview import generated_preview
from scripts.build_snapmaker_u1_fixture import build_fixture
from scripts.probe_snapmaker_native import native_profiles
from slicer_worker.material_gcode_audit import (
    verify_four_u1_object_tool_regions, verify_multi_material_output, verify_two_object_tool_regions,
)
from slicer_worker.snapmaker_tower_probe import tower_extrusion_bounds
from slicer_worker.orca_runner import run_orca


def verify_profile_snapshot(bundle, source):
    index = bundle / 'Snapmaker.json'
    if index.read_bytes() != (source / 'Snapmaker.json').read_bytes():
        raise ValueError('Publisher Snapmaker manifest differs from bundled release.')
    data = json.loads(index.read_bytes())
    records = [row for key in ('machine_list', 'process_list', 'filament_list', 'machine_model_list')
               for row in data[key]]
    if len(records) != 582:
        raise ValueError('Official Snapmaker 2.4.3 profile index count changed.')
    for row in records:
        relative = Path('Snapmaker') / row['sub_path']
        if not relative.parts or '..' in relative.parts or relative.is_absolute():
            raise ValueError('Unsafe profile index entry.')
        if (bundle / relative).read_bytes() != (source / relative).read_bytes():
            raise ValueError('Publisher profile differs from bundled release: ' + row['name'])
    return len(records)


def model_extrusion(text):
    """Compare the four separated equal cube regions, excluding purge paths."""
    tool = None
    absolute_xyz = absolute_e = True
    latest = {}
    x = y = 0.
    totals = [0.] * 4
    feature = ''
    centers = ((75, 75), (145, 75), (75, 145), (145, 145))
    for raw in text.splitlines():
        code, _, comment = raw.partition(';')
        code, comment = code.strip(), comment.strip().lower()
        if comment.startswith(('type:', 'feature:')):
            feature = comment.split(':', 1)[1].strip()
        if re.fullmatch(r'T[0-3]', code):
            tool = int(code[1]); continue
        cmd = code.split()[0] if code else ''
        if cmd in ('M82', 'M83'):
            absolute_e = cmd == 'M82'
        elif cmd in ('G90', 'G91'):
            absolute_xyz = cmd == 'G90'
        elif cmd in ('G0', 'G1', 'G92'):
            values = {k: float(v) for k, v in re.findall(r'(?:^|\s)([XYE])([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?=\s|$)', code)}
            ox, oy = x, y
            if cmd == 'G92':
                x, y = values.get('X', x), values.get('Y', y)
                latest[tool] = values.get('E', latest.get(tool, 0)); continue
            if 'X' in values:
                x = values['X'] if absolute_xyz else x + values['X']
            if 'Y' in values:
                y = values['Y'] if absolute_xyz else y + values['Y']
            if 'E' not in values or tool is None:
                continue
            delta = values['E'] - latest.get(tool, 0) if absolute_e else values['E']
            latest[tool] = values['E'] if absolute_e else latest.get(tool, 0) + values['E']
            cx, cy = centers[tool]
            if (delta > 0 and (ox, oy) != (x, y) and feature not in ('prime tower', 'custom')
                    and cx-11 <= x <= cx+11 and cy-11 <= y <= cy+11):
                totals[tool] += delta
    return totals


def inspect_metadata(text):
    preview = generated_preview(text)
    result = {key: preview[key] for key in ('estimated_time_seconds', 'filament_mm', 'filament_g', 'filament_cm3')}
    if any(not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0 for value in result.values()):
        raise ValueError('Native metadata is missing or invalid in MakerVault preview parser.')
    grams = re.search(r'^; filament used \[g\] = (.+)$', text, re.M)
    if not grams:
        raise ValueError('Native per-tool gram estimates are missing.')
    vector = [float(v.strip()) for v in grams.group(1).split(',')]
    if abs(sum(vector) - result['filament_g']) > .011:
        raise ValueError('MakerVault preview differs from native per-tool mass estimate.')
    result['per_tool_g'] = vector
    return result


def slice_fixture(binary, profiles, model, *, four_tools):
    with tempfile.TemporaryDirectory(prefix='snapmaker243-proof-') as tmp:
        root = Path(tmp)
        for kind, value in profiles.items():
            (root / (kind + '.json')).write_text(json.dumps(value), encoding='utf-8')
        if four_tools:
            (root / 'input.3mf').write_bytes(model)
            for i in range(4):
                p = {**profiles['filament'], 'nozzle_temperature': [str(215+i*5)],
                     'nozzle_temperature_initial_layer': [str(215+i*5)],
                     'filament_flow_ratio': [f'{.94+.02*i:.2f}']}
                (root / f'filament-{i}.json').write_text(json.dumps(p), encoding='utf-8')
            shutil.copyfile(root / 'filament-0.json', root / 'filament.json')
        else:
            (root / 'input.stl').write_bytes(model)
        result = run_orca(binary, root, timeout_seconds=180)
        raw = Path(result['gcode_path']).read_bytes()
        text = raw.decode('utf-8')
        meta = inspect_metadata(text)
        if four_tools:
            verify_multi_material_output(raw, {0, 1, 2, 3})
            meta.update(verify_four_u1_object_tool_regions(raw))
            for i in range(4):
                temperature = 215 + i*5
                if not re.search(rf'^M109 (?:T{i} S{temperature}|S{temperature} T{i})(?:\s|$)', text, re.M):
                    raise ValueError('Required per-tool nozzle temperature not found.')
            totals = model_extrusion(text)
            if min(totals) <= 0 or any(abs(totals[i] / totals[0] - (.94+.02*i)/.94) > .002 for i in range(4)):
                raise ValueError('Independent native model deposition did not follow per-tool flow settings.')
            meta['model_positive_extrusion_mm'] = [round(t, 3) for t in totals]
            meta['nozzle_temperatures_c'] = [215, 220, 225, 230]
            meta['flow_ratios'] = [.94, .96, .98, 1.]
        return meta



def verify_tower_return_order(text, *, wall_gap, tower_bounds, bed_bounds):
    """Require tower-local XY travel before Z descent for every actual transition.

    The verified fixture enables native G-code comments, so the upstream
    `Travel/Return to wipe tower` and `Force restore layer Z` markers are
    test evidence. Physical tool-change behaviour is not inferred.
    """
    lines = text.splitlines()
    transitions = []
    expected_comment = 'Return to wipe tower' if wall_gap else 'Travel to wipe tower'
    for index, line in enumerate(lines):
        if 'Force restore layer Z' not in line:
            continue
        previous = lines[max(0, index-40):index]
        choices = [i for i, code in enumerate(previous) if code.strip() in ('T0', 'T1')]
        if not choices:
            raise ValueError('Tower return lacks the preceding actual tool selection.')
        routes = [code for code in previous[choices[-1]+1:] if expected_comment in code]
        if not routes:
            raise ValueError('Native tool-change restores layer Z before returning to tower.')
        coords = []
        for route in routes:
            match = re.search(r'^G1 X([-+]?(?:\d+(?:\.\d*)?|\.\d+)) Y([-+]?(?:\d+(?:\.\d*)?|\.\d+))', route)
            if not match:
                raise ValueError('Native tower-return travel must contain an XY position.')
            coords.append(tuple(map(float, match.groups())))
        x0,y0,x1,y1 = bed_bounds
        if any(not (x0 <= x <= x1 and y0 <= y <= y1) for x,y in coords):
            raise ValueError('Native tower detour leaves the official printable bounds.')
        x0,y0,x1,y1 = tower_bounds
        x,y = coords[-1]
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            raise ValueError('Layer Z restored outside the actual deposition tower bounds.')
        transitions.append(len(coords))
    if len(transitions) != 100:
        raise ValueError('Expected 100 native two-tool tower transitions.')
    if wall_gap and not (1 in transitions and max(transitions) > 1):
        raise ValueError('Near-edge fixture did not exercise both direct fallback and detour.')
    return {'transitions': len(transitions), 'direct_return_count': transitions.count(1)}


def qualify_wall_gap(binary, profiles, model):
    # U1 official native profile declares 0.5..270.5 x 1..271; the
    # shifted X=235 fixture keeps tower plastic within that actual bed.
    points = [tuple(map(float, p.split('x'))) for p in profiles['printer']['printable_area']]
    bed = (min(p[0] for p in points), min(p[1] for p in points),
           max(p[0] for p in points), max(p[1] for p in points))
    results = []
    for wall_gap, x in ((False, '15'), (True, '235')):
        with tempfile.TemporaryDirectory(prefix='snapmaker243-gap-') as tmp:
            folder = Path(tmp)
            (folder / 'input.3mf').write_bytes(model)
            for kind, value in profiles.items():
                if kind == 'process':
                    value = {**value, 'wipe_tower_wall_gap': '1' if wall_gap else '0',
                             'wipe_tower_x': [x], 'wipe_tower_y': ['15'], 'gcode_comments': '1'}
                (folder / (kind + '.json')).write_text(json.dumps(value), encoding='utf-8')
            for tool in range(2):
                (folder / f'filament-{tool}.json').write_text(json.dumps(profiles['filament']), encoding='utf-8')
            result = run_orca(binary, folder, timeout_seconds=180)
            raw = Path(result['gcode_path']).read_bytes()
            verify_two_object_tool_regions(raw)
            tower = tower_extrusion_bounds(raw)
            proof = verify_tower_return_order(raw.decode('utf-8'), wall_gap=wall_gap,
                                             tower_bounds=tower['bounds_mm'], bed_bounds=bed)
            results.append({'wall_gap': wall_gap, 'tower_bounds_mm': tower['bounds_mm'], **proof})
    return results

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--apprun', type=Path, required=True)
    parser.add_argument('--official-profiles', type=Path, required=True)
    parser.add_argument('--two-tool-fixture', type=Path, help='Reviewed two-cube MakerVault 3MF for wall-gap/edge test')
    args = parser.parse_args()
    binary = args.apprun.resolve(strict=True)
    bundle = args.apprun.parent / 'resources/profiles'
    count = verify_profile_snapshot(bundle, args.official_profiles)
    profiles = native_profiles(version='2.4.3', bundle_profiles=bundle)
    for key in ('process', 'filament'):
        p = profiles[key]
        if 'wipe_tower_filament' in p and 'nozzle_diameter' not in p:
            p['nozzle_diameter'] = list(profiles['printer']['nozzle_diameter'])
    # MakerVault slices plates independently, not the native GUI all-plates panel.
    single = slice_fixture(binary, profiles, Path('slicer_worker/fixtures/tetrahedron.stl').read_bytes(), four_tools=False)
    four = slice_fixture(binary, profiles, build_fixture(), four_tools=True)
    tower = qualify_wall_gap(binary, profiles, args.two_tool_fixture.read_bytes()) if args.two_tool_fixture else None
    print(json.dumps({'verified_profile_records': count, 'single_plate': single, 'four_tool_plate': four,
                      'wall_gap_and_edge_tower': tower,
                      'independent_plate_sum_g': round(single['filament_g'] + four['filament_g'], 2),
                      'independent_plate_sum_seconds': single['estimated_time_seconds'] + four['estimated_time_seconds'],
                      'physical_submission_verified': False}, sort_keys=True))


if __name__ == '__main__':
    main()

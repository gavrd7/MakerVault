"""Measure native Cura plate controls over the signed prepared worker HTTP route."""
import argparse
import base64
from collections import Counter, defaultdict
import hashlib
import json
from itertools import product
import math
import os
import re
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from backend.core.slicer_cura_preview_contract import PREVIEW_OPT_IN, NOZZLE_CONTROLS_SCOPE, NOZZLE_PLACED_SCOPE, PREVIEW_PATH
from backend.core.slicer_placed_stl import build_placed_stl
from backend.core.tests.cura_test_transport import loopback
from scripts.check_cura_brush_preview import _cantilever, _stl
from scripts.check_cura_nozzle_variant import (
    MACHINE, MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY, VARIANT, VARIANT_QUALITY,
    VERSION, _auxiliary_paths, _cube_fixture, _require,
)
from slicer_worker import combined_service, cura_preview_service as worker, service
from slicer_worker.cura_placed_plate import signed_cura_plate
from slicer_worker.cura_toolpath_audit import inspect_cura_gcode_tools
from slicer_worker.cura_version_store import read_qualified_cura_version


def infill_pattern_fixture():
    from scripts.check_cura_positive_modifier import _box_stl

    return bytes(_box_stl((0, 0, 4), (24, 22, 8)))


def infill_pattern_paths(raw, centre_x=None):
    """Native internal deposition and independent wall lengths by layer."""
    fill, angles, walls = defaultdict(float), defaultdict(Counter), defaultdict(float)

    def observe(tool, a, b, z, feature, extrusion):
        key = ("right" if centre_x is None or (a[0] + b[0]) / 2 >= centre_x else "left", z)
        dx, dy = b[0] - a[0], b[1] - a[1]
        distance = math.hypot(dx, dy)
        if feature == b"FILL" and distance > .01:
            fill[key] += distance
            angles[key][round(math.degrees(math.atan2(dy, dx)) % 180) % 180] += 1
        elif feature == b"WALL-OUTER":
            walls[key] += distance

    with TemporaryDirectory(prefix="mv-cura-infill-pattern-audit-") as folder:
        path = Path(folder) / "slice.gcode"
        path.write_bytes(raw)
        inspect_cura_gcode_tools(path, _observe_flow=observe)
    return dict(fill), dict(angles), dict(walls)


def sparse_line_witness(raw, z):
    """Parallel native fill track spacing and median E/mm away from walls."""
    from statistics import median

    samples = []
    def observe(tool, a, b, height, feature, extrusion):
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        if feature == b"FILL" and abs(height - z) < .001 and length > 8:
            # Orient the normal consistently even when Cura alternates lines.
            dx, dy = ((b[0] - a[0], b[1] - a[1]) if b[0] >= a[0]
                      else (a[0] - b[0], a[1] - b[1]))
            samples.append(((-dy * a[0] + dx * a[1]) / length, extrusion / length))

    with TemporaryDirectory(prefix="mv-cura-sparse-width-audit-") as folder:
        path = Path(folder) / "slice.gcode"
        path.write_bytes(raw)
        inspect_cura_gcode_tools(path, _observe_flow=observe)
    tracks = sorted(offset for offset, _ in samples)
    return (median(b - a for a, b in zip(tracks, tracks[1:]) if b - a > .2),
            median(flow for _, flow in samples))


def exterior_surface_paths(raw):
    """Native SKIN paths by Z, with a separate control for walls and sparse fill."""
    skins, surrounding = defaultdict(list), defaultdict(float)

    def observe(tool, a, b, z, feature, extrusion):
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        if feature == b"SKIN" and length > .02:
            skins[z].append((a, b, round(extrusion / length, 5)))
        elif feature in (b"WALL-INNER", b"WALL-OUTER", b"FILL"):
            surrounding[z, feature] += length

    with TemporaryDirectory(prefix="mv-cura-exterior-skin-audit-") as folder:
        path = Path(folder) / "slice.gcode"
        path.write_bytes(raw)
        inspect_cura_gcode_tools(path, _observe_flow=observe)
    return dict(skins), dict(surrounding)


def layer_and_feed_paths(raw):
    """Measure native outer-wall layer Z, signed depositing feeds and travel."""
    layers, extruding = set(), set()
    speeds, travel = defaultdict(Counter), Counter()

    def wall(tool, a, b, z, feature, extrusion):
        if feature == b"WALL-OUTER":
            layers.add(z)

    with TemporaryDirectory(prefix="mv-cura-quality-feed-audit-") as folder:
        path = Path(folder) / "slice.gcode"
        path.write_bytes(raw)
        inspect_cura_gcode_tools(path, _observe_flow=wall, _observe_deposition_line=lambda index, tool: extruding.add(index))
        layer, feed, feature = -1, None, b""
        with path.open("rb") as stream:
            for number, line in enumerate(stream, 1):
                command = line.strip()
                if command.startswith(b";LAYER:"):
                    layer = int(command[7:])
                if command.startswith(b";TYPE:"):
                    feature = command[6:]
                if not re.match(rb"^G0?[01] ", command):
                    continue
                if matched := re.search(rb" F([0-9]+(?:[.][0-9]+)?)", command):
                    feed = round(float(matched[1]) / 60, 3)
                if layer <= 3:
                    continue  # Native first-layer feed and slow-layer ramp are intentional.
                if number in extruding:
                    speeds[feature][feed] += 1
                if command.startswith((b"G0 ", b"G00 ")) and (b" X" in command or b" Y" in command):
                    travel[feed] += 1
    return sorted(layers), dict(speeds), travel


def startup_feeds(raw):
    """Independent first-layer depositing and travel feed witnesses and native ramp."""
    feeds, travels, extrusion_lines = defaultdict(Counter), defaultdict(Counter), set()
    with TemporaryDirectory(prefix="mv-cura-startup-feed-") as folder:
        path = Path(folder) / "slice.gcode"
        path.write_bytes(raw)
        inspect_cura_gcode_tools(path, _observe_deposition_line=lambda index, _: extrusion_lines.add(index))
        layer, feed, feature = -1, None, b""
        for index, row in enumerate(raw.splitlines(), 1):
            if row.startswith(b";LAYER:"):
                layer = int(row[7:])
            elif row.startswith(b";TYPE:"):
                feature = row[6:]
            elif re.match(rb"^G0?[01] ", row):
                if match := re.search(rb" F([0-9]+(?:[.][0-9]+)?)", row):
                    feed = round(float(match[1]) / 60, 3)
                if not 0 <= layer < 8 or b" X" not in row or b" Y" not in row:
                    continue
                if index in extrusion_lines:
                    feeds[layer, feature][feed] += 1
                elif b" E" not in row:
                    travels[layer][feed] += 1
    return feeds, travels


def long_deposition_flow(raw, z, features):
    """Observe material extrusion per mm of long straight paths in one native layer."""
    from statistics import median
    samples = defaultdict(list)

    def observe(_tool, a, b, height, feature, extrusion):
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        if abs(height - z) < .001 and feature in features and length > 8:
            samples[feature].append(extrusion / length)

    with TemporaryDirectory(prefix="mv-cura-width-roles-") as folder:
        path = Path(folder) / "slice.gcode"
        path.write_bytes(raw)
        inspect_cura_gcode_tools(path, _observe_flow=observe)
    return {key: median(values) for key, values in samples.items()}


def long_wall_flow(raw):
    """Extrusion per mm of long outer wall on each printed layer."""
    from statistics import median
    samples = defaultdict(list)

    def observe(_tool, a, b, z, feature, extrusion):
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        if feature == b"WALL-OUTER" and length > 4:
            samples[z].append(extrusion / length)

    with TemporaryDirectory(prefix="mv-cura-wall-flow-") as folder:
        path = Path(folder) / "slice.gcode"
        path.write_bytes(raw)
        inspect_cura_gcode_tools(path, _observe_flow=observe)
    return {z: median(values) for z, values in samples.items()}


def exterior_orientation(segments):
    return Counter(round(math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 180) % 180
                   for a, b, _ in segments if math.hypot(b[0] - a[0], b[1] - a[1]) > 2)


def seam_position_fixture():
    """A round watertight body so changes in start point aren't model corners."""
    ring = tuple((15 * math.cos(math.tau * i / 64), 15 * math.sin(math.tau * i / 64)) for i in range(64))
    triangles = []
    for i, (ax, ay) in enumerate(ring):
        bx, by = ring[(i + 1) % len(ring)]
        a, b, top_a, top_b = (ax, ay, 0), (bx, by, 0), (ax, ay, 12), (bx, by, 12)
        triangles.extend(((a, b, top_b), (a, top_b, top_a), ((0, 0, 0), b, a), ((0, 0, 12), top_a, top_b)))
    return _stl(triangles)


def seam_position_paths(raw, centre_x):
    """First native outer-wall start and wall length per model and layer."""
    starts, walls = {}, defaultdict(float)

    def observe(tool, a, b, z, feature, extrusion):
        if feature != b"WALL-OUTER":
            return
        key = ("left" if (a[0] + b[0]) / 2 < centre_x else "right", z)
        starts.setdefault(key, a[:2])
        walls[key] += math.hypot(a[0] - b[0], a[1] - b[1])

    with TemporaryDirectory(prefix="mv-cura-seam-audit-") as folder:
        path = Path(folder) / "slice.gcode"
        path.write_bytes(raw)
        inspect_cura_gcode_tools(path, _observe_flow=observe)
    return starts, dict(walls)


def ironing_terrace_fixture():
    """A watertight prism with separate low and high terraces."""
    profile = ((0, 0), (40, 0), (40, 6), (19, 6), (19, 12), (0, 12))
    vertices = tuple((x, y, z) for y in (0, 20) for x, z in profile)
    front = ((0, 1, 3), (1, 2, 3), (0, 3, 5), (3, 4, 5))
    faces = list(front) + [(c + 6, b + 6, a + 6) for a, b, c in front]
    for i in range(len(profile)):
        j = (i + 1) % len(profile)
        faces.extend(((j, i, i + 6), (j, i + 6, j + 6)))
    return _stl([[vertices[i] for i in face] for face in faces])


def ironing_paths(raw, split_x=None):
    """Cura labels ironing SKIN: classify by thin positive-E passes on terraces."""
    ironing, walls = Counter(), Counter()

    def observe(tool, a, b, z, feature, extrusion):
        if feature == b"SKIN":
            length = math.hypot(b[0] - a[0], b[1] - a[1])
            if length > 2 and 0 < extrusion / length < .005:
                model = "short" if split_x is not None and (a[0] + b[0]) / 2 < split_x else "tall"
                ironing[model, z] += 1
        elif feature in (b"WALL-OUTER", b"WALL-INNER"):
            walls[tool, z, feature, *sorted((a[:2], b[:2]))] += 1

    with TemporaryDirectory(prefix="mv-cura-ironing-audit-") as folder:
        path = Path(folder) / "slice.gcode"
        path.write_bytes(raw)
        inspect_cura_gcode_tools(path, _observe_flow=observe)
    return ironing, walls


def sloped_support_fixture():
    """A watertight prism with a 45-degree expanding wall."""
    profile=((-17,0),(-5,0),(8,13),(8,18),(-17,18))
    vertices=tuple((x,y,z) for y in (-10,10) for x,z in profile)
    front=((0,1,2),(0,2,4),(2,3,4))
    faces=list(front)+[(c+5,b+5,a+5) for a,b,c in front]
    for i in range(5):
        j=(i+1)%5;faces.extend(((j,i,i+5),(j,i+5,j+5)))
    return _stl([[vertices[i] for i in face] for face in faces])

def support_and_adhesion_paths(raw):
    """Measure support coverage and brims/skirts without inferring from UI."""
    length, support_z, skirt_x, walls = Counter(), set(), defaultdict(set), 0.
    def observe(tool, a, b, z, feature, extrusion):
        nonlocal walls
        travel = math.hypot(a[0] - b[0], a[1] - b[1])
        if feature.startswith(b"SUPPORT"):
            length[feature] += travel
            support_z.add(z)
        if feature == b"SKIRT":
            length[feature] += travel
            skirt_x[z].update((a[0], b[0]))
        if feature == b"WALL-OUTER":
            walls += travel

    with TemporaryDirectory(prefix="mv-cura-support-adhesion-audit-") as folder:
        path = Path(folder) / "slice.gcode"
        path.write_bytes(raw)
        inspect_cura_gcode_tools(path, _observe_flow=observe)
    first = skirt_x[min(skirt_x)] if skirt_x else None
    return length, max(support_z, default=0), max(first) - min(first) if first else 0, walls


def support_landing_fixture():
    """Watertight shelf cavity and a second overhang exposed to the bed."""
    axes = ((-28, -25, -7, -4, 4, 28), (-12, -9, 9, 12), (0, 3, 10, 13))
    cells = {(i, j, k) for i, j, k in product(range(5), range(3), range(3))
             if (i < 4 and (i, j, k) != (1, 1, 1)) or (i == 4 and k == 2)}
    quads = ((0, (0, 4, 6, 2)), (0, (1, 3, 7, 5)), (1, (0, 1, 5, 4)), (1, (2, 6, 7, 3)),
             (2, (0, 2, 3, 1)), (2, (4, 5, 7, 6)))
    triangles = []
    for cell in sorted(cells):
        corners = tuple(tuple(axes[axis][cell[axis] + bit] for axis, bit in enumerate((i, j, k)))
                        for k, j, i in product(range(2), repeat=3))
        for side, (axis, face) in enumerate(quads):
            neighbor = tuple(n + ((1 if side % 2 else -1) if a == axis else 0) for a, n in enumerate(cell))
            if neighbor not in cells:
                a, b, c, d = (corners[index] for index in face)
                triangles.extend(((a, b, c), (a, c, d)))
    return _stl(triangles)


def support_landing_paths(segments, centre):
    """Count extrusion in the sealed cavity and under the bed-facing bay."""
    x, y = centre
    shelf = ground = 0
    for x0, y0, x1, y1, z, feature, *_ in segments:
        if not feature.startswith("SUPPORT") or not 3.2 < z < 9.8:
            continue
        if all(abs(v - y) < 8.5 for v in (y0, y1)):
            shelf += min(x0, x1) > x - 24.5 and max(x0, x1) < x - 8.5
        if all(abs(v - y) < 14 for v in (y0, y1)):
            ground += min(x0, x1) > x + 10
    return shelf, ground


def support_interface_planes(segments, centre):
    """Measure the separate cavity and bed-facing support deposits."""
    x, y = centre
    result = defaultdict(set)
    for x0, y0, x1, y1, z, feature, *_ in segments:
        if feature not in ("SUPPORT", "SUPPORT-INTERFACE"):
            continue
        if min(x0, x1) > x - 24.5 and max(x0, x1) < x - 8.5 and max(abs(y0 - y), abs(y1 - y)) < 8.5:
            result["cavity", feature].add(round(z, 3))
        if min(x0, x1) > x + 10 and max(abs(y0 - y), abs(y1 - y)) < 14:
            result["bed", feature].add(round(z, 3))
    return result


def support_interface_lengths(segments, centre):
    """Separate cavity floor and bed-facing roof interior deposition, plus model control."""
    x, y = centre
    result = defaultdict(float)
    for x0, y0, x1, y1, z, feature, *_ in segments:
        length = math.hypot(x1 - x0, y1 - y0)
        if feature in ("WALL-OUTER", "WALL-INNER"):
            result["walls"] += length
        elif feature == "SUPPORT-INTERFACE":
            if z < 6 and min(x0, x1) > x - 24.5 and max(x0, x1) < x - 8.5 and max(abs(y0 - y), abs(y1 - y)) < 8.5:
                result["bottom"] += length
            if z > 8 and min(x0, x1) > x + 10 and max(abs(y0 - y), abs(y1 - y)) < 14:
                result["top"] += length
    return dict(result)


def support_placement_wall_fingerprint(segments):
    """Per-layer shell extents and length, independent of seam split points."""
    layers = defaultdict(list)
    for x0, y0, x1, y1, z, feature, *_ in segments:
        if feature in ("WALL-OUTER", "WALL-INNER"):
            layers[z, feature].append((x0, y0, x1, y1))
    return {key: (min(min(a, c) for a, _, c, _ in paths), min(min(b, d) for _, b, _, d in paths),
                  max(max(a, c) for a, _, c, _ in paths), max(max(b, d) for _, b, _, d in paths),
                  sum(math.hypot(c - a, d - b) for a, b, c, d in paths))
            for key, paths in layers.items()}


def verify_paths(raw, width, adhesion, supported):
    with TemporaryDirectory(prefix="makervault-cura-nozzle-controls-") as tmp:
        path = Path(tmp) / "slice.gcode"
        path.write_bytes(raw)
        return _auxiliary_paths(path, width, adhesion, supported)


CANTILEVER_POSE = {"x_mm": 10, "y_mm": 10, "rotation_deg": 0, "scale_percent": 100}
PAIR_CUBE_POSE = {**CANTILEVER_POSE, "x_mm": -48, "y_mm": -53}
PAIR_CENTRES = ((127.5, 127.5), (69.5, 64.5))


def verify_pair_paths(raw, width, adhesion, supported):
    """Attribute both real model and adhesion geometry on a separated plate."""
    walls = defaultdict(list)
    pads = []
    wall_z = None

    def wall(name, tool, start, end):
        _require(name in (b"INPUT", b"MODEL_1") and tool == 0, "The pair lost a named T0 model.")
        walls[name].append((start[b"X"], start[b"Y"], end[b"X"], end[b"Y"], wall_z))

    def flow(tool, a, b, z, feature, extrusion):
        nonlocal wall_z
        if feature == b"WALL-OUTER":
            wall_z = z  # This callback precedes the named wall observer for the same move.
        if feature == b"SKIRT":
            _require(tool == 0, "An adhesion path used another tool.")
            pads.append((a, b, z, extrusion))

    with TemporaryDirectory(prefix="makervault-cura-nozzle-plain-pair-") as tmp:
        path = Path(tmp) / "pair.gcode"
        path.write_bytes(raw)
        aux = _auxiliary_paths(path, width, adhesion, supported, support_only=True)
        inspect_cura_gcode_tools(path, _observe_flow=flow, _observe_object_wall=wall)

    def crossings_at(y, z):
        return sorted({round(a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]), 3)
                       for a, b, layer, _ in pads if layer == z and min(a[1], b[1]) <= y < max(a[1], b[1])})

    model_report = []
    for name, (x, y), count in zip((b"INPUT", b"MODEL_1"), PAIR_CENTRES, (60, 50), strict=True):
        moves = walls[name]
        layers = sorted({move[4] for move in moves})
        _require(len(layers) == count and all(abs(b - a - .2) < .001 for a, b in zip(layers, layers[1:])),
                 f"The named model lost normal Cura layers: {name!r} {layers}")
        xs = [a for row in moves for a in (row[0], row[2])]
        ys = [a for row in moves for a in (row[1], row[3])]
        bounds = [[min(xs), max(xs)], [min(ys), max(ys)]]
        _require(all(abs((lo + hi) / 2 - c) < .015 and abs(hi - lo - (20 - width)) < .025
                     for (lo, hi), c in zip(bounds, (x, y), strict=True)), f"The named model moved: {name!r} {bounds}")
        model_report.append({"model": name.decode(), "wall_moves": len(moves), "layers": count, "bounds_mm": bounds})
        if adhesion == "brim":
            # Brim follows each base. Check each model's outward face,
            # away from the cantilever's overhang/support footprint.
            left = bounds[0][0]
            coords = [cx for cx in crossings_at(y, .2) if left - 14 < cx < left]
            tracks = math.ceil(8 / width)
            gaps = [b - a for a, b in zip(coords, coords[1:])]
            _require(len(coords) == tracks and abs(left - coords[-1] - width) < .035
                     and all(abs(gap - width) < .025 for gap in gaps),
                     f"Wrong adhesion on a named Cura model: {name!r} {coords}")
            model_report[-1]["model_brim"] = {"tracks": tracks, "pitch_mm": round(sum(gaps) / len(gaps), 3)}
    if adhesion == "brim":
        _require({row[2] for row in pads} == {.2}, "Cura brim left the first layer.")
    if adhesion == "skirt":
        # Cura emits one shared skirt around the first-layer footprints,
        # not a separate outline around each object's entire XY extent.
        # Verify its outer ends independently, including when it extends
        # to cover the normal supports next to the cantilever.
        _require({row[2] for row in pads} == {.2, .4, .6}, "Native skirt lost its three layers.")
        end_tracks = [crossings_at(PAIR_CENTRES[1][1], .2)[:3], crossings_at(PAIR_CENTRES[0][1], .2)[-3:]]
        for tracks in end_tracks:
            _require(len(tracks) == 3 and all(abs(b - a - width) < .025 for a, b in zip(tracks, tracks[1:])),
                     f"Wrong native skirt spacing: {end_tracks}.")
        right_foot = max(x for move in walls[b"INPUT"] if move[4] == .2 for x in (move[0], move[2]))
        left_foot = model_report[1]["bounds_mm"][0][0]
        _require(9.8 <= left_foot - end_tracks[0][-1] <= 10.8 and end_tracks[1][0] - right_foot >= 9.8,
                 f"Native skirt no longer surrounds both model bases: {end_tracks}")
        aux["shared_skirt"] = {"first_layer_x_crossings_mm": end_tracks, "layers_mm": [.2, .4, .6]}
    if adhesion == "none":
        if supported:
            _require(len(pads) > 20 and all(z == .2 and 124 < p[0] < 139 and 115 < p[1] < 140
                                            for a, b, z, _ in pads for p in (a, b)),
                     "No-adhesion pair left anything other than the support's own first-layer brim.")
            aux["support_brim_paths"] = len(pads)
        else:
            _require(not pads, "Supports-off/adhesion-off pair still emitted auxiliary paths.")
    return {**aux, "named_models": model_report}


def verify(store, *, pair=False):
    if store.name != "cura-versions":
        raise ValueError("Choose an isolated signed Cura version store.")
    runtime, record = read_qualified_cura_version(store, VERSION)
    receipt = record["source_receipt_sha256"]
    plate = signed_cura_plate(runtime, VERSION, MACHINE, receipt=receipt)
    def prepared(pose, mesh):
        return base64.b64encode(build_placed_stl([(pose, mesh)], bed_width=plate.width, bed_depth=plate.depth)).decode()

    cantilever = prepared(CANTILEVER_POSE, _stl(_cantilever()))
    payloads = ({"pair": [cantilever, prepared(PAIR_CUBE_POSE, _cube_fixture())]} if pair else
                {"cube": [prepared(CANTILEVER_POSE, _cube_fixture())], "cantilever": [cantilever]})
    token = secrets.token_urlsafe(32)
    finished = Event()

    class Handler(service.Handler):
        def do_POST(self):
            if self.path != PREVIEW_PATH:
                return self._json(404, {"error": "Not found."})
            try:
                combined_service.block_worker_outbound_connections()
                return super().do_POST()
            finally:
                finished.set()

    with (patch.object(combined_service, "INSTALLER_UID", os.geteuid()),
          patch.object(worker, "WORKER_UID", os.geteuid()),
          patch.object(worker, "ENGINE_STORE", store.parent),
          patch.object(service, "CURA_PREVIEW_SANDBOXED", True),
          patch.dict(os.environ, {PREVIEW_OPT_IN: "1", "SLICER_WORKER_TOKEN": token}),
          loopback(Handler) as origin):
        def request(payload):
            finished.clear()
            req = Request(origin + PREVIEW_PATH, data=json.dumps(payload).encode(),
                          headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
            try:
                with urlopen(req, timeout=90) as reply:
                    return reply.status, json.load(reply)
            except HTTPError as exc:
                with exc:
                    return exc.code, json.load(exc)
            finally:
                # The HTTP bytes can arrive just before the handler releases
                # its worker slot. Await full handler return between fixtures.
                _require(finished.wait(5), "Signed control test handler did not finish.")

        results = {}
        for width, variant, tool_quality in ((.4, STOCK_VARIANT, STOCK_VARIANT_QUALITY), (.6, VARIANT, VARIANT_QUALITY)):
            selected = {"version": VERSION, "machine": MACHINE, "receipt": receipt, "quality": QUALITY,
                        "material": MATERIAL, "variant_path": variant, "variant_quality_path": tool_quality}
            witnesses = {}
            for label, meshes in payloads.items():
                status, baseline = request(dict(selected, models=meshes, scope=NOZZLE_PLACED_SCOPE))
                _require(status == 200 and "plate_controls" not in baseline, f"Legacy nozzle control failed ({status}).")
                for adhesion in ("skirt", "brim", "none"):
                    for auto in (False, True):
                        controls = {"adhesion": adhesion, "auto_supports": auto}
                        wire = dict(selected, scope=NOZZLE_CONTROLS_SCOPE, models=meshes, plate_controls=controls)
                        status, answer = request(wire)
                        _require(status == 200 and answer["scope"] == NOZZLE_CONTROLS_SCOPE
                                 and answer["receipt"] == receipt and answer["plate_controls"] == controls
                                 and answer["nozzle"]["diameter_mm"] == width,
                                 f"Signed plate controls rejected for {width} {label} {controls}: {status} {answer.get('error')}")
                        raw = base64.b64decode(answer["gcode"], validate=True)
                        digest = hashlib.sha256(raw).hexdigest()
                        _require(digest == answer["gcode_sha256"], "Native G-code digest changed.")
                        if adhesion == "skirt" and not auto:
                            _require(digest == baseline["gcode_sha256"], "Explicit skirt and supports-off changed signed defaults.")
                        if pair:
                            walls = answer.get("nozzle_model_wall_moves")
                            _require(isinstance(walls, list) and len(walls) == 2 and min(walls) >= 150,
                                     "Worker did not certify both named models.")
                            report = verify_pair_paths(raw, width, adhesion, auto)
                            _require(walls == [model["wall_moves"] for model in report["named_models"]],
                                     "Named model acceptance counts diverged from the G-code.")
                        else:
                            report = verify_paths(raw, width, adhesion, auto and label == "cantilever")
                        witnesses[f"{label}-{adhesion}-{auto}"] = {**report, "gcode_sha256": digest}
            for bad in (dict(wire, scope=NOZZLE_PLACED_SCOPE), dict(wire, models=[wire["models"][0]] * 3),
                        dict(wire, brush={}), dict(wire, cutters=[]),
                        dict(wire, plate_controls={"adhesion": "raft", "auto_supports": True, "raft_margin": 0}),
                        dict(wire, plate_controls={"adhesion": "unknown", "auto_supports": True}),
                        dict(wire, plate_controls={"adhesion": "skirt", "auto_supports": 1})):
                status, result = request(bad)
                _require(status == 422 and "gcode" not in result, f"Out-of-scope options returned G-code: HTTP {status}")
            if pair:
                edge_model = prepared({**PAIR_CUBE_POSE, "x_mm": 10.5 - plate.width / 2}, _cube_fixture())
                status, result = request(dict(selected, scope=NOZZLE_CONTROLS_SCOPE, models=[cantilever, edge_model],
                                              plate_controls={"adhesion": "skirt", "auto_supports": True}))
                _require(status == 422 and result.get("reason") == "cura-plate-placement" and "gcode" not in result,
                         f"Pair whose skirt clips the signed bed did not fail placement: HTTP {status} {result.get('reason')}")
            results[str(width)] = witnesses
    return {"machine": MACHINE, "receipt": receipt, "variants": results, "printer_submission_verified": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path)
    parser.add_argument("--pair", action="store_true", help="Verify two separated native models.")
    args = parser.parse_args()
    print(json.dumps(verify(args.store.resolve(), pair=args.pair), indent=2, sort_keys=True))

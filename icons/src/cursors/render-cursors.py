#!/usr/bin/env python3
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

# Render the cursor theme from source-cursors.svg and aliases.list

import copy
import io
import json
import logging
import math
import re
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

from PIL import Image

HERE = Path(__file__).resolve().parent
THEME = HERE.parents[1] / 'Yaru'
NOMINAL_SIZE = 24
SIZES = (24, 32, 48, 64, 96)
# Spinner frames per turn, and ms per frame
FRAMES = 60
DELAY = 16
THUMBNAIL = 32

SVG = '{http://www.w3.org/2000/svg}'
XLINK = '{http://www.w3.org/1999/xlink}'
LABEL = '{http://www.inkscape.org/namespaces/inkscape}label'

# Image of a frame by its width
Frame = dict[int, Image.Image]

log = logging.getLogger('render-cursors')


class Cursor(NamedTuple):
    name: str
    hotspot: tuple[float, float]
    canvas: float
    # One SVG per frame
    frames: list[str]

    @property
    def animated(self) -> bool:
        return len(self.frames) > 1

    @property
    def extension(self) -> str:
        return '.ani' if self.animated else '.cur'

    @property
    def stems(self) -> list[str]:
        if not self.animated:
            return [self.name]
        return [f'{self.name}-{i:02}' for i in range(1, len(self.frames) + 1)]

    @property
    def widths(self) -> dict[int, int]:
        # Xcursor images may exceed the nominal size
        return {size: math.floor(self.canvas * size / NOMINAL_SIZE)
                for size in SIZES}

    def scaled_hotspot(self, scale: float) -> tuple[int, int]:
        x, y = self.hotspot
        return math.floor(x * scale), math.floor(y * scale)


def number(value: float) -> float:
    return int(value) if value.is_integer() else round(value, 3)


def labelled(layer: ET.Element) -> dict[str, ET.Element]:
    # Children of a layer by label
    items: dict[str, ET.Element] = {}
    for item in layer:
        label = item.get(LABEL, '')
        if item.get('transform') or label in items:
            sys.exit(f'{layer.get(LABEL)}: {label} is there twice, '
                     'or has a transform')
        items[label] = item
    return items


def references(element: ET.Element) -> Iterator[str]:
    for item in element.iter():
        for key, value in item.items():
            yield from re.findall(r'url\(["\']?#([^)"\']+)', value)
            if key in {'href', f'{XLINK}href'}:
                yield value.removeprefix('#')


def clean(element: ET.Element) -> None:
    # Drop editor-only attributes
    for item in element.iter():
        for key in list(item.attrib):
            if key.startswith('{') and not key.startswith(XLINK):
                del item.attrib[key]


def definitions(art: ET.Element, ids: dict[str, ET.Element]) -> ET.Element:
    # Collect clones, gradients and filters, recursively
    found: dict[str, ET.Element] = {}
    needed = list(references(art))
    while needed:
        ref = needed.pop()
        if ref not in found:
            found[ref] = copy.deepcopy(ids[ref])
            needed.extend(references(found[ref]))
    defs = ET.Element(f'{SVG}defs')
    defs.extend(found[ref] for ref in sorted(found))
    return defs


def centre(dot: ET.Element, x: float, y: float) -> tuple[float, float]:
    # Relative to the tile at x, y
    return (number(float(dot.get('cx', '')) - x),
            number(float(dot.get('cy', '')) - y))


def split() -> Iterator[Cursor]:
    ET.register_namespace('', SVG[1:-1])
    ET.register_namespace('xlink', XLINK[1:-1])
    root = ET.parse(HERE / 'source-cursors.svg').getroot()
    ids = {item.get('id', ''): item for item in root.iter()}
    layers = {layer.get(LABEL): layer for layer in root.findall(f'{SVG}g')}
    cursors = {item.get(LABEL, ''): item for item in layers['cursors']}
    hotspots = labelled(layers['hotspots'])
    slices = labelled(layers['slices'])
    missing = cursors.keys() ^ slices.keys() | slices.keys() - hotspots.keys()
    if missing:
        sys.exit(f'Not in all layers: {missing}')

    for name, tile in slices.items():
        x, y, size = (float(tile.get(key, ''))
                      for key in ('x', 'y', 'width'))

        art = copy.deepcopy(cursors[name])
        svg = ET.Element(f'{SVG}svg', width=f'{size:g}', height=f'{size:g}',
                         viewBox=f'0 0 {size:g} {size:g}')
        defs = definitions(art, ids)
        if len(defs):
            svg.append(defs)
        # Skip the wrapper if the layer is just moved to its tile
        if art.get('transform') == f'translate({x:g} {y:g})':
            svg.extend(art)
        else:
            ET.SubElement(svg, f'{SVG}g',
                          transform=f'translate({-x:g} {-y:g})').append(art)
        busy = next((group for group in svg.iter(f'{SVG}g')
                     if group.get(LABEL) == 'busy'), None)
        clean(svg)
        ET.indent(svg)

        frames = []
        if busy is None:
            frames.append(ET.tostring(svg, encoding='unicode') + '\n')
        else:
            cx, cy = centre(hotspots[f'{name} spinner'], x, y)
            # Stop one step before the full turn, so that it loops evenly
            for i in range(FRAMES):
                busy.set('transform',
                         f'rotate({360 * i / FRAMES:g} {cx} {cy})')
                frames.append(ET.tostring(svg, encoding='unicode') + '\n')
        log.info('  %s: %gpx canvas, %d frame(s)', name, size, len(frames))
        yield Cursor(name, centre(hotspots[name], x, y), size, frames)


def write_scalable(folder: Path, cursor: Cursor) -> None:
    folder.mkdir()
    metadata = []
    for stem, svg in zip(cursor.stems, cursor.frames, strict=True):
        (folder / f'{stem}.svg').write_text(svg, encoding='utf-8')
        entry = {
            'filename': f'{stem}.svg',
            'nominal_size': NOMINAL_SIZE,
            'hotspot_x': cursor.hotspot[0],
            'hotspot_y': cursor.hotspot[1],
        }
        if cursor.animated:
            entry['delay'] = DELAY
        metadata.append(entry)
    (folder / 'metadata.json').write_text(
        json.dumps(metadata, indent=2) + '\n', encoding='utf-8')


def render(exports: dict[Path, list[int]], output: Path) -> dict[str, Frame]:
    # One process for all: parallel Inkscapes crash on their D-Bus name
    # The PNGs are only read back: no need to compress them
    actions = ['export-png-compression:0']
    files: dict[str, dict[int, Path]] = {}
    for svg, widths in exports.items():
        files[svg.stem] = {width: output / f'{svg.stem}-{width}.png'
                           for width in widths}
        actions.append(f'file-open:{svg}')
        for width, file in files[svg.stem].items():
            actions += [f'export-filename:{file}', f'export-width:{width}',
                        f'export-height:{width}', 'export-do']
        actions.append('file-close')

    count = sum(len(group) for group in files.values())
    log.info('Rendering %d PNGs from %d SVGs...',
             count, len(exports))
    result = subprocess.run(
        ['inkscape', '--shell'], input='\n'.join([*actions, 'quit']),
        check=False, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True)
    # Inkscape returns 0 even if an action fails
    missing = [file.name for group in files.values()
               for file in group.values() if not file.exists()]
    if result.returncode or missing:
        sys.exit(f'{result.stdout}\ninkscape returned {result.returncode}, '
                 f'{len(missing)} images missing: {" ".join(missing[:5])}')
    return {stem: {width: load(file) for width, file in group.items()}
            for stem, group in files.items()}


def load(file: Path) -> Image.Image:
    with Image.open(file) as image:
        return image.convert('RGBA')


def bgra(image: Image.Image) -> bytes:
    # Pixels as both formats store them
    r, g, b, a = image.split()
    return Image.merge('RGBA', (b, g, r, a)).tobytes()


def xcursor(cursor: Cursor, frames: list[Frame]) -> bytes:
    kind = 0xfffd0002
    delay = DELAY if cursor.animated else 0
    count = len(SIZES) * len(frames)
    contents, chunks = bytearray(), bytearray()
    for size, width in cursor.widths.items():
        hotspot = cursor.scaled_hotspot(size / NOMINAL_SIZE)
        for frame in frames:
            contents += struct.pack('<3I', kind, size,
                                    16 + 12 * count + len(chunks))
            chunks += struct.pack('<9I', 36, kind, size, 1, width, width,
                                  *hotspot, delay)
            chunks += bgra(frame[width].convert('RGBa'))
    header = struct.pack('<4s3I', b'Xcur', 16, 0x10000, count)
    return header + contents + chunks


def png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, 'PNG', optimize=True)
    return buffer.getvalue()


def bitmap(image: Image.Image) -> bytes:
    # Bottom-up bitmap, then a 1-bit transparency mask
    size = image.width
    image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    mask = image.getchannel('A').point(lambda a: 255 * (a <= 127))
    rows = mask.convert('1').tobytes()
    stride = (size + 7) // 8
    padding = bytes(-stride % 4)
    header = struct.pack('<3I2H6I', 40, size, size * 2, 1, 32, *[0] * 6)
    return header + bgra(image) + b''.join(
        rows[i:i + stride] + padding for i in range(0, len(rows), stride))


def cur(cursor: Cursor, frame: Frame) -> bytes:
    # Windows 10 rejects PNG in .cur and large bitmaps in .ani
    encode = png if cursor.animated else bitmap
    entries, data = bytearray(), bytearray()
    for size in reversed(SIZES):
        pixels = encode(frame[size])
        entries += struct.pack('<4B2H2I', size, size, 0, 0,
                               *cursor.scaled_hotspot(size / cursor.canvas),
                               len(pixels), 6 + 16 * len(SIZES) + len(data))
        data += pixels
    return struct.pack('<3H', 0, 2, len(SIZES)) + entries + data


def chunk(name: bytes, data: bytes) -> bytes:
    return name + struct.pack('<I', len(data)) + data + bytes(len(data) % 2)


def ani(icons: list[bytes]) -> bytes:
    # Windows counts in 1/60 s
    ticks = max(1, round(DELAY * 60 / 1000))
    header = struct.pack('<9I', 36, len(icons), len(icons), 0, 0, 32, 1,
                         ticks, 1)
    frames = b''.join(chunk(b'icon', icon) for icon in icons)
    return chunk(b'RIFF', b'ACON' + chunk(b'anih', header)
                 + chunk(b'LIST', b'fram' + frames))


def write_bitmaps(folder: Path, cursor: Cursor, frames: list[Frame],
                  pool: ThreadPoolExecutor) -> None:
    log.info('  %s, %s%s', cursor.name, cursor.name, cursor.extension)
    (folder / cursor.name).write_bytes(xcursor(cursor, frames))
    icons = list(pool.map(lambda frame: cur(cursor, frame), frames))
    (folder / f'{cursor.name}{cursor.extension}').write_bytes(
        ani(icons) if cursor.animated else icons[0])


def read_aliases(cursors: dict[str, Cursor]) -> dict[str, Cursor]:
    aliases = {}
    lines = (HERE / 'aliases.list').read_text(encoding='utf-8').splitlines()
    for line in lines:
        target, alias = line.split()
        if target not in cursors or alias in cursors or alias in aliases:
            sys.exit(f'aliases.list: cannot link {alias} to {target}')
        aliases[alias] = cursors[target]
    return aliases


def recreate(folder: Path) -> None:
    if folder.exists():
        log.info('Removing %s', folder)
        shutil.rmtree(folder)
    folder.mkdir()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format='%(message)s')

    if not shutil.which('inkscape'):
        sys.exit('inkscape not found')

    # Validate the source before removing anything
    log.info('Reading %s', HERE / 'source-cursors.svg')
    cursors = {cursor.name: cursor for cursor in split()}
    aliases = read_aliases(cursors)
    animated = sum(cursor.animated for cursor in cursors.values())
    log.info('Found %d cursors (%d animated) and %d aliases',
             len(cursors), animated, len(aliases))

    scalable, bitmaps = THEME / 'cursors_scalable', THEME / 'cursors'
    log.info('Writing SVG cursors to %s', scalable)
    recreate(scalable)
    exports = {}
    for cursor in cursors.values():
        write_scalable(scalable / cursor.name, cursor)
        widths = sorted({*SIZES, *cursor.widths.values()})
        for stem in cursor.stems:
            exports[scalable / cursor.name / f'{stem}.svg'] = widths

    recreate(bitmaps)
    images = render(exports, bitmaps)

    log.info('Writing Xcursor and Windows cursors to %s', bitmaps)
    recreate(bitmaps)
    # Pillow compresses PNGs outside the GIL
    with ThreadPoolExecutor() as pool:
        for cursor in cursors.values():
            frames = [images[stem] for stem in cursor.stems]
            write_bitmaps(bitmaps, cursor, frames, pool)
    # Cinnamon's theme preview
    log.info('Writing %s', HERE / 'thumbnail.png')
    images['default'][THUMBNAIL].save(HERE / 'thumbnail.png')

    log.info('Linking %d aliases', len(aliases))
    for alias, cursor in aliases.items():
        log.info('  %s -> %s', alias, cursor.name)
        (scalable / alias).symlink_to(cursor.name)
        (bitmaps / alias).symlink_to(cursor.name)
        (bitmaps / f'{alias}{cursor.extension}').symlink_to(
            f'{cursor.name}{cursor.extension}')

    log.info('Done: %d cursors, %d aliases', len(cursors), len(aliases))


if __name__ == '__main__':
    main()

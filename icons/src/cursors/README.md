## Cursor Theme Source

- Do not edit cursor assets directly (i.e. those in the "Yaru" folder)!
- To modify the cursors, edit the [source SVG](./source-cursors.svg) and render them with [render-cursors.py](./render-cursors.py).
- To edit and render them you'll need `inkscape` (a recent one, with `--actions-file`) and `python3-pil` installed.

## Rendering

Run `./render-cursors.py`, or `ninja -C build render-cursors`, and commit the result. It rewrites:

 - [`Yaru/cursors_scalable`](../../Yaru/cursors_scalable): the SVG cursors, for desktops that can load them (KDE Plasma's KWin). Each has a directory with the SVG, or one for each frame, and a `metadata.json`, in [KDE's format](https://invent.kde.org/plasma/breeze/-/blob/master/cursors/svg-cursor-format.md)
 - [`Yaru/cursors`](../../Yaru/cursors): the fallback for everything else, at 24, 32, 48, 64 and 96px. The Xcursor files have no extension, the Windows ones are `.cur`, or `.ani` if animated
 - `thumbnail.png`: Cinnamon's preview of the theme

Other names of a cursor are links to it, listed in [aliases.list](./aliases.list) as `cursor alias`.

## Cursor SVG source

The source SVG has these layers, where the same label means the same cursor:

 - `hotspots` has a red dot at the exact point where each cursor is active (hidden by default)
 - `slices` has the square that is the canvas of each cursor (hidden by default). It is 24px, or 30px for the cursors with a badge, so that their pointer keeps its size
 - `cursors` has a layer for each cursor, with its `shadows` and `shapes`
 - `labels` are just labels

The pointer and the fist of the cursors with a badge are clones: edit them in `default` and `dnd-none`, and all the others follow.

The busy cursors, `wait` and `progress`, also have a `busy` layer. It is drawn once, and turned by 6&deg; for each of the 60 frames, around the green dot in `hotspots`.

To add a cursor, add a layer in `cursors`, a square in `slices` and a dot in `hotspots`, all with its name as the label.

## CSS Cursors test

The [csscursors.html](./csscursors.html) let's you see your browser's cursor style and where the HOTSPOT is simply by hover over the boxes containing the CSS cursor name. In `CURSORNAMES.md` you'll find the naming specification and a description of the cursors.

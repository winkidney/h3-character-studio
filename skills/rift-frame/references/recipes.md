# Recipes

## Try it without a GPU

```bash
rift-frame library list                        # cases of the online library; `library refresh` asks again
rift-frame library open moon --example         # its finished clips: downloads once, then opens offline
rift-frame project show                        # "finished" lists the versions
rift-frame clip sheet VERSION --out review.png # then look at review.png
rift-frame post set --on --profile auto        # one palette for all clips
rift-frame export run ./out --zip
```

## Eight directions of walking and running

```bash
rift-frame project new ./hero --name Hero --motions basic     # walk, run, breathing idle
for d in N NE E SE S SW W NW; do
  rift-frame image import refs/$d.png --role direction --direction $d --fix
done
rift-frame image import refs/design.png --role design
rift-frame action list
rift-frame action set Walk --directions N,NE,E,SE,S,SW,W,NW
rift-frame generate Walk --directions S        # one direction first; review it with the user
rift-frame generate Walk --directions N,NE,E,SE,SW,W,NW
```

A direction that turned out badly gets its own seed: `rift-frame action set Walk --direction NE --seed 42`, then
`generate Walk --directions NE`. The newest version is used from then on; `export pin` goes back to an earlier one.

Compare all directions at the same size. Character height, camera distance and step rhythm should match.

## Frames made elsewhere

Look at the frames first. If they face another way or show another motion than the user said, tell the user before going on.

```bash
rift-frame project new ./slash --name Slash --motions original
rift-frame source import ./frames --mode rgba --direction E --fps 12 --name Slash   # sorts by number
rift-frame pixels set CLIP --sizes 64,128 --start 2 --no-loop   # drops the first two frames; one-shots do not loop
rift-frame pixels run CLIP
rift-frame clip sheet VERSION --size 64 --out review.png        # numbered from 0 again after trimming
rift-frame export run ./out
```

Transparent frames use `--mode rgba`. Opaque ones use `--mode toonout`, which needs the local runtime and its weights.
Without them, `source matte-export` hands the frames to the user for the matting workshop and `source matte-import` takes them back.

## Generate with a hosted service

No GPU needed, but each clip may cost money. Tell the user which clips you are about to generate and wait for a yes.

```bash
rift-frame engine set --engine api --provider minimax
# The user stores the key in their own terminal: rift-frame engine api-key minimax
rift-frame engine show                         # says whether a key is stored
rift-frame generate Walk --directions S
```

ModelScope also needs `engine set --publish-pictures`, which lets anyone read the uploaded references. Ask for that by itself.

## Use the export in a game engine

There is no engine-specific export. Each clip and size has its own folder with `animation.json`: `loop`, `pivot`, and per
frame `duration_ms` and `region`, the frame's x, y, width and height in `atlas.png`.

- Godot: add `frames/*.png` to a SpriteFrames resource, or cut the sheet by `region`.
- The sheet keeps a 1 px border around every frame, so it is not a plain grid of the sprite size.
- `animation.json` names only what was exported: `path` needs the `frames` format, `region` the `atlas` format.

## When something fails

| Sign | Do |
| --- | --- |
| `startup.busyGui`, `startup.busyCli` | Ask the user to close the app, or wait for the other command |
| `startup.legacyData` | Ask the user to open the desktop app once; it moves the old data |
| `h3Setup.*` from `generate` | `setup show` says what is missing. Nothing was queued |
| `cli.imageIssues` | `values.issues` lists them. Use `--fix`, or `--accept` if the advice does not matter |
| Matting failed | `pixels failure TASK`, then `pixels run CLIP --edge SUGGESTED` and look at the edges |
| Task `interrupted` | `queue retry TASK` |
| Task `reconcile` | The service may have accepted it already. `queue run` looks it up; do not generate it again |
| `cli.package` | That command needs the uv installation |

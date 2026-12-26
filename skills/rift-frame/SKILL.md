---
name: rift-frame
description: Drive Rift Frame through the `rift-frame` CLI to turn character references into game-ready pixel sprite animations. Use to generate walk, run, idle or custom motions with H3, matte or pixelate animation frames, review clips, unify palettes, or export sprite sheets. 用于像素角色动画、八向走跑、序列帧抠图、像素化、统一色板、导出精灵图集。
---

# Rift Frame CLI

`rift-frame` does everything the Rift Frame desktop app does, on the same projects and settings. The user can open your
work in the app afterwards, and you can continue theirs.

- `rift-frame <command> --help` is the source of truth for options. Read it before a command's first use.
- Which command does what: [references/cli.md](references/cli.md). Worked examples: [references/recipes.md](references/recipes.md).
- Command not found? The desktop app installs it: Settings > General > Command-line tool. Or, with uv:
  `uv tool install --python 3.12 git+https://github.com/SlassGear/rift-frame`. Ask before installing.

## Output

- stdout is one JSON document with absolute paths. stderr has one JSON progress line at a time.
- Exit 0: done. 2: failed; the last stderr line has `error` and a stable `key`, and wrong options print usage instead.
  130: stopped.
- When a task fails, stdout still lists every task, with `status: "failed"`.
- Clips, versions, motions and tasks accept a full id, the start of one, or an exact name.
- Commands use the most recently opened project; pass `--project DIR` when more than one is around.

## Rules

1. **One user at a time.** The app and a command cannot share the data folder. On `startup.busyGui`, ask the user to close
   the app. On `startup.busyCli`, wait. Never kill the process or delete the lock file.
2. **Ask first** before anything that costs money, publishes, downloads a lot or deletes:
   - `generate`, `queue run` or `queue retry` while `engine show` says `api`: every clip may be billed;
   - `engine set --publish-pictures`: the service makes uploaded pictures publicly readable;
   - `setup online`, `setup models --download`: about 50 GB. Other downloads (`setup pack`, `setup optional-models`,
     `engine install-tela`) are large too.
   - `queue delete`, `project delete`: records and files are gone for good. Show the user what the command prints without
     `--yes` first, above all for clips that finished; `project hide` keeps the files.
   `--yes` states that the user agreed; do not add it on your own.
3. **Never handle API keys.** Have the user run `rift-frame engine api-key PROVIDER` in their own terminal. Do not ask for
   the key in the conversation.
4. **Run long work in the background.** Generation takes minutes per clip. `rift-frame status` works meanwhile; no other
   command does. Interrupting a command cancels its own tasks.
5. **`done` is not `good`.** It says the files exist. Look at the clip (step 6), and leave final approval to the user.

## Workflow

1. **Look around.** `rift-frame status`, then `rift-frame setup show` and `rift-frame engine show` if you will generate.
   Done when nothing else uses the data folder and you know whether H3 is available. Without it, work with a case's finished example or
   with frames made elsewhere ([recipes](references/recipes.md)).
2. **Open a project.** `project new DIR --name NAME`, `project open DIR`, or `library open ID DIR` for a case.
   Done when `project show` describes the right project.
3. **Add references.** One transparent full-body PNG per direction:
   `image import front.png --role direction --direction S --fix`; the character design with `--role design`.
   For a character smaller than the canvas's usual height the command stops and asks for `--fit`. Show the user the
   `canvas` and `natural` previews of `image check` and let them choose: `canvas` enlarges it for H3 without adding detail;
   `original` keeps it small, and with it every direction of the motion. `first_frame` in `action list` names what holds a motion down.
   After replacing or removing a picture, read `old_references` in the answer: motions, waiting tasks and a template's
   character that still use earlier pictures, each with the command that changes it. Tell the user before changing them.
   Done when `directions` lists every direction you need. Look at the PNGs: facing and identity are yours to check.
4. **Plan motions.** A new project already has some; see `action list`. Then `action add`, `action set`, `action remove`.
   `action prompt MOTION --direction S` prints what H3 will be told.
   Done when each motion has the directions, length and prompt you want.
5. **Generate.** Start with one direction: `generate Walk --directions S`. Clips are matted and pixelated as well unless
   the motion says otherwise.
   Done when `status` is `done` and `finished` lists versions. On a matting failure, see `pixels failure TASK`.
6. **Review.** `clip sheet VERSION --out sheet.png`, then open the picture. Check facing, identity, limbs, feet on the
   ground, clean edges and the loop seam. Bad motion needs a new seed or prompt; bad edges need `pixels set`, then
   `pixels run`.
   Done when you would show it to the user, and have. Then generate the other directions.
7. **Finish.** Trim with `pixels set CLIP --start A --stop B` and `pixels run CLIP`; both count raw frames from 0. For one palette across all clips:
   `post set --on`, and look at the sheet again.
   For a stepped, classic pixel-art feel and smaller files: `cadence set --on` keeps 12 frames per second; `--speed 0.5`
   holds each twice as long, which suits idles. `cadence set Idle --speed 0.5` changes one motion only. Offer it, do not decide it.
8. **Export.** `export plan` (also the shortest list of finished versions), then `export run OUT`, which makes a dated folder
   inside OUT. `--sizes 128` and `--formats atlas` narrow it down; the default writes frames, sprite sheet and WebP.
   Done when `folder` holds the sprites, `character.json` and `SHA256SUMS.txt`. Tell the user where, what you checked by
   eye and what you did not.

# Commands

Every command beside what it does in the desktop app. Options: `rift-frame <command> --help`.

## Projects and references

| Command | Desktop app | Notes |
| --- | --- | --- |
| `project list` | Recent projects | |
| `project new` | New project | `--preset` starts from a built-in character; `--motions original` starts with the fewest motions |
| `project open` | Open | Becomes the default project |
| `project sample` | Samples on the home page | Finished clips, no GPU. `--reset` needs `--yes` |
| `project show` | The canvas | Start here in an unknown project; `--full` for raw data |
| `project rename` | Project name | |
| `project character` | Character description | Text all motions share |
| `project hide`, `project restore` | Remove from project | Files stay on disk |
| `project delete` | Delete permanently | A raw clip takes its finished versions along. Prints what would go until `--yes` |
| `image check` | Check in the import window | |
| `image import` | Import PNG | `--fix` applies the offered fixes to a copy; `--accept` ignores advice; `--fit canvas\|original` is required for a small character: ask the user |
| `image set-identity` | Use as character design | |
| `image set-master` | Use for this direction | `--fit` as above |
| `image fit` | Fit to canvas / Keep original size | `--to canvas\|original`; takes directions or image ids |
| `image clear-master` | Remove this reference | The direction cannot be generated until it has another picture |
| `image use-own-character` | Use my own character | Clears what is left of a template's character |
| `canvas move` | Drag a card | Only for the look of the canvas |

## Motions

| Command | Desktop app | Notes |
| --- | --- | --- |
| `action list` | Motion cards | |
| `action templates` | Add motion | Kinds, ready-made motions, defaults |
| `action add` | Add motion | `custom` needs `--prompt detailed_description=...` |
| `action copy`, `action set`, `action remove` | Card menu, motion editor | Options left out stay as they are |
| `action from-recipe` | Use this recipe | Exact settings of an earlier clip |
| `action follow-project` | Follow the project | Drops a motion's own reference pictures |
| `action prompt` | Submitted prompt | Free; generates nothing |
| `motion list` | Reference motions | |
| `motion import` | Import video | Needs the local runtime |
| `motion set` | Interval, person, use | |
| `motion extract` | Extract poses | Needs `setup optional-models` |
| `motion approve` | Mark as reviewed | Look at the overlay first |
| `motion remove`, `motion retry-preview` | Same | |

## Clips

| Command | Desktop app | Notes |
| --- | --- | --- |
| `generate` | Generate | Minutes per clip, may be billed with the API engine. `--no-wait` only queues |
| `source list` | Raw clips on the finishing card | |
| `source import` | Import PNG frames | `--mode rgba` for transparent frames, `toonout` for opaque ones |
| `source pin`, `source unpin` | Choose the raw clip | Otherwise the newest is used |
| `source matte-export`, `source matte-import` | Matting workshop | ZIP exchange; the workshop itself needs a person |
| `pixels run` | Process | Without targets: every clip not finished yet |
| `pixels set` | Finishing settings | On a motion for all its clips, on a clip for that clip. Affects the next `pixels run`. `--stabilize` (off by default) removes pixels that flicker where the picture holds still |
| `pixels failure` | Why matting failed | Suggests an `--edge` value |
| `clip sheet` | Frame-by-frame preview | One numbered PNG; shows the palette pass when it is on |

## Palette

| Command | Desktop app | Notes |
| --- | --- | --- |
| `post show` | Post-processing card | |
| `post set` | Its switch and profile | Applies to previews and exports |
| `post preview` | Before and after | Saves nothing |
| `post colors`, `post pick` | Color list, eyedropper | |
| `post profile list`, `post profile save`, `post profile delete` | Profile library | |
| `post profile import`, `post profile export` | Profile files | |

## Cadence

Applied after the palette, to previews and exports only. Off by default.

| Command | Desktop app | Notes |
| --- | --- | --- |
| `cadence show` | Cadence card | With a version: each frame it plays and for how long |
| `cadence set` | The card, or "Adjust" under a finished version | Without a target: the project. With a motion or version: only that clip; `--reset` makes it follow the project again |
| `cadence frames` | Own frames | Hand-picked frame numbers and times. Belongs to one version; `--copy` takes them over to a newer one |
| `cadence export`, `cadence import` | "Edit frames…" | A `.beatcel` file for the timing editor at slassgear.com/apps/cadence, and its result. A person edits it; repaired pixels count at one size only |
| `cadence tool`, `cadence tool-update` | Settings | The editor page the desktop app opens |
| `cadence scores` | | How much each frame changes. A hint only; watch the clip before dropping frames |

## Export

| Command | Desktop app | Notes |
| --- | --- | --- |
| `export plan` | Export card | Versions and sizes that would be written |
| `export pin`, `export skip` | Choose or leave out versions | Otherwise the newest version of each clip |
| `export set` | Sizes and formats | Saved in the project |
| `export run` | Export | Creates a new folder inside the given one |

## Tasks

| Command | Desktop app | Notes |
| --- | --- | --- |
| `status` | Status in the top bar | Works while another command or the app runs |
| `queue list`, `queue show` | Task center | Running and waiting tasks carry `eta` (see below) |
| `queue run` | The app runs waiting tasks by itself | Runs everything waiting, also older generation tasks |
| `queue pause`, `queue resume` | Pause | |
| `queue cancel`, `queue retry`, `queue archive` | Same | `retry` sends the old pictures again; `--current-references` uses the project's current ones |
| `queue delete` | Delete, Delete all failed | Records and files, for good. Prints what would go until `--yes` |

`eta` holds Unix times in seconds. A running task has `began` and `elapsed`, and `finish` and `fraction` (the share done) once its pace or this computer's earlier tasks of the same kind give one; `partial` means part of the work has no timing yet, so `finish` is the earliest it can end; `overdue` means it already runs longer than usual. A waiting task has `start` and `finish` when every task ahead of it can be timed, and none while the queue is paused or when the command does not run the queue (`queue list`, `queue show`); `stopping` marks a task being cancelled. Timings come from tasks that finished on this computer, so the first task of a kind has none. While a command waits, each task line carries `eta` when the estimated minute changes.

## Library

| Command | Desktop app | Notes |
| --- | --- | --- |
| `library list`, `library refresh` | Case library; `--theme`, `--motion`, `--search` filter it | `refresh` goes online |
| `library open` | Start or open an example; `--mine` for a saved case | May download |
| `library export` | Share project | Writes a ZIP; uploads nothing |
| `library save`, `library import` | Keep the project, or a share ZIP, as one of your cases | Local only |
| `library rename`, `library remove` | Manage your cases | `remove` needs `--yes` |

## Setup

| Command | Desktop app | Notes |
| --- | --- | --- |
| `setup show` | Settings > H3 | What is missing |
| `setup check` | Check H3 | Starts the engine once |
| `setup online` | Download everything | About 50 GB |
| `setup sources` | Download sources | |
| `setup models` | Weights folder | `--folder` reuses weights; `--download` fetches about 50 GB |
| `setup optional-models` | Reference motion models | |
| `setup runtime` | Local runtime | Not in the packaged app |
| `setup pack` | GPU runtime | |
| `setup bundle` | Offline bundle | Only inspects without `--install` |
| `engine show`, `engine set` | Engine | `api` may cost money |
| `engine install-tela`, `engine api-tools` | Install | |
| `engine api-key` | API key | The user runs this one |
| `native open` | Open native ComfyUI | Runs until stopped; needs the local runtime and weights with any engine |
| `matting path`, `matting update` | Matting workshop | |
| `update` | Check for updates | |
| `skill install`, `skill path` | | This Skill |

Commands without a project (`extract`, `normals`, `assemble`, `postprocess` and others) work on plain files; see
`rift-frame --help`. Some need the uv installation.

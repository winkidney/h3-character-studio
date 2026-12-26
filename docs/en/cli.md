# CLI Reference

> 🌐 **English** | [简体中文](../cli.md)

`rift-frame` covers every capability of the desktop app. Both share the same worker and the same data directory: projects created from the CLI open directly in the desktop app, and vice versa. For per-command flags, run `rift-frame <command> --help`; this manual documents shared conventions across all commands.

## Installation

- **From Desktop App**: **Settings → General → Command-Line Tool**. It uses the Python runtime bundled with the desktop app and stays in sync automatically across app upgrades; see [Desktop Manual — Command-Line Tool](desktop.md#command-line-tool).
- **Via uv**: `uv tool install --python 3.12 git+https://github.com/SlassGear/rift-frame` installs the latest code from `main`; append `@<tag>` to pin a specific release. A `uv` install does not ship GPU runtime pack checksums and therefore cannot download runtime packs online, but it automatically reuses any runtime pack already installed by the desktop app in the default data directory, or you can point to a local environment with `rift-frame setup runtime`, or use the external H3 API.

The Python bundled inside the desktop app omits OpenCV, so `normals`, `verify-normals`, `assemble`, and `verify` fail with `cli.package` and require a `uv` or source install.

`rift-frame skill install` installs the Agent Skill into `~/.claude/skills` and `~/.agents/skills` (use `--agent` to target one, or `--project DIR` to install inside a repository). Run it again after upgrading Rift Frame to update; modified or third-party files are preserved unless `--force` is passed.

## Typical Workflow

```bash
rift-frame project new ./hero --name Hero --motions original
rift-frame image import front.png --role direction --direction S --fix
rift-frame action add idle-breathe --name Idle --directions S --seed 7
rift-frame generate Idle                         # Generate, auto-matte, and process pixels
rift-frame clip sheet <version-id> --out sheet.png  # Build a frame contact sheet for review
rift-frame export run ./out --zip
```

Without a GPU, list the online cases with `rift-frame library list` and open one's example with `rift-frame library open ID --example`: its clips are already finished, so no GPU is needed. The first time needs a connection for the list and the download; after that the example opens offline. To process frames drawn in another tool, import them with `rift-frame source import`.

| Command Group | Purpose |
| --- | --- |
| `project` `image` `canvas` | Projects, character traits, reference images, canvas layout |
| `action` `motion` | Action cards and prompt layers; reference videos |
| `generate` `source` `pixels` | Generation, raw clips, matting, and pixel processing |
| `clip` `post` `export` | Contact sheets, unified palette post-processing, export |
| `queue` `status` | Job queue; check what is currently holding the data directory |
| `library` | The online case library, your saved cases, sharing packages |
| `setup` `engine` `native` `matting` `update` | Runtime packs & weights, generation engine, ComfyUI, Null Matte, update check |
| `skill` | Agent Skill installation for AI coding agents |

For standalone file-based batch commands (`extract`, `normals`, `postprocess`, etc.) that run outside a Studio project, see the [CLI Runbooks](runbooks/01-install.md).

## Conventions

- **Output**: `stdout` emits exactly one JSON document with absolute file paths. Progress streams to `stderr` as one JSON object per line.
- **Exit codes**: `0` success, `2` failure, `130` interrupted. On failure, the last line of `stderr` is `{"status": "error", "error", "key", "values"}` where `key` is locale-independent. Invalid CLI arguments print standard parser usage and exit `2`. When a job fails during execution, `stdout` still returns per-job results with `"status": "failed"`.
- **Identifiers**: Actions, raw clips, processed versions, images, and jobs can be addressed by full ID, unique ID prefix, or exact name. Ambiguous matches fail and list candidates.
- **Project selection**: Commands target the most recently opened project by default; pass `--project DIR` to switch and make it the active recent project.
- **Confirmations**: Destructive actions that prompt in the desktop app and large file downloads require `--yes`.
- **Cancellation**: `Ctrl+C` or `SIGTERM` cancels only the jobs enqueued by the current command, leaving other queued jobs intact. Partial downloads are kept on disk and resume on the next run.

## Jobs & Waiting

When a character is noticeably shorter than the standard canvas height, `image import` and `image set-master` stop and ask you to specify `--fit canvas` (scale to fit canvas) or `--fit original` (keep original size). `image check` reports the measured height and outputs side-by-side first-frame previews; `image fit S --to canvas` lets you switch later at any time.

After replacing or deleting a reference image, `old_references` in the JSON output lists every action, queued job, and template asset still referencing the old image along with the exact command to update or clean each one.

`queue delete` and `project delete` permanently remove records and files; without `--yes`, they run as a dry run listing the count and approximate disk space to be freed.

`generate`, `pixels run`, and `queue retry` wait for completion by default and execute only the jobs they enqueued—never draining unrelated jobs left in the queue earlier. Pass `--no-wait` to enqueue only, then run `rift-frame queue run` (or open the desktop app) to process all pending jobs.

`generate` waits for H3 readiness first. If runtime packs, model weights, or an API key are missing, it fails immediately with a clear message without leaving stale jobs behind.

## Mutual Exclusion with the Desktop App

A single data directory can only be used by either the desktop app or one CLI command at a time. When locked, the CLI waits 3 seconds and then exits with an error identifying the holder:

- `startup.busyGui`: the desktop app is open—close it and retry;
- `startup.busyCli`: another CLI command is running—wait for it to finish or cancel it.

`rift-frame status` bypasses the lock so you can monitor long-running tasks. Desktop builds `0.10.0` and earlier do not register a lock and cannot be detected by the CLI—upgrade the desktop app first. Locks are scoped per data directory; do not open the same project folder from two different `--home` directories simultaneously.

The default data directory matches the desktop app. If only legacy H3 Character Studio data exists on disk, the CLI asks you to launch the desktop app once to complete the one-time migration.

## API Keys

`rift-frame engine api-key <provider>` reads the key from the `RIFT_FRAME_API_KEY` environment variable or `stdin`—never as a command-line argument—and never prints it back. Using the `api` engine may incur provider charges per generated clip. ModelScope requires publishing uploaded reference images publicly; acknowledge this first with `rift-frame engine set --publish-pictures`.

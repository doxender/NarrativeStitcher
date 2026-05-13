# NarrativeStitcher — CONTEXT

**Version:** v0.0.1 (Day-1 prototype scaffold)
**Status:** Active. Production tool for the studio's video output.
**Language:** Python 3.10+
**Key dependency:** ComfyUI running locally (default `http://127.0.0.1:8188`)

## What it is

CLI tool that produces N-segment narrative videos by driving ComfyUI's HTTP API. Reads a YAML script defining the segments, runs each through a template workflow, chains last-frame → next-start-image between segments, and concatenates the result.

See `WHY.md` for the origin story.

## Repo layout

```
NarrativeStitcher/
   README.md              user-facing intro + quickstart
   CONTEXT.md             this file (project standing rule)
   WHY.md                 origin story (per standing rule)
   CHANGELOG.md           version history
   stitcher.py            main script
   requirements.txt       Python deps
   sample_script.yaml     example script — copy and edit
   workflow_template_api.json  expected user-provided template
                          (must be ComfyUI "API Format" — see README)
   .gitignore             standard Python ignores
   outputs/               (generated) final videos + intermediates
   logs/                  (generated) per-run logs
```

## Architecture

Single-file CLI. No daemon, no UI, no DB. State lives in:
- The YAML script (input)
- The workflow template JSON (input)
- The `outputs/` directory (intermediates + final)
- The `logs/` directory (execution trace)

ComfyUI runs separately. Stitcher POSTs to `/prompt`, polls `/history`, downloads outputs via `/view`.

## Key design choices

- **API-format workflow required.** ComfyUI's `/prompt` endpoint takes API-format JSON, not the GUI-format JSON the workflow editor saves by default. User must enable Dev mode in ComfyUI settings to get the "Save (API Format)" option, or use ComfyUI's CLI export. README documents both paths.
- **Inject by node ID, not by name.** The stitcher references specific node IDs in the template (e.g., `52` = LoadImage, `6` = positive prompt). If the template changes node IDs, the stitcher needs updating. Trade-off: brittle but transparent. A "fuzzy match by type+title" mode is a future addition.
- **Per-segment overrides are minimal.** Only `start_image`, `prompt`, and `noise_seed` change per segment. All other parameters (resolution, length, LoRAs, models) come from the template — to change them, edit the template in ComfyUI's UI.
- **Last-frame extraction via ffmpeg.** Doesn't depend on ComfyUI's preview pipeline. Robust to whether the output is WEBP, WEBM, or MP4.
- **Concatenation via ffmpeg concat demuxer.** Lossless when codecs match. Re-encode path available for mismatched codecs.

## Update rules (per repo standing rules)

- Every code change bumps version (`v0.0.X`) + writes CHANGELOG entry, same commit.
- README updated if user-facing behavior changes.
- WHY.md only changes if the project's purpose shifts (rare).
- HISTORY.md (cross-session log) gets an append entry for material work.

## Open items for v0.0.2+

- [ ] GUI-format → API-format converter (so user doesn't need Dev mode)
- [ ] Resumable execution (skip already-completed segments on retry)
- [ ] Overlap-blending for seam smoothing
- [ ] ReActor face-swap re-anchoring between segments
- [ ] Parallel-segment execution (when multi-GPU available)
- [ ] WebSocket progress display (currently polls /history)
- [ ] Error reporting that surfaces ComfyUI node errors usefully

## Integration with the studio's tool stack

```
LoadMissingComponents          Resolves a workflow's missing models/LoRAs
                               BEFORE the stitcher runs it. Future: stitcher
                               can call this on first segment to validate
                               the template.

ComfyWorkflowSpider             Catalog of available LoRAs with use-case tags.
                               Future: scripts can reference LoRAs by tag
                               and the stitcher resolves to filenames.

comfyui-reference docs         Pitfalls / Cookbook explain individual nodes
                               and recipes. The stitcher is the orchestration
                               layer those recipes describe.
```

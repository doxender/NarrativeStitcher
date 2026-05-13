# Changelog — NarrativeStitcher

Newest entries on top.

---

## v0.0.3 — 2026-05-12 — Multi-line prompt parser

**By:** Claude (Jenny) in session with Dan.

**Fixed:**

- `generate_n_clip_workflow.py` — `--prompts` file parser was one-line-per-prompt.
  Chat-copy-pasted prompts span multiple lines, so a 12-segment file with
  multi-line beats produced 64 fragments → first 12 fragments became segments
  1-12 (mostly pieces of clip 1). Symptom: identity token / style tokens
  appeared only on the first line of each beat and never made it into the
  generated workflow JSON.

**Changed:**

- Parser now detects `# Segment N` header lines and accumulates the
  intervening content into a single prompt per segment (joined with a
  single space). Other `#`-prefixed lines remain file-level comments.
- Legacy one-prompt-per-line format still works: if no `# Segment` headers
  are found anywhere in the file, every non-blank non-comment line is taken
  as one prompt (unchanged behavior).

**Preferred prompts.txt format going forward:**

```
# Segment 1
your multi-line prompt
spanning as many lines as needed

# Segment 2
...
```

---

## v0.0.2 — 2026-05-11 — Workflow generator added

**By:** Claude in session with Dan.

**Shipped:**

- `generate_n_clip_workflow.py` — Python tool that builds an N-segment chained
  Wan 2.2 I2V workflow from a V2 single-segment template.

**What it does:**

- Takes a V2 base workflow (single I2V segment with timer + lightx2v + CFG 2.0)
- Builds N segments where each segment uses the previous segment's last frame
  as `start_image` (via ComfyUI core `ImageFromBatch` node, index=80 for the
  default 81-frame Wan length)
- All segments share the same models, LoRAs, CLIP, VAE, CLIPVision chains
- Each segment has its own positive CLIP Text Encode for per-beat prompts
- Each segment saves to `<title>/clip_NN.webm` + `.webp` (zero-padded)
- Timer wraps from first LoRA load through final segment's VAEDecode
- Outputs a single ComfyUI workflow JSON; user queues once → gets N clips

**Usage:**

```
python generate_n_clip_workflow.py \
    --template "...image_to_video_wan22_14B_V2_Tested.json" \
    --output   "...image_to_video_wan22_14B_V3_12clips.json" \
    --title    "MyFilm" \
    --segments 12 \
    [--prompts prompts.txt]
```

`prompts.txt` is optional — one prompt per line, '#' = comment lines.
If omitted, all 12 segments get placeholder text the user edits in ComfyUI.

**First run:**

- Generated `image_to_video_wan22_14B_V3_12clips.json` (129 nodes, 262 links)
- 12 segments, title "Untitled", placeholder prompts
- JSON parses cleanly, structure verified (unique IDs, all links resolve,
  correct node counts per role)

**Open for v0.0.3:**

- Read prompts from YAML (with title + per-segment options like seed override)
- Multi-monitor screenshot support
- Generator option to choose 1080p / 720p / 512p variants
- ReActor face-swap injection between segments (re-anchor option)

---

## v0.0.1 — 2026-05-11 — Day-1 scaffold

**By:** Claude in session with Dan.

**Shipped:**

- Project structure at `C:\ComputerSource\NarrativeStitcher\`
- `WHY.md` (origin story per standing rule — frustration with multi-segment narrative video production)
- `CONTEXT.md` (project standing rule, architecture, design choices, integration notes)
- `README.md` (user-facing quickstart, script format, node ID assumptions, limitations)
- `stitcher.py` (working Day-1 Python tool; ~280 lines)
- `requirements.txt` (Python deps: requests, PyYAML)
- `sample_script.yaml` (example 6-segment narrative script demonstrating format)

**Capabilities:**

- Reads YAML script defining N segments
- Loads ComfyUI API-format workflow template (one provided template path: `workflow_template_api.json`)
- Per-segment injection: start_image (chained), prompt, noise_seed
- POSTs to ComfyUI `/prompt`, polls `/history` until each segment completes
- Downloads completed segment videos via ComfyUI `/view` endpoint
- Extracts last frame of each segment via ffmpeg
- Uploads each chained frame back to ComfyUI input folder for next segment
- Concatenates final video via ffmpeg concat demuxer
- Writes per-run log to `logs/`

**Tested:**

- Syntax-checked (Python parses without errors)
- NOT yet end-to-end tested against a running ComfyUI. Dan will run first integration test.

**Known limitations:**

- Requires API-format workflow JSON (Dev mode in ComfyUI). GUI-format → API-format converter is v0.0.2 work.
- Single-machine, single-GPU, sequential segments
- No resume-from-failure
- No overlap blending (hard cut between segments)
- Minimal error context surfacing — relies on ComfyUI console for full traces

**Open for v0.0.2:**

- GUI-format JSON converter
- Resumable execution
- Overlap blending
- ReActor face-swap re-anchoring
- Better error surfacing

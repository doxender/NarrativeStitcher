# NarrativeStitcher

Produce N-segment narrative videos by driving ComfyUI's HTTP API. Write a 6-prompt YAML script; get a 30-second video. The studio's production engine for chained Wan 2.2 I2V output.

## What it does

```
Input:  YAML script defining N segments (prompt + optional overrides per segment)
        + ComfyUI workflow template (your existing single-segment I2V workflow)
        + initial start image

Output: One MP4 stitched from N chained 5-second clips, plus per-segment
        intermediate files and an execution log.

Mechanism: Drives ComfyUI via its HTTP API. Each segment uses the previous
           segment's last frame as its start image. Concatenates with ffmpeg
           at the end.
```

## Quickstart

### 1. Install Python deps

```
pip install -r requirements.txt
```

You also need **ffmpeg** on your PATH. Test with `ffmpeg -version`.

### 2. Get an API-format workflow template

ComfyUI's regular "Save" exports the GUI-format JSON (what the workflow editor loads). The stitcher needs **API-format** JSON (what `/prompt` accepts). Two paths to get it:

**Path A — Enable Dev Mode in ComfyUI:**

```
ComfyUI Settings (gear icon) → Enable Dev mode Options → ON
Now the menu shows "Save (API Format)"
Use that to export your template.
```

**Path B — Use ComfyUI's CLI export** (advanced; skip if Path A worked).

Save the API-format file as `workflow_template_api.json` in this repo.

### 3. Make sure ComfyUI is running

```
http://127.0.0.1:8188   (default)
```

Set `COMFY_API` environment variable if different.

### 4. Write a script

Copy `sample_script.yaml` to `my_first_film.yaml` and edit. See sample for the format.

### 5. Run

```
python stitcher.py my_first_film.yaml
```

Output lands in `outputs/<script_name>/`. Final video is `outputs/<script_name>/final.mp4`.

## Script format

See `sample_script.yaml`. Minimum required fields:

```yaml
title: "Actor 3 — Film 7"
start_image: "canonical_pose.png"     # path to initial frame
segments:
  - id: 1
    prompt: "woman walks into bedroom, soft afternoon light"
  - id: 2
    prompt: "woman approaches the bed, sits down"
  # ...
```

Optional fields with defaults:

```yaml
template: "workflow_template_api.json"   # path to API-format workflow
output_name: "{script_name}_{timestamp}" # output filename pattern
seed_strategy: "incrementing"            # or "random" or "fixed"
seed_base: 42                            # starting seed if incrementing
```

## Node ID assumptions

The stitcher injects values into specific node IDs in the template workflow. The default node IDs match `image_to_video_wan22_14B.json` exactly:

```
Node ID    Role                            What we set
─────────────────────────────────────────────────────
52         LoadImage                       image filename (per segment)
6          CLIPTextEncode (positive)       prompt text (per segment)
57         KSamplerAdvanced (HIGH)         noise_seed (per segment)
50         WanImageToVideo                 width/height/length (from script)
47         SaveWEBM                        filename_prefix (per segment)
28         SaveAnimatedWEBP                filename_prefix (per segment)
```

If your template has different node IDs (you customized the workflow), override them in `node_overrides` in the script:

```yaml
node_overrides:
  load_image: "12"
  positive_prompt: "3"
  ksampler_high: "27"
  # ...
```

## How segment chaining works

```
Segment 1   start_image = <your initial frame>
            prompt      = segment 1's prompt
            ↓ ComfyUI runs ↓
            output video, last_frame_1.png extracted

Segment 2   start_image = last_frame_1.png
            prompt      = segment 2's prompt
            ↓ ComfyUI runs ↓
            output video, last_frame_2.png extracted

... (continues for N segments)

Final       ffmpeg concat of segment_1.mp4, segment_2.mp4, ..., segment_N.mp4
            → outputs/<script>/final.mp4
```

The last-frame extraction is done via ffmpeg (`-sseof -0.1 -vframes 1`), not via ComfyUI's preview system. Works on whatever video format ComfyUI emits (WEBP, WEBM, MP4).

## Limitations (v0.0.1)

- **Single-machine, single-GPU.** No queue distribution. ComfyUI runs on the same machine as the stitcher.
- **Sequential segments.** No parallelism. Segment 2 waits for segment 1.
- **No resumability.** Re-runs from scratch on failure. (Planned for v0.0.2.)
- **No overlap blending.** Segment seams are hard cuts. (Planned for v0.0.2.)
- **API-format template required.** GUI-format JSON not supported in v0.0.1. (Converter planned.)
- **Errors from ComfyUI are minimally surfaced.** Check ComfyUI's console for full error context.

## When to use this vs. ComfyUI directly

```
Use ComfyUI directly when           Use NarrativeStitcher when
─────────────────────────────────────────────────────────────────
You're tuning ONE workflow           You have a working workflow and need
You want to iterate on prompts       to chain it for narrative output
You're debugging a node              You've written 6+ prompts and need to
You're testing a new LoRA            run them all back-to-back unattended
                                     You're producing N films a week
```

## See also

- `WHY.md` — origin story
- `CONTEXT.md` — architecture, design choices, integration notes
- `CHANGELOG.md` — version history
- `../comfyui-reference/ComfyUI_Cookbook.md` recipe R-8 — manual narrative-video pattern this tool automates

# Why we built NarrativeStitcher

## The pain

A single Wan 2.2 I2V clip caps at ~7.5 seconds (121 frames at 16fps, the trained max). Producing a 30-second narrative video means generating 6 chained 5-second clips, where each clip's last frame becomes the next clip's start image, and each clip has its own beat-by-beat prompt for the action you want.

Doing this by hand in ComfyUI:

- Duplicate the I2V subgraph 6 times in one workflow file (or queue 6 times manually)
- Wire the previous segment's last frame to the next segment's start image
- Edit 6 distinct prompts
- Manually run, watch for errors, restart on failure
- Stitch the 6 outputs in DaVinci Resolve

Time cost: **3-5 hours of founder time per 30-second film.** Plus the entire workflow file becomes unmaintainable past 4 segments — node spaghetti, hard to debug, fragile when ComfyUI updates.

For the studio's MVP target (20 films × 30 seconds), that's **60-100 hours of pure shore work** before factoring in iteration. Production scales with founder hours instead of with compute.

## What we tried first

- Duplicating subgraphs in one workflow → unmaintainable past 3 segments
- Manual queue-by-queue with hand-edit between → error-prone, founder must babysit
- ComfyUI's loop-capable node packs (Easy-Use, Impact) → fragile, examples thin, debugging painful when something goes wrong
- Just accepting 5-second outputs → kills narrative work; defeats the studio model

## Why those didn't work

The in-graph duplication has fundamental limits: ComfyUI's UI degrades past ~50 nodes, error reporting becomes useless, and a fault in segment 4 costs the whole 30-minute compute. The loop-node packs assume use cases that don't match (image batches, not video-segment chaining). Manual queueing burns the founder's hours.

## What this does instead

Drive ComfyUI from outside via its HTTP API. The studio's existing single-segment workflow stays unchanged — `image_to_video_wan22_14B.json` is the template. The stitcher takes a YAML script defining N segments, runs each one through ComfyUI by editing only specific node values (prompt, start_image, seed), extracts the last frame between segments, and concatenates the final video.

```
Time cost manual         3-5 hours per 30-sec film
Time cost with stitcher  ~30 sec to write the script + N×wall-time compute
                          (founder can walk away)
```

Production now scales with compute, not founder hours.

## Anti-goals

- **Not** a ComfyUI replacement — drives it, doesn't replace it. ComfyUI stays the production engine.
- **Not** a UI tool — it's a CLI script. YAML in, MP4 out. If we want a UI later, that's a separate tool.
- **Not** a workflow editor — you build/maintain your ComfyUI workflows in ComfyUI's UI. This just orchestrates runs of an existing workflow.
- **Not** an arbitrary-graph executor — designed specifically for the Wan 2.2 I2V chained-segment pattern. Other workflows would need a different stitcher.
- **Not** a real-time service — single-threaded, blocking, runs on the same machine as ComfyUI. Multi-machine queue-distribution is a future concern.

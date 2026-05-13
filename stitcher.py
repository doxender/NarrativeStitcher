#!/usr/bin/env python3
"""
NarrativeStitcher v0.0.1 — chained-segment narrative video generator
                            driving ComfyUI's HTTP API.

Reads a YAML script defining N segments, runs each segment through ComfyUI
using a template workflow (modifying only the per-segment fields: prompt,
start_image, noise_seed), extracts the last frame between segments to chain
them, and concatenates the final video via ffmpeg.

Usage:
    python stitcher.py <script.yaml>

Environment:
    COMFY_API           Default http://127.0.0.1:8188
    COMFY_OUTPUT_DIR    Path to ComfyUI's output folder. Auto-discovered
                        from common locations if not set.

Requirements:
    Python 3.10+
    ComfyUI running locally
    ffmpeg on PATH
    pip install -r requirements.txt
"""

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import time
from copy import deepcopy
from datetime import datetime
from pathlib import Path

import requests
import yaml


# ────────────────────────────────────────────────────────────────────────────
# Defaults / config

COMFY_API = os.environ.get("COMFY_API", "http://127.0.0.1:8188")
POLL_INTERVAL = 5  # seconds between /history checks
TIMEOUT_PER_SEGMENT = 60 * 60  # 1 hour max per segment

DEFAULT_NODE_IDS = {
    "load_image":      "52",
    "positive_prompt": "6",
    "ksampler_high":   "57",
    "ksampler_low":    "58",
    "wan_i2v":         "50",
    "save_webm":       "47",
    "save_webp":       "28",
}

COMFY_OUTPUT_CANDIDATES = [
    os.environ.get("COMFY_OUTPUT_DIR"),
    r"C:\Users\danox\Documents\ComfyUI\output",
    r"C:\Users\danox\ComfyUI\output",
    r"C:\ComfyUI\output",
    str(Path.home() / "ComfyUI" / "output"),
]

COMFY_INPUT_CANDIDATES = [
    r"C:\Users\danox\Documents\ComfyUI\input",
    r"C:\Users\danox\ComfyUI\input",
    r"C:\ComfyUI\input",
    str(Path.home() / "ComfyUI" / "input"),
]


# ────────────────────────────────────────────────────────────────────────────
# Logging

def setup_logger(log_path):
    log = logging.getLogger("stitcher")
    log.setLevel(logging.INFO)
    log.handlers.clear()
    fh = logging.FileHandler(log_path, encoding="utf-8")
    ch = logging.StreamHandler()
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s",
                            datefmt="%H:%M:%S")
    fh.setFormatter(fmt)
    ch.setFormatter(fmt)
    log.addHandler(fh)
    log.addHandler(ch)
    return log


# ────────────────────────────────────────────────────────────────────────────
# Path discovery

def find_comfy_output_dir():
    for c in COMFY_OUTPUT_CANDIDATES:
        if c and os.path.isdir(c):
            return c
    raise FileNotFoundError(
        "Could not locate ComfyUI output directory. "
        "Set COMFY_OUTPUT_DIR environment variable."
    )


def find_comfy_input_dir():
    for c in COMFY_INPUT_CANDIDATES:
        if c and os.path.isdir(c):
            return c
    raise FileNotFoundError(
        "Could not locate ComfyUI input directory. "
        "Set COMFY_INPUT_DIR environment variable."
    )


# ────────────────────────────────────────────────────────────────────────────
# ComfyUI API helpers

def upload_image_to_comfy(image_path, log):
    """Upload an image to ComfyUI's input folder. Returns the stored filename."""
    filename = os.path.basename(image_path)
    log.info(f"  Uploading {filename} to ComfyUI input folder")
    with open(image_path, "rb") as f:
        files = {"image": (filename, f, "image/png")}
        data = {"overwrite": "true"}
        r = requests.post(
            f"{COMFY_API}/upload/image",
            files=files,
            data=data,
            timeout=120,
        )
    r.raise_for_status()
    return r.json()["name"]


def queue_workflow(workflow, client_id="stitcher", log=None):
    """POST workflow (API format) to ComfyUI /prompt. Returns prompt_id."""
    payload = {"prompt": workflow, "client_id": client_id}
    r = requests.post(f"{COMFY_API}/prompt", json=payload, timeout=60)
    if r.status_code != 200:
        if log:
            log.error(f"  Queue failed: {r.status_code} {r.text}")
        r.raise_for_status()
    return r.json()["prompt_id"]


def wait_for_completion(prompt_id, log, timeout=TIMEOUT_PER_SEGMENT):
    """Poll /history until the prompt completes. Returns the history entry."""
    start = time.time()
    last_log = 0
    while True:
        elapsed = time.time() - start
        if elapsed > timeout:
            raise TimeoutError(
                f"Prompt {prompt_id} did not complete in {timeout}s"
            )

        r = requests.get(f"{COMFY_API}/history/{prompt_id}", timeout=30)
        r.raise_for_status()
        data = r.json()

        if prompt_id in data:
            entry = data[prompt_id]
            status = entry.get("status", {})
            if status.get("completed", False):
                log.info(f"  Segment complete in {int(elapsed)}s")
                return entry
            if status.get("status_str") == "error":
                raise RuntimeError(
                    f"ComfyUI errored on prompt {prompt_id}: {status}"
                )

        # Log every 30s so user knows it's working
        if elapsed - last_log >= 30:
            log.info(f"  ...still running ({int(elapsed)}s elapsed)")
            last_log = elapsed

        time.sleep(POLL_INTERVAL)


def get_output_videos(history_entry, comfy_output_dir):
    """Walk a history entry's outputs and find video files on disk."""
    found = []
    outputs = history_entry.get("outputs", {})
    for node_id, node_output in outputs.items():
        for key in ("images", "gifs", "video"):
            for item in node_output.get(key, []) or []:
                filename = item["filename"]
                subfolder = item.get("subfolder", "")
                if not filename:
                    continue
                # Only count actual video files; skip e.g. preview pngs.
                ext = os.path.splitext(filename)[1].lower()
                if ext not in (".webm", ".mp4", ".webp", ".gif"):
                    continue
                full = os.path.join(comfy_output_dir, subfolder, filename)
                if os.path.exists(full):
                    found.append(full)
    return found


# ────────────────────────────────────────────────────────────────────────────
# Workflow injection

def inject_segment_values(template, segment, settings, node_ids,
                          start_image_filename, seed, segment_prefix):
    """
    Clone the API-format workflow template and inject per-segment values.
    Returns the modified workflow ready to queue.
    """
    wf = deepcopy(template)

    # 1. Set start image
    wf[node_ids["load_image"]]["inputs"]["image"] = start_image_filename

    # 2. Set positive prompt
    wf[node_ids["positive_prompt"]]["inputs"]["text"] = segment["prompt"]

    # 3. Set noise seed on HIGH sampler (LOW uses its own; usually 0/fixed)
    wf[node_ids["ksampler_high"]]["inputs"]["noise_seed"] = seed

    # 4. Apply width/height/length overrides
    w = wf[node_ids["wan_i2v"]]["inputs"]
    if "width" in settings:
        w["width"] = settings["width"]
    if "height" in settings:
        w["height"] = settings["height"]
    if "length" in settings:
        w["length"] = settings["length"]

    # 5. Set unique filename prefix per segment so we can find the output
    if node_ids.get("save_webm") in wf:
        wf[node_ids["save_webm"]]["inputs"]["filename_prefix"] = segment_prefix
    if node_ids.get("save_webp") in wf:
        wf[node_ids["save_webp"]]["inputs"]["filename_prefix"] = segment_prefix

    return wf


def compute_seed(strategy, base, segment_id):
    if strategy == "fixed":
        return base
    if strategy == "incrementing":
        return base + segment_id
    if strategy == "random":
        import random
        return random.randint(0, 2**63 - 1)
    raise ValueError(f"Unknown seed_strategy: {strategy}")


# ────────────────────────────────────────────────────────────────────────────
# ffmpeg ops

def extract_last_frame(video_path, output_png, log):
    """Extract the last frame of a video via ffmpeg."""
    cmd = [
        "ffmpeg", "-y",
        "-sseof", "-0.1",
        "-i", video_path,
        "-vframes", "1",
        "-q:v", "2",
        output_png,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        log.error(f"  ffmpeg extract failed: {result.stderr}")
        raise RuntimeError("ffmpeg last-frame extraction failed")
    if not os.path.exists(output_png):
        raise RuntimeError(f"ffmpeg said success but {output_png} doesn't exist")


def concat_videos(video_paths, output_path, log):
    """Concatenate videos using ffmpeg concat demuxer."""
    concat_list = output_path + ".concat.txt"
    with open(concat_list, "w", encoding="utf-8") as f:
        for p in video_paths:
            ap = os.path.abspath(p).replace("\\", "/")
            f.write(f"file '{ap}'\n")

    cmd = [
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", concat_list,
        "-c", "copy",
        output_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        # Try re-encoding (some inputs have mismatched codecs)
        log.warning("  Concat with -c copy failed; trying re-encode...")
        cmd_reencode = [
            "ffmpeg", "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", concat_list,
            "-c:v", "libx264",
            "-crf", "18",
            output_path,
        ]
        result = subprocess.run(cmd_reencode, capture_output=True, text=True)
        if result.returncode != 0:
            log.error(f"  ffmpeg concat failed: {result.stderr}")
            raise RuntimeError("ffmpeg concat failed")

    try:
        os.remove(concat_list)
    except OSError:
        pass


# ────────────────────────────────────────────────────────────────────────────
# Main

def run(script_path):
    script_path = os.path.abspath(script_path)
    script_dir = os.path.dirname(script_path)
    script_name = os.path.splitext(os.path.basename(script_path))[0]

    # Load script
    with open(script_path, "r", encoding="utf-8") as f:
        script = yaml.safe_load(f)

    # Setup output dirs
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_name = script.get("output_name", "{script_name}_{timestamp}")
    output_name = output_name.format(script_name=script_name, timestamp=timestamp)
    base_out = os.path.join(script_dir, "outputs", script_name)
    os.makedirs(base_out, exist_ok=True)
    log_dir = os.path.join(script_dir, "logs")
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, f"{script_name}_{timestamp}.log")
    log = setup_logger(log_path)

    log.info(f"NarrativeStitcher v0.0.1 starting")
    log.info(f"Script: {script_path}")
    log.info(f"Output dir: {base_out}")
    log.info(f"Log: {log_path}")

    # Load template
    template_path = script.get("template", "workflow_template_api.json")
    if not os.path.isabs(template_path):
        template_path = os.path.join(script_dir, template_path)
    if not os.path.exists(template_path):
        log.error(f"Template not found: {template_path}")
        log.error("See README for how to export API-format workflow from ComfyUI.")
        sys.exit(1)
    with open(template_path, "r", encoding="utf-8") as f:
        template = json.load(f)
    log.info(f"Template: {template_path} ({len(template)} nodes)")

    # Resolve node IDs
    node_ids = dict(DEFAULT_NODE_IDS)
    node_ids.update(script.get("node_overrides", {}))
    for role, nid in node_ids.items():
        if nid not in template:
            log.error(f"Template missing expected node {nid} (role: {role}).")
            log.error("Check node_overrides in your script, or check that the")
            log.error("workflow JSON is in API format (not GUI format).")
            sys.exit(1)
    log.info(f"Node IDs resolved: {node_ids}")

    # Discover ComfyUI dirs
    comfy_output = find_comfy_output_dir()
    comfy_input = find_comfy_input_dir()
    log.info(f"ComfyUI output dir: {comfy_output}")
    log.info(f"ComfyUI input dir:  {comfy_input}")

    # Settings
    settings = {
        k: v for k, v in script.items()
        if k in ("width", "height", "length")
    }

    # Verify start image
    start_image_path = script["start_image"]
    if not os.path.isabs(start_image_path):
        start_image_path = os.path.join(script_dir, start_image_path)
    if not os.path.exists(start_image_path):
        log.error(f"start_image not found: {start_image_path}")
        sys.exit(1)

    # Seed strategy
    seed_strategy = script.get("seed_strategy", "incrementing")
    seed_base = script.get("seed_base", 42)

    # Upload initial frame
    current_frame_filename = upload_image_to_comfy(start_image_path, log)

    segments = script["segments"]
    log.info(f"Processing {len(segments)} segments")

    segment_videos = []
    segment_last_frames = []

    for i, segment in enumerate(segments, start=1):
        seg_id = segment.get("id", i)
        seg_prefix = f"stitcher_{script_name}_{timestamp}_seg{seg_id:02d}"
        seed = compute_seed(seed_strategy, seed_base, seg_id)
        log.info(f"")
        log.info(f"━━━ Segment {seg_id}/{len(segments)} ━━━")
        log.info(f"  Prompt: {segment['prompt'][:80]}...")
        log.info(f"  Start frame: {current_frame_filename}")
        log.info(f"  Seed: {seed}")

        # Build the per-segment workflow
        wf = inject_segment_values(
            template, segment, settings, node_ids,
            current_frame_filename, seed, seg_prefix
        )

        # Queue + wait
        prompt_id = queue_workflow(wf, client_id="stitcher", log=log)
        log.info(f"  Queued prompt {prompt_id}")
        history_entry = wait_for_completion(prompt_id, log)

        # Find the output video(s)
        videos = get_output_videos(history_entry, comfy_output)
        if not videos:
            log.error(f"  No video output found for segment {seg_id}!")
            log.error("  Check ComfyUI console; check that workflow has a SaveWEBM or SaveAnimatedWEBP node.")
            sys.exit(1)
        seg_video = videos[0]
        # Prefer WEBM/MP4 over WEBP for concat
        for v in videos:
            if v.lower().endswith((".webm", ".mp4")):
                seg_video = v
                break
        log.info(f"  Output video: {seg_video}")

        # Copy to our output dir
        dest = os.path.join(base_out, f"segment_{seg_id:02d}.mp4")
        # If it's already mp4/webm, just copy; else convert
        if seg_video.lower().endswith((".mp4", ".webm")):
            shutil.copy2(seg_video, dest)
        else:
            # Convert .webp animated -> .mp4
            cmd = ["ffmpeg", "-y", "-i", seg_video, "-c:v", "libx264", "-crf", "18", dest]
            subprocess.run(cmd, capture_output=True, check=True)
        segment_videos.append(dest)

        # Extract last frame for next segment
        last_frame_png = os.path.join(base_out, f"segment_{seg_id:02d}_last.png")
        extract_last_frame(dest, last_frame_png, log)
        log.info(f"  Last frame: {last_frame_png}")
        segment_last_frames.append(last_frame_png)

        # Upload last frame for next segment
        if i < len(segments):
            current_frame_filename = upload_image_to_comfy(last_frame_png, log)

    # Final concat
    log.info("")
    log.info(f"━━━ Concatenating {len(segment_videos)} segments ━━━")
    final_path = os.path.join(base_out, f"{output_name}.mp4")
    concat_videos(segment_videos, final_path, log)
    log.info(f"")
    log.info(f"✓ FINAL: {final_path}")
    log.info(f"  Wall time: {time.time() - start_wall:.0f}s")


def main():
    parser = argparse.ArgumentParser(description="NarrativeStitcher v0.0.1")
    parser.add_argument("script", help="Path to YAML script file")
    args = parser.parse_args()

    if not os.path.exists(args.script):
        print(f"Script not found: {args.script}", file=sys.stderr)
        sys.exit(1)

    global start_wall
    start_wall = time.time()
    run(args.script)


if __name__ == "__main__":
    main()

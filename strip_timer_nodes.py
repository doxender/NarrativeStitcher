#!/usr/bin/env python3
"""
Strip KJNodes Timer nodes from a ComfyUI workflow and rewire the bypassed paths.

The KJNodes `TimerNodeKJ` has a stale-cache bug: in 'stop' mode it nulls
`timer.start_time = None` after computing elapsed, and ComfyUI caches the
Timer object output of the 'start' node. On any subsequent run where start
inputs haven't changed, the cached (mutated) Timer is reused, producing
`TypeError: unsupported operand type(s) for -: 'float' and 'NoneType'`.

This tool removes the Start, Stop, and the easy-showAnything time-display
nodes from a workflow, then rewires:
  - Whatever fed the Start timer's any_input → directly to whatever was on the
    other side of the Start timer's any_output
  - Whatever fed the Stop timer's any_input → directly to whatever the Stop
    timer's any_output was feeding
  - Drops the timer→timer (TIMER) link and the time-display link

Assumes the V2-style timer pattern (single Start + single Stop + one display).

Usage:
    python strip_timer_nodes.py --input  workflow.json  --output workflow_NoTimer.json
"""

import argparse
import json
import os
import sys


def strip(wf, timer_start_id=73, timer_stop_id=74, timer_display_id=75):
    """Remove timer nodes from workflow and rewire affected links."""

    timer_ids = {timer_start_id, timer_stop_id, timer_display_id}
    links = wf['links']

    # Detect what's connected to Timer Start
    start_in = next(
        (l for l in links if l[3] == timer_start_id and l[4] == 0), None
    )
    start_out = next(
        (l for l in links if l[1] == timer_start_id and l[2] == 0), None
    )

    # Detect what's connected to Timer Stop
    stop_in = next(
        (l for l in links if l[3] == timer_stop_id and l[4] == 0), None
    )
    stop_outs = [l for l in links if l[1] == timer_stop_id and l[2] == 0]

    if not (start_in and start_out and stop_in and stop_outs):
        # No timer pattern detected — workflow may already be clean
        missing = [
            name for name, val in [
                ("start_in", start_in),
                ("start_out", start_out),
                ("stop_in", stop_in),
                ("stop_outs", stop_outs),
            ] if not val
        ]
        raise RuntimeError(
            f"Expected timer pattern not found. Missing: {missing}. "
            f"Workflow may not have the V2-style timer setup, or timer IDs "
            f"differ from default ({timer_start_id}, {timer_stop_id}, "
            f"{timer_display_id})."
        )

    # Capture the bypass endpoints
    src_node_start, src_slot_start = start_in[1], start_in[2]
    src_node_stop, src_slot_stop = stop_in[1], stop_in[2]

    # Remove timer nodes
    wf['nodes'] = [n for n in wf['nodes'] if n['id'] not in timer_ids]

    # Rewire links
    new_links = []
    for l in links:
        lid, src, src_slot, dst, dst_slot, link_type = l

        # Drop links involving the time-display node
        if src == timer_display_id or dst == timer_display_id:
            continue

        # Drop the timer→timer link (Start.timer → Stop.timer)
        if src == timer_start_id and dst == timer_stop_id:
            continue

        # Drop the start_in (the link that fed Timer Start)
        if (l[0] == start_in[0]):
            continue

        # Drop the stop_in (the link that fed Timer Stop)
        if l[0] == stop_in[0]:
            continue

        # Redirect start_out: TIMER_START → dst  becomes  src_start_node → dst
        if l[0] == start_out[0]:
            new_links.append([lid, src_node_start, src_slot_start,
                              dst, dst_slot, link_type])
            continue

        # Redirect each stop_out: TIMER_STOP → save_X  becomes  src_stop_node → save_X
        if l[0] in [so[0] for so in stop_outs]:
            new_links.append([lid, src_node_stop, src_slot_stop,
                              dst, dst_slot, link_type])
            continue

        # Pass-through
        new_links.append(l)

    wf['links'] = new_links

    # Update source nodes' outputs[].links lists to reflect new wiring
    affected_sources = {(src_node_start, src_slot_start),
                        (src_node_stop, src_slot_stop)}
    for n in wf['nodes']:
        for src_id, src_slot in affected_sources:
            if n['id'] == src_id:
                outgoing = [l[0] for l in new_links
                            if l[1] == src_id and l[2] == src_slot]
                if src_slot < len(n.get('outputs', [])):
                    n['outputs'][src_slot]['links'] = outgoing

    # Update revision + IDs
    wf['last_node_id'] = max(n['id'] for n in wf['nodes'])
    wf['last_link_id'] = max(l[0] for l in wf['links']) if wf['links'] else 0
    wf['revision'] = wf.get('revision', 0) + 1

    return wf


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, help="Input workflow JSON")
    parser.add_argument("--output", required=True, help="Output workflow JSON")
    parser.add_argument("--timer-start", type=int, default=73,
                        help="Node ID of Timer Start (default 73)")
    parser.add_argument("--timer-stop", type=int, default=74,
                        help="Node ID of Timer Stop (default 74)")
    parser.add_argument("--timer-display", type=int, default=75,
                        help="Node ID of time-display node (default 75)")
    args = parser.parse_args()

    with open(args.input, encoding='utf-8') as f:
        wf = json.load(f)

    pre_nodes = len(wf['nodes'])
    pre_links = len(wf['links'])

    wf = strip(wf, args.timer_start, args.timer_stop, args.timer_display)

    post_nodes = len(wf['nodes'])
    post_links = len(wf['links'])

    # Ensure output dir exists
    out_dir = os.path.dirname(args.output)
    if out_dir and not os.path.exists(out_dir):
        os.makedirs(out_dir, exist_ok=True)

    with open(args.output, 'w', encoding='utf-8') as f:
        json.dump(wf, f, ensure_ascii=False)

    # Integrity check
    node_ids = set(n['id'] for n in wf['nodes'])
    broken = [l for l in wf['links']
              if l[1] not in node_ids or l[3] not in node_ids]

    print(f"Pre:  {pre_nodes} nodes, {pre_links} links")
    print(f"Post: {post_nodes} nodes, {post_links} links")
    print(f"Removed: {pre_nodes - post_nodes} nodes, {pre_links - post_links} links")
    print(f"Wrote {args.output}")
    if broken:
        print(f"WARNING: {len(broken)} broken links: {broken[:3]}")
        sys.exit(1)
    else:
        print("Integrity: OK")


if __name__ == "__main__":
    main()

"""
Play back (or capture) with a cameraconfig and save, per camera per frame, the RGB image (or a crop of
it around the GrayCounter strip) plus the per-camera timestamps.

Output in OUTDIR:
- crop.<serial>-<frame>.png: the RGB image, or the part given with --box for that camera
- full.<serial>-<frame>.png: every --full-every frames the whole RGB image, for reference
- timestamps.csv: per frame per camera the point cloud timestamp, the crop origin and all fields of
  the "timestamps" metadata (color_timestamp, depth_timestamp, framenums, ...)

Example (the Tampere recording, see README.md):
    python capture.py .../cameraconfig4cam.json outdir --count 900 \\
        --box 141322251299:12,100,282,399 --box 142422250195:220,260,340,429
"""
import sys
import os
import csv
import time
import argparse
from typing import Dict, Tuple
import cv2
from cwipc import cwipc_capturer, cwipc_check_module

def parse_box(text : str) -> Tuple[str, Tuple[int, int, int, int]]:
    serial, coords = text.split(":")
    x0, x1, y0, y1 = (int(c) for c in coords.split(","))
    return serial, (x0, x1, y0, y1)

def main():
    parser = argparse.ArgumentParser(description=__doc__.strip(), formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cameraconfig", help="cameraconfig.json to capture or play back with")
    parser.add_argument("outdir", help="Directory for the output (must exist)")
    parser.add_argument("--count", type=int, default=900, help="Stop after this many point clouds (default 900)")
    parser.add_argument("--box", action="append", default=[], metavar="SERIAL:X0,X1,Y0,Y1", help="Save only this part of the RGB image of camera SERIAL (plus --margin)")
    parser.add_argument("--margin", type=int, default=40, help="Margin in pixels around each --box (default 40)")
    parser.add_argument("--full-every", type=int, default=100, metavar="N", help="Also save the full RGB image every N frames (default 100, 0 for never)")
    args = parser.parse_args()
    boxes : Dict[str, Tuple[int, int, int, int]] = dict(parse_box(b) for b in args.box)

    cwipc_check_module("realsense2")
    cwipc_check_module("kinect")
    cwipc_check_module("orbbec")
    source = cwipc_capturer(args.cameraconfig)
    source.request_metadata("rgb")
    source.request_metadata("timestamps")
    source.start()
    with open(os.path.join(args.outdir, "timestamps.csv"), "w", newline="") as csvfile:
        writer = None
        count = 0
        t_start = time.time()
        while count < args.count and not source.eof():
            if not source.available(True):
                continue
            pc = source.get()
            if pc is None:
                continue
            count += 1
            metadata = pc.access_metadata()
            images = metadata.get_all_images("rgb.")
            timestamps = {}
            for i in range(metadata.count()):
                name = metadata.name(i)
                if "timestamps" in name:
                    serial = name.split(".", 1)[1] if "." in name else name
                    timestamps[serial] = metadata._parse_aux_description(metadata.description(i))
            for serial, image in images.items():
                x0, x1, y0, y1 = boxes.get(serial, (0, image.shape[1], 0, image.shape[0]))
                cx0, cy0 = max(0, x0 - args.margin), max(0, y0 - args.margin)
                crop = image[cy0:y1 + args.margin, cx0:x1 + args.margin]
                cv2.imwrite(os.path.join(args.outdir, f"crop.{serial}-{count:04d}.png"), crop)
                if args.full_every and count % args.full_every == 1:
                    cv2.imwrite(os.path.join(args.outdir, f"full.{serial}-{count:04d}.png"), image)
                row = dict(frame=count, pc_timestamp=pc.timestamp(), serial=serial, crop_x=cx0, crop_y=cy0)
                row.update(timestamps.get(serial, {}))
                if writer is None:
                    writer = csv.DictWriter(csvfile, fieldnames=list(row.keys()), extrasaction="ignore")
                    writer.writeheader()
                writer.writerow(row)
            pc = None
            if count % 50 == 0:
                print(f"{count} frames, {time.time() - t_start:.0f}s", flush=True)
    source.stop()
    print(f"done: {count} frames")

if __name__ == "__main__":
    main()

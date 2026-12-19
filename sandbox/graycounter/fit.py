"""
Compare, per camera, the GrayCounter value with the camera's color timestamp, from readings.csv
(written by measure.py).

In firmware before cwi-dis/cwipc_hardware#1 (such as the Tampere recording) the counter pauses during a
clapboard, so the frames are split into stretches at the clapboard frames and each stretch gets its own
straight line (value against time). Newer firmware keeps counting during a clapboard: the stretches then
lie on one line, and a missed clapboard doesn't matter. The fit is robust: a Theil-Sen
start, then least squares on the readings within --max-residual steps of the line; the others are
outliers.

Limitations (with the older firmware): a clapboard that wasn't detected (for example because the strip was covered) leaves two
lines in one stretch, and the fit fails or makes no sense. So choose --frames to avoid stretches where
the strip was covered or gone. The 16-bit wrap of the counter isn't handled.
"""
import csv
import argparse
import numpy as np
import scipy.stats

def main():
    parser = argparse.ArgumentParser(description=__doc__.strip())
    parser.add_argument("readings", help="readings.csv written by measure.py")
    parser.add_argument("--frames", type=int, nargs=2, required=True, metavar=("FIRST", "LAST"), help="Frames to use")
    parser.add_argument("--max-residual", type=float, default=1.5, help="Readings further from the line than this many counter steps are outliers (default 1.5)")
    parser.add_argument("--min-confidence", type=float, default=0.5, help="Ignore readings with lower confidence (default 0.5)")
    args = parser.parse_args()
    first, last = args.frames

    rows = list(csv.DictReader(open(args.readings)))
    for serial in sorted({r["serial"] for r in rows}):
        selected = [r for r in rows if r["serial"] == serial and first <= int(r["frame"]) <= last]
        clapboards = sorted(int(r["frame"]) for r in selected if r["clapboard"] == "1")
        stretches = []
        start = first
        for frame in clapboards + [last + 1]:
            if frame > start:
                stretches.append((start, frame - 1))
            start = max(start, frame + 1)
        print(f"{serial}: clapboard frames {clapboards}")
        for begin, end in stretches:
            points = [
                (int(r["color_timestamp"]), int(r["value"])) for r in selected
                if begin <= int(r["frame"]) <= end and r["value"] and r["confidence"] and float(r["confidence"]) >= args.min_confidence
            ]
            if len(points) < 5:
                print(f"   frames {begin}-{end}: only {len(points)} readings, skipped")
                continue
            t = np.array([p[0] for p in points], dtype=float)
            t -= t[0]
            v = np.array([p[1] for p in points], dtype=float)
            slope = scipy.stats.theilslopes(v, t)[0]
            intercept = float(np.median(v - slope * t))
            for _ in range(5):
                keep = np.abs(v - (slope * t + intercept)) <= args.max_residual
                if keep.sum() < 5:
                    break
                slope, intercept = np.polyfit(t[keep], v[keep], 1)
            residual = v - (slope * t + intercept)
            keep = np.abs(residual) <= args.max_residual
            if keep.sum() < 5 or slope <= 0:
                print(f"   frames {begin}-{end}: {len(points)} readings, no consistent line")
                continue
            residual_ms = residual[keep] / slope
            print(f"   frames {begin}-{end}: {len(points)} readings, {(~keep).sum()} outliers, {slope * 1000:.2f} steps/s, "
                  f"residual rms {np.sqrt(np.mean(residual_ms ** 2)):.1f} ms, max {np.abs(residual_ms).max():.1f} ms")

if __name__ == "__main__":
    main()

"""
Read the GrayCounter in the images saved by capture.py: per camera a learning phase over a range of
frames (which should show the strip, lit), then a measuring phase over all frames.

Prints the verdict per camera and writes DIR/readings.csv: per frame per camera the color timestamp,
the value (if exactly one candidate), up to 4 candidates, the number of uncertain bits, the clapboard
flag, the confidence, the bits (bit 0 first, ? for uncertain) and the per-LED levels.
"""
import os
import csv
import argparse
import cv2
from cwipc.sync import graycounter

def main():
    parser = argparse.ArgumentParser(description=__doc__.strip())
    parser.add_argument("dir", help="Directory written by capture.py")
    parser.add_argument("--learn", type=int, nargs=2, required=True, metavar=("FIRST", "LAST"), help="Frames to use for the learning phase")
    args = parser.parse_args()

    rows = list(csv.DictReader(open(os.path.join(args.dir, "timestamps.csv"))))
    timestamps = {(int(r["frame"]), r["serial"]): r for r in rows}
    serials = sorted({r["serial"] for r in rows})
    frames = sorted({int(r["frame"]) for r in rows})
    def image(serial : str, frame : int):
        return cv2.imread(os.path.join(args.dir, f"crop.{serial}-{frame:04d}.png"))

    with open(os.path.join(args.dir, "readings.csv"), "w", newline="") as csvfile:
        out = csv.writer(csvfile)
        out.writerow(["frame", "serial", "color_timestamp", "color_framenum", "value", "candidates", "uncertain", "clapboard", "confidence", "bits", "levels"])
        for serial in serials:
            tracker = graycounter.GrayCounterTracker()
            for frame in range(args.learn[0], args.learn[1] + 1):
                tracker.learn(image(serial, frame))
            verdict = tracker.finish_learning()
            print(f"{serial}: ok={verdict.ok}: {verdict.reason}")
            for frame in frames:
                stamps = timestamps[(frame, serial)]
                prefix = [frame, serial, stamps.get("color_timestamp", ""), stamps.get("color_framenum", "")]
                reading = tracker.measure(image(serial, frame))
                if reading is None:
                    out.writerow(prefix + [""] * 7)
                    continue
                bits = "".join("1" if b else ("0" if b is False else "?") for b in reading.bits)
                value = reading.candidates[0] if len(reading.candidates) == 1 else ""
                out.writerow(prefix + [
                    value,
                    " ".join(str(c) for c in reading.candidates[:4]),
                    reading.uncertain_bits,
                    int(reading.is_clapboard),
                    f"{reading.confidence:.2f}",
                    bits,
                    " ".join(f"{level:.2f}" for level in reading.levels),
                ])

if __name__ == "__main__":
    main()

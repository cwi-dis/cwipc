"""
Read the GrayCounter in the images saved by capture.py: per camera a GrayCounterTracker over all frames,
searching in the foreground so the result is the same every run.

Prints the tracker state changes per camera and writes DIR/readings.csv: per frame per camera the color
timestamp, the tracker state and location confidence, the value (if exactly one candidate and the state
is found), up to 4 candidates, the number of uncertain bits, the clapboard flag, the confidence, the bits
(bit 0 first, ? for uncertain) and the per-LED levels.
"""
import os
import csv
import argparse
import cv2
from cwipc.sync import graycounter

def main():
    parser = argparse.ArgumentParser(description=__doc__.strip())
    parser.add_argument("dir", help="Directory written by capture.py")
    args = parser.parse_args()

    rows = list(csv.DictReader(open(os.path.join(args.dir, "timestamps.csv"))))
    timestamps = {(int(r["frame"]), r["serial"]): r for r in rows}
    serials = sorted({r["serial"] for r in rows})
    frames = sorted({int(r["frame"]) for r in rows})
    def image(serial : str, frame : int):
        return cv2.imread(os.path.join(args.dir, f"crop.{serial}-{frame:04d}.png"))

    with open(os.path.join(args.dir, "readings.csv"), "w", newline="") as csvfile:
        out = csv.writer(csvfile)
        out.writerow(["frame", "serial", "color_timestamp", "color_framenum", "state", "location_confidence", "value", "candidates", "uncertain", "clapboard", "confidence", "bits", "levels"])
        for serial in serials:
            tracker = graycounter.GrayCounterTracker(background_search=False)
            state = None
            for frame in frames:
                stamps = timestamps[(frame, serial)]
                color_timestamp = stamps.get("color_timestamp", "")    # milliseconds
                result = tracker.update(image(serial, frame), int(color_timestamp) / 1000 if color_timestamp else None)
                if result.state != state:
                    print(f"{serial}: frame {frame}: {result.state.value} ({result.location_confidence:.2f})")
                    state = result.state
                prefix = [frame, serial, stamps.get("color_timestamp", ""), stamps.get("color_framenum", ""),
                          result.state.value, f"{result.location_confidence:.3f}"]
                reading = result.reading
                if reading is None:
                    out.writerow(prefix + [""] * 7)
                    continue
                bits = "".join("1" if b else ("0" if b is False else "?") for b in reading.bits)
                found = result.state == graycounter.TrackerState.FOUND
                value = reading.candidates[0] if len(reading.candidates) == 1 and found else ""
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

# GrayCounter experiments

Scripts used while developing the GrayCounter detector (`cwipc.sync.graycounter`, cwi-dis/cwipc#411).
The GrayCounter is an LED strip that shows a Gray-coded counter and, every few seconds, a "clapboard"
(all LEDs magenta): see `cwi-dis/cwipc_hardware`, `Arduino/GrayCounter`.

The goal: per camera, check that the GrayCounter value seen in the RGB images matches the camera's own
`color_timestamp`. If it does, the timestamps can be trusted, and inter-camera synchronisation can be
judged from the timestamps.

Firmware versions: up to and including the Tampere recording, the counter paused during a clapboard
and resumed after it, so each stretch between clapboards has its own line, and `fit.py` fits them
separately. Since cwi-dis/cwipc_hardware#1 (December 2026) the counter keeps running and the clapboard is
shown over it, so the value is one straight line across clapboards. `fit.py` still works on such
recordings (all stretches then lie on the same line), and a missed clapboard no longer breaks the fit.

These are experiment scripts, not production code: they need hand-picked frame ranges, and `fit.py`
fails on stretches where a clapboard was missed (see its docstring).

## Scripts

Run with the cwipc venv active (`source scripts/activate`).

- `capture.py CAMERACONFIG OUTDIR`: play back a recording (or capture live) and save per camera per
  frame the RGB image, or with `--box` only a crop around the strip, plus `timestamps.csv` with the
  per-camera timestamps.
- `measure.py DIR --learn FIRST LAST`: run a `GrayCounterTracker` per camera: learning phase on the
  given frames, measuring phase on all. Prints the verdict per camera, writes `DIR/readings.csv`.
- `fit.py DIR/readings.csv --frames FIRST LAST`: per camera, a robust straight-line fit of counter
  value against `color_timestamp` for each stretch between clapboards.

## Example: the Tampere recording

Recording `Tampere/2025-04-16-0930_StaticMannequin_take3_CWI` (8 RealSense cameras, 30 fps).
RealSense playback of the full 8-camera recording doesn't work on Mac (cwi-dis/cwipc#412), so this used
`cameraconfig4cam.json` from the recording's directory. That is the recording's `cameraconfig.json`
with these changes (made 2026-12-18):

- only cameras `141322251299` and `142422250195` are enabled (the others have `"disabled": true`;
  despite the name, two cameras, not four);
- `filtering`: `do_spatial` and `do_threshold` false;
- `processing`: `depth_x_erosion` and `depth_y_erosion` 0, `height_min`, `height_max` and
  `radius_filter` 0.

Only the camera selection should matter here: the filtering and processing settings act on depth and
point clouds, and shouldn't change the RGB images or timestamps (not checked).

```
python capture.py .../cameraconfig4cam.json OUTDIR --count 900 \
    --box 141322251299:12,100,282,399 --box 142422250195:220,260,340,429
python measure.py OUTDIR --learn 300 600
python fit.py OUTDIR/readings.csv --frames 193 449
```

What is in those 900 frames (30 s): the counter starts at frame 193, clapboards at frames 343-344 and
495-496 (camera `141322251299`; for `142422250195` the first is at frames 342-343, one frame earlier,
and the second falls in the covered period), from about frame 450 someone partly covers the strip for
`142422250195`, and around frame 579 the strip is picked up and removed.

Result (2026-12-18): both cameras give 59.2-59.3 counter steps per second (the nominal 60 minus the
firmware's drift), with residuals of 4.8-6.0 ms rms and at most 9.6-14.1 ms. One counter step is about
16.9 ms, so the counter's own rounding already accounts for about 4.9 ms rms: the timestamps match the
images to within about one step.

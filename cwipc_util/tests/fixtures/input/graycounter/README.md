# GrayCounter test images

Crops around the GrayCounter LED strip, for the `cwipc.sync` tests in
`cwipc_util/python/test_cwipc_util.py` (cwi-dis/cwipc#411). Taken from the RGB images of the
recording `Tampere/2025-04-16-0930_StaticMannequin_take3_CWI`, with
`sandbox/graycounter/capture.py` (see `sandbox/graycounter/README.md` for the command and
the cameraconfig used). File names are `<camera serial>-<frame number>.png`, the frame number
counted from the start of the playback.

`expected.json` holds, per camera serial, what the tests expect: `values` (frame number to counter
value) for the normal frames, the `clapboard` frame, and the `strip_off` frame (or null).

| Files | What they show |
|---|---|
| `141322251299-0250.png` ... `-0254.png` | normal frames |
| `141322251299-0343.png` | clapboard |
| `141322251299-0100.png` | strip off (before the GrayCounter was switched on) |
| `142422250195-0250.png` ... `-0253.png` | normal frames, other camera (smaller, at an angle) |
| `142422250195-0342.png` | clapboard |

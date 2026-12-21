# GrayCounter test images

Crops around the GrayCounter LED strip, for the `cwipc.sync` tests in
`cwipc_util/python/test_cwipc_util.py` (cwi-dis/cwipc#411). Taken from the RGB images of the
recording `Tampere/2025-04-16-0930_StaticMannequin_take3_CWI`, with
`sandbox/graycounter/capture.py` (see `sandbox/graycounter/README.md` for the command and
the cameraconfig used). File names are `<camera>-<frame number>.png`, the camera being a serial
number or (for the Orbbec crops) a name for the run, the frame number counted from the start of the
playback or capture.

`expected.json` holds, per camera, what the tests expect: `values` (frame number to counter value)
for the normal frames, the `clapboard` frame, optionally `more_clapboards` and `partial_clapboards`, and the
`strip_off` frame
(or null). If it has `positions` (the 18 LED positions, red end first), `locate()` can't find the strip
in those images yet and the tests read at these positions.

| Files | What they show |
|---|---|
| `141322251299-0250.png` ... `-0254.png` | normal frames |
| `141322251299-0343.png` | clapboard |
| `141322251299-0100.png` | strip off (before the GrayCounter was switched on) |
| `142422250195-0250.png` ... `-0253.png` | normal frames, other camera (smaller, at an angle) |
| `142422250195-0342.png` | clapboard |
| `orbbec-day-0053.png`, `-0097.png` | Orbbec, normal frames (0097: 12 data LEDs lit) |
| `orbbec-day-0054.png` | Orbbec, clapboard, LEDs saturated |
| `orbbec-dimmed-0245.png`, `-0254.png` | Orbbec, GrayCounter LEDs dimmed, normal frames (0245: 12 data LEDs lit) |
| `orbbec-dimmed-0031.png` | Orbbec, LEDs dimmed, partial clapboard: the frame after a clapboard, with the LEDs towards the blue end (the top of the image) still partly magenta; probably the rolling shutter, the top rows being exposed earlier |
| `orbbec-dimmed-0255.png`, `-0256.png` | Orbbec, LEDs dimmed, one clapboard spanning two frames; the centres are saturated to near white, the magenta shows only in the glow |

The Orbbec crops (cwi-dis/cwipc#419) are from an Orbbec Femto Bolt, 1080p, 15 fps, auto exposure and auto
white balance, daylight, strip on the floor at about 2 m, captured with `sandbox/graycounter/capture.py`
on 2026-12-20 (runs `day1` and `day3-dim-crosswise` of the cwipc test recording
`2026-12-19-home-graycounter-orbbec-crops`, Jack's recordings disk). The LED positions are from the 18 bright spots of a
clapboard frame; the expected values are what `read()` gives, checked against a straight-line fit of
value against timestamp over the whole run (within one step: at 15 fps a frame spans 4 counter steps).

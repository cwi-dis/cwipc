"""
Detector for the GrayCounter LED strip in RGB images.

The GrayCounter (https://github.com/cwi-dis/cwipc_hardware/tree/main/Arduino/GrayCounter) is a strip of
18 LEDs. LED 0 is always red, LED 17 always blue. LEDs 1..16 show bits 0..15 of a Gray-coded counter
(green is 1, off is 0), least significant bit next to the red LED. The counter steps at twice the
configured frame rate, so cameras that capture in sync see values at most one step apart. Every few
seconds all data LEDs show magenta for a few steps: the "clapboard".

Terms used here:

- strip location: the image positions of all 18 LEDs for one camera (a StripLocation).
- reading: what one image shows: the possible counter values, the bits that could not be decided,
  whether it is a clapboard frame (a Reading).
- locate(): find the strip in an image (stateless, the expensive part).
- read(): read the value at a known strip location (stateless, cheap).
- problem: why one image gave no value (a ReadingProblem), so the user can do something about it.
- tracker: a GrayCounterTracker, one per camera, fed every image. It keeps a strip location with a
  location confidence (0..1, how sure it is that the strip is there), and a tracker state (a
  TrackerState: searching, checking, found, lost).
- check: what each image says about the location (an Evidence), which moves the location confidence.
- nearby search: locate() on a crop around a lost location, before searching the whole image.
- search report: what one locate() found on the way, for showing why the strip isn't found (a
  SearchReport). In the order locate() makes them:
  - spot: a small bright point in the image, an LED or anything else small and bright.
  - chain: a row of at least min_chain spots with even steps.
  - trace: following a chain LED by LED in both directions until the strip ends; it must give exactly
    18 positions. A step, not a thing.
  - traced strip: the 18 positions of a successful trace, still to be checked (straightness, profile
    score). The best one is the location locate() returns.
  - candidate: a chain or traced strip in the report, with why it was rejected (a Candidate). Not to be
    confused with Reading.candidates, the counter values an image is consistent with.
- strip view: what the tracker saw in one image, as data for a GUI (a StripView, see view.py); a
  compositor draws it (compose_strip_view() for cwipc view).
- device: the GrayCounter itself, asked over the network when it showed what (a GrayCounterDevice).
- timestamp offset: a camera's colour timestamp minus the moment it captured what the image shows,
  bounded from what the device says (a TimestampOffsetMeter, see offset.py).

Images are numpy arrays of height*width*3 uint8 in B, G, R order: what cv2.imread() and
cwipc_metadata.get_all_images() return.
"""
from .strip import *
from .parameters import *
from .locate import *
from .read import *
from .tracker import *
from .view import *
from .draw import *
from .device import *
from .offset import *

__all__ = [
    "GRAYCOUNTER_LED_COUNT", "GRAYCOUNTER_BIT_COUNT",
    "GrayCounterParameters", "StripLocation", "Reading", "ReadingProblem",
    "GrayCounterTracker", "TrackerState", "TrackerResult", "Evidence", "draw_tracker_result", "compose_strip_view",
    "StripView", "LedView", "LedKind", "make_strip_view", "strip_box", "LOUPE_PIXELS_PER_LED",
    "GrayCounterDevice", "GrayCounterDeviceError", "DeviceReading", "TimestampOffsetMeter", "OffsetBounds", "OffsetStatistics", "OFFSET_KINDS",
    "locate", "SearchReport", "Candidate", "read", "gray_to_binary",
]

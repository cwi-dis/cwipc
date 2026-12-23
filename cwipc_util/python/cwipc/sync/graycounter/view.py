"""What a GrayCounterTracker saw in one image, as data for a GUI to show: make_strip_view() (cwi-dis/cwipc#430).

Terms used here:

- strip view: everything a GUI needs to show what the tracker saw in one image (a StripView). Data only:
  drawing it is up to a compositor, one per GUI (compose_strip_view() in draw.py for cwipc view).
- LED kind: what was read for one LED (a LedKind).
- loupe: the crop of the strip from the image, rotated so the strip lies horizontal with the red end on
  the left, enlarged with nearest-neighbour scaling so it shows the camera's own pixels.
- ideal strip: what was read, as a clean row of 18 squares at the same scale as the loupe: LED k is at
  the same x in both.
- search report: what the last locate() found on the way: spots, chains, traced strips (a SearchReport).
- candidate: one chain or traced strip from a search report, with why it was rejected (a Candidate). Shown only
  while there is no confirmed location.
"""
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Sequence, Tuple
import cv2
import numpy as np
import numpy.typing as npt
from .strip import GRAYCOUNTER_LED_COUNT, BGRImage, Reading
from .tracker import TrackerResult, TrackerState
from .locate import Candidate

__all__ = ["LedKind", "LedView", "StripView", "make_strip_view", "strip_box", "LOUPE_PIXELS_PER_LED"]

LOUPE_PIXELS_PER_LED = 24
"""Width of one LED in the loupe and the ideal strip (pixels)."""

class LedKind(Enum):
    """What was read for one LED."""
    RED_END = "red end"
    BLUE_END = "blue end"
    ON = "on"
    OFF = "off"
    UNCERTAIN = "uncertain"
    CLAPBOARD = "clapboard"
    UNKNOWN = "unknown"
    """No reading, or a reading without bits (a problem)."""

LED_KIND_COLORS = {
    LedKind.RED_END: (0, 0, 255),
    LedKind.BLUE_END: (255, 0, 0),
    LedKind.ON: (0, 200, 0),
    LedKind.OFF: (40, 40, 40),
    LedKind.UNCERTAIN: (150, 150, 150),
    LedKind.CLAPBOARD: (255, 0, 255),
    LedKind.UNKNOWN: (90, 90, 90),
}
"""BGR colour per LED kind, for the ideal strip."""

@dataclass
class LedView:
    """One LED: where it is in the image and what was read."""
    position : Tuple[float, float]
    kind : LedKind
    color : Tuple[int, int, int]
    """BGR colour for the ideal strip."""

@dataclass
class StripView:
    """What a GrayCounterTracker saw in one image, for a GUI to show (see the module docstring)."""
    result : TrackerResult
    """The tracker's result itself, for GUIs that format things their own way."""
    status_lines : List[str]
    """State, location confidence and value (or why there is none), then any extra lines."""
    box : Optional[npt.NDArray[np.float64]] = None
    """Shape (4, 2): corners of a rectangle along the strip in image coordinates, one LED spacing beyond
    the end LEDs and to either side. None without a location."""
    leds : List[LedView] = field(default_factory=list)
    """The 18 LEDs, red end first. Empty without a location."""
    loupe : Optional[BGRImage] = None
    """The strip from the image, horizontal, LOUPE_PIXELS_PER_LED per LED, 3 LEDs high. None without a location."""
    ideal : Optional[BGRImage] = None
    """What was read, as wide as the loupe, 1 LED high. None without a location."""
    spots : Optional[npt.NDArray[np.float64]] = None
    """Shape (N, 2): the spots of the last search. None when the location is confirmed (state found) or
    before the first search has finished."""
    candidates : List[Candidate] = field(default_factory=list)
    """The chains and traced strips of the last search, with why each was rejected. Empty when the location is
    confirmed."""

def make_strip_view(image : BGRImage, result : TrackerResult, extra_lines : Sequence[str] = ()) -> StripView:
    """The strip view for one image and the tracker's result for it."""
    view = StripView(result=result, status_lines=[_status(result), *extra_lines])
    report = result.search_report
    if report is not None and result.state != TrackerState.FOUND:
        view.spots = report.spots
        view.candidates = report.candidates
        view.status_lines.extend(_search_summary(report.spots, report.candidates))
    location = result.location
    if location is None:
        return view
    positions = location.positions
    spacing = max(location.spacing, 1e-6)
    direction = (positions[-1] - positions[0]) / (spacing * (GRAYCOUNTER_LED_COUNT - 1))
    normal = np.array([-direction[1], direction[0]])
    view.box = strip_box(positions)
    kinds = _led_kinds(result.reading)
    view.leds = [LedView(position=(float(x), float(y)), kind=kind, color=LED_KIND_COLORS[kind]) for (x, y), kind in zip(positions, kinds)]
    s = LOUPE_PIXELS_PER_LED
    width, height = s * GRAYCOUNTER_LED_COUNT, 3 * s
    # Red end at (s/2, height/2), blue end s per LED further right, one spacing across is s pixels
    source = np.float32([positions[0], positions[-1], positions[0] + normal * spacing])
    target = np.float32([[s / 2, height / 2], [s / 2 + s * (GRAYCOUNTER_LED_COUNT - 1), height / 2], [s / 2, height / 2 + s]])
    transform = cv2.getAffineTransform(source, target)
    view.loupe = cv2.warpAffine(image, transform, (width, height), flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0))
    ideal = np.zeros((s, width, 3), dtype=np.uint8)
    margin = max(1, s // 8)
    for i, led in enumerate(view.leds):
        cv2.rectangle(ideal, (i * s + margin, margin), ((i + 1) * s - 1 - margin, s - 1 - margin), led.color, thickness=-1)
    view.ideal = ideal
    return view

def strip_box(positions : npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
    """Shape (4, 2): a rectangle along a row of LED positions, one LED spacing beyond the ends and to
    either side."""
    spacing = max(float(np.linalg.norm(positions[-1] - positions[0])) / max(len(positions) - 1, 1), 1e-6)
    direction = (positions[-1] - positions[0]) / (spacing * max(len(positions) - 1, 1))
    normal = np.array([-direction[1], direction[0]])
    first, last = positions[0] - direction * spacing, positions[-1] + direction * spacing
    return np.array([first - normal * spacing, last - normal * spacing, last + normal * spacing, first + normal * spacing])

def _led_kinds(reading : Optional[Reading]) -> List[LedKind]:
    """What was read per LED: the ends always as ends, the data LEDs from the reading's bits."""
    data : List[LedKind]
    if reading is None:
        data = [LedKind.UNKNOWN] * (GRAYCOUNTER_LED_COUNT - 2)
    elif reading.is_clapboard:
        data = [LedKind.CLAPBOARD] * (GRAYCOUNTER_LED_COUNT - 2)
    elif len(reading.bits) == GRAYCOUNTER_LED_COUNT - 2:
        data = [LedKind.UNCERTAIN if bit is None else (LedKind.ON if bit else LedKind.OFF) for bit in reading.bits]
    else:
        data = [LedKind.UNKNOWN] * (GRAYCOUNTER_LED_COUNT - 2)
    return [LedKind.RED_END, *data, LedKind.BLUE_END]

def _status(result : TrackerResult) -> str:
    """State, location confidence and the value or why there is none."""
    text = f"{result.state.value} ({result.location_confidence:.2f})"
    reading = result.reading
    if reading is not None:
        if reading.problem is not None:
            text += f": {reading.problem.value}"
        elif reading.is_clapboard:
            text += ": clapboard"
        elif reading.is_partial_clapboard:
            text += ": partial clapboard"
        elif len(reading.candidates) == 1:
            text += f": {reading.candidates[0]}"
        else:
            text += f": {reading.value_min}..{reading.value_max}"
    return text

def _search_summary(spots : npt.NDArray[np.float64], candidates : List[Candidate]) -> List[str]:
    """How many spots, then a line each for the chains and the traced strips: how many were rejected for what."""
    lines = [f"last search: {len(spots)} spots"]
    for kind in ("chain", "traced strip"):
        reasons = Counter(_reason_group(c) for c in candidates if c.kind == kind and c.reason != "best")
        if reasons:
            lines.append(f"{kind}s: " + ", ".join(f"{count} {reason}" for reason, count in reasons.most_common()))
        elif kind == "chain" and not any(c.kind == "traced strip" for c in candidates):
            lines.append("no chains")
    return lines

def _reason_group(candidate : Candidate) -> str:
    """The reason without its numbers, for counting: "trace 7/19+" becomes "trace too long"."""
    reason = candidate.reason
    if reason.startswith("trace "):
        lengths = reason[len("trace "):].split("/")
        if any(length.endswith("+") for length in lengths):
            reason = "trace too long"
        elif any(length.endswith("irregular") for length in lengths):
            reason = "trace irregular"
        else:
            reason = "trace too short"
    elif reason.startswith("score "):
        reason = "low score"
    elif reason.startswith("bent "):
        reason = "bent"
    return reason

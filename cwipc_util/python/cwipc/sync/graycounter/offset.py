"""Timestamp offset of one camera, from what it sees of the GrayCounter and what the device says (cwi-dis/cwipc#413).

Terms used here:

- frame time: the camera's colour timestamp, which must be host time (seconds, time.time() clock).
- capture moment: a moment during the exposure at which the strip showed what the image shows.
- timestamp offset: frame time minus capture moment. Positive means the timestamp is later than the
  capture. (Called "latency" before 2026-12-21; it is not the time until a frame is available.)
- offset bounds: the lowest and highest offset a frame allows. Nothing is guessed: the uncertainty of the
  step origin (the device's network round trip, see device.py) and of the moment within the step or
  clapboard at which the camera looked are both in the bounds.

Three kinds of measurement, side by side so they can be compared:

- frame: each frame with a single value that follows plausibly from the previous one (tracker state
  found). The value was shown for one step (16.7 ms at 60 steps/s), from its earliest possible start to
  its latest possible end.
- clapboard_start: the first frame that shows a clapboard (whole or partial) was captured during it, the
  frame before it before its start.
- clapboard_end: the first frame after it that doesn't show it was captured after its end, the frame
  before it during it.

If the offset is constant, it lies in all bounds of one kind, so in their intersection. The intersection
narrows as the camera looks at different moments within the steps; if it is empty, the offset isn't
constant (jitter), or an assumption is wrong.

Plausibility: an offset (middle of the bounds) of more than max_frame_offset (either sign) means the value
read isn't what the strip showed: the tracker's location is wrong in a way its own checks can't see (live,
Orbbec, cwi-dis/cwipc#413, 2026-12-21: a location one LED off read the counter at half speed, which steps
plausibly, and the offset drifted by -0.5 s per second). Such frames aren't recorded; after max_implausible
of them in a row the location is suspect, and no frame offsets are measured until the tracker has a new one.
"""
import math
import statistics
from dataclasses import dataclass
from typing import Optional, Dict, List
from .device import GrayCounterDevice
from .tracker import TrackerResult, TrackerState, Evidence

__all__ = ["TimestampOffsetMeter", "OffsetBounds", "OffsetStatistics", "OFFSET_KINDS"]

OFFSET_KINDS = ("frame", "clapboard_start", "clapboard_end")
"""The kinds of timestamp offset measurement, in the order they are reported."""

@dataclass
class OffsetBounds:
    """The lowest and highest timestamp offset (seconds) a measurement allows."""
    lower : float
    upper : float

    @property
    def middle(self) -> float:
        return (self.lower + self.upper) / 2

    @property
    def width(self) -> float:
        return self.upper - self.lower

    def __str__(self) -> str:
        return f"{1000 * self.lower:.1f}..{1000 * self.upper:.1f} ms"

@dataclass
class OffsetStatistics:
    """Summary of the measurements of one kind, in seconds."""
    count : int
    intersection : OffsetBounds
    """The bounds all measurements allow. Empty (lower > upper) if they contradict each other."""
    mean_width : float
    """Mean width of the bounds of single measurements."""
    median : float
    """Median of the middles of the bounds."""
    mean : float
    """Mean of the middles."""
    stdev : float
    """Sample standard deviation of the middles (0 with one measurement)."""
    ci95 : float
    """Half width of the 95% confidence interval of the mean: 1.96 stdev / sqrt(count)."""

    @property
    def consistent(self) -> bool:
        return self.intersection.lower <= self.intersection.upper

    def __str__(self) -> str:
        ms = lambda v: f"{1000 * v:.1f}"
        bounds = f"within {self.intersection}" if self.consistent else f"INCONSISTENT (no offset fits all: {self.intersection})"
        return (f"n={self.count} {bounds}, single bounds {ms(self.mean_width)} ms wide; middles: median {ms(self.median)} ms, "
                f"mean {ms(self.mean)} +- {ms(self.ci95)} ms (95%), stdev {ms(self.stdev)} ms")

class TimestampOffsetMeter:
    """Timestamp offset bounds for one camera: call update() with every frame's time and tracker result."""

    def __init__(self, device : GrayCounterDevice, *, min_device_readings : int = 10, max_frame_offset : float = 1.0, max_implausible : int = 3):
        """min_device_readings: no measurements until the device has given this many readings. Bounds from
        fewer readings are valid but wide (first live run, Orbbec, cwi-dis/cwipc#413, 2026-12-21: with the
        latest step origin only, the median was -15.4 ms in the first 15 s, -6.3 ms after, with readings
        once a second)."""
        self.device = device
        self.min_device_readings = min_device_readings
        self.max_frame_offset = max_frame_offset
        self.max_implausible = max_implausible
        self.implausible = 0
        """Number of frame offsets outside max_frame_offset, over the whole run."""
        self.suspect = False
        """True if the current location gave max_implausible implausible offsets in a row."""
        self.last_implausible : Optional[float] = None
        """The most recent implausible offset (seconds), for reporting."""
        self._implausible_in_row = 0
        self.measurements : Dict[str, List[OffsetBounds]] = {kind : [] for kind in OFFSET_KINDS}
        self._in_clapboard = False
        self._previous_frame_time : Optional[float] = None

    def update(self, frame_time : float, result : TrackerResult) -> Dict[str, OffsetBounds]:
        """Measure what this frame allows. Returns the measurements of this frame by kind."""
        found : Dict[str, OffsetBounds] = {}
        if result.searched:
            # A new location: whatever was suspect about the old one doesn't apply
            self.suspect = False
            self._implausible_in_row = 0
        reading = result.reading
        if result.state != TrackerState.FOUND or reading is None or reading.problem is not None:
            # Can't tell whether this frame shows a clapboard: don't measure an edge across it
            self._previous_frame_time = None
            return found
        clapboard = reading.is_clapboard or reading.is_partial_clapboard
        origin = self.device.step_origin_bounds()
        if len(self.device.readings) < self.min_device_readings or origin is None:
            self._in_clapboard = clapboard
            self._previous_frame_time = frame_time
            return found
        # Times below come from the device as their latest possible value; earlier by up to this much
        uncertainty = origin[1] - origin[0]
        previous = self._previous_frame_time
        if clapboard and not self._in_clapboard and previous is not None:
            times = self.device.clapboard_near(frame_time)
            if times is not None:
                start, end = times
                # This frame captured between start and end, the previous one before start
                found["clapboard_start"] = OffsetBounds(max(frame_time - end, previous - start), frame_time - (start - uncertainty))
        elif not clapboard and self._in_clapboard and previous is not None:
            times = self.device.clapboard_near(previous)
            if times is not None:
                start, end = times
                # This frame captured after end, the previous one before end
                found["clapboard_end"] = OffsetBounds(previous - end, frame_time - (end - uncertainty))
        # Only values that follow plausibly from the previous one: a misread, or a wrong location that was
        # confirmed for a moment, otherwise gives offsets that are way off (first live runs, 2026-12-21:
        # one jump of +34 steps; a wrong location gave 142 s)
        if not clapboard and len(reading.candidates) == 1 and result.evidence == Evidence.STRONG_FOR and not self.suspect:
            shown = self.device.time_of_value(reading.candidates[0], frame_time)
            if shown is not None:
                step = 1 / self.device.readings[-1].steps_per_second
                bounds = OffsetBounds(frame_time - (shown + step), frame_time - (shown - uncertainty))
                if abs(bounds.middle) <= self.max_frame_offset:
                    found["frame"] = bounds
                    self._implausible_in_row = 0
                else:
                    self.implausible += 1
                    self.last_implausible = bounds.middle
                    self._implausible_in_row += 1
                    if self._implausible_in_row >= self.max_implausible:
                        self.suspect = True
        self._in_clapboard = clapboard
        self._previous_frame_time = frame_time
        for kind, value in found.items():
            self.measurements[kind].append(value)
        return found

    def statistics(self) -> Dict[str, Optional[OffsetStatistics]]:
        """Per kind: a summary of the measurements so far, or None without measurements."""
        result : Dict[str, Optional[OffsetStatistics]] = {}
        for kind, bounds in self.measurements.items():
            if not bounds:
                result[kind] = None
                continue
            middles = [b.middle for b in bounds]
            stdev = statistics.stdev(middles) if len(middles) > 1 else 0.0
            result[kind] = OffsetStatistics(
                count=len(bounds),
                intersection=OffsetBounds(max(b.lower for b in bounds), min(b.upper for b in bounds)),
                mean_width=statistics.mean(b.width for b in bounds),
                median=statistics.median(middles), mean=statistics.mean(middles),
                stdev=stdev, ci95=1.96 * stdev / math.sqrt(len(middles)),
            )
        return result

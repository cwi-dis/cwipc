"""Following the strip over time: GrayCounterTracker."""
from dataclasses import dataclass
from enum import Enum
from typing import Optional, List, Tuple
import concurrent.futures
import numpy as np
import cv2
from .strip import GRAYCOUNTER_LED_COUNT, GRAYCOUNTER_BIT_COUNT, BGRImage, StripLocation, ReadingProblem, Reading
from .parameters import GrayCounterParameters
from .locate import locate, _local_peak, _bend, SearchReport
from .read import read

__all__ = ["GrayCounterTracker", "TrackerState", "TrackerResult", "Evidence"]

class TrackerState(Enum):
    """Where a GrayCounterTracker is with the strip location. The values are shown to the operator (for
    example by cwipc timing --graycounter), so they say what they are about."""
    SEARCHING = "searching-graycounter-strip"
    """No location: a full-frame search runs."""
    CHECKING = "checking-graycounter-strip-location"
    """A search has just given a location, and the tracker is checking it: its location confidence hasn't
    reached found_level yet, or the orientation isn't decided yet. Values are returned, but aren't
    trustworthy yet."""
    FOUND = "found-graycounter-strip"
    """The location is confirmed: location confidence reached found_level and the orientation is decided."""
    LOST = "lost-graycounter-strip"
    """The location confidence of a found location fell below lost_level. The old location is still read,
    and if it recovers the state goes back to found; meanwhile a nearby search runs, then a full-frame
    search."""

class Evidence(Enum):
    """What one frame says about the current location. The value is the level the location confidence
    moves towards."""
    STRONG_FOR = 1.0
    """A plausible step from the previous reading, or a clapboard at the location: a wrong location almost
    never gives either."""
    WEAK_FOR = 0.6
    """A value (or a partial clapboard) without a previous reading to compare with, and the lit LEDs are at
    their peaks. Below found_level on purpose: only strong evidence confirms a location."""
    WEAK_AGAINST = 0.3
    """Some lit LEDs aren't at a peak, the bits are unclear, or the step from the previous reading isn't
    plausible. Below lost_level on purpose: if it goes on, the location is lost."""
    STRONG_AGAINST = 0.0
    """No strip at the location, while the image isn't dark."""
    NONE = None
    """Too dark, or the strip is off or covered: says nothing about where the strip is."""

@dataclass
class TrackerResult:
    """What GrayCounterTracker.update() returns for one image."""
    state : TrackerState
    location_confidence : float
    """0..1, how sure the tracker is that the location is where the strip is. 0 without a location."""
    reading : Optional[Reading]
    """The reading at the location (in the orientation decided so far); None without a location. Trust its
    value only in state FOUND."""
    location : Optional[StripLocation]
    evidence : Evidence
    """What this image said about the location."""
    searched : bool = False
    """True if a search gave a new location in this call (its result was applied)."""
    search_report : Optional[SearchReport] = None
    """What the last finished search found on the way (cwi-dis/cwipc#430), for showing why the strip isn't
    found. From an earlier image than this one when the search runs in the background. None before the
    first search has finished."""

class GrayCounterTracker:
    """Reads the GrayCounter in the images of one camera, continuously: call update() for every image.

    The tracker keeps a location with a location confidence (see TrackerState for the states). Locating
    is expensive (0.2-1.2 s for a full 1080p frame), reading at a known location cheap (about 2 ms), so a
    search only runs while there is no confirmed location. Every image is read at the location, and what
    it shows (see Evidence) moves the location confidence: a moving average towards the evidence's level,
    by confidence_rise when that is higher and by confidence_fall when it is lower. Too dark, or the
    strip switched off, is no evidence either way.

    A new location starts at a location confidence of start_confidence, and is dropped if it isn't found
    within max_checking_frames images. Its orientation (which end is
    red) is decided from the readings: both orientations are read, and the one with orientation_lead more
    plausible steps than the other wins. The colours of the end LEDs are not reliable enough for that.
    A location found while the old one was lost gets the orientation of the old one (the direction closest
    to it), so it can be confirmed sooner.

    In a clapboard frame all LEDs are lit, and each LED position is moved to its local peak, so the
    location follows a camera that shifts slowly.

    A step between two readings is plausible if the value went up by 0 to max_counter_rate times the
    time between the images plus step_margin (when update() gets image times), or by 0 to max_step.

    When a found location is lost, first nearby_searches searches run on a crop around it (nearby_margin
    strip lengths around the strip), then full-frame searches.

    With background_search (the default) a search runs in a background thread: update() doesn't wait for
    it, and its result is used in the first update() after it has finished. Only locate() runs in that
    thread; all tracker state changes happen in update(). Without it, update() searches in the caller's
    thread: needed when every frame must be looked at the same way every time (playback, tests). Call
    close() (or use the tracker as a context manager) to stop the background thread.

    The names are fields of GrayCounterParameters, which are also passed on to locate() and read().
    """

    def __init__(self, parameters : Optional[GrayCounterParameters] = None, *, background_search : bool = True):
        self.parameters = parameters or GrayCounterParameters()
        self.background_search = background_search
        self._executor : Optional[concurrent.futures.ThreadPoolExecutor] = None
        self._future : Optional[concurrent.futures.Future] = None
        self._future_nearby = False
        self.reset()

    def reset(self) -> None:
        """Forget the location and start searching. A search still running in the background is ignored."""
        self.state = TrackerState.SEARCHING
        self.location : Optional[StripLocation] = None
        """The current location, in the orientation decided so far; None while searching."""
        self.location_confidence = 0.0
        self._orientation_decided = False
        self._plausible = [0, 0]                            # plausible steps, as is and reversed
        self._previous : List[Optional[Reading]] = [None, None]
        self._previous_time : Optional[float] = None
        self._time : Optional[float] = None
        self._nearby_tried = 0
        self._checking_frames = 0
        self._future = None
        self.search_report : Optional[SearchReport] = None
        """What the last finished search found on the way (see TrackerResult.search_report)."""
        self._last_image : Optional[BGRImage] = None
        self._search_of_last_image = False     # the running search is of the image of the last update()
        self._last_result : Optional[TrackerResult] = None

    def close(self) -> None:
        """Stop the background thread (if any). A running search is finished first."""
        if self._executor is not None:
            self._executor.shutdown(wait=True)
            self._executor = None
        self._future = None

    def __enter__(self) -> "GrayCounterTracker":
        return self

    def __exit__(self, *args) -> None:
        self.close()

    def update(self, image : BGRImage, time : Optional[float] = None) -> TrackerResult:
        """Look at the next image of the camera. Returns the state, the location confidence and the reading.

        time is when the image was taken, in seconds (any origin, the same for all images of this tracker).
        With it, a step between readings is judged by the time between them (max_counter_rate), so skipped
        frames don't make the values look implausible. Without it, consecutive images are assumed
        (max_step)."""
        self._time = time
        self._last_image = image.copy() if self.background_search else None
        searched = self._collect_search()
        self._search_of_last_image = False      # a search still running is of an earlier image
        reading, evidence = self._observe(image)
        if self._search_needed():
            if self.background_search:
                if self._future is None:
                    self._start_search(image)
            else:
                nearby = self._next_search_is_nearby()
                if self._apply_search(*self._search(image, self.location, nearby), nearby):
                    searched = True
                    reading, evidence = self._observe(image)
        self._last_result = TrackerResult(state=self.state, location_confidence=self.location_confidence, reading=reading,
                             location=self.location, evidence=evidence, searched=searched, search_report=self.search_report)
        return self._last_result

    def refresh(self) -> Optional[TrackerResult]:
        """With background search: if a search has finished since the last update(), use it now, without a
        new image. Returns the result for the last image again, as update() would have given it had the
        search finished in time; None if no search finished. For a viewer that is paused
        (cwi-dis/cwipc#430): otherwise the search shown stays one image behind until the next update().

        A new location is read in the last image. If the search was of an earlier image (it was still
        running at the last update()) and a search is still needed, one is started on the last image, so
        a later refresh() shows the search of the image shown."""
        last = self._last_result
        if last is None or self._last_image is None or self._future is None or not self._future.done():
            return None
        of_last_image = self._search_of_last_image
        searched = self._collect_search()
        if searched:
            reading, evidence = self._observe(self._last_image)
        else:
            reading, evidence = last.reading, last.evidence
        if not of_last_image and self._search_needed() and self._future is None:
            self._start_search(self._last_image)
        self._last_result = TrackerResult(state=self.state, location_confidence=self.location_confidence, reading=reading,
                             location=self.location, evidence=evidence, searched=searched, search_report=self.search_report)
        return self._last_result

    # --- observing at the current location ---

    def _observe(self, image : BGRImage) -> Tuple[Optional[Reading], Evidence]:
        """Read the image at the location, update the location confidence and the state."""
        if self.location is None:
            return None, Evidence.NONE
        p = self.parameters
        readings = [read(image, self.location, p)]
        if not self._orientation_decided:
            readings.append(read(image, StripLocation(positions=self.location.positions[::-1].copy()), p))
        reading = readings[0]
        evidence = self._evidence(image, readings)
        if evidence is not Evidence.NONE:
            target = float(evidence.value)
            rate = p.confidence_rise if target > self.location_confidence else p.confidence_fall
            self.location_confidence += rate * (target - self.location_confidence)
        if reading.is_clapboard and evidence is Evidence.STRONG_FOR:
            self._follow_drift(image)
        if not self._orientation_decided and abs(self._plausible[0] - self._plausible[1]) >= p.orientation_lead:
            self._orientation_decided = True
            if self._plausible[1] > self._plausible[0]:
                self._reverse()
                reading = readings[1]
        # State changes
        if self.state in (TrackerState.CHECKING, TrackerState.LOST):
            if self.location_confidence >= p.found_level and self._orientation_decided:
                self.state = TrackerState.FOUND
                self._nearby_tried = 0
                self._future = None     # a search for a lost location is no longer needed
            elif self.state == TrackerState.CHECKING and self.location_confidence < p.lost_level:
                self._drop_location()
            elif self.state == TrackerState.CHECKING:
                self._checking_frames += 1
                if self._checking_frames >= p.max_checking_frames:
                    self._drop_location()
        elif self.state == TrackerState.FOUND and self.location_confidence < p.lost_level:
            self.state = TrackerState.LOST
            self._nearby_tried = 0
        return reading, evidence

    def _evidence(self, image : BGRImage, readings : List[Reading]) -> Evidence:
        """What the readings (as is, and reversed while the orientation isn't decided) say about the location.
        Also keeps the previous readings and the plausible step counts per orientation."""
        p = self.parameters
        reading = readings[0]
        has_value = reading.problem is None and not reading.is_clapboard and not reading.is_partial_clapboard
        if not has_value or reading.confidence < p.min_confidence:
            self._previous = [None, None]
        if reading.problem in (ReadingProblem.TOO_DARK, ReadingProblem.STRIP_OFF):
            return Evidence.NONE
        if reading.problem == ReadingProblem.STRIP_NOT_SEEN:
            return Evidence.STRONG_AGAINST
        if reading.problem == ReadingProblem.BITS_UNCLEAR:
            return Evidence.WEAK_AGAINST
        assert self.location is not None
        if not _lit_leds_at_peaks(image, self.location, reading, p):
            self._previous = [None, None]
            return Evidence.WEAK_AGAINST
        if reading.is_clapboard:
            return Evidence.STRONG_FOR
        if reading.is_partial_clapboard:
            return Evidence.WEAK_FOR
        if reading.confidence < p.min_confidence:
            return Evidence.NONE
        plausible = [False] * len(readings)
        had_previous = self._previous[0] is not None
        max_step = float(p.max_step)
        if self._time is not None and self._previous_time is not None:
            max_step = p.max_counter_rate * max(0.0, self._time - self._previous_time) + p.step_margin
        for i, r in enumerate(readings):
            previous = self._previous[i]
            if previous is not None and _plausible_step(previous, r, max_step):
                plausible[i] = True
                self._plausible[i] += 1
            self._previous[i] = r
        self._previous_time = self._time
        if any(plausible):
            return Evidence.STRONG_FOR
        return Evidence.WEAK_AGAINST if had_previous else Evidence.WEAK_FOR

    def _follow_drift(self, image : BGRImage) -> None:
        """All LEDs are lit: move each LED position to its local peak, if the result is still a straight strip."""
        assert self.location is not None
        p = self.parameters
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32)
        radius = max(1, int(round(p.trace_radius * self.location.spacing)))
        moved = np.array([_local_peak(gray, x, y, radius)[:2] for x, y in self.location.positions])
        if _bend(moved) <= p.max_bend:
            self.location = StripLocation(positions=moved)

    def _reverse(self) -> None:
        assert self.location is not None
        self.location = StripLocation(positions=self.location.positions[::-1].copy())
        self._plausible.reverse()
        self._previous.reverse()

    def _drop_location(self) -> None:
        self.state = TrackerState.SEARCHING
        self.location = None
        self.location_confidence = 0.0
        self._orientation_decided = False
        self._plausible = [0, 0]
        self._previous = [None, None]

    # --- searching ---

    def _search_needed(self) -> bool:
        return self.state in (TrackerState.SEARCHING, TrackerState.LOST)

    def _next_search_is_nearby(self) -> bool:
        return self.state == TrackerState.LOST and self._nearby_tried < self.parameters.nearby_searches

    def _search(self, image : BGRImage, around : Optional[StripLocation], nearby : bool) -> Tuple[Optional[StripLocation], SearchReport]:
        """locate() on the whole image, or (nearby) on a crop around a location, and what it found on the
        way. Stateless: runs in the background thread."""
        report = SearchReport()
        if not nearby or around is None:
            return locate(image, self.parameters, report=report), report
        height, width = image.shape[:2]
        length = around.spacing * (GRAYCOUNTER_LED_COUNT - 1)
        margin = self.parameters.nearby_margin * length
        x0 = int(max(0, around.positions[:, 0].min() - margin))
        x1 = int(min(width, around.positions[:, 0].max() + margin + 1))
        y0 = int(max(0, around.positions[:, 1].min() - margin))
        y1 = int(min(height, around.positions[:, 1].max() + margin + 1))
        if x1 <= x0 or y1 <= y0:
            return None, report
        found = locate(image[y0:y1, x0:x1], self.parameters, report=report)
        offset = np.array([x0, y0], dtype=np.float64)
        report = report.shifted(offset)
        if found is None:
            return None, report
        return StripLocation(positions=found.positions + offset), report

    def _start_search(self, image : BGRImage) -> None:
        if self._executor is None:
            self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="graycounter-search")
        nearby = self._next_search_is_nearby()
        # Copy: the caller may reuse the image buffer, and the location may change meanwhile
        around = StripLocation(positions=self.location.positions.copy()) if self.location is not None else None
        self._future = self._executor.submit(self._search, image.copy(), around, nearby)
        self._search_of_last_image = True
        self._future_nearby = nearby

    def _collect_search(self) -> bool:
        """If a background search has finished, apply its result. True if that gave a new location."""
        if self._future is None or not self._future.done():
            return False
        future, self._future = self._future, None
        return self._apply_search(*future.result(), self._future_nearby)

    def _apply_search(self, found : Optional[StripLocation], report : SearchReport, nearby : bool) -> bool:
        """Use the result of a search. True if it gave a new location."""
        self.search_report = report
        if not self._search_needed():
            return False        # the old location recovered meanwhile
        if nearby:
            self._nearby_tried += 1
        if found is None:
            return False
        old = self.location if self.state == TrackerState.LOST else None
        orientation_decided = False
        if old is not None and self._orientation_decided:
            # Keep the direction of the old location: the strip has moved, not turned around
            if np.dot(found.positions[-1] - found.positions[0], old.positions[-1] - old.positions[0]) < 0:
                found = StripLocation(positions=found.positions[::-1].copy())
            orientation_decided = True
        self._drop_location()
        self.state = TrackerState.CHECKING
        self._checking_frames = 0
        self.location = found
        self.location_confidence = self.parameters.start_confidence
        self._orientation_decided = orientation_decided
        return True

def _lit_leds_at_peaks(image : BGRImage, location : StripLocation, reading : Reading, p : GrayCounterParameters) -> bool:
    """Do (nearly all) the end LEDs, and the data LEDs that the reading says are lit, have a brightness peak
    at their position? See max_missing_peaks. Unlit LEDs aren't checked: some cameras don't show them."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape
    radius = max(1, int(round(p.trace_radius * location.spacing)))
    lit = [0, GRAYCOUNTER_LED_COUNT - 1] + [i + 1 for i, b in enumerate(reading.bits) if b]
    missing = 0
    for i in lit:
        x, y = (int(round(v)) for v in location.positions[i])
        if not (radius <= x < width - radius and radius <= y < height - radius):
            missing += 1
            continue
        patch = gray[y - radius:y + radius + 1, x - radius:x + radius + 1]
        py, px = np.unravel_index(np.argmax(patch), patch.shape)
        if patch[py, px] > patch[radius, radius] and (py in (0, 2 * radius) or px in (0, 2 * radius)):
            missing += 1
    return missing <= p.max_missing_peaks * len(lit)

def _plausible_step(previous : Reading, current : Reading, max_step : float) -> bool:
    """Is there a pair of candidates where the value went up by 0..max_step (modulo the 16-bit wrap)?"""
    for a in previous.candidates:
        for b in current.candidates:
            if 0 <= (b - a) % (1 << GRAYCOUNTER_BIT_COUNT) <= max_step:
                return True
    return False

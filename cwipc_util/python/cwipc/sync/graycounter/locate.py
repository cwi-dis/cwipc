"""Finding the strip in an image: locate()."""
from typing import Optional, List, Tuple, Dict
from dataclasses import dataclass, field
import numpy as np
import numpy.typing as npt
import cv2
import scipy.ndimage
import scipy.spatial
from .strip import GRAYCOUNTER_LED_COUNT, BGRImage, StripLocation
from .parameters import GrayCounterParameters

__all__ = ["locate", "SearchReport", "Candidate"]

@dataclass
class Candidate:
    """Something locate() considered on the way to the strip (cwi-dis/cwipc#430)."""
    kind : str
    """"chain": a chain of spots that _fit_strip() couldn't follow to exactly 18 LEDs; "traced strip": the
    18 positions a trace of a chain gave (not yet the strip: it may still be rejected)."""
    positions : npt.NDArray[np.float64]
    """Shape (N, 2): the spots of the chain, or the 18 LED positions of the strip."""
    reason : str
    """Why it was rejected, or "best" for the strip locate() returned."""
    score : Optional[float] = None
    """The profile score, for a strip that got that far."""

@dataclass
class SearchReport:
    """What one locate() run produced on the way (cwi-dis/cwipc#430), for showing why the strip isn't found."""
    spots : npt.NDArray[np.float64] = field(default_factory=lambda: np.zeros((0, 2)))
    """Shape (N, 2): the small bright spots, over all kernel sizes (a spot can be there more than once)."""
    candidates : List[Candidate] = field(default_factory=list)
    """The chains and traced strips, each once (the same chain is found with several kernel sizes and seed sets)."""

    def shifted(self, offset : npt.NDArray[np.float64]) -> "SearchReport":
        """The same report with all positions moved by offset (for a search in a crop of the image)."""
        return SearchReport(spots=self.spots + offset,
                            candidates=[Candidate(c.kind, c.positions + offset, c.reason, c.score) for c in self.candidates])

    def _add(self, candidate : Candidate, seen : set) -> None:
        key = (candidate.kind, tuple(np.round(candidate.positions[[0, -1]]).astype(int).flatten()), len(candidate.positions))
        if key not in seen:
            seen.add(key)
            self.candidates.append(candidate)

@dataclass
class _Blobs:
    centers : npt.NDArray[np.float64]   # (N, 2) x, y
    colors : npt.NDArray[np.float64]    # (N, 3) mean B, G, R of the blob pixels
    peaks : npt.NDArray[np.float64]     # (N,) highest top-hat value in the blob

_POINT_DIRECTIONS = np.array([[np.cos(a), np.sin(a)] for a in np.arange(8) * np.pi / 4])

def _is_point_light(tophat : npt.NDArray[np.uint8], seeds : npt.NDArray[np.int_], point_radius : int, point_ratio : float) -> npt.NDArray[np.bool_]:
    """Which seeds (x, y) look like a point light: in each of 8 directions the top-hat value drops to at
    most point_ratio of the seed's value somewhere within point_radius pixels. A row of LEDs passes (between
    two LEDs it gets darker), a ridge (wood grain, an edge) doesn't (along the ridge it stays bright)."""
    if len(seeds) == 0:
        return np.zeros(0, dtype=np.bool_)
    height, width = tophat.shape
    peak = tophat[seeds[:, 1], seeds[:, 0]].astype(np.float32)
    worst = np.zeros(len(seeds), dtype=np.float32)
    for direction in _POINT_DIRECTIONS:
        lowest = np.full(len(seeds), np.inf, dtype=np.float32)
        for r in range(1, point_radius + 1):
            x = np.clip(np.round(seeds[:, 0] + r * direction[0]).astype(int), 0, width - 1)
            y = np.clip(np.round(seeds[:, 1] + r * direction[1]).astype(int), 0, height - 1)
            lowest = np.minimum(lowest, tophat[y, x])
        worst = np.maximum(worst, lowest)
    return worst <= point_ratio * peak

def _find_blobs(image : BGRImage, kernel_size : int, threshold : int, peak_window : int, point_radius : int, point_ratio : float) -> _Blobs:
    """Find small bright spots: candidate LEDs, lit or not.

    A spot is a local maximum of the top-hat image (brighter than everything within peak_window), at least
    threshold high, that looks like a point light (see _is_point_light). Not a connected region above the
    threshold: when the strip between the LEDs is lit too (a light background, daylight on the strip), all
    LEDs would merge into one region."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel_size, kernel_size))
    tophat = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, kernel)
    window = cv2.getStructuringElement(cv2.MORPH_RECT, (peak_window, peak_window))
    is_peak = (tophat == cv2.dilate(tophat, window)) & (tophat >= threshold)
    # A flat top (a saturated LED) gives a plateau of equal maxima: one spot, at its centre
    n, _, stats, centroids = cv2.connectedComponentsWithStats(is_peak.astype(np.uint8))
    keep = stats[1:, cv2.CC_STAT_AREA] <= peak_window * peak_window
    seeds = np.round(centroids[1:][keep]).astype(int)
    seeds = seeds[_is_point_light(tophat, seeds, point_radius, point_ratio)]
    if len(seeds) == 0:
        return _Blobs(centers=np.zeros((0, 2)), colors=np.zeros((0, 3)), peaks=np.zeros(0))
    # Refine to the centroid of the top-hat values in the 3x3 around each spot; colour from the same 3x3
    weights = tophat.astype(np.float32)
    height, width = weights.shape
    ys, xs = np.mgrid[0:height, 0:width].astype(np.float32)
    total = cv2.boxFilter(weights, -1, (3, 3), normalize=False)
    sum_x = cv2.boxFilter(weights * xs, -1, (3, 3), normalize=False)
    sum_y = cv2.boxFilter(weights * ys, -1, (3, 3), normalize=False)
    mean_color = cv2.blur(image.astype(np.float32), (3, 3))
    sx, sy = seeds[:, 0], seeds[:, 1]
    t = np.maximum(total[sy, sx], 1e-6)
    centers = np.stack([sum_x[sy, sx] / t, sum_y[sy, sx] / t], axis=1).astype(np.float64)
    return _Blobs(
        centers=centers,
        colors=mean_color[sy, sx].astype(np.float64),
        peaks=tophat[sy, sx].astype(np.float64),
    )

#
# Locating the strip
#

def locate(
        image : BGRImage, 
        parameters : Optional[GrayCounterParameters] = None,
        *, 
        verbose : bool = False,
        report : Optional[SearchReport] = None
    ) -> Optional[StripLocation]:
    """Find the GrayCounter strip in an image.

    The strip is found by its geometry, because the colours of the LEDs are unreliable (they are
    overexposed, and in some lighting the red and blue ends look almost white):

    - Find small bright spots. Off LEDs show up too, as faint spots.
    - Find chains of at least min_chain spots with equal steps of min_spacing to max_spacing pixels
      (allowing for one missing spot at a time), through at least one green spot (green more than
      green_margin above both red and blue). A lit data LED is about the only clearly green thing in a
      scene, while the scene has many other regular structures (lights, rigs).
    - With any_spot_chains, also chains through any spot: in a clapboard frame no LED is green, but all
      18 are lit. Some cameras (the Orbbec) don't show unlit LEDs at all, so there the strip is only
      found in a clapboard frame.
    - For the longest chains, follow the strip in the image in both directions until it ends (see
      _fit_strip). It must have exactly 18 LEDs, on a straight line (max_bend).
    - Check that the brightness profile along the strip goes up and down with the LED spacing (a
      score of -1..1 that must be at least min_score), and keep the best.
    - The end with the most red (relative to blue) is taken as the red end. That is often wrong when the
      end LEDs are saturated: GrayCounterTracker decides the orientation from the readings.

    The names are fields of GrayCounterParameters. Returns None if nothing that looks like a strip was found.
    With report, what was found on the way (spots, chains, traced strips and why each was rejected) is added to it.
    """
    p = parameters or GrayCounterParameters()
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32)
    brightest = image.max(axis=2).astype(np.float32)    # the brightest colour channel, for end_led_fraction
    best_score = -1.0
    best : Optional[npt.NDArray[np.float64]] = None
    seen : set = set()
    strips : List[Candidate] = []
    for kernel_size in p.kernel_sizes:
        blobs = _find_blobs(image, kernel_size=kernel_size, threshold=p.blob_threshold, peak_window=p.peak_window,
                             point_radius=p.point_radius, point_ratio=p.point_ratio)
        if report is not None:
            report.spots = np.vstack([report.spots, blobs.centers])
        green = blobs.colors[:, 1] - np.maximum(blobs.colors[:, 0], blobs.colors[:, 2]) > p.green_margin
        seed_sets = [("green", green)]
        if p.any_spot_chains:
            seed_sets.append(("any", np.ones(len(blobs.centers), dtype=np.bool_)))
        for seed_name, seeds in seed_sets:
            chains = _find_chains(blobs.centers, seeds, p.min_spacing, p.max_spacing, p.min_chain, p.chain_tolerance)
            if verbose:
                print(f"graycounter.locate: kernel {kernel_size}, {seed_name} seeds: {len(blobs.centers)} spots, {seeds.sum()} seeds, {len(chains)} chains, longest {[len(c) for c in chains[:p.max_candidates]]}")
            for chain in chains[:p.max_candidates]:
                candidate, why = _fit_strip(gray, brightest, blobs.centers, chain, p)
                if candidate is None:
                    if report is not None:
                        report._add(Candidate("chain", np.array([blobs.centers[chain[k]] for k in sorted(chain)]), why), seen)
                    continue
                if np.linalg.norm(candidate[-1] - candidate[0]) < p.min_spacing * (GRAYCOUNTER_LED_COUNT - 1):
                    if report is not None:
                        report._add(Candidate("traced strip", candidate, "doubles back"), seen)
                    continue    # too short to be a strip (the trace doubled back on itself)
                if _bend(candidate) > p.max_bend:
                    if verbose:
                        print(f"graycounter.locate: strip from {np.round(candidate[0], 1)} to {np.round(candidate[-1], 1)} not straight: {_bend(candidate):.2f}")
                    if report is not None:
                        report._add(Candidate("traced strip", candidate, f"bent {_bend(candidate):.2f}"), seen)
                    continue
                score = float(_profile_scores(gray, candidate[0:1], candidate[-1:])[0])
                if report is not None:
                    strips.append(Candidate("traced strip", candidate, "", score))
                if verbose:
                    print(f"graycounter.locate: chain of {len(chain)} spots: strip from {np.round(candidate[0], 1)} to {np.round(candidate[-1], 1)}, score {score:.2f}")
                if score > best_score:
                    best_score = score
                    best = candidate
    if report is not None:
        strips.sort(key=lambda strip: strip.positions is not best)     # the best one first, so a duplicate of it doesn't hide it
        for strip in strips:
            if strip.positions is best:
                strip.reason = "best" if best_score >= p.min_score else f"score {best_score:.2f}"
            else:
                strip.reason = f"score {strip.score:.2f}" if strip.score is not None and strip.score < p.min_score else "worse score"
            report._add(strip, seen)
    if best is None or best_score < p.min_score:
        return None
    positions = best
    # Orientation: compare red minus blue at both ends
    redness = []
    for x, y in (positions[0], positions[-1]):
        xi, yi = int(round(x)), int(round(y))
        patch = image[max(0, yi - 1):yi + 2, max(0, xi - 1):xi + 2].reshape(-1, 3).astype(np.float64)
        brightest = patch[np.argsort(patch.sum(axis=1))[-3:]].mean(axis=0)
        redness.append(brightest[2] - brightest[0])
    if verbose:
        print(f"graycounter.locate: red minus blue at the ends: {np.round(redness, 1)}")
    if redness[1] > redness[0]:
        positions = positions[::-1].copy()
    return StripLocation(positions=positions)

def _bend(positions : npt.NDArray[np.float64]) -> float:
    """How far the LED positions are from a straight line: the largest distance of an LED from the best
    fitting line, as a fraction of the mean spacing."""
    centered = positions - positions.mean(axis=0)
    _, _, vt = np.linalg.svd(centered)
    spacing = float(np.linalg.norm(positions[-1] - positions[0])) / (GRAYCOUNTER_LED_COUNT - 1)
    return float(np.abs(centered @ vt[1]).max()) / max(spacing, 1e-6)

def _find_chains(centers : npt.NDArray[np.float64], seeds : npt.NDArray[np.bool_], min_spacing : float, max_spacing : float, min_chain : int, chain_tolerance : float) -> List[Dict[int, int]]:
    """Find chains of spots with (about) equal steps between them, starting from a pair of neighbouring
    spots of which at least one is a seed. A chain maps an LED index (relative, can be negative) to a
    spot index. Returned longest first."""
    if len(centers) < min_chain:
        return []
    tree = scipy.spatial.cKDTree(centers)
    pairs = tree.query_pairs(max_spacing, output_type='ndarray')
    if len(pairs) == 0:
        return []
    distances = np.linalg.norm(centers[pairs[:, 1]] - centers[pairs[:, 0]], axis=1)
    pairs = pairs[(distances >= min_spacing) & (seeds[pairs[:, 0]] | seeds[pairs[:, 1]])]
    used = set()
    chains : List[Dict[int, int]] = []
    max_span = GRAYCOUNTER_LED_COUNT + 1
    for i, j in pairs:
        if (i, j) in used:
            continue
        chain = {0: int(i), 1: int(j)}
        members = {int(i), int(j)}
        for direction in (1, -1):
            k = 1 if direction == 1 else 0
            current = centers[chain[k]]
            step = (centers[j] - centers[i]) * direction
            while max(chain) - min(chain) < max_span:
                found = False
                tolerance = max(1.0, chain_tolerance * float(np.linalg.norm(step)))
                for skip in (1, 2):
                    distance, index = tree.query(current + skip * step)
                    if distance < tolerance and int(index) not in members:
                        k += skip * direction
                        new_step = (centers[index] - current) / skip
                        step = 0.5 * step + 0.5 * new_step
                        current = centers[index]
                        chain[k] = int(index)
                        members.add(int(index))
                        found = True
                        break
                if not found:
                    break
        ordered = [chain[k] for k in sorted(chain)]
        for a_, b_ in zip(ordered[:-1], ordered[1:]):
            used.add((a_, b_))
            used.add((b_, a_))
        if len(chain) >= min_chain:
            chains.append(chain)
    chains.sort(key=len, reverse=True)
    # Remove chains that are mostly part of a longer one
    result : List[Dict[int, int]] = []
    for chain in chains:
        members = set(chain.values())
        if any(len(members & set(other.values())) > len(members) // 2 for other in result):
            continue
        result.append(chain)
    return result

def _peak_at(gray : npt.NDArray[np.float32], x : float, y : float, radius : int) -> float:
    height, width = gray.shape
    xi, yi = int(round(x)), int(round(y))
    patch = gray[max(0, yi - radius):min(height, yi + radius + 1), max(0, xi - radius):min(width, xi + radius + 1)]
    return float(patch.max()) if patch.size else 0.0

def _local_peak(gray : npt.NDArray[np.float32], x : float, y : float, radius : int) -> Tuple[float, float, float]:
    """The brightest pixel within radius of (x, y), refined to the centroid of the bright pixels around it.
    Returns x, y, brightness."""
    height, width = gray.shape
    xi, yi = int(round(x)), int(round(y))
    x0, x1, y0, y1 = max(0, xi - radius), min(width, xi + radius + 1), max(0, yi - radius), min(height, yi + radius + 1)
    patch = gray[y0:y1, x0:x1]
    if patch.size == 0:
        return x, y, 0.0
    py, px = np.unravel_index(np.argmax(patch), patch.shape)
    peak = float(patch[py, px])
    # Centroid of a 3x3 neighbourhood of the peak, weighted by brightness above the patch minimum
    cy, cx = y0 + py, x0 + px
    ny0, ny1, nx0, nx1 = max(0, cy - 1), min(height, cy + 2), max(0, cx - 1), min(width, cx + 2)
    neighbourhood = gray[ny0:ny1, nx0:nx1] - patch.min()
    ys, xs = np.mgrid[ny0:ny1, nx0:nx1]
    total = float(neighbourhood.sum())
    if total <= 0:
        return float(cx), float(cy), peak
    return float((xs * neighbourhood).sum() / total), float((ys * neighbourhood).sum() / total), peak

def _fit_strip(gray : npt.NDArray[np.float32], brightest : npt.NDArray[np.float32], centers : npt.NDArray[np.float64], chain : Dict[int, int], p : GrayCounterParameters) -> Tuple[Optional[npt.NDArray[np.float64]], str]:
    """Given a chain, follow the strip in the image in both directions until it ends.

    The chain only gives a starting point, a direction and an estimate of the LED spacing: its steps
    may be one, two or three LEDs (when LEDs in between weren't found as spots), so all three are
    tried. Positions aren't predicted from a model of the whole strip, because seen at an angle the
    spacing changes along the strip. Instead each next LED is searched near one step beyond the
    previous one. Every LED (also an off one) is brighter than the surroundings of the strip, so the
    trace stops at the first position that is about as dark as the surroundings. Returns None unless
    that gives 18 LEDs, with why not: "low contrast", or the trace length per divisor tried, for example
    "trace 7/25+" (25+: the trace ran on past 18 + trace_overrun; "18 irregular": 18 positions, but not
    evenly spaced, see max_step_deviation).

    A trace may run past the end LEDs (onto a glowing lath): positions at its ends that are much less
    bright than the lit LEDs of the chain are trimmed off first (end_led_fraction, on the brightest colour
    channel in brightest). An unlit LED can only be between lit ones, never at an end.
    """
    indices = sorted(chain)
    points = np.array([centers[chain[k]] for k in indices])
    steps = np.linalg.norm(np.diff(points, axis=0), axis=1) / np.diff(indices)
    chain_step = float(np.median(steps))
    direction = (points[-1] - points[0]) / np.linalg.norm(points[-1] - points[0])
    start = points[len(points) // 2]
    # The surroundings: next to the chain, on both sides
    normal = np.array([-direction[1], direction[0]])
    surroundings = [_peak_at(gray, *(point + side * 1.5 * chain_step * normal), 0) for point in points for side in (-1, 1)]
    dark = float(np.median(surroundings))
    led_level = float(np.median([_peak_at(gray, x, y, 1) for x, y in points]))
    if led_level - dark < p.trace_min_contrast:
        return None, "low contrast"
    threshold = dark + max(p.trace_min_contrast, p.trace_threshold_fraction * (led_level - dark))
    end_level = p.end_led_fraction * float(np.median([_peak_at(brightest, x, y, 1) for x, y in points]))
    max_length = GRAYCOUNTER_LED_COUNT + p.trace_overrun
    lengths = []
    for divisor in (1, 2, 3):
        spacing = chain_step / divisor
        if spacing < 2:
            break
        trace = _trace(gray, start, direction * spacing, threshold, p.trace_radius, max_length)
        if trace is not None:
            while trace and _peak_at(brightest, *trace[0], 1) < end_level:
                trace = trace[1:]
            while trace and _peak_at(brightest, *trace[-1], 1) < end_level:
                trace = trace[:-1]
        if trace is None:
            lengths.append(f"{max_length + 1}+")
        elif len(trace) == GRAYCOUNTER_LED_COUNT:
            steps = np.linalg.norm(np.diff(np.array(trace), axis=0), axis=1)
            median_step = float(np.median(steps))
            if np.all(np.abs(steps - median_step) <= p.max_step_deviation * median_step):
                return np.array(trace), ""
            lengths.append("18 irregular")
        else:
            lengths.append(str(len(trace)))
    return None, "trace " + "/".join(lengths)

def _trace(gray : npt.NDArray[np.float32], start : npt.NDArray[np.float64], step : npt.NDArray[np.float64], threshold : float, trace_radius : float, max_length : int = GRAYCOUNTER_LED_COUNT) -> Optional[List[npt.NDArray[np.float64]]]:
    """Follow a row of spots from start, in both directions, until it ends. None if it gets longer than
    max_length.

    Each next position is the local peak near one step beyond the previous one. It also ends where that
    peak is less than half a step further along than the previous position: on a wide blob (LEDs fused
    into a bar, or one LED that is wider than the step) the peak pulls the position back to the same
    place, and the trace would otherwise add that place again and again until it seems too long
    (cwi-dis/cwipc#426, small RealSense strips)."""
    step_length = float(np.linalg.norm(step))
    radius = max(1, int(round(trace_radius * step_length)))
    x, y, _ = _local_peak(gray, start[0], start[1], radius)
    trace = [np.array([x, y])]
    for sign in (1, -1):
        current_step = step * sign
        while True:
            predicted = trace[-1] + current_step
            x, y, peak = _local_peak(gray, predicted[0], predicted[1], radius)
            if peak < threshold:
                break
            advance = float(np.dot(np.array([x, y]) - trace[-1], current_step)) / max(float(np.linalg.norm(current_step)), 1e-6)
            if advance < 0.5 * step_length:
                break
            trace.append(np.array([x, y]))
            if len(trace) > max_length:
                return None
            # Follow changes in spacing and direction, smoothed over the last few steps
            recent = trace[-4:]
            current_step = (recent[-1] - recent[0]) / (len(recent) - 1)
        trace.reverse()
    return trace

_PROFILE_SAMPLES_PER_LED = 8

def _profile_scores(gray : npt.NDArray[np.float32], ends_red : npt.NDArray[np.float64], ends_blue : npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
    """For each pair of ends, how much the brightness profile between them looks like a row of 18 LEDs."""
    intervals = GRAYCOUNTER_LED_COUNT - 1
    n_samples = intervals * _PROFILE_SAMPLES_PER_LED + 1
    t = np.linspace(0, 1, n_samples)
    direction = ends_blue - ends_red                                   # (P, 2)
    normal = np.stack([-direction[:, 1], direction[:, 0]], axis=1) / np.linalg.norm(direction, axis=1)[:, None]
    profiles = None
    # Take the maximum over a few lines next to each other, so a line that misses the LED centres by a pixel still sees them
    for offset in (-1.0, 0.0, 1.0):
        points = ends_red[:, None, :] + direction[:, None, :] * t[None, :, None] + offset * normal[:, None, :]
        values = scipy.ndimage.map_coordinates(gray, [points[..., 1].ravel(), points[..., 0].ravel()], order=1, mode='nearest')
        values = values.reshape(len(ends_red), n_samples)
        profiles = values if profiles is None else np.maximum(profiles, values)
    assert profiles is not None
    # Remove everything slower than the LED spacing (runs of lit and unlit LEDs), keep the LED-to-LED ripple
    trend = scipy.ndimage.uniform_filter1d(profiles, size=_PROFILE_SAMPLES_PER_LED + 1, axis=1, mode='nearest')
    ripple = profiles - trend
    ripple -= ripple.mean(axis=1, keepdims=True)
    ripple_norm = np.linalg.norm(ripple, axis=1)
    ripple_norm[ripple_norm == 0] = 1
    # Correlate with a complex exponential with (about) one period per LED interval. Taking the magnitude
    # ignores the phase, and trying frequencies near 17 periods allows for ends that are a bit off and for
    # perspective. The range must stay well away from 16 and 18 periods, which would accept
    # a data LED as an end.
    scores = np.zeros(len(ends_red))
    for frequency in np.linspace(intervals - 0.4, intervals + 0.4, 9):
        wave = np.exp(2j * np.pi * frequency * t)
        magnitude = np.abs(ripple @ wave) / (ripple_norm * np.linalg.norm(wave))
        scores = np.maximum(scores, magnitude)
    return scores

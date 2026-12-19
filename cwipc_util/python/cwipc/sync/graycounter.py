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
- tracker: a GrayCounterTracker, one per camera, with two phases:
- learning phase: the tracker looks at a series of images and decides on a strip location. It returns
  no values yet.
- measuring phase: the tracker reads values at that location, and doesn't change it any more.
- verdict: the outcome of the learning phase: can this camera's strip be read, and if not, why not.

Images are numpy arrays of height*width*3 uint8 in B, G, R order: what cv2.imread() and
cwipc_metadata.get_all_images() return.
"""
from dataclasses import dataclass, field
from typing import Optional, List, Tuple, Dict
import numpy as np
import numpy.typing as npt
import cv2
import scipy.ndimage
import scipy.spatial

__all__ = [
    "GRAYCOUNTER_LED_COUNT", "GRAYCOUNTER_BIT_COUNT",
    "StripLocation", "Reading", "Verdict", "GrayCounterTracker",
    "locate", "read", "gray_to_binary",
]

GRAYCOUNTER_LED_COUNT = 18
GRAYCOUNTER_BIT_COUNT = GRAYCOUNTER_LED_COUNT - 2

BGRImage = npt.NDArray[np.uint8]

@dataclass
class StripLocation:
    """Image positions of the 18 LEDs of the strip, as seen by one camera."""
    positions : npt.NDArray[np.float64]
    """Array of shape (18, 2): x, y image coordinates. Index 0 is the red LED, 17 the blue LED."""

    @property
    def red_end(self) -> Tuple[float, float]:
        return float(self.positions[0][0]), float(self.positions[0][1])

    @property
    def blue_end(self) -> Tuple[float, float]:
        return float(self.positions[-1][0]), float(self.positions[-1][1])

    @property
    def spacing(self) -> float:
        """Average distance between neighbouring LEDs, in pixels."""
        return float(np.linalg.norm(self.positions[-1] - self.positions[0]) / (GRAYCOUNTER_LED_COUNT - 1))

@dataclass
class Reading:
    """What one image shows of the GrayCounter."""
    value_min : int
    """Lowest counter value (binary, decoded from the Gray code) consistent with the image."""
    value_max : int
    """Highest counter value consistent with the image. Equal to value_min if all bits were decided."""
    candidates : List[int]
    """All counter values consistent with the image, sorted. Not all values between value_min and
    value_max: an uncertain high bit gives candidates far apart. Empty for a clapboard frame or when too
    many bits are uncertain."""
    uncertain_bits : int
    """Number of data LEDs that were neither clearly on nor clearly off."""
    is_clapboard : bool
    """True if the strip showed the clapboard pattern. The values are meaningless then."""
    confidence : float
    """0..1. Low means the location is probably wrong (the strip moved, or was never there)."""
    contrast : float = 0.0
    """Brightness of the end LEDs (always lit) minus that of the strip between the LEDs, in grey levels.
    Much lower than usual means the strip is off, covered, or not there."""
    bits : List[Optional[bool]] = field(default_factory=list)
    """Per data LED (bit 0 first): True on, False off, None uncertain."""
    levels : npt.NDArray[np.float64] = field(default_factory=lambda: np.zeros(0))
    """Per LED (all 18): the peak brightness, scaled so the strip between the LEDs is 0 and the mean of the end LEDs 1. For debugging."""

def gray_to_binary(gray : int) -> int:
    """Decode a Gray-coded value."""
    value = gray
    gray >>= 1
    while gray:
        value ^= gray
        gray >>= 1
    return value

#
# Blob detection
#

@dataclass
class _Blobs:
    centers : npt.NDArray[np.float64]   # (N, 2) x, y
    colors : npt.NDArray[np.float64]    # (N, 3) mean B, G, R of the blob pixels
    peaks : npt.NDArray[np.float64]     # (N,) highest top-hat value in the blob

def _find_blobs(image : BGRImage, kernel_size : int, threshold : int, max_area : int) -> _Blobs:
    """Find small bright spots: candidate LEDs, lit or not."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel_size, kernel_size))
    tophat = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, kernel)
    _, mask = cv2.threshold(tophat, threshold, 255, cv2.THRESH_BINARY)
    n, labels, stats, centroids = cv2.connectedComponentsWithStats(mask)
    centers = []
    colors = []
    peaks = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area > max_area or w >= kernel_size or h >= kernel_size:
            continue
        sel = labels[y:y+h, x:x+w] == i
        colors.append(image[y:y+h, x:x+w][sel].mean(axis=0))
        peaks.append(tophat[y:y+h, x:x+w][sel].max())
        centers.append(centroids[i])
    return _Blobs(
        centers=np.array(centers, dtype=np.float64).reshape(-1, 2),
        colors=np.array(colors, dtype=np.float64).reshape(-1, 3),
        peaks=np.array(peaks, dtype=np.float64),
    )

#
# Locating the strip
#

def locate(
        image : BGRImage, 
        *, 
        min_spacing : float = 2.5, 
        max_spacing : float = 20, 
        min_chain : int = 4,
        min_score : float = 0.4,
        max_candidates : int = 25,
        green_margin : float = 5,
        kernel_size : int = 11, 
        blob_threshold : int = 25,
        verbose : bool = False
    ) -> Optional[StripLocation]:
    """Find the GrayCounter strip in an image.

    The strip is found by its geometry, because the colours of the LEDs are unreliable (they are
    overexposed, and in some lighting the red and blue ends look almost white):

    - Find small bright spots. Off LEDs show up too, as faint spots.
    - Find chains of at least min_chain spots with equal steps of min_spacing to max_spacing pixels
      (allowing for one missing spot at a time), through at least one green spot (green more than
      green_margin above both red and blue). A lit data LED is about the only clearly green thing in a
      scene, while the scene has many other regular structures (lights, rigs). So the strip is not found
      in an image where no data LED is lit (value 0, or the clapboard): try another image.
    - For the longest chains, follow the strip in the image in both directions until it ends (see
      _fit_strip). It must have exactly 18 LEDs.
    - Check that the brightness profile along the strip goes up and down with the LED spacing (a
      score of -1..1 that must be at least min_score), and keep the best.
    - The end with the most red (relative to blue) is the red end.

    Returns None if nothing that looks like a strip was found.
    """
    blobs = _find_blobs(image, kernel_size=kernel_size, threshold=blob_threshold, max_area=kernel_size*kernel_size//2)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32)
    green = blobs.colors[:, 1] - np.maximum(blobs.colors[:, 0], blobs.colors[:, 2]) > green_margin
    chains = _find_chains(blobs.centers, green, min_spacing, max_spacing, min_chain)
    if verbose:
        print(f"graycounter.locate: {len(blobs.centers)} spots, {green.sum()} green, {len(chains)} chains, longest {[len(c) for c in chains[:max_candidates]]}")
    best_score = -1.0
    best : Optional[npt.NDArray[np.float64]] = None
    for chain in chains[:max_candidates]:
        candidate = _fit_strip(gray, blobs.centers, chain)
        if candidate is None:
            continue
        score = float(_profile_scores(gray, candidate[0:1], candidate[-1:])[0])
        if verbose:
            print(f"graycounter.locate: chain of {len(chain)} spots: strip from {np.round(candidate[0], 1)} to {np.round(candidate[-1], 1)}, score {score:.2f}")
        if score > best_score:
            best_score = score
            best = candidate
    if best is None or best_score < min_score:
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

def _find_chains(centers : npt.NDArray[np.float64], seeds : npt.NDArray[np.bool_], min_spacing : float, max_spacing : float, min_chain : int) -> List[Dict[int, int]]:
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
                tolerance = max(1.0, 0.3 * float(np.linalg.norm(step)))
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

def _fit_strip(gray : npt.NDArray[np.float32], centers : npt.NDArray[np.float64], chain : Dict[int, int]) -> Optional[npt.NDArray[np.float64]]:
    """Given a chain, follow the strip in the image in both directions until it ends.

    The chain only gives a starting point, a direction and an estimate of the LED spacing: its steps
    may be one, two or three LEDs (when LEDs in between weren't found as spots), so all three are
    tried. Positions aren't predicted from a model of the whole strip, because seen at an angle the
    spacing changes along the strip. Instead each next LED is searched near one step beyond the
    previous one. Every LED (also an off one) is brighter than the surroundings of the strip, so the
    trace stops at the first position that is about as dark as the surroundings. Returns None unless
    that gives 18 LEDs.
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
    if led_level - dark < 15:
        return None
    threshold = dark + max(15.0, 0.12 * (led_level - dark))
    for divisor in (1, 2, 3):
        spacing = chain_step / divisor
        if spacing < 2:
            break
        trace = _trace(gray, start, direction * spacing, threshold)
        if trace is not None and len(trace) == GRAYCOUNTER_LED_COUNT:
            return np.array(trace)
    return None

def _trace(gray : npt.NDArray[np.float32], start : npt.NDArray[np.float64], step : npt.NDArray[np.float64], threshold : float) -> Optional[List[npt.NDArray[np.float64]]]:
    """Follow a row of spots from start, in both directions, until it ends. None if it gets too long."""
    radius = max(1, int(round(0.35 * float(np.linalg.norm(step)))))
    x, y, _ = _local_peak(gray, start[0], start[1], radius)
    trace = [np.array([x, y])]
    for sign in (1, -1):
        current_step = step * sign
        while True:
            predicted = trace[-1] + current_step
            x, y, peak = _local_peak(gray, predicted[0], predicted[1], radius)
            if peak < threshold:
                break
            trace.append(np.array([x, y]))
            if len(trace) > GRAYCOUNTER_LED_COUNT:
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

#
# Reading the values
#

def _sample_peaks(image : BGRImage, gray : npt.NDArray[np.float64], location : StripLocation) -> Tuple[npt.NDArray[np.float64], npt.NDArray[np.float64], float]:
    """Return, per LED, the peak brightness near the position and the mean BGR color around that peak,
    and the median brightness halfway between neighbouring LEDs (the strip itself)."""
    height, width = gray.shape
    radius = max(1, int(round(0.2 * location.spacing)))
    peaks = np.zeros(GRAYCOUNTER_LED_COUNT)
    colors = np.zeros((GRAYCOUNTER_LED_COUNT, 3))
    for i, (x, y) in enumerate(location.positions):
        xi, yi = int(round(x)), int(round(y))
        x0, x1 = max(0, xi - radius), min(width, xi + radius + 1)
        y0, y1 = max(0, yi - radius), min(height, yi + radius + 1)
        patch = gray[y0:y1, x0:x1]
        if patch.size == 0:
            continue
        py, px = np.unravel_index(np.argmax(patch), patch.shape)
        peaks[i] = patch[py, px]
        cy, cx = y0 + py, x0 + px
        colors[i] = image[max(0, cy - 1):cy + 2, max(0, cx - 1):cx + 2].reshape(-1, 3).mean(axis=0)
    gaps = []
    for x, y in (location.positions[:-1] + location.positions[1:]) / 2:
        xi, yi = int(round(x)), int(round(y))
        if 0 <= xi < width and 0 <= yi < height:
            gaps.append(gray[yi, xi])
    gap = float(np.median(gaps)) if gaps else 0.0
    return peaks, colors, gap

def _otsu_split(values : npt.NDArray[np.float64]) -> Tuple[float, float, float]:
    """Split values into a low and a high group with the largest between-group variance.
    Returns the threshold and the means of both groups."""
    ordered = np.sort(values)
    best = (-1.0, float(ordered[0]), float(ordered[0]), float(ordered[-1]))
    for split in range(1, len(ordered)):
        low, high = ordered[:split], ordered[split:]
        between = len(low) * len(high) * (high.mean() - low.mean()) ** 2
        if between > best[0]:
            best = (between, float((ordered[split - 1] + ordered[split]) / 2), float(low.mean()), float(high.mean()))
    return best[1], best[2], best[3]

def read(
        image : BGRImage, 
        location : StripLocation, 
        *, 
        uncertain_band : float = 0.2, 
        min_separation : float = 0.3, 
        max_uncertain : int = 4,
        min_contrast : float = 10,
        color_margin : float = 8,
        clapboard_level : float = 0.7
    ) -> Reading:
    """Read the GrayCounter value at a known strip location.

    The peak brightness of the 16 data LEDs is split into an off and an on group (an off LED is still
    brighter than the strip around it, and an overexposed LED that was lit for only part of the exposure
    looks lit). Peaks closer to the threshold than uncertain_band times the distance between the group
    means are uncertain.

    If the groups are less than min_separation times the contrast of the end LEDs apart, all data LEDs
    look alike. That is only a real reading if they are all lit in colour: magenta (the clapboard) or
    green (Gray value 0xffff, rare). Otherwise the strip is off or covered (its LED windows still look
    like a row of equal spots), and confidence is 0. Colours count when the median data LED is more than
    color_margin magenta or green.

    A clapboard is recognised when at least 12 of the 16 data LEDs have a level (see Reading.levels) of
    at least clapboard_level, and those are magenta.

    With more than max_uncertain uncertain bits no value range is computed (it would be too wide to be
    useful) and confidence is 0. Confidence is also 0 if the contrast of the end LEDs is below
    min_contrast: when the strip is off, its LED windows still look like a row of equal spots.

    Reading.levels are the peaks scaled so the strip between the LEDs is 0 and the mean of the end LEDs 1.
    """
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float64)
    peaks, colors, gap = _sample_peaks(image, gray, location)
    end_level = (peaks[0] + peaks[-1]) / 2
    contrast = end_level - gap
    levels = (peaks - gap) / contrast if contrast >= 1 else np.zeros(GRAYCOUNTER_LED_COUNT)
    data = peaks[1:-1]
    threshold, low_mean, high_mean = _otsu_split(data)
    separation = high_mean - low_mean
    data_colors = colors[1:-1]
    magenta = float(np.median((data_colors[:, 0] + data_colors[:, 2]) / 2 - data_colors[:, 1]))
    green = float(np.median(data_colors[:, 1] - np.maximum(data_colors[:, 0], data_colors[:, 2])))
    bits : List[Optional[bool]] = []
    nothing_to_read = False
    if contrast < 1 or separation < min_separation * contrast:
        all_lit = magenta > color_margin or green > color_margin
        nothing_to_read = not all_lit
        bits = [True if all_lit else None] * GRAYCOUNTER_BIT_COUNT
    else:
        for value in data:
            if value > threshold + uncertain_band * separation:
                bits.append(True)
            elif value < threshold - uncertain_band * separation:
                bits.append(False)
            else:
                bits.append(None)
    # Clapboard: (nearly) all data LEDs about as bright as the end LEDs, and magenta rather than green.
    # Judged on the levels, not on the on/off split: the clapboard LEDs aren't all equally bright, so
    # the split may still find two groups.
    bright = [i for i in range(GRAYCOUNTER_BIT_COUNT) if levels[i + 1] >= clapboard_level]
    is_clapboard = False
    if len(bright) >= GRAYCOUNTER_BIT_COUNT * 3 // 4 and contrast >= min_contrast:
        bright_colors = data_colors[bright]
        is_clapboard = bool(np.median((bright_colors[:, 0] + bright_colors[:, 2]) / 2 - bright_colors[:, 1]) > color_margin)
    if is_clapboard:
        bits = [True] * GRAYCOUNTER_BIT_COUNT
    # Confidence: are the ends the right colours, and how many bits are decided
    red_ok = colors[0][2] > colors[0][0]
    blue_ok = colors[-1][0] > colors[-1][2]
    uncertain = [i for i, b in enumerate(bits) if b is None]
    confidence = (1 - len(uncertain) / GRAYCOUNTER_BIT_COUNT) * (0.5 + 0.25 * red_ok + 0.25 * blue_ok)
    if contrast < min_contrast or nothing_to_read:
        confidence = 0.0
    if is_clapboard or len(uncertain) > max_uncertain:
        if len(uncertain) > max_uncertain:
            confidence = 0.0
        return Reading(value_min=0, value_max=0, candidates=[], uncertain_bits=len(uncertain), 
                       is_clapboard=is_clapboard, confidence=confidence, contrast=contrast, bits=bits, levels=levels)
    base = 0
    for i, b in enumerate(bits):
        if b:
            base |= 1 << i
    values = set()
    for combination in range(1 << len(uncertain)):
        gray_code = base
        for j, bit_index in enumerate(uncertain):
            if combination & (1 << j):
                gray_code |= 1 << bit_index
        values.add(gray_to_binary(gray_code))
    candidates = sorted(values)
    return Reading(value_min=candidates[0], value_max=candidates[-1], candidates=candidates, uncertain_bits=len(uncertain),
                   is_clapboard=False, confidence=confidence, contrast=contrast, bits=bits, levels=levels)

#
# Following the strip over time
#

@dataclass
class Verdict:
    """The outcome of a tracker's learning phase."""
    ok : bool
    """True if the strip can be read in this camera's images."""
    reason : str
    """Why not (or a summary if it can)."""
    location : Optional[StripLocation]
    """The strip location the measuring phase will use (None if no consistent location was found)."""
    frames : int
    """Number of images seen in the learning phase."""
    located : int
    """Number of those in which locate() found the strip."""
    agreeing : int
    """Number of those locations that agree with the chosen one."""
    readable : int
    """Number of images (after the location was known) with a confident reading."""
    plausible_steps : int
    """Number of consecutive confident readings where the value went up by a plausible amount."""
    steps : int
    """Number of consecutive confident readings."""

class GrayCounterTracker:
    """Reads the GrayCounter in the images of one camera, in two phases.

    - learning phase: learn() is called for a series of images. The strip is located in each image,
      and the locations are combined into one: the largest group of locations that agree, averaged, with
      the orientation decided by majority. Then the images are read at that location, to check that
      the values go up steadily. finish_learning() ends the phase and returns a Verdict.
    - measuring phase: measure() reads each image at the learned location. The location doesn't
      change any more: if confidence drops (the strip or the camera moved), that shows in the
      readings, and the caller can start a new learning phase with reset().

    For a recording: pass 1 calls learn() for (part of) the images, pass 2 calls measure(). Live: call
    learn() until the verdict is good (a few seconds: include a clapboard), then measure().

    A location agrees with another if every LED is less than agree_fraction of the LED spacing away.
    The verdict is ok if at least min_agreeing locations agree, at least min_readable_fraction of the
    images can be read (a clapboard counts as read: it confirms the location) and at least
    min_plausible_fraction of the steps between consecutive readings go up by 0 to max_step. Steps
    across a clapboard aren't checked: the clapboard breaks the chain.

    locate_args and read_args are passed on to locate() and read().
    """
    verdict : Optional[Verdict]

    def __init__(
            self, 
            *, 
            agree_fraction : float = 0.5,
            min_agreeing : int = 3,
            min_readable_fraction : float = 0.8,
            min_plausible_fraction : float = 0.9,
            max_step : int = 16,
            locate_args : Optional[Dict] = None, 
            read_args : Optional[Dict] = None
        ):
        self.agree_fraction = agree_fraction
        self.min_agreeing = min_agreeing
        self.min_readable_fraction = min_readable_fraction
        self.min_plausible_fraction = min_plausible_fraction
        self.max_step = max_step
        self.locate_args = locate_args or {}
        self.read_args = read_args or {}
        self.reset()

    def reset(self) -> None:
        """Forget everything and start a new learning phase."""
        self._images : List[BGRImage] = []
        self._locations : List[StripLocation] = []
        self.verdict = None

    @property
    def learning(self) -> bool:
        return self.verdict is None

    def learn(self, image : BGRImage) -> None:
        """Use one image for the learning phase. The image is kept until finish_learning()."""
        assert self.learning, "learn() called after finish_learning(): call reset() first"
        self._images.append(image)
        location = locate(image, **self.locate_args)
        if location is not None:
            self._locations.append(location)

    def finish_learning(self) -> Verdict:
        """End the learning phase: combine the locations, check the readings, and return the verdict."""
        assert self.learning, "finish_learning() called twice: call reset() first"
        frames, located = len(self._images), len(self._locations)
        location, agreeing = self._consensus()
        readable = plausible = steps = 0
        if location is not None:
            previous : Optional[Reading] = None
            for image in self._images:
                reading = read(image, location, **self.read_args)
                if reading.is_clapboard and reading.confidence >= 0.5:
                    # A clapboard is read fine (it confirms the location) but has no value: it
                    # counts as readable, and breaks the chain of steps.
                    readable += 1
                    previous = None
                    continue
                if reading.confidence < 0.5 or not reading.candidates:
                    previous = None
                    continue
                readable += 1
                if previous is not None:
                    steps += 1
                    if _plausible_step(previous, reading, self.max_step):
                        plausible += 1
                previous = reading
        if location is None:
            ok, reason = False, f"strip not found consistently: located in {located} of {frames} images, at most {agreeing} agree"
        elif agreeing < self.min_agreeing:
            ok, reason = False, f"strip located in {located} of {frames} images, but only {agreeing} agree"
        elif readable < self.min_readable_fraction * frames:
            ok, reason = False, f"only {readable} of {frames} images could be read"
        elif steps == 0 or plausible < self.min_plausible_fraction * steps:
            ok, reason = False, f"values don't go up steadily: {plausible} of {steps} steps plausible"
        else:
            ok, reason = True, f"{agreeing} of {located} locations agree, {readable} of {frames} images readable, {plausible} of {steps} steps plausible"
        self.verdict = Verdict(ok=ok, reason=reason, location=location, frames=frames, located=located, 
                               agreeing=agreeing, readable=readable, plausible_steps=plausible, steps=steps)
        self._images = []
        self._locations = []
        return self.verdict

    def measure(self, image : BGRImage) -> Optional[Reading]:
        """Read one image at the learned location. None if the verdict of the learning phase wasn't ok."""
        assert self.verdict is not None, "measure() called before finish_learning()"
        if not self.verdict.ok or self.verdict.location is None:
            return None
        return read(image, self.verdict.location, **self.read_args)

    def _consensus(self) -> Tuple[Optional[StripLocation], int]:
        """The largest group of agreeing locations, averaged, and its size. Locations are compared in both
        orientations; the orientation of the result is that of the majority of the group."""
        best_group : List[Tuple[npt.NDArray[np.float64], bool]] = []
        for candidate in self._locations:
            tolerance = self.agree_fraction * candidate.spacing
            group = []
            for other in self._locations:
                forward = np.linalg.norm(other.positions - candidate.positions, axis=1).max()
                backward = np.linalg.norm(other.positions[::-1] - candidate.positions, axis=1).max()
                if forward < tolerance:
                    group.append((other.positions, False))
                elif backward < tolerance:
                    group.append((other.positions[::-1], True))
            if len(group) > len(best_group):
                best_group = group
        if not best_group:
            return None, 0
        positions = np.mean([p for p, _ in best_group], axis=0)
        reversed_votes = sum(1 for _, r in best_group if r)
        if reversed_votes > len(best_group) / 2:
            positions = positions[::-1].copy()
        return StripLocation(positions=positions), len(best_group)

def _plausible_step(previous : Reading, current : Reading, max_step : int) -> bool:
    """Is there a pair of candidates where the value went up by 0..max_step (modulo the 16-bit wrap)?"""
    for a in previous.candidates:
        for b in current.candidates:
            if 0 <= (b - a) % (1 << GRAYCOUNTER_BIT_COUNT) <= max_step:
                return True
    return False

"""Reading the value at a known strip location: read()."""
from typing import Optional, List, Tuple
import numpy as np
import numpy.typing as npt
import cv2
from .strip import GRAYCOUNTER_LED_COUNT, GRAYCOUNTER_BIT_COUNT, BGRImage, StripLocation, ReadingProblem, Reading, gray_to_binary
from .parameters import GrayCounterParameters

__all__ = ["read"]

def _sample_peaks(image : BGRImage, gray : npt.NDArray[np.float64], location : StripLocation, sample_radius : float) -> Tuple[npt.NDArray[np.float64], npt.NDArray[np.float64], float]:
    """Return, per LED, the peak brightness near the position and the mean BGR color around that peak,
    and the median brightness halfway between neighbouring LEDs (the strip itself)."""
    height, width = gray.shape
    radius = max(1, int(round(sample_radius * location.spacing)))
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

def _glow_colors(image : BGRImage, location : StripLocation, inner : float, outer : float) -> npt.NDArray[np.float64]:
    """Per LED, the mean BGR colour in the ring from inner to outer times the spacing around its position."""
    height, width = image.shape[:2]
    r_in, r_out = inner * location.spacing, outer * location.spacing
    reach = int(np.ceil(r_out))
    colors = np.zeros((GRAYCOUNTER_LED_COUNT, 3))
    for i, (x, y) in enumerate(location.positions):
        xi, yi = int(round(x)), int(round(y))
        x0, x1, y0, y1 = max(0, xi - reach), min(width, xi + reach + 1), max(0, yi - reach), min(height, yi + reach + 1)
        if x0 >= x1 or y0 >= y1:
            continue
        ys, xs = np.mgrid[y0:y1, x0:x1]
        distance = np.hypot(xs - x, ys - y)
        ring = (distance >= r_in) & (distance <= r_out)
        if ring.any():
            colors[i] = image[y0:y1, x0:x1][ring].mean(axis=0)
    return colors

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
        parameters : Optional[GrayCounterParameters] = None
    ) -> Reading:
    """Read the GrayCounter value at a known strip location.

    The names below are fields of GrayCounterParameters. The peak brightness (within sample_radius) of the
    16 data LEDs is split into an off and an on group (an off LED is still
    brighter than the strip around it, and an overexposed LED that was lit for only part of the exposure
    looks lit). Peaks closer to the threshold than uncertain_band times the distance between the group
    means are uncertain.

    If the groups are less than min_separation times the contrast of the end LEDs apart, all data LEDs
    look alike. That is only a real reading if they are all lit in colour: magenta (the clapboard) or
    green (Gray value 0xffff, rare). Otherwise the strip is off or covered (its LED windows still look
    like a row of equal spots), and confidence is 0. Colours count when the median data LED is more than
    color_margin magenta or green.

    A clapboard is recognised when at least clapboard_min_bright of the 16 data LEDs have a level (see
    Reading.levels) of at least clapboard_level, and those are magenta: at their centres by more than
    color_margin, or, when they are saturated (see saturation_level), leaning to magenta rather than green
    in the glow around them (see clapboard_color_margin).

    A partial clapboard is a frame that isn't a clapboard, but in which at least
    partial_clapboard_min_magenta of the lit data LEDs are magenta (judged the same way, per LED). It has
    no candidates.

    With more than max_uncertain uncertain bits no value range is computed (it would be too wide to be
    useful) and confidence is 0. Confidence is also 0 if the contrast of the end LEDs is below
    min_contrast: when the strip is off, its LED windows still look like a row of equal spots.

    Reading.levels are the peaks scaled so the strip between the LEDs is 0 and the mean of the end LEDs 1.
    """
    p = parameters or GrayCounterParameters()
    uncertain_band, min_separation, max_uncertain = p.uncertain_band, p.min_separation, p.max_uncertain
    min_contrast, color_margin, clapboard_level = p.min_contrast, p.color_margin, p.clapboard_level
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float64)
    peaks, colors, gap = _sample_peaks(image, gray, location, p.sample_radius)
    end_level = (peaks[0] + peaks[-1]) / 2
    contrast = end_level - gap
    levels = (peaks - gap) / contrast if contrast >= 1 else np.zeros(GRAYCOUNTER_LED_COUNT)
    data = peaks[1:-1]
    threshold, low_mean, high_mean = _otsu_split(data)
    separation = high_mean - low_mean
    data_colors = colors[1:-1]
    magenta = float(np.median((data_colors[:, 0] + data_colors[:, 2]) / 2 - data_colors[:, 1]))
    green = float(np.median(data_colors[:, 1] - np.maximum(data_colors[:, 0], data_colors[:, 2])))
    # Clapboard: (nearly) all data LEDs about as bright as the end LEDs, and magenta rather than green.
    # Judged on the levels, not on the on/off split: the clapboard LEDs aren't all equally bright, so
    # the split may still find two groups.
    bright = [i for i in range(GRAYCOUNTER_BIT_COUNT) if levels[i + 1] >= clapboard_level]
    is_clapboard = False
    if len(bright) >= p.clapboard_min_bright and contrast >= min_contrast:
        if np.median(data[bright]) >= p.saturation_level:
            glow = _glow_colors(image, location, p.clapboard_glow_inner, p.clapboard_glow_outer)[1:-1][bright]
            glow_magenta = (glow[:, 0] + glow[:, 2]) / 2 - glow[:, 1]
            glow_green = glow[:, 1] - np.maximum(glow[:, 0], glow[:, 2])
            is_clapboard = bool(np.median(glow_magenta - glow_green) > p.clapboard_color_margin)
        else:
            bright_colors = data_colors[bright]
            is_clapboard = bool(np.median((bright_colors[:, 0] + bright_colors[:, 2]) / 2 - bright_colors[:, 1]) > color_margin)
    bits : List[Optional[bool]] = []
    nothing_to_read = False
    if contrast < 1 or separation < min_separation * contrast:
        all_lit = is_clapboard or magenta > color_margin or green > color_margin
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
    # Partial clapboard: not a clapboard, but some of the lit data LEDs are magenta
    is_partial_clapboard = False
    if not is_clapboard and contrast >= min_contrast:
        lit = [i for i, b in enumerate(bits) if b and levels[i + 1] >= clapboard_level]
        if len(lit) >= p.partial_clapboard_min_magenta:
            glow = _glow_colors(image, location, p.clapboard_glow_inner, p.clapboard_glow_outer)[1:-1]
            glow_score = (glow[:, 0] + glow[:, 2]) / 2 - glow[:, 1] - (glow[:, 1] - np.maximum(glow[:, 0], glow[:, 2]))
            centre_magenta = (data_colors[:, 0] + data_colors[:, 2]) / 2 - data_colors[:, 1]
            magenta_leds = sum(
                1 for i in lit
                if (glow_score[i] > p.clapboard_color_margin if data[i] >= p.saturation_level else centre_magenta[i] > color_margin)
            )
            is_partial_clapboard = magenta_leds >= p.partial_clapboard_min_magenta
    if is_clapboard:
        bits = [True] * GRAYCOUNTER_BIT_COUNT
    # Confidence: are the ends the right colours, and how many bits are decided
    red_ok = colors[0][2] > colors[0][0]
    blue_ok = colors[-1][0] > colors[-1][2]
    uncertain = [i for i, b in enumerate(bits) if b is None]
    confidence = (1 - len(uncertain) / GRAYCOUNTER_BIT_COUNT) * (0.5 + 0.25 * red_ok + 0.25 * blue_ok)
    problem : Optional[ReadingProblem] = None
    height, width = gray.shape
    outside = any(not (0 <= x < width and 0 <= y < height) for x, y in location.positions)
    if outside:
        problem = ReadingProblem.STRIP_NOT_SEEN
    elif contrast < min_contrast:
        problem = ReadingProblem.TOO_DARK if end_level < p.dark_level else ReadingProblem.STRIP_NOT_SEEN
    elif nothing_to_read:
        problem = ReadingProblem.STRIP_OFF
    elif len(uncertain) > max_uncertain and not is_clapboard:
        problem = ReadingProblem.BITS_UNCLEAR
    if problem is not None:
        confidence = 0.0
    if is_clapboard or is_partial_clapboard or problem is not None:
        return Reading(value_min=0, value_max=0, candidates=[], uncertain_bits=len(uncertain), 
                       is_clapboard=is_clapboard, is_partial_clapboard=is_partial_clapboard, 
                       confidence=confidence, problem=problem, contrast=contrast, bits=bits, levels=levels)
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

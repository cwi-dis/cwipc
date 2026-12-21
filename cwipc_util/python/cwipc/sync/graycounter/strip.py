"""The GrayCounter strip and what one image shows of it: the data types the other modules share."""
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, List, Tuple
import numpy as np
import numpy.typing as npt

__all__ = ["GRAYCOUNTER_LED_COUNT", "GRAYCOUNTER_BIT_COUNT", "BGRImage", "StripLocation", "ReadingProblem", "Reading", "gray_to_binary"]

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

class ReadingProblem(Enum):
    """Why an image gave no value. A clapboard or partial clapboard has no value either, but that isn't a
    problem: Reading.is_clapboard and Reading.is_partial_clapboard say so."""
    TOO_DARK = "too dark"
    """The end LEDs are hardly brighter than the strip between them, and dark: more exposure or gain, or
    more light."""
    STRIP_NOT_SEEN = "strip not seen"
    """The end LEDs are hardly brighter than the strip between them, without being dark, or the location is
    (partly) outside the image: the strip isn't at the location (moved, out of view, covered by something
    bright)."""
    STRIP_OFF = "strip off or covered"
    """All data LEDs look alike and aren't lit in colour: the GrayCounter is off, or something covers the
    strip."""
    BITS_UNCLEAR = "bits unclear"
    """Too many data LEDs between on and off: motion blur, a count change during the exposure, or LEDs that
    glow into each other (try a smaller sample_radius)."""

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
    is_partial_clapboard : bool = False
    """True if part of the strip showed the clapboard and part a counter value: the clapboard started or
    ended during the exposure, or (rolling shutter) while the image was being read out. There are no
    candidates then: the bits are a mix of both."""
    problem : Optional[ReadingProblem] = None
    """Why there is no value (None if there is one, or for a (partial) clapboard)."""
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

"""Drawing what a GrayCounterTracker sees on an image: draw_tracker_result()."""
from typing import Sequence
import cv2
from .strip import GRAYCOUNTER_LED_COUNT, BGRImage
from .tracker import TrackerState, TrackerResult

__all__ = ["draw_tracker_result"]

_STATE_COLORS = {
    TrackerState.SEARCHING: (160, 160, 160),
    TrackerState.CHECKING: (0, 220, 255),
    TrackerState.FOUND: (0, 220, 0),
    TrackerState.LOST: (0, 0, 255),
}
"""BGR colour per tracker state for draw_tracker_result(): grey, yellow, green, red."""

def draw_tracker_result(image : BGRImage, result : TrackerResult, extra_lines : Sequence[str] = ()) -> BGRImage:
    """A copy of the image with what the tracker sees drawn on it: a circle per LED (thicker for the red and
    blue end, in their colours), in the colour of the tracker state, and a line of text at the top left
    with the state, the location confidence and the value (or why there is none), followed by
    extra_lines (for example timestamp offsets)."""
    out = image.copy()
    height, width = out.shape[:2]
    thickness = max(1, int(round(width / 800)))
    color = _STATE_COLORS[result.state]
    if result.location is not None:
        radius = max(2, int(round(0.4 * result.location.spacing)))
        for i, (x, y) in enumerate(result.location.positions):
            center = (int(round(x)), int(round(y)))
            if i == 0:
                cv2.circle(out, center, radius + thickness, (0, 0, 255), 2 * thickness)
            elif i == GRAYCOUNTER_LED_COUNT - 1:
                cv2.circle(out, center, radius + thickness, (255, 0, 0), 2 * thickness)
            else:
                cv2.circle(out, center, radius, color, thickness)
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
    scale = width / 1200
    for line_number, line in enumerate([text, *extra_lines]):
        origin = (int(10 * scale) + 5, int(40 * scale * (line_number + 1)) + 10)
        cv2.putText(out, line, origin, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 4 * thickness, cv2.LINE_AA)
        cv2.putText(out, line, origin, cv2.FONT_HERSHEY_SIMPLEX, scale, color, thickness, cv2.LINE_AA)
    return out

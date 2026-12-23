"""The compositor for cwipc view (OpenCV): compose_strip_view() draws a strip view on the camera image
(cwi-dis/cwipc#430). draw_tracker_result() does both steps."""
from typing import Sequence
import cv2
import numpy as np
from .strip import BGRImage
from .tracker import TrackerState, TrackerResult
from .view import StripView, make_strip_view

__all__ = ["draw_tracker_result", "compose_strip_view"]

_STATE_COLORS = {
    TrackerState.SEARCHING: (160, 160, 160),
    TrackerState.CHECKING: (0, 220, 255),
    TrackerState.FOUND: (0, 220, 0),
    TrackerState.LOST: (0, 0, 255),
}
"""BGR colour per tracker state: grey, yellow, green, red."""

def compose_strip_view(image : BGRImage, view : StripView) -> BGRImage:
    """A copy of the image with the strip view drawn on it: the box around the strip (in the colour of the
    tracker state; nothing on the LEDs themselves, so they stay visible), and at the top left the status
    lines, then the loupe with the ideal strip directly below it."""
    out = image.copy()
    height, width = out.shape[:2]
    thickness = max(1, int(round(width / 800)))
    color = _STATE_COLORS[view.result.state]
    if view.box is not None:
        cv2.polylines(out, [np.round(view.box).astype(np.int32)], isClosed=True, color=color, thickness=thickness, lineType=cv2.LINE_AA)
    scale = width / 1200
    x0 = int(10 * scale) + 5
    y = 10
    for line in view.status_lines:
        y += int(40 * scale)
        cv2.putText(out, line, (x0, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 4 * thickness, cv2.LINE_AA)
        cv2.putText(out, line, (x0, y), cv2.FONT_HERSHEY_SIMPLEX, scale, color, thickness, cv2.LINE_AA)
    if view.loupe is not None and view.ideal is not None:
        panel = np.vstack([view.loupe, view.ideal])
        # The panel scales with the image like the text: 432 px wide on a 1920 px wide image
        panel_width = max(1, int(round(panel.shape[1] * width / 1920)))
        panel_height = max(1, int(round(panel.shape[0] * panel_width / panel.shape[1])))
        panel = cv2.resize(panel, (panel_width, panel_height), interpolation=cv2.INTER_NEAREST)
        top = y + int(15 * scale)
        bottom, right = min(height, top + panel_height), min(width, x0 + panel_width)
        if bottom > top and right > x0:
            out[top:bottom, x0:right] = panel[:bottom - top, :right - x0]
            cv2.rectangle(out, (x0 - 1, top - 1), (right, bottom), color, thickness)
    return out

def draw_tracker_result(image : BGRImage, result : TrackerResult, extra_lines : Sequence[str] = ()) -> BGRImage:
    """A copy of the image with what the tracker sees drawn on it: compose_strip_view() of
    make_strip_view(). extra_lines (for example timestamp offsets) follow the status line."""
    return compose_strip_view(image, make_strip_view(image, result, extra_lines))

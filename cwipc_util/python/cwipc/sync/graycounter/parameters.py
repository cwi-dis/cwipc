"""GrayCounterParameters: all tunable values of the detector, with where they come from."""
from dataclasses import dataclass
from typing import Tuple

__all__ = ["GrayCounterParameters"]

@dataclass
class GrayCounterParameters:
    """All tunable values of the detector, in one place.

    Use the defaults, or override some for a camera type: dataclasses.replace(GrayCounterParameters(),
    color_margin=5). Pass the result to locate(), read() or GrayCounterTracker.

    Per value: what it does, where the default comes from, and the range that is known to work.
    "Tampere" is the recording Tampere/2025-04-16-0930_StaticMannequin_take3_CWI (RealSense, 30 fps; see
    sandbox/graycounter/README.md), which the detector was developed on in cwi-dis/cwipc#411. "Orbbec" is
    a Femto Bolt at 1080p, 15 fps, strip at about 2 m, with auto exposure (cwi-dis/cwipc#419; runs in the
    cwipc test recording 2026-12-19-home-graycounter-orbbec-crops, Jack's recordings disk). A range that wasn't measured says so:
    when a new camera type needs a different value, add what was found here.
    """

    # --- locate(): finding the strip by its geometry ---

    min_spacing : float = 4
    """Smallest LED spacing (pixels) accepted when looking for chains of spots. Below about 4-5 px the LEDs
    merge and can't be read anyway (Orbbec at 720p: 5.6 px, not readable). Raised from 2.5 (#411, not
    swept) in #419: on the full frames of the three recordings of 2026-12-21 it removed two of the three
    false strips (rows of spots 3.1 and 3.5 px apart along sharp edges) and lost no good locations.
    Real spacing in those recordings: 6.4 px (RealSense, 640x480) to 9.5 px (Orbbec, 1080p)."""
    max_spacing : float = 20
    """Largest LED spacing (pixels) accepted. Default from #411, not swept. Orbbec at 1080p and 2 m: 9-11 px."""
    min_chain : int = 4
    """Fewest spots in a chain before it is followed as a possible strip. Default from #411, not swept."""
    min_score : float = 0.4
    """Lowest profile score (-1..1: how much the brightness along the strip ripples with the LED spacing)
    for a strip to be accepted. Default from #411 (Tampere), not swept."""
    max_candidates : int = 1000
    """Number of longest chains that are followed. Was 25 (#411). In a full 1080p frame of a living room
    (cwi-dis/cwipc#419, 2026-12-21) there are hundreds of chains, many of 15-20 spots (books, a window,
    glints), and the strip's chain was never among the 25 longest. With 1000 (in practice: all), the strip
    was found in full frames of all three cameras, at 0.26-1.24 s per frame, and about 2% of the locations
    found were something else."""
    green_margin : float = 5
    """A spot counts as a lit data LED (a chain seed) if its green is this much above red and blue.
    Default from #411 (Tampere), not swept."""
    kernel_sizes : Tuple[int, ...] = (11, 15, 21)
    """Sizes (pixels) of the top-hat kernel that finds small bright spots; larger spots are ignored. Each is
    tried, the best strip over all of them wins. Must be larger than an LED spot. Tampere (#411): 11.
    Orbbec clapboard frames (cwi-dis/cwipc#419): which size finds the strip differs per frame (11 in one,
    15 in another, 11 and 21 in a third), so all three are tried."""
    any_spot_chains : bool = True
    """Also look for chains through any spot, not only through a green one. That finds the strip in a
    clapboard frame, where no LED is green. Orbbec (cwi-dis/cwipc#419): the unlit LEDs are invisible, so a
    clapboard frame is the only one in which all 18 LEDs can be seen, and this is the only way the strip
    is found at all. The risk is a false strip in a scene with other rows of lights; the profile score,
    the count of exactly 18 and the tracker's consensus guard against that."""
    blob_threshold : int = 25
    """Top-hat value (grey levels) a spot's maximum must reach. Default from #411 (Tampere), not swept.
    Unlit LEDs must pass it for chains through them: on the Orbbec they don't, so there the strip is only
    found in clapboard frames."""
    peak_window : int = 5
    """A spot is a top-hat maximum that is the brightest pixel in a square of this size (pixels) around it,
    so spots are at least about half of this apart. Must stay below the smallest LED spacing; seen so far
    (cwi-dis/cwipc#419, 2026-12-21, strip on a light lath): Kinect 1080p 8 px, RealSense 640x480 6 px. Spots
    used to be connected regions above blob_threshold, but with a light lath under the strip the strip
    between the LEDs passes the threshold too, and all LEDs merged into one region (Kinect: top-hat 120-140
    at the LEDs, 25-40 between them). Not swept."""
    point_radius : int = 6
    """A spot must look like a point light: in every direction the top-hat value must drop to at most
    point_ratio of the spot's value within this many pixels. That removes ridges (wood grain, edges), which
    with local maxima gave hundreds of spots per crop on a wooden floor (Orbbec, cwi-dis/cwipc#419: 323 spots,
    604 chains, 0.55 s per 200x330 crop). Must be at least half the LED spacing (the dip between two LEDs),
    and larger than the radius of a saturated LED."""
    point_ratio : float = 0.6
    """See point_radius."""
    chain_tolerance : float = 0.3
    """When extending a chain, the next spot must be within this fraction of a step (at least 1 px) of where
    it is predicted. Default from #411, not swept."""
    trace_min_contrast : float = 15
    """Following the strip: LEDs must be at least this many grey levels brighter than the surroundings, and
    the trace stops where it gets darker than surroundings + max(this, trace_threshold_fraction of the LED
    contrast). Default from #411 (Tampere), not swept."""
    trace_threshold_fraction : float = 0.12
    """See trace_min_contrast. Default from #411 (Tampere), not swept."""
    max_bend : float = 0.35
    """A strip found by following the LEDs is rejected if an LED is further than this fraction of the spacing
    from the best fitting straight line. The strip is mounted on a straight lath (cwi-dis/cwipc#419,
    2026-12-21); a pinhole camera keeps it straight in the image. On crops of the recordings of 2026-12-21
    (every 3rd frame): median 0.12-0.14, 95% at most 0.29 (RealSense, 6.5 px spacing), Kinect and Orbbec at
    most 0.19. Rejected: a RealSense location whose last two LEDs drifted half an LED off the strip (0.55).
    Lenses with strong distortion or a strip near the image edge may need more."""
    trace_radius : float = 0.35
    """Following the strip: each next LED is searched within this fraction of the spacing of where it is
    predicted. Default from #411, not swept."""
    end_led_fraction : float = 0.5
    """The end LEDs are always lit, so a trace can't end on an unlit LED: positions at either end of a trace
    whose brightness is below this fraction of that of the lit LEDs are trimmed off (they are glow beyond
    the ends, e.g. the lath lit by the LEDs). Brightness is the brightest colour channel, not grey: grey
    weights blue at 11%, which made a saturated blue end look weak. cwi-dis/cwipc#426 (2026-12-23): ends
    at 0.87-1.0 of the lit LEDs (Kinect, RealSense, Tampere fixtures), glow beyond the ends at most 0.32
    (Kinect, dark room)."""
    max_step_deviation : float = 0.4
    """A traced strip is rejected if a step between neighbouring positions differs more than this fraction
    from the median step: the LEDs are evenly spaced, and perspective changes the spacing only slowly
    along the strip. cwi-dis/cwipc#426 (2026-12-23): a Kinect trace with two positions on one LED and a
    jump over an invisible unlit LED still counted 18 (steps 3.6-10.7 px, LEDs 6.6 px apart) and read
    every value one LED off."""
    trace_overrun : int = 6
    """A trace may run this many positions past 18 before it is given up as too long; end_led_fraction then
    trims it back."""

    # --- read(): reading the value at a known location ---

    sample_radius : float = 0.2
    """Each LED's peak brightness is taken within this fraction of the spacing around its position.
    Default from #411 (Tampere). Orbbec: 0.2 works when the LEDs don't glow into each other (daylight, 10-11
    px spacing); at 9 px spacing under room light the glow of neighbours gets in, and 0.1 is better: 137 of
    138 readings on the line against 133 of 135 at 0.2 (location from one clapboard frame), 135 of 138
    against 115 of 143 (location from another)."""
    uncertain_band : float = 0.2
    """A data LED whose peak is closer to the on/off threshold than this fraction of the distance between the
    on and off groups is uncertain. Default from #411, not swept."""
    min_separation : float = 0.3
    """If the on and off groups are closer than this fraction of the end-LED contrast, all data LEDs look
    alike (all on, or the strip is off). Default from #411, not swept."""
    max_uncertain : int = 4
    """With more uncertain bits than this no value is given (the candidates would be too many). Default from
    #411, not swept."""
    dark_level : float = 64
    """If the end LEDs are less than min_contrast brighter than the strip between the LEDs, and their peak
    is below this (grey level), the problem is "too dark" rather than "strip not seen". Orbbec
    (cwi-dis/cwipc#419), manual exposure: 13 at exposure 10 (only 32 of 80 frames read), 136 at exposure
    30 (77 of 80). The default is in between, not swept. Note that the end LEDs are judged on luminance,
    to which a blue LED contributes little: at exposure 10 the lit green data LEDs still peaked at 168."""
    min_contrast : float = 10
    """End LEDs less than this many grey levels brighter than the strip between the LEDs: the strip is off,
    covered or not there. Default from #411, not swept. Seen: about 120 on the Orbbec in daylight."""
    color_margin : float = 8
    """A colour counts (magenta or green) if the median data LED is this much more of it, in grey levels.
    Default from #411 (Tampere). Orbbec, clapboard at the LED centres: 14-15 with the GrayCounter at normal
    brightness (daylight and room light); 1.8-7.2 with its LEDs dimmed, because the centres saturate to
    white, so the clapboard is missed."""
    clapboard_level : float = 0.7
    """A data LED counts as bright for the clapboard test at this level (0 = the strip between the LEDs,
    1 = the end LEDs). Default from #411, not swept. Orbbec: all 16 data LEDs pass in every clapboard frame
    seen."""
    saturation_level : float = 240
    """Clapboard colour: if the median peak (grey level) of the bright data LEDs is at least this, the LEDs
    are saturated and their centres look white, so the colour is judged in the glow around them (see
    clapboard_glow_inner); otherwise at the centres, with color_margin. Orbbec (cwi-dis/cwipc#419): the
    clapboard LEDs peak at about 250 in every run (daylight and room light, also with the GrayCounter's
    LEDs dimmed). Tampere: clapboards at 190-238 with clearly magenta centres (28-32), and with the strip
    off the LED windows peak at about 160 with a pinkish glow (glow ring +11.8, centre 3.2), which the glow
    ring alone would take for a clapboard."""
    clapboard_glow_inner : float = 0.25
    """For saturated LEDs the clapboard colour is judged in the glow ring around each LED: from this
    fraction of the spacing from its centre ... Ring 0.25-0.45 is the only one tried."""
    clapboard_glow_outer : float = 0.45
    """... to this fraction. Must stay below 0.5, or the ring reaches the next LED."""
    clapboard_color_margin : float = 0
    """Clapboard with saturated LEDs: the median over the bright data LEDs of (magenta excess - green excess)
    in the glow ring must be above this. Magenta excess is (B+R)/2 - G, green excess G - max(B, R). The sign matters, not
    the size: under saturation both shrink. Orbbec, three runs (daylight with normal and with dimmed
    LEDs, room light): clapboard frames +7.4 and up, ordinary frames with 12 or more bright LEDs -13 and
    down. Tampere: not measured."""
    partial_clapboard_min_magenta : int = 4
    """A frame that isn't a clapboard is a partial clapboard if at least this many of its lit data LEDs
    are magenta (judged per LED as for the clapboard: in the glow ring if the LED is saturated, else at
    the centre). Orbbec (cwi-dis/cwipc#419): ordinary frames have 0, sometimes 1 (12 of 737 frames); the
    one partial clapboard seen has 6 (reading it as a value gave a value 7000 steps off). Tampere:
    ordinary frames up to 2 (the glow ring of a saturated lit LED picks up the pinkish windows of
    switched-off neighbours, at 8.6 px spacing). Too low loses a value now and then; too high lets a
    wrong value through."""
    clapboard_min_bright : int = 12
    """Fewest bright data LEDs (of 16) for a clapboard. Default from #411. Orbbec: clapboard frames have 16;
    ordinary frames up to 13."""
    # --- GrayCounterTracker ---

    min_confidence : float = 0.5
    """GrayCounterTracker: readings below this confidence say nothing about the location and aren't used
    for steps. Default from #411, not swept."""
    max_counter_rate : float = 240
    """With image times (see GrayCounterTracker.update()): a step between two readings is plausible if the
    value went up by 0 to max_counter_rate times the time between them, plus step_margin. Only an upper
    bound, so the tracker doesn't need to know how the GrayCounter is configured: its firmware steps at
    twice its configured frame rate, 60 steps/s at 30 fps (cwi-dis/cwipc_hardware#1); 240 covers it
    configured up to 120 fps. At 15 fps, 240 x 1/15 s is 16 steps, the old max_step. Not swept."""
    step_margin : float = 5
    """See max_counter_rate. Covers how far the value read deviates from a steady count, measured on the
    recordings of 2026-12-21 (cwi-dis/cwipc#419; step minus 60 x the time between consecutive frames):
    Orbbec within +-1.1, Kinect +-3, RealSense +-4 (in about half the frame pairs; cause not known)."""
    max_step : int = 16
    """Without image times: the largest plausible step between consecutive readings. Assumes no frames
    were skipped. 4 steps per frame at 15 fps with the GrayCounter at 60 steps/s (cwi-dis/cwipc_hardware#1)."""
    confidence_rise : float = 0.1
    """Per image, the location confidence moves this fraction of the way up towards the level of the
    evidence (see Evidence). With start_confidence 0.55 and found_level 0.7: four plausible steps confirm a
    new location. Starting value (cwi-dis/cwipc#419, 2026-12-21), not swept. Per image, so at 30 fps
    everything goes twice as fast as at 15 fps."""
    confidence_fall : float = 0.2
    """As confidence_rise, downwards: faster, so a moved strip is noticed quickly. From 1 with no strip at
    the location: lost (below lost_level 0.4) after 5 images, 0.3 s at 15 fps; with weak evidence against
    after 9 images. Starting value (cwi-dis/cwipc#419, 2026-12-21), not swept."""
    start_confidence : float = 0.55
    """Location confidence of a location that a search has just given: between lost_level and found_level."""
    found_level : float = 0.7
    """A location is found (confirmed) when its location confidence reaches this, and the orientation is
    decided. Above lost_level, so the state doesn't flip back and forth. Starting value, not swept."""
    lost_level : float = 0.4
    """A found location is lost when its location confidence falls below this; a location being checked is
    dropped. Starting value, not swept."""
    orientation_lead : int = 3
    """The orientation of a new location is decided when one orientation has this many more plausible steps
    than the other. Starting value, not swept."""
    max_missing_peaks : float = 0.3
    """The check: a lit LED has no peak if, in the square of trace_radius times the spacing around its
    position, the brightest pixel is on the border of the square (and brighter than the centre): the
    brightness goes on rising away from the position. More than this fraction of the lit LEDs without a
    peak is weak evidence against the location. Recordings of 2026-12-21 (cwi-dis/cwipc#419), per frame,
    with about 10 lit LEDs: at the right location 0-3 without a peak (Kinect 0-1), in 3 of 450 RealSense
    frames 8-9; with the location shifted by 0.3 of the spacing, mostly 5-14. Earlier test, the offset of the
    brightest point from the position, didn't separate: on the RealSense (2 px square radius) it measures
    the square's edge."""
    max_checking_frames : int = 30
    """A location still being checked (not found) after this many images is dropped, and the search starts
    again. A real strip is confirmed after about 4 images (four plausible steps); evidence for and against
    can otherwise balance out between found_level and lost_level, and a wrong location is checked forever
    (Orbbec live, cwi-dis/cwipc#419, 2026-12-21: 212 images, location confidence about 0.5). 2 s at
    15 fps. Starting value, not swept."""
    nearby_searches : int = 2
    """When a found location is lost: the number of searches on a crop around it before searching the whole
    image. Starting value, not swept."""
    nearby_margin : float = 1.0
    """The crop for a nearby search: the strip's bounding box plus this many strip lengths on each side.
    Nearby search of a crop of about this size: 0.04 s (Orbbec, 1080p), against 0.2-1.2 s for a full frame."""

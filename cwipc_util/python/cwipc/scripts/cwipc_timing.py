"""
Get detailed timestamp information from a point cloud stream.

With --graycounter, also read a GrayCounter LED strip in the RGB image of each camera. Each frame gives
one line per camera on stderr: the tracker state (searching, checking, found or lost), the location
confidence, and the value read or why there was none. The values are also added to the CSV output, but
only once the strip location is confirmed (state found). Locating the strip is slow (up to a second per
full frame): live it runs in the background, and with --nodrop every frame waits for it, so a recording
gives the same result every time.

With --graycounter-device the GrayCounter is also asked (over the network, once a second) when it showed
what, and each camera's timestamp offset (colour timestamp minus capture moment) is bounded in two ways
side by side (cwi-dis/cwipc#413): from every frame with a value, and from the start and end of each
clapboard. Per frame the lowest and highest offset it allows; a summary per camera at the end, with the
offset all frames allow. The cameras' colour timestamps must be host time (not so for the Kinect, cwi-dis/cwipc#423).
"""
import sys
import argparse
import threading
import traceback
import queue
import csv
from typing import Optional, Dict, Any, List, Iterable, Tuple

from .. import cwipc_pointcloud_wrapper, cwipc_write, cwipc_write_debugdump, CwipcError, CWIPC_FLAGS_BINARY
from .. import codec
from ..util import cwipc_metadata
from ._scriptsupport import *
from ..net.abstract import *
from ..sync import GrayCounterTracker, Reading, TrackerState, GrayCounterDevice, TimestampOffsetMeter, OffsetBounds, OFFSET_KINDS


class GrayCounterMonitor:
    """Runs a GrayCounterTracker for the RGB images of one camera, and describes the result per frame."""
    serial : str
    tracker : GrayCounterTracker

    def __init__(self, serial : str, background_search : bool, device : Optional[GrayCounterDevice] = None):
        self.serial = serial
        self.tracker = GrayCounterTracker(background_search=background_search)
        self.offset = TimestampOffsetMeter(device) if device is not None else None

    def process(self, timestamp : int, image : Any) -> Dict[str, Any]:
        """Handle one image. timestamp: the camera's colour timestamp (or the point cloud's), milliseconds.
        Prints a line on stderr, returns the CSV fields for this camera."""
        # Timestamps are milliseconds, except for Kinect playback (microseconds, cwi-dis/cwipc#397), where
        # the times come out 1000 times too large and every step looks plausible. Per-frame times in
        # seconds: cwi-dis/cwipc#423.
        frame_time = timestamp / 1000
        result = self.tracker.update(image, frame_time)
        offsets : Dict[str, OffsetBounds] = {}
        if self.offset is not None:
            offsets = self.offset.update(frame_time, result)
        value : Optional[int] = None
        confidence : Optional[float] = None
        if result.reading is None:
            status = "no location yet"
        else:
            status, value = self._describe(result.reading)
            confidence = result.reading.confidence
        offset_text = "".join(f", {kind} offset {bounds}" for kind, bounds in offsets.items())
        if self.offset is not None and self.offset.suspect and self.offset.last_implausible is not None:
            offset_text += f", location suspect: the value doesn't match the device (offset {self.offset.last_implausible:.1f} s)"
        print(f"graycounter {self.serial} {timestamp}: {result.state.value} ({result.location_confidence:.2f}): {status}{offset_text}", file=sys.stderr)
        if result.state != TrackerState.FOUND:
            value = None
        prefix = f"graycounter.{self.serial}"
        fields : Dict[str, Any] = {
            f"{prefix}.value": value,
            f"{prefix}.confidence": confidence,
            f"{prefix}.status": status,
            f"{prefix}.state": result.state.value,
            f"{prefix}.location_confidence": round(result.location_confidence, 3),
        }
        if self.offset is not None:
            for kind in OFFSET_KINDS:
                bounds = offsets.get(kind)
                fields[f"{prefix}.offset_{kind}_lower_ms"] = None if bounds is None else round(1000 * bounds.lower, 2)
                fields[f"{prefix}.offset_{kind}_upper_ms"] = None if bounds is None else round(1000 * bounds.upper, 2)
        return fields

    def print_statistics(self) -> None:
        if self.offset is None:
            return
        for kind, stats in self.offset.statistics().items():
            print(f"graycounter {self.serial}: {kind} offset: {stats if stats is not None else 'no measurements'}", file=sys.stderr)
        if self.offset.implausible:
            print(f"graycounter {self.serial}: {self.offset.implausible} frame offsets left out as implausible (the value didn't match the device)", file=sys.stderr)

    def close(self) -> None:
        self.tracker.close()

    def _describe(self, reading : Reading) -> Tuple[str, Optional[int]]:
        """A short text for the reading, and the value if there is exactly one."""
        if reading.problem is not None:
            return f"no value: {reading.problem.value}", None
        if reading.is_clapboard:
            return "clapboard", None
        if reading.is_partial_clapboard:
            return "partial clapboard", None
        if len(reading.candidates) == 1:
            return f"{reading.candidates[0]} (confidence {reading.confidence:.2f})", reading.candidates[0]
        if len(reading.candidates) <= 4:
            return f"one of {reading.candidates} (confidence {reading.confidence:.2f})", None
        return f"between {reading.value_min} and {reading.value_max} (confidence {reading.confidence:.2f})", None


class DropWriter(cwipc_sink_abstract):
    results : List[Dict[str, Any]]
    output_queue : queue.Queue[Optional[cwipc_pointcloud_wrapper]]
    csvwriter : Optional[csv.DictWriter]
    csvkeys : List[str]
    details : bool
    savergb : int
    savergb_counter : int
    output_filename : Optional[str]

    def __init__(self, args : argparse.Namespace, queuesize=5):
        self.producer = None
        self.output_queue = queue.Queue(maxsize=queuesize)
        self.count = 0
        self.details = args.details
        self.savergb = args.savergb
        self.savergb_counter = self.savergb
        self.output_filename = args.output
        self.results = []
        self.csvwriter = None
        self.csvkeys = []
        self.previous_timestamp = None
        self.graycounter = args.graycounter
        # With --nodrop every frame is searched in turn (the same result every run); live, searching
        # mustn't hold up the stream
        self.graycounter_background = not args.nodrop
        self.graycounter_device : Optional[GrayCounterDevice] = None
        if args.graycounter_device:
            self.graycounter_device = GrayCounterDevice(args.graycounter_device)
            self.graycounter_device.start_polling()
        self.graycounter_monitors : Dict[str, GrayCounterMonitor] = {}
        
        
    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass
        
    def set_producer(self, producer : cwipc_producer_abstract):
        self.producer = producer    
        
    def run(self):
        while (self.producer and self.producer.is_alive()) or not self.output_queue.empty():
            try:
                pc = self.output_queue.get(timeout=0.5)
                assert pc
                self.count = self.count + 1
                pc_timestamp = pc.timestamp()
                r : Dict[str, Any] = dict(
                    num=self.count,
                    timestamp=pc_timestamp,
                    pointcount=pc.count(),
                )
                if self.previous_timestamp != None:
                    r["frame_duration"] = pc_timestamp - self.previous_timestamp
                self.previous_timestamp = pc_timestamp
                metadata = pc.access_metadata()
                assert metadata
                r["aux"] = metadata.count()
                if metadata != None and metadata.count() > 0:
                    for i in range(metadata.count()):
                        auxname = metadata.name(i)
                        if not "timestamps" in auxname:
                            continue
                        descr_dict = metadata._parse_aux_description(metadata.description(i))
                        for k, v in descr_dict.items():
                            r[f"{auxname}.{k}"] = v
                        delta_time_depth = pc_timestamp - descr_dict["depth_timestamp"]
                        delta_time_color = pc_timestamp - descr_dict["color_timestamp"]
                        r[f"{auxname}.color_age"] = delta_time_color
                        r[f"{auxname}.depth_age"] = delta_time_depth
                    if self.graycounter:
                        r.update(self.read_graycounter(pc_timestamp, metadata, r))

                    self.writerecord(r)
                    if self.savergb:
                        self.savergb_counter -= 1
                        if self.savergb_counter <= 0:
                            self.save_rgb(pc, metadata)
                            self.savergb_counter = self.savergb
                pc = None
                
            except queue.Empty:
                pass
        for monitor in self.graycounter_monitors.values():
            monitor.close()
            monitor.print_statistics()
        if self.graycounter_device is not None:
            self.graycounter_device.stop_polling()
            print(f"graycounter device {self.graycounter_device.host}: {len(self.graycounter_device.readings)} recent readings, {self.graycounter_device.errors} failed", file=sys.stderr)
        return True              
        
    def save_rgb(self, pc : cwipc_pointcloud_wrapper, metadata : cwipc_metadata) -> None:
        import cv2
        timestamp = pc.timestamp()
        image_dict = metadata.get_all_images("rgb.")
        for serial, image in image_dict.items():
            name = "rgb." + serial
            filename = f"{timestamp}.{serial}.png"
            # Jack is confused. I thought opencv always used BGR images, so those are returned from get_all_images()
            # But now it appears that imshow() wants BGR images but imwrite() wants RGB images?
            # Go figure...
            if False:
                swapped_image = image[:,:,[2,1,0]]
            else:
                swapped_image = image
            ok = cv2.imwrite(filename, swapped_image)
            if ok:
                print(f"wrote {filename}", file=sys.stderr)
            else:
                print(f"Error: failed to write {filename}", file=sys.stderr)
    
    def read_graycounter(self, timestamp : int, metadata : cwipc_metadata, record : Dict[str, Any]) -> Dict[str, Any]:
        """Read the GrayCounter in the RGB image of every camera: CSV fields, and a line per camera on stderr.
        Each camera's colour timestamp (from record) is used as its frame time, else the point cloud's."""
        fields : Dict[str, Any] = {}
        for serial, image in sorted(metadata.get_all_images("rgb.").items()):
            if serial not in self.graycounter_monitors:
                self.graycounter_monitors[serial] = GrayCounterMonitor(serial, self.graycounter_background, self.graycounter_device)
            color_timestamp = record.get(f"timestamps.{serial}.color_timestamp", timestamp)
            fields.update(self.graycounter_monitors[serial].process(int(color_timestamp), image))
        return fields

    def feed(self, pc : cwipc_pointcloud_wrapper) -> None:
        self.output_queue.put(pc)
        
    def writerecord(self, record : Dict[str, Any]) -> None:
        if self.csvwriter == None:
            self.init_csv(record)
        assert self.csvwriter
        self.csvwriter.writerow(self.filter_record(record))
        sys.stdout.flush()

    def init_csv(self, record : Dict[str, Any]) -> None:
        fieldnames = record.keys()
        self.csvkeys = self.filter_keys(fieldnames)
        fp = sys.stdout
        if self.output_filename:
            fp = open(self.output_filename, "w")
        self.csvwriter = csv.DictWriter(fp, self.csvkeys)
        self.csvwriter.writeheader()

    def filter_record(self, record: Dict[str, Any]) -> Dict[str, Any]:
        rv = {}
        for k, v in record.items():
            if k in self.csvkeys:
                rv[k] = v
        return rv
    
    def filter_keys(self, keys : Iterable[str]) -> List[str]:
        if self.details:
            return list(keys)
        rv = []
        for k in keys:
            if k in {"num", "timestamp", "pointcount", "frame_duration"}:
                rv.append(k)
            elif "age" in k:
                rv.append(k)
            elif k.startswith("graycounter."):
                rv.append(k)
        return rv
    
    def statistics(self) -> None:
        pass        
         
def main():
    SetupStackDumper()
    assert __doc__ is not None
    parser = ArgumentParser(description=__doc__.strip())
    parser.add_argument("--details", action="store_true", help="Output detailed timing records")
    parser.add_argument("--savergb", metavar="N", type=int, default=0, help="Save RGB images for every N-th frame")
    parser.add_argument("--output", "-o", metavar="FILE", type=str, help="Store CSV output in FILE")
    parser.add_argument("--graycounter", action="store_true", help="Read a GrayCounter LED strip in the RGB image of each camera: one line per camera per frame on stderr, and columns in the CSV output. With --nodrop the search for the strip holds up every frame (results are the same every run), otherwise it runs in the background")

    parser.add_argument("--graycounter-device", metavar="ADDRESS", help="With --graycounter (implied): the GrayCounter's address (IPv4 or name). It is asked once a second when it showed what, and each camera's timestamp offset (colour timestamp minus capture moment) is bounded, from every frame and from the clapboards")
    args = parser.parse_args()
    if args.graycounter_device:
        args.graycounter = True
    
    beginOfRun(args)
    #
    # Create source
    #
    if args.graycounter_device:
        # Before the cameras are opened: a GrayCounter that isn't there is a plain error, not a traceback
        from ..sync import GrayCounterDevice, GrayCounterDeviceError
        try:
            GrayCounterDevice(args.graycounter_device).check()
        except GrayCounterDeviceError as e:
            print(f"cwipc timing: {e}", file=sys.stderr)
            sys.exit(1)
    sourceFactory = activesource_factory_from_args(args)
    source = sourceFactory()
    source.request_metadata("timestamps")
    if args.savergb or args.graycounter:
        source.request_metadata("rgb")

    kwargs = {}
    writer = DropWriter(args=args)
    sourceServer = SourceServer(source, writer, args)
    pipeline = SourcePipeline("cwipc timing", sourceServer, verbose=(args.verbose > 1))
    sourceThread = pipeline.source_thread
    writer.set_producer(sourceThread)

    #
    # Run everything, until whatever happens first (#333). The writer runs on the main thread.
    #
    ok = False
    try:
        ok = pipeline.run(main=writer.run, main_stop=writer.stop, main_name="writer") == 0
    except KeyboardInterrupt:
        print("Interrupted.")
        sourceServer.stop()
    except:
        traceback.print_exc()
    
    #
    # It is safe to call join (or stop) multiple times, so we ensure to cleanup
    #
    sourceServer.stop()
    sourceThread.join()
    sourceServer.statistics()
    del sourceServer
    endOfRun(args)
    if not ok:
        sys.exit(1)

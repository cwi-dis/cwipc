import os
import sys
from typing import Dict, Any, Optional
import time
import subprocess
import shutil
import argparse
import queue
from .. import cwipc_window, cwipc_tilefilter, cwipc_write, cwipc_pointcloud_wrapper
from ..util import cwipc_sink_wrapper, cwipc_activesource_wrapper
from ..net.abstract import *
from ..filters.abstract import cwipc_abstract_filter
from ..filters.colorize import ColorizeFilter
import numpy as np

class Visualizer(cwipc_sink_abstract):
    """Asynchronous point cloud viewer. The API is very similar to cwipc_window, but this class runs the UI
    in a separate thread so interaction (and feeding of the point clouds) does not cause the whole program to grind
    to a halt.
    """
    HELP="""
space         Pause/resume
.             Single step (for recordings)
<             Rewind (for recordings)
mouse_left    Rotate viewpoint
mouse_scroll  Zoom in/out
mouse_right   Up/down viewpoint
+/-           Increase/decrease point size
0-9           Select single tile to view ( 0=All )
n             Select next tile to view
a             Show all tiles
m             Toggle tile selection mask mode
i             Toggle tile selection index mode
f             Colorize points to show contributing cameras
r             Toggle skeleton rendering (only if executed with --skeleton)
w             Write PLY file (with --rgb also the RGB image of every camera, as PNG)
t             Timelapse: like w but after a 5 second delay
p             Timelapse pause: pause after 5 seconds
z             Next tile quality selection (if available)
g             GrayCounter search: switch between candidates and spots (only with --graycounter)
c             Reload cameraconfig
e             Edit cameraconfig
?,h           Help
q,ESC         Quit
    """

    COMMANDS = "?h\x1bq .<+-cefwtpamirsnzg0123456789"
    """The keys handled by interact_visualiser(), in the point cloud window and in the RGB window."""

    def __init__(self, verbose=False, nodrop=False, args : Optional[argparse.Namespace]=None, title="cwipc view", **kwargs):
        self.title : str = title
        self.visualiser : Optional[cwipc_sink_wrapper] = None
        self.producer : Optional[cwipc_producer_abstract] = None
        self.source : Optional[cwipc_source_abstract] = None
        if args:
            self.args = args
        else:
            self.args = argparse.Namespace(
                cameraconfig=None,
                rgb=False,
                rgb_cw=False,
                rgb_ccw=False,
                rgb_full=False,
                graycounter=False,
                graycounter_device=None,
                timestamps=False,
                endpaused=False,
                nodrop=False,
                verbose=False,
            )
        if getattr(self.args, "graycounter_device", None):
            self.args.graycounter = True
        if getattr(self.args, "graycounter", False):
            self.args.rgb = True
        if self.args.rgb_cw or self.args.rgb_ccw or self.args.rgb_full:
            self.args.rgb = True
        # With graycounter: a GrayCounterTracker per camera serial, and the RGB images drawn with what it sees
        self.graycounter_trackers : Dict[str, Any] = {}
        self.graycounter_views : Dict[str, Any] = {}     # per camera serial: the image and its StripView
        self.graycounter_spots = False
        self.rgb_window_cmd = '\0'      # a key pressed in the RGB window, handled by the next interact_visualiser()
        self.graycounter_timestamp : Optional[int] = None
        # With graycounter_device: the GrayCounter asked once a second, and a TimestampOffsetMeter per camera serial
        self.graycounter_device : Optional[Any] = None
        self.graycounter_offsets : Dict[str, Any] = {}
        if getattr(self.args, "graycounter_device", None):
            from ..sync import GrayCounterDevice
            self.graycounter_device = GrayCounterDevice(self.args.graycounter_device)
            self.graycounter_device.start_polling()
        self.forcedrop : bool = False
        self.paused : bool = False
        self.single_step : bool = False
        self.recompute_display_pc : bool = False
        self.display_filter : Optional[cwipc_abstract_filter] = None
        # If we want paused we actually set single_step (so we get the first point cloud)
        if 'paused' in self.args and self.args.paused:
            self.paused = True
            self.single_step = True
        self.endpaused = 'endpaused' in self.args and self.args.endpaused

        for k in kwargs:
            # Should only be the ones that can also be in args, but hey...
            setattr(self.args, k, kwargs[k])
        queue_size = 1 if self.args.timestamps else 2
        self.input_queue : queue.Queue[Optional[cwipc_pointcloud_wrapper]] = queue.Queue(maxsize=queue_size)
        self.current_pc : Optional[cwipc_pointcloud_wrapper] = None
        self.display_pc : Optional[cwipc_pointcloud_wrapper] = None
        self.tilefilter : Optional[int] = None
        self.filter_mode : str = 'mask'
        self.alive : bool = True
        self.stop_requested = False
        self.point_size_min : float = 0.0005
        self.point_size_power : int = 0
        self.display_fps : int = 30
        # Timelapse settings, while timelapse command active. Zero means not active.
        self.timelapse_write_at : float = 0
        self.timelapse_beep_at : float = 0
        self.timelapse_pause_at : float = 0
        # Let's go!
        self.start_window()
        
    def statistics(self) -> None:
        pass

    def start(self) -> None:
        pass

    def stop(self) -> None:
        self.stop_requested = True
    
    def set_producer(self, producer : cwipc_producer_abstract) -> None:
        self.producer = producer
        
    def set_source(self, source : cwipc_source_abstract) -> None:
        self.source = source
        
    def is_alive(self) -> bool:
        return self.alive  
        
    def _source_is_alive(self) -> bool:
        if self.producer:
            rv = self.producer.is_alive()
        elif self.source:
            rv = not self.source.eof()
        return rv

    def _continue_running(self) -> bool:
        if self.stop_requested:
            return False
        if self._source_is_alive():
            return True
        if self.endpaused:
            self.paused = True
            return True
        return False
    
    def _get_next_pc(self, drop=False) -> bool:
        get_timeout = (1.0 / self.display_fps)
        try:
            pc = self.input_queue.get(timeout=get_timeout)
        except queue.Empty:
            return False
        if drop:
            pc = None
            return False
        if pc:
            self.current_pc = pc
            if self.args.timestamps:
                self._show_timestamps(pc, "timestamps")
            return True
        return False

    def _get_new_display_pc(self) -> None:
        assert self.current_pc
        assert self.current_pc._cwipc
        pc_to_show = self.current_pc
        if self.display_filter:
            pc_to_show = self.display_filter.filter(pc_to_show)
        if self.tilefilter:
            pc_to_show = cwipc_tilefilter(pc_to_show, self.tilefilter)
        self.display_pc = pc_to_show
        cellsize = max(self.display_pc.cellsize(), self.point_size_min)
        self.display_pc._set_cellsize(cellsize*pow(2,self.point_size_power))
            
    def run(self) -> None:
        while self._continue_running():
            got_new_pc = False
            if self.current_pc is None:
                # If we have no point cloud we get one.
                got_new_pc = self._get_next_pc()
            elif self.paused:
                if self.forcedrop or not self.args.nodrop:
                    got_new_pc = self._get_next_pc(drop=True)
            else:
                got_new_pc = self._get_next_pc()
            if self.current_pc is None:
                assert not got_new_pc
                continue
            if self.single_step and self.current_pc != None:
                self._show_timestamps(self.current_pc, 'single_step')
                self.paused = True
                self.single_step = False
            if got_new_pc or self.recompute_display_pc:
                self._get_new_display_pc()
            self._draw_pc()
        self.alive = False
        # Empty queue. First clear nodrop so the producer won't block.
        self.forcedrop = True
        try:
            while True:
                pc = self.input_queue.get(block=False)
        except queue.Empty:
            pass
        for tracker in self.graycounter_trackers.values():
            tracker.close()
        if self.graycounter_device is not None:
            self.graycounter_device.stop_polling()
            for serial, meter in self.graycounter_offsets.items():
                for kind, stats in meter.statistics().items():
                    print(f"graycounter {serial}: {kind} offset: {stats if stats is not None else 'no measurements'}")
                if meter.implausible:
                    print(f"graycounter {serial}: {meter.implausible} frame offsets left out as implausible (the value didn't match the device)")
        if self.args.rgb:
            import cv2
            if self.args.rgb_full:
                cv2.destroyAllWindows()
            else:
                cv2.destroyWindow("RGB")
        self.visualiser = None
                
    def feed(self, pc : cwipc_pointcloud_wrapper) -> None:
        try:
            if self.args.nodrop and not self.forcedrop:
                self.input_queue.put(pc)
            else:
                self.input_queue.put(pc, timeout=0.5)
        except queue.Full:
            pass
            
    def start_window(self):
        cwd = os.getcwd()   # Workaround for cwipc_window changing working directory
        self.visualiser = cwipc_window(self.title)
        os.chdir(cwd)
        if self.args.verbose: print('display: started', flush=True)
        self.visualiser.feed(None, True)

    def _show_timestamps(self, pc: cwipc_pointcloud_wrapper, label : str) -> None:
        print(f'{label}: ts={pc.timestamp()}')
        metadata = pc.access_metadata()
        if metadata != None and metadata.count() > 0:
            for i in range(metadata.count()):
                metadataname = metadata.name(i)
                if not "timestamps" in metadataname:
                    continue
                descr = metadata.description(i)
                print(f'{label}:    {metadataname}: {descr}')

    def _draw_pc(self) -> None:
        """Draw pointcloud and interact with the visualizer.
        If None is passed as the pointcloud it will only interact (keeping the previous pointcloud visible)
        """
        assert self.visualiser
        if self.current_pc and self.args.rgb:
            # First show RGB, if wanted, from current PC read.
            if self.args.rgb:
                self.draw_rgb(self.current_pc)
        if self.display_pc:
            if self.args.verbose:
                if not self.paused:
                    print(f'display: showing pointcloud timestamp={self.display_pc.timestamp()} cellsize={self.display_pc.cellsize()} latency={time.time() - self.display_pc.timestamp()/1000000.0:.3f}')
            ok = self.visualiser.feed(self.display_pc, True)
            if not ok: 
                print('display: window.feed() returned False')
                self.stop()
                return
        self.interact_visualiser() # Note we pass the original pc to interact, not the modified pc.

    def interact_visualiser(self) -> None:
        """Allow user interaction with the visualizer."""
        assert self.visualiser
        interaction_duration = 500 // self.display_fps
        cmd = self.visualiser.interact(None, self.COMMANDS, interaction_duration)
        if cmd == '\0' and self.rgb_window_cmd != '\0':
            cmd = self.rgb_window_cmd
        self.rgb_window_cmd = '\0'
        # First handle the timelapse
        if self.timelapse_write_at > 0:
            now = time.time()
            if now >= self.timelapse_write_at:
                print(f"timelapse: Capture point cloud.\x07", file=sys.stderr)
                self.timelapse_beep_at = 0
                self.timelapse_write_at = 0
                self.write_current_pointcloud()
            if now >= self.timelapse_beep_at:
                print(f"timelapse: {int(self.timelapse_write_at - now)}\x07", file=sys.stderr)
                self.timelapse_beep_at += 1
        if self.timelapse_pause_at > 0:
            now = time.time()
            if now >= self.timelapse_pause_at:
                print(f"timelapse: pause", file=sys.stderr)
                self.paused = True
                self.timelapse_pause_at = 0
                if self.current_pc:
                    self._show_timestamps(self.current_pc, 'pause')
        # Now handle the commands
        if cmd == "q" or cmd == "\x1b":
            self.stop()
            return
        elif cmd == '?' or cmd == 'h':
            print(self.HELP)
        elif cmd == "w" and self.current_pc:
            self.write_current_pointcloud()
        elif cmd == "t":
            now = time.time()
            self.timelapse_beep_at = now + 1
            self.timelapse_write_at = now + 5
            self.paused = False
            print(f"timelapse: capture in 5 seconds", file=sys.stderr)
        elif cmd == "p":
            now = time.time()
            self.timelapse_pause_at = now + 5
            print(f"timelapse: pause in 5 seconds", file=sys.stderr)
            self.paused = False
        elif cmd == " ":
            self.paused = not self.paused
            if self.paused:
                if self.current_pc:
                    self._show_timestamps(self.current_pc, 'pause')
        elif cmd == ".":
            self.single_step = True
            self.paused = False
        elif cmd == "<":
            if not self.source.seek(0):
                print("Input source does not support seek")
            self.paused = False
        elif cmd == 'a':
            self.select_tile(all=True)
            self.recompute_display_pc = True
        elif cmd == 'm':
            self.select_mode('mask')
        elif cmd == 'i':
            self.select_mode('index')
        elif cmd == 'n':
            self.select_tile(increment=True)
            self.recompute_display_pc = True
        elif cmd == 'r':
            pass # toggle skeleton rendering (managed by cwipc view)
        elif cmd in '0123456789':
            self.select_tile(number=int(cmd))
            self.recompute_display_pc = True
        elif cmd == '+':
            self.point_size_power += 1
            self.recompute_display_pc = True
        elif cmd == '-':
            if self.point_size_power>0:
                self.point_size_power -= 1
                self.recompute_display_pc = True
        elif cmd == '\0':
            pass
        elif cmd == 'c':
            self.paused = False
            print("reload: reloading cameraconfig.json...", file=sys.stderr)
            self.reload_cameraconfig()
            print("reload: reloaded cameraconfig.json.", file=sys.stderr)
        elif cmd == 'e':
            self.edit_cameraconfig()
        elif cmd == 'f':
            if self.display_filter == None:
                self.display_filter = ColorizeFilter(0.8, "camera")
                self.display_filter.set_keep_source()
            else:
                self.display_filter = None
            self.recompute_display_pc = True
        elif cmd == 'g':
            self.graycounter_spots = not self.graycounter_spots
            print(f"graycounter: showing search {'spots' if self.graycounter_spots else 'candidates'}", file=sys.stderr)
        elif cmd == 'z':
            if self.source and hasattr(self.source, "select_next_tile_quality"):
                selection = self.source.select_next_tile_quality()
                print(f"Selected tile quality: {selection}")
            else:
                print("Input source does not support select_next_tile_quality")
        else:
            print(f"Unknown command {repr(cmd)}")
            print(self.HELP, flush=True)
    
    def write_current_pointcloud(self):
        """Save the current point cloud. May be overridden in subclasses to do something else."""
        assert self.current_pc
        filename = f'pointcloud_{self.current_pc.timestamp()}.ply'
        cwipc_write(filename, self.current_pc, True) #writing in binary
        print(f'Saved as {filename} in {os.getcwd()}')
        if self.args.rgb:
            self.write_current_rgb()

    def write_current_rgb(self) -> None:
        """Save the RGB image of every camera of the current point cloud as it came from the camera (nothing
        drawn on it), as <timestamp>.<serial>.png like cwipc timing --savergb."""
        import cv2
        assert self.current_pc
        metadata = self.current_pc.access_metadata()
        if not metadata:
            return
        for serial, image in metadata.get_all_images("rgb.").items():
            filename = f"{self.current_pc.timestamp()}.{serial}.png"
            if cv2.imwrite(filename, image):
                print(f'Saved as {filename} in {os.getcwd()}')
            else:
                print(f'Error: failed to write {filename}', file=sys.stderr)

    def draw_rgb(self, pc : cwipc_pointcloud_wrapper) -> None:
        """Draw a window with the RGB data of all cameras."""
        import cv2
        metadata = pc.access_metadata()
        if not metadata:
            return
        per_camera_images = metadata.get_all_images("rgb.")
        if getattr(self.args, "graycounter", False):
            per_camera_images = self._draw_graycounter(pc, per_camera_images)
        if self.args.rgb_full:
            
            for name, image in per_camera_images.items():
                cv2.imshow(name, image)
            self._rgb_window_key(cv2.waitKey(1))
            return
        # Combine images into a single window to show
        all_images = list(per_camera_images.values())

        if len(all_images) == 0:
            return
        if self.args.rgb_cw or self.args.rgb_ccw:
            full_image = cv2.hconcat(all_images)
        else:
            full_image = cv2.vconcat(all_images)
        # Scale to something reasonable
        h, w, _ = full_image.shape
        hscale = 1024 / h
        wscale = 1024 / w
        scale = min(hscale, wscale)
        if scale < 1:
            new_h = int(h*scale)
            new_w = int(w*scale)
            full_image = cv2.resize(full_image, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
        cv2.imshow("RGB", full_image)
        self._rgb_window_key(cv2.waitKey(1))
    
    def _rgb_window_key(self, key : int) -> None:
        """Remember a key pressed in the RGB window(s), so interact_visualiser() handles it like one pressed
        in the point cloud window. Before, cv2.waitKey() read such keys and threw them away."""
        if key >= 0 and chr(key & 0xff) in self.COMMANDS:
            self.rgb_window_cmd = chr(key & 0xff)

    def _draw_graycounter(self, pc : cwipc_pointcloud_wrapper, images : Dict[str, Any]) -> Dict[str, Any]:
        """Feed each camera's image to its GrayCounterTracker (once per point cloud: draw_rgb() is called
        again while paused) and return the images with the strip drawn on them."""
        from ..sync import GrayCounterTracker, TimestampOffsetMeter, make_strip_view, compose_strip_view
        if pc.timestamp() != self.graycounter_timestamp:
            self.graycounter_timestamp = pc.timestamp()
            color_timestamps = self._color_timestamps(pc)
            for serial, image in images.items():
                if serial not in self.graycounter_trackers:
                    self.graycounter_trackers[serial] = GrayCounterTracker()
                # The camera's colour timestamp (ms), else the point cloud's
                frame_time = color_timestamps.get(serial, pc.timestamp()) / 1000
                result = self.graycounter_trackers[serial].update(image, frame_time)
                lines = []
                if self.graycounter_device is not None:
                    if serial not in self.graycounter_offsets:
                        self.graycounter_offsets[serial] = TimestampOffsetMeter(self.graycounter_device)
                    meter = self.graycounter_offsets[serial]
                    meter.update(frame_time, result)
                    for kind, stats in meter.statistics().items():
                        if stats is not None:
                            bounds = f"{stats.intersection}" if stats.consistent else "INCONSISTENT"
                            lines.append(f"{kind} offset: {bounds}, n={stats.count}")
                    if not lines:
                        lines.append(f"offset: waiting ({len(self.graycounter_device.readings)} device readings)")
                    if meter.suspect and meter.last_implausible is not None:
                        lines.append(f"location suspect: value doesn't match the device ({meter.last_implausible:.1f} s)")
                self.graycounter_views[serial] = (image, make_strip_view(image, result, lines), lines)
        else:
            # The same point cloud again (paused): show a search that has finished meanwhile, for this image
            for serial, tracker in self.graycounter_trackers.items():
                if serial not in self.graycounter_views:
                    continue
                result = tracker.refresh()
                if result is not None:
                    view_image, _, lines = self.graycounter_views[serial]
                    self.graycounter_views[serial] = (view_image, make_strip_view(view_image, result, lines), lines)
        # Composed every time, so the g key also works while paused
        composed = {}
        for serial, image in images.items():
            if serial in self.graycounter_views:
                view_image, view, _ = self.graycounter_views[serial]
                composed[serial] = compose_strip_view(view_image, view, show_spots=self.graycounter_spots)
            else:
                composed[serial] = image
        return composed

    def _color_timestamps(self, pc : cwipc_pointcloud_wrapper) -> Dict[str, int]:
        """Per camera serial, the colour timestamp from the "timestamps" metadata (if requested)."""
        result : Dict[str, int] = {}
        metadata = pc.access_metadata()
        if not metadata:
            return result
        for i in range(metadata.count()):
            name = metadata.name(i)
            if name.startswith("timestamps."):
                fields = metadata._parse_aux_description(metadata.description(i))
                if "color_timestamp" in fields:
                    result[name[len("timestamps."):]] = int(fields["color_timestamp"])
        return result

    def reload_cameraconfig(self) -> None:
        """Reload the cameras. Call after changing cameraconfig.json."""
        assert self.source
        if not isinstance(self.source, cwipc_activesource_wrapper):
            print("reload_cameraconfig: this source has no cameraconfig to reload")
            return
        # The capturers refuse to reload their configuration while running, so stop the
        # capturer first and restart it afterwards (also when the reload failed).
        try:
            self.source.stop()
            ok = self.source.reload_config(self.args.cameraconfig)
            if not ok:
                print("reload_cameraconfig: failed to reload cameraconfig")
        except Exception as e:
            print(f"reload_cameraconfig: Exception: {e}")
        finally:
            if not self.source.start():
                print("reload_cameraconfig: failed to restart the capturer")
    
    def edit_cameraconfig(self) -> None:
        editor = os.environ.get("EDITOR", "code")
        cameraconfig = self.args.cameraconfig or "cameraconfig.json"
        # EDITOR is one program name or full path, without arguments. shutil.which() also
        # finds code.cmd on Windows, where subprocess.run() would only look for code.exe.
        editor_path = shutil.which(editor)
        if not editor_path:
            print(f"edit_cameraconfig: editor {editor!r} not found; set EDITOR to its name or full path")
            return
        print(f"edit_cameraconfig: run: {editor_path} {cameraconfig}")
        try:
            subprocess.run([editor_path, cameraconfig])
            print(f"edit_cameraconfig: don't forget to use 'c' command to reload cameraconfig.json when done")
        except Exception as e:
            print(f"edit_cameraconfig: Exception: {e}")

    
    def select_mode(self, newmode):
        self.filter_mode = newmode
        print(f"tilefilter mask mode: {self.filter_mode}. Showing all tiles", flush=True)
        self.tilefilter = None
        self.select_tile(all=True)
        
    def select_tile(self, *, number : Optional[int]=None, all=False, increment=False):
        assert self.source
    
        if all:
            self.tilefilter = None
            print("Showing all tiles")
        elif increment:
            if not self.tilefilter:
                self.tilefilter = 1
            else:
                self.tilefilter = self.tilefilter + 1
            print(f"Showing tile number {self.tilefilter} mask 0x{self.tilefilter:x}", flush=True)
        else:
            assert number != None
            if number == 0:
                self.tilefilter = 0
                print("Showing all tiles", flush=True)
            else:
                if self.filter_mode == 'mask':
                    self.tilefilter = pow(2,number-1)
                else:
                    self.tilefilter = number
                print(f"Showing tile number {self.tilefilter} mask 0x{self.tilefilter:x}", flush=True)

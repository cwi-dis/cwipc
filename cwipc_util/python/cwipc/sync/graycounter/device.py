"""Talking to the GrayCounter over the network: what it shows, and when, in host time.

The firmware (cwi-dis/cwipc_hardware, Arduino/GrayCounter, from cwi-dis/cwipc_hardware#1 on) answers
GET http://<address>/api/graycounter with its settings and, relative to the moment of the reply, the
current step and how long ago it started, and how long ago the latest clapboard started and ended. Step k
starts k / (2 * target_fps) seconds after the device started, and the strip shows k modulo 2**16.

Terms used here:

- device reading: one reply (a DeviceReading), with the host time at which its first byte arrived.
- step origin: the host time at which step 0 started. The device composed its reply after the request was
  sent and before the reply arrived, so every device reading bounds it: no earlier than its earliest step
  origin (from the time sent), no later than its latest (from the time received). The true origin lies in
  all those intervals, so in their intersection over recent readings: the step origin bounds. That
  assumes the device clock and the host clock run at the same rate (crystal drift of parts per million is
  well below a ms over the 30 readings kept).
"""
import socket
import json
import time
import threading
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any, Tuple
from .strip import GRAYCOUNTER_BIT_COUNT

__all__ = ["DeviceReading", "GrayCounterDevice", "GrayCounterDeviceError"]

@dataclass
class DeviceReading:
    """One reply of the GrayCounter. Times are host time in seconds (time.time())."""
    step : int
    """Steps since the device started. The strip shows step modulo 2**16, in Gray code."""
    ms_since_step : float
    """How long before the reply this step started (ms)."""
    ms_since_clapboard_start : Optional[float]
    """How long before the reply the latest clapboard started (ms). None before the first clapboard."""
    ms_since_clapboard_end : Optional[float]
    """How long before the reply the latest clapboard ended (ms); negative during a clapboard."""
    target_fps : float
    """The device's setting. It steps at twice this rate."""
    received : float
    """Host time at which the first byte of the reply arrived: taken as the moment of the reading. The
    error is mostly how long the first byte took to arrive: 7-9 ms rms, with occasional late outliers
    (verified 2026-12-18 against a Mac's clock, cwi-dis/cwipc#413)."""
    round_trip : float
    """Seconds from sending the request to the first byte of the reply."""
    settings : Dict[str, Any] = field(default_factory=dict)
    """All fields of the reply, as sent."""

    @property
    def steps_per_second(self) -> float:
        return 2 * self.target_fps

    @property
    def step_origin(self) -> float:
        """The latest host time at which step 0 can have started, according to this reading (taking the reply
        as composed when it arrived)."""
        return self.received - self.ms_since_step / 1000 - self.step / self.steps_per_second

    @property
    def earliest_step_origin(self) -> float:
        """The earliest host time at which step 0 can have started, according to this reading (taking the
        reply as composed when the request was sent)."""
        return self.step_origin - self.round_trip

    @property
    def clapboard_period(self) -> float:
        """Seconds between clapboards (the device's clapboard setting)."""
        return float(self.settings.get("clapboard", 0))

    @property
    def clapboard_start(self) -> Optional[float]:
        """Host time at which the latest clapboard started."""
        return None if self.ms_since_clapboard_start is None else self.received - self.ms_since_clapboard_start / 1000

    @property
    def clapboard_end(self) -> Optional[float]:
        """Host time at which the latest clapboard ended (in the future during a clapboard)."""
        return None if self.ms_since_clapboard_end is None else self.received - self.ms_since_clapboard_end / 1000

class GrayCounterDeviceError(OSError):
    """The GrayCounter can't be found or doesn't answer. The message says which, for the user."""


_ASLEEP_HINT = "is it switched on and awake? It powers down after its wake duration without requests"


class GrayCounterDevice:
    """A GrayCounter on the network. read() asks it what it shows; the step origin over recent readings
    turns a value read in a camera image into the host time at which the strip showed it.

    Each request also keeps the device awake (it powers down after its wake_duration without requests).
    A request takes 40-140 ms (cwi-dis/cwipc#413): call read() from a thread of its own where that matters.
    """

    def __init__(self, address : str, *, timeout : float = 2.0, keep : int = 30):
        """address: an IPv4 address or a host name, resolved once to IPv4 here (a .local name can wait about
        5 s for IPv6 on every request). keep: how many recent readings the step origin is taken over."""
        self.host = address
        try:
            self.address = socket.getaddrinfo(address, 80, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
        except socket.gaierror as e:
            raise GrayCounterDeviceError(f"GrayCounter device {address} not found: the name doesn't resolve ({_ASLEEP_HINT})") from e
        self.timeout = timeout
        self.keep = keep
        self.readings : List[DeviceReading] = []
        """The most recent readings, oldest first."""
        self.errors = 0
        """Number of failed reads while polling."""
        self.last_error : Optional[str] = None
        self._lock = threading.Lock()
        self._polling : Optional[threading.Thread] = None
        self._stop = threading.Event()

    def read(self) -> DeviceReading:
        """Ask the device for its state. Raises OSError (or ValueError for a bad reply) on failure."""
        request = f"GET /api/graycounter HTTP/1.0\r\nHost: {self.host}\r\n\r\n".encode()
        with socket.create_connection((self.address, 80), timeout=self.timeout) as connection:
            sent = time.time()
            connection.sendall(request)
            chunks = [connection.recv(4096)]
            received = time.time()
            if not chunks[0]:
                raise ValueError(f"{self.host}: empty reply")
            while True:
                chunk = connection.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
        reply = b"".join(chunks)
        header, _, body = reply.partition(b"\r\n\r\n")
        status = header.split(b"\r\n", 1)[0]
        if b" 200 " not in status + b" ":
            raise ValueError(f"{self.host}: {status.decode(errors='replace')}")
        fields = json.loads(body)
        reading = DeviceReading(
            step=int(fields["step"]),
            ms_since_step=float(fields["ms_since_step"]),
            ms_since_clapboard_start=None if "ms_since_clapboard_start" not in fields else float(fields["ms_since_clapboard_start"]),
            ms_since_clapboard_end=None if "ms_since_clapboard_end" not in fields else float(fields["ms_since_clapboard_end"]),
            target_fps=float(fields["target_fps"]),
            received=received,
            round_trip=received - sent,
            settings=fields,
        )
        with self._lock:
            self.readings.append(reading)
            del self.readings[:-self.keep]
        return reading

    def check(self) -> DeviceReading:
        """read() once, for a check before a run starts: raises GrayCounterDeviceError with a message for
        the user if the device doesn't answer properly."""
        try:
            return self.read()
        except (OSError, ValueError) as e:
            raise GrayCounterDeviceError(f"GrayCounter device {self.host} ({self.address}) doesn't answer properly: {e} ({_ASLEEP_HINT})") from e

    def start_polling(self, interval : float = 1.0) -> None:
        """Call read() every interval seconds in a thread of its own, until stop_polling(). Failures are
        counted (errors, last_error), not raised."""
        if self._polling is not None:
            return
        self._stop.clear()
        def poll() -> None:
            while not self._stop.is_set():
                try:
                    self.read()
                except (OSError, ValueError) as e:
                    self.errors += 1
                    self.last_error = str(e)
                self._stop.wait(interval)
        self._polling = threading.Thread(target=poll, name="graycounter-device", daemon=True)
        self._polling.start()

    def stop_polling(self) -> None:
        if self._polling is not None:
            self._stop.set()
            self._polling.join()
            self._polling = None

    def step_origin(self) -> Optional[float]:
        """The latest host time at which step 0 can have started: the earliest of the readings' latest step
        origins. None before the first reading."""
        with self._lock:
            if not self.readings:
                return None
            return min(r.step_origin for r in self.readings)

    def step_origin_bounds(self) -> Optional[Tuple[float, float]]:
        """The step origin bounds: (earliest, latest) host time at which step 0 can have started, the
        intersection over the recent readings. Earliest > latest would mean the readings contradict each
        other (clock drift, or a wrong ms_since_step). None before the first reading."""
        with self._lock:
            if not self.readings:
                return None
            return max(r.earliest_step_origin for r in self.readings), min(r.step_origin for r in self.readings)

    def time_of_value(self, value : int, near : float) -> Optional[float]:
        """The latest host time at which the strip can have started showing value (see step_origin()) (0..2**16-1, as read in an image), taking
        the occurrence nearest to near (host time, for example the image's timestamp): the value repeats
        every 2**16 steps (about 18 minutes at 60 steps/s). None before the first reading."""
        origin = self.step_origin()
        if origin is None:
            return None
        rate = self.readings[-1].steps_per_second
        return self._time_of_step(value, near, origin, rate)

    def _time_of_step(self, value : int, near : float, origin : float, rate : float) -> float:
        period = 1 << GRAYCOUNTER_BIT_COUNT
        approximate_step = (near - origin) * rate
        step = value + period * round((approximate_step - value) / period)
        return origin + step / rate

    def clapboard_near(self, near : float) -> Optional[Tuple[float, float]]:
        """Latest host times of the start and end of the clapboard whose start is nearest to near (see
        step_origin()). The clapboards come every clapboard_period seconds at a fixed phase of the step
        clock: the phase comes from a reading's clapboard times and its own step origin, which is exact
        (both are relative to the same reply).
        None before a reading with clapboard times."""
        origin = self.step_origin()
        with self._lock:
            known = [r for r in self.readings if r.clapboard_start is not None and r.clapboard_end is not None]
            reading = known[-1] if known else None
        if origin is None or reading is None or reading.clapboard_period <= 0:
            return None
        assert reading.clapboard_start is not None and reading.clapboard_end is not None
        phase = reading.clapboard_start - reading.step_origin
        duration = reading.clapboard_end - reading.clapboard_start
        period = reading.clapboard_period
        first = origin + phase
        start = first + period * round((near - first) / period)
        return start, start + duration

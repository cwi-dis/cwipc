"""
Tools to check synchronisation between cameras and the timestamp offset of each camera.

The main tool is a detector for the GrayCounter device
(https://github.com/cwi-dis/cwipc_hardware/tree/main/Arduino/GrayCounter),
an LED strip that shows a Gray-code counter. See the graycounter subpackage.
"""
from .graycounter import *

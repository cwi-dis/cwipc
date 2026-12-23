import unittest
import cwipc
import cwipc.playback
import os
import sys
import tempfile
import struct

#
# Find directories for test inputs and outputs
#
_thisdir=os.path.dirname(__file__)
_topdir=os.path.dirname(_thisdir)
TEST_FIXTURES_DIR=os.path.join(_topdir, "tests", "fixtures")
TEST_OUTPUT_DIR=os.path.join(TEST_FIXTURES_DIR, "output")
if not os.access(TEST_OUTPUT_DIR, os.W_OK):
    TEST_OUTPUT_DIR=tempfile.mkdtemp('cwipc_util_test') # type: ignore
PLY_DIRNAME=os.path.join(TEST_FIXTURES_DIR, "input")
PLY_FILENAME=os.path.join(PLY_DIRNAME, "pcl_frame1.ply")

class TestApi(unittest.TestCase):

    def test_point(self):
        """Can a cwipc_point be created and the values read back?"""
        p = cwipc.cwipc_point(1, 2, 3, 0x10, 0x20, 0x30, 0)
        self.assertEqual(p.x, 1)
        self.assertEqual(p.y, 2)
        self.assertEqual(p.z, 3)
        self.assertEqual(p.r, 0x10)
        self.assertEqual(p.g, 0x20)
        self.assertEqual(p.b, 0x30)
        
    def test_pointarray(self):
        """Can an empty cwipc_point array be created and the values read back?"""
        p = cwipc.cwipc_point_array(count=10)
        self.assertEqual(p[0].x, 0)
        self.assertEqual(p[0].y, 0)
        self.assertEqual(p[0].z, 0)
        self.assertEqual(p[0].r, 0)
        self.assertEqual(p[0].g, 0)
        self.assertEqual(p[0].b, 0)
        self.assertEqual(p[9].x, 0)
        self.assertEqual(p[9].y, 0)
        self.assertEqual(p[9].z, 0)
        self.assertEqual(p[9].r, 0)
        self.assertEqual(p[9].g, 0)
        self.assertEqual(p[9].b, 0)
        with self.assertRaises(IndexError):
            p[10].x
                    
    def test_pointarray_filled(self):
        """Can a cwipc_point array be created with values and the values read back?"""
        p = cwipc.cwipc_point_array(values=[(1, 2, 3, 0x10, 0x20, 0x30, 0), (4, 5, 6, 0x40, 0x50, 0x60, 0)])
        self.assertEqual(len(p), 2)
        self.assertEqual(p[0].x, 1)
        self.assertEqual(p[0].y, 2)
        self.assertEqual(p[0].z, 3)
        self.assertEqual(p[0].r, 0x10)
        self.assertEqual(p[0].g, 0x20)
        self.assertEqual(p[0].b, 0x30)
        self.assertEqual(p[1].x, 4)
        self.assertEqual(p[1].y, 5)
        self.assertEqual(p[1].z, 6)
        self.assertEqual(p[1].r, 0x40)
        self.assertEqual(p[1].g, 0x50)
        self.assertEqual(p[1].b, 0x60)
        with self.assertRaises(IndexError):
            p[2].x
        
    def test_cwipc(self):
        """Can we create and free a cwipc object"""
        pc = cwipc.cwipc_pointcloud_wrapper()
        del pc
        
    def test_cwipc_source(self):
        """Can we create and free a cwipc_source object"""
        pcs = cwipc.cwipc_source_wrapper()
        del pcs
    
    def test_cwipc_from_points_empty(self):
        """Can we create a cwipc object from a empty list of values"""
        points = cwipc.cwipc_point_array(values=[])
        pc = cwipc.cwipc_from_points(points, 0)
        newpoints = pc.get_points()
        self.assertEqual(len(points), 0)
        self.assertEqual(len(newpoints), 0)
        
    def test_cwipc_from_points(self):
        """Can we create a cwipc object from a list of values"""
        points = cwipc.cwipc_point_array(values=[(1, 2, 3, 0x10, 0x20, 0x30, 1), (4, 5, 6, 0x40, 0x50, 0x60, 2)])
        pc = cwipc.cwipc_from_points(points, 0)
        self.assertEqual(pc.count(), len(points))
        newpoints = pc.get_points()
        self.assertEqual(len(points), len(newpoints))
        for i in range(len(points)):
            op = points[i]
            np = newpoints[i]
            self.assertEqual(op.x, np.x)
            self.assertEqual(op.y, np.y)
            self.assertEqual(op.z, np.z)
            self.assertEqual(op.r, np.r)
            self.assertEqual(op.g, np.g)
            self.assertEqual(op.b, np.b)
            self.assertEqual(op.tile, np.tile)
        
    def test_cwipc_numpy_array(self):
        """Can we round-trip between a cwipc and a numpy record array"""
        # Create cwipc from Python list of points.
        points = cwipc.cwipc_point_array(values=[(1, 2, 3, 0x10, 0x20, 0x30, 1), (4, 5, 6, 0x40, 0x50, 0x60, 2)])
        pc = cwipc.cwipc_from_points(points, 0)
        self.assertEqual(pc.count(), len(points))
        # Get the points as a NumPy float matrix
        np_array = pc.get_numpy_array()
        self.assertEqual(np_array.shape[0], pc.count())
        # Create a new pointcloud from the record array
        new_pc = cwipc.cwipc_from_numpy_array(np_array, 0)
        # Get the points from the new pointcloud
        newpoints = new_pc.get_points()
        self.assertEqual(len(points), len(newpoints))
        for i in range(len(points)):
            op = points[i]
            np = newpoints[i]
            self.assertEqual(op.x, np.x)
            self.assertEqual(op.y, np.y)
            self.assertEqual(op.z, np.z)
            self.assertEqual(op.r, np.r)
            self.assertEqual(op.g, np.g)
            self.assertEqual(op.b, np.b)
            self.assertEqual(op.tile, np.tile)

    def test_cwipc_numpy_matrix(self):
        """Can we round-trip between a cwipc and a numpy matrix of floats representing the points"""
        # Create cwipc from Python list of points.
        points = cwipc.cwipc_point_array(values=[(1, 2, 3, 0x10, 0x20, 0x30, 1), (4, 5, 6, 0x40, 0x50, 0x60, 2)])
        pc = cwipc.cwipc_from_points(points, 0)
        self.assertEqual(pc.count(), len(points))
        # Get the points as a NumPy float matrix
        np_matrix = pc.get_numpy_matrix()
        self.assertEqual(np_matrix.shape[0], pc.count())
        self.assertEqual(np_matrix.shape[1], 7)
        # Create a new pointcloud from the record array
        new_pc = cwipc.cwipc_from_numpy_matrix(np_matrix, 0)
        # Get the points from the new pointcloud
        newpoints = new_pc.get_points()
        self.assertEqual(len(points), len(newpoints))
        for i in range(len(points)):
            op = points[i]
            np = newpoints[i]
            self.assertEqual(op.x, np.x)
            self.assertEqual(op.y, np.y)
            self.assertEqual(op.z, np.z)
            self.assertEqual(op.r, np.r)
            self.assertEqual(op.g, np.g)
            self.assertEqual(op.b, np.b)
            self.assertEqual(op.tile, np.tile)

    def test_cwipc_o3d_pointcloud(self):
        """Can we round-trip between a cwipc and an open3d point cloud"""
        # Create cwipc from Python list of points.
        points = cwipc.cwipc_point_array(values=[(1, 2, 3, 0x10, 0x20, 0x30, 1), (4, 5, 6, 0x40, 0x50, 0x60, 2)])
        pc = cwipc.cwipc_from_points(points, 0)
        self.assertEqual(pc.count(), len(points))
        # Get the pointcloud as an open3d point cloud (except tile)
        o3d_pc = pc.get_o3d_pointcloud()
        # xxxjack self.assertEqual(o3d_pc.num_points, pc.count())
        # Create a new pointcloud from the o3d pointcloud
        new_pc = cwipc.cwipc_from_o3d_pointcloud(o3d_pc, 0)
        # Get the points from the new pointcloud
        newpoints = new_pc.get_points()
        self.assertEqual(len(points), len(newpoints))
        for i in range(len(points)):
            op = points[i]
            np = newpoints[i]
            self.assertEqual(op.x, np.x)
            self.assertEqual(op.y, np.y)
            self.assertEqual(op.z, np.z)
            self.assertEqual(op.r, np.r)
            self.assertEqual(op.g, np.g)
            self.assertEqual(op.b, np.b)
            # Not round tripped: self.assertEqual(op.tile, np.tile)

    def test_cwipc_timestamp_cellsize(self):
        """Can we set and retrieve the timestamp and cellsize in a cwipc"""
        timestamp = 0x11223344556677
        pc = cwipc.cwipc_from_points([(0,0,0,0,0,0,1), (1,0,0,0,0,0,1), (2,0,0,0,0,0,1), (3,0,0,0,0,0,1)], timestamp)
        self.assertEqual(pc.timestamp(), timestamp)
        pc._set_timestamp(timestamp+1) # type: ignore
        self.assertEqual(pc.timestamp(), timestamp+1)
        self.assertEqual(pc.cellsize(), 0)
        pc._set_cellsize(0.1) # type: ignore
        self.assertAlmostEqual(pc.cellsize(), 0.1)
        pc._set_cellsize(-1) # type: ignore
        self.assertAlmostEqual(pc.cellsize(), 1.0)

    def test_cwipc_read(self):
        """Can we read a cwipc from a ply file?"""
        pc = cwipc.cwipc_read(PLY_FILENAME, 1234)
        self.assertEqual(pc.timestamp(), 1234)
        self._verify_pointcloud(pc)

    def test_cwipc_dangling_allocations(self):
        """Does the dangling allocation counter work as expected"""
        old_count = cwipc.cwipc_dangling_allocations(True)
        pc = cwipc.cwipc_read(PLY_FILENAME, 1234)
        new_count = cwipc.cwipc_dangling_allocations(True)
        self.assertEqual(old_count+1, new_count)
        pc = None
        newer_count = cwipc.cwipc_dangling_allocations(True)
        self.assertEqual(old_count, newer_count)

    def test_cwipc_clone(self):
        """Does cloning a point cloud work"""
        old_count = cwipc.cwipc_dangling_allocations(False)
        pc = cwipc.cwipc_read(PLY_FILENAME, 1234)
        new_pc = pc.clone()
        int_count = cwipc.cwipc_dangling_allocations(False)
        # At least one allocation each; how many depends on the representation
        # (an uncompressed point cloud also allocates its PCL form when cloned).
        self.assertGreaterEqual(int_count, old_count+2)
        self.assertEqual(pc.count(), new_pc.count())
        self.assertEqual(pc.timestamp(), new_pc.timestamp())
        pc = None
        new_pc = None
        new_count = cwipc.cwipc_dangling_allocations(False)
        self.assertEqual(old_count, new_count)

    def test_cwipc_read_nonexistent(self):
        """When we read a cwipc from a nonexistent ply file do we get an exception?"""
        with self.assertRaises(cwipc.CwipcError):
            pc = cwipc.cwipc_read(PLY_FILENAME + '.nonexistent', 1234) # type: ignore
    
    def test_cwipc_write(self):
        """Can we write a cwipc to a ply file and read it back?"""
        pc = self._build_pointcloud()
        filename = os.path.join(TEST_OUTPUT_DIR, 'test_cwipc_write.ply')
        cwipc.cwipc_write(filename, pc)
        pc2 = cwipc.cwipc_read(filename, 0)
        self.assertEqual(list(pc.get_points()), list(pc2.get_points()))
    
    def test_cwipc_write_binary(self):
        """Can we write a cwipc to a ply file and read it back?"""
        pc = self._build_pointcloud()
        filename = os.path.join(TEST_OUTPUT_DIR, 'test_cwipc_write.ply')
        cwipc.cwipc_write(filename, pc, cwipc.CWIPC_FLAGS_BINARY)
        pc2 = cwipc.cwipc_read(filename, 0)
        self.assertEqual(list(pc.get_points()), list(pc2.get_points()))
        
    def test_cwipc_write_nonexistent(self):
        """When we write a cwipc from a nonexistent ply file do we get an exception?"""
        pc = self._build_pointcloud()
        with self.assertRaises(cwipc.CwipcError):
            pc = cwipc.cwipc_write(os.path.join(PLY_FILENAME, 'non', 'existent'), pc)

    def test_cwipc_write_debugdump(self):
        """Can we write a cwipc to a debugdump file and read it back?"""
        pc = self._build_pointcloud()
        filename = os.path.join(TEST_OUTPUT_DIR, 'test_cwipc_write_debugdump.cwipcdump')
        cwipc.cwipc_write_debugdump(filename, pc)
        pc2 = cwipc.cwipc_read_debugdump(filename)
        self.assertEqual(list(pc.get_points()), list(pc2.get_points()))
    
    def test_cwipc_write_debugdump_nonexistent(self):
        """When we write a cwipc from a nonexistent ply file do we get an exception?"""
        pc = self._build_pointcloud()
        filename = os.path.join(TEST_OUTPUT_DIR, 'test_cwipc_write_debugdump_nonexistent.cwipcdump', 'non', 'existent')
        with self.assertRaises(cwipc.CwipcError):
            cwipc.cwipc_write_debugdump(filename, pc)

    def test_cwipc_packet(self):
        """Test cwipc_copy_packet and cwipc_from_packet"""
        pc = self._build_pointcloud()
        packet = pc.get_packet()
        pc2 = cwipc.cwipc_from_packet(packet)
        self.assertEqual(pc.timestamp(), pc2.timestamp())
        self.assertEqual(pc.cellsize(), pc2.cellsize())
        points = pc.get_points()
        points2 = pc2.get_points()
        self.assertEqual(len(points), len(points2))
        for i in range(len(points)):
            op = points[i]
            np = points2[i]
            self.assertEqual(op.x, np.x)
            self.assertEqual(op.y, np.y)
            self.assertEqual(op.z, np.z)
            self.assertEqual(op.r, np.r)
            self.assertEqual(op.g, np.g)
            self.assertEqual(op.b, np.b)
            self.assertEqual(op.tile, np.tile)
        packet2 = pc2.get_packet()
        self.assertEqual(packet, packet2)

    def test_cwipc_logger(self):
        """Can we configure the cwipc logger and receive log messages?"""
        self.log_messages = []
        def log_callback(level: int, message: bytes) -> None:
            self.log_messages.append( (level, message.decode('utf8')) )
        cwipc.cwipc_log_configure(cwipc.CWIPC_LOG_LEVEL_DEBUG, log_callback)
        # Emit a test log message
        cwipc._cwipc_log_emit(cwipc.CWIPC_LOG_LEVEL_DEBUG, "test_module", "This is a test log message")
        self.assertGreaterEqual(len(self.log_messages), 1)
        found = False
        for level, message in self.log_messages:
            if  "This is a test log message" in message:
                found = True
                self.assertEqual(level, cwipc.CWIPC_LOG_LEVEL_DEBUG)
        self.assertTrue(found)
        # Reset logging to default
        cwipc.cwipc_log_configure(cwipc.CWIPC_LOG_LEVEL_WARNING, None)

    def test_cwipc_synthetic(self):
        """Can we create a synthetic pointcloud?"""
        pcs = cwipc.cwipc_synthetic()
        didStart = pcs.start()
        self.assertTrue(didStart)
        self.assertTrue(pcs.available(True))
        self.assertFalse(pcs.eof())
        pc = pcs.get()
        self.assertIsNotNone(pc)
        assert pc # Only to keep linters happy
        self._verify_pointcloud(pc)
        pcs.stop()
        
    def test_cwipc_synthetic_available_false(self):
        """Does the synthetic reader implement available(False) correctly?"""
        pcs = cwipc.cwipc_synthetic(5)
        didStart = pcs.start()
        self.assertTrue(didStart)
        self.assertTrue(pcs.available(True))
        pc = pcs.get()
        self.assertFalse(pcs.available(False))
        assert pc # Only to keep linters happy
        pcs.stop()
        
    def test_cwipc_synthetic_nonexistent_metadata(self):
        """If we request nonexistent metadata on a cwipc_source do we get an error?"""
        pcs = cwipc.cwipc_synthetic()
        wantUnknown = pcs.is_metadata_requested("nonexistent-metadata")
        self.assertFalse(wantUnknown)
        pcs.request_metadata("nonexistent-metadata")
        wantUnknown = pcs.is_metadata_requested("nonexistent-metadata")
        self.assertTrue(wantUnknown)
        pcs.stop()
    
    def test_cwipc_synthetic_metadata(self):
        """Can we request metadata on a cwipc_source"""
        pcs = cwipc.cwipc_synthetic()
        pcs.request_metadata("test-angle")
        wantTestAngle = pcs.is_metadata_requested("test-angle")
        self.assertTrue(wantTestAngle)
        didStart = pcs.start()
        self.assertTrue(didStart)
        pc = pcs.get()
        self.assertIsNotNone(pc)
        assert pc # Only to keep linters happy
        ap = pc.access_metadata()
        self.assertIsNotNone(ap)
        assert ap # Only to keep linters happy
        self.assertEqual(ap.count(), 1)
        self.assertEqual(ap.name(0), "test-angle")
        self.assertEqual(ap.description(0), "")
        self.assertEqual(ap.size(0), 4) # sizeof m_angle
        data = ap.data(0)
        self.assertEqual(len(data), 4)
        # We can no longer assume the angle is nonzero (since adding the start() call to cwipc_source).
        # self.assertNotEqual(data, b'\0\0\0\0')
        pcs.stop()

    def test_cwipc_synthetic_nonexistent_auxiliary_operation(self):
        """If we request a nonexistent auxiliary operation on a cwipc_source do we get an error?"""
        pcs = cwipc.cwipc_synthetic()
        didStart = pcs.start()
        self.assertTrue(didStart)
        inbuf = bytes()
        outbuf = bytearray(4)
        wantUnknown = pcs.auxiliary_operation("nonexistent-auxop", inbuf, outbuf)
        self.assertFalse(wantUnknown)
        pcs.stop()
    
    def test_cwipc_synthetic_auxiliary_operation(self):
        """Can we request an auxiliary operation on a cwipc_source"""
        pcs = cwipc.cwipc_synthetic()
        didStart = pcs.start()
        self.assertTrue(didStart)
        angle = 42.0
        inbuf = struct.pack("f", angle)
        outbuf = bytearray(struct.pack("f", 0))
        ok = pcs.auxiliary_operation("test-setangle", inbuf, outbuf)
        self.assertTrue(ok)
        newAngle, = struct.unpack("f", outbuf)
        self.assertEqual(angle, newAngle)
        pcs.stop()

    def test_cwipc_synthetic_args(self):
        """Can we create a synthetic pointcloud with fps and npoints arguments?"""
        pcs = cwipc.cwipc_synthetic(10, 1000)
        didStart = pcs.start()
        self.assertTrue(didStart)
        self.assertTrue(pcs.available(True))
        # not always true: self.assertTrue(pcs.available(False))
        self.assertFalse(pcs.eof())
        pc = pcs.get()
        self.assertIsNotNone(pc)
        assert pc # Only to keep linters happy
        self._verify_pointcloud(pc)
        pcs.stop()
        
    def test_cwipc_synthetic_tiled(self):
        """Is a synthetic pointcloud generator providing the correct tiling interface?"""
        pcs = cwipc.cwipc_synthetic()
        self.assertEqual(pcs.maxtile(), 3)
        self.assertEqual(pcs.get_tileinfo_dict(0), {'normal':{'x':0, 'y':0, 'z':0},'cameraName':b'synthetic', 'ncamera':2, 'cameraMask':0})
        self.assertEqual(pcs.get_tileinfo_dict(1), {'normal':{'x':0, 'y':0, 'z':1},'cameraName':b'synthetic-right', 'ncamera':1, 'cameraMask':1})
        self.assertEqual(pcs.get_tileinfo_dict(2), {'normal':{'x':0, 'y':0, 'z':-1},'cameraName':b'synthetic-left', 'ncamera':1, 'cameraMask':2})
        pcs.stop()

    def test_cwipc_synthetic_config(self):
        """Is a synthetic pointcloud generator providing the correct config interface?"""
        pcs = cwipc.cwipc_synthetic()
        self.assertFalse(pcs.reload_config("auto"))
        self.assertFalse(pcs.reload_config("{\"dummy\":0}"))
        with self.assertRaises(cwipc.CwipcError):
            _ = pcs.get_config()
        pcs.stop()

    def test_cwipc_capturer_nonexistent(self):
        """Check that creating a capturer for a nonexistent camera type fails"""
        with self.assertRaises(cwipc.CwipcError):
            pcs = cwipc.cwipc_capturer('{"type":"nonexistent"}') # type: ignore
        
    def test_tilefilter(self):
        """Check that the tilefilter returns the same number of points if not filtering, and correct number if filtering"""
        gen = cwipc.cwipc_synthetic()
        didStart = gen.start()
        self.assertTrue(didStart)
        pc_orig = gen.get()
        self.assertIsNotNone(pc_orig)
        assert pc_orig # Only to keep linters happy
        pc_filtered = cwipc.cwipc_tilefilter(pc_orig, 0)
        self.assertEqual(len(pc_orig.get_points()), len(pc_filtered.get_points()))
        pc_filtered_1 = cwipc.cwipc_tilefilter(pc_orig, 1)
        pc_filtered_2 = cwipc.cwipc_tilefilter(pc_orig, 2)
        self.assertEqual(len(pc_orig.get_points()), len(pc_filtered_1.get_points()) + len(pc_filtered_2.get_points()))
        self.assertEqual(pc_orig.timestamp(), pc_filtered_1.timestamp())
        self.assertEqual(pc_orig.timestamp(), pc_filtered_2.timestamp())
        gen.stop()
        
    def test_tilefilter_empty(self):
        """Check that the tilefilter returns an empty pointcloud when passed an empty pointcloud"""
        pc_orig = cwipc.cwipc_from_points([], 0)
        pc_filtered = cwipc.cwipc_tilefilter(pc_orig, 0)
        self.assertEqual(len(pc_orig.get_points()), 0)
        self.assertEqual(len(pc_filtered.get_points()), 0)
        
    def test_join(self):
        """Check that joining two pointclouds results in a pointcloud with the correct number of points"""
        gen = cwipc.cwipc_synthetic()
        didStart = gen.start()
        self.assertTrue(didStart)
        pc_1 = gen.get()
        self.assertIsNotNone(pc_1)
        assert pc_1 # Only to keep linters happy
        pc_2 = gen.get()
        self.assertIsNotNone(pc_2)
        assert pc_2 # Only to keep linters happy
        pc_out = cwipc.cwipc_join(pc_1, pc_2)
        self.assertEqual(len(pc_out.get_points()), len(pc_1.get_points()) + len(pc_2.get_points()))
        
    def test_tilemap(self):
        """Check that tilemap keeps the correct numer of points in the mapped tiles"""
        gen = cwipc.cwipc_synthetic()
        didStart = gen.start()
        self.assertTrue(didStart)
        pc_orig = gen.get()
        self.assertIsNotNone(pc_orig)
        assert pc_orig # Only to keep linters happy
        pc_filtered_1 = cwipc.cwipc_tilefilter(pc_orig, 1)
        pc_filtered_2 = cwipc.cwipc_tilefilter(pc_orig, 2)
        pc_filtered_5 = cwipc.cwipc_tilefilter(pc_orig, 5)
        pc_filtered_6 = cwipc.cwipc_tilefilter(pc_orig, 6)
        pc_mapped = cwipc.cwipc_tilemap(pc_orig, {1:5, 2:6})
        pc_mapped_1 = cwipc.cwipc_tilefilter(pc_mapped, 1)
        pc_mapped_2 = cwipc.cwipc_tilefilter(pc_mapped, 2)
        pc_mapped_5 = cwipc.cwipc_tilefilter(pc_mapped, 5)
        pc_mapped_6 = cwipc.cwipc_tilefilter(pc_mapped, 6)
        self.assertEqual(len(pc_filtered_1.get_points()), len(pc_mapped_5.get_points()))
        self.assertEqual(len(pc_filtered_2.get_points()), len(pc_mapped_6.get_points()))
        self.assertEqual(len(pc_filtered_5.get_points()), len(pc_mapped_1.get_points()))
        self.assertEqual(len(pc_filtered_6.get_points()), len(pc_mapped_2.get_points()))
        gen.stop()
        
    def test_colormap(self):
        """Check that colormap keeps all points but gives them the new color"""
        gen = cwipc.cwipc_synthetic()
        didStart = gen.start()
        self.assertTrue(didStart)
        pc = gen.get()
        self.assertIsNotNone(pc)
        assert pc # Only to keep linters happy
        pc2 = cwipc.cwipc_colormap(pc, 0xffffffff, 0x010203)
        points = pc.get_points()
        points2 = pc2.get_points()
        self.assertEqual(len(points), len(points2))
        for i in range(len(points)):
            op = points[i]
            np = points2[i]
            self.assertEqual((op.x, op.y, op.z), (np.x, np.y, np.z))
            self.assertEqual((np.r, np.g, np.b, np.tile), (0x01, 0x02, 0x03, 0x00))
        gen.stop()
        
    def test_crop(self):
        """Check that splitting a pointcloud into two using cropping gives the right number of points"""
        gen = cwipc.cwipc_synthetic()
        didStart = gen.start()
        self.assertTrue(didStart)
        pc = gen.get()
        self.assertIsNotNone(pc)
        assert pc # Only to keep linters happy
        left_pc = cwipc.cwipc_crop(pc, [-999, 0, -999, 999, -999, 999])
        right_pc = cwipc.cwipc_crop(pc, [0, 999, -999, 999, -999, 999])
        points = pc.get_points()
        left_points = left_pc.get_points()
        right_points = right_pc.get_points()
        self.assertEqual(len(points), len(left_points)+len(right_points))
        for pt in left_points:
            self.assertLess(pt.x, 0)
        for pt in right_points:
            self.assertGreaterEqual(pt.x, 0)
        gen.stop()
                
    def test_remove_outliers(self):
        """Chech that remove_outliers returns less points than the original pc, but still > 0 points."""
        gen = cwipc.cwipc_synthetic()
        didStart = gen.start()
        self.assertTrue(didStart)
        pc_orig = gen.get()
        self.assertIsNotNone(pc_orig)
        assert pc_orig # Only to keep linters happy
        count_orig = len(pc_orig.get_points())
        pc_filtered = cwipc.cwipc_remove_outliers(pc_orig, 30, 1.0, True)
        count_filtered = len(pc_filtered.get_points())
        self.assertLess(count_filtered, count_orig)
        self.assertGreater(count_filtered, 0)
        gen.stop()
        
    def test_downsample(self):
        """Check that the downsampler returns at most the same number of points and eventually returns less than 8"""
        gen = cwipc.cwipc_synthetic()
        didStart = gen.start()
        self.assertTrue(didStart)
        pc_orig = gen.get()
        self.assertIsNotNone(pc_orig)
        assert pc_orig # Only to keep linters happy
        count_orig = len(pc_orig.get_points())
        count_filtered = count_orig
        cellsize = pc_orig.cellsize() / 2
        while cellsize < 16:
            pc_filtered = cwipc.cwipc_downsample(pc_orig, cellsize)
            count_filtered = len(pc_filtered.get_points())
            self.assertGreaterEqual(count_filtered, 1)
            self.assertLessEqual(count_filtered, count_orig)
            self.assertEqual(pc_orig.timestamp(), pc_filtered.timestamp())
            if count_filtered < 2:
                break
            cellsize = cellsize * 2
        self.assertLessEqual(count_filtered, 8)
        gen.stop()
        
    def test_downsample_voxelgrid(self):
        """Check that the voxelgrid downsampler returns at most the same number of points and eventually returns less than 8"""
        gen = cwipc.cwipc_synthetic()
        didStart = gen.start()
        self.assertTrue(didStart)
        pc_orig = gen.get()
        self.assertIsNotNone(pc_orig)
        assert pc_orig # Only to keep linters happy
        count_orig = len(pc_orig.get_points())
        count_filtered = count_orig
        cellsize = pc_orig.cellsize() / 2
        while cellsize < 16:
            pc_filtered = cwipc.cwipc_downsample(pc_orig, -cellsize)
            count_filtered = len(pc_filtered.get_points())
            self.assertGreaterEqual(count_filtered, 1)
            self.assertLessEqual(count_filtered, count_orig)
            self.assertEqual(pc_orig.timestamp(), pc_filtered.timestamp())
            if count_filtered < 2:
                break
            cellsize = cellsize * 2
        self.assertLessEqual(count_filtered, 8)
        gen.stop()
                
    def test_downsample_empty(self):
        """Check that the downsample returns an empty pointcloud when passed an empty pointcloud"""
        pc_orig = cwipc.cwipc_from_points([], 0)
        pc_filtered = cwipc.cwipc_downsample(pc_orig, 1)
        self.assertEqual(len(pc_orig.get_points()), 0)
        self.assertEqual(len(pc_filtered.get_points()), 0)
        
    def test_playback_file(self):
        src = cwipc.playback.cwipc_playback([PLY_FILENAME], loop=False)
        didStart = src.start()
        self.assertTrue(didStart)
        self.assertFalse(src.eof())
        pc = src.get()
        self.assertIsNotNone(pc)
        assert pc # Only to keep linters happy
        self._verify_pointcloud(pc)
        self.assertTrue(src.eof())
        src.stop()

    def test_playback_dir(self):
        src = cwipc.playback.cwipc_playback(PLY_DIRNAME, loop=False)
        self.assertFalse(src.eof())
        pc = src.get()
        self.assertIsNotNone(pc)
        assert pc # Only to keep linters happy
        self._verify_pointcloud(pc)
        src.stop()

    @unittest.skip("Fails for reasons unknown")  
    def test_proxy(self):
        src = cwipc.cwipc_proxy('', 8887)
        self.assertFalse(src.available(False))
        src.stop()
        
    @unittest.skip("Fails for reasons unknown")  
    def test_proxy_badhost(self):
        with self.assertRaises(cwipc.CwipcError):
            src = cwipc.cwipc_proxy('8.8.8.8', 8887)
            src.stop()
    
    @unittest.skip("Fails for reasons unknown")  
    def test_proxy_unknownhost(self):
        with self.assertRaises(cwipc.CwipcError):
            src = cwipc.cwipc_proxy('unknown.host.name', 8887)
            src.stop()
        
    def test_metadata_empty(self):
        pc = self._build_pointcloud()
        metadata = pc.access_metadata()
        self.assertNotEqual(metadata, None)
        assert metadata # Keep linters happy
        nItems = metadata.count()
        self.assertEqual(nItems, 0)
        
    def _verify_pointcloud(self, pc : cwipc.cwipc_pointcloud_wrapper, tiled : bool=False):
        points = pc.get_points()
        self.assertGreater(len(points), 1)
        p0 = points[0].x, points[0].y, points[0].z
        p1 = points[len(points)-1].x, points[len(points)-1].y, points[len(points)-1].z
        self.assertNotEqual(p0, p1)
        if tiled:
            t0 = points[0].tile
            t1 = points[len(points)-1].tile
            self.assertNotEqual(t0, t1)
    
    def _build_pointcloud(self):
         points = cwipc.cwipc_point_array(values=[(1, 2, 3, 0x10, 0x20, 0x30, 1), (4, 5, 6, 0x40, 0x50, 0x60, 2)])
         return cwipc.cwipc_from_points(points, 0)

#
# PLY reading and writing (#66). The fixtures in tests/fixtures/input/ply are made by
# tests/fixtures/make_ply_fixtures.py; see there for what they contain.
#
PLY_VARIANTS_DIR = os.path.join(PLY_DIRNAME, "ply")
# The two points in every hand-made variant: x, y, z, r, g, b, tile
PLY_VARIANT_POINTS = [(1.0, 2.0, 3.0, 255, 128, 0, 5), (-1.5, 0.25, 9.0, 10, 20, 30, 2)]
PLY_VARIANT_TIMESTAMP_MS = 1731490000123
PLY_VARIANT_CELLSIZE = 0.0025

def _point_tuples(pc : cwipc.cwipc_pointcloud_wrapper) -> list[tuple]:
    return [(p.x, p.y, p.z, p.r, p.g, p.b, p.tile) for p in pc.get_points()]

class TestPly(unittest.TestCase):

    def _read_variant(self, name : str, timestamp : int=1234) -> cwipc.cwipc_pointcloud_wrapper:
        return cwipc.cwipc_read(os.path.join(PLY_VARIANTS_DIR, name), timestamp)

    def _check_variant(self, name : str, notile : bool=False, nocolor : bool=False) -> cwipc.cwipc_pointcloud_wrapper:
        pc = self._read_variant(name)
        expected = PLY_VARIANT_POINTS
        if notile:
            expected = [p[:6] + (0,) for p in expected]
        if nocolor:
            expected = [p[:3] + (0, 0, 0, 0) for p in expected]
        self.assertEqual(_point_tuples(pc), expected, name)
        self.assertEqual(pc.timestamp(), 1234)
        return pc

    # Layouts the PCL-based reader already handles; the new reader must give the same result.

    def test_read_ascii_alpha(self):
        """alpha is read as the fourth byte (tile)"""
        self._check_variant("ascii_alpha.ply")

    def test_read_ascii_noalpha(self):
        self._check_variant("ascii_noalpha.ply", notile=True)

    def test_read_ascii_nocolor(self):
        self._check_variant("ascii_nocolor.ply", nocolor=True)

    def test_read_ascii_double_xyz(self):
        self._check_variant("ascii_double_xyz.ply")

    def test_read_ascii_reordered(self):
        self._check_variant("ascii_reordered.ply")

    def test_read_ascii_extra_props(self):
        self._check_variant("ascii_extra_props.ply")

    def test_read_ascii_typenames(self):
        """float32/uint8 type names"""
        self._check_variant("ascii_typenames.ply")

    def test_read_ascii_face_element(self):
        self._check_variant("ascii_face_element.ply")

    def test_read_ascii_crlf(self):
        """Windows line endings"""
        self._check_variant("ascii_crlf.ply")

    def test_read_binary_le_alpha(self):
        self._check_variant("binary_le_alpha.ply")

    def test_read_binary_be_alpha(self):
        self._check_variant("binary_be_alpha.ply")

    def test_read_binary_le_double_xyz(self):
        self._check_variant("binary_le_double_xyz.ply")

    def test_read_ascii_decimal_comma_locale(self):
        """ASCII PLY uses '.', also when the host program has set a locale with a decimal comma"""
        import locale
        old = locale.setlocale(locale.LC_NUMERIC)
        for name in ["nl_NL.UTF-8", "de_DE.UTF-8", "nl_NL", "de_DE", "German_Germany.1252"]:
            try:
                locale.setlocale(locale.LC_NUMERIC, name)
                break
            except locale.Error:
                continue
        else:
            self.skipTest("no locale with a decimal comma available")
        try:
            self.assertEqual(locale.localeconv()["decimal_point"], ",")
            self._check_variant("ascii_double_xyz.ply")
            self._check_variant("ascii_extra_props.ply")
        finally:
            locale.setlocale(locale.LC_NUMERIC, old)

    def test_read_legacy_ascii(self):
        """ASCII file written by the PCL-based cwipc_write (alpha, element camera)"""
        ref = cwipc.cwipc_read_debugdump(os.path.join(PLY_VARIANTS_DIR, "legacy.cwipcdump"))
        pc = self._read_variant("legacy_pcl_ascii.ply")
        self.assertEqual(_point_tuples(pc), _point_tuples(ref))

    def test_read_legacy_binary(self):
        """Binary file written by the PCL-based cwipc_write_ext (alpha, element face 0, element camera)"""
        ref = cwipc.cwipc_read_debugdump(os.path.join(PLY_VARIANTS_DIR, "legacy.cwipcdump"))
        pc = self._read_variant("legacy_pcl_binary.ply")
        self.assertEqual(_point_tuples(pc), _point_tuples(ref))

    def test_read_pcl_frame1(self):
        """Large real-world ASCII file gives the same points as its cwipcdump"""
        ref = cwipc.cwipc_read_debugdump(os.path.join(PLY_DIRNAME, "pcl_frame1.cwipcdump"))
        pc = cwipc.cwipc_read(PLY_FILENAME, 0)
        self.assertEqual(_point_tuples(pc), _point_tuples(ref))

    def test_read_bad_magic(self):
        with self.assertRaises(cwipc.CwipcError):
            self._read_variant("bad_magic.ply")

    def test_read_bad_truncated(self):
        with self.assertRaises(cwipc.CwipcError):
            self._read_variant("bad_truncated.ply")

    # Layouts whose result changes with the new reader.

    def test_read_ascii_tile(self):
        self._check_variant("ascii_tile.ply")

    def test_read_binary_le_tile(self):
        self._check_variant("binary_le_tile.ply")

    # Colours cwipc_read can't use: the points are read, colours black, with a log warning
    # (not an error, and not in the error buffer: see #360).

    def _check_unusable_colors(self, name : str) -> None:
        log_messages = []
        def log_callback(level : int, message : bytes) -> None:
            log_messages.append((level, message.decode('utf8')))
        cwipc.cwipc_log_configure(cwipc.CWIPC_LOG_LEVEL_WARNING, log_callback)
        try:
            pc = self._read_variant(name)
        finally:
            cwipc.cwipc_log_configure(cwipc.CWIPC_LOG_LEVEL_WARNING, None)
        expected = [p[:3] + (0, 0, 0, 0) for p in PLY_VARIANT_POINTS]
        self.assertEqual(_point_tuples(pc), expected, name)
        warnings = [m for level, m in log_messages if level == cwipc.CWIPC_LOG_LEVEL_WARNING and "cwipc_read" in m]
        self.assertEqual(len(warnings), 1, f"{name}: expected one cwipc_read warning, got {log_messages}")

    def test_read_float_colors(self):
        self._check_unusable_colors("ascii_float_colors.ply")

    def test_read_ushort_colors(self):
        self._check_unusable_colors("ascii_ushort_colors.ply")

    def test_read_splat(self):
        """Gaussian splat colours (f_dc_*): for cwipc_import(), #359"""
        self._check_unusable_colors("binary_le_splat.ply")

    def test_read_bad_noxyz(self):
        with self.assertRaises(cwipc.CwipcError):
            self._read_variant("bad_noxyz.ply")

    def test_read_metadata(self):
        """With timestamp 0 the file's timestamp (seconds) is used, in milliseconds; cellsize from the file"""
        for name in ["ascii_metadata_after.ply", "binary_le_metadata_after.ply", "binary_le_metadata_before.ply"]:
            pc = self._read_variant(name, 0)
            self.assertEqual(_point_tuples(pc), PLY_VARIANT_POINTS, name)
            self.assertEqual(pc.timestamp(), PLY_VARIANT_TIMESTAMP_MS, name)
            self.assertAlmostEqual(pc.cellsize(), PLY_VARIANT_CELLSIZE, msg=name)

    def test_read_metadata_timestamp_argument(self):
        """A non-zero timestamp argument wins over the file's timestamp"""
        pc = self._read_variant("binary_le_metadata_after.ply", 1234)
        self.assertEqual(_point_tuples(pc)[0][:6], PLY_VARIANT_POINTS[0][:6])
        self.assertEqual(pc.timestamp(), 1234)

    # The fast path for binary files with the cwipc_point layout (#338).

    def _read_with_debug_log(self, filename : str) -> tuple[cwipc.cwipc_pointcloud_wrapper, list[str]]:
        log_messages = []
        def log_callback(level : int, message : bytes) -> None:
            log_messages.append(message.decode('utf8'))
        cwipc.cwipc_log_configure(cwipc.CWIPC_LOG_LEVEL_DEBUG, log_callback)
        try:
            pc = cwipc.cwipc_read(filename, 1234)
        finally:
            cwipc.cwipc_log_configure(cwipc.CWIPC_LOG_LEVEL_WARNING, None)
        return pc, [m for m in log_messages if "fast path" in m]

    def test_read_fast_path(self):
        """Binary little-endian files with the cwipc_point layout (tile or alpha) take the fast path"""
        for name in ["binary_le_tile.ply", "binary_le_alpha.ply", "binary_le_metadata_after.ply", "binary_le_metadata_before.ply"]:
            pc, fast = self._read_with_debug_log(os.path.join(PLY_VARIANTS_DIR, name))
            self.assertEqual(len(fast), 1, name)
            self.assertEqual(_point_tuples(pc), PLY_VARIANT_POINTS, name)
        ref = cwipc.cwipc_read_debugdump(os.path.join(PLY_VARIANTS_DIR, "legacy.cwipcdump"))
        pc, fast = self._read_with_debug_log(os.path.join(PLY_VARIANTS_DIR, "legacy_pcl_binary.ply"))
        self.assertEqual(len(fast), 1)
        self.assertEqual(_point_tuples(pc), _point_tuples(ref))

    def test_read_no_fast_path(self):
        """Other layouts take the general path"""
        for name in ["ascii_tile.ply", "binary_be_alpha.ply", "binary_le_double_xyz.ply", "binary_le_splat.ply"]:
            _, fast = self._read_with_debug_log(os.path.join(PLY_VARIANTS_DIR, name))
            self.assertEqual(len(fast), 0, name)

    # The new writer.

    def _write_and_read(self, flags : int, timestamp : int=0, cellsize : float=0) -> tuple[str, cwipc.cwipc_pointcloud_wrapper]:
        pc = cwipc.cwipc_from_points(PLY_VARIANT_POINTS, timestamp)
        if cellsize:
            pc._set_cellsize(cellsize) # type: ignore
        filename = os.path.join(TEST_OUTPUT_DIR, "test_ply_write_%d.ply" % flags)
        cwipc.cwipc_write(filename, pc, flags)
        return filename, cwipc.cwipc_read(filename, 0)

    def _header(self, filename : str) -> bytes:
        with open(filename, "rb") as f:
            data = f.read()
        return data[:data.index(b"end_header\n") + len(b"end_header\n")]

    def test_write_roundtrip(self):
        for flags in [0, cwipc.CWIPC_FLAGS_BINARY]:
            _, pc = self._write_and_read(flags)
            self.assertEqual(_point_tuples(pc), PLY_VARIANT_POINTS)

    def test_write_metadata_roundtrip(self):
        """Timestamp (milliseconds) and cellsize survive writing and reading"""
        for flags in [0, cwipc.CWIPC_FLAGS_BINARY]:
            _, pc = self._write_and_read(flags, PLY_VARIANT_TIMESTAMP_MS, PLY_VARIANT_CELLSIZE)
            self.assertEqual(pc.timestamp(), PLY_VARIANT_TIMESTAMP_MS)
            self.assertAlmostEqual(pc.cellsize(), PLY_VARIANT_CELLSIZE)

    def test_write_header(self):
        """The fourth byte is written as tile, with cwipc_metadata after the vertices and no camera element"""
        for flags in [0, cwipc.CWIPC_FLAGS_BINARY]:
            filename, _ = self._write_and_read(flags)
            header = self._header(filename)
            self.assertIn(b"property uchar tile\n", header)
            self.assertNotIn(b"alpha", header)
            self.assertNotIn(b"element camera", header)
            self.assertGreater(header.index(b"element cwipc_metadata"), header.index(b"element vertex"))

    def test_write_binary_layout(self):
        """Binary: header padded to 16 bytes, followed by the points in struct cwipc_point layout"""
        filename, _ = self._write_and_read(cwipc.CWIPC_FLAGS_BINARY)
        header = self._header(filename)
        self.assertEqual(len(header) % 16, 0)
        with open(filename, "rb") as f:
            f.seek(len(header))
            data = f.read(16 * len(PLY_VARIANT_POINTS))
        points = [struct.unpack("<fffBBBB", data[i:i+16]) for i in range(0, len(data), 16)]
        self.assertEqual(points, PLY_VARIANT_POINTS)

# GrayCounter detector (#411). The images in tests/fixtures/input/graycounter/ are crops around the
# LED strip from a real recording, expected.json there says what each one should give; see the
# README.md there.
GRAYCOUNTER_DIRNAME=os.path.join(TEST_FIXTURES_DIR, "input", "graycounter")

class TestGrayCounter(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        """cameras: per camera that locate() can find, the frames with their expected values, the clapboard
        frame, the strip-off frame (or None). positioned: per camera that locate() can't find yet, the
        expected values, all clapboard frames, the partial clapboard frames and the known LED positions."""
        import json
        import numpy as np
        with open(os.path.join(GRAYCOUNTER_DIRNAME, "expected.json")) as f:
            expected = json.load(f)
        cls.cameras = {
            serial : ({int(frame) : value for frame, value in camera["values"].items()}, camera["clapboard"], camera["strip_off"])
            for serial, camera in expected.items() if "positions" not in camera
        }
        cls.positioned = {
            name : ({int(frame) : value for frame, value in camera["values"].items()}, 
                    [camera["clapboard"]] + camera.get("more_clapboards", []), 
                    camera.get("partial_clapboards", []),
                    np.array(camera["positions"], dtype=np.float64))
            for name, camera in expected.items() if "positions" in camera
        }

    def _image(self, serial, frame):
        import cv2
        filename = os.path.join(GRAYCOUNTER_DIRNAME, f"{serial}-{frame:04d}.png")
        image = cv2.imread(filename)
        self.assertIsNotNone(image, f"cannot read {filename}")
        return image

    def _update(self, tracker, image, label, state, confidence, evidence, candidates=None, searched=False):
        """Feed one image to a tracker and check the result"""
        result = tracker.update(image)
        self.assertEqual(result.state, state, label)
        self.assertAlmostEqual(result.location_confidence, confidence, places=4, msg=label)
        self.assertEqual(result.evidence, evidence, label)
        self.assertEqual(result.searched, searched, label)
        if candidates is not None:
            self.assertEqual(result.reading.candidates, candidates, label)
        return result

    def test_gray_to_binary(self):
        """gray_to_binary() inverts the firmware's step ^ (step >> 1)"""
        import cwipc.sync
        for step in list(range(0, 1 << 16, 97)) + [(1 << 16) - 1]:
            self.assertEqual(cwipc.sync.gray_to_binary(step ^ (step >> 1)), step)

    def test_locate_and_read(self):
        """locate() and read() on single images, without a tracker"""
        import cwipc.sync
        for serial, (values, _, _) in self.cameras.items():
            for frame, value in values.items():
                image = self._image(serial, frame)
                location = cwipc.sync.locate(image)
                self.assertIsNotNone(location, f"{serial}-{frame}: strip not located")
                self.assertEqual(len(location.positions), cwipc.sync.GRAYCOUNTER_LED_COUNT)
                reading = cwipc.sync.read(image, location)
                self.assertFalse(reading.is_clapboard, f"{serial}-{frame}")
                self.assertGreaterEqual(reading.confidence, 0.9, f"{serial}-{frame}")
                self.assertEqual((reading.value_min, reading.value_max), (value, value), f"{serial}-{frame}")

    def test_tracker(self):
        """The tracker finds the strip, confirms it over plausible steps, reads the clapboard and the strip
        off, and when the strip moves, loses it and finds it nearby with the same orientation"""
        import numpy as np
        import cwipc.sync
        S, E = cwipc.sync.TrackerState, cwipc.sync.Evidence
        for serial, (values, clapboard, strip_off) in self.cameras.items():
            with cwipc.sync.GrayCounterTracker(background_search=False) as tracker:
                frames = list(values)
                # Located in the first frame; confirmed after four plausible steps (Tampere camera
                # 142422250195 has only three, and the clapboard confirms it)
                levels = [0.5550, 0.5995, 0.6396, 0.6756, 0.7080, 0.7372]
                for i, frame in enumerate(frames):
                    state = S.FOUND if levels[i] >= 0.7 else S.CHECKING
                    evidence = E.WEAK_FOR if i == 0 else E.STRONG_FOR
                    self._update(tracker, self._image(serial, frame), f"{serial}-{frame}", state, levels[i], evidence, [values[frame]], searched=(i == 0))
                confidence = levels[len(frames)]
                result = self._update(tracker, self._image(serial, clapboard), f"{serial}-{clapboard}", S.FOUND, confidence, E.STRONG_FOR)
                self.assertTrue(result.reading.is_clapboard, f"{serial}-{clapboard}")
                if strip_off is not None:
                    # No evidence: the location confidence stays
                    result = self._update(tracker, self._image(serial, strip_off), f"{serial}-{strip_off}", S.FOUND, confidence, E.NONE)
                    self.assertEqual(result.reading.problem, cwipc.sync.ReadingProblem.STRIP_OFF, f"{serial}-{strip_off}")
                # The strip moves 30 px: lost, then found by a nearby search, in the same orientation
                last = frames[-1]
                moved = np.roll(self._image(serial, last), 30, axis=1)
                # 141322251299 reads a value at the old location, but the lit LEDs aren't at peaks there;
                # 142422250195 sees no strip there at all, so it is lost sooner
                against = {"141322251299": (E.WEAK_AGAINST, [0.6498, 0.5798, 0.5239, 0.4791, 0.4433, 0.4146]),
                           "142422250195": (E.STRONG_AGAINST, [0.5664, 0.4531])}[serial]
                for confidence in against[1]:
                    self._update(tracker, moved, f"{serial}-{last} moved", S.FOUND, confidence, against[0])
                result = tracker.update(moved)
                self.assertTrue(result.searched, f"{serial}-{last} moved")
                self.assertEqual(result.state, S.CHECKING, f"{serial}-{last} moved")
                self.assertEqual(result.reading.candidates, [values[last]], f"{serial}-{last} moved")
                self.assertLess(np.abs(result.location.positions[0] - (np.array(self._first_location(serial, frames[0])[0]) + [30, 0])).max(), 1.0)
                # The same image again: plausible steps of 0, confirmed after four
                for i in range(3):
                    self._update(tracker, moved, f"{serial}-{last} moved", S.CHECKING, [0.5995, 0.6396, 0.6756][i], E.STRONG_FOR, [values[last]])
                self._update(tracker, moved, f"{serial}-{last} moved", S.FOUND, 0.7080, E.STRONG_FOR, [values[last]])

    def _first_location(self, serial, frame):
        """The LED positions where a new tracker locates the strip in this frame"""
        import cwipc.sync
        with cwipc.sync.GrayCounterTracker(background_search=False) as tracker:
            return tracker.update(self._image(serial, frame)).location.positions

    def test_tracker_clapboard_only(self):
        """On a camera that doesn't show unlit LEDs (Orbbec, #419) the tracker finds the strip in a
        clapboard frame"""
        import numpy as np
        import cwipc.sync
        S, E = cwipc.sync.TrackerState, cwipc.sync.Evidence
        for name, (values, clapboards, _, positions) in self.positioned.items():
            spacing = cwipc.sync.StripLocation(positions=positions).spacing
            with cwipc.sync.GrayCounterTracker(background_search=False) as tracker:
                result = self._update(tracker, self._image(name, clapboards[0]), f"{name}-{clapboards[0]}", S.CHECKING, 0.5950, E.STRONG_FOR, searched=True)
                self.assertTrue(result.reading.is_clapboard)
                found = result.location.positions
                if np.abs(found[::-1] - positions).max() < np.abs(found - positions).max():
                    found = found[::-1]
                self.assertLess(np.abs(found - positions).max(), 0.5 * spacing, f"{name}-{clapboards[0]}")
                # The value frames aren't consecutive: no step to compare with, then an implausible one
                frames = list(values)
                self._update(tracker, self._image(name, frames[0]), f"{name}-{frames[0]}", S.CHECKING, 0.5955, E.WEAK_FOR)
                self._update(tracker, self._image(name, frames[1]), f"{name}-{frames[1]}", S.CHECKING, 0.5364, E.WEAK_AGAINST)

    def test_tracker_background(self):
        """With background_search the tracker doesn't wait for the search, and uses its result later"""
        import time
        import cwipc.sync
        serial, (values, _, _) = next(iter(self.cameras.items()))
        frame = list(values)[0]
        image = self._image(serial, frame)
        with cwipc.sync.GrayCounterTracker() as tracker:
            result = tracker.update(image)
            self.assertEqual(result.state, cwipc.sync.TrackerState.SEARCHING)
            self.assertIsNone(result.reading)
            deadline = time.time() + 30
            while not result.searched:
                self.assertLess(time.time(), deadline, "background search didn't finish")
                time.sleep(0.05)
                result = tracker.update(image)
            self.assertEqual(result.state, cwipc.sync.TrackerState.CHECKING)
            self.assertEqual(result.reading.candidates, [values[frame]])

    def test_read_at_known_location(self):
        """read() at known positions, for images in which locate() can't find the strip yet (Orbbec, #419):
        values, clapboards whose LEDs are saturated, and partial clapboards (no value)"""
        import cwipc.sync
        for name, (values, clapboards, partial_clapboards, positions) in self.positioned.items():
            location = cwipc.sync.StripLocation(positions=positions)
            for frame, value in values.items():
                reading = cwipc.sync.read(self._image(name, frame), location)
                self.assertFalse(reading.is_clapboard, f"{name}-{frame}")
                self.assertGreaterEqual(reading.confidence, 0.9, f"{name}-{frame}")
                self.assertEqual(reading.candidates, [value], f"{name}-{frame}")
                self.assertIsNone(reading.problem, f"{name}-{frame}")
            for frame in clapboards:
                reading = cwipc.sync.read(self._image(name, frame), location)
                self.assertTrue(reading.is_clapboard, f"{name}-{frame}")
                self.assertGreaterEqual(reading.confidence, 0.5, f"{name}-{frame}")
            for frame in partial_clapboards:
                reading = cwipc.sync.read(self._image(name, frame), location)
                self.assertTrue(reading.is_partial_clapboard, f"{name}-{frame}")
                self.assertFalse(reading.is_clapboard, f"{name}-{frame}")
                self.assertEqual(reading.candidates, [], f"{name}-{frame}")

    def test_locate_clapboard(self):
        """locate() finds the strip in clapboard frames of a camera that doesn't show unlit LEDs (Orbbec,
        #419), in either orientation (the tracker decides that from the readings)"""
        import numpy as np
        import cwipc.sync
        for name, (values, clapboards, _, positions) in self.positioned.items():
            spacing = cwipc.sync.StripLocation(positions=positions).spacing
            for frame in clapboards:
                location = cwipc.sync.locate(self._image(name, frame))
                self.assertIsNotNone(location, f"{name}-{frame}: strip not located")
                found = location.positions
                if np.abs(found[::-1] - positions).max() < np.abs(found - positions).max():
                    found = found[::-1].copy()
                # Within the tracker's agreement tolerance, and good enough to read the values
                self.assertLess(np.abs(found - positions).max(), 0.5 * spacing, f"{name}-{frame}")
                for value_frame, value in values.items():
                    reading = cwipc.sync.read(self._image(name, value_frame), cwipc.sync.StripLocation(positions=found))
                    self.assertEqual(reading.candidates, [value], f"{name}-{value_frame} at the location from {frame}")

    def test_problems(self):
        """read() says why it gives no value: too dark, or the strip not at the location (#419)"""
        import numpy as np
        import cwipc.sync
        for name, (values, _, _, positions) in self.positioned.items():
            frame = list(values)[0]
            image = self._image(name, frame)
            location = cwipc.sync.StripLocation(positions=positions)
            dark = (image * 0.05).astype(np.uint8)
            self.assertEqual(cwipc.sync.read(dark, location).problem, cwipc.sync.ReadingProblem.TOO_DARK, f"{name}-{frame} darkened")
            beside = cwipc.sync.StripLocation(positions=positions + [25, 0])
            self.assertEqual(cwipc.sync.read(image, beside).problem, cwipc.sync.ReadingProblem.STRIP_NOT_SEEN, f"{name}-{frame} beside the strip")
            outside = cwipc.sync.StripLocation(positions=positions + [1000, 0])
            self.assertEqual(cwipc.sync.read(image, outside).problem, cwipc.sync.ReadingProblem.STRIP_NOT_SEEN, f"{name}-{frame} outside the image")

    def test_tracker_step_time(self):
        """With image times a step is judged by the time between the images: 7 steps in 1 ms isn't
        plausible, in 4/30 s it is (the Tampere camera's counter: about 2 steps per frame at 30 fps)"""
        import cwipc.sync
        S, E = cwipc.sync.TrackerState, cwipc.sync.Evidence
        serial = "141322251299"
        first, last = self._image(serial, 250), self._image(serial, 254)     # values 114 and 121
        for later, evidence, confidence in ((0.001, E.WEAK_AGAINST, 0.5040), (4 / 30, E.STRONG_FOR, 0.5995), (None, E.STRONG_FOR, 0.5995)):
            with cwipc.sync.GrayCounterTracker(background_search=False) as tracker:
                label = f"{serial}-254 at {later} s"
                result = tracker.update(first, None if later is None else 0.0)
                self.assertEqual(result.reading.candidates, [114], label)
                result = tracker.update(last, later)
                self.assertEqual(result.state, S.CHECKING, label)
                self.assertEqual(result.reading.candidates, [121], label)
                self.assertEqual(result.evidence, evidence, label)
                self.assertAlmostEqual(result.location_confidence, confidence, places=4, msg=label)

    def test_tracker_checking_limit(self):
        """A location whose evidence balances out (alternating plausible and implausible steps) isn't checked
        forever: after max_checking_frames images it is dropped and searched again"""
        import cwipc.sync
        S, E = cwipc.sync.TrackerState, cwipc.sync.Evidence
        serial = "141322251299"
        images = [self._image(serial, 250), self._image(serial, 254)]     # values 114 and 121, alternating
        with cwipc.sync.GrayCounterTracker(background_search=False) as tracker:
            for i in range(29):
                result = tracker.update(images[i % 2])
                self.assertEqual(result.state, S.CHECKING, f"image {i}")
                self.assertEqual(result.searched, i == 0, f"image {i}")
            self.assertAlmostEqual(result.location_confidence, 0.5006, places=4)
            self.assertEqual(result.evidence, E.WEAK_AGAINST)
            # The 30th image: dropped, searched again in the same image, a new location to check
            self._update(tracker, images[29 % 2], "image 29", S.CHECKING, 0.5550, E.WEAK_FOR, [121], searched=True)

    def test_timestamp_offset_meter(self):
        """TimestampOffsetMeter: frame offset bounds from the step origin bounds and the step, their
        intersection, nothing before 10 device readings, and a location that reads the counter at half
        speed (one LED off, #413) becomes suspect after 3 implausible offsets, until the tracker has a new
        location"""
        import cwipc.sync
        S, E = cwipc.sync.TrackerState, cwipc.sync.Evidence
        step = 1 / 60

        class FakeDevice(cwipc.sync.GrayCounterDevice):
            """Step 0 started between host time 999.990 and 1000.000 s (a 10 ms round trip), 60 steps/s"""
            def __init__(self, readings):
                self.readings = [cwipc.sync.DeviceReading(step=0, ms_since_step=0, ms_since_clapboard_start=None, ms_since_clapboard_end=None,
                                                          target_fps=30, received=1000.0, round_trip=0.010)] * readings
                self._lock = __import__("threading").Lock()

        def result(value, searched=False):
            reading = cwipc.sync.Reading(value_min=value, value_max=value, candidates=[value], uncertain_bits=0, is_clapboard=False, confidence=1.0)
            return cwipc.sync.TrackerResult(state=S.FOUND, location_confidence=0.9, reading=reading, location=None, evidence=E.STRONG_FOR, searched=searched)

        def check(bounds, lower, upper):
            self.assertAlmostEqual(bounds.lower, lower, places=6)
            self.assertAlmostEqual(bounds.upper, upper, places=6)

        # Too few device readings: nothing measured
        meter = cwipc.sync.TimestampOffsetMeter(FakeDevice(readings=9))
        self.assertEqual(meter.update(1010.0, result(600)), {})
        meter = cwipc.sync.TimestampOffsetMeter(FakeDevice(readings=10))
        # Step 600 shown from (999.990..1000.000) + 10 s for one step: captured between 1009.990 and 1010.0167
        check(meter.update(1010.010, result(600))["frame"], 0.010 - step, 0.020)
        shown = 1000.0 + 604 * step
        check(meter.update(1010.075, result(604))["frame"], 1010.075 - shown - step, 1010.075 - shown + 0.010)
        # Half speed (one LED off): value 300 at 1010 s is 5 s off: left out, suspect after 3 in a row
        for i in range(3):
            self.assertFalse(meter.suspect, f"implausible {i}")
            self.assertEqual(meter.update(1010.0 + i / 15, result(300 + 2 * i)), {})
        self.assertTrue(meter.suspect)
        self.assertEqual(meter.implausible, 3)
        self.assertAlmostEqual(meter.last_implausible, 1010.0 + 2 / 15 - (1000.0 + 304 * step) + (0.010 - step) / 2, places=6)
        # While suspect, even a matching value isn't measured; a new location clears it
        self.assertEqual(meter.update(1011.0, result(660)), {})
        check(meter.update(1011.0, result(660, searched=True))["frame"], -step, 0.010)
        self.assertFalse(meter.suspect)
        stats = meter.statistics()["frame"]
        self.assertEqual(stats.count, 3)
        check(stats.intersection, 0.010 - step, 0.010)
        self.assertTrue(stats.consistent)

    def test_strip_view(self):
        """make_strip_view() at a known location (#430): status line, LED kinds from the value's Gray code,
        sizes of the box, loupe and ideal strip; a clapboard; no location; and the cwipc view compositor"""
        import cwipc.sync
        S, E, K = cwipc.sync.TrackerState, cwipc.sync.Evidence, cwipc.sync.LedKind
        values, clapboards, _, positions = self.positioned["orbbec-day"]
        location = cwipc.sync.StripLocation(positions=positions)
        image = self._image("orbbec-day", 53)
        reading = cwipc.sync.read(image, location)
        result = cwipc.sync.TrackerResult(state=S.FOUND, location_confidence=0.9, reading=reading, location=location, evidence=E.STRONG_FOR)
        view = cwipc.sync.make_strip_view(image, result, ["extra"])
        self.assertEqual(view.status_lines, ["found-graycounter-strip (0.90): 8698", "extra"])
        gray = 8698 ^ (8698 >> 1)
        expected = [K.RED_END] + [K.ON if gray & (1 << bit) else K.OFF for bit in range(16)] + [K.BLUE_END]
        self.assertEqual([led.kind for led in view.leds], expected)
        self.assertEqual(view.box.shape, (4, 2))
        self.assertEqual(view.loupe.shape, (72, 432, 3))
        self.assertEqual(view.ideal.shape, (24, 432, 3))
        self.assertEqual(cwipc.sync.compose_strip_view(image, view).shape, image.shape)
        # A clapboard: all data LEDs clapboard
        clapboard = cwipc.sync.read(self._image("orbbec-day", clapboards[0]), location)
        result = cwipc.sync.TrackerResult(state=S.FOUND, location_confidence=0.9, reading=clapboard, location=location, evidence=E.NONE)
        kinds = [led.kind for led in cwipc.sync.make_strip_view(image, result).leds]
        self.assertEqual(kinds, [K.RED_END] + [K.CLAPBOARD] * 16 + [K.BLUE_END])
        # No location: status only
        result = cwipc.sync.TrackerResult(state=S.SEARCHING, location_confidence=0, reading=None, location=None, evidence=E.NONE)
        view = cwipc.sync.make_strip_view(image, result)
        self.assertEqual(view.status_lines, ["searching-graycounter-strip (0.00)"])
        self.assertIsNone(view.box)
        self.assertIsNone(view.loupe)
        self.assertEqual(view.leds, [])
        self.assertEqual(cwipc.sync.compose_strip_view(image, view).shape, image.shape)

    def test_search_report(self):
        """locate() with a search report (#430): the same location, the report's best strip is that
        location, and the tracker passes the report on, also in the strip view while not found"""
        import numpy as np
        import cwipc.sync
        serial = sorted(self.cameras)[0]
        values, _, _ = self.cameras[serial]
        image = self._image(serial, min(values))
        report = cwipc.sync.SearchReport()
        location = cwipc.sync.locate(image, report=report)
        np.testing.assert_array_equal(location.positions, cwipc.sync.locate(image).positions)
        best = [c for c in report.candidates if c.reason == "best"]
        self.assertEqual(len(best), 1)
        self.assertEqual(best[0].kind, "traced strip")
        # locate() may reverse the strip afterwards for its orientation
        self.assertIn(True, [np.array_equal(best[0].positions, p) for p in (location.positions, location.positions[::-1])])
        self.assertGreater(len(report.spots), 0)
        with cwipc.sync.GrayCounterTracker(background_search=False) as tracker:
            result = tracker.update(image)
        self.assertEqual(result.state, cwipc.sync.TrackerState.CHECKING)
        self.assertIs(result.search_report, tracker.search_report)
        view = cwipc.sync.make_strip_view(image, result)
        self.assertEqual(len(view.candidates), len(result.search_report.candidates))
        self.assertEqual(view.status_lines[1], f"last search: {len(result.search_report.spots)} spots")
        # Background search: the first update() has no report yet, refresh() gives that image's search
        with cwipc.sync.GrayCounterTracker() as tracker:
            result = tracker.update(image)
            self.assertEqual(result.state, cwipc.sync.TrackerState.SEARCHING)
            self.assertIsNone(result.search_report)
            tracker._future.result()
            result = tracker.refresh()
            self.assertEqual(result.state, cwipc.sync.TrackerState.CHECKING)
            self.assertTrue(result.searched)
            np.testing.assert_array_equal(np.sort(result.location.positions, axis=0), np.sort(location.positions, axis=0))
            self.assertEqual(len(result.search_report.candidates), len(report.candidates))
            self.assertIsNone(tracker.refresh())

    def test_tracker_without_strip(self):
        """Images without a strip: the tracker keeps searching, and gives no reading"""
        import numpy as np
        import cwipc.sync
        with cwipc.sync.GrayCounterTracker(background_search=False) as tracker:
            for _ in range(5):
                result = tracker.update(np.zeros((120, 160, 3), dtype=np.uint8))
                self.assertEqual(result.state, cwipc.sync.TrackerState.SEARCHING)
                self.assertEqual(result.location_confidence, 0)
                self.assertIsNone(result.reading)
                self.assertIsNone(result.location)

if __name__ == '__main__':
    unittest.main()

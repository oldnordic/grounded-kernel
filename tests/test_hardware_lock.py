import unittest
import tempfile
import time
from pathlib import Path
from grounded_kernel.hardware_lock import HardwareLock

class TestHardwareLock(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.lock_file = str(Path(self.tmpdir.name) / "test.lock")

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_acquire_and_release(self):
        lock = HardwareLock(self.lock_file, timeout_seconds=2)
        with lock.acquire():
            self.assertTrue(lock.is_locked)
        self.assertFalse(lock.is_locked)

    def test_lock_contention_timeout(self):
        lock1 = HardwareLock(self.lock_file, timeout_seconds=1)
        lock2 = HardwareLock(self.lock_file, timeout_seconds=0.2)

        with lock1.acquire():
            # Second lock attempt must fail with TimeoutError
            with self.assertRaises(TimeoutError):
                with lock2.acquire():
                    pass

if __name__ == "__main__":
    unittest.main()

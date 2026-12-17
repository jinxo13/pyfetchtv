import logging
import os
import time
import unittest
from os.path import join, dirname

from pyfetchtv.api.fetchtv import FetchTV


@unittest.skipUnless(os.getenv("FETCHTV_LIVE_TESTS") == "1", "Live FetchTV tests disabled")
class TestFetchTV(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # python-dotenv is only needed for the live tests (pip install .[test])
        try:
            from dotenv import load_dotenv
        except ImportError:
            raise unittest.SkipTest("python-dotenv is not installed, run: pip install .[test]")
        # Real environment variables win, then the repository root .env, then pyfetchtv/tests/.env
        tests_dir = dirname(__file__)
        for folder in (join(tests_dir, os.pardir, os.pardir), tests_dir):
            load_dotenv(join(folder, '.env'))
        # Only configure logging when the live tests really run, not on import
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s.%(msecs)03d %(levelname)s %(module)s - %(funcName)s: %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )

    def login(self, fetchtv):
        code, pin = os.environ.get('ACTIVATION_CODE'), os.environ.get('PIN')
        self.assertTrue(code and pin, "ACTIVATION_CODE and PIN are not set (environment or pyfetchtv/tests/.env)")
        self.assertTrue(fetchtv.login(code, pin), f"login failed: {fetchtv.login_error}")

    @staticmethod
    def wait_for(condition, seconds=30):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if condition():
                return True
            time.sleep(0.5)
        return False

    def test_login(self):
        with FetchTV() as fetchtv:
            self.assertFalse(fetchtv.is_connected)
            self.assertFalse(fetchtv.login("123", "123"))
            self.assertFalse(fetchtv.is_connected)

            self.login(fetchtv)
            self.assertTrue(fetchtv.is_connected)
            # Read-only checks against whatever boxes the account has
            self.assertTrue(self.wait_for(fetchtv.get_boxes), "no boxes found")

    def test_epg(self):
        with FetchTV() as fetchtv:
            self.login(fetchtv)
            self.assertTrue(self.wait_for(fetchtv.get_epg), "the guide was not loaded")
            fetchtv.find_program('news')

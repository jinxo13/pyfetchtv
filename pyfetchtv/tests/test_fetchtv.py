import logging
import os
import time
import unittest
from os.path import join, dirname

from dotenv import load_dotenv

from pyfetchtv.api.fetchtv import FetchTV


@unittest.skipUnless(os.getenv("FETCHTV_LIVE_TESTS") == "1", "Live FetchTV tests disabled")
class TestFetchTV(unittest.TestCase):
    dotenv_path = join(dirname(__file__), '.env')
    load_dotenv(dotenv_path)

    @classmethod
    def setUpClass(cls):
        # Only configure logging when the live tests really run, not on import
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s.%(msecs)03d %(levelname)s %(module)s - %(funcName)s: %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )

    def test_login(self):
        fetchtv = FetchTV()
        try:
            self.assertFalse(fetchtv.is_connected)
            self.assertFalse(fetchtv.login("123", "123"))
            self.assertFalse(fetchtv.is_connected)

            self.assertTrue(fetchtv.login(os.environ.get('ACTIVATION_CODE'), os.environ.get('PIN')))
            self.assertTrue(fetchtv.is_connected)
            time.sleep(10)

            # Read-only checks against whatever boxes the account has
            self.assertTrue(fetchtv.get_boxes(), "no boxes found")
            self.assertTrue(fetchtv.get_epg())
            fetchtv.find_program('news')
            time.sleep(1)

        finally:
            fetchtv.close()

    def test_epg(self):
        fetchtv = FetchTV()
        try:
            fetchtv.login(os.environ.get('ACTIVATION_CODE'), os.environ.get('PIN'))
            time.sleep(10)

            self.assertTrue(fetchtv.get_epg())

        finally:
            fetchtv.close()

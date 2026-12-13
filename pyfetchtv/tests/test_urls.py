import unittest
from urllib.parse import urlsplit

from pyfetchtv.api.const import urls


class TestUrls(unittest.TestCase):
    def test_api_paths(self):
        for url in (urls.URL_AUTHENTICATE, urls.URL_EPG, urls.URL_EPG_CHANNELS, urls.URL_CATALOGUE):
            with self.subTest(url=url):
                self.assertNotIn('//', urlsplit(url).path)

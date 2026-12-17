import re
import unittest
from pathlib import Path
from datetime import datetime

from pyfetchtv import _version


class VersionTests(unittest.TestCase):
    def test_version_and_release_date_are_well_formed(self):
        self.assertRegex(_version.__version__, r"^\d+\.\d+\.\d+$")
        self.assertRegex(_version.__releasedate__, r"^\d{8}$")
        datetime.strptime(_version.__releasedate__, "%Y%m%d")

    def test_version_is_what_the_package_is_built_with(self):
        # pyproject.toml reads the version from pyfetchtv._version
        text = (Path(__file__).resolve().parents[2] / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('version = {attr = "pyfetchtv._version.__version__"}', text)
        self.assertIsNone(re.search(r'^version\s*=\s*"', text, re.M))

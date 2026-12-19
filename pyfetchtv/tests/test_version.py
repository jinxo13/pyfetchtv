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

    def test_version_is_the_newest_release_in_the_changelog(self):
        # a release bumps _version and names its CHANGELOG section after it ('## 0.7.0 (2026-12-19)')
        text = (Path(__file__).resolve().parents[2] / "CHANGELOG.md").read_text(encoding="utf-8")
        newest = re.search(r"^## (\d+\.\d+\.\d+) \((\d{4})-(\d{2})-(\d{2})\)", text, re.M)
        self.assertIsNotNone(newest)
        self.assertEqual(newest.group(1), _version.__version__)
        self.assertEqual("".join(newest.group(2, 3, 4)), _version.__releasedate__)

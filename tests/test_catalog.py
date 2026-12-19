import subprocess
import sys
import unittest
from pathlib import Path


class CatalogTest(unittest.TestCase):
    def test_catalogue_matches_real_components(self):
        script = Path(__file__).resolve().parents[1] / "tools" / "catalog.py"
        result = subprocess.run([sys.executable, str(script), "--check"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

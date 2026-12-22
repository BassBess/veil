from contextlib import redirect_stderr
from importlib.metadata import PackageNotFoundError
from io import StringIO
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


CHECK = Path(__file__).resolve().parents[3] / "scripts/setup/check-runtime-pins.py"


class RuntimePinTests(unittest.TestCase):
    def run_check(self, version, optional_backend=False, platform="win-amd64"):
        with TemporaryDirectory() as directory:
            lock = Path(directory) / "fixture.lock"
            lock.write_text("# Fixture pin\nfictional-package==1.2.3 --hash=sha256:fixture\n", encoding="utf-8")
            main = run_path(str(CHECK))["main"]
            with patch.dict(main.__globals__, {
                "version": version,
                "get_platform": lambda: platform,
                "find_spec": lambda name: object() if optional_backend and name == "pymupdf" else None,
            }), redirect_stderr(StringIO()) as messages:
                return main(lock), messages.getvalue()

    def test_exact_installed_version(self):
        self.assertEqual(self.run_check(lambda _: "1.2.3"), (0, ""))

    def test_different_or_missing_version(self):
        def missing(name):
            raise PackageNotFoundError(name)

        for version, expected in [(lambda _: "1.2.2", "1.2.2"), (missing, "missing")]:
            with self.subTest(expected=expected):
                status, message = self.run_check(version)
                self.assertEqual(status, 1)
                self.assertIn(expected, message)

    def test_optional_backend_rejected_before_packaging(self):
        status, message = self.run_check(lambda _: "1.2.3", optional_backend=True)
        self.assertEqual(status, 1)
        self.assertIn("PyMuPDF", message)

    def test_mismatched_architecture_is_rejected(self):
        status, message = self.run_check(lambda _: "1.2.3", platform="win-arm64")
        self.assertEqual(status, 1)
        self.assertIn("x64", message)

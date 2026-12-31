"""Check the pinned NSIS digest transform with synthetic unsigned payload bytes."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class NsisPayloadTests(unittest.TestCase):
    def run_digest(self, data):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            # The stale name is deliberately present. Only the named input is read.
            (target / "Veil.exe").write_bytes(b"old payload")
            app = target / "app.exe"
            if data is not None:
                app.write_bytes(data)
            return subprocess.run(
                [sys.executable, str(Path(__file__).with_name("windows") / "nsis-payload.py"), str(app)],
                capture_output=True, text=True, check=False,
            )

    def test_known_bundle_marker_changes_only_its_own_bytes(self):
        expected = b"MZ\0__TAURI_BUNDLE_TYPE_VAR_NSS\xafTail"
        result = self.run_digest(b"MZ\0__TAURI_BUNDLE_TYPE_VAR_UNK\xafTail")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), hashlib.sha256(expected).hexdigest())
        modified = self.run_digest(b"MZ\0__TAURI_BUNDLE_TYPE_VAR_UNK\xafTale")
        self.assertEqual(modified.returncode, 0, modified.stderr)
        self.assertNotEqual(modified.stdout, result.stdout)

    def test_missing_duplicate_and_already_patched_inputs_fail(self):
        marker = b"__TAURI_BUNDLE_TYPE_VAR_UNK"
        for data in (None, b"MZ", b"MZ" + marker * 2, b"MZ__TAURI_BUNDLE_TYPE_VAR_NSS"):
            with self.subTest(data=data):
                result = self.run_digest(data)
                self.assertEqual(result.returncode, 1)
                self.assertFalse(result.stdout)
                self.assertTrue(result.stderr)


if __name__ == "__main__":
    unittest.main()

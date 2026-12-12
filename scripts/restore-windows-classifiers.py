"""Check the packaged classifiers against both the checkout and the engine pins."""
import hashlib
from pathlib import Path
import subprocess
import sys

from veil_engine import contextual, learned_fusion


for classifier in (contextual, learned_fusion):
    path = classifier.ARTIFACT
    original = subprocess.check_output(["git", "show", f"HEAD:engines/python/veil_engine/{path.name}"])
    if hashlib.sha256(original).hexdigest() != classifier.DIGEST:
        sys.exit(f"Classifier source does not match the runtime digest: {path.name}")
    if path.read_bytes() != original:
        sys.exit(f"Packaged classifier changed during checkout or staging: {path.name}")
    print(f"Verified {path.name}: {classifier.DIGEST}")

import sys
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_DIR.parent
FAKE_DIR = TESTS_DIR / 'fake'

for path in (str(REPO_ROOT), str(TESTS_DIR)):
    if path not in sys.path:
        sys.path.append(path)
if str(FAKE_DIR) not in sys.path:
    sys.path.insert(0, str(FAKE_DIR))

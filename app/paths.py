"""Where the project lives on disk.

Every DATA file — the database, the item catalog, the investments workbook, the
pattern archive, the web assets — is anchored to the PROJECT ROOT, never to the
folder a module happens to sit in. Modules moved into app/ would otherwise
resolve os.path.dirname(__file__) to app/ and quietly build a second, empty
cs2tracker.db there, stranding the real one.

Code lives in app/ and tools/. Data lives at the root and in data/.
"""
import os

# app/paths.py -> app/ -> project root
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def rooted(*parts):
    """Absolute path to something in the project root."""
    return os.path.join(ROOT, *parts)

"""core/vault.py -- the merged app's ONE encrypted key store, under the API
this app's old secrets module had (ensure, private, read_json, write_json).

The store itself is app/keystore.py (DPAPI-encrypted on Windows, owner-only
everywhere; spec .scratch/portfolio-merge Q22/Q31). Steam sign-in tokens,
cookies, marketplace keys and the Steam Web API key all live there, shared
with the tracker (its CSFloat and Steam Web API keys are the same entries).
"""
import os
import sys

_APP = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'app')
if _APP not in sys.path:
    sys.path.append(_APP)

from keystore import encrypted, ensure, folder, private, read_json, write_json  # noqa: E402,F401

"""Keep Python from writing bytecode caches during the tests.

Several tests compare folder listings; a stray __pycache__ left by an earlier
test (or a subprocess it starts) must not change them, whatever the test order.
"""

import os
import sys

sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"

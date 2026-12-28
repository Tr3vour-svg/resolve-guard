"""MCP servers talk over stdout, so anything else printed there breaks the connection."""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager


@contextmanager
def stdout_to_stderr():
    """Native libraries can print at the file-descriptor level, so redirect fd 1 while loading."""
    sys.stdout.flush()
    saved = os.dup(1)
    os.dup2(2, 1)
    try:
        yield
    finally:
        sys.stdout.flush()
        os.dup2(saved, 1)
        os.close(saved)

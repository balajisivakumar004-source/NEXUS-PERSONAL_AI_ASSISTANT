"""NEXUS Server Package.

Re-exports server module attributes so both `import server` and `from server import server`
work seamlessly across tests and entry points.
"""
import os
import sys

try:
    from server.server import *
except ImportError:
    try:
        from .server import *
    except ImportError:
        pass

"""Grounded Kernel Harness (GKH).

Public API: connect() -> Kernel, plus the response/receipt types for
callers that need to pass receipts to k.rerun().
"""

from .errors import KernelError, UnknownVerbError
from .kernel import VERBS, Kernel, connect
from .plugins import PluginManager
from .receipts import CommandReceipt
from .responses import Provenance, Response

__version__ = "0.2.0"
__all__ = [
    "connect",
    "Kernel",
    "VERBS",
    "PluginManager",
    "Response",
    "Provenance",
    "CommandReceipt",
    "KernelError",
    "UnknownVerbError",
    "__version__",
]

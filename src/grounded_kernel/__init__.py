"""Grounded Kernel Harness (GKH).

Public API: connect() -> Kernel, plus the response/receipt types for
callers that need to pass receipts to k.rerun().
"""

from .errors import KernelError, UnknownVerbError
from .kernel import VERBS, Kernel, connect
from .plugins import PluginManager
from .receipts import CommandReceipt
from .responses import Provenance, Response
from .pipeline import HandoffManifest, run_gkh_pipeline
from .qa import QAResult, QAVerdict, run_qa_phase

__version__ = "0.3.0"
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
    "HandoffManifest",
    "run_gkh_pipeline",
    "run_qa_phase",
    "QAVerdict",
    "QAResult",
    "__version__",
]

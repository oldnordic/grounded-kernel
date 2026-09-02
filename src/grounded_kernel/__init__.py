"""Grounded Kernel Harness (GKH).

Public API: connect() -> Kernel, plus the response/receipt types for
callers that need to pass receipts to k.rerun().
"""

from .checkpoint import CheckpointError, CheckpointIncompatibleError, CheckpointManager, EpisodeCheckpoint
from .endpoint import ChatResult, Endpoint, HealthReport, ProbeResult, RouteError, Router
from .errors import KernelError, UnknownVerbError
from .kernel import VERBS, Kernel, connect
from .pipeline import HandoffManifest, run_gkh_pipeline
from .plugins import PluginManager
from .qa import QAResult, QAVerdict, run_qa_phase
from .queue import (
    PlanReceipt,
    TrackMetadata,
    compute_execution_order,
    format_queue_board,
    run_work_order_queue,
    scan_tracks,
)
from .receipts import CommandReceipt
from .registry import RepoRegistry, format_registry_report
from .responses import Provenance, Response

__version__ = "0.4.0"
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
    "Endpoint",
    "HealthReport",
    "ChatResult",
    "ProbeResult",
    "RouteError",
    "Router",
    "HandoffManifest",
    "EpisodeCheckpoint",
    "CheckpointManager",
    "CheckpointError",
    "CheckpointIncompatibleError",
    "run_gkh_pipeline",
    "run_qa_phase",
    "QAVerdict",
    "QAResult",
    "RepoRegistry",
    "format_registry_report",
    "TrackMetadata",
    "PlanReceipt",
    "compute_execution_order",
    "scan_tracks",
    "run_work_order_queue",
    "format_queue_board",
    "__version__",
]

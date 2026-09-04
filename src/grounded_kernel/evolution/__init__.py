"""Grounded Kernel Harness — Autonomous Self-Evolution Engine.

Combines reflective trajectory mining, abstract state invariant verification,
and Darwinian anti-cheat gating to evolve skills, plugins, and harness guidance.
"""

from .miner import TrajectoryMiner, TrajectoryStep, TrajectorySummary
from .invariants import StateInvariant, StateInvariantPredictor, InvariantCheckResult
from .mutator import ReflectiveMutator, MutationCandidate
from .fitness import MultiObjectiveFitness, FitnessScore
from .gate import EvolutionGate, GateVerdict
from .dream import DreamReport, MemoryDreamer
from .reviewer import ReviewerVerdict, review_candidate_artifacts
from .export import (
    CandidateTrainingRecord,
    CandidateTelemetry,
    GateVerdicts,
    SCHEMA_VERSION,
    export_campaign_training_data,
    extract_candidate_records,
    get_default_training_corpus_dir,
)

__all__ = [
    "TrajectoryMiner",
    "TrajectoryStep",
    "TrajectorySummary",
    "StateInvariant",
    "StateInvariantPredictor",
    "InvariantCheckResult",
    "ReflectiveMutator",
    "MutationCandidate",
    "MultiObjectiveFitness",
    "FitnessScore",
    "EvolutionGate",
    "GateVerdict",
    "DreamReport",
    "MemoryDreamer",
    "ReviewerVerdict",
    "review_candidate_artifacts",
    "CandidateTrainingRecord",
    "CandidateTelemetry",
    "GateVerdicts",
    "SCHEMA_VERSION",
    "export_campaign_training_data",
    "extract_candidate_records",
    "get_default_training_corpus_dir",
]


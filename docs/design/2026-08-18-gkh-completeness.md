# GKH Completeness Gap Analysis

## Executive Summary

This document analyzes the completeness gap between the Grounded Kernel Harness (GKH) and major agent harnesses in the market, identifying what GKH lacks to be a complete grounding harness while maintaining its core mission of verifiable execution.

## Existing GKH Capabilities

GKH currently implements several key components of a grounding harness:

1. **Verdict Ledger** (`src/grounded_kernel/ledger.py` lines 18-304): Hash-chained append-only ledger that tracks execution history and verdicts
2. **Deliverables Auditor** (`src/grounded_kernel/audit.py` lines 1-303): Deterministic floor that performs banned-pattern scanning, test re-execution, and claim verification
3. **Skill System** (`src/grounded_kernel/skills.py` lines 1-281): Model-written verbs system that allows for learning, verification, and execution of new skills
4. **Core Execution Verbs** (`src/grounded_kernel/kernel.py` lines 37-61): The 20+ core verbs that make up the kernel's execution layer

## Gap Analysis Table

| Capability | GKH | Codex | Pi | Kimi-code | Claude-code |
|------------|-----|-------|----|-----------|-------------|
| Agent Loop Management | ✗ | ✓ | ✓ | ✓ | ✓ |
| Session Persistence | ✗ | ✓ | ✓ | ✓ | ✓ |
| Context Budgeting | ✗ | ✓ | ✓ | ✓ | ✓ |
| Model Routing | ✗ [ASSUMED] | ✓ | ✓ | ✓ | ✓ |
| Streaming | ✗ | ✓ | ✓ | ✓ | ✓ |
| Tool Protocol | ✓ | ✓ | ✓ | ✓ | ✓ |
| Subagent Dispatch | ✗ | ✓ | ✓ | ✓ | ✓ |
| Permissions System | ✓ [src/grounded_kernel/audit_security.py lines 22-28] | ✓ | ✓ | ✓ | ✓ |
| Plugin Ecosystem | ✗ | ✓ | ✓ | ✓ | ✓ |
| Error Recovery | ✓ [src/grounded_kernel/driver.py lines 160-191] | ✓ | ✓ | ✓ | ✓ |
| Observability | ✗ | ✓ | ✓ | ✓ | ✓ |

## Missing Capabilities

### Agent Loop Management
**GKH lacks:** A complete agent loop management system that orchestrates multiple verb invocations through a coherent execution flow.

**Reference implementations:**
- Codex: Implements a full agent loop that handles state management, decision making, and task execution *(ASSUMED — not locally verified)*
- Kimi-code: Has a sophisticated agent loop with memory management and state persistence *(ASSUMED — not locally verified)*
- Claude-code: Features a robust agent loop with decision-making and task orchestration *(ASSUMED — not locally verified)*

### Session Persistence
**GKH lacks:** Persistent session state that enables multi-turn interactions and long-term memory across tasks.

**Reference implementations:**
- Pi: Implements session management that maintains conversation state across multiple exchanges *(ASSUMED — not locally verified)*
- Claude-code: Has session persistence for multi-turn conversations *(ASSUMED — not locally verified)*

### Context Budgeting
**GKH lacks:** Context management that automatically handles token budgeting and truncation to optimize performance.

**Reference implementations:**
- Codex: Implements intelligent context budgeting that dynamically adjusts input size *(ASSUMED — not locally verified)*
- Kimi-code: Has sophisticated context management with token-aware truncation *(ASSUMED — not locally verified)*

### Model Routing
**GKH lacks:** A model routing system that selects appropriate models based on task requirements.

**Reference implementations:**
- Codex: Routes tasks to appropriate models based on complexity and requirements *(ASSUMED — not locally verified)*
- Pi: Implements model selection based on task characteristics *(ASSUMED — not locally verified)*

### Streaming
**GKH lacks:** Streaming responses that provide real-time feedback during long-running tasks.

**Reference implementations:**
- Codex: Provides streaming responses for long-running operations *(ASSUMED — not locally verified)*
- Claude-code: Implements streaming for real-time feedback *(ASSUMED — not locally verified)*

### Tool Protocol
**GKH has:** A standardized protocol for tool invocation and management - the verb contract is a tool protocol that includes receipts, schemas in flight, and other tool protocol elements.

**Reference implementations:**
- Kimi-code: Has a robust tool protocol with standardized interfaces *(ASSUMED — not locally verified)*
- Pi: Implements tool management with consistent protocols *(ASSUMED — not locally verified)*

### Subagent Dispatch
**GKH lacks:** Capabilities to dispatch subagents for complex tasks and manage their execution.

**Reference implementations:**
- Codex: Implements subagent dispatch with task delegation *(ASSUMED — not locally verified)*
- Claude-code: Has subagent management for complex workflows *(ASSUMED — not locally verified)*

### Permissions System
**GKH has:** A permissions system that controls access to different capabilities - the system is fail-closed with approvals, not absent.

**Reference implementations:**
- Pi: Implements granular permissions for different agent capabilities *(ASSUMED — not locally verified)*
- Kimi-code: Has role-based access control for different operations *(ASSUMED — not locally verified)*

### Plugin Ecosystem
**GKH lacks:** A plugin system that allows for extending capabilities without modifying core code.

**Reference implementations:**
- Codex: Has a plugin architecture that allows for capability extensions *(ASSUMED — not locally verified)*
- Claude-code: Implements plugin support for additional tools and capabilities *(ASSUMED — not locally verified)*

### Error Recovery
**GKH has:** Error recovery mechanisms that handle failures gracefully - the driver has retry/abort behavior.

**Reference implementations:**
- Kimi-code: Implements robust error recovery and retry mechanisms *(ASSUMED — not locally verified)*
- Pi: Has comprehensive error handling with automatic recovery *(ASSUMED — not locally verified)*

### Observability
**GKH lacks:** Comprehensive observability features that provide insights into execution behavior.

**Reference implementations:**
- Codex: Provides detailed logging and monitoring capabilities *(ASSUMED — not locally verified)*
- Claude-code: Has observability tools for tracking agent performance *(ASSUMED — not locally verified)*

## Minimal Additions Required

To become a complete grounding harness, GKH should add the following minimal capabilities:

1. **Agent Loop Management** (4-8 hours work) - Implement a complete agent loop that manages execution flow
2. **Session Persistence** (2-4 hours work) - Add session state management
3. **Context Budgeting** (2-3 hours work) - Implement token-aware context management
4. **Model Routing** (3-5 hours work) - Add model selection capabilities
5. **Streaming Support** (4-6 hours work) - Add streaming capabilities for real-time responses
6. **Tool Protocol** (3-5 hours work) - Implement standardized tool invocation protocol
7. **Subagent Dispatch** (4-6 hours work) - Add subagent management capabilities
8. **Permissions System** (3-4 hours work) - Implement role-based access controls
9. **Plugin Ecosystem** (5-8 hours work) - Add plugin architecture support
10. **Error Recovery** (3-5 hours work) - Implement automatic error handling and recovery

## What GKH Should NEVER Add

GKH should never add:
1. **LLM-based decision making** - This would violate the verifiable execution mission
2. **Non-deterministic behavior** - Any feature that introduces non-reproducible outputs
3. **Model-visible scoring systems** - Scoring and verdicts must remain invisible to the model to prevent reward hacking
4. **Complex rule-based interventions** - GKH's approach is deterministic, not heuristic-based

## Conclusion

GKH is a solid foundation for a verifiable execution harness with its existing ledger, audit, and skill systems. However, to be considered a complete grounding harness, it requires the integration of agent loop management, session persistence, and other standard harness capabilities while maintaining its core commitment to deterministic, verifiable execution.

The suggested minimal additions focus on enhancing the harness's completeness without compromising its fundamental design principles.
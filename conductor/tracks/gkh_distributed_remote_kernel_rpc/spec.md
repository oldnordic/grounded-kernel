# Track Specification: GKH Distributed Remote Kernel RPC & Worker Daemon

## 1. Overview
This track implements a lean, zero-dependency, production-grade distributed execution layer for GKH. It allows a master GKH instance (e.g. running on a desktop CPU controller) to drive remote worker nodes (e.g. Strix `192.168.1.206` with ROCm HIP GPU) over a fast HTTP/JSON-RPC protocol with full typed `Response` envelopes, tamper-evident `CommandReceipt` provenance, ephemeral worktree sandboxing, and GPU hardware lock discipline.

---

## 2. Functional Requirements

### FR1: Zero-Dependency Daemon (`src/grounded_kernel/daemon.py`)
- **Native HTTP/JSON-RPC Server**: Built entirely on standard library (`http.server.ThreadingHTTPServer` / `urllib.request`), requiring zero external web dependencies.
- **Typed Dispatch Engine**: Dispatches incoming requests to in-process `Kernel` methods with parameter validation and budget enforcement.
- **Authentication**: Enforces Bearer token verification via `Authorization: Bearer <secret>` header.
- **Path Sandboxing**: Rejects any path traversing outside the project root or active session worktree.

### FR2: Remote Kernel Proxy (`src/grounded_kernel/remote.py`)
- **Transparent Duck-Typing**: Implements the identical API surface as local `Kernel` (`k.exec`, `k.read`, `k.write`, `k.edit`, `k.patch`, `k.verify`, `k.search`, etc.).
- **Automatic Serialization & Provenance**: Serializes verb calls, sends HTTP keep-alive requests, and reconstructs typed `Response` objects containing verified remote `CommandReceipt` items.
- **Error Propagation**: Deserializes remote `KernelError` and exception traces into clean, structured local exceptions.

### FR3: Ephemeral Worktree Sandboxing (`src/grounded_kernel/worktree_manager.py`)
- **Isolated Worktrees**: Automatically provisions ephemeral git worktrees (`git worktree add <dir> <commit>`) per session/generation.
- **Guaranteed Cleanup**: Provides context managers (`with worktree(...)`) ensuring `git worktree remove --force` on completion or failure.
- **Stale Worktree Scavenger**: Cleans up abandoned or orphaned worktrees on daemon startup.

### FR4: Hardware Lock & GPU Mutex Leasing (`src/grounded_kernel/hardware_lock.py`)
- **Linux `flock` Coordination**: Wraps GPU-bound verbs (`k.verify()`, `k.bench()`) with `/tmp/gkh-gpu.lock` to guarantee unjittered benchmarks and prevent VRAM starvation.
- **Resource Constraints**: Enforces `-j 4` compilation bounds and `-- --test-threads=1` sequential test execution.

---

## 3. Non-Functional & Quality Standards
- **Zero Stubs / Zero Fakes**: Every function must be fully implemented, wired, and tested.
- **Fail-First TDD**: Unit tests in `tests/test_remote_rpc.py`, `tests/test_worktree_manager.py`, and `tests/test_hardware_lock.py`.
- **E2E Distributed Test**: Integration test in `tests/integration/test_distributed_daemon_e2e.py` testing live client-server communication over loopback.
- **Full Suite Invariant**: All 621+ tests must remain 100% green.

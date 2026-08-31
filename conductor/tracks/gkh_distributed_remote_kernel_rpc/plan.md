# Track Implementation Plan: GKH Distributed Remote Kernel RPC & Worker Daemon

## Phase 1: Fail-First Tests (TDD)
- [x] Task 1.1: Write fail-first tests in `tests/test_remote_rpc.py` testing daemon startup, JSON-RPC verb dispatch, auth validation, and `RemoteKernelProxy` response deserialization.
- [x] Task 1.2: Write fail-first tests in `tests/test_worktree_manager.py` testing ephemeral worktree provisioning, context manager cleanup, and stale worktree scavenging.
- [x] Task 1.3: Write fail-first tests in `tests/test_hardware_lock.py` testing Linux file-lock acquisition, timeout behavior, and concurrent GPU access gating.
- [x] Task 1.4: Run tests and confirm all fail (RED).

## Phase 2: Implement Ephemeral Worktrees & Hardware Mutex (FR3 & FR4)
- [x] Task 2.1: Implement `HardwareLock` and `gpu_lease` in `src/grounded_kernel/hardware_lock.py`.
- [x] Task 2.2: Implement `EphemeralWorktreeManager` in `src/grounded_kernel/worktree_manager.py`.
- [x] Task 2.3: Run `tests/test_hardware_lock.py` and `tests/test_worktree_manager.py` and confirm GREEN.

## Phase 3: Implement Daemon Server & RemoteKernel Proxy (FR1 & FR2)
- [x] Task 3.1: Implement `GKHServer` and JSON-RPC dispatch handler in `src/grounded_kernel/daemon.py`.
- [x] Task 3.2: Implement `RemoteKernelProxy` and update `connect()` in `src/grounded_kernel/remote.py` and `src/grounded_kernel/kernel.py`.
- [x] Task 3.3: Run `tests/test_remote_rpc.py` and confirm GREEN.

## Phase 4: Full E2E Integration & Regression Verification
- [x] Task 4.1: Write and run full loopback integration test in `tests/integration/test_distributed_daemon_e2e.py` testing end-to-end verb execution, worktree sandboxing, and receipt propagation.
- [x] Task 4.2: Wire `gkh daemon` CLI subcommand in `src/grounded_kernel/cli.py`.
- [x] Task 4.3: Run full regression test suite (`.venv/bin/pytest tests/`) and verify 100% green across all 625+ tests.

## Phase 5: Adversarial Audit & Documentation
- [x] Task 5.1: Execute adversarial review to verify zero stubs, call-graph reachability, and complete git receipts.
- [x] Task 5.2: Update `CHANGELOG.md`, `ARCHITECTURE.md`, and `API.md` with distributed RPC details.

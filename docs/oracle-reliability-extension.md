# NetSentinel: Reliability Engineering Extension

## Purpose
Extend the existing Linux network telemetry lab into a focused reliability-engineering portfolio project. The emphasis is failure detection, bounded recovery behaviour, fault injection, and measurable validation. This is a learning lab, not a production network controller or evidence of operating production-scale infrastructure.

## Existing foundation
The repository already contains a C11 NETLINK_ROUTE collector, JSON Lines transport over a local Unix socket, a FastAPI ingestion/query service, SQLite persistence, deterministic alerts, an isolated three-namespace Linux lab, controlled fault scripts, tests, and CI.

## New reliability primitives
- **Bounded retries:** exponential backoff, capped delay, optional jitter, configurable retryable exception types, and a finite attempt budget.
- **Circuit breaker:** closed/open/half-open state machine, failure threshold, recovery timeout, and a single half-open probe per process.
- **Deterministic tests:** injected clock and sleep functions make timing/state tests repeatable without real waiting.

## Safety and correctness
- Retry only operations safe to repeat. For state-changing operations, use idempotency keys and server-side deduplication before enabling retries.
- A process-local circuit breaker is not distributed consensus. Multiple replicas have independent state unless shared coordination is explicitly designed.
- Timeouts must be enforced at the network/client layer; a retry loop cannot safely interrupt an arbitrary blocking Python call.
- Keep namespace fault scripts confined to the disposable lab. Never inject faults into physical host interfaces or production networks.

## Validation
Run the focused tests with:
    python -m pip install pytest
    pytest -q tests/test_reliability_lab.py

Run existing backend and repository CI checks separately. The new tests cover retry bounds, exception propagation, circuit opening, rejection while open, half-open recovery, and successful reset.

## Next milestones
1. Route a lab API client through the retry policy and circuit breaker with integration tests.
2. Export retry counts, breaker transitions, request latency, and rejected-call counters as telemetry.
3. Add Locust load profiles and record p50/p95/p99 latency, throughput, and error rate under baseline and fault scenarios.
4. Define a recovery objective and compare measured recovery time against it.
5. Evaluate per-instance versus shared breaker state before any multi-replica deployment.
6. Add orchestration and infrastructure-as-code after single-node behaviour is measured.

## Oracle role alignment
This work demonstrates concepts relevant to reliability and infrastructure engineering: failure handling, retries, circuit breakers, observability foundations, controlled fault injection, and validation under failure. It does not by itself demonstrate production-scale distributed systems operation, OCI deployment, Kubernetes expertise, or multi-region failover.

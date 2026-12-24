"""Dependency-free retry and circuit-breaker primitives for a local lab."""
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum
import math
import random
import threading
import time
from typing import Callable, TypeVar

T = TypeVar("T")

class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"

class CircuitOpenError(RuntimeError):
    """Raised when a call is rejected while the circuit is open."""

@dataclass(frozen=True)
class RetryPolicy:
    """Bounded exponential-backoff retry policy with optional jitter."""
    max_attempts: int = 3
    base_delay_seconds: float = 0.05
    max_delay_seconds: float = 1.0
    jitter_ratio: float = 0.2

    def __post_init__(self) -> None:
        if isinstance(self.max_attempts, bool) or not isinstance(self.max_attempts, int):
            raise ValueError("max_attempts must be an integer")
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")

        for name, value in (
            ("base_delay_seconds", self.base_delay_seconds),
            ("max_delay_seconds", self.max_delay_seconds),
            ("jitter_ratio", self.jitter_ratio),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"{name} must be a finite number")

        if self.base_delay_seconds < 0 or self.max_delay_seconds < 0:
            raise ValueError("retry delays cannot be negative")
        if self.max_delay_seconds < self.base_delay_seconds:
            raise ValueError("max_delay_seconds must be >= base_delay_seconds")
        if not 0 <= self.jitter_ratio <= 1:
            raise ValueError("jitter_ratio must be between 0 and 1")

    def delay_for(self, failed_attempt: int, *, rng: random.Random | None = None) -> float:
        if failed_attempt < 1:
            raise ValueError("failed_attempt is 1-based")
        raw = min(self.base_delay_seconds * (2 ** (failed_attempt - 1)), self.max_delay_seconds)
        if self.jitter_ratio == 0 or raw == 0:
            return raw
        source = rng or random
        return max(0.0, raw * (1 + source.uniform(-self.jitter_ratio, self.jitter_ratio)))

    def run(self, operation: Callable[[], T], *, retry_on: tuple[type[BaseException], ...] = (Exception,), sleep: Callable[[float], None] = time.sleep, rng: random.Random | None = None) -> T:
        """Retry selected failures; only use with operations safe to repeat."""
        for attempt in range(1, self.max_attempts + 1):
            try:
                return operation()
            except retry_on:
                if attempt == self.max_attempts:
                    raise
                sleep(self.delay_for(attempt, rng=rng))
        raise AssertionError("unreachable")

class CircuitBreaker:
    """Thread-safe in-process breaker with a single half-open probe.

    Each process has independent state; this is not distributed coordination.
    """
    def __init__(self, failure_threshold: int = 3, recovery_timeout_seconds: float = 5.0, clock: Callable[[], float] = time.monotonic) -> None:
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be at least 1")
        if recovery_timeout_seconds < 0:
            raise ValueError("recovery_timeout_seconds cannot be negative")
        self.failure_threshold = failure_threshold
        self.recovery_timeout_seconds = recovery_timeout_seconds
        self._clock = clock
        self._state = CircuitState.CLOSED
        self._failures = 0
        self._opened_at: float | None = None
        self._probe_in_flight = False
        self._lock = threading.Lock()

    def _refresh_state(self) -> None:
        if self._state is CircuitState.OPEN and self._opened_at is not None and self._clock() - self._opened_at >= self.recovery_timeout_seconds:
            self._state = CircuitState.HALF_OPEN

    @property
    def state(self) -> CircuitState:
        with self._lock:
            self._refresh_state()
            return self._state

    def call(self, operation: Callable[[], T]) -> T:
        with self._lock:
            self._refresh_state()
            if self._state is CircuitState.OPEN:
                raise CircuitOpenError("circuit is open; request rejected")
            if self._state is CircuitState.HALF_OPEN:
                if self._probe_in_flight:
                    raise CircuitOpenError("half-open probe already in flight")
                self._probe_in_flight = True
        try:
            result = operation()
        except BaseException:
            with self._lock:
                self._failures += 1
                self._probe_in_flight = False
                if self._state is CircuitState.HALF_OPEN or self._failures >= self.failure_threshold:
                    self._state = CircuitState.OPEN
                    self._opened_at = self._clock()
            raise
        else:
            with self._lock:
                self._failures = 0
                self._probe_in_flight = False
                self._state = CircuitState.CLOSED
                self._opened_at = None
            return result

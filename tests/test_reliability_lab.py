import pytest
from reliability_lab.resilience import CircuitBreaker, CircuitOpenError, CircuitState, RetryPolicy


@pytest.mark.parametrize("value", [1.5, True, 0])
def test_retry_policy_rejects_invalid_attempt_counts(value):
    with pytest.raises(ValueError, match="max_attempts"):
        RetryPolicy(max_attempts=value)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"base_delay_seconds": float("nan")},
        {"max_delay_seconds": float("inf")},
        {"jitter_ratio": float("-inf")},
        {"base_delay_seconds": True},
    ],
)
def test_retry_policy_rejects_non_finite_or_boolean_numeric_settings(kwargs):
    with pytest.raises(ValueError, match="finite number"):
        RetryPolicy(**kwargs)


def test_retry_policy_accepts_valid_boundary_values():
    policy = RetryPolicy(max_attempts=1, base_delay_seconds=0, max_delay_seconds=0, jitter_ratio=1)
    assert policy.delay_for(1) == 0


def test_retry_policy_retries_then_returns_result():
    calls = 0
    delays = []
    def operation():
        nonlocal calls
        calls += 1
        if calls < 3:
            raise TimeoutError("temporary")
        return "ok"
    result = RetryPolicy(max_attempts=3, base_delay_seconds=0.1, max_delay_seconds=1, jitter_ratio=0).run(operation, sleep=delays.append)
    assert result == "ok"
    assert calls == 3
    assert delays == [0.1, 0.2]


def test_retry_policy_reraises_final_exception():
    with pytest.raises(TimeoutError, match="still down"):
        RetryPolicy(max_attempts=2, jitter_ratio=0).run(lambda: (_ for _ in ()).throw(TimeoutError("still down")), sleep=lambda _: None)


def test_retry_delay_is_capped():
    policy = RetryPolicy(max_attempts=4, base_delay_seconds=0.2, max_delay_seconds=0.5, jitter_ratio=0)
    assert [policy.delay_for(i) for i in range(1, 5)] == [0.2, 0.4, 0.5, 0.5]


def test_breaker_opens_and_rejects_calls():
    breaker = CircuitBreaker(failure_threshold=2, recovery_timeout_seconds=10)
    for _ in range(2):
        with pytest.raises(TimeoutError):
            breaker.call(lambda: (_ for _ in ()).throw(TimeoutError()))
    assert breaker.state is CircuitState.OPEN
    with pytest.raises(CircuitOpenError):
        breaker.call(lambda: "must not run")


def test_breaker_half_open_probe_recovers():
    now = [100.0]
    breaker = CircuitBreaker(failure_threshold=1, recovery_timeout_seconds=5, clock=lambda: now[0])
    with pytest.raises(TimeoutError):
        breaker.call(lambda: (_ for _ in ()).throw(TimeoutError()))
    assert breaker.state is CircuitState.OPEN
    now[0] += 5
    assert breaker.state is CircuitState.HALF_OPEN
    assert breaker.call(lambda: "recovered") == "recovered"
    assert breaker.state is CircuitState.CLOSED

"""Fail closed. Server opt-in and per-request consent are both required."""
import os
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from time import perf_counter


@dataclass
class RequestState:
    consent: bool
    attempts: int = 0
    extraction_ms: float = 0.0
    parse_ms: float = 0.0


_state: ContextVar[RequestState | None] = ContextVar("docket_request", default=None)


def cloud_available() -> bool:
    if os.getenv("DOCKET_PUBLIC_DEMO", "0").strip() == "1":
        return False
    return os.getenv("DOCKET_ALLOW_CLOUD", "").strip() == "1"


def cloud_authorized() -> bool:
    state = _state.get()
    return bool(state and state.consent and cloud_available())


@contextmanager
def request_scope(consent: bool = False):
    state = RequestState(consent)
    token = _state.set(state)
    try:
        yield state
    finally:
        state.consent = False
        _state.reset(token)


def provider_attempt() -> None:
    """Call immediately before each external SDK operation, including retries."""
    state = _state.get()
    if state is None or not cloud_authorized():
        raise PermissionError("External inference is disabled")
    state.attempts += 1


@contextmanager
def stage_timer(stage: str):
    state = _state.get()
    if state is None or os.getenv("DOCKET_PROFILE") != "1":
        yield
        return
    start = perf_counter()
    try:
        yield
    finally:
        elapsed = (perf_counter() - start) * 1000
        if stage == "parse":
            state.parse_ms += elapsed
        else:
            state.extraction_ms += elapsed

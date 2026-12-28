"""Bound local resource consumption. Invalid overrides fail at startup."""
import os
from urllib.parse import urlsplit

from app import config  # load the backend environment before reading overrides


def integer(name, default, minimum, maximum):
    value = os.getenv(name, str(default))
    if not value.isascii() or not value.isdigit() or len(value) > 9 or not minimum <= int(value) <= maximum:
        raise ValueError(f"Invalid {name}. Expected integer in [{minimum}, {maximum}].")
    return int(value)


UPLOAD = integer("DOCKET_UPLOAD_MB", 15, 1, 15) * 1024**2
CHARS = integer("DOCKET_MAX_CHARS", 2_000_000, 1000, 2_000_000)
PAGES = integer("DOCKET_MAX_PAGES", 500, 1, 1000)
CLAUSES = integer("DOCKET_MAX_CLAUSES", 3000, 1, 5000)
REVISIONS = integer("DOCKET_MAX_REVISIONS", 100, 1, 200)
TIMEOUT = integer("DOCKET_TIMEOUT_SECONDS", 120, 5, 300)
PRODUCTION = os.getenv("DOCKET_ENV", "local") == "production"
if os.getenv("DOCKET_ENV", "local") not in {"local", "production"}:
    raise ValueError("Invalid DOCKET_ENV")
if os.getenv("DOCKET_ALLOW_CLOUD", "0") not in {"0", "1"}:
    raise ValueError("Invalid DOCKET_ALLOW_CLOUD")
if config.EMBEDDING_BACKEND not in {"local", "off", "auto", "gemini"}:
    raise ValueError("Invalid DOCKET_EMBEDDING_BACKEND")

_DEFAULT = ",".join(f"http://{host}:{port}" for host in ("localhost","127.0.0.1") for port in (5173,5174,4173))
ORIGINS = [s.strip() for s in os.getenv("DOCKET_ORIGINS", "" if PRODUCTION else _DEFAULT).split(",")]
for origin in ORIGINS:
    try:
        url = urlsplit(origin)
        valid = (url.scheme in {"http", "https"} and url.hostname and not url.username and
                 not url.password and not url.path and not url.query and not url.fragment and
                 "*" not in origin and "@" not in origin and (url.port is None or url.port > 0) and
                 (url.scheme == "https" or url.hostname in {"localhost", "127.0.0.1", "::1"}))
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("Set DOCKET_ORIGINS to explicit HTTPS or loopback origins.")

"""DocGuard — local document red-line checker (no network, stdlib only)."""

__version__ = "0.1.0"

from .engine import (  # noqa: F401
    DocGuardError,
    Finding,
    Report,
    Rule,
    check_file,
    check_text,
    extract_text,
    load_packs,
)

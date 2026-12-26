"""Logging configuration with secret, API key, token, and connection-string redaction."""

from __future__ import annotations

import logging
import re

# PostgreSQL connection strings (with or without explicit SQLAlchemy driver suffix).
_CREDENTIAL_URL_RE = re.compile(
    r"(postgres(?:ql)?(?:\+\w+)?://[^:\s/@]+:)([^@\s]+)(@)",
    re.IGNORECASE,
)

# OpenAI-style secret keys (e.g. sk-..., sk-proj-..., sk-svcacct-...).
_OPENAI_KEY_RE = re.compile(r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{16,}\b")

# Authorization headers and Bearer tokens.
_BEARER_TOKEN_RE = re.compile(r"(\bBearer\s+)([A-Za-z0-9._~+/=-]+)", re.IGNORECASE)
_AUTH_HEADER_RE = re.compile(
    r"(\bAuthorization[\"']?\s*[:=]\s*[\"']?(?:Basic|Token|Bearer)\s+)([^\s,\"';}]+)",
    re.IGNORECASE,
)
_BASIC_AUTH_RE = re.compile(
    r"(\bAuthorization[\"']?\s*[:=]\s*[\"']?)(?!(?:Basic|Token|Bearer)\s)([^\s,\"';}]+)",
    re.IGNORECASE,
)

# Common credential key/value pairs in logs, query strings, or JSON snippets.
_CREDENTIAL_KV_RE = re.compile(
    r"((?:[\"']?)(?:password|passwd|pwd|api_key|apikey|openai_api_key|secret_key|"
    r"client_secret|access_token|refresh_token|confirmation_token|routing_api_key)"
    r"(?:[\"']?)\s*[:=]\s*(?:[\"']?))([^\s,\"';&}]+)",
    re.IGNORECASE,
)

_EXCEPTION_FORMATTER = logging.Formatter()


def redact_secrets(text: str) -> str:
    """Mask passwords, API keys, bearer tokens, and common secrets in log text."""
    redacted = _CREDENTIAL_URL_RE.sub(r"\1***\3", text)
    redacted = _OPENAI_KEY_RE.sub("sk-***", redacted)
    redacted = _AUTH_HEADER_RE.sub(r"\1***", redacted)
    redacted = _BEARER_TOKEN_RE.sub(r"\1***", redacted)
    redacted = _BASIC_AUTH_RE.sub(r"\1***", redacted)
    redacted = _CREDENTIAL_KV_RE.sub(r"\1***", redacted)
    return redacted


class SecretRedactingFilter(logging.Filter):
    """Logging filter that redacts secrets across formatted messages, args, and tracebacks."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            formatted = record.getMessage()
        except Exception:
            formatted = str(record.msg)
        record.msg = redact_secrets(formatted)
        record.args = None

        if record.exc_info:
            if record.exc_text is None:
                record.exc_text = _EXCEPTION_FORMATTER.formatException(record.exc_info)
            record.exc_text = redact_secrets(record.exc_text)
        elif record.exc_text:
            record.exc_text = redact_secrets(record.exc_text)
        return True


def configure_logging(level: str = "INFO") -> None:
    """Configure application logging with secret redaction."""
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(
            level=getattr(logging, level.upper(), logging.INFO),
            format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        )
    else:
        root.setLevel(getattr(logging, level.upper(), logging.INFO))

    redactor = SecretRedactingFilter()
    for handler in root.handlers:
        handler.addFilter(redactor)

"""J2 / E6: a read-only get_invoice tool, written to be safe when a model drives it.

The model supplies exactly one value: invoice_id. Everything else that decides
who is asking and what they may see comes from the tool server, which builds
CallerContext from a token it has verified itself.

Upstream placement (sample-agentic-platform @ d94cc2f): a new
src/agentic_platform/mcp_server/billing_mcp_server/server.py next to
bedrock_kb_mcp_server. Unlike agent/jira_agent/jira_agent.py, which starts its
MCP server over stdio and passes it **os.environ, this server would run over
HTTP behind the same token verification as the agent server
(core/middleware/auth/token_verifier.py), so the user's identity reaches the tool
and the agent's environment does not.

Standard library only. The HTTP call goes through an injected `transport` so the
tests never touch a network.
"""
from dataclasses import dataclass
import json
import logging
import re
import time
from typing import Callable, Mapping, Protocol
from urllib import error, request
from urllib.parse import quote, urlsplit

log = logging.getLogger("invoice_tool")

INVOICE_ID = re.compile(r"INV-[0-9]{6,12}")
# The only fields the model ever sees. Payment details and addresses stay out.
RETURNED_FIELDS = ("invoice_id", "status", "currency", "amount_minor", "issued_on", "due_on")

# What the MCP server advertises. No tenant, customer or URL parameter exists for
# the model to fill in.
TOOL_SCHEMA = {
    "name": "get_invoice",
    "description": "Read one invoice belonging to the signed-in customer. Read-only.",
    "inputSchema": {
        "type": "object",
        "properties": {"invoice_id": {"type": "string", "pattern": "^INV-[0-9]{6,12}$"}},
        "required": ["invoice_id"],
        "additionalProperties": False,
    },
}


@dataclass(frozen=True)
class CallerContext:
    """Built by the tool server from a verified token. Never from model arguments."""
    tenant_id: str
    customer_id: str
    user_id: str
    trace_id: str


class TokenProvider(Protocol):
    def token_for(self, caller: CallerContext, *, audience: str, scope: str) -> str:
        """Return a short-lived token for this caller only (token exchange / on-behalf-of).

        It is used for one request and never written to the task record or logs.
        """


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes


# (method, url, headers, timeout_seconds, max_bytes) -> Response
Transport = Callable[[str, str, Mapping[str, str], float, int], Response]


class ToolError(Exception):
    """Safe to show to the model: a fixed code, no upstream details."""
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class InvoiceToolConfig:
    base_url: str               # deployment config, e.g. https://billing.internal
    timeout_s: float = 3.0
    max_response_bytes: int = 64_000

    def __post_init__(self):
        parts = urlsplit(self.base_url)
        if parts.scheme != "https" or not parts.hostname or parts.query or parts.fragment \
                or parts.path not in ("", "/") or parts.username or parts.password:
            raise ValueError("base_url must be a bare https origin")
        if self.timeout_s <= 0 or self.max_response_bytes <= 0:
            raise ValueError("timeout and size cap must be positive")


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # a redirect is returned as a response, never followed


def urllib_transport(method, url, headers, timeout, max_bytes) -> Response:
    """Default transport: no redirects, body read capped at max_bytes + 1."""
    opener = request.build_opener(_NoRedirect)
    req = request.Request(url, method=method, headers=dict(headers))
    try:
        with opener.open(req, timeout=timeout) as resp:
            return Response(resp.status, resp.read(max_bytes + 1))
    except error.HTTPError as exc:
        return Response(exc.code, exc.read(max_bytes + 1))


class GetInvoice:
    def __init__(self, config: InvoiceToolConfig, tokens: TokenProvider,
                 transport: Transport = urllib_transport, clock=time.monotonic):
        self._config = config
        self._tokens = tokens
        self._transport = transport
        self._clock = clock

    def __call__(self, caller: CallerContext, arguments: Mapping) -> dict:
        invoice_id = self._validate(arguments)
        url = (f"{self._config.base_url.rstrip('/')}/v1/customers/"
               f"{quote(caller.customer_id, safe='')}/invoices/{invoice_id}")
        token = self._tokens.token_for(caller, audience="billing-api", scope="invoices:read")
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json",
                   "X-Request-Id": caller.trace_id}
        started = self._clock()
        try:
            response = self._transport("GET", url, headers, self._config.timeout_s,
                                       self._config.max_response_bytes)
        except (TimeoutError, OSError) as exc:
            self._log_failure(caller, invoice_id, "unavailable", started, type(exc).__name__)
            raise ToolError("billing_unavailable") from None
        if response.status in (403, 404):
            # Same answer for "not yours" and "does not exist", so ids cannot be probed.
            self._log_failure(caller, invoice_id, "not_found", started, response.status)
            raise ToolError("not_found")
        if response.status != 200:
            self._log_failure(caller, invoice_id, "upstream_error", started, response.status)
            raise ToolError("billing_unavailable")
        if len(response.body) > self._config.max_response_bytes:
            self._log_failure(caller, invoice_id, "too_large", started, len(response.body))
            raise ToolError("response_too_large")
        try:
            invoice = json.loads(response.body)
        except ValueError:
            self._log_failure(caller, invoice_id, "bad_json", started, response.status)
            raise ToolError("billing_unavailable") from None
        if not isinstance(invoice, dict) or invoice.get("customer_id") != caller.customer_id \
                or invoice.get("tenant_id") != caller.tenant_id or invoice.get("invoice_id") != invoice_id:
            # Defence in depth: the scoped token should already prevent this.
            self._log_failure(caller, invoice_id, "scope_mismatch", started, response.status,
                              level=logging.ERROR)
            raise ToolError("not_found")
        return {k: invoice[k] for k in RETURNED_FIELDS if k in invoice}

    @staticmethod
    def _validate(arguments: Mapping) -> str:
        if not isinstance(arguments, Mapping) or set(arguments) != {"invoice_id"}:
            raise ToolError("invalid_argument")
        value = arguments["invoice_id"]
        if not isinstance(value, str) or not INVOICE_ID.fullmatch(value):
            raise ToolError("invalid_argument")
        return value

    def _log_failure(self, caller, invoice_id, reason, started, detail, level=logging.WARNING):
        # Identifiers and outcome only: no headers, token, URL query or response body.
        log.log(level, "get_invoice failed reason=%s detail=%s trace=%s tenant=%s invoice=%s ms=%d",
                reason, detail, caller.trace_id, caller.tenant_id, invoice_id,
                int((self._clock() - started) * 1000))

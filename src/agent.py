"""Explain violations. Rules have already decided pass/fail; nothing here can change it.

LLM_PROVIDER picks mock (default), openrouter or anthropic. Mock fills in plain templates.
"""
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from pydantic import ValidationError

from src.schemas import Explanation

ROOT = Path(__file__).resolve().parents[1]
PROVIDERS = ["mock", "openrouter", "anthropic"]
# Sonnet by default: one call per violation makes Opus too costly.
DEFAULT_MODEL = "claude-sonnet-5-6"
DEFAULT_OPENROUTER_MODEL = "z-ai/glm-5.3:free"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
CALL_DELAY = 3.0  # seconds between OpenRouter calls (free tier: 20 per minute)
MOCK_MODEL = "mock-template"
DEFAULT_PROMPT = "v2"
MAX_ATTEMPTS = 2  # first try plus one retry
MAX_API_ERRORS = 3  # after this many in a row, stop calling the API

# (explanation, suggested fix) per rule, filled from the violation itself.
TEMPLATES = {
    "R1": ("This PO ID is repeated: {actual}.",
           "Check whether this is a double entry. If it is a separate order, give it a new PO ID."),
    "R2": ("No vendor is recorded ({evidence}).",
           "Find the supplier on the requisition or quotation and enter the name."),
    "R3": ("The GSTIN does not have the required format ({evidence}).",
           "Copy the GSTIN from the vendor's invoice or registration certificate."),
    "R4": ("The total is {actual}, but quantity times unit price is {expected}.",
           "Compare quantity, unit price and total with the invoice and correct the wrong one."),
    "R5": ("The delivery date {actual} is before the order date ({evidence}).",
           "Confirm both dates against the order and delivery documents."),
    "R6": ("This order is above the approval limit and has no approver ({evidence}).",
           "Send it to an authorised approver before processing it."),
}


# --- settings ----------------------------------------------------------------

def setting(name, default=""):
    """Read one value from .env (or the environment)."""
    load_dotenv(ROOT / ".env")
    return os.getenv(name, "").strip() or default


def get_settings():
    """Return (provider, model, api_key). No key means mock mode."""
    provider = setting("LLM_PROVIDER", "mock").lower()
    if provider not in PROVIDERS:
        raise ValueError(f"LLM_PROVIDER must be one of {', '.join(PROVIDERS)}")
    if provider == "openrouter" and setting("OPENROUTER_API_KEY"):
        model = setting("OPENROUTER_MODEL", DEFAULT_OPENROUTER_MODEL)
        return provider, model, setting("OPENROUTER_API_KEY")
    if provider == "anthropic" and setting("ANTHROPIC_API_KEY"):
        return provider, setting("CLAUDE_MODEL", DEFAULT_MODEL), setting("ANTHROPIC_API_KEY")
    return "mock", MOCK_MODEL, None


def load_prompt(version):
    return (ROOT / "prompts" / f"{version}.txt").read_text(encoding="utf-8")


def template_explanation(violation):
    """Build an explanation without an LLM. Confidence 0.0 means 'no model scored this'."""
    explanation, fix = TEMPLATES[violation.rule_id]
    return Explanation(record_id=violation.record_id, rule_id=violation.rule_id,
                       explanation=explanation.format(**violation.model_dump()),
                       suggested_fix=fix, confidence=0.0)


def parse_reply(text, violation):
    """Return a valid Explanation for this violation, or None."""
    try:
        result = Explanation.model_validate_json(text)
    except ValidationError:
        return None
    same_row = (result.record_id, result.rule_id) == (violation.record_id, violation.rule_id)
    return result if same_row else None


# --- providers ---------------------------------------------------------------

class ProviderError(Exception):
    """An API call failed. `fatal` means every later call would fail too."""

    def __init__(self, message, fatal=False, rate_limited=False):
        super().__init__(message)
        self.fatal = fatal or rate_limited
        self.rate_limited = rate_limited


def http_error(code, detail):
    return ProviderError(f"HTTP {code}: {detail}"[:300],
                         fatal=code in (400, 401, 402, 403, 404), rate_limited=code == 429)


class OpenRouterClient:
    provider = "openrouter"

    def __init__(self, key, model):
        self.key, self.model = key, model
        self.delay = CALL_DELAY  # the eval sets a longer one
        self.requests_made, self.last_latency_ms, self.last_call = 0, 0.0, None
        self.last_model = None  # the model that answered; a router picks one per call

    def complete(self, system, user):
        """One request, never retried here. Return the reply text, or '' if unfinished."""
        if self.last_call is not None:
            time.sleep(max(0.0, self.delay - (time.monotonic() - self.last_call)))
        body = {"model": self.model, "temperature": 0, "max_tokens": 6000,
                "reasoning": {"effort": "low"},
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": user}]}
        request = urllib.request.Request(
            OPENROUTER_URL, data=json.dumps(body).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"})
        self.requests_made += 1
        self.last_model = None
        start = self.last_call = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                reply = json.load(response)
        except urllib.error.HTTPError as error:
            raise http_error(error.code, error.read().decode("utf-8", "replace")) from None
        except (OSError, ValueError) as error:  # network, timeout, bad body
            raise ProviderError(f"{type(error).__name__}: {error}") from None
        finally:
            self.last_latency_ms = round((time.monotonic() - start) * 1000, 1)
        if "error" in reply:  # some failures arrive with status 200
            raise http_error(reply["error"].get("code"), reply["error"].get("message"))
        self.last_model = reply.get("model")
        choices = reply.get("choices") or [{}]
        if choices[0].get("finish_reason") != "stop":
            return ""
        return (choices[0].get("message") or {}).get("content") or ""


class AnthropicClient:
    provider = "anthropic"

    def __init__(self, key, model):
        self.model = model
        self.requests_made, self.last_latency_ms, self.last_model = 0, 0.0, None
        self.sdk = anthropic.Anthropic(api_key=key, timeout=60.0, max_retries=0)

    def complete(self, system, user):
        self.requests_made += 1
        start = time.monotonic()
        try:
            response = self.sdk.messages.create(
                model=self.model, max_tokens=4000, system=system,
                output_config={"effort": "low"},
                messages=[{"role": "user", "content": user}])
        except anthropic.APIStatusError as error:
            raise http_error(error.status_code, error.message) from None
        except anthropic.APIError as error:
            raise ProviderError(f"{type(error).__name__}: {error}") from None
        finally:
            self.last_latency_ms = round((time.monotonic() - start) * 1000, 1)
        self.last_model = response.model
        if response.stop_reason != "end_turn":  # refusal, cut off, and so on
            return ""
        return "".join(block.text for block in response.content if block.type == "text")


def make_client():
    """Return a live client, or None for mock mode."""
    provider, model, key = get_settings()
    classes = {"openrouter": OpenRouterClient, "anthropic": AnthropicClient}
    return classes[provider](key, model) if provider in classes else None


# --- explaining --------------------------------------------------------------

def user_message(violation):
    return json.dumps(violation.model_dump(), ensure_ascii=False)


def explain_one(client, prompt, violation):
    """Ask, check, retry once. Return None if both replies are invalid."""
    for _ in range(MAX_ATTEMPTS):
        result = parse_reply(client.complete(prompt, user_message(violation)), violation)
        if result:
            return result
    return None


def explain_violations(violations, prompt_version=DEFAULT_PROMPT, client=None, on_progress=None,
                       max_live=None):
    """Return (explanations, metadata), one explanation per violation, in order.

    metadata["sources"] says where each one came from: "llm" or "template".
    max_live: send only the first N violations to the model, template the rest.
    Those are counted in metadata["capped"], not in "fallbacks".
    """
    start = time.perf_counter()
    prompt = load_prompt(prompt_version)
    client = client or make_client()

    explanations, sources, errors, failures_in_a_row, api_off = [], [], [], 0, False
    for number, violation in enumerate(violations, start=1):
        result = None
        within_cap = max_live is None or number <= max_live
        if client and not api_off and within_cap:
            try:
                result = explain_one(client, prompt, violation)
                failures_in_a_row = 0
            except ProviderError as error:
                failures_in_a_row += 1
                errors.append(str(error))
                api_off = error.fatal or failures_in_a_row >= MAX_API_ERRORS
        sources.append("llm" if result else "template")
        explanations.append(result or template_explanation(violation))
        if on_progress:
            on_progress(number, len(violations))

    capped = max(0, len(violations) - max_live) if client and max_live is not None else 0
    metadata = {
        "mode": "live" if client else "mock",
        "provider": client.provider if client else "mock",
        "model": client.model if client else MOCK_MODEL,
        "prompt_version": prompt_version,
        "latency_ms": round((time.perf_counter() - start) * 1000, 1),
        "sources": sources,
        "fallbacks": sources.count("template") - capped if client else 0,
        "capped": capped,
        "errors": errors,
    }
    return explanations, metadata

"""Explain violations. Rules have already decided pass/fail; nothing here can change it.

Live mode calls Claude. Mock mode (no API key) fills in plain templates.
"""
import json
import os
import time
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from pydantic import ValidationError

from src.schemas import Explanation

ROOT = Path(__file__).resolve().parents[1]
# Sonnet by default: one call per violation makes Opus too costly.
DEFAULT_MODEL = "claude-sonnet-5-6"
MOCK_MODEL = "mock-template"
DEFAULT_PROMPT = "v2"
MAX_ATTEMPTS = 2  # first try plus one retry
MAX_API_ERRORS = 3  # after this many in a row, stop calling the API
# Errors that will fail the same way for every violation.
FATAL_ERRORS = (anthropic.AuthenticationError, anthropic.PermissionDeniedError,
                anthropic.NotFoundError, anthropic.BadRequestError)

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


def get_api_key():
    """Read the key from .env (or the environment). Return None if there is none."""
    load_dotenv(ROOT / ".env")
    return os.getenv("ANTHROPIC_API_KEY", "").strip() or None


def get_model():
    """CLAUDE_MODEL from .env (or the environment), else the default."""
    load_dotenv(ROOT / ".env")
    return os.getenv("CLAUDE_MODEL", "").strip() or DEFAULT_MODEL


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


def ask_claude(client, model, prompt, violation):
    """One API call. Return the reply text, or '' if the reply did not finish normally."""
    response = client.messages.create(
        model=model,
        max_tokens=4000,
        system=prompt,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": json.dumps(violation.model_dump(),
                                                         ensure_ascii=False)}],
    )
    if response.stop_reason != "end_turn":  # refusal, cut off, and so on
        return ""
    return "".join(block.text for block in response.content if block.type == "text")


def explain_one(client, model, prompt, violation):
    """Ask, check, retry once. Return None if both replies are invalid."""
    for _ in range(MAX_ATTEMPTS):
        result = parse_reply(ask_claude(client, model, prompt, violation), violation)
        if result:
            return result
    return None


def explain_violations(violations, prompt_version=DEFAULT_PROMPT, client=None, on_progress=None):
    """Return (explanations, metadata), one explanation per violation, in order.

    metadata["sources"] says where each one came from: "llm" or "template".
    """
    start = time.perf_counter()
    prompt = load_prompt(prompt_version)
    if client is None:
        key = get_api_key()
        client = anthropic.Anthropic(api_key=key, timeout=60.0) if key else None
    mode = "live" if client else "mock"
    model = get_model() if client else MOCK_MODEL

    explanations, sources, errors, failures_in_a_row, api_off = [], [], [], 0, False
    for number, violation in enumerate(violations, start=1):
        result = None
        if client and not api_off:
            try:
                result = explain_one(client, model, prompt, violation)
                failures_in_a_row = 0
            except anthropic.APIError as error:
                failures_in_a_row += 1
                errors.append(f"{type(error).__name__}: {error}")
                api_off = isinstance(error, FATAL_ERRORS) or failures_in_a_row >= MAX_API_ERRORS
        sources.append("llm" if result else "template")
        explanations.append(result or template_explanation(violation))
        if on_progress:
            on_progress(number, len(violations))

    metadata = {
        "mode": mode,
        "prompt_version": prompt_version,
        "model": model,
        "latency_ms": round((time.perf_counter() - start) * 1000, 1),
        "sources": sources,
        "fallbacks": sources.count("template") if client else 0,
        "errors": errors,
    }
    return explanations, metadata

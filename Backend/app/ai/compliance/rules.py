"""Pluggable rule packs for outbound messages.

A rule pack is a list of plain functions. To support a new jurisdiction or industry,
write its rules and register them under a name with ``register_rule_pack``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Literal

Channel = Literal["email", "sms"]
Stage = Literal["draft", "send"]
Severity = Literal["block", "warn"]


@dataclass(frozen=True, slots=True)
class OutboundMessage:
    """Everything the rules need to know about a message, with no database access."""

    channel: Channel
    stage: Stage
    recipient: str | None
    body: str
    subject: str = ""
    has_consent: bool = False
    sender_postal_address: str | None = None


@dataclass(frozen=True, slots=True)
class Finding:
    rule: str
    severity: Severity
    message: str


@dataclass(frozen=True, slots=True)
class ComplianceResult:
    findings: tuple[Finding, ...] = field(default_factory=tuple)

    @property
    def passed(self) -> bool:
        return not any(finding.severity == "block" for finding in self.findings)

    @property
    def block_reason(self) -> str | None:
        reasons = [finding.message for finding in self.findings if finding.severity == "block"]
        return " ".join(reasons) or None

    @property
    def warnings(self) -> list[str]:
        return [finding.message for finding in self.findings if finding.severity == "warn"]

    def to_json(self) -> list[dict[str, str]]:
        return [
            {"rule": finding.rule, "severity": finding.severity, "message": finding.message}
            for finding in self.findings
        ]


Rule = Callable[[OutboundMessage], Finding | None]


def require_consent(message: OutboundMessage) -> Finding | None:
    """TCPA for SMS, GDPR and CAN-SPAM opt-outs for email."""
    if message.has_consent:
        return None
    label = "SMS" if message.channel == "sms" else "email"
    return Finding("consent", "block", f"This contact has not given consent for {label}.")


def require_recipient(message: OutboundMessage) -> Finding | None:
    if (message.recipient or "").strip():
        return None
    label = "phone number" if message.channel == "sms" else "email address"
    return Finding("recipient", "block", f"This contact has no {label}.")


def require_content(message: OutboundMessage) -> Finding | None:
    if message.channel == "email" and not message.subject.strip():
        return Finding("content", "block", "The subject is empty.")
    if len(message.body.strip()) < 10:
        return Finding("content", "block", "The message is too short to send.")
    return None


_PLACEHOLDER = re.compile(
    r"\[(?:your|my|company|insert|name|title|phone|sender)[^\]\n]*\]|\{\{[^}\n]*\}\}",
    re.IGNORECASE,
)


def reject_placeholders(message: OutboundMessage) -> Finding | None:
    match = _PLACEHOLDER.search(f"{message.subject}\n{message.body}")
    if match is None:
        return None
    return Finding("placeholder", "block", f"The draft still contains the placeholder {match.group(0)}.")


def require_postal_address(message: OutboundMessage) -> Finding | None:
    """CAN-SPAM: commercial email must carry the sender's physical address."""
    if message.channel != "email" or message.stage != "send" or (message.sender_postal_address or "").strip():
        return None
    return Finding(
        "postal_address",
        "block",
        "Add your company's postal address in Settings before sending email. It is a legal requirement.",
    )


_PROTECTED_GROUPS = (
    r"(?:women|men|females|males|muslims?|christians?|jews|jewish people|hindus?|sikhs?|buddhists?|atheists?"
    r"|immigrants?|foreigners|disabled people|pregnant women|gay people|lesbians|black people|white people"
    r"|asians?|latinos?|hispanics?|elderly people|old people|young people)"
)
_DISCRIMINATION = re.compile(
    rf"\b(?:no|not for|only for|except(?: for)?|excluding|do(?:es)? not (?:serve|sell to|accept)"
    rf"|don['’]t (?:serve|sell to|accept))\s+{_PROTECTED_GROUPS}\b",
    re.IGNORECASE,
)


def reject_discrimination(message: OutboundMessage) -> Finding | None:
    if _DISCRIMINATION.search(f"{message.subject}\n{message.body}") is None:
        return None
    return Finding(
        "discrimination",
        "block",
        "The message appears to exclude people based on a protected characteristic.",
    )


_OVERCLAIM = re.compile(
    r"\b(?:guaranteed (?:results?|returns?|savings|success)|we guarantee|risk[- ]free|100% (?:guaranteed|safe|secure)"
    r"|no risk|never fails?|act now or lose)\b",
    re.IGNORECASE,
)


def warn_on_overclaiming(message: OutboundMessage) -> Finding | None:
    match = _OVERCLAIM.search(f"{message.subject}\n{message.body}")
    if match is None:
        return None
    return Finding("honesty", "warn", f'Check that "{match.group(0)}" is a claim you can support.')


_RULE_PACKS: dict[str, tuple[Rule, ...]] = {}


def register_rule_pack(name: str, rules: Iterable[Rule]) -> None:
    """Register or replace a rule pack."""
    _RULE_PACKS[name] = tuple(rules)


def check_outbound(message: OutboundMessage, *, packs: Iterable[str] = ("universal",)) -> ComplianceResult:
    """Run every rule in the given packs. An unknown pack is an error, never a silent pass."""
    findings: list[Finding] = []
    for pack in packs:
        if pack not in _RULE_PACKS:
            raise ValueError(f"Unknown compliance rule pack: {pack}")
        findings.extend(finding for rule in _RULE_PACKS[pack] if (finding := rule(message)) is not None)
    return ComplianceResult(tuple(findings))


register_rule_pack(
    "universal",
    (
        require_consent,
        require_recipient,
        require_content,
        reject_placeholders,
        require_postal_address,
        reject_discrimination,
        warn_on_overclaiming,
    ),
)

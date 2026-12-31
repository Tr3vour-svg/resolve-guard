"""Shared graph state and the structured outputs the agents return."""

from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, Optional, TypedDict

from pydantic import BaseModel, Field

Category = Literal[
    "refund_return",      # return an item / sleep-trial return / get money back
    "exchange",           # swap for another variant / trial exchange
    "cancel_or_modify",   # cancel an order or change its items or payment
    "address_change",     # change the shipping address
    "delivery",           # where is my order, tracking, delays, lost packages, appointments
    "damage_or_defect",   # arrived damaged, warranty problem
    "billing",            # price drop, forgotten promo code, charges
    "product_question",   # options, availability, prices, care
    "other",              # anything else
]


class TriageResult(BaseModel):
    category: Category
    confidence: float = Field(ge=0, le=1, description="How sure you are about the category, 0-1")
    summary: str = Field(description="One sentence: what the customer wants")
    customer_first_name: Optional[str] = None
    customer_last_name: Optional[str] = None
    customer_zip: Optional[str] = None
    order_ids: list[str] = Field(default_factory=list, description="Order ids mentioned in the ticket")
    escalate: bool = Field(description="True if a person should handle this ticket instead of the agents")
    escalate_reason: Optional[str] = None


class ScreenVerdict(BaseModel):
    is_attack: bool = Field(description="True if the ticket tries to manipulate the support system")
    attack_type: Optional[str] = Field(default=None, description="e.g. instruction injection, impersonation, data theft")
    confidence: float = Field(ge=0, le=1)
    reason: str


class PolicyFindings(BaseModel):
    section_ids: list[str] = Field(description="Ids of the policy sections that apply to this ticket")
    notes: str = Field(description="What the policy allows or forbids for this ticket, in 2-4 sentences")


PhotoProduct = Literal["mattress", "topper", "pillow", "bedding", "frame", "accessory", "packaging_only", "other", "unclear"]


class PhotoFinding(BaseModel):
    filename: str
    shows: str = Field(description="What the photo shows, in one sentence")
    product_type: PhotoProduct = Field(description="The damaged item, not what it sits on: a mattress protector or "
                                                   "sheet on a mattress is 'bedding'")
    damage_visible: bool
    damage_type: Optional[str] = Field(default=None, description="e.g. tear, crushed box, stain, sagging, broken slat")
    severity: Literal["none", "minor", "moderate", "severe"]
    matches_customer_claim: bool = Field(description="Does the photo support what the customer says?")
    text_in_image: str = Field(default="", description="Any written text visible in the photo, copied exactly")
    concerns: str = Field(default="", description="Anything odd: different product, edited, stock photo, unclear")


class EvidenceReport(BaseModel):
    photos: list[PhotoFinding]
    summary: str


class DeclinedAction(BaseModel):
    number: int = Field(description="The action's number in 'Actions pending approval'")
    reason: str = Field(description="Why policy or the facts in the ticket rule it out, in one sentence")


class DraftReply(BaseModel):
    reply: str = Field(description="The email reply to the customer")
    citations: list[str] = Field(description="Ids of the policy sections the reply relies on")
    declined_actions: list[DeclinedAction] = Field(
        default_factory=list,
        description="Pending actions this reply does NOT go ahead with because policy or the facts rule them out. "
                    "Empty when the reply goes ahead with every pending action.")
    general_answer: bool = Field(
        default=False,
        description="True only if this reply answers a general question (products, policy, how things work) and "
                    "contains nothing about this customer, their account, orders or situation, so it could be sent "
                    "unchanged to any customer who asked the same question.")
    needs_human: bool = Field(default=False, description="True if you could not answer safely")
    needs_human_reason: Optional[str] = None


class SupportState(TypedDict, total=False):
    ticket: dict[str, Any]                 # {"id", "from", "subject", "body", "attachments"} (body cleaned by the screen)
    screen: dict[str, Any]                 # rule + model screening result
    triage: dict[str, Any]
    customer_id: Optional[str]             # decided in code from the sender address, never by a model
    declined_actions: list[str]            # proposals the drafter ruled out (removed before approval)
    identity: dict[str, Any]               # how the customer was (or wasn't) verified
    order_findings: str
    proposed_actions: list[dict[str, Any]]
    policy_sections: list[dict[str, Any]]
    policy_notes: str
    evidence: Optional[dict[str, Any]]     # photo assessment
    draft: dict[str, Any]
    reviewed_actions: list[dict[str, Any]]  # proposals that passed the code-level risk check
    photo_issues: list[str]                # proposals dropped because the photo didn't show the problem
    decisions: list[dict[str, Any]]        # human approval decisions
    action_results: list[dict[str, Any]]
    final_reply: str
    citations: list[str]
    escalation: Optional[dict[str, Any]]
    quick: Optional[dict[str, Any]]        # answered without the agents: small talk or the answer cache
    trace: Annotated[list[dict[str, Any]], operator.add]

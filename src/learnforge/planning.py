"""Typed method-to-symbol contracts with mechanically checked quote provenance."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Method(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    claim: str = Field(min_length=1, max_length=2000)
    quote: str = Field(min_length=8, max_length=1600)
    assumptions_to_check: list[str] = Field(min_length=1, max_length=12)
    adaptation: str = Field(min_length=1, max_length=2000)
    validation: str = Field(min_length=1, max_length=2000)


class Mapping(StrictModel):
    document_id: str
    code_id: str
    rationale: str = Field(min_length=1, max_length=2000)
    method: Method


class Plan(StrictModel):
    summary: str = Field(min_length=1, max_length=4000)
    steps: list[str] = Field(default_factory=list, max_length=24)
    acceptance: list[str] = Field(min_length=1, max_length=24)
    mappings: list[Mapping] = Field(min_length=1, max_length=12)


PLAN_INSTRUCTION = """
Return one concise JSON object. Example of shape only, with placeholder evidence IDs:
{"summary":"Adapt an iterator option","steps":["Update the target function"],
 "acceptance":["Test inputs with and without a short tail"],"mappings":[{
 "document_id":"D0","code_id":"C0",
 "rationale":"The code implements the affected behavior","method":{
 "name":"Optional invariant check","claim":"The check runs during iteration",
 "quote":"replace with an exact quote from the document",
 "assumptions_to_check":["Callers rely on the existing default"],
 "adaptation":"Keep the default and add an opt-in check",
 "validation":"Verify that the default keeps yielding a short tail"}}]}
For each mapping copy an EXACT contiguous quote (8-1600 characters) from that document
block. Distinguish the documented claim from your adaptation. Explicitly list assumptions
that still need checking, including data/API/dependency requirements and limitations.
Describe a falsifiable validation that could reject the adaptation. Tests passing alone
do not prove scientific claims. Copy short evidence labels such as D1 and C2 from the
evidence headers. D0 and C0 in the example are placeholders. Use one mapping per method
and cite its primary implementation. If no grounded adaptation
exists return empty mappings and explain the gap; the workflow will stop before coding.
"""


def validate_plan(
    value: dict, evidence: list[dict], aliases: dict[str, str] | None = None
) -> tuple[dict, list[dict]]:
    plan = Plan.model_validate(value)
    by_id = {c["id"]: c for c in evidence}
    provenance = []
    for mapping in plan.mappings:
        if aliases is not None:
            mapping.document_id = aliases.get(mapping.document_id, mapping.document_id)
            mapping.code_id = aliases.get(mapping.code_id, mapping.code_id)
        doc = by_id.get(mapping.document_id, {})
        code = by_id.get(mapping.code_id, {})
        if doc.get("kind") != "document" or code.get("kind") != "code":
            raise ValueError("Plan references an unknown document or code evidence id")
        offset = doc["text"].find(mapping.method.quote)
        if offset < 0:
            raise ValueError("Method quote is not an exact span of the cited document")
        if not all(x.strip() for x in mapping.method.assumptions_to_check):
            raise ValueError("Method assumptions must be explicit nonempty statements")
        provenance.append(
            {
                "document_id": mapping.document_id,
                "code_id": mapping.code_id,
                "source": doc["source"],
                "location": doc["location"],
                "version": doc["version"],
                "quote": mapping.method.quote,
                "method": mapping.method.model_dump(),
                "span": [offset, offset + len(mapping.method.quote)],
                "verification": "exact_quote_only; claim entailment and applicability remain unproven",
            }
        )
    return plan.model_dump(), provenance

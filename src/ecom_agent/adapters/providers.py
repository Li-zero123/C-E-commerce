"""Ports for future external providers; offline mode never fabricates evidence."""
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Draft:
    text: str
    citations: tuple[str, ...]


class Model(Protocol):
    def draft(self, question: str, evidence: dict[str, str]) -> Draft: ...


class Collector(Protocol):
    def collect(self, site: str, keyword: str) -> list[dict]: ...


def explain(model: Model | None, question: str, evidence: dict[str, str]) -> Draft | None:
    if not model or not evidence:
        return None
    try:
        draft = model.draft(question, evidence)
    except TimeoutError:
        return None
    if draft.citations and set(draft.citations) <= evidence.keys():
        return draft
    return None


def collect(provider: Collector | None, site: str, keyword: str):
    if provider is None:
        return {"status": "offline", "records": []}
    try:
        records = provider.collect(site, keyword)
    except TimeoutError:
        return {"status": "timeout", "records": []}
    return {"status": "ok" if records else "empty", "records": records}


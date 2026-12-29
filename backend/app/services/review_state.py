"""Shared immutable fact view and scoped review state, independent of writer selection."""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.models import CharacterRelation, NarrativeEvent, NarrativeFact, Node, Project
from app.path_service import compute_path_to_node
from app.services import exact_review_cache as cache, ledger
from app.services.ledger_patch import LedgerOverlay, OverlayEvent, OverlayFact, OverlayRelation, patch_hash


@dataclass(frozen=True)
class AuditFact:
    """Only the fact fields read by reviewers, plus an opaque source identity."""

    id: str
    subject_type: str
    subject_id: str | None
    subject_name: str
    predicate: str
    value: str
    confidence: str
    source_identity: str

    @classmethod
    def from_fact(cls, fact: NarrativeFact | OverlayFact) -> AuditFact:
        return cls(
            id=fact.id, subject_type=fact.subject_type, subject_id=fact.subject_id,
            subject_name=fact.subject_name, predicate=fact.predicate, value=fact.value,
            confidence=fact.confidence,
            source_identity=cache.fingerprint(cache.row_scope([fact])),
        )


ReviewRelation = CharacterRelation | OverlayRelation
ReviewEvent = NarrativeEvent | OverlayEvent


@dataclass(frozen=True)
class ReviewState:
    path: tuple[Node, ...]
    facts: tuple[AuditFact, ...]
    relations: tuple[ReviewRelation, ...]
    events: tuple[ReviewEvent, ...]
    overlay_hash: str | None

    @property
    def open_events(self) -> tuple[ReviewEvent, ...]:
        return tuple(row for row in self.events if row.state != "recovered")


def load_review_state(
    session: Session, project: Project, node: Node, overlay: LedgerOverlay | None = None,
) -> ReviewState:
    path = compute_path_to_node(session, project, node)
    facts, relations, events = ledger.collect_valid(
        session, project.id, path, node.id, phase="before", include_recovered=True,
    )
    if overlay is not None:
        facts = overlay.apply_facts(facts)
        relations = overlay.apply_relations(relations)
        events = overlay.apply_events(events)
    return ReviewState(
        tuple(path), tuple(AuditFact.from_fact(fact) for fact in facts),
        tuple(relations), tuple(events), patch_hash(overlay.patch) if overlay else None,
    )

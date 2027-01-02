"""Writing-side visibility for structured secrets.

A reveal is a scoped authorization, not a retrieval match. Free text without
a matching structured secret cannot be reliably classified by this module.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Iterable


def _terms(raw) -> set[str]:
    try:
        values = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return set()
    return {str(x).strip() for x in values if x is not None} if isinstance(values, list) else set()


def _known(relation) -> dict:
    try:
        values = json.loads(relation.known_by_json or "{}")
    except (TypeError, ValueError):
        return {}
    return values if isinstance(values, dict) else {}


def _fully_known(value) -> bool:
    return value is True or value in ("known", "知情", "知道")


def protected_relation(relation) -> bool:
    """Facade is a concealment marker, not a substitute for knowledge state.

    An unmarked ordinary relationship without knowledge records stays public
    for legacy data. Explicit unknown/partial knowledge must not become
    permission merely because facade=False. A reader-known non-facade truth
    may be given for narration, with role-specific knowledge rendered apart.
    """
    if not relation.true_relation:
        return False
    if relation.facade:
        return True
    known = _known(relation)
    reader = [v for k, v in known.items() if k in ("读者", "reader")]
    if reader:
        return not all(_fully_known(v) for v in reader)
    return any(not _fully_known(v) for v in known.values())


# Work on clauses, never concatenate independent sentences to manufacture a
# positive authorization. Generic prohibitions are conservative vetoes.
_SENTENCE = re.compile(r"[^。！？；\n!?;.]+[?？]?")
_CONDITIONAL = re.compile(r"如果|假如|倘若|假设|一旦|万一|是否|能否|可否|要是|若是")
_CLAUSE = re.compile(r"[^，,]+")
_SECRET_CLAUSE = re.compile(r"[^。！？；，\n!?;,]+")
# Structured labels and quotation marks are formatting, not part of the
# protected codeword. Never derive arbitrary n-grams from descriptive prose.
_CODEWORD = re.compile(
    r"(?:暗号|密令|口令|代号|密码|密语)\s*(?:为|是|[:：=])\s*"
    r"""[“‘「『"']?([^“”‘’「」『』"']{2,})[”’」』"']?"""
)
# Ordinary Chinese disclosure verbs are shared by the explicit negative
# and positive patterns; lack of a spelling match must not turn a bound
# reveal into an unintended permission.
_REVEAL = r"(?:揭[示穿晓露开]|公[布开]|暴露|披露|泄[露漏密]|曝光|说[破出]|透露|点破|告诉|让.{0,10}知道)"
_VETO_VERB = (
    r"(?:严禁|明令禁止|禁止|切忌|切勿|暂不|尚不|暂缓|延缓|推迟|延后|取消|撤销|绝不|决不|别|勿"
    r"|不(?:允许|应该|应|能|可|得|许|准|要|打算|计划|准备|会|想|宜|该|必|适合|再|在|向|去|提前|直接|主动|立即|现在|进行)"
    r"|不(?=\s*" + _REVEAL + r"))"
)
# The object or an adverb may intervene ("不得以任何形式透露", "不要把…说出").
# Match within one policy only. Do not require a finite list of intervening
# words, or let a generic “不” veto an unrelated affirmative sentence.
_NEG = re.compile(
    _VETO_VERB + r".{0,64}?" + _REVEAL
    + r"|隐瞒|保密|保持秘密|保守秘密|(?:留到|等到|直到|延至|下章|下一章|以后|日后).{0,30}(?:再|才)?"+_REVEAL+"|不要照办|不得照办"
)
_POS_VERB = r"(?:本章|此章|这章|在此|请|允许|可以|务必|必须|决定)"
_POS = re.compile(
    r"(?:但|不过|同时|并且|而且|另外)?(?:请|在)?" + _POS_VERB +
    r"(?:正式|向.{1,8}|在此|在本章|当场|明确|直接|最终|请|要|将|现在|允许|可以|务必|必须){0,3}"
    r"(?:揭[示穿晓露开]|公[布开]|披露|透露|说破|点破)"
)
# Split only when an adversative/parallel connector introduces another
# explicit policy. Do not join the actors of two policies into one veto.
# E.g. "禁止公开甲乙的关系但允许公开甲丙的关系".
_POLICY_SWITCH = re.compile(
    r"(?:但是|但|不过|然而|同时|另外|并且|而且|却|而)\s*(?="
    + _VETO_VERB + "|" + _POS_VERB + ")"
)


def _policy_clauses(text: str, *, affirmative: bool = False):
    if affirmative:
        # Quoted policies are evidence of speech, never an author's grant.
        from app.llm.continuation_scope import _speech_ranges
        spans = _speech_ranges(text)
        if spans:
            pieces = []
            start = 0
            for left, right in spans:
                pieces.extend((text[start:left], "□"))
                start = right
            text = "".join(pieces) + text[start:]
    for match in _SENTENCE.finditer(text):
        sentence = match.group()
        # A condition or question across a comma invalidates the positive
        # permission. It must never erase a prohibition.
        if affirmative and (sentence.endswith(("?", "？")) or _CONDITIONAL.search(sentence)):
            continue
        for part in _CLAUSE.finditer(sentence):
            yield from _POLICY_SWITCH.split(part.group())


_RELATION_OBJECT = re.compile(
    r"(?:两人|二人)?(?:之间)?的?(?:真实|真正|隐藏的|隐秘的)?"
    r"(?:关系|身份|暗号|真相|秘密)(?:吧|即可)?"
)


def _explicit_target(target: str, pair: frozenset[str], rel_id: str, ambiguous: bool) -> bool:
    """Require the disclosure object itself to identify the relation.

    Actor mentions in a different object ("甲与乙调查的案件真相") and
    partial matches of a longer name do not confer permission.
    """
    if rel_id and target.startswith(rel_id):
        return bool(_RELATION_OBJECT.fullmatch(target[len(rel_id):]))
    if ambiguous or len(pair) != 2:
        return False
    a, b = pair
    for left, right in ((a, b), (b, a)):
        if not target.startswith(left):
            continue
        for joiner in ("与", "和", "及", "跟", "、", ""):
            subject = left + joiner + right
            if target.startswith(subject) and _RELATION_OBJECT.fullmatch(target[len(subject):]):
                return True
    return False


def _pair(relation) -> frozenset[str]:
    return frozenset(filter(None,(str(relation.a_name or "").strip(),str(relation.b_name or "").strip())))


def _secret_fragments(text: str) -> set[str]:
    # Include complete expressions and their independently meaningful clauses.
    # The trailing punctuation need not be identical in a copied description.
    fragments = {text.strip()}
    for match in _SECRET_CLAUSE.finditer(text):
        clause = match.group().strip()
        fragments.add(clause)
        value = _CODEWORD.search(clause)
        if value and len(value[1].strip()) >= 2:
            fragments.add(value[1].strip())
    return fragments - {""}


def _vetoed(relation, text: str, other_relations) -> bool:
    pair = _pair(relation)
    for clause in _policy_clauses(text):
        if not _NEG.search(clause):
            continue
        if str(relation.id or "") and str(relation.id) in clause:
            return True
        if any(secret in clause for secret in _secret_fragments(relation.true_relation or "")):
            return True
        if len(pair) == 2 and all(name in clause for name in pair):
            return True
        # A uniquely named prohibition of another relation does not authorize
        # or veto this one. Ambiguous / generic instructions block disclosure.
        if any(
            r.id != relation.id and len(_pair(r)) == 2 and _pair(r) != pair
            and all(name in clause for name in _pair(r))
            for r in other_relations
        ):
            continue
        return True
    return False


def reveal_allowed(relation, events, node, author_request="", other_relations=(), *, constraints=""):
    if node is None:
        return False
    other_relations = tuple(other_relations)
    plans = tuple(filter(None, (node.summary, node.core, author_request)))
    if _vetoed(relation, "\n".join((*plans, constraints or "")), other_relations):
        return False
    pair = _pair(relation)
    rel_id = str(relation.id or "")
    ambiguous = any(r.id != relation.id and _pair(r) == pair for r in other_relations)
    for event in events:
        if event.kind != "reveal" or event.planned_reveal_node != node.id or event.state == "recovered":
            continue
        related = _terms(event.related_json)
        # If an event identifies any relationship by stable ID, that explicit
        # binding takes precedence over the incidental names in its payload.
        known_ids = {str(r.id) for r in (*other_relations, relation) if r.id}
        explicit = related.intersection(known_ids)
        if explicit:
            if rel_id in explicit:
                return True
            continue
        # A list containing several actors can match many pairwise secrets.
        # An unambiguous names-only binding identifies exactly one pair.
        pairs = {r.id for r in (*other_relations, relation)
                 if len(_pair(r)) == 2 and _pair(r).issubset(related)}
        if len(pair) == 2 and pair.issubset(related) and not ambiguous and pairs == {relation.id}:
            return True
    # Explicit authorization must identify the particular relationship and
    # the thing being revealed within one clause. Mere mentions of the pair
    # elsewhere in the chapter plan cannot be joined to an unrelated verb.
    for plan in plans:
        for clause in _policy_clauses(plan, affirmative=True):
            # A question or a hypothetical mentioning an instruction is
            # not an affirmative command. Require a direct policy clause.
            clause = "".join(clause.split())
            pos = _POS.match(clause)
            if pos is None:
                continue
            if _explicit_target(clause[pos.end():], pair, rel_id, ambiguous):
                return True
    return False


@dataclass(frozen=True)
class Visibility:
    forbidden: tuple[str, ...] = ()
    revealed_ids: frozenset[str] = frozenset()

    @classmethod
    def for_scene(cls, relations, events, node, author_request="", *, constraints="", allow_reveal=True,
                  eligible_ids: Iterable[str] | None = None):
        relations = tuple(relations)
        eligible = None if eligible_ids is None else frozenset(eligible_ids)
        forbidden: set[str] = set()
        revealed: set[str] = set()
        for relation in relations:
            if not protected_relation(relation):
                continue
            if (allow_reveal and (eligible is None or relation.id in eligible)
                    and reveal_allowed(relation, events, node, author_request, relations, constraints=constraints)):
                revealed.add(relation.id)
            else:
                forbidden.update(_secret_fragments(relation.true_relation))
        return cls(tuple(sorted(forbidden, key=lambda term: (-len(term), term))), frozenset(revealed))

    def can_reveal(self, relation) -> bool:
        # Even an authorized relation cannot launder another independently
        # forbidden secret that happens to share exactly the same wording.
        return relation.id in self.revealed_ids and not self.restricted(relation.true_relation)

    def restricted(self, text):
        return bool(self.forbidden) and isinstance(text, str) and any(term in text for term in self.forbidden)

    def safe(self, text):
        if not self.forbidden or not self.restricted(text):
            return text
        # Replace only marked material, not the surrounding sentence. This
        # preserves e.g. a first-person prohibition adjacent to the secret.
        marker = "〔本章不得揭示的信息已略去〕"
        # One non-recursive substitution, so marker text is not matched again.
        pattern = re.compile("|".join(re.escape(term) for term in self.forbidden))
        return pattern.sub(lambda _: marker, text)

    def safe_value(self, value):
        """Preserve protocol structure while sanitizing text supplied to writers."""
        if isinstance(value, str):
            return self.safe(value)
        if isinstance(value, dict):
            return {key: self.safe_value(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.safe_value(item) for item in value]
        return value

    def refs(self, refs):
        if not self.forbidden:
            return list(refs)
        return [ref for ref in refs if not self.restricted(json.dumps(ref, ensure_ascii=False))]

"""Read-only, per-draft historical checks. Everything originates in the authorised snapshot.

These are evidence suggestions, not rules or rewrite instructions. No SQL, model or mutation.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from app.errors import AppError
from app.llm.continuation_selection import SourceIntegrityError

REVIEW_LIMIT = 4000
REVIEW_VERSION = "continuation-review:5"
_HIDDEN = re.compile(r"〔本章不得揭示的信息已略去〕|真实关系已隐藏|禁止提前暴露")
_NONCURRENT = re.compile(r"想起|记起|回忆|过去|曾经|当年|从前|那时|梦[见里中]|假[如设]|如果|要是|倘若|似乎|据说|听说|谎称|撒谎|骗[他她人]|开玩笑|复制品|仿制|另[一只块件枚]|另一[块件枚只]|新买|借[来用到过]|暂借|取回|拿回|归还|还给|交还|修复|修好")
_TRANSFER = re.compile(r"交[给由托]|移交|托[付管]|保管|寄[放存]|转交|交予|送给|交到|交出去")
_USE = re.compile(r"拿出|取出|掏出|摸出|戴上|用|打开|取下|举起|拿起|从.{0,8}取")
_FACT = re.compile(r"^[- ]*([^｜\n]+)｜([^：\n]+)：(.+?)(?:（自[^\n]*）)?$", re.M)
_CANON = re.compile(r"[\u3400-\u9fffA-Za-z0-9]+")
_PREDICATE = {
    "color":"颜色", "colour":"颜色", "material":"材质", "species":"种类",
    "identity":"身份", "status":"状态", "life_state":"生命状态", "生死":"生死",
    "材质":"材质", "颜色":"颜色", "种类":"种类", "身份":"身份", "生命状态":"生命状态",
}
_OPPOSITES = (("生存","死亡"),("健在","身亡"),("活着","已死"),("完好","断裂"),("完整","破碎"),
              ("可以行走","不能行走"),("能看见","失明"),("完好","已毁"),("木制","铁制"),("左手","右手"))
_PARTIAL_NOTE = "部分历史依据未核实。"
_FAILED_NOTE = "本稿的历史对照未完成。"
_ATTR_CLAIM = re.compile(r"(?:^|[。！？；，、\s])([\w·]{2,14}?)(?:的)?(材质|材料|本名|种类|颜色|编号)(?:一直|曾经|现在)?(?:为|是|：|叫)([^的，。；！？\s]{1,16})")
_GENERIC_SUBJECTS = {"它","她","他","那东西","这东西","那个人","这个人","物件","他们","自己","那个","这个"}


def factual_context(text, start, end):
    """Check attribution before slicing out an apparently categorical claim."""
    from app.llm.continuation_scope import _inside_speech, _speech_ranges
    from app.llm.continuation_checks import _HYP
    if _inside_speech(_speech_ranges(text),start):
        return False
    prefix=re.split(r"[。！？；\n]",text[:start])[-1]
    if _HYP.search(prefix) or re.search(r"以为|造谣|传单|传说|否认|声称|写道|假定|若是|倘使|万一|假话|据传|谣言|谣传|虚构|编造|说[：:]|问[：:]",prefix):
        return False
    suffix=text[end:end+55]
    return not re.match(r"[。；！？，、\s]*[^。！？；\n]{0,26}(?:说谎|撒谎|假话|不实|谎言|虚假|未获证实|并未.{0,4}证实|被证伪|造谣|谣言)",suffix)


def _explicit_refs(history, draft, existing_groups):
    """Resolve explicit attribute assertions in confirmed originals, even outside the last scenes.

    Named object AND matching attribute in one statement are required. Compare up to
    two distinct historical states; never treat the newer state as immutable by default.
    No word index is persisted; most drafts have no such assertion and do no extra scan.
    """
    claims=dict.fromkeys((m[1],m[2]) for m in _ATTR_CLAIM.finditer(draft)
                         if m[1] not in _GENERIC_SUBJECTS and not _NONCURRENT.search(m[1]))
    available=max(0,6-existing_groups)
    picked=[]; partial=len(claims)>available
    for who,attr in list(claims)[:available]:
        matches=[]
        for p in history.passages:
            if p.kind!="node" or who not in p.text or attr not in p.text:continue
            for m in _ATTR_CLAIM.finditer(p.text):
                if (m[1],m[2])!=(who,attr):continue
                start=m.start(1);end=m.end(3)
                if not factual_context(p.text,start,end):continue
                if end<len(p.text) and p.text[end] in "。；！？":end+=1
                matches.append(Evidence("历史原文",p.title,p.text[start:end],
                    (p.kind,p.node_id,p.revision,p.content_hash,p.start+start,p.start+end),True,(who,attr)))
        picked.extend(matches[-2:])
    return picked,partial
def _finger(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Evidence:
    kind: str
    label: str
    body: str
    ref: tuple
    important: bool = False
    anchors: tuple[str, ...] = ()


@dataclass(frozen=True)
class DraftReview:
    fingerprint: str
    context: Any
    evidence: tuple[Evidence, ...] = ()
    notes: tuple[str, ...] = ()
    history_partial: bool = False
    failed: bool = False
    groups: tuple = ()  # internal: only verified parent-draft groups, never a client assertion

    def matches(self, ctx, text):
        return self.context is ctx and self.fingerprint == _finger(text)


def _part_evidence(part, draft, forced=False, identities=None):
    # Compare scene data, not the Chinese section heading that every row shares.
    body = part.text.split("\n", 1)[-1].strip()
    if not body or "〔本章不得揭示" in body:
        return None
    body = body.split("｜演戏中：是（真实关系已隐藏")[0].split("｜真实关系已隐藏")[0]
    if part.key == "ledger_facts":
        m = _FACT.search(body)
        if not m:
            return None
        anchors = (m[1].strip(),)
        matched=bool(anchors[0] and anchors[0] in draft)
        identity_ref=next((r for r in part.refs if r.get("subject_type")=="character"),None)
        if identity_ref:
            if identities is None:raise ValueError("missing authorised identity resolver")
            from app.llm.continuation_identity import IdentityNames
            identities=IdentityNames.coerce(identities)
            name=anchors[0].split("〔同名个体#",1)[0]
            owner=identity_ref.get("subject_id")
            if owner in identities.record_ids:
                matched=owner in identities.ids_in_text(draft)
                if (not matched and "同名个体#" in anchors[0] and part.constraint_subject
                        and identity_ref.get("author_confirmed")):
                    matched=identities.explicit_same_display(owner,name,draft)
            else:
                matched=bool(identities.match(name,draft))
            # Identical words or a shorter name do not turn someone else's
            # valid state into review evidence. Explicitly chosen groups
            # remain eligible, as do unchanged non-character fact rules.
            if not matched and not forced:return None
        score = 5 if matched else 0
        value = m[3].split("（自",1)[0].strip()
        if len(value)>=3 and value in draft:
            score += 2
        if score and part.constraint_subject:
            score += 2
        kind = "当前有效事实"
    elif part.key == "ledger_relations":
        actors = body.split("｜",1)[0].lstrip("- ").split(" → ")
        anchors = tuple(x for x in actors if x)
        score = 3*sum(x in draft for x in anchors)
        kind = "当前有效关系"
    elif part.key == "open_events":
        keywords = body.partition("｜关键词：")[2].partition("｜")[0]
        anchors = tuple(x for x in keywords.split("、") if len(x.strip())>=2 and "无关键词" not in x)
        score = 4*sum(x in draft for x in anchors)
        kind = "开放事件"
    else:
        return None
    if not (score or forced):
        return None
    refs = tuple((r.get("type"),r.get("id"),r.get("node_id")) for r in part.refs)
    return (score, Evidence(kind,kind,body,refs,True,anchors))


def _frag(frag, required):
    p=frag.passage
    return Evidence("摘要" if p.kind=="summary" else "历史原文",p.title,frag.text,
                    (p.kind,p.node_id,p.revision,p.content_hash,frag.start,frag.end),required)


def _notes(groups, draft, vis, identities=None):
    from app.llm.continuation_checks import object_local_statements, object_resolution_matches, object_statement_matches
    statements=tuple(object_local_statements(draft,identities))
    notes=[]
    for group in groups:
        # Author-authored past, alternatives and retrieval/explanations are not
        # historical proof, but also do not justify a mid-writing interruption.
        if group.status=="changed" or group.kind!="object" or not group.needs_review:
            continue
        for f in group.fragments:
            if not _TRANSFER.search(f.text) or vis.restricted(f.passage.text) or vis.restricted(f.passage.title):
                continue
            for sent in statements:
                if not _USE.search(sent) or _NONCURRENT.search(sent) or not object_statement_matches(sent,group,identities):
                    continue
                # Require a concrete shared object phrase as well as the two actions.
                # All checks are local; never infer a definitive present-day owner.
                words=[w for w in _CANON.findall(sent) if len(w)>=2]
                shared={w[i:i+2] for w in words for i in range(len(w)-1) if w[i:i+2] in f.text}
                if not shared: continue
                # A draft can explain acquisition in a separate adjacent sentence.
                if any(object_resolution_matches(s,group,identities)
                       for s in statements):
                    continue
                label=f.passage.title
                if not label or _HIDDEN.search(f.text+label): continue
                note=f"《{label}》曾写「{f.text.strip()[:80]}」；本稿再次使用相关物件，前文是否已取回可由作者核对。"
                if note not in notes: notes.append(note)
    return tuple(notes)


def inspect_draft(context, text: str) -> DraftReview:
    fingerprint = _finger(text)
    history = getattr(context,"checks_history",None)
    if history is None: return DraftReview(fingerprint,context,notes=(_FAILED_NOTE,),history_partial=True,failed=True)
    try:
        selection=history.select(text)
        vis=context.visibility
        candidates=[]
        forced_parts={}
        for group in selection.groups:
            for f in group.fragments:
                e=_frag(f,True)
                if e.body and not (_HIDDEN.search(e.body+e.label) or vis.restricted(f.passage.text) or vis.restricted(e.label)):
                    candidates.append(e)
            for part in group.parts:
                forced_parts[id(part)]=part
        direct, attr_partial=_explicit_refs(history,text,len(selection.groups))
        candidates.extend(e for e in direct if not vis.restricted(e.label+e.body) and not _HIDDEN.search(e.label+e.body))
        ledger=[]
        for part in history.parts:
            scored=_part_evidence(part,text,id(part) in forced_parts,identities=getattr(history,"aliases",None))
            if scored and not vis.restricted(scored[1].body):
                ledger.append(scored)
        # Important, verified ledger anchors and observed changes precede incidental setting.
        ledger.sort(key=lambda p:-p[0])
        candidates=[e for _,e in ledger[:2]]+candidates+[e for _,e in ledger[2:]]
        prior=[p for p in history.passages if p.kind=="node" and p.node_id in history.recent_ids and p.text.strip()]
        if prior:
            p=max(prior,key=lambda v:(v.order,v.end))
            tail=p.text[-150:].strip()
            if tail and not (_HIDDEN.search(tail+p.title) or vis.restricted(tail+p.title)):
                end=p.start+p.text.rindex(tail)+len(tail)
                candidates.append(Evidence("近期场景",p.title,tail,(p.kind,p.node_id,p.revision,p.content_hash,end-len(tail),end),False))
        seen=set(); result=[]
        for e in candidates:
            key=(e.ref,e.body)
            if key not in seen: result.append(e); seen.add(key)
        identities=getattr(history,"aliases",getattr(getattr(history.select,"__self__",None),"aliases",None))
        notes=_notes(selection.groups,text,vis,identities)
        partial=bool(selection.soft_limit_reached or attr_partial)
        return DraftReview(fingerprint,context,tuple(result),notes,partial,groups=tuple(selection.groups))
    except (AppError,SourceIntegrityError):
        raise
    except (ArithmeticError, IndexError, KeyError, RuntimeError, TypeError, ValueError, AttributeError):
        # Modules operating on already-authorised memory may degrade. Never reconstruct
        # the original full-state/history prompt for a failed partial-scope request.
        return DraftReview(fingerprint,context,notes=(_FAILED_NOTE,),history_partial=True,failed=True)


@dataclass(frozen=True)
class ReviewPacket:
    text: str
    rows: dict[str,Evidence]
    partial: bool


def build_packet(check, budget=REVIEW_LIMIT) -> ReviewPacket:
    budget=min(max(0,int(budget)),REVIEW_LIMIT)
    # This new task-specific explanation is variable material, not a free fixed prompt.
    guide="\n【历史对照】涉及史实须给 source_id 或唯一 source_quote，核对同一主体与时点。没复述、曾转交、作者取舍不构成矛盾。"
    chunks=[]; rows={}; used=0; missing=check.history_partial
    for e in check.evidence:
        idx=f"E{len(rows)+1}"
        header=f"\n[{idx} {e.kind}｜{e.label}] " if e.kind!=e.label else f"\n[{idx} {e.kind}] "
        # Do not truncate a claim into its opposite; only whole identified spans count.
        chunk=("" if rows else guide)+header+e.body
        if used+len(chunk)>budget:
            missing |= e.important
            continue
        chunks.append(chunk); used+=len(chunk); rows[idx]=e
    return ReviewPacket("".join(chunks),rows,missing)


# Only positive, disjoint value classes establish a contradiction. Different names
# may be aliases ("精铁"/"金属") or merely different levels of precision.
_VALUE_CLASSES={
    "材质": (("铁","精铁","生铁","铸铁","熟铁"),("铜","黄铜","青铜","紫铜"),("陶","陶瓷","瓷"),("木","木头","木材"),("玻璃",),("纸",)),
    "颜色": (("红","红色","猩红","大红"),("蓝","蓝色","靛蓝"),("绿","绿色","翠绿"),("黑","黑色"),("白","白色"),("黄","黄色")),
}
def _opposite_values(attr,a,b):
    if a==b:return False
    if attr=="编号":
        return bool(re.fullmatch(r"[A-Za-z0-9-]+",a) and re.fullmatch(r"[A-Za-z0-9-]+",b) and a.casefold()!=b.casefold())
    rows=_VALUE_CLASSES.get("材质" if attr=="材料" else attr,())
    ids=[next((i for i,row in enumerate(rows) if value in row),None) for value in (a,b)]
    return None not in ids and ids[0]!=ids[1]


def _asserted_attributes(row: Evidence):
    """Exact same-entity attribute claims, never title or paraphrase matching."""
    if row.kind=="当前有效事实":
        item=_FACT.search(row.body)
        if item:
            who,pred,value=item[1].strip(),item[2].strip(),item[3].partition("（自")[0].strip()
            attr=_PREDICATE.get(pred,pred)
            return [(who,"材质" if attr=="材料" else attr,value)]
        return []
    if row.kind not in {"历史原文","近期场景","摘要"}:return []
    result=[]
    for sent in re.split(r"[。！？；\n]",row.body):
        if _NONCURRENT.search(sent) or re.search(r"说[：:“「]|[“「]|传言|计划|打算|准备用|并不|不再是",sent):
            continue
        for m in _ATTR_CLAIM.finditer(sent):
            who,attr,value=m[1],m[2],m[3]
            if who not in _GENERIC_SUBJECTS:
                result.append((who,"材质" if attr=="材料" else attr,value))
        # A time-bound/bare state may also carry an explicit opposite. Match
        # the *same subject* in another verified statement, not a token hit.
        for pair in _OPPOSITES:
            for value in pair:
                if not sent.endswith(value):continue
                who=re.sub(r"(的(?:材质|状态|颜色|身份))?(一直|始终|目前|现在|已经|当场|本来|确实)?(都是|是|为|已)?$",
                           "",sent[:-len(value)].strip())
                if 2<=len(who)<=12 and re.fullmatch(r"[\w·]+",who) and who not in _GENERIC_SUBJECTS:
                    result.append((who,"opposite:"+pair[0],value))
    return result


def _same_value(attribute,a,b):
    if a==b:return True
    if attribute=="编号":return a.casefold()==b.casefold()
    return any(a in group and b in group for group in _VALUE_CLASSES.get(attribute,()))


def historical_assertion_reliable(row: Evidence, material, scope, *, partial=False) -> bool:
    """Older prose cannot establish a current contradiction after known changes.

    Material includes authorised candidates before prompt cropping, as a local
    *veto* only. An absent/filtered time slice is not an authority to infer an
    older value is still current. We do not load excluded content, guess what
    changed or emit its existence/count. Current effective ledger assertions
    are resolved against the complete timeline before being authorised.
    """
    if row.kind=="当前有效事实":return True
    if row.kind not in {"历史原文","近期场景"} or partial:return False
    policy=getattr(scope,"policy",None)
    if policy is not None:
        unrelated={"outline","beat_cards","generation_settings","author_constraints",
                   "author_preferences","chapter_summaries","conversation_handoff"}
        # An excluded ID may identify a superseding fact, setting or chapter;
        # even if old prose remains readable, it cannot be made current by it.
        if (not policy.source_allowed("node_revision") or not policy.source_allowed("narrative_fact")
                or set(policy.author_excludes)-unrelated):
            return False
        # Hidden / omitted confirmed prose also invalidates current-time
        # inference from an isolated past quote. Only compare identities.
        ids={p.node_id for p in scope.checks_history.passages if p.kind=="node"}
        stamp=getattr(scope,"source_stamp",None)
        if stamp and any(node_id not in ids and gen>0
                         for node_id,gen,_ in stamp[0]
                         if node_id!=getattr(scope,"target_node_id",None)):
            return False
    if scope is not None and row.ref and row.ref[0]=="node":
        for p in scope.checks_history.passages:
            if p.node_id==row.ref[1] and p.kind=="node" and p.start<=row.ref[-2]<row.ref[-1]<=p.end:
                if not factual_context(p.text,row.ref[-2]-p.start,row.ref[-1]-p.start):
                    return False
    states=_asserted_attributes(row)
    if not states:return False
    others=(other for other in material if other is not row)
    for other in others:
        for who,attr,value in _asserted_attributes(other):
            for actor,key,previous in states:
                if (who,attr)==(actor,key) and not _same_value(attr,value,previous):
                    return False
    return True


def evidence_against(excerpt:str, row:Evidence) -> bool:
    """Conservative check for an attributable, present-tense *contrary* assertion.

    A corroborating ID, old transfer, draft omission or change of heart is insufficient.
    Prefer a false negative (optional review) over directing an invented plot correction.
    """
    if _NONCURRENT.search(excerpt) or any(t in excerpt for t in ("如果","并非不","不一定","否认","没有说","以为","想象","据传","准备","说：","问：","“","「")):
        return False
    body=row.body
    if row.kind=="当前有效事实":
        m=_FACT.search(body)
        if not m or "推断" in body or "同名个体" in body or "身份未核" in body:return False
        subject,pred,value=m[1].strip(),m[2].strip(),m[3].partition("（自")[0].strip()
        if not subject or subject not in excerpt or not value:return False
        sentence=excerpt.strip("。！？； ")
        sentence=re.sub(r"^(?:现在|如今|眼下|此时|此刻|本章)[，,]?", "", sentence)
        if not sentence.startswith(subject):return False
        clause=re.split(r"[。！？；，,]",sentence[len(subject):],1)[0]
        attr=_PREDICATE.get(pred)
        # Bare opposites in an unrelated verb or attribute do not establish a contradiction.
        if attr:
            claim=re.fullmatch(r"(?:的)?"+re.escape(attr)+r"(?:明明|其实|一直)?(?:为|是|：)([^的，。；！？\s]{1,16})",clause)
            if claim:
                return _opposite_values(attr,value,claim[1])
        denial=r"(?:并非|不是|绝非|并不是)"
        if re.fullmatch(r"(?:的"+re.escape(attr or pred)+r")?"+denial+re.escape(value),clause):
            return True
        for plus,minus in _OPPOSITES:
            if value==plus and clause in ("是"+minus, "已经"+minus, minus):return True
            if value==minus and clause in ("是"+plus, "已经"+plus, plus):return True
        return False
    # Confirmed prose may anchor a direct denial of an immutable description,
    # not turn the past into a permanent obligation (location/ownership/intent).
    if row.kind not in {"历史原文","近期场景"}:return False
    for attr in ("材质","材料","编号"):
        # Explicit materially opposite identity/attribute for the same referent.
        # A flashback, renaming/repainting or attribution still needs author judgement.
        pattern = re.compile(r"([\w·]{2,12}?)(?:的)?"+attr+r"(?:一直|当时|本来)?(?:为|是|：)([^的，。；！？\s]{1,12})")
        claim = pattern.fullmatch(excerpt.strip("。！？； "))
        if not claim:continue
        for mark in pattern.finditer(body):
            if mark[1]==claim[1] and _opposite_values(attr,mark[2],claim[2]) and not _NONCURRENT.search(body):return True
    for a, b in _OPPOSITES:
        key=(a,b) if a in body and b in excerpt else ((b,a) if b in body and a in excerpt else None)
        if not key: continue
        # Only compare explicitly named subjects on both sides, not a shared prop,
        # narrator, or other actor in another clause.
        for src in re.split(r"[。！？；，,]",body):
            if _NONCURRENT.search(src) or key[0] not in src:continue
            subject=src.partition(key[0])[0].strip("「“ ")
            subject=re.sub(r"(的(?:材质|状态|颜色|身份))?(一直|始终|目前|现在|已经|当场|本来|确实)?(都是|是|为|已)?$","",subject)
            if 2<=len(subject)<=12 and excerpt.startswith(subject) and key[1] in excerpt[len(subject):]:
                # Prior mutable states can change; require same time explicitly.
                if key[0] in {"铁制","木制"} or any(t in src and t in excerpt for t in ("当天清晨","同一时刻","当时")):return True
    return False

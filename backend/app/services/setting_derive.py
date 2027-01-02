"""从叙事台账推导建卡候选（辅助建卡，设计见 docs/辅助建卡设计方案.md）。

职责边界：

- 只读：不写任何表，不建缓存，不产生 LLM 调用；
- 只推导「需要哪些卡」与「大概是什么类型」，不生成锁词、描述、参考图；
- 结果确定：同一份台账推导两次，候选列表与顺序完全一致。

为什么不用模型：台账三表的 `subject_type` / `subject_name` 已经是
`ledger:extract` 那次模型调用的输出——「理解」这一步已经发生过一次。
本模块做的是聚合与去重，属于确定性计算；再调一次模型不会带来新信息，
只会让结果依赖 temperature、无法复现，且把「漏掉一个角色」这类失败
从「看得见的空缺」变成「看不见的沉默」。
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import NarrativeFact, Node, Project, SettingItem
from app.schemas import (
    SettingCandidate,
    SettingCandidateConflict,
    SettingCandidateExisting,
    SettingCandidateStats,
    SettingCandidateSources,
    load_json,
)
from app.services import ledger

# 设定卡只支持三值（`ck_setting_items_type`）；台账多一个 world。
USABLE_TYPES = ("character", "scene", "prop")

# 纯粹的称呼语。剥掉后「林默先生」与「林默」归一相同。
# 刻意不含「医生」「警官」「老师」——那些可能是身份本身，
# 去掉会把「李医生」和「李警官」归一成同一个「李」，属于制造错误。
_HONORIFIC_SUFFIXES = ("先生", "女士", "小姐")

# 别名分隔符：与 consistency_audit 的 `_aliases` 保持同一口径。
_ALIAS_SPLIT = re.compile(r"[、,，;；\s]+")

MAX_EXAMPLE_FACTS = 3


def normalize_name(raw: str) -> str:
    """归一化实体名，仅用于聚合与去重比较，不用于展示。

    NFKC 把全角字母数字折成半角；去空白同时处理半角空格、全角空格
    （U+3000）与换行；间隔号去掉后「阿·里」与「阿里」视为同名
    （外国人名两种写法都常见）。
    """
    text = unicodedata.normalize("NFKC", str(raw or "")).strip()
    text = "".join(text.split())
    text = text.replace("·", "").replace("•", "").replace("・", "")
    for suffix in _HONORIFIC_SUFFIXES:
        # 长度检查避免「王先生」被归一成单字「王」——单字在中文里
        # 歧义太大，可能撞上别人的名字。
        if len(text) > len(suffix) + 1 and text.endswith(suffix):
            text = text[: -len(suffix)]
            break
    return text.casefold()


def extract_aliases(item: SettingItem) -> tuple[str, ...]:
    """取设定卡的别名列表。

    从 `consistency_audit._aliases` 提出来共用：绑定推导与一致性审计
    必须用同一套别名口径，否则会出现「审计认为是同一个人、建卡却
    认为不是」的矛盾。
    """
    traits = load_json(item.traits_json) or {}
    raw = (
        traits.get("aliases")
        or traits.get("alias")
        or traits.get("别称")
        or traits.get("昵称")
    )
    if isinstance(raw, str):
        raw = _ALIAS_SPLIT.split(raw)
    if not isinstance(raw, list):
        return ()
    return tuple(str(value).strip() for value in raw if str(value).strip())[:8]


@dataclass
class _Bucket:
    """一个归一化名对应的聚合桶。三个来源共用同一个桶。"""

    variants: Counter[str] = field(default_factory=Counter)
    facts: list[NarrativeFact] = field(default_factory=list)
    relation_count: int = 0
    event_count: int = 0
    type_votes: Counter[str] = field(default_factory=Counter)


def _string_list(raw: str | None) -> list[str]:
    """解析 TEXT 列里的字符串数组；脏数据按空处理。"""
    from app.schemas import load_json_value

    value = load_json_value(raw)
    if not isinstance(value, list):
        return []
    return [str(entry) for entry in value if str(entry).strip()]


def _project_nodes(session: Session, project_id: str) -> list[Node]:
    return list(
        session.scalars(
            select(Node)
            .where(Node.project_id == project_id)
            .order_by(Node.order_index, Node.created_at, Node.id)
        )
    )


def existing_index(
    session: Session, project_id: str
) -> dict[str, SettingCandidateExisting]:
    """归一化名 / 归一化别名 → 已存在的卡。

    推导与落库**必须共用这个函数**。若一边看别名、一边只看名字，
    会出现「候选列表说已存在、提交却又建了一张」的矛盾，而这种不一致
    在 UI 上极难排查。
    """
    index: dict[str, SettingCandidateExisting] = {}
    items = session.scalars(
        select(SettingItem).where(SettingItem.project_id == project_id)
    ).all()
    for item in items:
        index.setdefault(
            normalize_name(item.name),
            SettingCandidateExisting(item_id=item.id, name=item.name, matched_by="name"),
        )
        for alias in extract_aliases(item):
            index.setdefault(
                normalize_name(alias),
                SettingCandidateExisting(
                    item_id=item.id, name=item.name, matched_by="alias"
                ),
            )
    return index


def _infer_type(bucket: _Bucket) -> tuple[str | None, bool]:
    """返回 (类型建议, 是否并列冲突)。

    `world` 不参与这里的「可用类型」集合：它写不进 `setting_items.type`。
    调用方在拿到 None 时再判断该桶是否是纯世界观实体。
    """
    usable = {
        key: value for key, value in bucket.type_votes.items() if key in USABLE_TYPES
    }
    if not usable:
        return None, False
    top = max(usable.values())
    winners = [key for key, value in usable.items() if value == top]
    if len(winners) == 1:
        return winners[0], False
    # 并列时按 character > scene > prop 取一个，但标记出来让人复核。
    for preferred in USABLE_TYPES:
        if preferred in winners:
            return preferred, True
    return None, True


def _tier(score: int) -> Literal["hot", "warm", "cold"]:
    if score >= 9:
        return "hot"
    if score >= 3:
        return "warm"
    return "cold"


def _sources(
    bucket: _Bucket, nodes: dict[str, str]
) -> SettingCandidateSources:
    """整理「为什么推荐它」的证据，供人判断。

    首次出现位置按 `valid_from_node` 在节点序号里的最小值取；
    没有绑定节点的（例如只来自关系表）留空。
    """
    first_title: str | None = None
    best_index: int | None = None
    order = {node_id: position for position, node_id in enumerate(nodes)}
    for fact in bucket.facts:
        node_id = fact.valid_from_node
        if not node_id:
            continue
        position = order.get(node_id)
        if position is None:
            continue
        if best_index is None or position < best_index:
            best_index = position
            first_title = nodes[node_id]

    examples: list[str] = []
    for fact in bucket.facts[:MAX_EXAMPLE_FACTS]:
        predicate = (fact.predicate or "").strip()
        value = (fact.value or "").strip()
        if predicate and value:
            examples.append(f"{predicate}={value}")
        elif value:
            examples.append(value)

    return SettingCandidateSources(
        facts=len(bucket.facts),
        relations=bucket.relation_count,
        events=bucket.event_count,
        first_node_title=first_title,
        example_facts=examples,
    )


def _collect_ledger_rows(
    session: Session,
    project: Project,
    ledger_inputs: "ledger.LedgerInputs",
    path: list[Node],
    path_ids: set[str] | None,
    node_rows: list[Any] | None,
) -> tuple[list[Any], list[Any], list[Any]]:
    """当前路径 + 其余叶子分支的有效台账条目（只读）。

    `path_ids is None` 时会把每个叶子分支的有效结果并入（与旧行为一致）；
    共享同一份 LedgerInputs 快照，并用「干净叶子」身份过滤与同父缓存
    避免 O(叶子数 × 全书台账) 的重复重放。
    """
    from app.path_service import leaf_path_refs

    facts, relations, events = ledger.collect_valid(
        session,
        project.id,
        path,
        path[-1].id if path else None,
        include_recovered=True,
        inputs=ledger_inputs,
        scope_resolved=True,
    )
    if path_ids is not None or node_rows is None:
        return facts, relations, events
    parent_of = {row.id: row.parent_id for row in node_rows}
    parents = {row.parent_id for row in node_rows if row.parent_id is not None}
    selected_ids = {node.id for node in path}
    path_depth = {node.id: index for index, node in enumerate(path)}
    leaves = sorted(
        row.id
        for row in node_rows
        if row.id not in parents and row.id not in selected_ids
    )
    root_ids = [
        node_id for node_id, parent_id in parent_of.items() if parent_id is None
    ]
    identity_plan = ledger_inputs.leaf_identity_buckets([node.id for node in path])
    referenced = ledger_inputs.referenced_node_ids()
    selected_groups = (facts, relations, events)
    seen_ids = [{row.id for row in group} for group in selected_groups]
    seen_by_kind = {
        "fact": seen_ids[0],
        "relation": seen_ids[1],
        "event": seen_ids[2],
    }
    # collect_valid 返回的每一行 id 都来自变化的 entry_id 或原始行 id；
    # 若这些 id 已全部出现在当前路径，后续叶子不可能再贡献新行，直接跳过重放。
    all_entry_ids = ledger_inputs.entry_ids_by_kind()
    pending = {
        kind: len(all_entry_ids[kind] - seen_by_kind[kind])
        for kind in ("fact", "relation", "event")
    }
    if not any(pending.values()):
        return facts, relations, events
    clean_cache: dict[str | None, tuple] = {}
    kinds = ("fact", "relation", "event")
    for leaf_id in leaves:
        parent_id = parent_of.get(leaf_id)
        cacheable = (
            referenced is not None
            and leaf_id not in referenced
            and len(root_ids) == 1
            and (parent_id is None or parent_id in path_depth)
        )
        if cacheable and parent_id in clean_cache:
            others = clean_cache[parent_id]
        elif cacheable:
            parent_depth = (
                path_depth.get(parent_id) if parent_id is not None else None
            )
            branch = (parent_depth + 1) if parent_depth is not None else 0
            identity_filter = None
            if identity_plan is not None:
                always, by_depth = identity_plan
                identity_filter = set(always)
                for d, idents in by_depth.items():
                    if d >= branch:
                        identity_filter.update(idents)
            others = ledger.collect_valid(
                session,
                project.id,
                (),
                leaf_id,
                include_recovered=True,
                inputs=ledger_inputs,
                row_filter=lambda kind, data: data.get("id")
                not in seen_by_kind[kind],
                identity_filter=identity_filter,
                scope_index=ledger.LeafScopeIndex(path_depth, branch, leaf_id, branch),
            )
            clean_cache[parent_id] = others
        else:
            leaf_path = leaf_path_refs(leaf_id, parent_of, root_ids)
            others = ledger.collect_valid(
                session,
                project.id,
                leaf_path,
                leaf_id,
                include_recovered=True,
                inputs=ledger_inputs,
                scope_resolved=True,
                row_filter=lambda kind, data: data.get("id")
                not in seen_by_kind[kind],
            )
        for kind, selected, candidates, ids in zip(kinds, selected_groups, others, seen_ids):
            for row in candidates:
                if row.id in ids:
                    continue
                selected.append(row)
                ids.add(row.id)
                if row.id in all_entry_ids[kind]:
                    pending[kind] -= 1
        if not any(pending.values()):
            break
    return facts, relations, events


def derive_candidates(
    session: Session, project: Project, *, path_ids: set[str] | None = None,
) -> tuple[list[SettingCandidate], SettingCandidateStats]:
    """从台账推导建卡候选。不调模型、不写库，结果确定。"""
    buckets: dict[str, _Bucket] = {}

    def bucket_for(name: str) -> _Bucket:
        return buckets.setdefault(normalize_name(name), _Bucket())

    from app.path_service import compute_active_path_refs, compute_path_to_node, leaf_path_refs
    pending_nodes = any(
        isinstance(obj, Node)
        for collection in (session.dirty, session.deleted)
        for obj in collection
    )
    if path_ids is None:
        # 只用于路径 id 与深度；结构列走 Session 缓存，不再为建卡加载全路径节点实体。
        path=compute_active_path_refs(session,project.id)
    elif path_ids:
        # 只看结构列判定路径叶子，不再为一条路径加载全部节点实体与正文。
        if pending_nodes:
            structure = list(session.scalars(
                select(Node).where(Node.project_id == project.id)
            ))
        else:
            structure = session.execute(
                select(Node.id, Node.parent_id).where(Node.project_id == project.id)
            ).all()
        possible = [row for row in structure if row.id in path_ids]
        parents = {row.parent_id for row in possible}
        leaves = [row for row in possible if row.id not in parents]
        if len(leaves) != 1:
            from app.errors import AppError
            raise AppError(422, "INVALID_TREE", "无法确定台账目标分支")
        leaf_node = session.get(Node, leaves[0].id)
        if leaf_node is None:
            from app.errors import AppError
            raise AppError(404, "NODE_NOT_FOUND", "节点不存在")
        path = compute_path_to_node(session, project, leaf_node)
        if not path_ids.issubset({n.id for n in path}):
            from app.errors import AppError
            raise AppError(422, "INVALID_TREE", "台账路径不一致")
    else:
        path=[]
    ledger_inputs = ledger.ledger_inputs(session, project.id)
    node_rows = None
    if path_ids is None:
        # 只取结构列与标题：旧实现为每个叶子重读整棵树的节点实体（含正文）
        # 与整本台账，候选多的长篇会退化成「叶子数 × 全书大小」。
        # 会话内存在未提交 Node 修改/删除时回退 ORM，保证 identity map 的新值可见。
        if pending_nodes:
            node_rows = list(session.scalars(
                select(Node)
                .where(Node.project_id == project.id)
                .order_by(Node.order_index, Node.created_at, Node.id)
            ))
        else:
            node_rows = session.execute(
                select(Node.id, Node.parent_id, Node.title)
                .where(Node.project_id == project.id)
                .order_by(Node.order_index, Node.created_at, Node.id)
            ).all()
    facts, relations, events = _collect_ledger_rows(
        session, project, ledger_inputs, path, path_ids, node_rows
    )

    # ① 事实：唯一能提供类型与有效计数的来源。
    for fact in facts:
        if path_ids is not None and fact.valid_from_node is not None and fact.valid_from_node not in path_ids:
            continue
        if not (fact.subject_name or "").strip():
            continue
        bucket = bucket_for(fact.subject_name)
        bucket.variants[fact.subject_name] += 1
        bucket.facts.append(fact)
        bucket.type_votes[fact.subject_type] += 1

    # ② 关系：只补人物，两端一定都是人物。
    for relation in relations:
        if path_ids is not None and relation.valid_from_node is not None and relation.valid_from_node not in path_ids:
            continue
        for name in (relation.a_name, relation.b_name):
            if not (name or "").strip():
                continue
            bucket = bucket_for(name)
            bucket.variants[name] += 1
            bucket.relation_count += 1
            bucket.type_votes["character"] += 1

    # ③ 事件：只加计数、不投票。`related_json` 是纯名字数组，
    #    没有类型；给它投票会让「雨夜归店」这类事件里的地点被投成人物。
    for event in events:
        if path_ids is not None and event.planted_node is not None and event.planted_node not in path_ids:
            continue
        for name in _string_list(event.related_json):
            if not name.strip():
                continue
            bucket = bucket_for(name)
            bucket.variants[name] += 1
            bucket.event_count += 1

    existing = existing_index(session, project.id)
    if node_rows is not None:
        node_titles = {row.id: row.title for row in node_rows}
    elif pending_nodes:
        node_titles = {
            node.id: node.title
            for node in session.scalars(
                select(Node).where(Node.project_id == project.id)
            )
        }
    else:
        node_titles = {
            row.id: row.title
            for row in session.execute(
                select(Node.id, Node.title).where(Node.project_id == project.id)
            )
        }

    items: list[SettingCandidate] = []
    stats = SettingCandidateStats()

    for key, bucket in buckets.items():
        suggested, conflict = _infer_type(bucket)

        # `world` 必须在这一步剔除：`ck_setting_items_type` 只允许三个值，
        # 塞进候选会让人勾了之后落库失败。但必须计数——静默丢弃会
        # 让人以为「系统没找到」。
        if suggested is None:
            if bucket.type_votes.get("world"):
                stats.world_skipped += 1
                continue
            # 只有事件引用过、从未有事实与关系：类型不可推断，交给人选。
            stats.type_unknown += 1

        score = len(bucket.facts) * 3 + bucket.relation_count * 2 + bucket.event_count
        tier = _tier(score)
        hit = existing.get(key)
        if hit is not None:
            stats.already_exists += 1

        display_name = bucket.variants.most_common(1)[0][0]
        items.append(
            SettingCandidate(
                key=key,
                name=display_name,
                variants=[name for name, _ in bucket.variants.most_common()],
                suggested_type=suggested,  # type: ignore[arg-type]
                type_conflict=conflict,
                score=score,
                tier=tier,
                default_checked=(
                    tier != "cold" and suggested is not None and hit is None
                ),
                existing=hit,
                conflicts=_substring_conflicts(key, buckets, existing),
                sources=_sources(bucket, node_titles),
            )
        )

    # 名字兜底：只按分数排，同分项的顺序取决于 dict 插入顺序，
    # 而插入顺序取决于数据库返回顺序——加上 name 才能保证两次调用一致。
    items.sort(key=lambda candidate: (-candidate.score, -candidate.sources.facts, candidate.name))

    stats.total_entities = len(items)
    stats.default_selected = sum(1 for item in items if item.default_checked)
    return items, stats


def _substring_conflicts(
    key: str,
    buckets: dict[str, _Bucket],
    existing: dict[str, SettingCandidateExisting],
) -> list[SettingCandidateConflict]:
    """包含关系：只提示，不合并、不改变默认勾选。

    「老周」⊂「老周头」既可能是同一人的亲昵/正式称呼，也可能是两个人。
    代码无法区分，而误合并会让两个角色共用一张卡、长相直接冲突——
    比多建一张卡严重得多（多一张删掉即可，合并错了会在全片留下错乱）。
    """
    if len(key) < 2:
        # 单字名歧义太大，不参与包含关系判定。
        return []

    conflicts: list[SettingCandidateConflict] = []
    for other_key, other_bucket in buckets.items():
        if other_key == key or len(other_key) < 2:
            continue
        if key not in other_key and other_key not in key:
            continue
        hit = existing.get(other_key)
        conflicts.append(
            SettingCandidateConflict(
                name=other_bucket.variants.most_common(1)[0][0],
                item_id=hit.item_id if hit is not None else None,
            )
        )
    conflicts.sort(key=lambda conflict: conflict.name)
    return conflicts
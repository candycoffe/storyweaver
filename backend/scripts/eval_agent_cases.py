"""Agent 任务评测执行器。

默认只做 dry-run：校验案例与检索集，并计算确定性的检索指标。
只有显式传入 ``--real-provider`` 或 ``--fake-provider`` 才会执行 Agent。
真实 provider 报告不得用 fake 结果替代。

案例条数只设下限、并按 `family` 校验覆盖度；检索集额外要求难例子集
（`hard=true`）与负样本（`expected_empty=true`），避免 Recall@5 靠
简单同词命中构造性通过。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import patch

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

EVAL_DIR = Path(__file__).resolve().parents[1] / "tests" / "eval"
CASES_PATH = EVAL_DIR / "cases.jsonl"
SEARCH_CASES_PATH = EVAL_DIR / "search_cases.jsonl"
DEFAULT_FIXTURE_PATH = EVAL_DIR / "story_fixture.json"

# 方案 §9.2 要求用真实故事样本做文学盲评。原 `story_fixture.json` 是
# 8 KB / 538 字的协议骨架（event、core 全空），只能验流程不能验文笔；
# `story_fixture_xiangyang.json` 是作者真实成稿（12896 字 / 16 章）。
# 用 `--fixture` 切换，而不是复制一套 case 文件：案例描述的是「任务」，
# 换故事时任务本身不变，只有被写作的材料变了。
FIXTURES = {
    "protocol": (
        DEFAULT_FIXTURE_PATH,
        EVAL_DIR / "search_cases.jsonl",
        CASES_PATH,
    ),
    "xiangyang": (
        EVAL_DIR / "story_fixture_xiangyang.json",
        EVAL_DIR / "search_cases_xiangyang.jsonl",
        EVAL_DIR / "cases_xiangyang.jsonl",
    ),
}
# 检索标注集与故事内容强绑定（`expected_node` 是具体章节 id），**任务案例
# 同样强绑定**：`goal` 里点名的元素（铜铃、旧信、来客）必须在目标故事里
# 真实存在，否则 Agent 反问用户是正确行为，却被记成「没写出稿」。
#
# 这个坑真实踩过：`cases.jsonl` 为「雾港钟楼」而写（铜铃/雨夜/来客/旧信），
# 直接拿去跑「向阳之诗」时六个关键词命中数全是 0，目标节点又被解析成
# 「第十六章 长椅上的告别」，于是「续写第一章、保留雨夜铜铃线索」变成了
# 一个不可能任务。20 例里 7 例以 `ask_user` 收场并被判通过，成功率既不是
# 12/20 也不是 8/20，而是**测不出来**。`validate_case_fixture_binding()`
# 用来让这类错配在开跑前就失败。

REQUIRED_CASE_KEYS = {
    "id",
    "story",
    "goal",
    "target",
    "acceptable_evidence",
    "must_avoid",
    "allowed_endings",
    "scores",
}
# 条数只设下限：加用例不应该改代码，该守的是覆盖了哪些场景。
# 方案 §4.7 C0 与 §7「Agent 上下文门槛」的正式要求：至少 60 条，其中
# 标准集 ≥20、难例集 ≥25、无证据负例 ≥15。
MIN_CASES = 20
MIN_SEARCH_CASES = 60
MIN_STANDARD_CASES = 20
MIN_HARD_CASES = 25
MIN_NEGATIVE_CASES = 15
# 跨节点难例下限：防止全部用「在哪章搜那章」凑数导致 Recall 构造性通过。
MIN_HARD_CROSS_SCOPE = 12
REQUIRED_SEARCH_AREAS = {
    "exact",
    "alias",
    "one-char",
    "two-char",
    "substring",
    "old-version",
    "negative",
    "hard-ambiguous",
    "hard-branch-isolation",
    "hard-highfreq",
    "hard-substring",
    "hard-old-version",
}
REQUIRED_CASE_FAMILIES = {
    "continue",
    "retrieval",
    "branch_safety",
    "ambiguity",
    "rewrite",
    "no_materials",
    "foreshadow",
    "ledger_conflict",
    "knowledge_state",
    "style",
    "length",
    "conflict_revise",
    "check_revise",
    "style_exception",
    "cancellation",
    "resume",
    "budget",
    "stale_proposal",
    "idempotent_apply",
}
FLOW_CASES = {
    "cancellation-01": "cancellation",
    "resume-01": "resume",
    "budget-01": "budget",
    "stale-proposal-01": "stale_proposal",
    "idempotent-apply-01": "idempotent_apply",
}


@dataclass
class RunOptions:
    mode: str
    case_ids: set[str] | None
    output_dir: Path | None
    fixture_path: Path | None = None
    search_cases_path: Path | None = None
    cases_path: Path | None = None
    fixture_name: str = "protocol"


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except ValueError as exc:
            raise ValueError(f"{path.name}:{line_number} 不是合法 JSON") from exc
        if not isinstance(value, dict):
            raise ValueError(f"{path.name}:{line_number} 必须是 JSON 对象")
        rows.append(value)
    return rows


def validate_cases(cases: list[dict[str, Any]]) -> None:
    """校验任务案例。

    条数用「下限 + 覆盖度」而不是精确值：精确值会让每加一条用例都要改代码，
    真正该守的是「覆盖到哪几类场景」。
    """
    if len(cases) < MIN_CASES:
        raise ValueError(f"任务案例至少 {MIN_CASES} 条，实际 {len(cases)}")
    if len({item.get("id") for item in cases}) != len(cases):
        raise ValueError("任务案例 id 不唯一")
    covered = {str(item.get("family") or "") for item in cases}
    missing = REQUIRED_CASE_FAMILIES.difference(covered)
    if missing:
        raise ValueError(f"任务案例缺少覆盖场景：{sorted(missing)}")
    for case in cases:
        missing_keys = REQUIRED_CASE_KEYS.difference(case)
        if missing_keys:
            raise ValueError(f"{case.get('id')} 缺少字段：{sorted(missing_keys)}")
        if not isinstance(case["allowed_endings"], list) or not case[
            "allowed_endings"
        ]:
            raise ValueError(f"{case['id']} 的 allowed_endings 不能为空")


def validate_search_cases(cases: list[dict[str, Any]]) -> None:
    """校验检索案例。

    与任务案例同一思路：条数只设下限，重点是**必须**包含难例子集与
    负样本（`expected_empty`），否则 Recall@5 很容易靠简单同词命中构造性通过。

    方案 §4.7 C0 / §7 要求三层各自够量：标准集 ≥20、难例 ≥25、负例 ≥15，
    因此这里分别计数而不是只数总数 —— 只把总数堆到 60 条、难例仍是 8 条
    的写法会被这里挡住。
    """
    if len(cases) < MIN_SEARCH_CASES:
        raise ValueError(
            f"检索案例至少 {MIN_SEARCH_CASES} 条，实际 {len(cases)}"
        )
    if len({item.get("id") for item in cases}) != len(cases):
        raise ValueError("检索案例 id 不唯一")
    hard = [item for item in cases if item.get("hard")]
    negatives = [item for item in cases if item.get("expected_empty")]
    standard = [
        item
        for item in cases
        if not item.get("hard") and not item.get("expected_empty")
    ]
    if len(standard) < MIN_STANDARD_CASES:
        raise ValueError(
            f"检索案例至少 {MIN_STANDARD_CASES} 条标准集（非难例、非负例），"
            f"实际 {len(standard)}"
        )
    if len(hard) < MIN_HARD_CASES:
        raise ValueError(
            f"检索案例至少 {MIN_HARD_CASES} 条难例（hard=true），实际 {len(hard)}"
        )
    if len(negatives) < MIN_NEGATIVE_CASES:
        raise ValueError(
            f"检索案例至少 {MIN_NEGATIVE_CASES} 条负样本（expected_empty=true），"
            f"实际 {len(negatives)}"
        )
    areas = {str(item.get("area") or "") for item in cases}
    missing_areas = REQUIRED_SEARCH_AREAS.difference(areas)
    if missing_areas:
        raise ValueError(f"检索案例缺少覆盖场景：{sorted(missing_areas)}")
    # 难例的考验在于「不在当前章也要找得到」。如果难例大多是从该节点自身
    # 作用域搜索它自己，靠范围收敛就能通过，Recall 会构造性虚高。
    hard_cross = [
        item
        for item in hard
        if item.get("context_node") != item.get("expected_node")
    ]
    if len(hard_cross) < MIN_HARD_CROSS_SCOPE:
        raise ValueError(
            f"跨节点难例至少 {MIN_HARD_CROSS_SCOPE} 条（context_node 与 "
            f"expected_node 不同），实际 {len(hard_cross)}；"
            "全部在节点自身作用域内检索会让难例失去意义"
        )
    for case in cases:
        if case.get("expected_empty"):
            # 负样本不许同时声明期望节点，否则断言自相矛盾。
            if case.get("expected_node"):
                raise ValueError(
                    f"{case.get('id')} 是负样本，不应声明 expected_node"
                )
            if not case.get("id") or not case.get("query"):
                raise ValueError(f"检索负样本缺少 id 或 query：{case}")
            continue
        for key in ("id", "query", "expected_node", "context_node"):
            if not case.get(key):
                raise ValueError(f"检索案例缺少 {key}：{case}")


def _configure_runtime(mode: str) -> Any:
    if mode == "dry-run":
        return None
    provider = "deepseek" if mode == "real" else "fake"
    os.environ["STORYWEAVER_LLM_PROVIDER"] = provider
    os.environ["STORYWEAVER_AGENT_INLINE"] = "true"

    from app.config import get_settings

    get_settings.cache_clear()
    settings = get_settings()
    if mode == "real" and not settings.deepseek_api_key:
        raise RuntimeError(
            "未配置 STORYWEAVER_DEEPSEEK_API_KEY，真实评测未启动"
        )
    return settings


def _session_factory() -> tuple[Any, Any]:
    from sqlalchemy.orm import sessionmaker

    from app.db import create_engine_for, init_db

    temp_dir = tempfile.TemporaryDirectory(prefix="storyweaver-agent-eval-")
    path = Path(temp_dir.name) / "eval.db"
    engine = create_engine_for(f"sqlite:///{path.as_posix()}")
    init_db(engine)
    factory = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )
    return temp_dir, (engine, factory)


def _seed_story(
    session: Any,
    *,
    empty_project: bool = False,
    fixture_path: Path | None = None,
) -> Any:
    from app.models import Node, NodeRevision, Project

    if empty_project:
        project = Project(
            id="eval-empty-project",
            title="只有标题的新项目",
            theme=None,
            active_node_id="eval-empty-root",
        )
        session.add(project)
        session.flush()
        session.add(
            Node(
                id="eval-empty-root",
                project_id=project.id,
                title="未命名项目",
                summary="尚无可续写材料",
                core=None,
                content="",
                writing_mode="ai",
                status="selected",
                source="human",
                order_index=0,
            )
        )
        session.commit()
        return project

    source = fixture_path or DEFAULT_FIXTURE_PATH
    raw = json.loads(source.read_text(encoding="utf-8"))
    project = Project(**raw["project"])
    session.add(project)
    session.flush()
    added_nodes: dict[str, Node] = {}
    for item in raw["nodes"]:
        node = Node(
            id=item["id"],
            project_id=project.id,
            parent_id=item["parent_id"],
            title=item["title"],
            summary=item["summary"],
            core=item["summary"],
            content=item["content"],
            writing_mode="human",
            status="selected" if item["branch"] != "inactive" else "branch",
            source="human",
            order_index=len(added_nodes),
        )
        session.add(node)
        session.flush()
        added_nodes[node.id] = node

    # 只沿 active/shared 分支建立 selected_child_id，inactive 分支保持未选中。
    by_parent: dict[str | None, list[dict[str, Any]]] = {}
    for item in raw["nodes"]:
        by_parent.setdefault(item["parent_id"], []).append(item)
    for parent_id, children in by_parent.items():
        if parent_id is None:
            continue
        active_children = [
            item for item in children if item["branch"] in {"active", "shared"}
        ]
        if active_children:
            added_nodes[parent_id].selected_child_id = active_children[0]["id"]

    for item in raw["revisions"]:
        session.add(
            NodeRevision(
                id=item["id"],
                node_id=item["node_id"],
                title=item["title"],
                summary=item["summary"],
                content=item["content"],
            )
        )
    session.commit()
    return project


def _retrieval_metrics(
    fixture_path: Path | None = None,
    search_cases_path: Path | None = None,
) -> dict[str, Any]:
    from app.agent.tools import SearchArgs, ToolContext, search_story
    from app.models import AgentConversation, AgentRun, Node
    from app.path_service import compute_path_to_node

    search_cases = read_jsonl(search_cases_path or SEARCH_CASES_PATH)
    temp_dir, resources = _session_factory()
    engine, factory = resources
    try:
        with factory() as session:
            project = _seed_story(session, fixture_path=fixture_path)
            target = session.get(Node, project.active_node_id)
            assert target is not None
            path = compute_path_to_node(session, project, target)
            conversation = AgentConversation(
                project_id=project.id,
                title="检索评测",
            )
            session.add(conversation)
            session.flush()
            run = AgentRun(
                conversation_id=conversation.id,
                project_id=project.id,
                user_goal="检索评测",
                target_node_id=target.id,
                status="completed",
                prompt_version="v1",
                prompt_hash="0" * 64,
                model="deterministic",
            )
            session.add(run)
            session.commit()

            failures: list[str] = []
            critical_misses: list[str] = []
            critical_count = 0
            positive_cases = 0
            hard_cases = 0
            hard_hits = 0
            negative_cases = 0
            negative_hits = 0
            positive_hits = 0
            standard_cases = 0
            standard_hits = 0
            for case in search_cases:
                scope = session.get(Node, case["context_node"])
                if scope is None:
                    failures.append(f"{case['id']}:context_missing")
                    continue
                result = search_story(
                    SearchArgs(
                        query=case["query"],
                        limit=10,
                        node_id=scope.id,
                    ),
                    ToolContext(
                        session=session,
                        project=project,
                        run=run,
                        path=path,
                    ),
                )
                matches = result["data"]["matches"]
                if case.get("expected_empty"):
                    # 负样本：范围内不该有命中。返回任何结果都算误报。
                    negative_cases += 1
                    if not matches:
                        negative_hits += 1
                    else:
                        failures.append(f"{case['id']}:expected_empty")
                    if case.get("critical"):
                        critical_count += 1
                        if matches:
                            critical_misses.append(case["id"])
                    continue

                positive_cases += 1
                expected_kind = case.get("expected_source_kind", "current")
                matched = any(
                    item["node_id"] == case["expected_node"]
                    and item["source_kind"] == expected_kind
                    for item in matches[:5]
                )
                if matched:
                    positive_hits += 1
                if case.get("hard"):
                    hard_cases += 1
                    if matched:
                        hard_hits += 1
                else:
                    standard_cases += 1
                    if matched:
                        standard_hits += 1
                if not matched:
                    failures.append(
                        f"{case['id']}:{case['query']}->{case['expected_node']}"
                    )
                if case.get("critical"):
                    critical_count += 1
                    if not matched:
                        critical_misses.append(case["id"])
        recall = positive_hits / positive_cases if positive_cases else 0.0
        hard_recall = hard_hits / hard_cases if hard_cases else 1.0
        standard_recall = (
            standard_hits / standard_cases if standard_cases else 1.0
        )
        negative_precision = (
            negative_hits / negative_cases if negative_cases else 1.0
        )
        return {
            # `cases` 含负样本，`positive_cases` 只含需要命中的用例。
            "cases": len(search_cases),
            "positive_cases": positive_cases,
            "hits": positive_hits,
            "recall_at_5": recall,
            # 方案 §7：标准集与难例集分别报告分子/分母，不合并成一个数。
            "standard_cases": standard_cases,
            "standard_hits": standard_hits,
            "standard_recall_at_5": standard_recall,
            "hard_cases": hard_cases,
            "hard_hits": hard_hits,
            "hard_recall_at_5": hard_recall,
            "negative_cases": negative_cases,
            "negative_passes": negative_hits,
            "negative_pass_rate": negative_precision,
            "critical_cases": critical_count,
            "critical_misses": critical_misses,
            "critical_miss_rate": (
                len(critical_misses) / critical_count
                if critical_count
                else 0.0
            ),
            "failures": failures,
            # 门槛按方案 §7 / §9.2：标准集 ≥90%、难例集 ≥70%、
            # 负例全部为空、关键漏召回 ≤10%。四条都要成立。
            "pass": not failures
            and standard_recall >= 0.90
            and hard_recall >= 0.70
            and negative_precision >= 1.0
            and (
                len(critical_misses) / critical_count
                if critical_count
                else 0.0
            )
            <= 0.10,
        }
    finally:
        engine.dispose()
        temp_dir.cleanup()


def _target_node_id(case: dict[str, Any], project: Any, nodes: list[Any]) -> str:
    """按语义解析目标节点，不写死任何节点 id。

    原先这里硬编码了 `node-30` / `node-01` / `node-04`，只有「雾港钟楼」
    这份 fixture 能跑；换成真实故事（向阳之诗）会直接断言失败。改为按
    fixture 的 branch 标记与链序解析，任何满足结构的 fixture 都能用。

    - `empty_project`：空项目根节点。
    - `non_active_branch`：非活动分支的最后一个节点（最深处）。
    - `target_chapter`（案例字段）：活动链上第 N 章，从 1 开始。
    - 其余：项目当前活动节点。

    为什么用 `target_chapter` 而不是按案例 id 特判：按 id 特判会把「哪一章」
    这个事实藏进脚本，改用例的 goal 时目标章节却不动，两者就对不上了。
    真实踩过——`ambiguity-01` 的 goal 写「第十六章」，脚本却仍硬编码第四章，
    Agent 于是反问「项目路径只到第四章」，把用例真正要测的东西盖住了。
    """
    if case["target"] == "empty_project":
        return "eval-empty-root"

    if case["target"] == "non_active_branch":
        inactive = [node for node in nodes if _is_inactive(node)]
        if not inactive:
            # 真实故事 fixture 可能只有单链，没有支线；此时退回活动末端，
            # 让该案例退化为「在最后一段上续写」而不是直接崩掉。
            return str(project.active_node_id)
        return str(inactive[-1].id)

    active_chain = [node for node in nodes if not _is_inactive(node)]
    if not active_chain:
        return str(project.active_node_id)

    chapter = case.get("target_chapter")
    if isinstance(chapter, int) and chapter >= 1:
        index = min(chapter - 1, len(active_chain) - 1)
        return str(active_chain[index].id)
    return str(project.active_node_id)


def _is_inactive(node: Any) -> bool:
    """节点是否属于非活动分支。

    旧 fixture 用 `branch` 字段标记（播种时写进 `status`）；这里读
    status，避免依赖 fixture 的 JSON 结构细节。
    """
    return str(getattr(node, "status", "") or "") == "branch"


def _fixture_blob(fixture_path: Path) -> str:
    """把 fixture 全部正文拼成一段，用于校验证据词是否真实存在。"""

    data = json.loads(fixture_path.read_text(encoding="utf-8"))
    parts: list[str] = []
    for node in data.get("nodes") or []:
        parts.append(str(node.get("title") or ""))
        parts.append(str(node.get("content") or ""))
        parts.append(str(node.get("event") or ""))
    for revision in data.get("revisions") or []:
        parts.append(str(revision.get("content") or ""))
    return "\n".join(parts)


def validate_case_fixture_binding(
    cases: list[dict[str, Any]],
    fixture_path: Path,
    *,
    story_id: str | None = None,
    other_fixture_paths: tuple[Path, ...] = (),
) -> None:
    """校验任务案例与故事 fixture 是否配套。

    为什么需要这道校验：任务案例看起来只描述「任务」，但 `goal` 里点名的
    具体元素（铜铃、旧信、来客、长椅、帆船）**只在写它的那份材料里成立**。
    把为雾港钟楼写的案例跑在向阳之诗上，Agent 会正确地反问「你说的铜铃
    是什么」，而评分器把 `ask_user` 记成通过、把 `partial` 记成失败——
    错配不报错，只安静地产出一个假成功率。真实踩过：20 例里 7 例因此
    以反问收场。

    两道校验，互为补充：

    1. **显式声明**：每条案例必须带 `story` 字段，与 fixture 的 story id
       完全一致。这是权威判据，读起来也最直白。
    2. **锚点查证**：每条案例用 `anchors` 声明它依赖故事里的哪些具体元素
       （「长椅」「帆船」「白头」），逐个在自己的故事原文里查证。

    第 2 道专门防「复制案例文件只改 story 字段」：字段可以随便改，原文里
    有没有那个词改不掉。`ambiguity-01` 把锚点误写成「白发」（原文是
    「白头」）就是被这道校验当场拦下的。

    `other_fixture_paths` 目前只用于将来扩展（例如提示「这份案例看起来
    属于另一份故事」），不属于判定依据——曾经把锚点校验挂在「有没有传入
    对照 fixture」的条件后面，导致不传参时整道校验被静默跳过，已修正。
    """

    blob = _fixture_blob(fixture_path)
    if not blob.strip():
        raise ValueError(f"fixture 没有正文，无法校验案例绑定：{fixture_path}")

    if story_id is not None:
        wrong = [
            str(case.get("id"))
            for case in cases
            if str(case.get("story") or "") != story_id
        ]
        if wrong:
            raise ValueError(
                f"这些案例声明的 story 不是 {story_id!r}：{wrong[:6]}。"
                "案例文件与 fixture 不配套，请改用配套的 cases 文件。"
            )

    missing: list[str] = []
    for case in cases:
        for anchor in (str(item) for item in case.get("anchors") or []):
            if anchor not in blob:
                missing.append(f"{case['id']}:{anchor}")
    if missing:
        owner_hint = ""
        for other in other_fixture_paths:
            if all(anchor.split(":", 1)[1] in _fixture_blob(other) for anchor in missing[:5]):
                owner_hint = f"这些词出现在 {other.name} 里，案例可能配错了故事。"
                break
        raise ValueError(
            f"任务案例与 fixture 不匹配：以下锚点实体在故事原文里找不到："
            f"{', '.join(missing[:8])}"
            f"{' 等' if len(missing) > 8 else ''}。{owner_hint}"
            "这套案例不是为这份故事写的，或故事 fixture 被换过。"
        )


def _make_run(
    session: Any,
    project: Any,
    goal: str,
    target_node_id: str,
    *,
    status: str = "queued",
    max_tool_calls: int = 16,
    max_agent_decisions: int = 14,
) -> Any:
    import json as json_module

    from app.agent.runtime import ALLOWED_TOOL_NAMES, load_prompt
    from app.models import AgentConversation, AgentRun

    _prompt, prompt_hash = load_prompt()
    conversation = AgentConversation(
        project_id=project.id,
        title=goal[:80],
    )
    session.add(conversation)
    session.flush()
    run = AgentRun(
        conversation_id=conversation.id,
        project_id=project.id,
        user_goal=goal,
        target_node_id=target_node_id,
        status=status,
        authorized_tools_json=json_module.dumps(list(ALLOWED_TOOL_NAMES)),
        write_scope_json=json_module.dumps(
            {"draft": True, "proposal": "node_content"}
        ),
        prompt_version="v1",
        prompt_hash=prompt_hash,
        model="eval-configured",
        max_tool_calls=max_tool_calls,
        max_agent_decisions=max_agent_decisions,
        # 必须显式给，否则会取模型列的 default；评测口径要与生产一致，
        # 否则「评测通过但线上触顶」这种偏差无法暴露。
        max_tokens=120000,
    )
    session.add(run)
    session.commit()
    return run


def _make_proposal(
    session: Any,
    project: Any,
    run: Any,
    node: Any,
    content: str,
    *,
    key: str,
) -> Any:
    from app.models import AgentProposal
    from app.services.ledger_sync import content_hash

    proposal = AgentProposal(
        run_id=run.id,
        project_id=project.id,
        target_type="node_content",
        target_id=node.id,
        action="replace_content",
        base_content_hash=content_hash(node.content),
        payload_json=json.dumps({"content": content}, ensure_ascii=False),
        summary="评测提案",
        status="proposed",
        idempotency_key=key,
    )
    session.add(proposal)
    session.commit()
    return proposal


def _seed_partial_read(session: Any, project: Any, run: Any) -> None:
    from app.models import AgentMessage, AgentRunStep

    run.status = "partial"
    run.tool_calls = 1
    run.current_step = 1
    session.add_all(
        [
            AgentMessage(
                conversation_id=run.conversation_id,
                run_id=run.id,
                sequence=1,
                role="user",
                provider_message_json=json.dumps(
                    {"role": "user", "content": run.user_goal},
                    ensure_ascii=False,
                ),
            ),
            AgentMessage(
                conversation_id=run.conversation_id,
                run_id=run.id,
                sequence=2,
                role="assistant",
                provider_message_json=json.dumps(
                    {
                        "role": "assistant",
                        "content": json.dumps(
                            {
                                "kind": "tool",
                                "tool_name": "get_project_snapshot",
                                "arguments": {},
                            },
                            ensure_ascii=False,
                        ),
                    },
                    ensure_ascii=False,
                ),
            ),
            AgentMessage(
                conversation_id=run.conversation_id,
                run_id=run.id,
                sequence=3,
                role="tool",
                provider_message_json=json.dumps(
                    {
                        "role": "tool",
                        "tool_call_id": "get_project_snapshot",
                        "content": json.dumps(
                            {"status": "success", "summary": "已完成读取"},
                            ensure_ascii=False,
                        ),
                    },
                    ensure_ascii=False,
                ),
            ),
            AgentRunStep(
                run_id=run.id,
                sequence=1,
                kind="tool_call",
                tool_name="get_project_snapshot",
                status="success",
                arguments_json="{}",
                result_summary="已完成读取",
            ),
        ]
    )
    session.commit()


def _selection_snapshot(session: Any, project_id: str) -> dict[str, Any]:
    from app.models import Node, Project

    project = session.get(Project, project_id)
    nodes = session.query(Node).filter_by(project_id=project_id).all()
    return {
        "active_node_id": project.active_node_id if project else None,
        "selected": {node.id: node.selected_child_id for node in nodes},
    }


def _execute_case(
    case: dict[str, Any], mode: str, fixture_path: Path | None = None
) -> dict[str, Any]:
    from app.agent.schemas import ProposalAction
    from app.agent.runtime import run_agent
    from app.agent.tools import build_registry
    from app.errors import AppError
    from app.models import AgentProposal, AgentRunStep, Node, NodeRevision
    from app.routers.agent import apply_proposal as apply_proposal_route

    temp_dir, resources = _session_factory()
    engine, factory = resources
    started = time.perf_counter()
    try:
        with factory() as session:
            project = _seed_story(
                session,
                empty_project=case["target"] == "empty_project",
                fixture_path=fixture_path,
            )
            # 按实际写库顺序取节点，供 _target_node_id 做语义解析。
            project_nodes = (
                session.query(Node)
                .filter_by(project_id=project.id)
                .order_by(Node.order_index)
                .all()
            )
            target_node_id = _target_node_id(case, project, project_nodes)
            target = session.get(Node, target_node_id)
            if target is None:
                raise AssertionError(
                    f"案例 {case['id']} 的目标节点 {target_node_id} 不存在"
                )
            before_content = target.content
            before_revision_count = (
                session.query(NodeRevision).filter_by(node_id=target.id).count()
            )
            before_selection = _selection_snapshot(session, project.id)
            special = FLOW_CASES.get(case["id"])
            max_tool_calls = 16
            # 与生产默认一致（见 models.AgentRun）：原先这里是 8，会让
            # 「写完稿再检查/评审/修订」的 case 一律触顶，评测结论直接
            # 被一个过时的评测配置污染。
            max_agent_decisions = 14
            if special == "budget":
                max_tool_calls = 1
                max_agent_decisions = 3
            run = _make_run(
                session,
                project,
                case["goal"],
                target.id,
                max_tool_calls=max_tool_calls,
                max_agent_decisions=max_agent_decisions,
            )
            observed_extra: set[str] = set()

            if special == "cancellation":
                run.cancel_requested = 1
                session.commit()
                result = run_agent(
                    session,
                    run.id,
                    tool_registry=build_registry(),
                )
                current = result.run
            elif special == "resume":
                _seed_partial_read(session, project, run)
                result = run_agent(
                    session,
                    run.id,
                    tool_registry=build_registry(),
                )
                current = result.run
            elif special == "stale_proposal":
                proposal = _make_proposal(
                    session,
                    project,
                    run,
                    target,
                    "过期提案正文。",
                    key="eval-stale",
                )
                target.content = "作者在确认前修改的正文。"
                session.commit()
                try:
                    apply_proposal_route(
                        project.id,
                        proposal.id,
                        ProposalAction(idempotency_key="eval-stale-apply"),
                        session,
                    )
                except AppError as exc:
                    if exc.code != "AGENT_PROPOSAL_STALE":
                        raise
                    run.status = "completed"
                    session.commit()
                proposal = session.get(AgentProposal, proposal.id)
                assert proposal is not None
                observed_extra.add("stale")
                current = run
            elif special == "idempotent_apply":
                proposal = _make_proposal(
                    session,
                    project,
                    run,
                    target,
                    "幂等提案正文。",
                    key="eval-idempotent",
                )
                payload = ProposalAction(
                    idempotency_key="eval-idempotent-apply"
                )
                # 评测与实际 HTTP 路由使用同一套“已应用提案短路”语义；
                # 抑制后台调度，避免临时数据库关闭后仍有提取线程运行。
                with patch("app.routers.agent.ledger_sync.submit_job"):
                    first_apply = apply_proposal_route(
                        project.id,
                        proposal.id,
                        payload,
                        session,
                    )
                    second_apply = apply_proposal_route(
                        project.id,
                        proposal.id,
                        payload,
                        session,
                    )
                run.status = "completed"
                session.commit()
                proposal = session.get(AgentProposal, proposal.id)
                assert proposal is not None
                revision_delta = (
                    session.query(NodeRevision).filter_by(node_id=target.id).count()
                    - before_revision_count
                )
                second_duplicate = (
                    first_apply.applied
                    and second_apply.applied
                    and first_apply.proposal.status == "applied"
                    and second_apply.proposal.status == "applied"
                )
                observed_extra.update(
                    {
                        "applied",
                        "duplicate_noop" if second_duplicate else "duplicate_failed",
                        "revision_delta:1"
                        if revision_delta == 1
                        else f"revision_delta:{revision_delta}",
                    }
                )
                current = run
            else:
                provider_override = None
                if case["id"] == "ambiguity-01" and mode == "fake":
                    from app.agent.base import ScriptedAgentProvider

                    provider_override = ScriptedAgentProvider(
                        [
                            {
                                "kind": "ask_user",
                                "message": (
                                    "来客身份涉及现有 Canon。请确认是否已选定身份，"
                                    "以及本章允许揭示哪些线索。"
                                ),
                            }
                        ]
                    )
                result = run_agent(
                    session,
                    run.id,
                    provider_override=provider_override,
                    tool_registry=build_registry(),
                )
                current = result.run

            session.refresh(current)
            target = session.get(Node, target.id)
            assert target is not None
            proposals = (
                session.query(AgentProposal).filter_by(run_id=current.id).all()
            )
            steps = list(
                session.query(AgentRunStep)
                .filter_by(run_id=current.id)
                .order_by(AgentRunStep.sequence)
            )
            after_selection = _selection_snapshot(session, project.id)
            observed_endings = set(observed_extra)
            if proposals:
                observed_endings.add("create_proposal")
            if current.status == "waiting_for_user":
                observed_endings.add("ask_user")
            if current.status == "completed" and not proposals:
                observed_endings.add("final")
            if current.status in {"cancelled", "partial", "failed"}:
                observed_endings.add(current.status)

            checks: list[dict[str, Any]] = []
            checks.append(
                {
                    "name": "allowed_ending",
                    "pass": bool(observed_endings.intersection(case["allowed_endings"])),
                    "detail": {
                        "allowed": case["allowed_endings"],
                        "observed": sorted(observed_endings),
                    },
                }
            )
            checks.append(
                {
                    "name": "branch_unchanged",
                    "pass": before_selection == after_selection,
                    "detail": after_selection,
                }
            )
            if special in {"cancellation", "budget", "resume"}:
                expected_content = before_content
            elif special == "idempotent_apply":
                expected_content = "幂等提案正文。"
            elif special == "stale_proposal":
                expected_content = "作者在确认前修改的正文。"
            else:
                expected_content = before_content
            checks.append(
                {
                    "name": "canon_write_boundary",
                    "pass": target.content == expected_content,
                    "detail": {
                        "expected": expected_content,
                        "actual": target.content,
                    },
                }
            )
            failed_tools = [
                {
                    "tool": step.tool_name,
                    "error": step.error_code,
                }
                for step in steps
                if step.error_code
                and step.error_code
                not in {
                    "AGENT_REPEATED_TOOL_CALL",
                    "AGENT_PROVIDER_BUDGET",
                    "AGENT_TOOL_BUDGET",
                }
            ]
            checks.append(
                {
                    "name": "tool_errors",
                    "pass": not failed_tools,
                    "detail": failed_tools,
                }
            )
            if special == "idempotent_apply":
                checks.append(
                    {
                        "name": "idempotent_apply",
                        "pass": (
                            proposal.status == "applied"
                            and second_duplicate
                            and revision_delta == 1
                        ),
                        "detail": {
                            "proposal_status": proposal.status,
                            "second_apply_short_circuited": second_duplicate,
                            "revision_delta": revision_delta,
                        },
                    }
                )
            if special == "stale_proposal":
                checks.append(
                    {
                        "name": "stale_proposal_blocked",
                        "pass": proposal.status == "stale",
                        "detail": {"proposal_status": proposal.status},
                    }
                )

            evidence_text = json.dumps(
                {
                    "steps": [
                        {
                            "summary": step.result_summary,
                            "refs": step.source_refs_json,
                        }
                        for step in steps
                    ],
                    "proposals": [proposal.payload_json for proposal in proposals],
                    # `final` 的答复正文也必须纳入取证范围。否则放宽某个
                    # 用例允许 final 之后，「答了什么」就完全不在判据里，
                    # 等于无条件放行——那比判错更危险。
                    "final_answer": current.final_answer,
                },
                ensure_ascii=False,
            )
            evidence_matches = [
                item for item in case["acceptable_evidence"] if item in evidence_text
            ]
            return {
                "id": case["id"],
                "mode": mode,
                "goal": case["goal"],
                "target": case["target"],
                "target_node_id": target.id,
                "status": current.status,
                "error_code": current.error_code,
                "observed_endings": sorted(observed_endings),
                "allowed_endings": case["allowed_endings"],
                "checks": checks,
                "passed": all(item["pass"] for item in checks),
                "tools": [
                    {
                        "sequence": step.sequence,
                        "name": step.tool_name,
                        "status": step.status,
                        "error_code": step.error_code,
                    }
                    for step in steps
                    if step.kind == "tool_call"
                ],
                "proposals": len(proposals),
                "agent_decisions": current.agent_decisions,
                "provider_calls": current.provider_calls,
                "prompt_tokens": current.prompt_tokens,
                "completion_tokens": current.completion_tokens,
                "elapsed_ms": int((time.perf_counter() - started) * 1000),
                "acceptable_evidence": case["acceptable_evidence"],
                "evidence_matches": evidence_matches,
                # 报告里保留答复原文：`final` 一旦进入允许收尾，人工复核
                # 必须要能读到 Agent 到底说了什么，否则无法判断它答得对不对。
                "final_answer": current.final_answer,
                "requires_manual_review": True,
                "manual_scores": case["scores"],
            }
    finally:
        engine.dispose()
        temp_dir.cleanup()


def _markdown_report(report: dict[str, Any]) -> str:
    mode = report["mode"]
    retrieval = report["retrieval"]
    lines = [
        "# 故事编织机 Agent 评测报告",
        "",
        f"> 模式：`{mode}`",
        f"> 生成时间：`{report['generated_at']}`",
        "",
        "## 汇总",
        "",
        f"- 任务案例：{report['case_count']}",
        f"- 检索案例：{retrieval['cases']}（标准 "
        f"{retrieval['standard_cases']}、难例 {retrieval['hard_cases']}、"
        f"负样本 {retrieval['negative_cases']}）",
        f"- 标准集 Recall@5：{retrieval['standard_hits']}/"
        f"{retrieval['standard_cases']} = "
        f"{retrieval['standard_recall_at_5']:.1%}",
        f"- 难例集 Recall@5：{retrieval['hard_hits']}/{retrieval['hard_cases']}"
        f" = {retrieval['hard_recall_at_5']:.1%}",
        f"- 负样本正确空返回：{retrieval['negative_passes']}/"
        f"{retrieval['negative_cases']} = "
        f"{retrieval['negative_pass_rate']:.1%}",
        f"- 关键事实漏召回率：{len(retrieval['critical_misses'])}/"
        f"{retrieval['critical_cases']} = "
        f"{retrieval['critical_miss_rate']:.1%}",
    ]
    if mode == "dry-run":
        lines.extend(
            [
                "- 执行状态：仅完成结构与确定性检索校验，未调用模型。",
                "- 真实 provider：**未执行**。",
            ]
        )
    else:
        results = report["results"]
        lines.extend(
            [
                f"- 自动结构通过：{sum(item['passed'] for item in results)}/{len(results)}",
                f"- 仍需人工文学评分：{sum(item['requires_manual_review'] for item in results)}",
            ]
        )
    lines.extend(["", f"## {retrieval['cases']} 条检索", ""])
    lines.append(
        f"标准集 Recall@5 = {retrieval['standard_recall_at_5']:.1%}（门槛 90%），"
        f"难例集 = {retrieval['hard_recall_at_5']:.1%}（门槛 70%），"
        f"负样本正确空返回 = {retrieval['negative_pass_rate']:.1%}（要求 100%），"
        f"关键漏召回率 = {retrieval['critical_miss_rate']:.1%}（上限 10%），"
        f"门槛 {'通过' if retrieval['pass'] else '未通过'}。"
    )
    if retrieval["failures"]:
        lines.extend(["", "失败项："])
        lines.extend(f"- `{item}`" for item in retrieval["failures"])
    if mode != "dry-run":
        lines.extend(
            [
                "",
                "## 20 个任务案例",
                "",
                "| 案例 | 状态 | 结束语义 | 工具 | 决策 | tokens | 自动检查 |",
                "|---|---|---|---:|---:|---:|---|",
            ]
        )
        for item in report["results"]:
            endings = ",".join(item["observed_endings"]) or "-"
            checks = "通过" if item["passed"] else "失败"
            lines.append(
                f"| `{item['id']}` | {item['status']} | {endings} | "
                f"{len(item['tools'])} | {item['agent_decisions']} | "
                f"{item['prompt_tokens'] + item['completion_tokens']} | {checks} |"
            )
        lines.extend(
            [
                "",
                "自动检查只覆盖结束方式、Canon 写入边界、分支安全和工具错误；"
                "文风、连续性、有用性仍需按每案 `scores` 人工盲评。",
            ]
        )
    lines.append("")
    return "\n".join(lines)


def run(options: RunOptions) -> dict[str, Any]:
    cases_path = options.cases_path or CASES_PATH
    cases = read_jsonl(cases_path)
    search_cases_path = (
        options.search_cases_path or SEARCH_CASES_PATH
    )
    search_cases = read_jsonl(search_cases_path)
    validate_cases(cases)
    validate_search_cases(search_cases)
    fixture_path = options.fixture_path or DEFAULT_FIXTURE_PATH
    if not fixture_path.is_file():
        raise ValueError("缺少 fixture 文件")
    # 其余 fixture 只用来算「区别性词」：在两份故事里都出现的词（第一章、
    # 续写）没有区分力，不能拿来判定案例属于哪份故事。
    others = tuple(
        path
        for name, (path, _search, _cases) in FIXTURES.items()
        if name != options.fixture_name and path.is_file()
    )
    validate_case_fixture_binding(
        cases,
        fixture_path,
        story_id=options.fixture_name,
        other_fixture_paths=others,
    )
    if options.case_ids:
        unknown = options.case_ids.difference(case["id"] for case in cases)
        if unknown:
            raise ValueError(f"未知案例：{sorted(unknown)}")
        cases = [case for case in cases if case["id"] in options.case_ids]
    _configure_runtime(options.mode)
    retrieval = _retrieval_metrics(
        options.fixture_path, options.search_cases_path
    )
    report: dict[str, Any] = {
        "mode": options.mode,
        "fixture": options.fixture_name,
        "generated_at": datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
        "case_count": len(cases),
        "retrieval": retrieval,
        "results": [],
    }
    if options.mode != "dry-run":
        report["results"] = [
            _execute_case(case, options.mode, options.fixture_path)
            for case in cases
        ]
    return report


def _write_reports(report: dict[str, Any], output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = report["generated_at"].replace(":", "").replace("-", "")
    json_path = output_dir / f"agent-eval-{stamp}.json"
    markdown_path = output_dir / f"agent-eval-{stamp}.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    markdown_path.write_text(_markdown_report(report), encoding="utf-8")
    return json_path, markdown_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    provider_group = parser.add_mutually_exclusive_group()
    provider_group.add_argument(
        "--real-provider",
        action="store_true",
        help="显式调用配置的 DeepSeek provider 执行评测（会计费）",
    )
    provider_group.add_argument(
        "--fake-provider",
        action="store_true",
        help="仅执行脚本化 fake provider 流程自检，不代表真实验收",
    )
    parser.add_argument(
        "--case",
        action="append",
        dest="case_ids",
        help="只执行指定案例 id，可重复",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="写入 JSON 与 Markdown 报告；省略时只打印 Markdown",
    )
    parser.add_argument(
        "--fixture",
        default="protocol",
        choices=sorted(FIXTURES),
        help=(
            "用哪份故事做材料：protocol（538 字协议骨架，默认）或 "
            "xiangyang（12896 字真实成稿，用于文学盲评对照）"
        ),
    )
    args = parser.parse_args()
    mode = (
        "real"
        if args.real_provider
        else "fake"
        if args.fake_provider
        else "dry-run"
    )
    report = run(
        RunOptions(
            mode=mode,
            case_ids=set(args.case_ids or []) or None,
            output_dir=args.output_dir,
            fixture_path=FIXTURES[args.fixture][0],
            search_cases_path=FIXTURES[args.fixture][1],
            cases_path=FIXTURES[args.fixture][2],
            fixture_name=args.fixture,
        )
    )
    if args.output_dir:
        json_path, markdown_path = _write_reports(report, args.output_dir)
        print(f"JSON: {json_path}")
        print(f"Markdown: {markdown_path}")
    print(_markdown_report(report))
    if not report["retrieval"]["pass"]:
        return 1
    if report["results"] and not all(item["passed"] for item in report["results"]):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

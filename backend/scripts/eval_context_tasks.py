"""隔离虚构作品下的分任务上下文审计；不读取真实作品、不调用模型。
运行（backend 目录）：.venv/Scripts/python.exe -m scripts.eval_context_tasks
"""
from __future__ import annotations
import json
import tempfile
from pathlib import Path
from sqlalchemy.orm import Session
from app.db import create_engine_for, init_db
from app.models import BeatCard, NarrativeFact, Node, Project
from app.schemas import GenerationSettings
from app.llm.context_pack import build_content_context, render_fact_block
from app.services import ledger

def run() -> dict:
    with tempfile.TemporaryDirectory(prefix="loom-context-audit-") as d:
        engine = create_engine_for("sqlite:///" + (Path(d) / "audit.db").as_posix())
        init_db(engine)
        try:
            with Session(engine) as session:
                project = Project(title="审计虚构作品")
                session.add(project)
                session.flush()
                nodes = []
                for i in range(40):
                    row = Node(
                        project_id=project.id, title=f"第{i+1}章",
                        summary="红帆船回忆" if i == 39 else f"第{i+1}章事件",
                        parent_id=nodes[-1].id if nodes else None,
                        content=("他看着积木拼成的红帆船。" if i == 0 else "") + "测试前文。" * 280,
                    )
                    session.add(row)
                    session.flush()
                    nodes.append(row)
                for i in range(500):
                    session.add(NarrativeFact(
                        project_id=project.id, subject_type="prop",
                        subject_name="红帆船" if i == 0 else f"普通物件{i}", predicate=f"属性{i}",
                        value="积木帆船真实信息" if i == 0 else "背景细节" * 20,
                        source="author", valid_from_node=nodes[0].id,
                    ))
                session.add(BeatCard(
                    project_id=project.id, node_id=nodes[-1].id,
                    title="重新摆放积木帆船", status="planned",
                ))
                session.flush()
                facts, _, _ = ledger.collect_valid(session, project.id, nodes, nodes[-1].id)
                result = {"raw_valid_fact_count": len(facts),
                          "raw_fact_block_chars": len(render_fact_block(facts, nodes))}
                for mode in ("generate", "polish"):
                    ctx = build_content_context(
                        session=session, project=project, node=nodes[-1], active_path=nodes,
                        mode=mode, settings=GenerationSettings(constraints="不得改变物件的真实材质"),
                        instruction="围绕红帆船，保持情节事实",
                    )
                    block = ctx.block("ledger_facts")
                    result[mode] = {
                        "actual_input_chars": ctx.total_chars,
                        "estimated_input_tokens": ctx.total_estimated_tokens,
                        "selected_fact_count": len(block.source_refs),
                        "selected_fact_chars": len(block.text),
                        "related_history": bool(ctx.block("related_memory")),
                        "beats": bool(ctx.block("beat_cards")),
                        "adjacent_chars": len(ctx.block("adjacent_chapters").text),
                        "source_preserved": "不得改变物件的真实材质" in ctx.user,
                        "key_fact_preserved": "积木帆船真实信息" in ctx.user,
                        "degraded": ctx.degraded,
                    }
                return result
        finally:
            engine.dispose()

if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))

"""Pure refits remain pure; a real send validates the same frozen inputs."""
import pytest
from sqlalchemy import event
from app.config import get_settings
from app.errors import AppError
from app.llm import context_pack
from app.llm.continuation_limits import prepare_input
from app.models import Node, Project
from app.path_service import compute_path_to_node
from app.services.content_generation import generate_once
from test_completeness_pipeline import set_on
from test_concurrent_snapshot_boundaries import actual_change, seeded


def test_refits_zero_sql_and_actual_stale_send_rejected_before_creation_or_count(
    client, db_session, session_factory, monkeypatch
):
    set_on(monkeypatch)
    pid, ids, target, item = seeded(client, db_session, "fact")
    cfg = get_settings()
    monkeypatch.setattr(cfg, "max_output_tokens", 100)
    engine = session_factory.kw["bind"]
    queries = []
    def sql(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            queries.append(statement)
    event.listen(engine, "before_cursor_execute", sql)
    try:
        with session_factory() as db:
            project, node = db.get(Project, pid), db.get(Node, target)
            path = compute_path_to_node(db, project, node)
            ctx = context_pack.build_content_context(
                session=db, project=project, node=node, active_path=path,
                mode="generate", instruction="温岚继续整理来信。", use_author_preferences=True)
            prepared = context_pack.fit_context_user(ctx)
            # An independent author update must not make speculative sizing
            # query the DB, nor allow stale material to reach a real call.
            actual_change(session_factory, pid, ids, item, "fact")
            queries.clear()
            endpoint = "nodes:content:generate"
            for window in (65536, 12000, 8000, 6500):
                monkeypatch.setattr(cfg, "content_model_windows", {cfg.llm_model: window})
                assert prepare_input(cfg, endpoint, ctx.system, prepared, "", 100)
            assert not queries
            creation, counted = [], []
            def provider_factory(settings):
                creation.append(True)
                pytest.fail("provider created for a request that must be refused")
            def before_provider_call():
                counted.append(True)
            monkeypatch.setattr(cfg, "content_model_windows", {cfg.llm_model: 65536})
            with pytest.raises(AppError) as exc:
                generate_once(project=project, session=db, endpoint=endpoint, system=ctx.system,
                    user=prepared, provider_factory=provider_factory, before_provider_call=before_provider_call)
            assert exc.value.status_code == 409 and exc.value.code == "CONTEXT_SOURCE_CHANGED"
            assert len(queries) > 0 and creation == counted == []
    finally:
        event.remove(engine, "before_cursor_execute", sql)

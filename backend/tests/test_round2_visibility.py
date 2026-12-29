"""Explicit permissions are bound to the object being revealed (P03–P05)."""
import json

import pytest

from app.config import get_settings
from test_continuation_scope_http import capture, run, seed
from test_remediation_visibility import event, relation


@pytest.mark.parametrize("mode", ["legacy", "shadow", "candidate"])
@pytest.mark.parametrize("instruction", [
    "本章揭露林默与许东调查的盗窃案真相。",
    "本章揭露林默与许东的真实关系吗？",
    "如果本章揭露林默与许东的真实关系，会发生什么？",
    "如果条件成熟，本章揭露林默与许东的真实关系。",
    "本章揭露林默与许东的真实关系，怎么样？",
    "本章揭露林默与许东的秘密行动经过。",
])
def test_mentions_are_not_authorization(client, db_session, monkeypatch, mode, instruction):
    p, a, _, n = seed(db_session)
    n.summary = "林默和许东走出车站。"
    secret = "红铜铃藏在门框内"
    relation(db_session, p, a, truth=secret)
    db_session.commit()
    monkeypatch.setattr(get_settings(), "continuation_strategy", mode)
    calls = capture(monkeypatch)
    result = run(client, n, instruction=instruction)
    assert calls and all(secret not in system+user and "可以揭穿" not in user for system, user, _ in calls)
    assert secret not in json.dumps(result["context_manifest"], ensure_ascii=False)


@pytest.mark.parametrize("mode", ["legacy", "shadow", "candidate"])
def test_pair_names_require_whole_object(client, db_session, monkeypatch, mode):
    p, a, _, n = seed(db_session)
    n.summary = "林默、许东明和许东在码头碰面。"
    secret = "红铜铃藏在门框内"
    public = "蓝灯鱼来自西岸"
    relation(db_session, p, a, truth=secret)
    relation(db_session, p, a, truth=public, partner="许东明")
    db_session.commit()
    monkeypatch.setattr(get_settings(), "continuation_strategy", mode)
    calls = capture(monkeypatch)
    run(client, n, instruction="本章揭露林默与许东明的真实关系。")
    assert calls and all(secret not in system+user and public in user for system, user, _ in calls)


@pytest.mark.parametrize("mode", ["legacy", "shadow", "candidate"])
@pytest.mark.parametrize("constraint", [
    "本章不打算公开林默与许东的真实关系。",
    "本章请不要把林默与许东的真实关系说出去。",
    "本章不得以任何形式透露林默与许东的真实关系。",
    "本章取消揭露林默与许东的真实关系。",
])
def test_veto_with_intervening_words(client, db_session, monkeypatch, mode, constraint):
    p, a, _, n = seed(db_session)
    n.summary = "林默和许东走出车站。"
    secret = "红铜铃藏在门框内"
    r = relation(db_session, p, a, truth=secret)
    event(db_session, p, a, n, r, text="本章揭示：" + secret)
    db_session.commit()
    monkeypatch.setattr(get_settings(), "continuation_strategy", mode)
    calls = capture(monkeypatch)
    result = run(client, n, instruction="接着写。", settings={"constraints": constraint})
    assert calls and all(secret not in system+user and "可以揭穿" not in user for system, user, _ in calls)
    assert secret not in json.dumps(result["context_manifest"], ensure_ascii=False)


@pytest.mark.parametrize("mode", ["legacy", "shadow", "candidate"])
def test_explicit_secret_value_is_protected_even_without_field_label(client, db_session, monkeypatch, mode):
    p, a, b, n = seed(db_session)
    n.summary = "林默和许东走出车站。"
    secret = "紫芒锚纹"
    r = relation(db_session, p, a, truth=f"约定的暗号为“{secret}”。")
    event(db_session, p, a, n, r, bound=False, text="林默的暗号：" + secret)
    b.content = "车票反面写着" + secret + "。"
    db_session.commit()
    monkeypatch.setattr(get_settings(), "continuation_strategy", mode)
    calls = capture(monkeypatch)
    result = run(client, n, instruction="接着写。", settings={"reference_text": "暗号是" + secret})
    assert calls and all(secret not in system+user for system, user, _ in calls)
    assert secret not in json.dumps(result["context_manifest"], ensure_ascii=False)

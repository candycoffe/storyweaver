"""盲评打包与分析脚本的回归测试。

这两个脚本不参与产品运行时，但**错了不会被任何东西发现**：盲评只跑一次，
统计口径错了就是一次性把结论做错，而且只有三五个数据点，没人能靠肉眼看出
α 算反了。所以这里钉三件事：

1. α 的数值与官方 `krippendorff` 包一致（开发时逐位对过 0.9.0，含缺失数据）；
2. 打包不许泄漏来源——这是硬门槛，泄漏了整轮作废；
3. 分析脚本不许对空评分表做插补，也不许把不同评分者的编号混起来。
"""

from __future__ import annotations

import csv
import json
import random
import re
from pathlib import Path

import pytest

from scripts.analyze_blind_scores import _alpha, alpha_ordinal, _read_sheets
from scripts import build_blind_packet

BACKEND_ROOT = Path(__file__).resolve().parents[1]
EVAL_DIR = BACKEND_ROOT / "tests" / "eval"


def _packet_dir(tmp_path: Path) -> Path:
    """生成一份盲评包到临时目录。

    直接调用脚本函数而不是 subprocess：要能断言中间产物的内容，也要能在
    生成失败时看到具体是哪个文件泄漏。
    """
    out = tmp_path / "盲评包"
    drafts = build_blind_packet._load_drafts(list(build_blind_packet.DEFAULT_DRAFTS))
    out.mkdir(parents=True)
    (out / "前情提要.md").write_text(
        build_blind_packet._build_context_doc(), encoding="utf-8"
    )
    for index in (1, 2):
        rng = random.Random(f"test:rater{index}")
        pairs = build_blind_packet._assign_codes(rng, drafts)
        folder = out / f"评分者{index:02d}"
        folder.mkdir()
        (folder / "稿件包.md").write_text(
            build_blind_packet._render_packet(pairs), encoding="utf-8"
        )
        build_blind_packet._write_sheet(folder / "评分表.csv", pairs)
    return out


def test_alpha_matches_reference_values() -> None:
    """五组样例的期望值来自 krippendorff 0.9.0（ordinal）。

    数值写死而不 import 那个包：它只是开发期校验工具，不该变成项目依赖。
    """
    cases = [
        ([[3, 3, 3], [2, 2, 2], [5, 5, 5], [1, 1, 1]], 1.0),
        ([[1, 2, 3], [2, 4, 5], [3, 1, 4], [5, 3, 2]], -0.07333333333333336),
        ([[3, 3], [2, 4], [5, 4]], 0.2676767676767677),
        ([[3, None, 4], [2, 2, None], [5, 5, 5], [1, None, 1]], 0.9844054580896686),
        ([[3, 4], [2, 2], [5, 4], [1, 1]], 0.9027777777777777),
    ]
    for units, expected in cases:
        assert alpha_ordinal(units) == pytest.approx(expected, abs=1e-9)


def test_alpha_uses_ordinal_not_interval_metric() -> None:
    """确认用的确实是序数度量，不是等距。

    分量分布偏斜时两种度量才会分岔：三人都给 5、其中一人给 1 时，序数
    度量把 5 与 1 看作「中间隔了三档」，权重取决于中间档的边际频次；
    等距度量则一律按 (5-1)² = 16 计。本例序数 0.731、等距 0.304。

    为什么值得专门钉：rubric 是 1–5 的序数量表，「3 分与 4 分的差距」和
    「1 分与 2 分的差距」在语义上并不相等。用等距会系统性低估一致性——
    评审看到 α=0.30 会以为评分者各说各话，实际是度量选错了。
    """
    # 典型情形：多数人认为「都不错」，个别人给了很低的 1 分。
    units = [
        [5, 5, 5],
        [5, 5, 5],
        [1, 4, 4],
        [4, 1, 4],
        [5, 5, 4],
        [4, 4, 4],
    ]
    ordinal = alpha_ordinal(units)
    interval = _alpha(units, ordinal=False)
    assert ordinal == pytest.approx(0.73083, abs=1e-4)
    assert interval == pytest.approx(0.30388, abs=1e-4)
    assert ordinal > interval + 0.3


def test_packet_does_not_leak_sources(tmp_path: Path) -> None:
    packet = _packet_dir(tmp_path)
    drafts = build_blind_packet._load_drafts(list(build_blind_packet.DEFAULT_DRAFTS))
    for path in packet.rglob("*.md"):
        text = path.read_text(encoding="utf-8")
        # 用脚本自己的校验函数，保证测试和实现是同一条规则。
        build_blind_packet._assert_blind(text, drafts, str(path))


def test_sheet_is_blank_and_codes_are_unique(tmp_path: Path) -> None:
    packet = _packet_dir(tmp_path)
    seen: set[str] = set()
    for path in sorted(packet.glob("评分者*/评分表.csv")):
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
        assert rows[0][0] == "稿件编号"
        for row in rows[1:]:
            assert row[0].startswith("稿-")
            assert row[0] not in seen, f"{row[0]} 在不同评分者之间重号"
            seen.add(row[0])
            # 空白表：除编号外全是空串，一个默认分都不许有。
            assert all(cell == "" for cell in row[1:])


def test_rater_order_differs_between_raters(tmp_path: Path) -> None:
    """同一批稿在不同评分者手上顺序必须不同，否则对一下编号就能反推。"""
    packet = _packet_dir(tmp_path)
    orders = []
    for path in sorted(packet.glob("评分者*/稿件包.md")):
        codes = [
            line.removeprefix("## ")
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.startswith("## 稿-")
        ]
        orders.append(codes)
    assert len(orders) == 2
    assert orders[0] != orders[1]


def test_reader_skips_fully_blank_sheets(tmp_path: Path) -> None:
    """一份都没填 = 还没交，跳过。

    「未交」与「交了但缺格」必须分开：未交的跳过，已交却缺格的报错——
    否则一份半成品会被当成完整评分混进统计。真实场景里 3 位评分者只交了
    1 位时，脚本要能按已交的算，而不是被两份空表卡住。
    """
    packet = _packet_dir(tmp_path)
    assert _read_sheets(packet) == []


def test_reader_rejects_partially_blank_scores(tmp_path: Path) -> None:
    """填了一部分、剩下的空着 → 报错；空着不许当 0 分，也不许插补。"""
    packet = _packet_dir(tmp_path)
    sheet = packet / "评分者01" / "评分表.csv"
    with sheet.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle))
    rows[1][1] = "3"  # 只填了 R1
    with sheet.open("w", encoding="utf-8-sig", newline="") as handle:
        csv.writer(handle).writerows(rows)
    with pytest.raises(SystemExit) as excinfo:
        _read_sheets(packet)
    assert "空的" in str(excinfo.value)


def test_reader_rejects_non_integer(tmp_path: Path) -> None:
    packet = _packet_dir(tmp_path)
    sheet = packet / "评分者01" / "评分表.csv"
    with sheet.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle))
    rows[1][1] = "3.5"
    with sheet.open("w", encoding="utf-8-sig", newline="") as handle:
        csv.writer(handle).writerows(rows)
    with pytest.raises(SystemExit) as excinfo:
        _read_sheets(packet)
    assert "整数" in str(excinfo.value)


def test_holdout_answer_matches_fixture_contract() -> None:
    """答案稿必须真的对应留出章，且 fixture 里该章确实是空的。

    这条守的是留出法的前提：答案在 fixture 之外、fixture 里没有答案。
    """
    answer = json.loads(
        (EVAL_DIR / "holdout_answer.json").read_text(encoding="utf-8")
    )
    fixture = json.loads(
        (EVAL_DIR / "story_fixture_holdout.json").read_text(encoding="utf-8")
    )
    assert answer["node_id"] == fixture["holdout"]["holdout_node_id"]
    target = next(
        node for node in fixture["nodes"] if node["id"] == answer["node_id"]
    )
    assert (target.get("content") or "") == ""
    assert target.get("core") is None
    assert len(answer["content"]) == answer["chars"]


def test_context_doc_covers_every_valid_fact() -> None:
    """前情提要必须把「到留出章仍然有效」的事实全给出来。

    漏一条就会有两种误判：评分者看不到某条事实，看到稿件写了就以为它新增
    了设定；或者看不到自己记得的设定，就以为稿件漏了。两种都不是稿件的错。

    数量不写死（台账会随重新抽取变化），只钉「一条不少」。
    """
    doc = build_blind_packet._build_context_doc()
    fixture = json.loads(
        (EVAL_DIR / "story_fixture_holdout.json").read_text(encoding="utf-8")
    )
    ledger = build_blind_packet._load_ledger()
    nodes = fixture["nodes"]
    indexes = {node["id"]: index for index, node in enumerate(nodes)}
    holdout_id = fixture["holdout"]["holdout_node_id"]
    current = indexes[holdout_id]

    valid = [
        item
        for item in ledger["facts"]
        if build_blind_packet._valid_at(item, indexes, current)
    ]
    assert len(valid) >= 50, "有效事实数量异常偏少，先查台账"
    missing = [item["value"] for item in valid if item["value"] not in doc]
    assert missing == []
    # 被 superseded 的旧值不该出现在「已确立的细节」清单里，否则评分者会拿
    # 两条矛盾的设定判分。
    #
    # 只查清单而不查整份文档：清单后面跟着最近三章全文，那里是**原文**，
    # 旧值作为当时的台词出现是正常的（第十三章里她确实说过「我有流泪的
    # 功能」）。把正文也查掉，等于要求作者别写当时该说的话。
    #
    # 判定按「主语 + 谓词」：不同实体的值可能互为子串，按全文字符串查会把
    # 无关事实误报成泄漏。真正会误导人的是「同一主语同一谓词给出两个取值」。
    facts_section = doc.split("## 已确立的细节")[1].split("## ")[0]
    active_by_key = {
        (item["subject_name"], item["predicate"]): item["value"] for item in valid
    }
    conflicting = [
        item
        for item in ledger["facts"]
        if (item.get("status") or "active") != "active"
        and (item["subject_name"], item["predicate"]) in active_by_key
    ]
    assert conflicting, "台账里应当存在被覆盖的旧值，否则这条测试没在测东西"
    for item in conflicting:
        current_value = active_by_key[(item["subject_name"], item["predicate"])]
        # 当前值必须出现在清单里。
        assert current_value in facts_section
        if item["value"] != current_value:
            assert item["value"] not in facts_section, (
                f"{item['subject_name']} 的旧值「{item['value']}」"
                "仍出现在「已确立的细节」里，与当前值矛盾"
            )


def test_context_doc_does_not_leak_the_answer() -> None:
    """前情提要不许出现留出章原文或未来章节的任何一句。

    这条和方法文档 5.1 的硬校验是同一件事，但查的对象不同：那里查
    「提示词」，这里查「发给评分者的材料」。评分者若看到答案，R1/R2 就变成
    抄写比对；更要紧的是，他们会发现「材料里已经写了答案却被要求评稿」，
    从而怀疑整份材料。
    """
    doc = build_blind_packet._build_context_doc()
    answer = json.loads(
        (EVAL_DIR / "holdout_answer.json").read_text(encoding="utf-8")
    )["content"]
    sentences = [part.strip() for part in re.split(r"[。！？\n]", answer)]
    hits = [part for part in sentences if len(part) >= 8 and part in doc]
    assert hits == []

    main = json.loads(
        (EVAL_DIR / "story_fixture_xiangyang.json").read_text(encoding="utf-8")
    )
    future = next(node for node in main["nodes"] if node["id"] == "xy-16")
    future_sentences = [
        part.strip() for part in re.split(r"[。！？\n]", future.get("content") or "")
    ]
    hits = [part for part in future_sentences if len(part) >= 10 and part in doc]
    assert hits == []
    # 未来章的标题与结论也不能出现。
    assert future["title"] not in doc
    assert (future.get("core") or "") not in doc
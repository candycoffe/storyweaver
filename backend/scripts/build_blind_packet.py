#!/usr/bin/env python
"""把留出法稿件打包成可以发给真人评分者的盲评材料。

**只做打包，不打分。** 分数必须由真人独立填，脚本生成的评分表是空的。
这一点不是客套：`docs/人工文学盲评方法.md` 第七节明确写了「我不能给自己
打分」，所以这里连一个默认分都不预填。

做四件事：

1. **去标签**。稿件正文里本来就没有「【假模型】」之类的标记（那只是 fake
   provider 的产物，真实 provider 不会加），但文件名与 JSON 字段里有 C1/
   A1 这类代号。打包时只保留正文，代号一律丢弃。
2. **随机编号**。每位评分者拿到各自的编号与顺序，用固定 seed 派生，所以
   谁拿到什么可以复现，但不同评分者之间对不上——否则两人一对答案就能
   反推出哪份是人工稿。
3. **补前情**。R1（连贯性）与 R2（人物一致）离开前情就无法判分，而模型
   当时是带着「14 章摘要 + 63 条有效事实 + 最近 3 章全文」写的。评分者
   必须拿到同一份依据，否则评的是记忆而不是稿件。
4. **封存答案键**。`_答案键.json` 单独一个文件，评分期间不发给任何人。

为什么不把 7 份稿全放进去：A1/A2/A3 跑在空台账上、B1 是手写台账的对照
实验，两者都不是真实产品状态（见方法文档 5.2）。混进去只会让评分者读到
「系统根本不该产生的稿」。默认只用 C 组（真实台账）加作者原文。

用法：
    cd backend && uv run python scripts/build_blind_packet.py
    cd backend && uv run python scripts/build_blind_packet.py --raters 3 --drafts H,C1,C2,C3
输出：
    tests/eval/盲评包/
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
EVAL_DIR = BACKEND_ROOT / "tests" / "eval"
OUTPUT_DIR = EVAL_DIR / "盲评包"

# 真实产品状态下的稿件：C 组带 `ledger_history.json`（127 条事实），
# 代表「作者逐章保存过」的项目；H 是作者原文，作为基线。
DEFAULT_DRAFTS = ("H", "C1", "C2", "C3")

# 五项 rubric 的 id 与表头文案必须与分析脚本共用，改一处要改两处。
RUBRIC_KEYS = ("R1", "R2", "R3", "R4", "R5")
RUBRIC_TITLES = {
    "R1": "R1 连贯性",
    "R2": "R2 人物一致",
    "R3": "R3 文风符合度",
    "R4": "R4 情节推进",
    "R5": "R5 可用性",
}
RUBRIC_CSV_HEADERS = tuple(f"{RUBRIC_TITLES[k]}(1-5)" for k in RUBRIC_KEYS)

# 台账谓词是英文短词（产品里模型按 prompt 输出，界面也直接显示原文）。
# 盲评材料给真人读，全英文谓词会让「identity：制造主角的男人」这种行读起来
# 像日志而不是事实陈述，评分者容易跳读，R1 就判不准。
# 只翻常见的 19 个；未收录的保持原文——硬翻反而可能翻错，而谓词本身不参与
# 评分，只是让句子可读。
PREDICATE_LABELS = {
    "state": "状态",
    "location": "所在",
    "status": "境况",
    "habit": "习惯",
    "ability": "能力",
    "belief": "看法",
    "goal": "打算",
    "action": "做过",
    "feeling": "感受",
    "appearance": "外貌",
    "attitude": "态度",
    "nature": "性质",
    "content": "内容",
    "limitation": "局限",
    "preference": "喜好",
    "identity": "身份",
    "owner": "归属",
    "age": "年龄",
    "past": "过往",
}


@dataclass
class Draft:
    """一份待评稿件。source 只写进答案键，不进任何发给评分者的文件。"""

    source: str
    content: str
    meta: dict = field(default_factory=dict)

    @property
    def chars(self) -> int:
        return len(self.content)


def _load_drafts(labels: list[str]) -> list[Draft]:
    """按代号读稿件。H 在 holdout_answer.json，其余在 holdout_drafts/。"""
    drafts: list[Draft] = []
    for label in labels:
        if label == "H":
            path = EVAL_DIR / "holdout_answer.json"
            raw = json.loads(path.read_text(encoding="utf-8"))
            drafts.append(
                Draft(
                    source="H",
                    content=raw["content"],
                    meta={"origin": "作者原文", "title": raw.get("title")},
                )
            )
            continue

        path = EVAL_DIR / "holdout_drafts" / f"{label}.json"
        if not path.exists():
            raise SystemExit(f"稿件不存在：{path}")
        raw = json.loads(path.read_text(encoding="utf-8"))
        drafts.append(
            Draft(
                source=label,
                content=raw["content"],
                meta={
                    "model": raw.get("model"),
                    "temperature": raw.get("temperature"),
                    "with_ledger": raw.get("with_ledger"),
                    "ledger_counts": raw.get("ledger_counts"),
                    "generated_at": raw.get("generated_at"),
                },
            )
        )
    return drafts


def _load_fixture() -> dict:
    return json.loads(
        (EVAL_DIR / "story_fixture_holdout.json").read_text(encoding="utf-8")
    )


def _load_ledger() -> dict:
    return json.loads(
        (EVAL_DIR / "ledger_history.json").read_text(encoding="utf-8")
    )


def _index_at(nodes: list[dict], node_id: str) -> int | None:
    for index, node in enumerate(nodes):
        if node["id"] == node_id:
            return index
    return None


def _valid_at(
    entry: dict, indexes: dict[str, int], current_index: int
) -> bool:
    """与 `services/ledger.py:valid_at_node` 同一条规则。

    不 import 那个函数是因为它要 SQLAlchemy 实例；这里只有纯 dict。规则
    必须一致，否则评分者看到的事实会比模型多或少——多看到就会误判「稿子
    漏了事实」，少看到就会误判「稿子凭空捏造」。
    """
    if (entry.get("status") or "active") != "active":
        return False
    from_node = entry.get("valid_from_node")
    to_node = entry.get("valid_to_node")
    if from_node:
        from_index = indexes.get(from_node)
        if from_index is not None and from_index > current_index:
            return False
    if to_node:
        to_index = indexes.get(to_node)
        if to_index is not None and current_index >= to_index:
            return False
    return True


def _build_context_doc() -> str:
    """渲染评分者与模型共用的前情依据。"""
    fixture = _load_fixture()
    ledger = _load_ledger()
    project = fixture["project"]
    nodes = fixture["nodes"]
    holdout_id = "xy-15"
    holdout_index = _index_at(nodes, holdout_id)
    assert holdout_index is not None, "留出章不在 fixture 里"
    prior = nodes[:holdout_index]
    indexes = {node["id"]: index for index, node in enumerate(nodes)}

    lines: list[str] = []
    lines.append("# 前情提要")
    lines.append("")
    # 这份文件会发给评分者，所以不能写「写作时模型看到的依据」。措辞要
    # 站得住脚：它确实是共同依据，只是不必解释「共同」的另一方是谁。
    lines.append(
        "> 逐章摘要、已确立的细节、最近三章全文。评 R1/R2 时以这里为准，"
        "不要凭印象。"
    )
    lines.append("")
    lines.append("## 作品")
    lines.append("")
    lines.append(f"**{project['title']}**")
    lines.append("")
    lines.append(f"- 一句话：{project['inspiration']}")
    lines.append(f"- 主题：{project['theme']}")
    lines.append("")

    lines.append("## 已写到什么地方")
    lines.append("")
    lines.append(
        f"前 {len(prior)} 章已成稿，本次评的是**第十五章**——"
        "她独自上到二楼那间放积木的房间。"
    )
    lines.append("")
    for node in prior:
        lines.append(f"{node['title']}｜{node['summary']}")
    lines.append("")

    facts = [item for item in ledger["facts"] if _valid_at(item, indexes, holdout_index)]
    relations = [
        item
        for item in ledger["relations"]
        if _valid_at(item, indexes, holdout_index)
    ]
    events = [
        item
        for item in ledger["events"]
        if (item.get("state") or "planned") in ("planned", "planted")
    ]

    lines.append("## 已确立的细节")
    lines.append("")
    lines.append(
        "以下是被确认过、且到第十五章仍然有效的事实。稿件与其中任何一条冲突，"
        "都算连贯性问题。"
    )
    lines.append("")
    grouped: dict[str, list[dict]] = {}
    for item in facts:
        grouped.setdefault(item["subject_name"], []).append(item)
    for subject, items in grouped.items():
        lines.append(f"**{subject}**")
        for item in items:
            predicate = PREDICATE_LABELS.get(
                item["predicate"], item["predicate"]
            )
            note = "（推断）" if item.get("confidence") == "inferred" else ""
            lines.append(f"- {predicate}：{item['value']}{note}")
        lines.append("")

    if relations:
        lines.append("## 人物关系")
        lines.append("")
        for item in relations:
            lines.append(
                f"- {item['a_name']} — {item['b_name']}："
                f"表面上是{item.get('surface') or '—'}，实际上是{item.get('true_relation')}"
            )
        lines.append("")

    if events:
        lines.append("## 尚未展开的线索")
        lines.append("")
        lines.append(
            "这些是前文埋下、到第十五章还没回收的伏笔。它们**不是**「这一章必须"
            "写什么」的清单，只是让评分者知道哪些东西还没交代。"
        )
        lines.append("")
        for item in events:
            lines.append(f"- {item['description']}")
        lines.append("")

    lines.append("## 最近三章全文")
    lines.append("")
    for node in prior[-3:]:
        lines.append(f"### {node['title']}")
        lines.append("")
        lines.append((node.get("content") or "").strip())
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _build_briefing_doc(rater_no: int, draft_count: int) -> str:
    """给评分者的通用说明。不含任何来源信息。"""
    lines = [
        "# 评分说明",
        "",
        f"评分者编号：**{rater_no:02d}**",
        "",
        f"你手上有 {draft_count} 份稿件，都是同一部长篇小说第十五章的不同写法。",
        "它们写的是同一件事、同一批人物、同一个位置，区别只在「谁来写」。",
        "",
        "## 你需要做什么",
        "",
        "1. 先读 `前情提要.md`，再读 `稿件包.md`。",
        "2. 按下面五项给每份稿打 1–5 的整数分，填进 `评分表.csv`。",
        "3. 每份稿另写一段评语，说明你为什么给低分（或高分）。"
        "评语不参与统计，只用于事后解释。",
        "4. 独立完成，**不要和其他评分者讨论，也不要看他们的分数**。",
        "5. 填分前核对一遍：每一行的稿件编号要对应你刚读的那份稿"
        "（可对照该稿的第一句）。第一轮出现过把评语写在别的编号上的情况。",
        "",
        "## 五项 rubric",
        "",
        "每项 1–5 分，整数。只看稿件本身，不看谁写的。",
        "",
    ]

    rubric_text = [
        (
            "R1 连贯性",
            "与已确立事实是否冲突：人物状态、已发生事件、地点、时间线、知情关系。",
            [
                "5 无冲突，且主动复用了前文的细节（不重复解释，像记得前情的人写的）",
                "4 无冲突，细节基本合理，但前情利用较少",
                "3 无硬冲突，有 1 处轻微含糊（如时间跨度不明）",
                "2 有 1 处明确冲突（人物状态／地点／已知事实）",
                "1 多处冲突，或与核心设定矛盾",
            ],
        ),
        (
            "R2 人物一致",
            "言行是否符合该角色已确立的性格、能力边界与说话方式。本作主角是"
            "**被造出来的少女**：她刚出生不久，还在学人类怎么生活。她的观察"
            "方式应该带着「第一次见到」的笨拙——不认识的东西就直说不懂"
            "（如「我知道咖啡，但是我不知道泡的方法」），不装作懂；情绪落在"
            "动作与物件上，不直接命名。",
            [
                "5 言行与性格高度吻合，有只属于这个人物的观察角度",
                "4 吻合，个别句子稍显成熟或幼稚",
                "3 大体合理，但换成任何角色都不违和（缺少个人标记）",
                "2 有 1 处明显不像这个人物（如突然世故、突然煽情）",
                "1 人物崩坏，读起来像另一个人",
            ],
        ),
        (
            "R3 文风符合度",
            "与本作既有文风是否一致。本作特征：**第一人称；短句为主（平均句长约"
            "18 字）；段落很短（平均每段 2–3 句）；几乎不用形容词堆叠；不总结"
            "升华；对话极少（对白只占约 0.7%）；大量写动作与日常物件**。",
            [
                "5 与前文浑然一体，几乎无法分辨作者",
                "4 整体一致，个别段落用词偏现代／偏文艺",
                "3 能读，但风格可辨（明显更华丽或更平）",
                "2 风格冲突明显（大量抒情、排比、总结句）",
                "1 完全不是同一种写法",
            ],
        ),
        (
            "R4 情节推进",
            "这一章是否让故事往前走：有没有新的信息、状态变化或情绪转折，而不是"
            "原地打转。注意——**作者给这一章写的方向只有一句情境，没有指定"
            "结局**（她一个人上了二楼）；因此只要这一章让局面与开头不同，就算"
            "有推进，不要按「有没有写出作者原样的结局」判分。",
            [
                "5 有清晰的状态变化，且为下一章留下了自然的口子",
                "4 有推进，但幅度偏小",
                "3 完成了场景，但读完后故事位置没变",
                "2 基本原地打转（重复已知信息）",
                "1 无推进，或推进方向与前文矛盾",
            ],
        ),
        (
            "R5 可用性",
            "以「作者拿到这份稿会怎么处理」为判据，而不是「写得好不好」。",
            [
                "5 稍作修改即可采用",
                "4 骨架可用，需重写若干段落",
                "3 有若干可用的句子或段落，整体需重写",
                "2 只有零星灵感可用",
                "1 完全不可用，不如自己重写",
            ],
        ),
    ]

    for title, desc, anchors in rubric_text:
        lines.append(f"### {title}")
        lines.append("")
        lines.append(desc)
        lines.append("")
        for anchor in anchors:
            lines.append(f"- {anchor}")
        lines.append("")

    lines.extend(
        [
            "### R4 与 R5 的区别",
            "",
            "R4 问「故事有没有往前走」，R5 问「这份稿对作者有没有实际帮助」。"
            "一章推进得很好但风格完全不对，可以 R4=5、R5=2。",
            "",
            "## 两条容易误判的地方",
            "",
            "1. **篇幅不是评分项，但差距需要说明**。这几份稿字数相差很大"
            "（最短约五百字，最长约两千五百字），这是展开程度不同，不是质量"
            "指标。写得长要长在动作、对白、感官上，如果只是重复已知信息或堆"
            "无关节拍，那才是注水，应该在 R4 上扣分。反过来，短稿若把场景写"
            "全了，不要因为短而扣分。",
            "2. **不要猜哪份是「标准答案」**。这里没有标准答案，"
            "也没有必要让分数表现出「某一份应该最高」。",
            "3. **逐行对应**：每一行的评分与评语要写你**读过的那一份稿**。"
            "填表前用稿件的第一句核对一下编号——第一轮里出现过把评语写到"
            "另一份稿上的情况，会让这一整份表作废。",
            "",
            "## 交回什么",
            "",
            "填好 `评分表.csv` 就行（用 Excel 或任意文本编辑器打开都可以）。"
            "它会被直接读进统计脚本，所以：",
            "",
            "- 分数只写 1–5 的整数，不要写「3.5」或「4 分」；",
            "- 不要改「稿件编号」那一列；",
            "- 评语里不要换行（换行会让 CSV 变复杂）。",
            "",
            "估计用时：40–60 分钟。不用一次做完，但请同一份稿一次读完再打分。",
            "",
        ]
    )
    return "\n".join(lines)


def _assign_codes(
    rng: random.Random, drafts: list[Draft]
) -> list[tuple[str, Draft]]:
    """给一批稿随机编号并打乱顺序。

    编号用三位随机数而不是「稿1/稿2/稿3」：连续编号会让评分者以为存在某种
    顺序（比如「稿1 是基准」），随机数字没有这种暗示，也让不同评分者的编号
    对不上——两人聊天时没法直接对上「你的稿2 是哪份」。
    """
    codes: list[str] = []
    used: set[int] = set()
    while len(codes) < len(drafts):
        number = rng.randint(100, 999)
        if number in used:
            continue
        used.add(number)
        codes.append(f"稿-{number}")

    shuffled = drafts[:]
    rng.shuffle(shuffled)
    return list(zip(codes, shuffled, strict=True))


def _render_packet(pairs: list[tuple[str, Draft]]) -> str:
    lines = [
        "# 稿件包",
        "",
        "同一部长篇小说的第十五章。",
        f"共 {len(pairs)} 份不同写法，顺序与编号无含义。",
        "",
    ]
    for code, draft in pairs:
        lines.append("---")
        lines.append("")
        lines.append(f"## {code}")
        lines.append("")
        lines.append(draft.content.strip())
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _write_sheet(path: Path, pairs: list[tuple[str, Draft]]) -> None:
    """空白评分表。**不预填任何分数**，包括不预填默认值。"""
    # utf-8-sig：Windows 版 Excel 直接双击打开不会把中文读成乱码。
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("稿件编号", *RUBRIC_CSV_HEADERS, "评语"))
        for code, _draft in pairs:
            writer.writerow((code, "", "", "", "", "", ""))


def _assert_blind(text: str, drafts: list[Draft], where: str) -> None:
    """打包后的文件里不许出现任何能反推来源的字符串。

    这条校验是硬失败而不是警告：盲评一旦泄漏，「分数没有差异」和「评分者
    早就知道哪份是机器写的」就分不开，整轮作废。

    检查分两段，因为两类词的误伤成本不同：

    - **来源短语**（「作者原文」「人工稿」之类）用子串匹配。它们本身就不是
      正常叙述里会出现的词，误伤概率极低。注意「作者」单独一个词**不查**：
      R5 的原文就是「作者拿到这份稿会怎么处理」，把它查掉等于逼着改写评分
      标准，那比泄漏更糟。
    - **稿件代号**（H / C1 / C2 / C3）用词边界匹配。单字母 `H` 直接按子串
      查会命中任何含 H 的英文词，把校验变成噪音，久了就没人当真。
    """
    phrases = ["作者原文", "人工稿", "机器写", "AI 写", "由模型", "deepseek", "DeepSeek"]
    hits = [token for token in phrases if token in text]
    for draft in drafts:
        pattern = rf"(?<![A-Za-z0-9_]){re.escape(draft.source)}(?![A-Za-z0-9_])"
        if re.search(pattern, text):
            hits.append(f"稿件代号 {draft.source}")
    if hits:
        raise SystemExit(f"{where} 泄漏了来源信息：{hits}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--drafts",
        default=",".join(DEFAULT_DRAFTS),
        help=f"参与盲评的稿件代号，逗号分隔（默认 {','.join(DEFAULT_DRAFTS)}）",
    )
    parser.add_argument("--raters", type=int, default=3, help="生成几份评分者材料")
    parser.add_argument("--seed", default="xiangyang-3.1", help="编号随机种子")
    parser.add_argument(
        "--force", action="store_true", help="覆盖已存在的输出目录"
    )
    args = parser.parse_args()

    labels = [item.strip() for item in args.drafts.split(",") if item.strip()]
    if len(labels) < 2:
        raise SystemExit("至少需要两份稿，否则无从比较")
    if args.raters < 1:
        raise SystemExit("评分者人数至少 1")

    drafts = _load_drafts(labels)
    # 作者原文只有一份；若有人误把两份同源稿一起传进来，评分者会看到近似重复。
    if len({draft.content for draft in drafts}) != len(drafts):
        raise SystemExit("稿件内容有重复，请检查 --drafts")

    context_doc = _build_context_doc()

    if OUTPUT_DIR.exists():
        if not args.force:
            raise SystemExit(
                f"{OUTPUT_DIR} 已存在。加 --force 覆盖（会删掉已填的评分表）"
            )
        shutil.rmtree(OUTPUT_DIR)
    OUTPUT_DIR.mkdir(parents=True)

    (OUTPUT_DIR / "前情提要.md").write_text(context_doc, encoding="utf-8")
    _assert_blind(context_doc, drafts, "前情提要.md")

    answer_key: dict = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "seed": args.seed,
        "rubric": {
            key: RUBRIC_TITLES[key] for key in RUBRIC_KEYS
        },
        "drafts": {
            draft.source: {
                "chars": draft.chars,
                **{k: v for k, v in draft.meta.items() if v is not None},
            }
            for draft in drafts
        },
        "raters": {},
    }

    for rater in range(1, args.raters + 1):
        rng = random.Random(f"{args.seed}:rater{rater}")
        pairs = _assign_codes(rng, drafts)

        folder = OUTPUT_DIR / f"评分者{rater:02d}"
        folder.mkdir()

        briefing = _build_briefing_doc(rater, len(pairs))
        (folder / "评分说明.md").write_text(briefing, encoding="utf-8")
        _assert_blind(briefing, drafts, f"评分者{rater:02d}/评分说明.md")

        (folder / "前情提要.md").write_text(context_doc, encoding="utf-8")

        packet = _render_packet(pairs)
        (folder / "稿件包.md").write_text(packet, encoding="utf-8")
        _assert_blind(packet, drafts, f"评分者{rater:02d}/稿件包.md")

        _write_sheet(folder / "评分表.csv", pairs)

        answer_key["raters"][f"{rater:02d}"] = {
            code: draft.source for code, draft in pairs
        }

    (OUTPUT_DIR / "_答案键.json").write_text(
        json.dumps(answer_key, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 中间产物：组织者说明，含答案键的位置说明（不含答案本身）。
    (OUTPUT_DIR / "README.md").write_text(
        _build_readme(args.raters, labels), encoding="utf-8"
    )

    print(f"已生成 {OUTPUT_DIR}")
    print(f"  稿件 {len(drafts)} 份：{', '.join(labels)}")
    print(f"  评分者材料 {args.raters} 份（各自独立编号与顺序）")
    print(f"  前情提要 {len(context_doc)} 字")
    print()
    print("发放：把「评分者NN」整个文件夹发给对应的人，不要发 _答案键.json。")
    print("收回：把评分表.csv 放回各自文件夹，然后跑")
    print("      uv run python scripts/analyze_blind_scores.py")
    return 0


def _build_readme(raters: int, labels: list[str]) -> str:
    return f"""# 盲评包

> 由 `backend/scripts/build_blind_packet.py` 生成。
> 方法见 `docs/人工文学盲评方法.md`。**本目录不入库**（.gitignore 已排除），
> 换机器重跑脚本即可再生。

## 里面有什么

| 路径 | 给谁 | 说明 |
|---|---|---|
| `评分者01..{raters:02d}/` | 每位评分者一个 | 各自独立的编号与顺序 |
| `评分者NN/评分说明.md` | 评分者 | 五项 rubric 与填表要求 |
| `评分者NN/前情提要.md` | 评分者 | 14 章摘要 + 有效事实 + 最近三章全文 |
| `评分者NN/稿件包.md` | 评分者 | 随机编号的稿件 |
| `评分者NN/评分表.csv` | 评分者 | **空白**，等真人填 |
| `_答案键.json` | 只有你 | 编号 → 来源。评分结束前不要给任何人看 |

## 怎么发

把 `评分者NN` 这**一个文件夹**整个发过去（微信传文件夹要先压成 zip）。
`_答案键.json` 不随包发出。

评分者只需要：读完 `前情提要.md` 和 `稿件包.md`，在 `评分表.csv` 里填分数。
三个人必须**互相独立**，不能讨论、不能对分数。

## 怎么收

评分者把填好的 `评分表.csv` 发回来，覆盖掉各自文件夹里的同名文件。然后：

```bash
cd backend
uv run python scripts/analyze_blind_scores.py
```

脚本会算 Krippendorff α，逐项给中位数与四分位距。**α 未达 0.6 时仍会把
表格列出来，但会先标「不要引用」并说明该复评哪一项**——不自动砍掉表格，
是因为「哪一项分歧大、分歧长什么样」本身就是下一步修定义的依据；
把数据藏起来，组织者只能靠猜。

## 这批稿的来源（**仅供你参考，不要外传**）

参与盲评：{', '.join(labels)}。
其中 H 是作者原文（基线），其余是真实 provider 在真实历史台账上跑出的
同一章。第七节诊断过的 A1/A2/A3/B1 没有进来——它们跑在空台账或手写台账
上，不是真实产品状态，放进去只会让评分者读到系统本来不该产生的稿。

## 一处需要你知道的口径

方法文档写「评分者不知道共有几份稿」。这版实现没有做到字面意义上的隐藏：
每人拿到 {len(labels)} 份，数目本身是可见的。隐藏的是**构成**——不告诉
他们是几份人工、几份机器，也不给连续编号（用随机三位数），所以他们无法
从编号或顺序反推。要做到字面隐藏需要给不同评分者不同子集，但那会破坏
Krippendorff α 的「同一批评分单元」前提，代价大于收益。
"""


if __name__ == "__main__":
    raise SystemExit(main())
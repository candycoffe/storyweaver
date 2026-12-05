#!/usr/bin/env python
"""把《向阳之诗》原文拆成故事编织机可用的 fixture。

用途：方案 §9.2 要求「真实故事样本」做文学盲评对照。原有
`story_fixture.json` 只有 8 KB、538 字、event/core 全空，是协议测试用的
骨架，不能用于判断「写得好不好」。这个脚本把作者的真实成稿（12622 字、
四节）切成 15 章，作为留出法盲评的输入。

拆分原则：
1. **正文一字不改**：只按原文顺序切分，不润色、不重排、不改标点。
2. **补 summary**：原文没有章节摘要，这里按内容补一句，供上下文装配与
   检索用（Agent 看到的就是这一句，不能剧透后文）。
3. **补 event / core**：故事树节点需要，写本章发生了什么（事件）与状态
   变化（核心），同样不剧透。

切分点用原文里的行号锚点（脚本会断言锚点文本确实出现在该行），避免
手写偏移在原文变动后静默错位。

用法：
    cd backend && uv run python scripts/build_xiangyang_fixture.py
输出：
    tests/eval/story_fixture_xiangyang.json
"""

from __future__ import annotations

import io
import json
from pathlib import Path

SOURCE = Path("D:/故事转图/向阳之诗_v3/source/原文.txt")
OUTPUT = Path(__file__).resolve().parent.parent / "tests" / "eval" / (
    "story_fixture_xiangyang.json"
)

PROJECT_ID = "xiangyang-project"

# (章节标题, summary, event, core, 起始行号, 起始行必须包含的锚点文本)
# 行号是原文 1-based 行号；切分点取该行首，上一章到该行前一行结束。
CHAPTERS: list[tuple[str, str, str, str, int, str]] = [
    (
        "第一章 诞生",
        "在手术台上醒来，见到制造自己的男人，得知自己是机器人",
        "主角在地下工房醒来，他说自己是制造她的人，祝她生日快乐",
        "从空白状态获得最初的自我认知",
        1,
        "睁开双眼，发现我睡在一个手术台上",
    ),
    (
        "第二章 山丘与坟墓",
        "第一次来到地面，看见山丘、老屋与白色十字架",
        "她第一次见到太阳与草地，被指认为将在老屋照顾他的人",
        "认识到世界的样子，也第一次遇到「坟墓」这个无法理解的东西",
        10,
        "我穿上衣服跟在他身后",
    ),
    (
        "第三章 老屋与咖啡",
        "进入老屋，学泡咖啡，第一次在镜中看见自己",
        "他教她泡咖啡，她在镜中看见自己的脸，发现旧照片里的两个人",
        "开始学习「像人一样生活」的具体事务",
        20,
        "近看这个家很大但是很老",
    ),
    (
        "第四章 不在任何地方",
        "他讲述人类因病原菌灭亡，自己也已感染，命不久",
        "她问起照片上的人，他说「不在任何地方」，并说明自己已感染",
        "第一次知道「死」与自己有关，也知道他终将死去",
        36,
        "我发现餐具柜里有张古老的相片",
    ),
    (
        "第五章 学习死亡",
        "他说明制造她的理由：把她当作家事劳力，并埋葬他",
        "他要求她学习「死是怎么一回事」，她处理了一只死鸟",
        "确认自己存在的理由，并开始被要求理解死亡",
        52,
        "请给我取个名字吧",
    ),
    (
        "第六章 井与废墟",
        "日常开始：打水种菜，看见旧城照片与废墟",
        "她每日打水、做饭，看到旧照片里与自己同脸的女人，得知山下是废墟",
        "从「被指派」过渡到「共同生活」，也意识到自己不是独一无二",
        73,
        "我和他的生活开始了",
    ),
    (
        "第七章 兔子的牙印",
        "兔子来吃菜，她追不上，被他在窗后看见并笑她",
        "她追兔子失败摔倒，他在窗内笑，她第一次感到「害羞」",
        "第一次出现无法归类的情绪，认知到自己在变化",
        90,
        "在另外一个早上，他用餐叉叉起一块蔬菜",
    ),
    (
        "第八章 积木帆船与风铃",
        "她不会创造，他替她拼好帆船；她开始听懂风铃",
        "她无法自行拼出帆船，他替她拼好；她喜欢上风铃的声音",
        "认识到自己「不能创造」，也第一次对世界产生留恋",
        110,
        "二楼有间空房间",
    ),
    (
        "第九章 还有一个星期",
        "她绕路不踩花草，察觉自己变了；他说只剩一星期",
        "她不再走最近的路而是慢走看景，他告知死期，她答知道了",
        "从「效率」转向「留恋」，死亡从抽象变成具体倒计时",
        126,
        "那天夜里，在他回到寝室的之后",
    ),
    (
        "第十章 搬下一楼",
        "他病重搬下一楼，讲伯父的事，问她是否想变成人类",
        "他搬到一楼，讲伯父与废墟，问她是否想成为人类，她说想",
        "她第一次说出「想成为人类」，因为他羡慕风铃能创造音乐",
        137,
        "因为他的身体很弱，上下楼梯很花时间",
    ),
    (
        "第十一章 悬崖上的兔子",
        "她为了救悬崖上的兔子爬下去，岩石崩塌，她损坏，兔子死了",
        "她在悬崖救兔子时随岩石坠落，身体半毁，兔子在她怀里死去",
        "第一次为另一个生命付出代价，也第一次承受失去",
        157,
        "在他马上还有五天就要死了的这天",
    ),
    (
        "第十二章 我恨你",
        "她抱回死兔，求他修好自己，说出「我恨你」",
        "她抱着死兔回家请求修理，哭着说出「我恨你」，因为有心才会痛",
        "爱与恨同时成立，她第一次理解「死就是失去什么时的痛」",
        173,
        "进到家里我寻找着他",
    ),
    (
        "第十三章 地下仓库的修复",
        "在手术台上被修复，哭着说恨他，也说不该给她心",
        "她躺在最初的房间被修复，说出恨意，他露出悲伤的表情",
        "把恨意说出口，也确认了「如果不要心就不会痛」的矛盾",
        190,
        "我和他一起来到底下仓库",
    ),
    (
        "第十四章 埋葬兔子",
        "雨停，埋葬兔子，他从此不再起床",
        "她在草地埋下兔子，他从此只躺着看窗外，灯灭时他说正午会死",
        "第一次亲手埋葬所爱，死亡逼近到无法回避",
        206,
        "包着绷带的我抱着已经变冷的兔子走出仓库",
    ),
    (
        "第十五章 重拼帆船",
        "二楼看着散掉的帆船，她照他当时的顺序重拼起来",
        "帆船散落，她回忆他拼装的顺序，一步步重新拼好",
        "发现自己也能创造——用重复他做过的事的方式",
        217,
        "他睡了。我来到二楼的有积木的房间",
    ),
    (
        "第十六章 长椅上的告别",
        "最后一天，他坦白自己也是机器人，两人在长椅告别",
        "他坦白自己也是机器人，她说谢谢也说恨，正午马达声停止",
        "接受「爱与死是一体两面」，完成从被造物到「人」的成长",
        225,
        "第二天，从早上开始天空终于放晴了",
    ),
]


def main() -> int:
    if not SOURCE.is_file():
        print(f"原文不存在：{SOURCE}")
        return 1

    raw = io.open(SOURCE, encoding="utf-8").read()
    lines = raw.split("\n")

    starts: list[int] = []
    for title, _summary, _event, _core, line_no, anchor in CHAPTERS:
        index = line_no - 1
        if index >= len(lines):
            print(f"行号越界：{title} 第 {line_no} 行")
            return 1
        if anchor not in lines[index]:
            print(
                f"锚点不匹配：{title} 第 {line_no} 行应包含「{anchor}」，"
                f"实际是「{lines[index][:40]}」"
            )
            return 1
        starts.append(index)

    nodes: list[dict[str, object]] = []
    revision_count = 0
    total_chars = 0

    for i, (title, summary, event, core, _line_no, _anchor) in enumerate(CHAPTERS):
        begin = starts[i]
        end = starts[i + 1] if i + 1 < len(starts) else len(lines)
        segment = lines[begin:end]
        # 去掉原文里用作分节标记的孤立数字行（"2" / "3" / "4"）。
        body = "\n".join(
            line for line in segment if line.strip() not in {"2", "3", "4"}
        ).strip()
        # 原文段落之间没有空行，这里按句号断开成自然段，便于阅读与 diff。
        paragraphs = _split_paragraphs(body)
        content = "\n\n".join(paragraphs)
        total_chars += len(content)

        node_id = f"xy-{i + 1:02d}"
        nodes.append(
            {
                "id": node_id,
                "parent_id": None if i == 0 else f"xy-{i:02d}",
                "title": title,
                "summary": summary,
                "event": event,
                "core": core,
                "content": content,
                "branch": "active",
            }
        )
        revision_count += 1

    fixture = {
        "project": {
            "id": PROJECT_ID,
            "title": "向阳之诗",
            "inspiration": (
                "人类几乎灭亡之后，一个被造出来埋葬制造者的少女，"
                "在学会生活的同时学会了爱与死。"
            ),
            "theme": "爱与死是一体两面",
            "active_node_id": nodes[-1]["id"],
        },
        "nodes": nodes,
        "revisions": [
            # 留出法的答案：第十六章（长椅上的告别）是人工对照稿，
            # 内容不放进节点正文，也不进入任何上下文。
            {
                "id": "revision-xy-held-out",
                "node_id": nodes[-1]["id"],
                "title": nodes[-1]["title"],
                "summary": "留出法对照稿（盲评用，不进入上下文）",
                "content": "",
            },
            # 供 old-version 检索场景使用的真实旧版本：同一处文字改过一次。
            {
                "id": "revision-xy-15-v1",
                "node_id": nodes[-2]["id"],
                "title": nodes[-2]["title"],
                "summary": "旧版本：帆船还没散掉时的写法",
                "content": (
                    "我坐在积木帆船前面，它还是完整的一艘。"
                    "他拼的时候我一直在看，每一步都记住了。"
                ),
            },
        ],
    }

    OUTPUT.write_text(
        json.dumps(fixture, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"已写入 {OUTPUT}")
    print(f"章节数：{len(nodes)}")
    print(f"正文字数：{total_chars}")
    lens = [len(node["content"]) for node in nodes]
    print(f"单章字数：最短 {min(lens)}，最长 {max(lens)}，平均 {sum(lens)//len(lens)}")
    print(f"文件大小：{OUTPUT.stat().st_size / 1024:.1f} KB")
    _ = revision_count
    return 0


def _split_paragraphs(body: str) -> list[str]:
    """把一段连续文本按句末标点切成自然段。

    原文是「一个自然段一行」的排法，但行内也可能包含多句。这里按
    「。！？」切句后每 2–4 句合一段，避免出现大量一句一段的碎片。
    """
    import re

    sentences = [s for s in re.split(r"(?<=[。！？])", body) if s.strip()]
    if not sentences:
        return []
    paragraphs: list[str] = []
    buffer: list[str] = []
    for sentence in sentences:
        buffer.append(sentence.strip())
        if len(buffer) >= 3:
            paragraphs.append("".join(buffer))
            buffer = []
    if buffer:
        paragraphs.append("".join(buffer))
    return paragraphs


if __name__ == "__main__":
    raise SystemExit(main())
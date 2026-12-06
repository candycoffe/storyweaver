"""为盲评第二轮准备材料：文风卡 + 前文摘要 + 三份新稿。

第一轮的问题不是模型能力，是材料不匹配：
- 没有文风卡 → 生成时合同只有 64 字，R3 测的是「没约束的模型」；
- 字数目标是固定配额 → 与作者体量差 1.5–3.8 倍，注水；
- 留出章 core 被置空 → 模型被要求落在一个不存在的落点上；
- 没有章节摘要 → v1.19 的摘要装配在评测里吃不到。

这个脚本按顺序把四件事做完：
1. 用产品的 style-profile:match 从前 14 章抽一版文风卡（真实 provider）；
2. 给前 14 章各生成一条章节摘要（真实 provider，v1.19 的摘要装配才有内容）；
3. 生成三份新稿 C1b / C2b / C3b（真实 provider，带 --audit 记录体检）；
4. 重新打包盲评材料（H + 三份新稿）。

前置：backend/.env 里要有 STORYWEAVER_DEEPSEEK_API_KEY。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
# 直接跑 `python scripts/xxx.py` 时 backend/ 不在 sys.path 上。
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
EVAL_DIR = BACKEND_ROOT / "tests" / "eval"
FIXTURE = EVAL_DIR / "story_fixture_holdout.json"
PROFILE_PATH = EVAL_DIR / "style_profile_xiangyang.json"

# 取样章节：第 8 章（积木帆船）到第 14 章，覆盖中后期最接近留出章的语感。
SAMPLE_FROM = 8
SAMPLE_TO = 14
HOLDOUT_ID = "xy-15"
NEW_LABELS = ("C1b", "C2b", "C3b")


def _load_fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _sample_text() -> str:
    """前文的连续原文片段（≤3000 字），作为文风卡的唯一依据。"""
    data = _load_fixture()
    parts: list[str] = []
    for node in data["nodes"]:
        if node["id"] == HOLDOUT_ID:
            continue
        index = int(node["id"].split("-")[1])
        if not (SAMPLE_FROM <= index <= SAMPLE_TO):
            continue
        body = (node.get("content") or "").strip()
        parts.append(f"{node['title']}\n{body}")
    return "\n\n".join(parts)[:3000]


def _build_profile() -> dict:
    """调用产品的 style-profile:match 逻辑，产出一份可注入的文风卡。"""
    from app.config import get_settings
    from app.llm import build_provider
    from app.llm.service import parse_json_text
    from app.llm.style_match import build_style_match_prompt, validate_style_match
    from app.models import Project
    from app.schemas import StyleProfileMatchRequest

    data = _load_fixture()
    project_data = data["project"]
    project = Project(
        id=project_data["id"],
        title=project_data["title"],
        inspiration=project_data.get("inspiration"),
        theme=project_data.get("theme"),
    )
    reference = _sample_text()
    payload = StyleProfileMatchRequest(reference=reference)
    settings = get_settings()
    provider = build_provider(settings)
    try:
        # 直接调 provider，不走 LLMService：后者要把 llm_calls 写进库，
        # 而这里没有项目行，外键会失败。评测脚本只是一次性取材，不留调用日志。
        system, user = build_style_match_prompt(project, payload)
        result = provider.generate_json(
            system=system,
            user=user,
            max_tokens=min(settings.max_output_tokens, 2000),
            task="style_profile_match",
        )
        data_out = parse_json_text(result.text)
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()

    normalized = validate_style_match(data_out, payload)
    if normalized["conflicts"]:
        raise SystemExit(
            "文风匹配结果自相矛盾：\n- " + "\n- ".join(normalized["conflicts"])
        )

    profile: dict[str, str] = {}
    custom: dict[str, list[str]] = {}
    for board in normalized["boards"]:
        if board["recommended"]:
            profile[board["board_id"]] = board["recommended"]
        elif board["custom_nomination"]:
            custom[board["board_id"]] = [board["custom_nomination"]]
    if not profile:
        raise SystemExit("文风匹配没有给出任何板块推荐")

    card = {
        "version": 2,
        "profile": profile,
        "custom": custom,
        "prohibitions": normalized["prohibitions_add"],
        "reference": reference,
        "sample": normalized["sample"] or "",
    }
    PROFILE_PATH.write_text(
        json.dumps(card, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"文风卡：{PROFILE_PATH.name}")
    for key, value in profile.items():
        print(f"  {key}: {value}")
    if normalized["prohibitions_add"]:
        print(f"  禁止项: {'、'.join(normalized['prohibitions_add'])}")
    return card


def _run_draft(label: str, profile_path: Path) -> None:
    """跑一份新稿（内部调用评测脚本，复用它的装配与落盘）。"""
    args = [
        sys.executable,
        str(BACKEND_ROOT / "scripts" / "run_holdout_draft.py"),
        "--label", label,
        "--fixture", str(FIXTURE),
        "--style-profile", str(profile_path),
        "--seed-summaries",
        "--audit",
    ]
    print(f"\n===== 生成 {label} =====")
    result = subprocess.run(args, cwd=BACKEND_ROOT)
    if result.returncode != 0:
        raise SystemExit(f"{label} 生成失败（退出码 {result.returncode}）")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-profile", action="store_true", help="复用已存在的文风卡")
    parser.add_argument("--only-drafts", action="store_true", help="只生成新稿，不重新打包")
    parser.add_argument("--drafts", default=",".join(NEW_LABELS), help="新稿代号（逗号分隔）")
    args = parser.parse_args()

    os.environ.setdefault("STORYWEAVER_AGENT_INLINE", "true")
    from app.config import get_settings

    get_settings.cache_clear()
    settings = get_settings()
    if not settings.deepseek_api_key:
        raise SystemExit("未配置 STORYWEAVER_DEEPSEEK_API_KEY；这批材料需要真实 provider。")

    if not args.skip_profile:
        _build_profile()
    if not PROFILE_PATH.exists():
        raise SystemExit(f"找不到文风卡：{PROFILE_PATH}")

    labels = [item.strip() for item in args.drafts.split(",") if item.strip()]
    for label in labels:
        _run_draft(label, PROFILE_PATH)

    if args.only_drafts:
        print("\n新稿已生成；未重新打包（--only-drafts）")
        return 0

    print("\n===== 重新打包盲评材料 =====")
    result = subprocess.run(
        [
            sys.executable,
            str(BACKEND_ROOT / "scripts" / "build_blind_packet.py"),
            "--drafts", "H," + ",".join(labels),
            "--raters", "3",
            "--seed", "xiangyang-3.2",
            "--force",
        ],
        cwd=BACKEND_ROOT,
    )
    if result.returncode != 0:
        raise SystemExit("打包失败")
    print(
        "\n下一步：把新的「评分者NN」三个文件夹各压成 zip 发出去；"
        "第一轮的结论已记录在 docs/首轮盲评问题解决报告.md。"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

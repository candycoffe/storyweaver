"""Real second-release P0: Chinese + scattered single-script Latin corruption."""
from __future__ import annotations

import pytest

from app.config import get_settings
from app.errors import AppError
from app.llm.base import LLMResult
from app.llm.providers import FakeProvider
from app.models import Node
from test_content_stream import _read_stream
from test_remediation_selection import chain

# Actual synthetic production preview, c322bf9, displayed 585 chars and
# 427 completion tokens. It was NOT adopted or saved by QA.
ACTUAL_BAD = """阿禾把镇公所后院那扇钟面下的铁门栓抽出，才看见钟楼里通往钟机的木梯已经朽了三阶。他踩空半步，手扶住墙，稳住身子又往上走。檐下停了九天的旧钟就是他来收的家什。

他先卸钟摆。铜锤积灰，落手时沾了一掌灰腻。再把机芯壳上的四颗方头螺钉挨个拧开。里面除了灰尘就是锈，有齿轮缺了两个齿，都在这九天里没人补。他铺开布，把卸下的轮片一字摆好，按齿轮轴的位置编号。第三组的偏轮取到一半时，轴座底下露出一点不同颜色。

一片蓝玻璃。

薄的，半掌宽，边缘断面锋利，圆工不齐整，像是气瓶里砸下来的瓶肚子。阿禾用袖口把它上的齿轮油揩净，对着钟楼的天窗瞧，外侧有几道细密的成分颗粒层，在亮光里沉着。内侧一面压着红褐色。钢片的蹭痕清清楚楚。卡的位置准准朝在那个缺了两个齿的轴轮前面。他翻出最早翻修这口钟的旧账本，停摆的日子是初九。玻璃就夹在那之上。amina老周来过，没动这里。

他把偏轮复位，检查卡簧，装回转盒，试走。偏轮的锈垢后多出来一个小铁片。八天不动的东西，装回去须一时过头。他把指针归拢往正午拨，再“咔嗒”一声缓缓松手。机械机的嗡鸣起来了。风箱再拢一次，齿合转吱吱底响。然后锤敲下去了。一下，两下，三下。阿禾数到六，腕腹扳了停摆锁死的扣销。锤又自己抡了一下。第七下。

钟锤误震的可能有，磅锤沿从小到大、最早一节 drilled massage 一也让 dummy光了四周方懂指甲净 donkey lands hoư."""
AUTHOR_DIRECTION = "以自然的简体中文写约250字完整短章。只写阿禾发现蓝玻璃、旧钟多响一声、决定天亮寻问三个动作，现实主义，句子简短，结尾自然收束。只输出正文。"
GOOD = "阿禾拆开钟壳，发现齿轮下卡着一点蓝玻璃。擦干净后，他将玻璃收入盒中。旧钟响了七声，比原来多一声。他在簿子里记下这件事，决定天亮再问。"


def test_actual_online_latin_corruption_is_not_adoptable():
    from app.llm.content_integrity import corruption_reason
    assert corruption_reason(ACTUAL_BAD), "actual previously adoptable corrupt preview must be blocked"
    assert corruption_reason(ACTUAL_BAD, expect_chinese=True)


@pytest.mark.parametrize("text", [
    "阿禾在窗边遇见 Alice 和 Bob。Alice 说：“Good morning, my friend.” 他笑着点头。",
    "他运行git status查看状态，再执行git diff确认改动，随后用python脚本整理日志。HTTP request失败时，工程师在终端记录 error code 并重试。",
    "她对来客说：“bonjour mes amis。”伊万答：『Привет!』来客又说：“مرحبا。”阿禾笑着递给他茶杯。",
    "她读出英语单词 apple 苹果、book 书、river 河流、morning 早晨；孩子们认真跟读。",
    "他拿出名片，nguyễn和李安都在名单上，阿禾把他们的名字抄进自己的簿子。",
    "先读这一段英文：She went back along the quiet road and waited until morning. 阿禾终于走进老钟楼。",
    "他在技术会议上讨论 Node.js、OpenAI API、TCP/IP 和 JSON schema。随后比对 HTTP request 与 response body，更新 Python 文档。",
    "阿禾用一个 `git status` 命令确认状态，接着读 `git diff`，记录 `python -m pytest` 的结果。窗外起风了。",
])
def test_valid_mixed_language_prose_is_not_blocked(text):
    from app.llm.content_integrity import corruption_reason
    assert corruption_reason(text) is None
    assert corruption_reason(text, expect_chinese=True) is None


@pytest.mark.parametrize("direction,expected", [
    (AUTHOR_DIRECTION, True),
    ("只用中文写完这一章，不要夹入无关外语。", True),
    ("请写一段纯中文短章。", True),
    ("请写现代小说，情节紧凑。", False),
    ("用简体中文叙事，保留英文对话与人名。", False),
    ("中英双语写作，中文正文中夹入英文对话。", False),
])
def test_explicit_author_language_not_default_or_multilingual(direction,expected):
    from app.llm.content_integrity import author_requests_chinese
    assert author_requests_chinese(direction) is expected


def test_stream_actual_bad_prose_recovers_bounded_without_concatenation(client, db_session, monkeypatch):
    project,path=chain(db_session, [], "真实拉丁异常")
    node=path[-1]
    node.content="作者旧稿。";db_session.commit()
    node_id=node.id
    calls=[]
    def stream(self,**kwargs):
        calls.append(kwargs)
        text=ACTUAL_BAD if len(calls)==1 else GOOD
        for i in range(0,len(text),64):
            kwargs["on_delta"](text[i:i+64])
        return LLMResult(text=text,model=self.model,finish_reason="stop")
    monkeypatch.setattr(FakeProvider,"generate_text_stream",stream)
    events,_=_read_stream(client,node_id,{"preview":True,"direction":AUTHOR_DIRECTION})
    assert len(calls)==2
    assert calls[0]["temperature"]==min(get_settings().content_temperature,0.8)
    assert calls[1]["temperature"]==min(calls[0]["temperature"],0.65)
    status=[e for e in events if e["type"]=="status" and e.get("reset_draft")]
    assert len(status)==1 and not any(e["type"]=="delta" for e in events[events.index(status[0])+1:])
    assert events[-1]["type"]=="done" and events[-1]["result"]["content"]==GOOD
    db_session.expire_all()
    assert db_session.get(Node,node_id).content=="作者旧稿。"


def test_integrity_pre_adoption_audit_and_gate_veto_actual_bad_without_model(client, db_session, monkeypatch):
    p,path=chain(db_session,[],"老预览安全")
    n=path[-1];n.content="作者原稿。";db_session.commit()
    node_id=n.id
    calls=[]
    def forbidden(*a,**kw):
        calls.append(kw)
        raise AssertionError("must reject before model call")
    monkeypatch.setattr(FakeProvider,"generate_text",forbidden)
    monkeypatch.setattr(FakeProvider,"generate_json",forbidden)
    prefix=f"/api/v1/nodes/{node_id}"
    for url in (prefix+"/content:integrity", prefix+"/content:audit"):
        r=client.post(url,json={"content":ACTUAL_BAD,"direction":AUTHOR_DIRECTION})
        assert r.status_code==502,r.text
        assert r.json()["error"]["code"]=="LLM_CORRUPTED_OUTPUT"
    r=client.post(prefix+"/content:integrity",json={"content":GOOD,"direction":AUTHOR_DIRECTION})
    assert r.status_code==204,r.text
    r=client.patch(prefix,json={"content":ACTUAL_BAD,"ledger_sync":"gate"})
    assert r.status_code==502,r.text
    assert r.json()["error"]["code"]=="LLM_CORRUPTED_OUTPUT"
    db_session.expire_all()
    assert db_session.get(Node,node_id).content=="作者原稿。" and not calls


def test_explicit_multilingual_direction_preserves_normal_sampling(client, db_session, monkeypatch):
    _,path=chain(db_session,[],"正常多语")
    good='她说：“Good morning.”阿禾回答：“你好。”'
    calls=[]
    def stream(self,**kwargs):
        calls.append(kwargs)
        kwargs["on_delta"](good)
        return LLMResult(text=good,model=self.model,finish_reason="stop")
    monkeypatch.setattr(FakeProvider,"generate_text_stream",stream)
    events,_=_read_stream(client,path[-1].id,{"preview":True,"direction":"用简体中文叙事，保留英文对话。"})
    assert len(calls)==1 and calls[0]["temperature"]==get_settings().content_temperature
    assert events[-1]["type"]=="done" and events[-1]["result"]["content"]==good

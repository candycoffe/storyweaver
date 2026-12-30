"""Request-local, read-only lookups on *already authorised* material.

Marks are pointers into sources, not new plot facts. Only a complete, visible
statement can be a pointer. Plans, dialogue and uncertainty are never promoted
to verified changes. No database, global cache, provider, or persisted index.
"""
from __future__ import annotations

from app.llm.continuation_scope import _speech_ranges, _inside_speech, _QUOTE_MARK
from collections import defaultdict
from dataclasses import dataclass, field, replace
import re
from types import MappingProxyType
from typing import TYPE_CHECKING

from app.llm.continuation_identity import IdentityNames
from app.llm.continuation_selection import Fragment, Passage

if TYPE_CHECKING:
    from app.llm.continuation_fit import Part

# Finite families of narrative acts, not proper nouns or chapter ordinals.
_RULES = {
    "home": r"家乡|故乡|老家|祖籍|故里|出生地|长大的地方",
    "vow": r"答应|承诺|应允|发誓|立誓|约定|约好|许诺|誓言",
    "release": r"解除|解约|不必遵守|不再作数|作废|(?:取消|收回|撤销|撤回)[^。！？；，,\n]{0,48}(?:约定|承诺|誓言|誓约)|不用再守",
    "break": r"背叛|背弃|决裂|反目|绝交|分道扬镳|断交|断绝来往|各奔东西",
    "reconcile": r"和解|和好|冰释前嫌|重归于好|原谅|言归于好",
    "handover": r"转交|交给|交由|交付|交出|寄放|交托|托付|代为保管|寄存|送给",
    "restore": r"交还|归还|取回|拿回|还给|领回|物归原主|重新交到",
    "broken": r"损坏|毁坏|打碎|摔坏|摔碎|坏了|坏掉|停走|停摆|失灵|骨折|受伤|失明|失去意识",
    "repair": r"修好|修复|修妥|修理完|恢复|痊愈|康复|接好了",
    "action": r"升起|打开|开启|推开|启动|开动|拉开|拆开|揭开|接通|放下|关上|关停|合上|撬开|点燃|解开|拧开|落下|清除|放行|开锁|开闸|修闸|开门|摇开|开足|开到|推到底|合拢|升到|降下|撤离|撤退|松开|割断|切断|拉动|移走|搬动|搬走|关掉|熄灭|敲响|移开|放出|掀开|拔出|转动|拉下|剪断|挪开|拔掉|按下|扳动|拆除|抽走|抬起|压下|推倒|封闭|抢修|修复|修理|加固|重启|疏通|改道",
    "cause": r"为了|因为|由于|为的是|缘由|原因|否则|所以|以免|卡住|顶住|堵住|堵塞|淤塞|挡住|缠住|陷进|搁了底|断裂|漏水|导致|使得|造成|出于|缘于|因此|之所以|只因|为免",
    "knowledge": r"知情|不知道|不知情|听说|只知道|只听过|得知|获悉|知晓|明白|知道|发现|告知|告诉|听到|听见|看见|看过|瞒着|蒙在鼓里|收到|获知|读过|藏好|揭示|揭穿|揭晓|揭开|揭露|认出|回收|兑现|暗号",
}
_MARKER = re.compile("|".join(_RULES.values()))
# A statement may belong to more than one group (e.g. a causal rift).
_TEST = {k: re.compile(v) for k,v in _RULES.items()}
_STOP = "。！？!?；;\n"
_BOUND = re.compile(r"[。！？!?；;\n]")
_SENTENCES = re.compile(r"[^。！？!?；;\n]*[。！？!?；;\n]|[^。！？!?；;\n]+\Z")
_HYP = re.compile(r"听说|据说|传言|传闻|猜测|猜想|也许|或许|可能|好像|仿佛|要是|如果|假如|假设|倘若|计划|打算|本想|原想|准备|想象|梦见|回忆|回想|记得|谎称|撒谎|佯称|声称")
_RECALL = re.compile(r"回忆|回想|想起当年|忆起|记得那|假如|如果|要是|梦见|谎称|撒谎|假装|假想|假设")
_NOT_DONE = re.compile(r"(?:并不曾|还没(?:有)?|没有|尚未|并未|不能|不会|不肯|不曾|从未|拒绝|并非|未曾|不愿).{0,3}$")
# The object may separate a negation from the actual verb ("尚未把…交还").
# Restrict this longer scope to explicit 把/将 constructions in one clause.
_NEGATED_OBJECT = re.compile(r"(?:并不曾|还没(?:有)?|没有|尚未|并未|未曾|不曾|从未|未能|不能|不会|不肯|不愿|没)(?:曾经?|亲自|亲手)?[把将][^，、：；。！？!?;\n]{1,48}$")
_OBJECT_CHANGES = frozenset(("handover","restore","broken","repair"))
# Dialogues and unexecuted instructions are evidence of speech/intent, not of
# an object changing hands or condition. Scope them to an action, not to every
# other statement in the same sentence.
_CLAUSE_END = re.compile(r"[，,:：]")
_OBJECT_DIRECTIVE = re.compile(
    r"嘱咐|叮嘱|嘱托|吩咐|命令|要求|指示|叮咛|交代|劝告|劝说|建议|提议|请求|拜托|提醒|催促|"
    r"告诉|转述|谈到|提到|讨论|商量|问(?:过|道)?|说道|说过|曾说|说要|说是|说|"
    r"答应|承诺|许诺|计划|本来想|原本想|本想|意欲|拟将|拟把|让|叫(?![做作名])|希望|想要|误以为|以为|自认|将要|原本要|务必|必须|应当|应该|最好|不要|别把|请把|请将")
_SPEECH_FINISHED = re.compile(r"(?:说|讲|谈|问|答)(?:完|罢|毕)(?:后|便|就|随即|接着|而后)?")
_NARRATED_CONFIRM = re.compile(
    r"果然|照办|照做|确实|真的|亲手|亲自|终于|^[\u3400-\u9fff·]{1,8}?(?:当晚|次日|翌日|当天|随即|随后|这才|便|就)")
_OBJECT_QUESTION = re.compile(r"[吧吗么呢？?][。！？!?；;，,:：\s]*$")
_CORRECTION = re.compile(r"其实|实际上|事实上|根本|压根|原来|并未|从未")
_DENIAL_FORM = r"(?:根本|一直|始终|压根|真正|真的|实际|曾经|亲自){0,3}(?:没有|还没(?:有)?|尚未|并未|未曾|不曾|从未|没)(?:真正|真的|实际|曾经|亲自)?"
_DENIED_OBJECT_CHANGE = {
    k: re.compile(_DENIAL_FORM + v + r"(?:了|过)?(?:[。！？!?；;，,\s]|$)")
    for k,v in {
        "handover":r"(?:交(?:出去|出|付)?|转交|送出|寄放|寄存|托付)",
        "restore":r"(?:归还|交还|取回|拿回|领回|还)",
        "broken":r"(?:损坏|毁坏|打碎|摔坏|摔碎|坏)",
        "repair":r"(?:修好|修复|修妥|修理完)",
    }.items()
}

_RETURN = re.compile(r"返乡|回乡|回老家|回故乡|回乡下|归乡|故地重游|重返故里|回到(?:了)?(?:家乡|故乡|老家)|返回(?:家乡|故乡|老家)|踏上归途|回到(?:了)?故里")
_MEET = re.compile(r"重逢|重聚|再见面|再次.{0,3}见面|久别.{0,4}相见|重又相见|再次相逢|重新相聚")
_OBJECT = re.compile(r"手持|取出|掏出|拿出|使用|随身|佩戴|握着|提起|拿起|摸到|触碰|启动|戴上|打开|转动|走时|取下|持有|握住|点亮|走得|望着|查看|带着|举起|背起|带上|抽出|摸出|取用|穿上|拎起|揣着|拿着|摇动|撑开|捧着|挥动|拔出|取来|带来|戴着|举着|点燃|推着|提着|拆开|披上|背着|行走|奔跑|跑步|负重")
_TOUCH = re.compile(r"抚摸|触摸|触碰|摸到|拿起|拿着|握住|握着|看着|望着")
_USE = re.compile(r"走时|准确|走得|启动|运转|正常|点亮|开动|使用|报时|跳动")
_ACTION = re.compile(r"原因|为何|为什么|缘由|后果|结果|结局|承接|接着|接下来|下一幕|后续|如何|后来|怎么|追问|缘故|发生了什么|解释|代价|影响|回顾|复述|描述|复盘|回想|经过|缘起|何故|何以|成败")
_HEARING = re.compile(
    r"^([\u3400-\u9fff·]{2,6}?)(?:只|刚刚?|才|曾经?|早已|已经|也|从未|还没|没有|尚未|不曾|没|从没)?"
    r"(?:听说|听到|听见|获悉|得知|知晓|听过)"
)
_KNOW = re.compile(r"揭示|揭开|揭穿|揭露|查明|发现|得知|知情|通知|告知|告诉|信中|暗号|线索|消息|真相|待办|知道|听闻|听到|听说|获悉|明白|询问|打听|转告|透露|说出|讲述|传达|坦白|提及|提起|解释|追问|问起|公开|通报|宣布|证实|确认|汇报|转述|读到|认出|保密|泄露|知晓")
_PLACE = re.compile(r"(?P<who>[\u3400-\u9fffA-Za-z·]{2,12}?)(?:的)?(?:家乡|故乡|老家|祖籍|故里|出生地|长大的地方)(?:就)?(?:在|是|位于|叫作?|名叫|为)(?P<place>[\u3400-\u9fffA-Za-z·]{2,14})")
_INVERSE = re.compile(r"(?P<place>[\u3400-\u9fffA-Za-z·]{2,12}?)(?:是|就是)(?P<who>[\u3400-\u9fffA-Za-z·]{2,12}?)的(?:家乡|故乡|老家|故里)")
_STOPWORDS = set("这个 那个 自己 本来 准备 结果 原因 后来 终于 因为 之前 这个人 那个人 下一幕 父亲 母亲 姐姐 妹妹 哥哥 衣袋 当时 手里 手中 口袋 东西 物件 他们 她们 一个人 前文 只有 不是 回去 这里 那里 这只 那只 一只 一把 那把 这把 明确 交给 保管 解除 回到 再次 续写 内容 这里 那里 知道 故乡 家乡 亲自 记得 那时 打开 事情 窗外 从来 此生 整个 读者 【 】".split())
_CLONE = re.compile(r"复制品|仿制品|赝品|仿品|仿造|复制的|另(?:外)?一(?:只|把|枚|件|个|支|块|条|张|本|盏|柄|台|部|面|根|副|套|款)|(?:新|刚)(?:买|购|做|制|换)(?:来|到|回|好)?的")
_NUMBER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._\-]{1,24}|[\u3400-\u9fff]{2,}")
# Recognisable object names can be short; an unqualified pronoun/classifier is not an identifier.
_QUALIFIED_OBJECT=re.compile(r"([东西南北上下左右前后])([\u3400-\u9fff]{0,2}?(?:闸|阀|舱|桥|门|塔|灯|井|炉|堤|坝|渠|港|渡))")
_ANONYMOUS = set("他们 她们 我们 大家 众人 人们 那里 此地 这里 那只 这只 那个 这个 自己".split())

class ChecksUnavailable(RuntimeError):
    """Recoverable failure strictly inside the optional selection extension."""

@dataclass(frozen=True, slots=True)
class Mark:
    fragment: Fragment
    kinds: frozenset[str]
    uncertain: bool

@dataclass(frozen=True)
class CheckGroup:
    kind: str
    subject: str
    object: str
    fragments: tuple[Fragment,...] = ()
    parts: tuple[Part,...] = ()
    status: str = "historical"
    needs_review: bool = False

    @property
    def key(self):
        return self.kind,self.subject,self.object

@dataclass(frozen=True)
class CheckSelection:
    groups: tuple[CheckGroup,...] = ()
    soft_limit_reached: bool = False
    # Spans which would misleadingly qualify an ambiguous destination ONLY for this task.
    unbound: tuple[Fragment,...] = ()

    def fragments(self):
        return tuple(dict.fromkeys(f for g in self.groups for f in g.fragments))

def _uncertain(text, kinds):
    if _HYP.search(text): return True
    return any(_NOT_DONE.search(text[:m.start()]) or
               (k in _OBJECT_CHANGES and _NEGATED_OBJECT.search(text[:m.start()]))
               for k in kinds for m in _TEST[k].finditer(text))

def _same_act_correction(text, start, kind, quotes, actor):
    for m in _DENIED_OBJECT_CHANGE[kind].finditer(text):
        prefix=text[:m.start()]
        if (_inside_speech(quotes,start+m.start()) or not _CORRECTION.search(prefix+m.group()) or
            _HYP.search(prefix) or _OBJECT_DIRECTIVE.search(_SPEECH_FINISHED.sub("",prefix))):
            continue
        # An unqualified adjacent denial can refer back to the same actor.
        # A different stated person cannot retract this person's earlier act.
        remainder=re.sub(r"其实|实际上|事实上|根本|压根|原来|但(?:是)?|可是|然而|却|后来|一直|始终|当时|此前|自己|他|她|它|[，,:：\s]", "", prefix)
        if not remainder or (actor and remainder==actor):
            return True
    return False


def _retracted(source, stop, kind, quotes, actor):
    # Only an explicit, immediately adjacent correction of the same unqualified
    # act can invalidate the preceding assertion. Other named actors, dialogue
    # claims, and later non-returns cannot cancel the already narrated handover.
    raw=source[stop:stop+96];tail=raw.lstrip("。！？!?；;，,：: \n")
    next_clause=re.split(r"[。！？!?；;，,\n]",tail,1)[0]
    return _same_act_correction(next_clause,stop+len(raw)-len(tail),kind,quotes,actor)


def _asserted_objects(source,a,b,kinds,quotes,uncertain):
    """Return exact, locally asserted object-state spans.

    Retain the original whole sentence for ordinary unambiguous assertions.
    In a mixed sentence use only the enacted clause so a different command
    or negated object's name cannot bind to the enacted verb.
    """
    wanted=kinds&_OBJECT_CHANGES
    if not wanted:return ()
    boundaries=[a]
    boundaries.extend(m.end() for m in _CLAUSE_END.finditer(source,a,b)
                      if not _inside_speech(quotes,m.start()))
    boundaries.append(b)
    rows=[];seen=0;accepted=0;prior=""
    conditional=False
    for start,end in zip(boundaries,boundaries[1:]):
        text=source[start:end];valid=set()
        actor=_actor_before_transfer(text)
        if conditional and re.search(r"然而|但(?:是)?|实际上|事实却是", text):
            conditional=False
        conditional = conditional or bool(re.search(r"如果|假如|要是|倘若|假设|一旦|万一",text))
        pending=bool(_OBJECT_DIRECTIVE.search(_SPEECH_FINISHED.sub("",prior))) and not any(
            _TEST[k].search(prior) for k in _OBJECT_CHANGES)
        for kind in wanted:
            for m in _TEST[kind].finditer(text):
                seen+=1
                prefix=text[:m.start()]
                suffix=text[m.end():]
                if (conditional or _inside_speech(quotes,start+m.start()) or
                    _HYP.search(prefix) or _NOT_DONE.search(prefix) or _NEGATED_OBJECT.search(prefix) or
                    _OBJECT_DIRECTIVE.search(_SPEECH_FINISHED.sub("",prefix)) or
                    (pending and not _NARRATED_CONFIRM.search(prefix)) or
                    _OBJECT_QUESTION.search(suffix) or
                    _same_act_correction(suffix,start+m.end(),kind,quotes,actor) or
                    _retracted(source,end,kind,quotes,actor)):
                    continue
                accepted+=1;valid.add(kind)
        if valid:rows.append((start,end,frozenset(valid)))
        prior=text
    if rows and accepted==seen and not uncertain:
        active=frozenset(k for _,_,ks in rows for k in ks)
        if len(rows)==1 or active == {"repair"} and not any(
                _actor_before_transfer(source[start:end]) for start,end,_ in rows[1:]):
            # Preserve a complete original statement such as a confirmed
            # repair followed by its corroborating state in the next clause.
            return ((a,b,active),)
    return tuple(rows)


def _mark_ranges(source,classification):
    # Fast path on long neutral chapters. Otherwise locate complete sentence
    # boundaries once; do not run a separate backwards search per action.
    if not _MARKER.search(source):return ()
    ranges=[];start=0;last={}
    quotes=_speech_ranges(source) if _QUOTE_MARK.search(source) else ()
    def add_row(a,b,kinds,uncertain,text=None):
        if not kinds:return
        if text is None:text=source[a:b]
        row=(a,b,kinds,uncertain)
        # Same wording inside and outside dialogue is not the same state.
        # Preserve first and last equal classified spans per chapter.
        key=(text,kinds,uncertain)
        if key in last:
            ix=last[key]
            if ix is None:last[key]=len(ranges);ranges.append(row)
            else:ranges[ix]=row
        else:last[key]=None;ranges.append(row)
    def scan(a,b,text,info):
        if len(text)>1100:
            # There is no trustworthy sentence boundary inside this run; use
            # a bounded local excerpt as a clue, never a verified state change.
            m=_MARKER.search(text)
            if not m:return
            a2=a+max(0,m.start()-420);b2=a+min(len(text),m.end()+420)
            clue=source[a2:b2]
            kinds=frozenset(k for k,rx in _TEST.items() if rx.search(clue))
            ranges.append((a2,b2,kinds,True));return
        if info is None:
            kinds=frozenset(k for k,rx in _TEST.items() if rx.search(text)) if _MARKER.search(text) else frozenset()
            info=(kinds,bool(kinds) and _uncertain(text,kinds),kinds.isdisjoint(_OBJECT_CHANGES))
            if len(classification)<4096:classification[text]=info
        kinds,uncertain,_=info
        if not kinds:return
        # An attributed utterance cannot change the narrator's timeline.
        if quotes:
            kinds=frozenset(k for k in kinds if k in _OBJECT_CHANGES or any(
                not _inside_speech(quotes,a+m.start()) for m in _TEST[k].finditer(text)))
        if not kinds&_OBJECT_CHANGES:
            add_row(a,b,kinds,uncertain)
            return
        actual=_asserted_objects(source,a,b,kinds,quotes,uncertain)
        other=kinds-_OBJECT_CHANGES
        if len(actual)==1 and actual[0][:2]==(a,b) and not uncertain:
            add_row(a,b,other|actual[0][2],False)
            return
        add_row(a,b,other,uncertain)
        for x,y,verified in actual:
            add_row(x,y,verified,False)
    for sentence in _SENTENCES.findall(source):
        a = start
        start += len(sentence)
        info = classification.get(sentence)
        if info is not None and not info[0]:
            continue
        # Without dialogue or an object transfer there is no surrounding
        # clause to inspect. Reuse the classified sentence without slicing.
        if not quotes and info is not None and info[2]:
            add_row(a, start, info[0], info[1], sentence)
        elif len(sentence) > 1:
            scan(a, start, sentence, info)
    return tuple(sorted(ranges,key=lambda r:r[0]))


def _matches(text, other, *, minimum=2):
    """Most specific shared literal, not a similarity score or a plot verdict."""
    if not text or not other:return ""
    for n in range(12,minimum-1,-1):
        for token in _NUMBER.findall(text):
            # Long runs may contain verbs as well as the shared noun; discard grammatical joins.
            for pos in range(len(token)-n+1):
                s=token[pos:pos+n]
                if s in _STOPWORDS or s in _ANONYMOUS or s.isdecimal():continue
                if s[0] in "的了着和与及也都将会我他她它这那一从把在是" or s[-1] in "的了着和与及于将从正就把在":continue
                if s in other:return s
    return ""

def _same_name(name,query,aliases):
    if name in _ANONYMOUS:return ""
    resolver=IdentityNames.coerce(aliases)
    matched=resolver.match(name,query)
    if matched:return matched
    # Narrative prefixes occasionally precede the confirmed subject.
    for prefix in ("当年","其实","原来","从前","当时"):
        if name.startswith(prefix):
            return _same_name(name[len(prefix):],query,resolver)
    return ""

def _ids_in_query(text, aliases):
    return IdentityNames.coerce(aliases).labels_in_text(text)

def _object_uses(text):
    """Only actual uses can prompt a custody check. Keep later positive clauses."""
    for match in _OBJECT.finditer(text):
        prefix = text[max(0, match.start()-64):match.start()]
        if (re.search(r"曾经|当年|那年|回想|问(?:起|道|过)|询问|有谁|是否|若是|假使|倘使", prefix)
                or _NOT_DONE.search(prefix) or _NEGATED_OBJECT.search(prefix)
                or re.search(r"(?:没|未|不曾|并非|不要|禁止|不准|未能)(?:再|曾|亲手|亲自|真正|真的|试图)?$",prefix)):
            continue
        yield match


# A matching modifier alone cannot identify the noun. A clause may continue
# with the next action after a named item, but not with a different head noun
# or the name of an accessory. Do not infer custody from a loose substring.
_ITEM_CONTINUATION = re.compile(
    r"(?:[^\w]|来|去|时|之后|后(?!面|边|方|侧)|前(?!面|边|方|侧)|一看|一瞧|一挥|一下|一转|"
    r"又|再|还|便|却|但|并|就|才|仍|正|已|能|竟|也|向|朝|对|给|替|为|在|往|把|将|"
    r"从|与|和|准备|打算|试|发现|检查|查看|核对|比对|放|递|交|送|转|走|回|看|照|"
    r"打开|修理|使用|指向|寻找|记录|拨|读|写|做|敲|砸|点|吹|划|挡|量|作证|辨认|确认|"
    r"走时|报时|启动|开锁|开门|计时|指路|引路|作响|发出|指认|继续|开始|想要|想起|想|用)"
)


def _object_match(text,source,identities=None):
    # Separate actor from object: sharing just the character's name (or verb)
    # cannot connect a different possession to this task.
    for m in _object_uses(text):
        after = re.split(r"[。！？；\n，、：]",text[m.end():m.end()+45],1)[0]
        prefix=text[max(0,m.start()-32):m.start()]
        # An explicit owner is not a material/color qualifier. Compare the
        # physical description separately, then enforce its identity below.
        def description(value):
            if value.startswith("自己的"):return value[3:]
            if identities is not None:
                resolver=IdentityNames.coerce(identities)
                for _spelling,start,end in resolver._matches(value):
                    if start==0 and value[end:].startswith("的"):
                        return value[end+1:]
            return value
        after=description(after)
        prefix=description(prefix)
        ans=_matches(after,source)
        if not ans and re.search(r"走时|准确|启动|运转|正常|走得|报时",m.group()):
            ans=_matches(prefix,source)
        if ans:
            if after and ans in after:
                pos=after.find(ans)
                # A case, photograph or accessory is not the object itself.
                if all(re.match(r"(?:子?的(?:照片|模型|图案|图纸|钥匙|包装|外壳)|盒|套|扣|架|袋|封面|说明书|模型|照片|仿品)",source[x.end():])
                       for x in re.finditer(re.escape(ans),source)):
                    continue
                tail=after[pos+len(ans):]
                if tail and not _ITEM_CONTINUATION.match(tail):
                    continue
                if pos:
                    # An explicit differing qualifier (a copper watch vs a
                    # silver watch) cannot be discarded to get a generic hit.
                    lead=after[:pos].rstrip("的")
                    if lead and lead[-1] not in "这那只把枚个件面支柄张本副套块条盏根台部了出一着在过其":
                        if lead[-1]+ans not in source and lead[-1]+"的"+ans not in source:continue
            if ans.startswith(("那只","这只","一只","只表","那把","这把")):continue
            return ans
    return ""

def _actor_before_transfer(text):
    match=re.match(r"(?:当时|后来|此前)?([\u3400-\u9fff·]{2,8}?)(?:把|将|亲手把|亲自把|曾将|曾把)",text)
    if not match:return ""
    # The temporal confirmation is not part of the actor's name.
    name=re.split(r"当晚|次日|翌日|当天|随即|随后|终于|果然|说完|便|这才",match[1],1)[0]
    return name if len(name)>=2 and name not in _ANONYMOUS else ""


# Bind each physical-object state to a locally identified owner, not to every
# name in the sentence. None denotes an explicitly ambiguous identity; an
# empty string denotes genuinely absent ownership information. Both are
# distinct from a confirmed stable identity label.
_ACTOR_CONTEXT = re.compile(r"(?:^|[：:，,])(?:后来|此前|当时|那时|次日|翌日|当晚)?([\u3400-\u9fff·]{2,8}?)(?:从|把|将|亲手|亲自|拿回|取回|领回|借来|借用|随身|佩戴|取出|掏出|拿出|拿起|使用|握着|打开|戴上|摸到|触碰|提起|带着|举起|背起|捧着|拿着|挥动|拎起|提着|带上|抽出|取用|揣着|摸出|背着|举着|握住|手持)")
_RETURN_TO = re.compile(r"(?:交还|归还|返还)(?:了)?给|还给|重新交到")
_TRANSFER_TO = re.compile(r"(?:转交|交给|交由|交付|交托|托付|送给|寄放|交予|交到)(?:了)?(?:给)?")
_ACTUAL_RESOLUTION = re.compile(r"取回|交还|归还|借来|借用|借看|借给|拿回|修好|修复")

def _label(name,resolver):
    if not name:return ""
    known=resolver.labels_in_text(name)
    if len(known)==1:return next(iter(known))
    if resolver.has_mentions(name):return None
    return name

def _object_possessor(text,obj,resolver):
    owners=set();ambiguous=False
    for pos in (m.start() for m in re.finditer(re.escape(obj),text)):
        before=text[max(0,pos-42):pos]
        # Only a possessive immediately modifying this concrete object. A
        # name's pocket/room followed by a use or transfer is not its owner.
        for spelling,_,end in resolver._matches(before):
            gap=before[end:]
            if (not re.match(r"(?:自己)?的",gap) or len(gap)>24
                    or _OBJECT.search(gap) or _MARKER.search(gap)
                    or re.search(r"[，、：；。！？!?;,\n]",gap)):
                continue
            label=_label(spelling,resolver)
            if label is None:ambiguous=True
            elif label:owners.add(label)
    if ambiguous or len(owners)>1:return None
    return next(iter(owners),"")

_MANNER = re.compile(
    r"(?:手中|手里|手心|手上|掌中|掌心|怀里|一手|双手|左手|右手|随手|亲手|小心|轻轻|"
    r"紧紧|缓缓|默默|悄悄|慢慢|匆匆|突然|忽然|用力|顺手|径直|随即|立刻|终于)(?:地)?$"
)


def _object_actor(text,resolver,*,history=False):
    if history:
        raw=_actor_before_transfer(text)
        if raw in {"有人","别人","某人","陌生人","路人"}:return None
        if raw:return _label(raw,resolver)
        actions=[_TEST[k].search(text) for k in _OBJECT_CHANGES]
        found=min((m for m in actions if m),key=lambda m:m.start(),default=None)
    else:
        found=_OBJECT.search(text) or _TEST["restore"].search(text) or _ACTUAL_RESOLUTION.search(text)
    if not found:return ""
    prefix=text[:found.start()]
    # Do not shorten a newly introduced actor to a known name prefix.
    clause = re.split(r"看见|瞧见|目睹|发现|见到|望见|看到", text)[-1]
    if not history and clause != text and _OBJECT.search(clause):
        return _object_actor(clause, resolver)
    stated=_ACTOR_CONTEXT.search(text)
    actor = stated[1] if stated else ""
    # A complete registered name takes priority over a grammatical suffix.
    if actor and actor not in resolver.owners:
        bare = _MANNER.sub("", actor)
        if len(bare) >= 2:
            actor = bare
        if resolver.is_extended_name(actor):
            return actor
        if not history and actor not in resolver.owners:
            for _, start, end in resolver._matches(actor):
                if (start and end == len(actor)
                        and not re.fullmatch(r"写|请写|描写|让|请让|安排|此时|这时|随后|接着|最后|只见|忽然|突然|主角|此刻|镜头转向",actor[:start])):
                    return actor
    identities=resolver.labels_in_text(prefix)
    if not history and identities and re.search(r"的(?:老师|同伴|朋友|兄弟|家人|姐姐|妹妹|弟弟|哥哥|父亲|母亲)$",prefix):
        return None
    if len(identities)==1:return next(iter(identities))
    if resolver.has_mentions(prefix):return None
    # A historical passive description such as "从箱底取出的…交给某人"
    # has no stated owner; never invent a person out of its location phrase.
    if history:return ""
    if actor and actor not in _ANONYMOUS and actor not in _STOPWORDS and not actor.startswith(("从","在","由","把","将","有人","他","她","它","这","那")):
        return _label(actor,resolver)
    return ""

def _object_recipient(text,resolver,rx):
    m=rx.search(text)
    if not m:return ""
    tail=re.split(r"[，、：；。！？!?;,\n]",text[m.end():],1)[0].lstrip("了 ")
    identities=resolver.labels_in_text(tail)
    if len(identities)==1:return next(iter(identities))
    if resolver.has_mentions(tail):return None
    return ""

def object_scene_identity(text,obj,resolver):
    """(object owner, acting character) in this local object statement."""
    resolver=IdentityNames.coerce(resolver)
    actor=_object_actor(text,resolver)
    explicit=_object_possessor(text,obj,resolver)
    return (explicit if explicit!="" else actor),actor

def _history_object_owner(text,obj,kind,resolver):
    explicit=_object_possessor(text,obj,resolver)
    if explicit=="" and re.search(r"自己的[^，、：；。！？!?;\n]{0,24}"+re.escape(obj),text):
        explicit=_object_actor(text,resolver,history=True)
    if kind=="restore":
        recipient=_object_recipient(text,resolver,_RETURN_TO)
        if recipient!="":
            # A stated owner and a different return recipient do not prove
            # that either's own item is back with its original owner.
            return None if explicit!="" and explicit!=recipient else recipient
        if _RETURN_TO.search(text):return ""
        if re.search(r"取回|拿回|领回",text):
            return explicit if explicit!="" else _object_actor(text,resolver,history=True)
        return explicit
    if explicit!="":return explicit
    if kind=="repair":
        # A repairer is not automatically its owner; an explicitly identified
        # actor can support the same owner's repair but not cancel a different
        # person's independently bound damaged object.
        actor=_actor_before_transfer(text)
        return _label(actor,resolver) if actor and resolver.has_mentions(actor) else ""
    return _object_actor(text,resolver,history=True)

def object_statement_matches(text,group,resolver):
    """Do not let another holder's action silence this group's advisory."""
    if _OBJECT.search(text) and not any(_object_uses(text)):
        return False
    if group.object not in text and not any(_object_match(text,f.text) for f in group.fragments):
        return False
    owner,_=object_scene_identity(text,group.object,resolver)
    return owner is not None and (not owner or not group.subject or owner==group.subject)

def _resolved(text):
    spans=_speech_ranges(text)
    return any(not _inside_speech(spans,m.start()) and not _NOT_DONE.search(text[:m.start()])
               and not _NEGATED_OBJECT.search(text[:m.start()])
               for m in _ACTUAL_RESOLUTION.finditer(text))


def object_resolution_matches(text,group,resolver):
    return bool(_resolved(text) and not (_HYP.search(text) or _RECALL.search(text))
                and object_statement_matches(text,group,resolver))

def object_local_statements(text,resolver=None):
    resolver=IdentityNames.coerce(resolver)
    # Preserve one person's multi-clause action; split at a new, explicitly
    # identified acting character instead of treating all named people as its
    # subject. No owner is inferred from a conjunction alone.
    # Mask speech before splitting, so interior punctuation cannot turn a
    # quoted action into narration. Keep quoted item names without a verb.
    if _QUOTE_MARK.search(text):
        spans = [(a,b) for a,b in _speech_ranges(text)
                 if _OBJECT.search(text,a,b) or _ACTUAL_RESOLUTION.search(text,a,b)]
        if spans:
            chunks = []
            prev = 0
            for a,b in spans:
                chunks.append(text[prev:a])
                prev = b
            chunks.append(text[prev:])
            text = "。".join(chunks)
    for sentence in _BOUND.split(text):
        sentence=sentence.strip()
        chunk="";subject=""
        for clause in _CLAUSE_END.split(sentence):
            actor=_object_actor(clause,resolver)
            if chunk and subject and actor and actor!=subject and (_OBJECT.search(clause) or _ACTUAL_RESOLUTION.search(clause)):
                yield chunk
                chunk="";subject=""
            chunk=(chunk+"，"+clause) if chunk else clause
            if actor and not subject:subject=actor
        if chunk:yield chunk


def _common_action(text,source):
    # Direction/side/name matter. Prefer the named object of the action from
    # the subject query; never use only "结果" or the action verb by itself.
    named={side+base for side,base in _QUALIFIED_OBJECT.findall(text)}
    for token in sorted(named,key=lambda v:(-len(v),v)):
        if token in source:return token
    match=re.search(r"([\u3400-\u9fffA-Za-z0-9·]{1,9}(?:闸|锁|门|阀|舱|桥|灯|机|船|匣|壶|箱|钟|柜|笼|塔|井|炉|盖))",text)
    if match:
        candidate=match[1]
        for n in range(min(8,len(candidate)),1,-1):
            term=candidate[-n:]
            if term in source and term not in {"开闸","开锁","开门","修闸","船闸","揭盖","结果","的门"}:
                return term
        # A named direction absent in the evidence is not the same object.
        if re.search(r"[东西南北上下左右][闸锁门舱桥]",candidate):return ""
    for s in re.findall(r"[「“《『]([^」”》』]{2,24})[」”》』]",text):
        if s in source:return s
    # Non-enumerated named instruments or devices (e.g. the object of a
    # scene-specific repair). Verbs and generic referents alone don't bind.
    for m in re.finditer(r"(?:修理|修复|启动|移动|转移|取下|关停|打开|升起|落下|接通|清理|疏通|开启)(?:了|的)?([\u3400-\u9fffA-Za-z·]{2,14})",text):
        obj=re.split(r"的(?:结果|后果|原因)|之后|后来|为何|之前|结果|是否|并且",m[1])[0]
        if len(obj)>=2 and obj not in _STOPWORDS and obj in source:return obj
    for act in _TEST["action"].finditer(text):
        after=text[act.end():].lstrip("了")
        for n in range(min(12,len(after)),1,-1):
            noun=after[:n]
            if noun not in _STOPWORDS and noun in source and act[0] in source:
                return noun
    return ""


_ANCHOR_STOP=_STOPWORDS | set("是否 曾经 当年 关于 情况 如何 问起 这件 当时 承诺 约定 发誓 今天 消息 打算 准备 对方 那件 事情 当初 自己 那个 当年 告诉 终于".split())


def _topic_overlap(query, source):
    """Require independent literal anchors, not just one common word."""
    first=""
    for word in _NUMBER.findall(query):
        for pos in range(len(word)-1):
            pair=word[pos:pos+2]
            if pair in _ANCHOR_STOP or pair not in source or _KNOW.search(pair) or _ACTION.search(pair):
                continue
            if not first:first=pair
            elif not set(pair).intersection(first):return first+pair
    return ""


def _stable_unique(marks):
    seen=set()
    for mark in marks:
        f=mark.fragment
        # Same sentence in source and its valid summary is not independent corroboration.
        key=(f.passage.node_id,f.text.strip())
        if key not in seen:
            seen.add(key);yield mark

@dataclass(frozen=True)
class HistorySnapshot:
    passages: tuple[Passage,...]
    parts: tuple[Part,...]
    recent_ids: frozenset[str]
    aliases: object = field(repr=False)
    _by_kind: object = field(repr=False)
    _home: tuple = field(repr=False)

    def select(self,text:str)->CheckSelection:
        return select_history(self,text)

@dataclass(frozen=True, slots=True)
class _IndexedMarks:
    """Flat rows avoid a pair of containers for every unused historical clue."""
    rows: tuple

    def __len__(self):
        return len(self.rows) // 5

    def __iter__(self):
        fields = iter(self.rows)
        for passage, start, end, kinds, uncertain in zip(fields, fields, fields, fields, fields, strict=True):
            yield Mark(Fragment(passage, passage.start + start, passage.start + end,
                                "history_evidence"), kinds, uncertain)


def prepare_history(passages,parts,recent_ids,aliases=None):
    items=tuple(sorted(passages,key=lambda p:(p.order,p.start,p.kind!="node",p.node_id)))
    groups=defaultdict(list)
    homes=[]
    classification={};templates={}
    for p in items:
        # Only request-local offsets are cached. Rebind chapter identity,
        # generation, hash and exact authorised span separately for every copy.
        offsets=templates.get(p.text)
        if offsets is None:
            offsets=_mark_ranges(p.text,classification)
            if len(templates)>=32:templates.pop(next(iter(templates)))
            templates[p.text]=offsets
        for offset in offsets:
            a,b,kinds,uncertain=offset
            # Identity and custody need stable Mark objects at preparation.
            # Other categories only need their source positions until queried.
            mark = None
            for kind in kinds:
                if kind == "home" or kind in _OBJECT_CHANGES:
                    if mark is None:
                        mark=Mark(Fragment(p,p.start+a,p.start+b,"history_evidence"),kinds,uncertain)
                    groups[kind].append(mark)
                else:
                    groups[kind].extend((p, a, b, kinds, uncertain))
            if "home" in kinds and not uncertain:
                for rx in (_PLACE,_INVERSE):
                    for match in rx.finditer(mark.fragment.text):
                        place=re.split(r"(?:也是|而非|而不是|那边|当年|因为|后来|并非|不是)",match["place"])[0]
                        if place:homes.append((match["who"].removesuffix("的"),place,mark))
    resolver=IdentityNames.coerce(aliases)
    observed={name for name,_,_ in homes if name not in _ANONYMOUS}
    # Recognise explicit, text-only actors as additional names without
    # conflating distinct cards. This also protects prefix names in books
    # which do not yet have a character-card index.
    observed.update(a for kind in ("handover","restore","broken","repair")
                    for m in groups.get(kind,()) if not m.uncertain
                    if (a:=_actor_before_transfer(m.fragment.text)))
    safe_aliases=resolver.plus_history(observed)
    return HistorySnapshot(items,tuple(p for p in parts if p.key in {"open_events","ledger_facts","ledger_relations"}),
        frozenset(recent_ids or ()),safe_aliases,MappingProxyType({k:tuple(v) if k == "home" or k in _OBJECT_CHANGES else _IndexedMarks(tuple(v))
                                                     for k,v in groups.items()}),tuple(homes))

def select_history(history,text):
    """At most one local cross-check of paired changes, on pre-indexed visible rows."""
    if not (text or "").strip():return CheckSelection()
    rows=history._by_kind
    groups=[]
    unbound=[]
    def add(kind,who,obj,marks,*,status="historical",warn=False,parts=()):
        marks=tuple(_stable_unique(marks))
        if not marks and not parts:return
        gs=CheckGroup(kind,who,obj,tuple(m.fragment for m in marks[:2]),tuple(parts[:2]),status,warn)
        if gs.key not in {g.key for g in groups}:groups.append(gs)

    if _RETURN.search(text):
        bindings=defaultdict(list)
        for name,place,mark in history._home:
            who=_same_name(name,text,history.aliases)
            if who:bindings[who].append((place,mark))
        confirmed=set()
        for who,entries in bindings.items():
            places={p for p,_ in entries}
            if len(places)!=1:continue
            place=entries[-1][0]
            vows=[m for m in rows.get("vow",()) if _same_name(who,m.fragment.text,history.aliases) and
                  place in m.fragment.text and not m.uncertain and "release" not in m.kinds]
            if not vows:continue
            vow=max(vows,key=lambda m:(m.fragment.passage.order,
                                         m.fragment.passage.kind=="node",m.fragment.start))
            confirmed.add(vow.fragment)
            releases=[m for m in rows.get("release",()) if _same_name(who,m.fragment.text,history.aliases)
                      and place in m.fragment.text and not m.uncertain
                      and (m.fragment.passage.order,m.fragment.start)>(vow.fragment.passage.order,vow.fragment.start)
                      and ("vow" in m.kinds or "不必遵守" in m.fragment.text)]
            # If an actual release is present it is the first evidence retained;
            # the old promise alone must not be presented as current.
            add("return",who,place,[releases[-1],vow] if releases else [vow],status="changed" if releases else "historical")
            add("destination",who,place,[entries[-1][1]])
        # A shared name plus 'travelled there' is not evidence that this place
        # is home. Keep unbound promises out of targeted far-history windows.
        for vow in rows.get("vow",()):
            actor=re.match(r"([\u3400-\u9fff·]{2,8}?)(?:把|将|答应|曾经?答应|承诺|发誓|立誓|向)",vow.fragment.text)
            if (vow.fragment not in confirmed and not vow.uncertain and "release" not in vow.kinds
                and actor and (_same_name(actor[1],text,history.aliases) or confirmed
                    or history.aliases.is_unresolved_candidate(actor[1],text))):
                # After an exact return-home identity is established, a second
                # person's otherwise similar remote vow cannot be introduced by
                # generic expansion ("故乡","不再踏进"). Explicit pins remain.
                unbound.append(vow.fragment)

    # Non-geographical promises require speaker and specific subject matter.
    if not _RETURN.search(text):
        for mark in rows.get("vow",()):
            sentence=mark.fragment.text
            if mark.uncertain or "release" in mark.kinds or re.search("不再踏|不再回|不回|不进|不再进",sentence):
                continue
            actor=re.match(r"([\w·]{2,6}?)(?:曾经?|当年)?(?:向|答应|承诺|发誓|立誓|约定|许诺)",sentence)
            if not actor or not _same_name(actor[1],text,history.aliases):continue
            topic=_matches(text.replace(actor[1],""),sentence[actor.end():])
            if not topic or topic in _ANCHOR_STOP:continue
            updates=[x for x in rows.get("release",()) if not x.uncertain
                     and x.fragment.passage.order>mark.fragment.passage.order
                     and topic in x.fragment.text and actor[1] in x.fragment.text]
            add("promise",actor[1],topic,[updates[-1],mark] if updates else [mark],
                status="changed" if updates else "historical")

    if _MEET.search(text):
        for old in rows.get("break",()):
            s=old.fragment.text
            # Parse two expressly linked parties, not single-token co-occurrence.
            pair=re.search(r"([\u3400-\u9fff·]{2,6})[与和跟同]([\u3400-\u9fff·]{2,6}?)(?:因|曾|为|彻底|自此|从此|决裂|背叛|分道|绝交|反目)",s)
            if not pair or old.uncertain:continue
            a,b=pair.groups()
            actor_a,actor_b=_same_name(a,text,history.aliases),_same_name(b,text,history.aliases)
            if not (actor_a and actor_b) or actor_a==actor_b:
                # A reunion with a different, explicitly named counterpart
                # is not a match for this old relationship. Do not introduce
                # the unrelated past rift via a broad optional lexical hit.
                if bool(actor_a)!=bool(actor_b):unbound.append(old.fragment)
                continue
            newer=[m for m in rows.get("reconcile",()) if _same_name(actor_a,m.fragment.text,history.aliases)
                   and _same_name(actor_b,m.fragment.text,history.aliases) and not m.uncertain
                   and (m.fragment.passage.order,m.fragment.start)>(old.fragment.passage.order,old.fragment.start)]
            add("relationship",a,b,[newer[-1],old] if newer else [old],status="changed" if newer else "historical")

    # Drafts often contain several separate scenes. A hypothetical, recollection,
    # different copy or a resolved loan in one sentence cannot cancel a real
    # use of another object elsewhere in the draft. Dedupe only equal queries.
    object_queries=tuple(dict.fromkeys(q.strip() for q in object_local_statements(text,history.aliases)
        if _OBJECT.search(q) and not (_RECALL.search(q) or _CLONE.search(q)
           or re.search(r"听说|据说|传闻|传言|谎称|声称|佯称|想象|只是梦|原来是梦",q))))

    def choose_objects(query):
        candidates=defaultdict(list);matches={}
        for typ in ("handover","broken","restore","repair"):
            for mark in rows.get(typ,()):
                if mark.uncertain or _CLONE.search(mark.fragment.text):continue
                body=mark.fragment.text
                if body not in matches:matches[body]=_object_match(query,body,history.aliases)
                obj=matches[body]
                if obj:candidates[obj].append((typ,mark))
        # Keep long specific identifiers rather than a generic ambiguous suffix.
        for obj,lines in candidates.items():
            if any(obj!=other and obj in other for other in candidates):continue
            for pos,neg in (("handover","restore"),("broken","repair")):
                earlier=[m for t,m in lines if t==pos]
                if not earlier:continue
                resolver=history.aliases
                owner,actor=object_scene_identity(query,obj,resolver)
                bindings={id(m):_history_object_owner(m.fragment.text,obj,pos,resolver) for m in earlier}
                known={v for v in bindings.values() if v}
                if owner is None or (not owner and (len(known)>1 or None in bindings.values())):
                    unbound.extend(m.fragment for _,m in lines)
                    continue
                # Always check a confirmed owner, even when only one historical
                # transfer was actually executed. An unexecuted directive for
                # another owner does not make the other object's state relevant.
                if owner:
                    allowed=[m for m in earlier if bindings[id(m)]==owner
                             or (bindings[id(m)]=="" and "自己的" not in query
                                 and not (known-{owner}) and None not in bindings.values())]
                    if not allowed and pos=="handover" and not _object_possessor(query,obj,resolver):
                        received=[m for m in earlier if _object_recipient(m.fragment.text,resolver,_TRANSFER_TO)==owner]
                        if received:
                            add("receipt",owner,obj,[received[-1]])
                            continue
                    unbound.extend(m.fragment for m in earlier if m not in allowed)
                    if not allowed:continue
                    earlier=allowed
                elif len(known)==1:
                    if re.search(r"(?:^|[，,:：])(?:他|她|有人|别人|那人|路人|陌生人).{0,8}(?:自己|打算|计划|准备)", query):
                        unbound.extend(m.fragment for _,m in lines)
                        continue
                    owner=next(iter(known))
                old=earlier[-1]
                later=[m for t,m in lines if t==neg and (m.fragment.passage.order,m.fragment.start)>(old.fragment.passage.order,old.fragment.start)]
                compatible=[]
                for m in later:
                    restored=_history_object_owner(m.fragment.text,obj,neg,resolver)
                    # A different explicit return recipient/possessor is not
                    # restoration of our item. Unknown restoration is admissible
                    # only if no conflicting confirmed owner exists.
                    if (restored is None or (owner and restored and restored!=owner)
                            or (not restored and owner and known-{owner})):
                        unbound.append(m.fragment)
                    else:compatible.append(m)
                later=compatible
                if pos=="broken" and _TOUCH.search(query) and not _USE.search(query):continue
                resolved_now=_resolved(query)
                recipient=_object_recipient(old.fragment.text,resolver,_TRANSFER_TO) if pos=="handover" else ""
                # When the actor is using a specifically named other owner's
                # item already transferred to this actor, no reacquisition by
                # the original owner is inferred. Keep actual history as context.
                legitimate_recipient=bool(actor and actor==recipient and actor!=owner)
                # Keep adjacent verified transfers of distinct objects together
                # for reading, after resolving each actor from its own clause.
                if pos=="handover":
                    frag=old.fragment
                    for sibling in rows.get(pos,()):
                        other=sibling.fragment
                        if (not sibling.uncertain and other.passage is frag.passage
                                and other.end==frag.start and other.text.endswith(("，",","))
                                and obj not in other.text and _actor_before_transfer(other.text)):
                            old=replace(old,fragment=replace(frag,start=other.start))
                            break
                add("object",owner or "",obj,[later[-1],old] if later else [old],
                    status="changed" if later else "historical",
                    warn=not later and not resolved_now and not legitimate_recipient)
    for query in object_queries:
        choose_objects(query)

    if _ACTION.search(text) or _TEST["action"].search(text):
        action_query=text
        if re.search(r"承接|下一幕|接下来|接着",text) and not _common_action(text,text):
            near=[p for p in history.passages if p.continuity and p.kind=="node"]
            if near:
                last=max(near,key=lambda p:(p.order,p.end))
                tail=[x for x in _BOUND.split(last.text[-280:]) if x.strip()][-1:]
                if tail and _TEST["action"].search(tail[0]):action_query=text+" "+tail[0]
        candidates=defaultdict(list)
        targets={side+base for side,base in _QUALIFIED_OBJECT.findall(action_query)}
        target_types={o[1:] for o in targets}
        cache={}
        for k in ("action","cause"):
            for m in rows.get(k,()):
                if m.uncertain:continue
                body=m.fragment.text
                if body not in cache:
                    mentions={a+b for a,b in _QUALIFIED_OBJECT.findall(body)}
                    incompatible=bool(targets and not (targets & mentions) and any(o[1:] in target_types for o in mentions))
                    anchor=_common_action(action_query,body)
                    if not anchor and not targets and _ACTION.search(text):
                        anchor=_topic_overlap(action_query,body)
                    cache[body]=(anchor,incompatible)
                item,wrong=cache[body]
                if wrong:
                    unbound.append(m.fragment);continue
                if item:candidates[item].append(m)
        for obj,marks in candidates.items():
            causal=[m for m in marks if "cause" in m.kinds]
            completed=[m for m in marks if "action" in m.kinds and re.search(r"终于|结果|却|于是|随即|已经|成功|没能|没有|未能|了|随之|当即|立刻|立即|随后|之后|仍|竟|便|响起|不料|瞬间|顿时",m.fragment.text)]
            # Require the actual outcome, not a plan to obtain one.
            if causal:
                # For an independently identifiable causal clause the preceding
                # completed scene need not be sent to explain the reason.
                cm=causal[0]; cf=cm.fragment; intro=re.search(r"因为|由于|为了|为的是|以免",cf.text)
                if intro and intro.start() and obj in cf.text[intro.start():]:
                    causal[0]=replace(cm,fragment=replace(cf,start=cf.start+intro.start()))
            ordered=([causal[0]] if causal and re.search(r"原因|缘由|为何|为什么",text) else []) + ([completed[-1]] if completed else [])
            if not ordered and causal:ordered=[causal[0]]
            add("action","",obj,ordered,status="historical" if completed else "uncertain")

    if _KNOW.search(text):
        for m in rows.get("knowledge",()):
            if m.uncertain:
                # Hearing a report identifies the listener's knowledge boundary.
                # The reported event itself remains unconfirmed.
                source=m.fragment.text
                listener=_HEARING.match(source)
                if (not listener or _HYP.search(source[listener.end():])
                        or _HYP.search(listener[1]) or not _same_name(listener[1],text,history.aliases)):
                    continue
                topic=_topic_overlap(text,source[listener.end():])
                if topic:add("knowledge",listener[1],topic,[m])
                continue
            q=_common_action(text,m.fragment.text)
            if not q:q=_topic_overlap(text,m.fragment.text)
            if q:add("knowledge","",q,[m])
    # Already-authorised effective ledger snapshots are an independent
    # source, even with no body or summary. Only match the row's identifier
    # AND appropriate action or specific object, not its presentation header.
    object_task=bool(_OBJECT.search(text));know_task=bool(_KNOW.search(text))
    rel_task=bool(_MEET.search(text) or know_task)
    if object_task or rel_task or _ACTION.search(text) or _RETURN.search(text):
        for part in history.parts:
            body=part.text.partition("\n")[2]
            if not body or "同名个体#" in body:continue
            head=body.partition("\n")[0].removeprefix("- ")
            if part.key=="ledger_facts":
                who,sep,value=head.partition("｜")
                if not sep:continue
                matched=who and _same_name(who,text,history.aliases)
                if not matched:continue
                # A single matching name is not enough. A prop named in an
                # actual use or an action matching a condition is informative.
                trigger=""
                if object_task and any(_TEST[k].search(value) for k in ("handover","restore","broken","repair")):
                    for query in object_queries:
                        if _same_name(who,query,history.aliases):
                            # The fact's subject can be an object rather than a
                            # character. In either case demand the named prop,
                            # not merely the actor and a second, different prop.
                            trigger=_object_match(query,value) or _object_match(query,who)
                            if trigger:break
                for kinds,rx in ((("vow","release","home"),_RETURN),(("break","reconcile"),_MEET),(("knowledge",),_KNOW),(("cause","action"),_ACTION)):
                    if rx.search(text) and any(_TEST[k].search(value) for k in kinds):trigger=trigger or who
                if trigger:add("state",who,value.partition("：")[0],(),parts=(part,))
            elif part.key=="ledger_relations" and rel_task:
                pair=head.partition("｜")[0].split(" → ")
                if len(pair)==2 and all(n and _same_name(n,text,history.aliases) for n in pair):
                    add("knowledge" if know_task else "relationship",*pair,(),parts=(part,))
            elif part.key=="open_events" and know_task:
                words=head.partition("｜关键词：")[2].partition("｜")[0].split("、")
                names=[w for w in words if len(w)>=2 and w!="（无关键词）" and _same_name(w,text,history.aliases)]
                if len(names)>=2:add("knowledge",names[0],names[1],(),parts=(part,))
    selected={f for g in groups for f in g.fragments}
    return CheckSelection(tuple(groups[:6]),len(groups)>6,tuple(dict.fromkeys(f for f in unbound if f not in selected)))


def allocate_evidence(checks,items,choose):
    """Optional ranking, still using the existing source-aware budget chooser."""
    permissible={id(p) for p in items}
    missing=[]
    deferred=[]
    if checks.soft_limit_reached:missing.append("history_group_limit")
    # Every question gets a first chance before its second supporting range.
    tried=set()
    for layer in (0,1):
        for g in checks.groups:
            if g.key in tried or len(g.fragments)<=layer:continue
            f=g.fragments[layer]
            if id(f.passage) not in permissible:continue  # fixed quote, delivered elsewhere
            if not choose(f):
                missing.append("history_budget")
                if layer==0 and g.status=="changed":
                    tried.add(g.key);deferred.extend(g.fragments[1:])
    return missing,deferred

def final_coverage(checks,blocks,user):
    """Block identity + source version + actual rendered ranges, not a prompt substring."""
    if checks is None:return False
    if checks.soft_limit_reached:return True
    transmitted=[b for b in blocks if not b.dropped and b.text and b.text in user]
    refs=[(b,r) for b in transmitted for r in b.source_refs]
    for g in checks.groups:
        for ix,f in enumerate(g.fragments):
            fragment=f.text
            if not fragment:return True
            found=False
            for b,r in refs:
                p=f.passage
                if (r.get("node_id"),r.get("source_kind"),r.get("revision"),r.get("content_hash"),r.get("summary_id"))!=(p.node_id,p.kind,p.revision,p.content_hash,p.summary_id):continue
                if not (isinstance(r.get("start"),int) and isinstance(r.get("end"),int)):continue
                if r["start"]<=f.start and f.end<=r["end"] and p.start<=r["start"] and r["end"]<=p.end:
                    # Validate the precise rendered record: another occurrence
                    # in this block, its title or the author's text is not proof.
                    body=p.text[r["start"]-p.start:r["end"]-p.start]
                    label=f"{p.title}（{'全文' if r['start']==0 and r['end']==p.source_length else '节选'} {r['start']}:{r['end']}）\n"
                    if label+body in b.text:found=True;break
            if not found:return True
            # A later change explicitly naming its subject + object may suffice
            # by itself under pressure. A bare "she said yes" never qualifies.
            if ix==0 and g.status=="changed" and g.subject and g.subject in fragment and g.object in fragment:break
        for p in g.parts:
            required={r.get("id") for r in p.refs if r.get("id")}
            if not required or not any(r.get("id") in required and b.id==p.key for b,r in refs):return True
    return False

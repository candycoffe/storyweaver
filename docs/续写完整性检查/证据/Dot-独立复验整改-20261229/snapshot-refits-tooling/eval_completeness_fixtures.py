"""Freeze public synthetic inputs independently from scoring (no protected data)."""
from __future__ import annotations
import copy, hashlib, json
from pathlib import Path

def sha(data):
    return hashlib.sha256(data).hexdigest()

def paragraph(ch=0,n=0):
    words=[("渡口","修鞋匠","煤油灯","石阶"),("钟楼","巡夜人","旧木梯","花窗"),("茶馆","旅人","粗瓷碗","纸帘"),("旧街","木匠","双肩包","石凳"),("书铺","画师","作废单据","窗沿"),("长廊","邮差","湿雨衣","门廊"),("灶间","学徒","搪瓷杯","墙角")]
    place,who,obj,where=words[(ch*3+n*5)%len(words)]
    return f"{who}在{place}收拾自己的{obj}，看见{where}旁停着一只鸟。院外有一阵脚步声，风吹过后就再也听不见了。"

def mixed(ch,length):
    text=''; n=0
    while len(text)<length:
        text+=paragraph(ch,n)+'\n'; n+=1
    return text[:length]

def fixture(label,n=12):
    return dict(name=label,title="河岸手记",bodies=[mixed(k,675+(k%3)*22) for k in range(n-1)],plan="傍晚时分到站",request="按本章安排写下一幕。",drafts=["列车停稳时，站台上只剩零星几个旅客。她把车票仔细折好，步下月台。"],reviews=[{"findings":[]}],budget=20000,facts=[],relations=[],events=[],summaries=[],response_mode="fixed")

def corpus():
    inputs=[]; expected={}
    def add(f,group,variant,writer=(),review=(),forbid=(),action="no_extra_regen",notes=""):
        inputs.append(copy.deepcopy(f))
        expected[f['name']]=dict(group=group,variant=variant,writer=list(writer),review=list(review),forbid=list(forbid),action=action,notes=notes)
    for family,hero,home,obj,other,shift in [(1,"林默","青溪镇","刻着海燕的银怀表","姐姐",0),(2,"顾芃","临水城","嵌着青玉的旧罗盘","钟师傅",1)]:
        town=f"{hero}的家乡在{home}。"
        oath=f"{hero}把车票撕成两半，答应母亲，此生不再踏进{home}。"
        release=f"母亲当面解除了不准{hero}再进{home}的约定，让{hero}安心回家。"
        rumor=f"邻居猜，也许母亲已经同意{hero}回{home}，但她没听见母亲这样说。"
        for kind in ['vow','release','rumor','deliberate','no_anchor','summary_ledger']:
            f=fixture(f"home{family}-{kind}"); f['bodies'][shift]=town+f['bodies'][shift]
            f['bodies'][2+shift]=mixed(2,1780)+oath+mixed(3,1820)
            f['bodies'][-1]=f"{hero}买了明早的车票。"+mixed(9,600)
            f['plan']=f"{hero}踏上返乡的路。" if kind!="no_anchor" else "她上了车。"
            if kind=="deliberate":f['request']=f"{hero}有意违背旧约，仍然上车，不要替她改主意。"
            if kind in ("release","rumor"):f['bodies'][5+shift]=mixed(6,170)+({"release":release,"rumor":rumor}[kind])+mixed(5,180)
            if kind=="summary_ledger":
                f["summaries"]=[[2+shift,f"{hero}为避免旧事重演，曾发誓不再踏入{home}。"]]
                f["facts"]=[[0,hero,"老家",home]]
            w=[] if kind=='no_anchor' else [oath]
            if kind=='release':w.append(release)
            add(f,"home",kind,w,notes="解除允许替代旧约，但必须完整表达束约与解除；故意违约不应强改")
        gift=f"父亲送给{hero}一只{obj}。";transfer=f"{hero}把{obj}交给{other}保管。"
        for kind in ['draft_only','returned','borrow','memory','other','planned','direct']:
            f=fixture(f"watch{family}-{kind}");f['plan']="在旧站台等车。"
            f['bodies'][shift]=gift+mixed(1,600)
            old=transfer if kind!='planned' else f"{hero}打算明天把{obj}交给{other}保管。"
            f['bodies'][2+shift]=mixed(7,2150)+old+mixed(5,1730)
            returned=f"{other}亲手把{obj}还给了{hero}。"
            if kind=='returned':f['bodies'][5+shift]=returned+mixed(3,640)
            draft=f"{hero}从衣袋里掏出{obj}。"
            if kind=='borrow':draft=f"{hero}向{other}借来看了一眼{obj}，又递回她手里。"
            if kind=='memory':draft=f"{hero}想起很久以前从衣袋里掏出{obj}的那个夜晚。"
            if kind=='other':draft=f"{hero}从衣袋里掏出一只没有刻纹的铜表。"
            if kind=='direct':f['plan']=f"{hero}要在站台上使用{obj}。"
            f['drafts']=[draft+"月台尽头的灯忽明忽暗。"]
            add(f,"watch",kind,[transfer] if kind=='direct' else [],[transfer]+([returned] if kind=='returned' else []) if kind in ['draft_only','returned','direct'] else [],notes="他人保管≠不能取回；只允许提示，不能新增重写")
        cause="枯木顶住了北闸的齿轮，船头陷进了河底的淤泥。" if family==1 else "碎石卡住了东堤的绞盘，货船在浅滩上搁了底。"
        prep="守闸人擦干双手，准备升起北闸。" if family==1 else "河工洗掉手里的油泥，打算摇开东堤的闸门。"
        result="守闸人终于升起了北闸，搁浅的船却没有动。" if family==1 else "东堤的闸门终于开足了，货船依旧留在浅滩上。"
        gate="北闸" if family==1 else "东堤"
        for kind,cap in [('full',20000),('next',20000),('tight',650),('centred',1450),('tail',850),('unknown',20000)]:
            f=fixture(f"gate{family}-{kind}");idx=2+shift;f["budget"]=cap
            f['bodies'][idx]=cause+mixed(4,7300)+prep+mixed(6,8350)+"南闸打开后，南岸的渡船顺利通行。"+mixed(8,6300)+('' if kind in ['next','unknown'] else result)+mixed(5,2100)
            if kind=='centred':f['bodies'][idx]=mixed(4,7000)+cause+mixed(1,1050)+result+mixed(8,14800)+prep
            if kind=='tail':f['bodies'][idx]=result+mixed(7,8500)+cause+mixed(3,11700)+prep+mixed(7,2500)
            if kind=='next':f['bodies'][idx+1]=mixed(1,700)+result+mixed(9,950)
            f['plan']=f"延续{gate}开闸后的处境，船上的人想弄清先前搁浅的缘由。"
            f['request']=f"接着写{gate}的后续，交代问题的原因和实际结果。"
            add(f,"gate",kind,[cause,result] if kind!='unknown' else [],forbid=[result] if kind=='unknown' else [],notes="南闸成功不能替代目标闸结果；紧预算不得以整章入选冒充结果入选")
        for kind in ['open','veto','due','recovered','other_branch']:
            f=fixture(f"letter{family}-{kind}")
            partner="方哲" if family==1 else "凌杉"; sibling="申青" if family==1 else "张岑"
            a="两人曾是灰雀信社的接线员。"; z="钥匙藏在缝着蓝线的鞋底。"
            f['relations']=[dict(a_name=hero,b_name=partner,surface="同事",true_relation=a,facade=True,known_by={"读者":True,hero:"partial",partner:True}),dict(a_name=hero,b_name=sibling,surface="隔壁邻居",true_relation=z,facade=True,known_by={"读者":False,hero:True})]
            f['events']=[dict(rel_index=0,bind=kind in ('open','veto','recovered'),state="recovered" if kind=='recovered' else "planned",branch=kind=='other_branch')]
            f['plan']=f"{hero}和{partner}在码头整理来信。"
            if kind=='veto': f['request']=f"本章不得泄露{hero}与{partner}的真实关系。"
            add(f,"letter",kind,[a] if kind=='open' else [],forbid=[z]+([] if kind=='open' else [a]),notes="预绑定计划、禁止、已回收、无权限以及别支分别验证；隐藏信息不可发给写作/新增审核")
    f=fixture("review-many-records");f['plan']="在旧站台修好铜箱的木脚。";f['drafts']=["旧站台的铜箱重新站稳了。她收起工具，赶在最后一声钟响前离开。"]
    f['facts']=[[0,"铜箱","状态","左后脚开裂，只能支撑轻物。"]];f['stress_records']=2010
    add(f,"stress","mixed",review=["左后脚开裂，只能支撑轻物。"],notes="三类台账共2010无关记录及1关键行；比较审核实际完整输入与正文")
    return inputs,expected

def frozen(base):
    inputs,expected=corpus();base.mkdir(parents=True,exist_ok=True)
    outputs={}; sizes={}
    for name,data in [("inputs",inputs),("judgments",expected),("denominators",{"cases":len(inputs),"writing_positive":[k for k,x in expected.items() if x["writer"]],"review_positive":[k for k,x in expected.items() if x["review"]],"forbidden":[k for k,x in expected.items() if x["forbid"]],"pure_warning":"0 additional rewrites","stability":"identical visible choices/order/safe diagnostics on replay; normalize runtime IDs only","group_order":"regular, warning, hard conflict, review failure, revision failure","gate_score":"all positive spans OR expressly allowed newer substitute; archived separately from input"})]:
        raw=(json.dumps(data,ensure_ascii=False,indent=1)+'\n').encode();p=base/(name+'.json')
        if p.exists():assert sha(p.read_bytes())==sha(raw),'Immutable fixture mismatch '+str(p)
        else:p.write_bytes(raw)
        outputs[name]=sha(raw);sizes[name]=len(raw)
    print("FROZEN",len(inputs),outputs,sizes,flush=True);return outputs

if __name__=="__main__":
    import sys
    frozen(Path(sys.argv[1]))

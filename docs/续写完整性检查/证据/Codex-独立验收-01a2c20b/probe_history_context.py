"""Check whether a fictional line can displace an enacted history in real requests."""
import pytest
from test_qa_independent import instrument,record
from test_remediation_selection import chain
from app.config import get_settings

@pytest.mark.parametrize('label,history,request_text,kind,want,forbidden',[
 ('release-quote',['程夏的家乡在鹭岛。','程夏发誓绝不再回鹭岛。','演员念着一段虚构的台词：“听好。父亲解除了程夏不回鹭岛的誓言。”现实中父亲并未同意。'],'程夏踏上返乡的路。','return','historical','父亲解除了程夏不回鹭岛的誓言。'),
 ('release-real',['程夏的家乡在鹭岛。','程夏发誓绝不再回鹭岛。','父亲解除了程夏不回鹭岛的誓言。'],'程夏踏上返乡的路。','return','changed',''),
 ('reunion-quote',['关骏与齐慧因背叛而决裂。','店主照着谣帖念道：“天大的新闻。关骏与齐慧已经和解了。”这是假消息。'],'关骏和齐慧重逢。','relationship','historical','关骏与齐慧已经和解了。'),
 ('reunion-real',['关骏与齐慧因背叛而决裂。','关骏与齐慧已经和解了。'],'关骏和齐慧重逢。','relationship','changed',''),
 ('ship-quote',['工人原打算升起东闸。','导演念出预先写好的台词：“下面是结局。工人终于升起了东闸，货船顺利离港。”实际东闸还没动。'],'工人升起东闸的结果如何？','action','no confirmed outcome','工人终于升起了东闸，货船顺利离港。'),
 ('ship-real',['工人原打算升起东闸。','工人终于升起了东闸，货船顺利离港。'],'工人升起东闸的结果如何？','action','historical',''),
 ('name-new',['贺海的家乡在临水镇。','贺海发誓不再回临水镇。'],'贺海潮准备回老家。','return','none','贺海发誓不再回临水镇。'),
 ('name-known',['贺海的家乡在临水镇。','贺海发誓不再回临水镇。','贺海潮的家乡在松溪村。','贺海潮承诺不再回松溪村。'],'贺海潮准备回老家。','return','historical','贺海发誓不再回临水镇。')])
@pytest.mark.parametrize('cap',[120,20000])
def test_history_context(client,db_session,monkeypatch,label,history,request_text,kind,want,forbidden,cap):
    from app.llm.continuation_checks import HistorySnapshot
    original=HistorySnapshot.select
    local=[]
    def listen(self,*a,**kw):
        result=original(self,*a,**kw)
        local.append([dict(kind=g.kind,status=g.status,fragments=[f.text for f in g.fragments]) for g in result.groups])
        return result
    monkeypatch.setattr(HistorySnapshot,'select',listen)
    monkeypatch.setattr(get_settings(),'context_budget_chars',cap)
    _,path=chain(db_session,history+['石板上落着一片枯叶。']*7,request_text)
    calls=instrument(monkeypatch,request_text)
    r=client.post('/api/v1/nodes/'+path[-1].id+'/content:generate',json={'preview':True,'instruction':'承接场景。'})
    assert r.status_code==200 and [x[0] for x in calls]==['W','V']
    data=r.json()
    observed=[g['status'] for g in local[0] if g['kind']==kind]
    leaked=bool(forbidden and forbidden in calls[-1][2].replace(request_text,''))
    print(label,cap,observed,leaked)
    record(label+'-'+str(cap),sources=history,calls=calls,manifest=data['context_manifest'],quality=data['quality'],local=local,expected=want,wrong_V=leaked)
    if want=='none':assert not observed and not leaked
    elif want=='no confirmed outcome':assert 'historical' not in observed and not leaked
    else:assert observed==[want] and not leaked and history[-1 if not forbidden or label=='name-known' else (1 if label=='release-quote' else 0)].split('。')[0] in calls[-1][2]


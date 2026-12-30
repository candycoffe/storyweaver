import json,pathlib
root=pathlib.Path(r"C:\Users\22284\AppData\Local\Temp\storyweaver-completeness-independent-beab6457fe6e496a9d679d565370f61d-r3\completeness-20261229")
pairs=[json.loads(l) for l in (root/'all-pairs/raw.jsonl').read_text(encoding='utf8').splitlines()]
budgets=[b for r in pairs for k in ("False","True") for b in (r[k]["actual_budget"] or [])]
assert len(budgets)==768 and all(b["known_window"] and b["estimated_input_tokens"]+b["reserved_output"]<=b["window"] for b in budgets)
r=json.loads((root/'refits').read_text(encoding='utf8'))
assert len(r)==2 and all(len(row['profile'])==7 and all(x['selects']==0 for x in row['profile']) for row in r)
for row in r:
 assert row['profile'][1]['sha']==row['profile'][5]['sha']
 assert row['profile'][-1]['error']=='CONTEXT_HARD_WINDOW'
 if row['enabled']:assert not any(k in x['counts'] for x in row['profile'] for k in ('history_prepare','history_select','history_eval','weight_scan'))
print(json.dumps({'budget_valid':len(budgets),'no_hard_window_exceed':True,'refit_profile_count':sum(len(x['profile']) for x in r),'pure_refit_SQL':0,'repeat_same_window_equal':True,'enhanced_history_and_weight_rescans':0,'hard_window_denied':True},indent=2))

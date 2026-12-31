"""Invalidate assembled prompts when the referenced source revision changes."""
from sqlalchemy import select
from app.models import Shot
from app.schemas import load_json_value, dump_json_value


def mark_stale(shot: Shot) -> None:
    if not (shot.positive_prompt or shot.negative_prompt):
        return
    old=load_json_value(shot.prompt_blocks_json)
    blocks=dict(old) if isinstance(old,dict) else {}
    blocks["_stale"]=True
    shot.prompt_blocks_json=dump_json_value(blocks)
    shot.checks_json=None


def invalidate_project_prompts(session, project_id, *, setting_id=None, old_lock_words=None):
    """Only affected author's project; preserve body, manual prompt, and shot lock."""
    for shot in session.scalars(select(Shot).where(Shot.project_id==project_id)):
        if setting_id is not None:
            ids=load_json_value(shot.character_ids_json)
            blocks=load_json_value(shot.prompt_blocks_json)
            prior=(" ".join(str(blocks.get(k) or "") for k in ("subject","environment"))
                   if isinstance(blocks,dict) else "")
            locks=[entry for entry in (old_lock_words or []) if isinstance(entry,dict)
                   and entry.get("id") and entry.get("words") and str(entry["words"]) in prior]
            if not (shot.scene_id==setting_id or (isinstance(ids,list) and setting_id in ids) or locks):
                continue
            if locks and isinstance(blocks,dict):
                blocks["_lock_ids"]=list(dict.fromkeys([*(blocks.get("_lock_ids") or []),
                                                        *(str(entry["id"]) for entry in locks)]))
                shot.prompt_blocks_json=dump_json_value(blocks)
        mark_stale(shot)

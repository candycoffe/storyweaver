"""Explicitly confirmed personal writing preferences."""
from typing import Literal

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.services import accounts, author_preferences as prefs

router = APIRouter(prefix="/author-preferences", tags=["author preferences"])


class Decision(BaseModel):
    decision: Literal["confirmed", "ignored"]


@router.get("", response_model=list[prefs.Preference])
def list_preferences(session: Session = Depends(get_db),
                     current: accounts.CurrentUser = Depends(get_current_user)):
    return prefs.records(session, prefs.owner(current))


@router.post("", response_model=prefs.Preference, status_code=201)
def create_preference(data: prefs.Candidate, session: Session = Depends(get_db),
                      current: accounts.CurrentUser = Depends(get_current_user)):
    return prefs.create(session, prefs.owner(current), data)


@router.patch("/{preference_id}", response_model=prefs.Preference)
def decide_preference(preference_id: str, data: Decision, session: Session = Depends(get_db),
                      current: accounts.CurrentUser = Depends(get_current_user)):
    return prefs.decide(session, prefs.owner(current), preference_id, data.decision)


@router.delete("/{preference_id}", status_code=204)
def delete_preference(preference_id: str, session: Session = Depends(get_db),
                      current: accounts.CurrentUser = Depends(get_current_user)):
    prefs.delete(session, prefs.owner(current), preference_id)
    return Response(status_code=204)


@router.get("/snippets", response_model=list[prefs.Snippet])
def list_snippets(session: Session = Depends(get_db),
                  current: accounts.CurrentUser = Depends(get_current_user)):
    return prefs.snippets(session, prefs.owner(current))


@router.post("/snippets", response_model=prefs.Snippet, status_code=201)
def create_snippet(data: prefs.SnippetInput, session: Session = Depends(get_db),
                   current: accounts.CurrentUser = Depends(get_current_user)):
    return prefs.save_snippet(session, prefs.owner(current), data)


@router.delete("/snippets/{snippet_id}", status_code=204)
def delete_snippet(snippet_id: str, session: Session = Depends(get_db),
                   current: accounts.CurrentUser = Depends(get_current_user)):
    prefs.delete_snippet(session, prefs.owner(current), snippet_id)
    return Response(status_code=204)
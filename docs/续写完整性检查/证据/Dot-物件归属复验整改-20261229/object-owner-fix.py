from pathlib import Path
import hashlib
d=Path(r"D:\故事编织机\.git\dot-takeover\completeness-20261229-independent-fix02")
p=d/"work/backend/app/llm/continuation_checks.py"
s=p.read_text(encoding="utf-8")
def sub(a,b):
 global s
 assert s.count(a)==1,a[:100]
 s=s.replace(a,b)
sub("if not remainder or (actor and actor in prefix):","if not remainder or (actor and remainder==actor):")
sub('    return match[1] if match and match[1] not in _ANONYMOUS else ""','''    if not match:return ""
    # The temporal confirmation is not part of the actor's name.
    name=re.split(r"当晚|次日|翌日|当天|随即|随后|终于|果然|说完|便|这才",match[1],1)[0]
    return name if len(name)>=2 and name not in _ANONYMOUS else ""''')
anchor='\ndef _common_action(text,source):'
assert s.count(anchor)==1
new=r'''
# Bind each physical-object state to a locally identified owner, not to every
# name in the sentence. None denotes an explicitly ambiguous identity; an
# empty string denotes genuinely absent ownership information. Both are
# distinct from a confirmed stable identity label.
_ACTOR_CONTEXT = re.compile(r"(?:^|[：:，,])(?:后来|此前|当时|那时|次日|翌日|当晚)?([\u3400-\u9fff·]{2,8}?)(?:从|把|将|亲手|亲自|拿回|取回|领回|借来|借用|随身|佩戴|取出|掏出|拿出|拿起|使用|握着|打开|戴上|摸到|触碰|提起|带着|举起|背起)")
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

def _object_actor(text,resolver,*,history=False):
    if history:
        raw=_actor_before_transfer(text)
        if raw:return _label(raw,resolver)
    found=_OBJECT.search(text) or _TEST["restore"].search(text) or _ACTUAL_RESOLUTION.search(text)
    if not found:return ""
    prefix=text[:found.start()]
    identities=resolver.labels_in_text(prefix)
    if len(identities)==1:return next(iter(identities))
    if resolver.has_mentions(prefix):return None
    raw=_ACTOR_CONTEXT.search(text)
    if raw and raw[1] not in _ANONYMOUS and raw[1] not in _STOPWORDS:
        return _label(raw[1],resolver)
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
    if explicit!="":return explicit
    if kind=="restore":
        recipient=_object_recipient(text,resolver,_RETURN_TO)
        if recipient!="":return recipient
        # Returning an object and taking it back have different roles.
        if _RETURN_TO.search(text):return ""
        if re.search(r"取回|拿回|领回",text):
            return _object_actor(text,resolver,history=True)
        return ""
    if kind=="repair":
        # A repairer is not automatically the owner. An explicit known
        # possessive above is required before assigning another person's item.
        return ""
    return _object_actor(text,resolver,history=True)

def object_statement_matches(text,group,resolver):
    """Do not let another holder's action silence this group's advisory."""
    if group.object not in text and not any(_object_match(text,f.text) for f in group.fragments):
        return False
    owner,_=object_scene_identity(text,group.object,resolver)
    return owner is not None and (not owner or not group.subject or owner==group.subject)

def object_resolution_matches(text,group,resolver):
    return bool(_ACTUAL_RESOLUTION.search(text) and not (_HYP.search(text) or _RECALL.search(text))
                and object_statement_matches(text,group,resolver))

def _local_object_queries(text,resolver):
    # Preserve one person's multi-clause action; split at a new, explicitly
    # identified acting character instead of treating all named people as its
    # subject. No owner is inferred from a conjunction alone.
    for sentence in _BOUND.split(text):
        chunk="";subject=""
        for clause in _CLAUSE_END.split(sentence):
            actor=_object_actor(clause,resolver)
            if chunk and subject and actor and actor!=subject and _OBJECT.search(clause):
                yield chunk
                chunk="";subject=""
            chunk=(chunk+"，"+clause) if chunk else clause
            if actor and not subject:subject=actor
        if chunk:yield chunk

'''
s=s.replace(anchor,"\n"+new+anchor)
# Prevent an inferred narrative suffix from masking a configured stable name.
sub("safe_aliases=resolver.plus_history(observed)","safe_aliases=resolver.plus_history(n for n in observed if not resolver.has_mentions(n))")
sub('object_queries=tuple(dict.fromkeys(q.strip() for q in _BOUND.split(text)','object_queries=tuple(dict.fromkeys(q.strip() for q in _local_object_queries(text,history.aliases)')
a=s.index('                owners={a for m in earlier if (a:=_actor_before_transfer(m.fragment.text))}')
b=s.index('    for query in object_queries:',a)
old=s[a:b]
print("old lines",len(old.splitlines()))
s=s[:a]+r'''                resolver=history.aliases
                owner,actor=object_scene_identity(query,obj,resolver)
                bindings={id(m):_history_object_owner(m.fragment.text,obj,pos,resolver) for m in earlier}
                known={v for v in bindings.values() if v}
                if owner is None or (not owner and (len(known)>1 or None in bindings.values())):
                    unbound.extend(m.fragment for _,m in lines)
                    continue
                # Always check a confirmed owner, even when only one historical
                # transfer was actually executed. An unexecuted directive for
                # another owner does not make the other object's state relevant.
                matched=[m for m in earlier if bindings[id(m)]==owner] if owner else []
                if owner:
                    allowed=[m for m in earlier if bindings[id(m)]==owner
                             or (bindings[id(m)]=="" and not (known-{owner}) and None not in bindings.values())]
                    unbound.extend(m.fragment for m in earlier if m not in allowed)
                    if not allowed:continue
                    earlier=allowed
                elif len(known)==1:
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
                resolved_now=bool(_ACTUAL_RESOLUTION.search(query))
                recipient=_object_recipient(old.fragment.text,resolver,_TRANSFER_TO) if pos=="handover" else ""
                # When the actor is using a specifically named other owner's
                # item already transferred to this actor, no reacquisition by
                # the original owner is inferred. Keep actual history as context.
                legitimate_recipient=bool(actor and actor==recipient and actor!=owner)
                add("object",owner or "",obj,[later[-1],old] if later else [old],
                    status="changed" if later else "historical",
                    warn=not later and not resolved_now and not legitimate_recipient)
''' + s[b:]
sub("return CheckSelection(tuple(groups[:6]),len(groups)>6,tuple(unbound))","selected={f for g in groups for f in g.fragments}\n    return CheckSelection(tuple(groups[:6]),len(groups)>6,tuple(dict.fromkeys(f for f in unbound if f not in selected)))")
# Remove unused variable, no semantic change.
s=s.replace("                matched=[m for m in earlier if bindings[id(m)]==owner] if owner else []\n","")
p.write_text(s,encoding="utf-8",newline="\n")
q=d/"work/backend/app/services/continuation_review.py"
t=q.read_text(encoding="utf-8")
assert t.count("def _notes(groups, draft, vis):")==1
t=t.replace("def _notes(groups, draft, vis):","def _notes(groups, draft, vis, identities=None):\n    from app.llm.continuation_checks import object_resolution_matches, object_statement_matches")
t=t.replace("if not _USE.search(sent) or _NONCURRENT.search(sent):","if not _USE.search(sent) or _NONCURRENT.search(sent) or not object_statement_matches(sent,group,identities):")
t=t.replace("if any(_NONCURRENT.search(s) and any(t in s for t in shared)\n                       for s in re.split", "if any(object_resolution_matches(s,group,identities)\n                       for s in re.split")
assert "notes=_notes(selection.groups,text,vis)" in t
t=t.replace("notes=_notes(selection.groups,text,vis)","notes=_notes(selection.groups,text,vis,history.aliases)")
q.write_text(t,encoding="utf-8",newline="\n")
for v in (p,q):
 compile(v.read_text(encoding="utf-8"),str(v),"exec")
 print(v.name,hashlib.sha256(v.read_bytes()).hexdigest().upper())


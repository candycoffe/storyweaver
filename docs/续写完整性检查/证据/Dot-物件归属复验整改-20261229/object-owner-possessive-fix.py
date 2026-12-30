from pathlib import Path
import hashlib
p=Path(r"D:\故事编织机\.git\dot-takeover\completeness-20261229-independent-fix02\work\backend\app\llm\continuation_checks.py")
s=p.read_text(encoding="utf-8")
def sub(a,b):
 global s
 assert s.count(a)==1,a[:100]
 s=s.replace(a,b)
sub("def _object_match(text,source):","def _object_match(text,source,identities=None):")
sub('        prefix=text[max(0,m.start()-32):m.start()]\n        ans=_matches(after,source)',r'''        prefix=text[max(0,m.start()-32):m.start()]
        # An explicit owner is not a material/color qualifier. Compare the
        # physical description separately, then enforce its identity below.
        if identities is not None:
            resolver=IdentityNames.coerce(identities)
            for spelling,start,end in resolver._matches(after):
                if start==0 and after[end:].startswith("的"):
                    after=after[end+1:]
                    break
        ans=_matches(after,source)''')
sub("if body not in matches:matches[body]=_object_match(query,body)","if body not in matches:matches[body]=_object_match(query,body,history.aliases)")
sub('''    explicit=_object_possessor(text,obj,resolver)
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
    return _object_actor(text,resolver,history=True)''','''    explicit=_object_possessor(text,obj,resolver)
    if explicit=="" and re.search(r"自己的[^，、：；。！？!?;\\n]{0,24}"+re.escape(obj),text):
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
    return _object_actor(text,resolver,history=True)''')
# Preserve the precise lexical/source schema for explicit owner cases; no change to stored facts.
p.write_text(s,encoding="utf-8",newline="\n")
compile(s,str(p),"exec")
print(hashlib.sha256(p.read_bytes()).hexdigest().upper())


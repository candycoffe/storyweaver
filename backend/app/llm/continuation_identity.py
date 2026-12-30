"""Request-local, non-overlapping resolution of already authorised names.

Names are not token substrings. A longer observed spelling consumes its own
range; shared spellings consume a range but never identify an owner. Stable
ids distinguish equal display names. This index grants no material access.
"""
from collections import defaultdict
import re


class IdentityNames:
    def __init__(self, records=()):
        self.records=tuple((key,name,tuple(dict.fromkeys(alts))) for key,name,alts in records if name)
        owners=defaultdict(set)
        display_owners=defaultdict(set)
        self.record_ids=frozenset(key for key,_,_ in self.records)
        for key,name,alts in self.records:
            display_owners[name].add(key)
            for spelling in (name,*alts):
                if len(spelling)>=2:owners[spelling].add(key)
        self.owner_sets={name:frozenset(ids) for name,ids in owners.items()}
        self.display_owners={name:frozenset(ids) for name,ids in display_owners.items()}
        self.owners={name: next(iter(ids)) if len(ids)==1 else None for name,ids in owners.items()}
        self.labels={}
        self.unique={}
        for key,name,alts in self.records:
            spellings=tuple(n for n in dict.fromkeys((name,*alts)) if self.owners.get(n)==key)
            if spellings:
                self.labels[key]=spellings[0]
                self.unique[key]=spellings
        # Longest first at the same position, and non-overlapping from left
        # to right. Ambiguous tokens are kept to shadow a shorter real name.
        words=sorted(self.owners,key=lambda n:(-len(n),n))
        self.pattern=re.compile("|".join(map(re.escape,words))) if words else None
        self._cache={}

    @classmethod
    def coerce(cls, aliases):
        if isinstance(aliases,cls):return aliases
        return cls((name,name,alts) for name,alts in (aliases or {}).items())

    def plus_history(self,names):
        # In books without a character card, explicit historical names may
        # match their own wording. Never add a second owner for a known or
        # ambiguous spelling, and never merge two stable IDs by their text.
        extra=tuple(n for n in sorted(set(names)) if n and len(n)>=2 and n not in self.owners)
        return IdentityNames((*self.records,*((("history",n),n,()) for n in extra))) if extra else self

    def _matches(self,text):
        if not self.pattern:
            return ()
        found=self._cache.get(text)
        if found is None:
            found=tuple((m.group(),m.start(),m.end()) for m in self.pattern.finditer(text))
            if len(text) <= 512 and len(self._cache)<256:self._cache[text]=found
        return found

    def ids_in_text(self,text):
        return {self.owners[n] for n,_,_ in self._matches(text) if self.owners[n] is not None}

    def labels_in_text(self,text):
        return {self.labels[key] for key in self.ids_in_text(text) if key in self.labels}

    def added_labels(self,text):
        actual={n for n,_,_ in self._matches(text)}
        return self.labels_in_text(text)-actual

    def terms_for(self,text):
        return {s for key in self.ids_in_text(text) for s in self.unique.get(key,())}

    def has_mentions(self,text):
        return bool(self._matches(text))

    def explicit_same_display(self,key,name,text):
        """An ambiguous actual display name, not an ambiguous alias."""
        owners=self.display_owners.get(name,frozenset())
        return len(owners)>1 and key in owners and any(n==name for n,_,_ in self._matches(text))

    def is_unresolved_candidate(self,name,text):
        if self.match(name,text):return False
        owners=self.owner_sets.get(name,frozenset())
        return bool(owners and any(owners.intersection(self.owner_sets[n])
                                  for n,_,_ in self._matches(text) if self.owners[n] is None))

    def is_extended_name(self, actor):
        if actor in self.owners:
            return False
        return any(start==0 and 0<len(actor)-end<=2 and
                   not re.match(r"踏上|即将|打算|终于|各自|又|还|也|才|正|已|便|再|将|曾|刚|亲手|终于|随即|当晚|当时|准备|决定|竟|只|就|却|仍|慢|轻|要|想|会|可|能|不|没有|从|的",actor[end:])
                   for _,start,end in self._matches(actor))

    def match(self,name,text):
        if name in self.owners:
            key=self.owners[name]
            if key is None:return ""
            for spelling,start,end in self._matches(text):
                if self.owners[spelling]!=key:continue
                extension=re.match(r"([\u3400-\u9fff]{1,2}?)(?=(?:准备|决定|打算|终于|即将)?(?:返乡|回乡|回老家|回故乡|踏上归途|踏上返乡))",text[end:])
                if not extension or not self.is_extended_name(spelling+extension[1]):
                    return self.labels.get(key,"")
            return ""
        # A text-only name not represented by a card is still admissible if
        # it is a complete literal outside any already identified spelling.
        spans=self._matches(text)
        start=text.find(name) if len(name)>=2 else -1
        while start>=0:
            if not any(start<b and a<start+len(name) for _,a,b in spans):return name
            start=text.find(name,start+1)
        return ""

    def items(self):
        # Retained solely for the established, non-enhanced fallback path.
        return {name:alts for _,name,alts in self.records}.items()

    def values(self):
        return {name:alts for _,name,alts in self.records}.values()

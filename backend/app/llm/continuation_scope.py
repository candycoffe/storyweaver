"""Shared dialogue ranges for disclosure, historical evidence and semantic review."""
from bisect import bisect_right
import re

_QUOTE_CLOSE = {"“":"”", "‘":"’", "「":"」", "『":"』", "《":"》", "〈":"〉", '"':'"', "'":"'"}
_QUOTE_MARK = re.compile("[" + re.escape("".join(set(_QUOTE_CLOSE)|set(_QUOTE_CLOSE.values()))) + "]")

def _speech_ranges(source):
    """Outer quotation spans, including speech spanning multiple sentences.

    A clipped passage may start inside a quotation; a matching closing mark
    without its opener makes that prefix unverified, not a completed action.
    """
    stack=[];spans=[];start=0
    for m in _QUOTE_MARK.finditer(source):
        c=m.group()
        if c=="'" and 0<m.start()<len(source)-1 and all(
                x.isascii() and x.isalnum() for x in (source[m.start()-1],source[m.end()])):
            continue
        if stack and c==stack[-1]:
            stack.pop()
            if not stack:spans.append((start,m.end()))
        elif c in _QUOTE_CLOSE:
            if not stack:start=m.start()
            stack.append(_QUOTE_CLOSE[c])
        elif not stack:
            spans.append((spans[-1][1] if spans else 0,m.end()))
    if stack:spans.append((start,len(source)))
    return tuple(spans)


def _inside_speech(spans, position):
    i=bisect_right(spans,(position,float("inf")))-1
    return i>=0 and spans[i][0]<=position<spans[i][1]

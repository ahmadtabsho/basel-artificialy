import pathlib

root = pathlib.Path(__file__).resolve().parent.parent / "elsinore"
f = root / "extract.py"
s = f.read_text(encoding="utf-8")
old = '''    toks = name.split()
    for k in (3, 2, 1):
        if len(toks) <= k:
            continue
        tail = " ".join(toks[-k:])
        key = _legal_key(tail)
        for c in _CANON_LEGAL:
            if key == _legal_key(c) and tail != c:
                return " ".join(toks[:-k] + [c])
            if key == _legal_key(c):
                return name
    return name'''
new = '''    from rapidfuzz.distance import Levenshtein
    toks = name.split()
    for k in (1, 2, 3):  # a suffix that is already a valid legal form is never touched
        if len(toks) > k and " ".join(toks[-k:]) in _CANON_LEGAL:
            return name
    for k in (3, 2, 1):
        if len(toks) <= k:
            continue
        tail = " ".join(toks[-k:])
        same = [c for c in _CANON_LEGAL if _legal_key(c) == _legal_key(tail)]
        if same:
            best = min(same, key=lambda c: Levenshtein.distance(c, tail))
            return " ".join(toks[:-k] + [best])
    return name'''
assert old in s
f.write_text(s.replace(old, new), encoding="utf-8")
print("patched")

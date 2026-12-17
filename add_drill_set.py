#!/usr/bin/env python3
"""Register a Law Drills set (built with lawdrills_create_set.js) in the
revision schedule's DRILL_SETS, so the daily Law Drills slot starts using it.

  python3 add_drill_set.py set.json

set.json: {"subj": "BUS", "paper": "FLK1", "chapters": ["BUS7.16", ...],
           "title": "BLP: tax, security, bankruptcy", "focus": "...",
           "ids": ["<original set id>", "<draw 2 id>", "<draw 3 id>"]}
The set number n is the next free one. Refuses ids already registered.
"""
import json, re, sys
from pathlib import Path
COLP = Path(__file__).resolve().parent / "SQE1_COLP_Revision.html"
ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

def q(t): return "'" + str(t).replace("\\", "\\\\").replace("'", "\\'") + "'"

def add(spec):
    s = COLP.read_text(encoding="utf-8")
    a = s.index("const DRILL_SETS = ["); b = s.index("\n];", a)
    blk = s[a:b]
    ids = spec["ids"]
    if not ids or not all(ID.match(i) for i in ids): sys.exit("bad set ids")
    if any(i in blk for i in ids): sys.exit("a set id is already registered")
    if not re.fullmatch(r"FLK[12]", spec["paper"]): sys.exit("paper must be FLK1 or FLK2")
    if not all(re.fullmatch(r"[A-Z]+\d+\.\d+", c) for c in spec["chapters"]): sys.exit("bad chapter code")
    n = max(int(x) for x in re.findall(r"\{ n:(\d+),", blk)) + 1
    entry = ("\n  { n:%d, chapters:[%s], subj:[%s], paper:'%s', id:'%s',\n    draws:[%s],\n    title:%s,\n    focus:%s },"
             % (n, ", ".join(q(c) for c in spec["chapters"]), q(spec["subj"]), spec["paper"], ids[0],
                ", ".join(q(i) for i in ids[1:]), q(spec["title"]), q(spec.get("focus", "weak spots"))))
    s = s[:b] + entry + s[b:]
    COLP.write_text(s, encoding="utf-8")
    return n

if __name__ == "__main__":
    spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    print("registered as set", add(spec))

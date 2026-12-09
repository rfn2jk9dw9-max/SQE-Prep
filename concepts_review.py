#!/usr/bin/env python3
"""Keep flashcard_concepts.json up to date (one flashcard per concept).

  python3 concepts_review.py list            -> new mistake cards not yet in any concept
                                                 and not yet reviewed, numbered, per deck,
                                                 plus that deck's concept ids and fronts
  python3 concepts_review.py apply patch.json -> apply decisions

patch.json: {"add":      [{"card": 3, "concept": "TRUS-unanimity"}],
             "new":      [{"id": "LAND-x", "deck": "LAND", "cards": [4, 7],
                           "front": "...", "rule": "...", "why": "...",
                           "rule_lines": ["...", "..."], "trap": "...",
                           "example": "...", "nuance": "..."}],
             # one-question card: "kind": "single", "answer": "...", "rule_lines", "trap"
             "reviewed": [5, 6]}          # stand-alone cards, stop listing them
Card numbers refer to the last `list` run (saved in .concepts_review_last.json).
"""
import json, re, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import extract_mistakes as em

CF = HERE / "flashcard_concepts.json"
LAST = HERE / ".concepts_review_last.json"
S, E = em.AUTO_MISTAKES_START, em.AUTO_MISTAKES_END


def auto_cards():
    s = (HERE / "SQE1_HighYield_Standalone.html").read_text(encoding="utf-8")
    starts = [(m.start(), m.group(1)) for m in re.finditer(
        r"""\{\s*"?key"?\s*:\s*['"]([A-Z0-9]{2,5})['"]\s*,\s*"?label""", s)]
    out, i = [], 0
    while True:
        a = s.find(S, i)
        if a < 0:
            break
        b = s.find(E, a)
        deck = [d for p, d in starts if p < a][-1]
        for c in json.loads("[" + s[a + len(S):b].strip().rstrip(",") + "]"):
            if c.get("cid"):          # already a rule card
                continue
            m = re.match(r"⚠ Your mistake(?: ×\d+)? — [^:]+: (.*)", c["q"], re.S)
            if m:
                out.append((deck, m.group(1), c["a"]))
        i = b
    return out


def main():
    data = json.loads(CF.read_text(encoding="utf-8"))
    fronts = {c["front"] for c in data["concepts"]}
    reviewed = [em._bigrams(r[:400]) for r in data.get("reviewed", [])]
    if sys.argv[1:2] == ["list"]:
        todo = []
        for deck, stem, a in auto_cards():
            if stem in fronts or em._concept_for(deck, stem):
                continue
            B = em._bigrams(stem[:400])
            if any(B and R and 2 * len(B & R) / (len(B) + len(R)) >= 0.75 for R in reviewed):
                continue
            todo.append({"deck": deck, "stem": stem[:400], "a": re.sub(r"<[^>]+>", " | ", a)[:500]})
        LAST.write_text(json.dumps(todo, ensure_ascii=False), encoding="utf-8")
        for deck in sorted({t["deck"] for t in todo}):
            print(f"##### {deck}")
            for c in data["concepts"]:
                if c["deck"] == deck:
                    print(f"  concept {c['id']}: {c['front']}")
            for n, t in enumerate(todo):
                if t["deck"] == deck:
                    print(f"[{n}] {t['stem'][-220:]}\n     {t['a'][:380]}")
        print(f"\n{len(todo)} card(s) to review")
    elif sys.argv[1:2] == ["apply"]:
        todo = json.loads(LAST.read_text(encoding="utf-8"))
        patch = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
        byid = {c["id"]: c for c in data["concepts"]}
        for x in patch.get("add", []):
            t = todo[x["card"]]
            assert byid[x["concept"]]["deck"] == t["deck"], x
            byid[x["concept"]]["members"].append(t["stem"])
        for x in patch.get("new", []):
            assert x["id"] not in byid, x["id"]
            mem = [todo[n]["stem"] for n in x["cards"]]
            assert all(todo[n]["deck"] == x["deck"] for n in x["cards"]), x
            c = {"id": x["id"], "deck": x["deck"], "front": x["front"],
                 "rule": x["rule"], "why": x.get("why", ""), "members": mem}
            # Rule-card fields (Dec 2026): rule_lines, trap, nuance, example;
            # for a one-question card also kind="single", answer, question.
            for k in ("rule_lines", "trap", "nuance", "example", "kind", "answer", "question"):
                if x.get(k):
                    c[k] = x[k]
            data["concepts"].append(c)
        for n in patch.get("reviewed", []):
            data.setdefault("reviewed", []).append(todo[n]["stem"])
        CF.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        print("applied:", len(patch.get("add", [])), "added,", len(patch.get("new", [])),
              "new concepts,", len(patch.get("reviewed", [])), "marked stand-alone")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()

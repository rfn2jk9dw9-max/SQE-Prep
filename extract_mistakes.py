#!/usr/bin/env python3
"""
SQE1 Personal Mistakes Extractor
──────────────────────────────────
Pulls wrong answers from:
  1. Local progress.json (mock exam sessions run via local server)
  2. Hostinger API (mock exam sessions run via GitHub Pages)
  3. Canvas PDFs in the Tests folder (SLK Taster tests)
  4. H5P PDFs in the Tests folder (BUS, CONT, LAND, etc. — user's wrong
     selections marked with WRONG_CHAR U+E894)
  5. Mock exam results PDFs (Formation Solicitor/Mock exams)
  6. Law Drills (Practice Works) sets — lawdrills_mistakes.json, written by the
     "SQE1 daily update check" scheduled task with lawdrills_scrape.js

Maps each wrong answer to a revision guide chapter and returns
a dict of {chapter_id: [note_strings]} for injection into the HTML.
"""

from __future__ import annotations   # allows `str | None` hints on Python 3.9

import json, re, sys, urllib.request
from pathlib import Path
from collections import defaultdict

SCRIPT_DIR   = Path('/Users/ghitab/Documents/Claude/Projects/Mission solicitor')
PROGRESS_API = 'https://bidouillecode.dev/solicitor/progress.php'

# ── Subject key normalisation ─────────────────────────────────────────────────

SUBJECT_NAME_TO_KEY = {
    "dispute resolution":               "DISP",
    "contract law":                     "CONT",
    "tort":                             "TORT",
    "business law and practice":        "BUS",
    "legal services":                   "SERV",
    "legal system":                     "LSYS",
    "property law and practice":        "PROP",
    "wills and administration":         "WILL",
    "wills and administration of estates": "WILL",
    "land law":                         "LAND",
    "criminal law and practice":        "CRMP",
    "trusts law":                       "TRUS",
    "solicitors accounts":              "SLAC",
    "criminal liability":               "CRML",
    "ethics and professional conduct":  "COND",
    "ethics":                           "COND",
    "professional conduct":             "COND",
}

def subject_to_key(subject_name: str) -> str:
    return SUBJECT_NAME_TO_KEY.get(subject_name.lower().strip(), "")


# ── Source → chapter ID mapping ───────────────────────────────────────────────

# Subject code → SLK module number. Used to validate a chapter id parsed out of
# a filename: "WILL13.3" is only 13.3 because WILL really is module 13. "CRM" is
# ambiguous between CRML (5) and CRMP (9), so it is resolved by the number.
CODE_TO_MODULE = {
    "CONT": 1, "TORT": 2, "COND": 3, "LAND": 4, "CRML": 5, "TRUS": 6,
    "BUS": 7, "DISP": 8, "CRMP": 9, "SERV": 10, "SYS": 11, "PROP": 12,
    "WILL": 13, "WILLS": 13,
}

# A subject code (optional) glued or spaced against a chapter number, ANYWHERE in
# the string — not just at the start.
_CODE_CHAPTER_RE = re.compile(r'\b([A-Z]{2,6})\s*(\d{1,2})\.(\d{1,2})(?!\d)', re.I)
# A bare chapter number opening the filename: "10.2 v2", "9.4 v2 0508".
_BARE_CHAPTER_RE = re.compile(r'^\W*(\d{1,2})\.(\d{1,2})(?!\d)')


def source_to_chapter_id(source: str) -> str | None:
    """
    Extract chapter ID from source strings like:
      'DISP8.4: Commencing court proceedings: Ghita Bennis'
      'CONT1.3: Vitiating factors: Ghita Bennis'
      'CRML 5.5'                       ← space between code and number
      'Attempt by Ghita Bennis for UK SLK WILL13.3 Multiple-choice test'
      '10.2 v2'                        ← bare chapter number, no subject code
      'SLK DISP8 manual 2025_12_15'    ← Canvas PDF source (subject-level only)
    Returns '8.4', '1.3', etc., or None if not parseable.

    The old version anchored on `re.match(r'[A-Z]{2,6}(\\d+\\.\\d+)')`, which
    required the code to be flush against the number AND at the very start of
    the string. That silently dropped 87 of 250 recorded wrong answers (35%) —
    including every mistake from CRML 5.5, CONT 1.5 and CRM 5.3, the three
    lowest-scoring chapter tests — because those PDFs were saved under ad-hoc
    filenames. An unparseable filename produced no error, just a missing
    "⚠ Your Personal Mistakes" block.
    """
    source = (source or "").strip()

    # Pattern 1: optional SUBJECT code + chapter digits, anywhere in the string.
    # Accept only when the module number is real (1-13) and, where the code is
    # known, agrees with it.
    for m in _CODE_CHAPTER_RE.finditer(source):
        code, mod, sub = m.group(1).upper(), int(m.group(2)), m.group(3)
        if not 1 <= mod <= 13:
            continue
        expected = CODE_TO_MODULE.get(code)
        if expected is not None and expected != mod:
            continue
        return f"{mod}.{int(sub)}"

    # Pattern 2: bare chapter number opening the filename.
    m = _BARE_CHAPTER_RE.match(source)
    if m and 1 <= int(m.group(1)) <= 13:
        return f"{int(m.group(1))}.{int(m.group(2))}"

    # Pattern 3: SLK DISP8 → subject level only, no specific chapter
    return None


# Leading number of an SLK manual reference → subject. Canvas mixed-subject
# papers ("SLK Progress Test 1A", "Progress Taster 0908 FLK2") carry no subject
# in the filename, but every feedback block ends "See 5.2.4.3." and that first
# digit IS the manual number — CONT1, TORT2, COND3, LAND4, CRML5, TRUS6, BUS7,
# DISP8, CRMP9, SERV10, SYS11, PROP12, WILL13.
MODULE_NUM_TO_SUBJECT = {
    1:  "Contract Law",
    2:  "Tort",
    3:  "Ethics and Professional Conduct",
    4:  "Land Law",
    5:  "Criminal Liability",
    6:  "Trusts Law",
    7:  "Business Law and Practice",
    8:  "Dispute Resolution",
    9:  "Criminal Law and Practice",
    10: "Legal Services",
    11: "Legal System",
    12: "Property Law and Practice",
    13: "Wills and Administration",
}

_SEE_REF_RE = re.compile(r'\bSee\s+(\d{1,2}(?:\.\d+)+)')


def chapter_from_feedback(feedback: str) -> str | None:
    """
    Pull the SLK manual reference out of a Canvas feedback block and reduce it
    to a top-level chapter id ('5.2.4.3' → '5.2') matching the HighYield keys.
    """
    m = _SEE_REF_RE.search(feedback or '')
    if not m:
        return None
    parts = m.group(1).split('.')
    if len(parts) < 2 or not parts[0].isdigit():
        return None
    if int(parts[0]) not in MODULE_NUM_TO_SUBJECT:
        return None
    return f"{parts[0]}.{parts[1]}"


# ── Progress.json reader ──────────────────────────────────────────────────────

def load_local_wrong_answers(progress_file: Path) -> list[dict]:
    if not progress_file.exists():
        return []
    try:
        sessions = json.loads(progress_file.read_text())
    except Exception:
        return []
    wrong = []
    for session in sessions:
        dt = session.get('datetime', '')
        for q in session.get('questions', []):
            if not q.get('isCorrect'):
                wrong.append({
                    'questionText': q.get('questionText', ''),
                    'subject':      q.get('subject', ''),
                    'source':       q.get('source', ''),
                    'userAnswer':   q.get('userAnswer', ''),
                    'correctAnswer':q.get('correctAnswer', ''),
                    'datetime':     dt,
                    'origin':       'mock_exam',
                })
    return wrong


# ── Hostinger API reader ──────────────────────────────────────────────────────

def load_api_wrong_answers(api_url: str) -> list[dict]:
    try:
        req = urllib.request.Request(api_url, headers={'User-Agent': 'SQE1-Updater/1.0'})
        resp = urllib.request.urlopen(req, timeout=10)
        sessions = json.loads(resp.read())
    except Exception as e:
        print(f"  ⚠ Could not reach progress API: {e}")
        return []
    wrong = []
    for session in sessions:
        dt = session.get('datetime', '')
        for q in session.get('questions', []):
            if not q.get('isCorrect'):
                wrong.append({
                    'questionText': q.get('questionText', ''),
                    'subject':      q.get('subject', ''),
                    'source':       q.get('source', ''),
                    'userAnswer':   q.get('userAnswer', ''),
                    'correctAnswer':q.get('correctAnswer', ''),
                    'datetime':     dt,
                    'origin':       'mock_exam_online',
                })
    return wrong


# ── Canvas PDF wrong-answer reader ───────────────────────────────────────────

def load_canvas_wrong_answers(tests_dir: Path) -> list[dict]:
    """
    Re-parse Canvas PDFs (SLK Taster) and return questions where score = 0/1.
    Requires parse_questions.py to be importable from the same directory.
    """
    sys.path.insert(0, str(SCRIPT_DIR))
    try:
        import pdfplumber, re as _re
        from parse_questions import SUBJECT_MAP, subject_from_filename, _FOOTER_RE, clean_text, scrub_option, _cell_has_colored_bg, _visible_cells, _is_canvas_name
    except ImportError as e:
        print(f"  ⚠ Could not import parser: {e}")
        return []

    wrong = []
    for pdf_path in sorted(tests_dir.glob("*.pdf")):
        if not _is_canvas_name(pdf_path.stem):
            continue
        subject, paper = subject_from_filename(pdf_path.name)
        source = pdf_path.stem

        try:
            with pdfplumber.open(str(pdf_path)) as pdf:
                all_text = "\n".join(
                    (page.extract_text(layout=True) or "")
                    for page in pdf.pages
                )
        except Exception as e:
            print(f"  ⚠ Could not open {pdf_path.name}: {e}")
            continue

        # Newer COLP exports write "Multiple choice" in lower case.
        Q_PAT = _re.compile(
            r'^\s{3,6}(\d+)\s+([\d.]+)\s*/\s*1\s+point\s+Multiple\s+[Cc]hoice',
            _re.M
        )
        matches = list(Q_PAT.finditer(all_text))

        for i, m in enumerate(matches):
            score = float(m.group(2))
            if score >= 1.0:
                continue  # correct — skip

            start = m.start()
            end   = matches[i + 1].start() if i + 1 < len(matches) else len(all_text)
            block = all_text[start:end]

            # Trim at Feedback — but keep the feedback text: on mixed-subject
            # papers its "See 5.2.4.3" reference is the ONLY subject signal.
            feedback = ""
            fb = _re.search(r'\n\s{7,}Feedback\s*\n', block)
            if fb:
                feedback = clean_text(block[fb.end():])
                block = block[:fb.start()]
            chapter = chapter_from_feedback(feedback)
            q_subject = subject
            if chapter and subject in ("Mixed Practice", "Unknown", ""):
                q_subject = MODULE_NUM_TO_SUBJECT[int(chapter.split('.')[0])]

            # Extract question text (body lines at indent ~6)
            lines = block.splitlines()
            body_parts = []
            options_started = False
            correct_text = ""
            selected_text = ""

            for line in lines:
                s = line.strip()
                if not s:
                    continue
                if _re.match(r'https?://', s) or _re.match(r'Page \d+ of', s, _re.I):
                    continue
                ind = len(line) - len(line.lstrip())
                if _re.match(r'\d+\s+[\d.]+\s*/\s*1\s+point', s):
                    continue
                if _re.match(r'Correct\s+An', s, _re.I):
                    # Grab everything after "Correct An-swer:"
                    after = _re.sub(r'^Correct\s+An-?\s*(swer\s*:)?\s*', '', s, flags=_re.I)
                    correct_text += " " + after
                    continue
                if _re.match(r'swer\s*:', s, _re.I):
                    after = _re.sub(r'^swer\s*:\s*', '', s, flags=_re.I)
                    correct_text += " " + after
                    continue
                if ind >= 14 and not options_started:
                    selected_text += " " + s
                    continue
                if ind >= 9:
                    options_started = True
                    if ind >= 14:
                        selected_text += " " + s
                    continue
                if not options_started:
                    body_parts.append(s)

            question_text = clean_text(" ".join(body_parts))
            correct_text  = clean_text(correct_text)
            selected_text = clean_text(selected_text)

            if not question_text:
                continue

            wrong.append({
                'questionText':  question_text,
                'subject':       q_subject,
                'source':        source,
                'chapter':       chapter,          # from "See x.y" in feedback
                'feedback':      feedback,
                'userAnswer':    selected_text or '(not recorded)',
                'correctAnswer': correct_text or '(see PDF)',
                'datetime':      pdf_path.stem,
                'origin':        'canvas_pdf',
            })

    return wrong


# ── Chapter mapping ───────────────────────────────────────────────────────────

def map_wrong_answers_to_chapters(wrong_answers: list[dict]) -> dict[str, list[str]]:
    """
    Returns {chapter_id: [note_string, ...]}
    chapter_id is like '8.4', '1.3' etc. (matches D object keys in the HTML)
    """
    by_chapter = defaultdict(list)

    # Deduplicate: same question text appearing multiple times
    seen = set()

    for q in wrong_answers:
        # A chapter carried on the entry (Canvas feedback "See 5.2.4.3") beats
        # the filename, which on mixed-subject papers names no chapter at all.
        chapter_id = q.get('chapter') or source_to_chapter_id(q['source'])
        if not chapter_id:
            continue  # can't map to specific chapter

        key = (chapter_id, q['questionText'][:80])
        if key in seen:
            continue
        seen.add(key)

        # Full text, never truncated — an SQE1 stem carries the actual question
        # in its final sentence, so a character cap removes the point of the note.
        q_full   = _clean_stem(q['questionText'])
        user_ans = _clean_answer(q['userAnswer'])
        corr_ans = _clean_answer(q['correctAnswer'])

        note = f"Q: {q_full} — You answered: {user_ans} Correct: {corr_ans}"
        by_chapter[chapter_id].append(note)

    return dict(by_chapter)


# ── HTML injection ────────────────────────────────────────────────────────────

TRAP_HEAD = "⚠ Your Personal Mistakes"

def inject_personal_notes(html: str, by_chapter: dict[str, list[str]]) -> str:
    """
    For each chapter_id in by_chapter, find the chapter in the HTML and either:
    - Replace an existing "Your Personal Mistakes" note, or
    - Append a new one before the closing ] of the notes array
    """
    for chapter_id, notes in by_chapter.items():
        if not notes:
            continue

        # Build the note JSON fragment
        body_items = json.dumps(notes, ensure_ascii=False)
        new_note = f'{{"head":"{TRAP_HEAD}","body":{body_items}}}'

        # Find the chapter by ID
        chapter_marker = f'"id":"{chapter_id}"'
        idx = html.find(chapter_marker)
        if idx == -1:
            continue

        # Find the next chapter boundary to limit our search scope
        next_chapter = html.find('"id":"', idx + len(chapter_marker))
        scope = html[idx: next_chapter if next_chapter != -1 else idx + 50000]

        # Remove existing personal mistakes note if present
        existing_pat = re.compile(
            r',\s*\{"head":"' + re.escape(TRAP_HEAD) + r'".*?\}(?=\s*[,\]])',
            re.DOTALL
        )
        scope_clean = existing_pat.sub('', scope)

        # Find the closing ] of the notes array in the (cleaned) scope
        notes_start = scope_clean.find('"notes":[')
        if notes_start == -1:
            continue
        # Find the matching ] for this notes array
        depth = 0
        notes_end = -1
        for i, ch in enumerate(scope_clean[notes_start:]):
            if ch == '[':
                depth += 1
            elif ch == ']':
                depth -= 1
                if depth == 0:
                    notes_end = notes_start + i
                    break
        if notes_end == -1:
            continue

        # Insert the new note before the closing ]
        updated_scope = (
            scope_clean[:notes_end]
            + ',' + new_note
            + scope_clean[notes_end:]
        )

        html = html[:idx] + updated_scope + html[idx + len(scope):]
        print(f"  ✓ Injected {len(notes)} mistake(s) into chapter {chapter_id}")

    return html


# ── Flashcard injection (mistakes → FLASH_DATA, NOT chapter notes) ───────────
#
# The revision guide has a separate flip-card flashcard feature (FLASH_DATA,
# grouped by subject) distinct from the chapter-notes prose (D-style chapter
# objects with "notes":[...], targeted by inject_personal_notes above).
# Personal mistakes belong here, in flashcards — not woven into the notes.

# Map from SUBJECT_NAME_TO_KEY's abbreviation to the actual key used in
# FLASH_DATA (most match directly; a couple differ historically).
FLASHCARD_KEY_OVERRIDES = {"BUS": "BUS7", "LSYS": "SYS"}

FLASHCARD_LABELS = {
    "DISP": "Dispute Resolution", "CONT": "Contract", "TORT": "Tort",
    "BUS7": "Business Law & Tax", "SERV": "Legal Services", "SYS": "Legal System",
    "PROP": "Property Law and Practice", "WILL": "Wills and Administration",
    "LAND": "Land Law", "CRMP": "Criminal Practice", "TRUS": "Trusts",
    "SLAC": "Solicitors Accounts", "CRML": "Criminal Law", "COND": "Conduct & Ethics",
}
FLASHCARD_COLORS = {"PROP": "#0f766e", "WILL": "#7c3aed", "SLAC": "#334155"}
DEFAULT_FLASHCARD_COLOR = "#475569"

_ORIGIN_LABEL = {
    "mock_exam": "Mock Exam", "mock_exam_online": "Mock Exam",
    "mock_exam_pdf": "Mock Exam", "canvas_pdf": "Session", "h5p": "Session",
    "law_drills": "Law Drills",
}

AUTO_MISTAKES_START = "/*AUTO_MISTAKES_START*/"
AUTO_MISTAKES_END = "/*AUTO_MISTAKES_END*/"


def wrong_answer_to_flashcard_key(q: dict) -> str | None:
    subj_key = subject_to_key(q.get("subject", ""))
    if not subj_key:
        return None
    return FLASHCARD_KEY_OVERRIDES.get(subj_key, subj_key)


# ── Card text hygiene ─────────────────────────────────────────────────────────
#
# Three defects used to make the auto-generated cards unreadable:
#   1. Stems were cut at 220 chars. An SQE1 stem puts the ACTUAL question
#      ("Which of the following best describes…") at the END, so truncation
#      reliably removed the only part that matters. Nothing is truncated now.
#   2. H5P print-to-PDF captures carry a page header — "Quizzes - Results
#      09/08/2026, 12:17" — glued to the front of the first stem on the page.
#   3. Option-wrap corruption leaves some parsed options as a bare dash or a
#      couple of stray characters; rendering those as the "correct answer"
#      teaches nothing, so they are labelled honestly instead.

# The header is NOT only a prefix. print-to-PDF repeats it at every page break,
# so it lands mid-sentence ("The victim tries the | Quizzes - Results 09/08/2026,
# 12:17 | coat on…"). Strip it anywhere, and only when the "Quizzes - Results"
# marker is present — a bare dd/mm/yyyy could be a real date in a stem.
_PDF_HEADER_RE = re.compile(
    r"\s*Quizzes\s*[-–—]\s*Results\s*"
    r"(?:\d{2}/\d{2}/\d{4},?\s*\d{2}:\d{2})?\s*",
    re.IGNORECASE,
)

_DEGENERATE_ANSWER = "(not captured — check the source PDF)"


# H5P/Canvas captures append "Question Score: 1 / 1" to the stem.
_QSCORE_RE = re.compile(r"\s*Question Score:\s*\d+\s*/\s*\d+\s*", re.IGNORECASE)


def _clean_stem(text: str) -> str:
    """Strip print-to-PDF page furniture and collapse runs of whitespace."""
    text = _PDF_HEADER_RE.sub(" ", text or "")
    text = _QSCORE_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def _clean_answer(text: str) -> str:
    """
    Normalise an option string for display. Returns a clear placeholder when
    the parse produced nothing usable rather than a bare '?', '‐' or '(see PDF)'
    that reads as if it were the real answer.
    """
    text = re.sub(r"\s+", " ", (text or "")).strip()
    if text in ("(see PDF)", "(not recorded)", "?"):
        return _DEGENERATE_ANSWER
    # Bare dashes / stray fragments left behind by the option-wrap bug.
    # Judge by alphanumerics, not length: "£0" and "No" are real answers.
    if not re.search(r"[A-Za-z0-9]", text):
        return _DEGENERATE_ANSWER
    return text.rstrip(" .") + "."


# ── Correct answer + "why" resolution ────────────────────────────────────────
#
# Rule (Ghita, 26 Oct 2026): every mistake card must show the CORRECT ANSWER
# and WHY. Each source used to rebuild the correct answer itself, from a rough
# scrape of its own PDF — the Canvas text scrape left a stray "‐" in front of
# the answer or dropped it altogether, and the H5P path read the raw parse
# cache, skipping the option-wrap repair and answer_overrides. Result: 67 of
# 426 cards said "(not captured — check the source PDF)" and none had a why.
#
# Now every wrong answer is matched back to a clean question — the whole parse
# cache (every sitting, scrubbed, repaired, overrides applied) plus the mock
# exam's QUESTION_BANK / SRA_BANK / REVISE_BANK — and the card takes the
# correct option text and the explanation from there:
#   1. the source's own explanation (Canvas feedback, Revise SQE answers);
#   2. otherwise mistake_explanations.json (hand-written, keyed by stem).
# Cards still lacking a why are listed at the end of the run.

_EXPLANATIONS_FILE = "mistake_explanations.json"
_HERE = Path(__file__).resolve().parent


def _bg(text: str) -> set:
    w = _norm_answer(text).split()
    return set(zip(w, w[1:])) if len(w) > 1 else set(w)


def _dice_sets(A: set, B: set) -> float:
    return 2 * len(A & B) / (len(A) + len(B)) if A and B else 0.0


def _option_score(ans: str, opt: str) -> float:
    """How well a recorded answer string identifies one option (0–1)."""
    a, o = _norm_answer(ans), _norm_answer(opt)
    if not a or not o:
        return 0.0
    if a == o:
        return 1.0
    d = _dice_sets(_bg(ans), _bg(opt))
    if len(a) > 15 and (a in o or o in a):
        ratio = min(len(a), len(o)) / max(len(a), len(o))
        d = max(d, 0.9 if ratio > 0.6 else 0.7)
    return d


def _clean_explanation(text: str) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    text = _PDF_HEADER_RE.sub(" ", text).strip()
    # Canvas feedback opens with the verdict on HER pick — noise on a card.
    text = re.sub(r"^(?:Incorrect|Correct|Wrong)\s*[.!:,-]\s*", "", text, flags=re.I)
    text = re.sub(r"^Based on your answer\s*", "", text, flags=re.I)
    return text.strip()


def _trim_merged(opt: str, siblings: list) -> str:
    """Option-wrap corruption can leave the tail of another option glued onto
    this one ('…only an estimate. Yes, as the hotel owner had been…'). Cut at
    the point where a sibling option's opening words reappear."""
    # Only cut where the tail really IS a sibling's opening — at least 8 words
    # in common. Options often repeat a shared phrase legitimately ("If the
    # transaction was with an unconnected person … If the transaction was with
    # a connected person …"), and a 5-word probe chopped those in half.
    best = len(opt)
    for s in siblings:
        if not s or s == opt:
            continue
        sw = s.split()
        if len(sw) < 8:
            continue
        head = " ".join(sw[:4])
        k = opt.find(head, 20)
        while k != -1:
            if opt[k:].split()[:8] == sw[:8]:
                best = min(best, k)
                break
            k = opt.find(head, k + 1)
    return opt[:best].rstrip(" ,;") if best < len(opt) else opt


class AnswerLookup:
    def __init__(self, questions: list):
        self.qs = [q for q in questions if q.get("question_text") and q.get("options")]
        self.big = [_bg(q["question_text"]) for q in self.qs]
        self.inv = defaultdict(set)
        for i, B in enumerate(self.big):
            for g in B:
                self.inv[g].add(i)
        # explanations from ANY copy of the question (re-sits, other banks)
        self.expl = defaultdict(list)
        for q in self.qs:
            e = _clean_explanation(q.get("explanation", ""))
            if e:
                self.expl[_norm_answer(q["question_text"])[:150]].append((q, e))

    def match(self, w: dict):
        B = _bg(_clean_stem(w.get("questionText", "")))
        if not B:
            return None
        cnt = defaultdict(int)
        for g in B:
            for i in self.inv.get(g, ()):
                cnt[i] += 1
        best = None
        for i, c in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[:60]:
            s = 2 * c / (len(B) + len(self.big[i]))
            if s < 0.6:
                continue
            q = self.qs[i]
            ci = q.get("correct_index")
            if ci is None or ci >= len(q["options"]) or q.get("answer_ambiguous"):
                continue
            u = max(_option_score(w.get("userAnswer", ""), o) for o in q["options"])
            c2 = max(_option_score(w.get("correctAnswer", ""), o) for o in q["options"])
            score = s + 0.5 * u + 0.3 * c2
            if best is None or score > best[0]:
                best = (score, q)
        if best:
            return best[1]
        # Stem too different to match (old mock-exam sessions stored short
        # paraphrased stems). Fall back to the OPTIONS: a question whose option
        # list contains both the recorded answer and the recorded key is the
        # same question.
        ua, ca = w.get("userAnswer", ""), w.get("correctAnswer", "")
        if len(_norm_answer(ua)) < 25 or len(_norm_answer(ca)) < 25:
            return None         # short answers ("Yes", "£0") prove nothing
        for q in self.qs:
            ci = q.get("correct_index")
            if ci is None or ci >= len(q["options"]) or q.get("answer_ambiguous"):
                continue
            u = max(_option_score(ua, o) for o in q["options"])
            c2 = max(_option_score(ca, o) for o in q["options"])
            if u >= 0.8 and c2 >= 0.8 and (best is None or u + c2 > best[0]):
                best = (u + c2, q)
        return best[1] if best else None

    def explanation_for(self, q: dict, correct: str) -> str:
        own = _clean_explanation(q.get("explanation", ""))
        if own:
            return own
        for q2, e in self.expl.get(_norm_answer(q["question_text"])[:150], []):
            c2 = q2["options"][q2["correct_index"]] if q2.get("correct_index") is not None \
                and q2["correct_index"] < len(q2["options"]) else ""
            if _option_score(correct, c2) >= 0.6:
                return e
        return ""


def build_answer_lookup(cache_file: Path = None, bank: list = None) -> AnswerLookup:
    """Every clean question we know of: the whole parse cache (all sittings,
    scrubbed + repaired + overrides) and the mock exam's three banks."""
    sys.path.insert(0, str(_HERE))
    import io, contextlib
    import parse_questions as pq

    qs = []
    cf = Path(cache_file) if cache_file else _HERE / "_parse_cache.json"
    if cf.exists():
        try:
            cache = json.loads(cf.read_text(encoding="utf-8"))
        except Exception:
            cache = {}
        raw = []
        for entry in cache.values():
            for q in entry.get("questions", []):
                q = dict(q)
                q["question_text"] = pq.scrub_option(q.get("question_text", ""))
                q["options"] = [pq.scrub_option(o) for o in (q.get("options") or [])]
                raw.append(q)
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            raw = pq.repair_wrapped_options(raw)
            raw = pq.apply_overrides(raw, str(_HERE))
        qs.extend(raw)
    if bank:
        qs.extend(dict(q) for q in bank)
    mock_html = _HERE / "SQE1_MockExam_Standalone.html"
    if mock_html.exists():
        h = mock_html.read_text(encoding="utf-8")
        dec = json.JSONDecoder()
        for name in ("QUESTION_BANK", "SRA_BANK", "REVISE_BANK"):
            m = re.search(r"const " + name + r"\s*=\s*", h)
            if not m:
                continue
            try:
                arr, _ = dec.raw_decode(h, m.end())
                qs.extend(dict(q) for q in arr if isinstance(q, dict))
            except Exception:
                pass
    return AnswerLookup(qs)


def load_explanations_file() -> list:
    """Hand-written whys: [{"stem":…, "correct":…, "why":…}, …]."""
    p = _HERE / _EXPLANATIONS_FILE
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"  ⚠ Could not read {_EXPLANATIONS_FILE}: {e}")
        return []
    for d in data:
        d["_b"] = _bg(d.get("stem", ""))
    return data


def _why_from_file(entries: list, stem: str, correct: str, field: str = "why") -> str:
    """Look up a hand-written field for this question. field="question" holds
    the real question text where the PDF parser garbled the stem."""
    B = _bg(stem)
    best = (0.0, "")
    for d in entries:
        s = _dice_sets(B, d["_b"])
        if s < 0.8:
            continue
        if d.get("correct") and _option_score(correct, d["correct"]) < 0.6:
            continue        # identical stem, different question (PROP12.7)
        if s > best[0] and d.get(field):
            best = (s, d.get(field, ""))
    return best[1]


def resolve_wrong_answers(wrong: list, lookup: AnswerLookup) -> list:
    """Replace each entry's correct/user answer with clean option text from the
    matched question and attach its explanation. Drops entries where, on the
    current key, the pick she made IS the correct answer."""
    out, fixed, dropped = [], 0, 0
    for w in wrong:
        if w.get("origin") == "law_drills":
            # Law Drills questions are not in any local bank, and the file
            # already carries the clean correct option and its explanation.
            out.append(w)
            continue
        q = lookup.match(w)
        if q is None:
            out.append(w)
            continue
        opts = q["options"]
        ci = q["correct_index"]
        scores = [_option_score(w.get("userAnswer", ""), o) for o in opts]
        if w.get("origin") == "canvas_pdf":
            # Canvas scored it 0/1, so she did NOT pick the key — and its text
            # scrape often glues her pick and the correct option together.
            scores[ci] = -1.0
        ui = max(range(len(opts)), key=lambda i: scores[i])
        if scores[ui] >= 0.5 and ui == ci and sum(1 for s in scores if s >= scores[ui] - 0.15) == 1:
            dropped += 1            # she was right on the current key
            continue
        w = dict(w)
        sib = [o for o in opts]
        correct = _trim_merged(opts[ci], sib)
        if _clean_answer(w.get("correctAnswer")) != correct.rstrip(" .") + ".":
            fixed += 1
        w["correctAnswer"] = correct
        if scores[ui] >= 0.5 and ui != ci:
            w["userAnswer"] = _trim_merged(opts[ui], sib)
        w["questionText"] = max((w.get("questionText") or "", q["question_text"]), key=len)
        w["explanation"] = lookup.explanation_for(q, opts[ci]) or _clean_explanation(w.get("feedback", ""))
        out.append(w)
    print(f"  Answers resolved against the question bank: {fixed} corrected, "
          f"{dropped} dropped (current key says she was right)")
    return out


# ── One card per question (merge, never drop) ────────────────────────────────
#
# Rule (Ghita, Aug 2026): every wrong answer from every sitting must reach the
# flashcards. Rule (Ghita, 19 Oct 2026): the same question must not appear as
# two cards. So repeat mistakes on the same question are MERGED into one card
# that lists each wrong answer — never silently dropped.
#
# The old key (first 80 raw chars of the stem) missed repeats whenever the
# wording drifted between sittings ("GBH" vs "grievous bodily harm", "in
# England" added, "5 years" vs "five years", reworded scenarios). Matching is
# now token-bigram Dice on the stem AND the correct answer:
#   - stem alone is unsafe: PROP12.7 holds two different questions with a
#     word-for-word identical stem;
#   - a shared 60-char opening is unsafe: "Two former business partners…"
#     opens two unrelated DISP questions.
# Calibrated 19 Oct 2026 on the 410 live auto cards: catches all 8 true repeats,
# no merge between different questions (closest different pair: corr 0.31).

def _bigrams(text: str) -> set:
    w = _norm_answer(text).split()
    return set(zip(w, w[1:])) if len(w) > 1 else set(w)


def _dice(a: str, b: str) -> float:
    A, B = _bigrams(a), _bigrams(b)
    return 2 * len(A & B) / (len(A) + len(B)) if A and B else 0.0


def _same_question(x: dict, y: dict) -> bool:
    s = _dice(x["stem"], y["stem"])
    if s < 0.4:
        return False
    if _DEGENERATE_ANSWER in (x["corr"], y["corr"]):
        # No usable answer to tell identical-stem questions apart (PROP12.7).
        return s >= 0.95 and _dice(x["user"], y["user"]) >= 0.8
    c = _dice(x["corr"], y["corr"])
    if s >= 0.85 and c >= 0.6:
        return True
    if len(_norm_answer(x["corr"]).split()) < 4:
        return False            # "Yes." / "2 years." prove nothing on their own
    return c >= 0.8 or (c >= 0.4 and _dice(x["user"], y["user"]) >= 0.8)


# Auto cards whose question already has a richer HAND-WRITTEN card in the same
# deck. Matched on the start of the normalised stem.
_COVERED_BY_HANDWRITTEN_CARD = (
    "a software engineer makes offensive comments about a colleague s sexual orientation",  # SERV, EA 2010 s 26
    "during a rally the defendant fires off a gun",                                       # CRML, R v Steer
)


def _h(t: str) -> str:
    # Card text is rendered as HTML. Neutralise tags only — escaping '&' would
    # change flCardKey() and resurrect cards she has deleted.
    return (t or "").replace("<", "‹").replace(">", "›")


def _card_answer_html(answers: list, corr: str, why: str) -> str:
    """Back of a mistake card not yet rewritten as a rule card. 'Correct
    answer:' must stay the LAST occurrence of that label and the correct text
    must run up to the next '<' — the page's flCardKey() keys deleted cards on
    it. Ghita (8 Dec 2026) does not want her own wrong answers on the back, so
    `answers` is no longer shown; the parameter is kept for the callers."""
    out = '<div class="fc-ans"><div class="fc-corr">✓ Correct answer: ' + _h(corr) + '</div>'
    if why:
        out += '<div class="fc-why"><b>Why:</b> ' + _h(why) + '</div>'
    return out + '</div>'


def _rule_card(c: dict, stem: str, times: str, labels: list) -> dict:
    """A rule card (flashcard_concepts.json entry with `rule_lines`).
    Front: the question, plus a one-line example for a concept card, or the
    original question for a single card. Back: the short answer (single
    cards), the rule as numbered lines, the trap she fell into, any nuance.
    `kq`/`kc` carry the text the card was keyed on before the rewrite, so
    flCardKey() keeps her progress and deletions."""
    head = f"⚠ Your mistake{times} — {', '.join(labels)}: "
    if c.get("kind") == "single":
        q = head + (_h(c["question"]) if c.get("question") else stem)
    else:
        q = head + _h(c["front"])
        if c.get("example"):
            q += '<div class="fc-ex">For example: ' + _h(c["example"]) + '</div>'
    a = '<div class="fc-ans">'
    if c.get("answer"):
        a += '<div class="fc-corr">✓ ' + _h(c["answer"]) + '</div>'
    a += ('<div class="fc-lbl">Rule</div><ul class="fc-rule">'
          + ''.join('<li>' + _h(x) + '</li>' for x in c["rule_lines"]) + '</ul>')
    if c.get("trap"):
        a += '<div class="fc-trap"><div class="fc-lbl">Your trap</div>' + _h(c["trap"]) + '</div>'
    if c.get("nuance"):
        a += '<div class="fc-nu"><div class="fc-lbl">Nuance</div>' + _h(c["nuance"]) + '</div>'
    a += '</div>'
    card = {"q": q, "a": a, "auto": True, "cid": c["id"]}
    lg = c.get("legacy") or {}
    if lg:
        card["kq"], card["kc"] = lg.get("q", ""), lg.get("c", "")
    return card


def map_wrong_answers_to_flashcards(wrong_answers: list[dict], why_file: list = None) -> dict[str, list[dict]]:
    """
    Returns {flashcard_key: [{"q":..., "a":..., "auto": True}, ...]}
    flashcard_key matches a FLASH_DATA deck's `key` (e.g. 'CONT', 'BUS7').
    One card per question: repeat mistakes are merged, not dropped. Input
    order matters — the first entry's deck and correct answer win, so live
    session data (loaded first) beats old mock PDFs.
    """
    clusters = defaultdict(list)          # fkey -> [cluster, ...]

    for q in wrong_answers:
        fkey = wrong_answer_to_flashcard_key(q)
        if not fkey:
            continue
        stem = _clean_stem(q.get("questionText") or "")
        if len(re.findall(r"[A-Za-z]{2,}", stem)) < 4:
            continue            # parse debris ("-") — not a question
        if _norm_answer(stem).startswith(_COVERED_BY_HANDWRITTEN_CARD):
            continue
        entry = {
            "stem": stem,
            "user": _clean_answer(q.get("userAnswer")),
            "corr": _clean_answer(q.get("correctAnswer")),
            "label": _ORIGIN_LABEL.get(q.get("origin", "h5p"), "Session"),
            "why":   q.get("explanation") or "",
        }
        for cl in clusters[fkey]:
            if any(_same_question(entry, e) for e in cl):
                cl.append(entry)
                break
        else:
            clusters[fkey].append([entry])

    by_key = {}
    for fkey, cls in clusters.items():
        cards = []
        for cl in cls:
            stem = max((e["stem"] for e in cl), key=len)   # fullest wording
            corr = next((e["corr"] for e in cl if e["corr"] != _DEGENERATE_ANSWER),
                        cl[0]["corr"])
            labels = list(dict.fromkeys(e["label"] for e in cl))
            answers = []
            real = [e for e in cl if e["user"] != _DEGENERATE_ANSWER] or cl[:1]
            for e in real:
                if not any(_dice(e["user"], a) >= 0.8 for a in answers):
                    answers.append(e["user"])
            times = f" ×{len(cl)}" if len(cl) > 1 else ""
            why = next((e["why"] for e in cl if e["why"]), "")
            if not why and why_file:
                why = _why_from_file(why_file, stem, corr)
            if why_file:
                stem = _why_from_file(why_file, stem, corr, "question") or stem
            card = {
                "q": f"⚠ Your mistake{times} — {', '.join(labels)}: {stem}",
                "a": _card_answer_html(answers, corr, why),
                "auto": True,
            }
            if not why:
                card["nowhy"] = True
            card.update({"_stem": stem, "_answers": answers, "_labels": labels, "_n": len(cl)})
            cards.append(card)
        by_key[fkey] = cards

    # A concept can pull cards from other decks (from_decks): move them first.
    for fkey in list(by_key):
        stay = []
        for card in by_key[fkey]:
            c = _concept_for(fkey, card["_stem"])
            if c and c["deck"] != fkey:
                by_key.setdefault(c["deck"], []).append(card)
            else:
                stay.append(card)
        by_key[fkey] = stay
    for fkey in list(by_key):
        by_key[fkey] = _apply_concepts(fkey, by_key[fkey])

    return by_key


# ── One card per CONCEPT (Ghita, 29 Nov 2026) ────────────────────────────────
#
# Different questions often test the same rule (three Saunders v Vautier
# scenarios, three "fixed or discretionary trust?" scenarios...). Ghita asked
# for one card per concept: flashcard_concepts.json groups the questions that
# test one rule and gives the card a reworded front and the rule on the back.
# Every wrong answer from every member question is still listed on the back,
# so the Aug 2026 rule (every wrong answer reaches the flashcards) holds.
#
# Members are matched on the question STEM (bigram Dice >= 0.75 against the
# stored snippet), not on a hash: re-parsing a PDF or resolving against the bank
# can lengthen a stem, and a hash would silently drop the card out of its
# concept. A card that matches no concept is shown as before. A concept with a
# single member is used to repair one card (e.g. a missing correct answer).

CONCEPTS_FILE = "flashcard_concepts.json"
_CONCEPTS = None


def _load_concepts() -> list:
    global _CONCEPTS
    if _CONCEPTS is None:
        p = _HERE / CONCEPTS_FILE
        _CONCEPTS = []
        if p.exists():
            try:
                _CONCEPTS = json.loads(p.read_text(encoding="utf-8")).get("concepts", [])
            except Exception as e:
                print(f"  ⚠ Could not read {CONCEPTS_FILE}: {e}")
        for c in _CONCEPTS:
            c["_b"] = [_bigrams(m[:400]) for m in c.get("members", [])]
    return _CONCEPTS


def _concept_for(deck: str, stem: str):
    B = _bigrams(stem[:400])
    best = (0.0, None)
    for c in _load_concepts():
        if c.get("deck") != deck and deck not in c.get("from_decks", ()):
            continue
        for M in c["_b"]:
            if B and M:
                d = 2 * len(B & M) / (len(B) + len(M))
                if d >= 0.75 and d > best[0]:
                    best = (d, c)
    return best[1]


def _apply_concepts(deck: str, cards: list) -> list:
    groups, order = {}, []
    for card in cards:
        c = _concept_for(deck, card["_stem"])
        k = c["id"] if c else id(card)
        if k not in groups:
            groups[k] = (c, [])
            order.append(k)
        groups[k][1].append(card)
    out, merged_in = [], 0
    for k in order:
        c, members = groups[k]
        if c is not None and c.get("off_syllabus"):
            continue            # outside the SRA specification
        if c is None:
            card = members[0]
        else:
            n = sum(m["_n"] for m in members)
            labels = list(dict.fromkeys(l for m in members for l in m["_labels"]))
            answers = []
            for m in members:
                for a in m["_answers"]:
                    if a != _DEGENERATE_ANSWER and not any(_dice(a, x) >= 0.8 for x in answers):
                        answers.append(a)
            times = f" ×{n}" if n > 1 else ""
            if c.get("rule_lines"):
                card = _rule_card(c, members[0]["_stem"], times, labels)
                merged_in += len(members)
                out.append(card)
                continue
            card = {
                "q": f"⚠ Your mistake{times} — {', '.join(labels)}: {c['front']}",
                "a": _card_answer_html(answers or [_DEGENERATE_ANSWER], c["rule"], c.get("why", "")),
                "auto": True,
            }
            if not c.get("why"):
                card["nowhy"] = True
            merged_in += len(members)
        for f in ("_stem", "_answers", "_labels", "_n"):
            card.pop(f, None)
        out.append(card)
    if merged_in:
        print(f"  [concepts] {deck}: {len(cards)} question card(s) → {len(out)} card(s)")
    return out


def _find_matching_bracket(text: str, open_idx: int, open_ch="[", close_ch="]") -> int:
    """
    Depth-count from open_idx (which must point at open_ch) to find the index
    of the matching close_ch, skipping over quoted string literals so that
    literal brackets inside legal text (e.g. case citations like '[2003]')
    don't throw off the count.
    """
    depth = 0
    i = open_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in ("'", '"'):
            quote = ch
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == quote:
                    i += 1
                    break
                i += 1
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def inject_mistake_flashcards(html: str, by_key: dict[str, list[dict]]) -> str:
    """
    Appends auto-generated mistake cards (tagged "auto": true) into the
    matching FLASH_DATA deck's cards:[...] array, wrapped in
    AUTO_MISTAKES_START/END comment markers so reruns replace (not
    duplicate) the batch. Creates a new deck if the subject has no deck yet.
    Hand-authored cards (no "auto" marker) are never touched.
    """
    fd_idx = html.find("const FLASH_DATA")
    if fd_idx == -1:
        print("  ⚠ FLASH_DATA not found — cannot inject mistake flashcards")
        return html

    arr_open = html.find("[", fd_idx)
    if arr_open == -1:
        return html
    arr_close = _find_matching_bracket(html, arr_open)
    if arr_close == -1:
        print("  ⚠ Could not find end of FLASH_DATA array — skipping flashcard injection")
        return html

    block = html[arr_open:arr_close + 1]

    for key, cards in by_key.items():
        if not cards:
            continue

        auto_js = ",".join(json.dumps(c, ensure_ascii=False) for c in cards)

        k_idx = block.find(f"key:'{key}'")
        if k_idx == -1:
            k_idx = block.find(f'"key":"{key}"')

        if k_idx == -1:
            # No existing deck for this subject — append a brand-new one.
            label = FLASHCARD_LABELS.get(key, key)
            color = FLASHCARD_COLORS.get(key, DEFAULT_FLASHCARD_COLOR)
            new_deck = (
                f'{{"key":"{key}","label":{json.dumps(label)},"color":"{color}","score":0,'
                f'"cards":[{AUTO_MISTAKES_START}{auto_js}{AUTO_MISTAKES_END}]}}'
            )
            trimmed = block[:-1].rstrip()
            sep = "" if trimmed.endswith(",") or trimmed.endswith("[") else ","
            block = trimmed + sep + new_deck + "]"
            print(f"  ✓ Created new flashcard deck '{key}' with {len(cards)} mistake card(s)")
            continue

        cards_marker = block.find("cards:[", k_idx)
        if cards_marker == -1:
            cards_marker = block.find('"cards":[', k_idx)
        cards_open = block.find("[", cards_marker) if cards_marker != -1 else -1
        if cards_open == -1:
            continue
        cards_close = _find_matching_bracket(block, cards_open)
        if cards_close == -1:
            continue

        scope = block[cards_open:cards_close + 1]

        auto_pat = re.compile(
            r",?\s*" + re.escape(AUTO_MISTAKES_START) + r".*?" + re.escape(AUTO_MISTAKES_END),
            re.DOTALL
        )
        scope_clean = auto_pat.sub("", scope)

        # Splice the auto block in just before the closing bracket. The leading
        # comma is only correct when the deck already has hand-written cards —
        # on an EMPTY deck ("cards":[]) it produces "[,{…}]", which JS reads as
        # an elision: a hole at index 0. cards[0] is then undefined and the
        # renderer throws, so the whole deck silently does nothing when clicked.
        body = scope_clean[1:-1].strip()
        sep = "" if (not body or body.endswith(",")) else ","
        updated_scope = (
            "[" + body + sep
            + AUTO_MISTAKES_START + auto_js + AUTO_MISTAKES_END + "]"
        )

        block = block[:cards_open] + updated_scope + block[cards_close + 1:]
        print(f"  ✓ Injected {len(cards)} mistake flashcard(s) into '{key}' deck")

    return html[:arr_open] + block + html[arr_close + 1:]


# ── Mock exam results-PDF extraction ─────────────────────────────────────────
#
# These are print-to-PDF captures of the mock exam results page, kept as a
# safety net in case a session is lost from progress.json / the Hostinger DB.
# The page colour-codes each reviewed question, which is what we key off:
#   green  (0.024, 0.373, 0.275) → the correct option ("… ✓ Correct Answer")
#   red    (0.600, 0.106, 0.106) → the option the user actually picked
#   dark   (0.102, 0.102, 0.102) → the question stem
#   grey   (0.333, 0.333, 0.333) → the other, unpicked options
# A question is only shown in red when the user got it wrong, so the red span
# IS the wrong answer — no need to parse the A–E option lettering (which is
# unreliable here, since stems routinely begin "A solicitor…", "A lender…").

MOCK_GREEN = (0.02352941, 0.372549, 0.2745098)
MOCK_RED   = (0.6, 0.1058824, 0.1058824)
MOCK_STEM  = (0.1019608, 0.1019608, 0.1019608)

_MOCK_HEADER_RE = re.compile(r'^\s*[✓✗]\s*Q(\d+)\s+(.*)$')
_MOCK_DATE_RE   = re.compile(r'SQE1 Mock Exam\s+(\d{2})/(\d{2})/(\d{4}),\s*(\d{2}):(\d{2})')


def _colour_is(colour, target, tol=0.02) -> bool:
    try:
        return len(colour) == 3 and all(abs(a - b) < tol for a, b in zip(colour, target))
    except (TypeError, ValueError):
        return False


def _mock_subject_from_header(header_tail: str) -> str:
    """
    The header line ends with the subject, e.g.
      'A contractual dispute between two roommates is worth a large… Legal System'
    Match against the known subject names, longest first so that
    'Criminal Law and Practice' wins over 'Criminal Law'.
    """
    tail = header_tail.strip()
    for name in sorted(SUBJECT_NAME_TO_KEY, key=len, reverse=True):
        if tail.lower().endswith(name):
            return name
    return ""


def _asks(stem: str) -> bool:
    """True when a stem's closing words read as a question (as in parse_questions)."""
    tail = (stem or "")[-250:]
    return ("?" in tail) or bool(re.search(
        r"\b(which|what|whether|how|when|who|best describes|most accurate|"
        r"advise|explain|identify)\b", tail, re.I))


def _stem_by_options(bank: list, picked: str, correct: str):
    """Stem of the single bank question whose options contain both answers."""
    n = lambda s: re.sub(r"\W+", "", (s or "").lower())[:40]
    a, b = n(picked), n(correct)
    if len(a) < 15 or len(b) < 15:
        return None
    hits = []
    for q in bank:
        opts = {n(o) for o in (q.get("options") or [])}
        if a in opts and b in opts:
            hits.append(q.get("question_text") or "")
    return hits[0] if len(set(hits)) == 1 else None


def load_mock_pdf_wrong_answers(mock_dir: Path, bank: list = None) -> list[dict]:
    """
    Parse the mock-exam results PDFs in `mock_dir` and return the questions the
    user got wrong, with both their selection and the correct answer.

    `bank`, if given, is the freshly parsed current question bank. Each PDF
    records the answer key AS IT STOOD ON THE DAY it was printed, so a question
    whose key has since been corrected would otherwise re-teach the old, wrong
    answer. When the bank is supplied we (a) prefer the bank's current correct
    answer and (b) drop the entry entirely if the user's pick is now the correct
    one — i.e. the mark was a false negative, not a real mistake.
    """
    mock_dir = Path(mock_dir)
    if not mock_dir.exists():
        print(f"  ⚠ Mock exams folder not found: {mock_dir}")
        return []

    try:
        import pdfplumber
    except ImportError as e:
        print(f"  ⚠ pdfplumber unavailable, skipping mock PDFs: {e}")
        return []

    # Safari's print-to-PDF embeds fonts without a FontBBox, so pdfminer logs
    # "Could not get FontBBox from font descriptor" once per font per page —
    # dozens of lines that bury the real output. Harmless; text and colour
    # extraction are unaffected.
    import logging
    logging.getLogger("pdfminer").setLevel(logging.ERROR)

    # question stem (first 60 chars, normalised) → current correct option text
    # `disputed` holds stems whose answer the option-wrap repair could not
    # settle; nothing from those becomes a flashcard.
    bank_key, disputed = {}, set()
    if bank:
        for q in bank:
            stem = _norm_stem(q.get("question_text", ""))
            opts = q.get("options") or []
            ci = q.get("correct_index")
            if stem and q.get("answer_ambiguous"):
                disputed.add(stem)
            if stem and isinstance(ci, int) and 0 <= ci < len(opts):
                bank_key[stem] = opts[ci]

    wrong = []
    stale_skipped = 0
    disputed_skipped = 0
    audit = []          # PDFs whose recorded key disagrees with the bank

    for pdf_path in sorted(mock_dir.glob("*.pdf")):
        try:
            entries, sat_at = _parse_mock_pdf(pdf_path, pdfplumber)
        except Exception as e:
            print(f"  ⚠ Could not parse {pdf_path.name}: {e}")
            continue

        kept = 0
        for e in entries:
            stem = _norm_stem(e["questionText"])
            # 22 Oct 2026: a mock printed with a broken stem (Q44 showed the
            # option "No one, the property will pass to the Crown." as its
            # question). The PDF is a record of what was on screen, so the
            # card would teach the broken stem. If the stem is not in the bank
            # and does not ask anything, recover the real stem from the bank
            # question whose options hold BOTH her pick and the correct answer.
            if bank and stem not in bank_key and not _asks(e["questionText"]):
                real = _stem_by_options(bank, e["userAnswer"], e["correctAnswer"])
                if real:
                    e["questionText"] = real
                    stem = _norm_stem(real)
            correct = e["correctAnswer"]
            current = bank_key.get(stem)
            if stem in disputed:
                disputed_skipped += 1       # answer unsettled; teach nothing
                continue
            if current:
                # The key may have been corrected since this PDF was printed.
                # Compare answers at FULL length — see _norm_answer.
                if _norm_answer(current) == _norm_answer(e["userAnswer"]):
                    stale_skipped += 1      # she was actually right; ignore
                    audit.append((pdf_path.name, e, current, "false negative"))
                    continue
                if e["correctAnswer"] and _norm_answer(current) != _norm_answer(e["correctAnswer"]):
                    audit.append((pdf_path.name, e, current, "key changed"))
                correct = current
            wrong.append({
                'questionText':  e["questionText"],
                'subject':       e["subject"],
                'source':        pdf_path.stem,
                'userAnswer':    e["userAnswer"],
                'correctAnswer': correct,
                'datetime':      sat_at,
                'origin':        'mock_exam_pdf',
            })
            kept += 1
        print(f"    {kept:>3} wrong  {pdf_path.name}")

    if stale_skipped:
        print(f"    ({stale_skipped} skipped — answer key has since been "
              f"corrected, the original mark was a false negative)")
    if disputed_skipped:
        print(f"    ({disputed_skipped} skipped — question's answer is still "
              f"disputed, so no flashcard was created)")

    # Report-only audit. Every disagreement between what a mock PDF recorded
    # and what the bank now says is printed for confirmation; nothing is
    # written back, because a genuinely wrong answer of hers must never be
    # allowed to silently flip a correct key.
    if audit:
        print(f"\n  [audit] {len(audit)} question(s) where a mock result "
              f"disagrees with the current answer key:")
        for name, e, current, kind in audit:
            print(f"    • {name} — {kind}")
            print(f"        Q: {e['questionText'][:80]}")
            print(f"        recorded correct: {(e['correctAnswer'] or '?')[:70]}")
            print(f"        bank now says   : {current[:70]}")
            if kind == "false negative":
                print(f"        → you answered this correctly; the mark was wrong")
        print("    (report only — nothing was changed. Add an entry to "
              "answer_overrides.json to pin any of these.)")
    return wrong


def _norm_stem(text: str) -> str:
    """
    Whitespace/punctuation-insensitive key for matching stems and options.

    Sessions stored via the H5P/Canvas path append "Question Score: 1 / 1" to
    the stem, which the question bank never has. Strip it first: on a short
    stem the suffix reaches into the 60-char key and the match fails silently.
    """
    return _norm_answer(text)[:60]


def _norm_answer(text: str) -> str:
    """
    Normalise for comparing ANSWER text — full length, never truncated.

    Truncation is safe for stems (60 chars identifies a question) but wrong for
    options: SQE1 distractors are built to share long openings. 'The two
    directors will be in potential breach of their duties to avoid conflicts of
    interest' and '...to act within their powers' agree for 61 characters, so a
    60-char key rates a wrong answer as correct and inflates the score.
    """
    text = re.sub(r'\s*Question Score:\s*\d+\s*/\s*\d+\s*$', '', text or "",
                  flags=re.I)
    return re.sub(r'[^a-z0-9]+', ' ', text.lower()).strip()


def _cluster_rows(words: list, tol: float = 5.0):
    """Yield words grouped into visual lines, left-to-right, top-to-bottom."""
    rows = []
    for w in sorted(words, key=lambda w: w['top']):
        if rows and abs(w['top'] - rows[-1][0]) <= tol:
            rows[-1][1].append(w)
        else:
            rows.append((w['top'], [w]))
    for _, ws in rows:
        yield sorted(ws, key=lambda w: w['x0'])


def _parse_mock_pdf(pdf_path: Path, pdfplumber) -> tuple[list[dict], str]:
    """Returns ([{questionText, subject, userAnswer, correctAnswer}, ...], iso_datetime)."""
    lines = []          # [{text, colour, page}]
    sat_at = ""

    with pdfplumber.open(str(pdf_path)) as pdf:
        for pno, page in enumerate(pdf.pages):
            words = page.extract_words(extra_attrs=['non_stroking_color'])
            # Group words into visual lines. Fixed-bucket rounding is not safe
            # here: the ✓/✗ status glyph sits a fraction of a point below the
            # text it labels, so a naive round(top/3) drops it onto its own row
            # and the question header stops looking like a header. Cluster on
            # the gap between successive tops instead.
            for ws in _cluster_rows(words):
                text = ' '.join(w['text'] for w in ws).strip()
                if not text:
                    continue
                if not sat_at:
                    m = _MOCK_DATE_RE.search(text)
                    if m:
                        d, mo, y, hh, mm = m.groups()
                        sat_at = f"{y}-{mo}-{d}T{hh}:{mm}:00"
                # drop the print header/footer furniture
                if 'Page' in text and 'of' in text and 'github.io' in text:
                    continue
                if _MOCK_DATE_RE.search(text) and len(text) < 60:
                    continue
                lines.append({
                    'text':   text,
                    'colour': ws[0].get('non_stroking_color'),
                    'words':  ws,
                    'page':   pno,
                })

    # walk the lines, slicing into per-question blocks at each ✓/✗ Qn header
    entries, block, header = [], [], None
    def flush():
        if header is not None and header['wrong']:
            e = _mock_block_to_entry(header, block)
            if e:
                entries.append(e)

    for ln in lines:
        m = _MOCK_HEADER_RE.match(ln['text'])
        if m:
            flush()
            header = {
                'wrong':   ln['text'].lstrip().startswith('✗'),
                'subject': _mock_subject_from_header(m.group(2)),
            }
            block = []
        elif header is not None:
            block.append(ln)
    flush()
    return entries, sat_at


def _mock_block_to_entry(header: dict, block: list) -> dict | None:
    """Pull the stem (dark text) plus the red and green spans out of one block."""
    stem_parts, red_parts, green_parts = [], [], []
    for ln in block:
        for w in ln['words']:
            col = w.get('non_stroking_color')
            if _colour_is(col, MOCK_RED):
                red_parts.append(w['text'])
            elif _colour_is(col, MOCK_GREEN):
                green_parts.append(w['text'])
            elif _colour_is(col, MOCK_STEM) and not red_parts and not green_parts:
                stem_parts.append(w['text'])

    stem = ' '.join(stem_parts).strip()
    user = _strip_option_letter(' '.join(red_parts).strip())
    # Truncate at the "✓ Correct Answer" marker rather than only stripping it
    # from the end: if a block boundary is ever missed, the next question's
    # green option would otherwise be glued onto this one's answer.
    corr = ' '.join(green_parts).strip()
    corr = re.split(r'\s*✓?\s*Correct Answer\b', corr)[0].strip()
    corr = _strip_option_letter(corr)

    if not stem or not user:
        return None
    return {
        'questionText':  stem,
        'subject':       header['subject'],
        'userAnswer':    user,
        'correctAnswer': corr,
    }


def _strip_option_letter(text: str) -> str:
    """'B High Court (King's Bench Division)' → 'High Court (King's Bench Division)'"""
    return re.sub(r'^[A-E]\s+', '', text).strip()


# ── H5P PDF wrong-answer extraction ──────────────────────────────────────────

def load_h5p_wrong_answers(tests_dir: Path, cache_file: Path = None) -> list[dict]:
    """
    Parse ALL H5P PDFs (BUS, CONT, LAND, etc.) in tests_dir — including
    duplicate re-sits — and return wrong answers where the user's selection
    (WRONG_CHAR U+E894) differs from the correct answer (CORRECT_CHAR U+E90C).

    No deduplication is applied here: if the user sat the same test twice and
    got a question wrong both times, two entries are returned (they'll be
    deduped later by map_wrong_answers_to_chapters via the seen-set).

    If cache_file is given, reuses the same incremental cache format written
    by parse_questions.parse_all() ({pdf_path_str: {"mtime":..., "questions":...}})
    so PDFs already parsed in step 1 of update_site.py aren't re-parsed here.
    """
    sys.path.insert(0, str(SCRIPT_DIR))
    try:
        from parse_questions import parse_pdf, subject_from_filename, _is_canvas_name
    except ImportError as e:
        print(f"  ⚠ Could not import parser: {e}")
        return []

    cache = {}
    if cache_file is not None:
        cache_file = Path(cache_file)
        if cache_file.exists():
            try:
                cache = json.loads(cache_file.read_text(encoding="utf-8"))
            except Exception:
                cache = {}

    wrong = []
    pdf_paths = sorted(Path(tests_dir).glob("*.pdf"))
    cache_dirty = False

    for pdf_path in pdf_paths:
        if pdf_path.stem.upper().startswith("SLK") or _is_canvas_name(pdf_path.stem):
            # Canvas taster / progress tests are handled by
            # load_canvas_wrong_answers. Parsing them here with the H5P parser
            # returns 0 questions AND wrote that 0 into the shared parse cache
            # over parse_all's good entry (29 Nov 2026: every card from the
            # FLK2 Progress taster lost its correct answer).
            continue

        subject, paper = subject_from_filename(pdf_path.name)
        source = pdf_path.stem

        # Key by filename and validate by size to match parse_questions.parse_all
        # (keeps the shared cache valid across Mac/sandbox environments).
        cache_key = pdf_path.name
        st = pdf_path.stat()
        mtime, size = st.st_mtime, st.st_size
        cached = cache.get(cache_key)

        if cached and (
            (cached.get("size") is not None and cached.get("size") == size)
            or (cached.get("size") is None and abs(cached.get("mtime", 0) - mtime) < 1.0)
        ):
            questions = cached["questions"]
        else:
            try:
                questions = parse_pdf(str(pdf_path), subject, paper)
            except Exception as e:
                print(f"  ⚠ Could not parse {pdf_path.name}: {e}")
                continue
            if cache_file is not None:
                cache[cache_key] = {"mtime": mtime, "size": size, "questions": questions}
                cache_dirty = True

        for q in questions:
            uidx = q.get("user_wrong_index")
            cidx = q.get("correct_index")
            if uidx is None or cidx is None or uidx == cidx:
                continue   # correct or no user answer detected

            opts = q.get("options", [])
            user_ans    = opts[uidx] if uidx < len(opts) else "?"
            correct_ans = opts[cidx] if cidx < len(opts) else "?"

            wrong.append({
                "source":        source,
                "subject":       subject,
                "origin":        "h5p",
                "questionText":  q["question_text"],
                "userAnswer":    user_ans,
                "correctAnswer": correct_ans,
            })

    if cache_file is not None and cache_dirty:
        try:
            cache_file.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    return wrong


# ── Public entry point ────────────────────────────────────────────────────────

# ── Law Drills (Practice Works) reader ───────────────────────────────────────
#
# Law Drills sits behind an emailed-code sign-in, so update_site.py cannot read
# it. The "SQE1 daily update check" scheduled task opens each finished set in
# Chrome, runs lawdrills_scrape.js and merges the result into
# lawdrills_mistakes.json; this reader turns that file into wrong answers.
# Unanswered questions (timed out) count as mistakes too.

LAWDRILLS_FILE = "lawdrills_mistakes.json"

# Law Drills names subjects by its own top-level topic heads (upper case).
# Map them onto the names SUBJECT_NAME_TO_KEY knows, most specific first.
_LAWDRILLS_SUBJECT_WORDS = [
    ("criminal liability",            "Criminal Liability"),
    ("criminal law and practice",     "Criminal Law and Practice"),
    ("criminal practice",             "Criminal Law and Practice"),
    ("legal services",                "Legal Services"),
    ("legal system",                  "Legal System"),
    ("constitutional",                "Legal System"),
    ("dispute",                       "Dispute Resolution"),
    ("contract",                      "Contract Law"),
    ("tort",                          "Tort"),
    ("business",                      "Business Law and Practice"),
    ("property practice",             "Property Law and Practice"),
    ("property law and practice",     "Property Law and Practice"),
    ("land",                          "Land Law"),
    ("wills",                         "Wills and Administration"),
    ("administration of estates",     "Wills and Administration"),
    ("trust",                         "Trusts Law"),
    ("ethics",                        "Ethics and Professional Conduct"),
    ("conduct",                       "Ethics and Professional Conduct"),
    ("accounts",                      "Solicitors Accounts"),
]


def _lawdrills_subject(topic: str) -> str:
    t = (topic or "").lower()
    if subject_to_key(t):
        return t
    for word, name in _LAWDRILLS_SUBJECT_WORDS:
        if word in t:
            return name
    return ""


def load_lawdrills_wrong_answers(path: Path = None) -> list[dict]:
    path = Path(path or SCRIPT_DIR / LAWDRILLS_FILE)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"  ⚠ Could not read {path.name}: {e}")
        return []
    wrong, unmapped = [], 0
    for set_id, st in (data.get("sets") or {}).items():
        title = st.get("title", "")
        for m in st.get("mistakes", []):
            subject = _lawdrills_subject(m.get("subject", ""))
            if not subject:
                unmapped += 1
                continue
            why = (m.get("why") or "").strip()
            why = re.sub(r"^This is the best option\.?\s*", "", why)
            if m.get("picked_feedback"):
                why = (why + " Your answer: " + m["picked_feedback"].strip()).strip()
            picked = m.get("picked") or ""
            if m.get("status") == "unanswered" or not picked:
                picked = "(not answered, ran out of time)"
            wrong.append({
                "questionText":  m.get("stem", ""),
                "subject":       subject,
                "source":        f"Law Drills: {title}",
                "userAnswer":    picked,
                "correctAnswer": m.get("correct", ""),
                "explanation":   why,
                "datetime":      st.get("captured", ""),
                "origin":        "law_drills",
            })
    if unmapped:
        print(f"  ⚠ Law Drills: {unmapped} mistake(s) skipped, subject not recognised")
    return wrong


def _gather_all_wrong_answers(tests_dir: Path, progress_file: Path, cache_file: Path = None,
                              bank: list = None) -> list[dict]:
    print("\n[Mistakes] Loading wrong answers...")

    wrong = []

    # 1. Local mock exam sessions
    local = load_local_wrong_answers(progress_file)
    print(f"  Local progress.json: {len(local)} wrong answers")
    wrong.extend(local)

    # 2. Online mock exam sessions (GitHub Pages → Hostinger API)
    online = load_api_wrong_answers(PROGRESS_API)
    print(f"  Hostinger API: {len(online)} wrong answers")
    wrong.extend(online)

    # 3. Canvas PDFs (SLK Taster tests)
    canvas = load_canvas_wrong_answers(tests_dir)
    print(f"  Canvas PDFs: {len(canvas)} wrong answers")
    wrong.extend(canvas)

    # 4. H5P PDFs (BUS, CONT, LAND, etc. — user's wrong selections in PDF)
    h5p = load_h5p_wrong_answers(tests_dir, cache_file=cache_file)
    print(f"  H5P PDFs: {len(h5p)} wrong answers")
    wrong.extend(h5p)

    # 5. Mock exam results PDFs — the safety net for sessions that never made
    #    it into progress.json or the Hostinger DB. Deliberately LAST: the
    #    dedup in map_wrong_answers_to_flashcards keeps the first entry it sees
    #    for a question, so live session data always wins and these only fill
    #    the gaps.
    # 5. Law Drills sets (lawdrills_mistakes.json, captured from the browser)
    drills = load_lawdrills_wrong_answers()
    print(f"  Law Drills: {len(drills)} wrong answers")
    wrong.extend(drills)

    mock_dir = Path(tests_dir).parent / "Mock exams"
    mock = load_mock_pdf_wrong_answers(mock_dir, bank=bank)
    print(f"  Mock exam PDFs: {len(mock)} wrong answers")
    wrong.extend(mock)

    retagged = retag_fixed_sets(wrong)
    if retagged:
        print(f"  Fixed-set subjects applied: {retagged} (SRA sample / Revise SQE)")
    print(f"  Total wrong answers: {len(wrong)}")
    return wrong


def retag_fixed_sets(wrong: list) -> int:
    """SRA sample questions were saved, and printed in mock PDFs, with their
    set's name as the subject ("SRA Original Sample", "SRA Sample Set"), which
    matches no flashcard deck, so those mistakes were silently dropped. Give
    every SRA / Revise question its real subject from fixed_set_tags.json
    (written by tag_fixed_sets.py), looked up on the first 100 characters of
    the normalised stem. Returns how many entries changed."""
    f = Path(__file__).resolve().parent / "fixed_set_tags.json"
    try:
        tags = json.loads(f.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"  ⚠ fixed_set_tags.json unreadable, SRA mistakes keep set labels: {e}")
        return 0
    k = lambda t: re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()[:100]
    by = {k(t["stem"]): t for t in tags}
    n = 0
    for e in wrong:
        t = by.get(k(e.get("questionText")))
        if t and e.get("subject") != t["subject"]:
            e["subject"] = t["subject"]
            if t.get("chapter"):
                e["chapter"] = t["chapter"]
            n += 1
    return n


def get_personal_notes(tests_dir: Path, progress_file: Path, cache_file: Path = None) -> dict[str, list[str]]:
    """Legacy path: maps mistakes to chapter-notes prose. No longer used by
    update_site.py's default pipeline — mistakes now go to flashcards
    (see get_personal_mistake_flashcards) instead of the high-yield notes."""
    wrong = _gather_all_wrong_answers(tests_dir, progress_file, cache_file)
    by_chapter = map_wrong_answers_to_chapters(wrong)
    print(f"  Mapped to {len(by_chapter)} chapter(s): {sorted(by_chapter.keys())}")
    return by_chapter


def get_personal_mistake_flashcards(tests_dir: Path, progress_file: Path, cache_file: Path = None,
                                    bank: list = None) -> dict[str, list[dict]]:
    """Maps mistakes to FLASH_DATA flashcard decks, keyed by subject.

    `bank` is the freshly parsed question bank; pass it so mistakes read out of
    old mock-exam PDFs are checked against the current answer key.
    """
    wrong = _gather_all_wrong_answers(tests_dir, progress_file, cache_file, bank=bank)
    wrong = resolve_wrong_answers(wrong, build_answer_lookup(cache_file, bank))
    by_key = map_wrong_answers_to_flashcards(wrong, load_explanations_file())
    total = sum(len(v) for v in by_key.values())
    print(f"  Mapped to {total} flashcard(s) across {len(by_key)} deck(s): {sorted(by_key.keys())}")
    nowhy = [c for v in by_key.values() for c in v if c.get("nowhy")]
    n_deg = sum(1 for v in by_key.values() for c in v if _DEGENERATE_ANSWER in c["a"])
    print(f"  Cards with a why: {total - len(nowhy)}/{total}"
          + (f" — {len(nowhy)} still need one in {_EXPLANATIONS_FILE}" if nowhy else ""))
    if n_deg:
        print(f"  ⚠ {n_deg} card(s) still have no correct answer captured")
    for v in by_key.values():
        for c in v:
            c.pop("nowhy", None)
    return by_key


if __name__ == "__main__":
    tests_dir     = Path(SCRIPT_DIR) / "../Formation Solicitor/Tests"
    progress_file = SCRIPT_DIR / "progress.json"
    result = get_personal_notes(tests_dir, progress_file)
    for ch, notes in sorted(result.items()):
        print(f"\nChapter {ch} ({len(notes)} mistakes):")
        for n in notes:
            print(f"  • {n[:120]}")

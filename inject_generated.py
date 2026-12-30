"""Add or refresh the "Generated" question source in SQE1_MockExam_Standalone.html.
usage: python3 inject_generated.py in.html generated_bank.json out.html
Every anchor must match exactly once, otherwise nothing is written."""
import sys, json, re
src, bank, dst = sys.argv[1:4]
h = open(src, encoding='utf-8').read()
q = json.load(open(bank, encoding='utf-8'))
js = 'const GENERATED_BANK = ' + json.dumps(q, ensure_ascii=False).replace('</script>', '<\\/script>') + ';'
if 'const GENERATED_BANK = ' in h:
    lines = h.split('\n')
    i = [k for k, l in enumerate(lines) if l.startswith('const GENERATED_BANK = ')]
    assert len(i) == 1
    lines[i[0]] = js
    h = '\n'.join(lines)
else:
    def rep(a, b):
        global h
        assert h.count(a) == 1, (h.count(a), a[:90])
        h = h.replace(a, b)
    rep('const REVISE_BANK = [', '// Based on the 2026 COLP manuals (29 Dec 2026). Weak chapters only.\n'
        '// Results stay in this browser (LS_GENERATED): never sent to progress.php, so they\n'
        '// do not count in the averages, the weak-spot ranking or the mistake flashcards.\n'
        + js + '\nconst REVISE_BANK = [')
    m = re.search(r'(      <div class="radio-option">\n        <input type="radio" name="qsource" id="s-revise2".*?</label>\n      </div>\n)', h, re.S)
    assert m
    h = h[:m.end()] + '''      <div class="radio-option">
        <input type="radio" name="qsource" id="s-gen" value="gen">
        <label for="s-gen">Generated: weak chapters
          <div class="sub">120 new questions, 10 for each of 12 weak chapters · explanations for every question · practice only, not counted in your averages</div>
        </label>
      </div>
''' + h[m.end():]
    rep("const SOURCE_LABEL = {", "const SOURCE_LABEL = { gen: 'Generated: weak chapters',")
    rep("  if (source === 'sra')     return SRA_BANK", "  if (source === 'gen')     return GENERATED_BANK.filter(q => q.paper === paper);\n  if (source === 'sra')     return SRA_BANK")
    rep("function selectQuestions(paper, totalQ, source, sitting) {\n", '''// ── Generated questions: own history, kept in this browser only ──
const LS_GENERATED = 'sqe1_generated_history';
function generatedStats() {
  const seen = {}, chap = {};
  lsGet(LS_GENERATED).forEach(s => (s.answers || []).forEach(a => {
    seen[a.id] = (seen[a.id] || 0) + 1;
    const c = chap[a.chapter] = chap[a.chapter] || { correct: 0, total: 0 };
    c.total++; if (a.ok) c.correct++;
  }));
  return { seen, chap };
}
function selectGenerated(paper, totalQ) {
  const { seen } = generatedStats();
  const pool = shuffle([...getPool(paper, 'gen', null)]);
  pool.sort((a, b) => (seen[a.id] || 0) - (seen[b.id] || 0));   // least seen first
  return attachShuffledOptions(shuffle(pool.slice(0, totalQ)));
}

function selectQuestions(paper, totalQ, source, sitting) {
  if (source === 'gen') return selectGenerated(paper, totalQ);
''')
    rep("  if (source !== 'bank') {\n    const pool", '''  if (source === 'gen') {
    const pool = getPool(paper, source, null);
    const { seen, chap } = generatedStats();
    const n = Math.min(totalQ, pool.length);
    const title = c => { const m = (typeof WS !== 'undefined' ? WS.MODULES : []).find(x => x.code === c); return c + (m ? ' ' + m.title : ''); };
    const chs = [...new Set(pool.map(q => q.chapter))];
    document.getElementById('bank-summary').innerHTML = chs.map(c =>
      `<div class="subject-row"><span>${title(c)}</span><span>${pool.filter(q => q.chapter === c).length} questions${chap[c] ? ' · ' + chap[c].correct + '/' + chap[c].total + ' right so far' : ''}</span></div>`).join('')
      + `<div class="subject-row"><span><strong>This sitting</strong></span><span><strong>${n} questions · ${fmtClock(Math.round(n * MIN_PER_Q) * 60)}</strong></span></div>`;
    banner.style.display = 'block';
    banner.textContent = `ℹ Practice questions based on the 2026 COLP manuals, not official SRA or COLP questions. ${pool.filter(q => !seen[q.id]).length} of ${pool.length} ${paper} questions not yet seen; those come first. Scores stay in this browser and do not count in your averages or weak spots.`;
    return;
  }

  if (source !== 'bank') {\n    const pool''')
    rep("  if (fixedMins != null) durationMinutes = fixedMins;", "  if (fixedMins != null) durationMinutes = fixedMins;\n  if (source === 'gen') durationMinutes = Math.round(qs.length * MIN_PER_Q);")
    rep("  saveSession(result);\n", '''  if (session.source === 'gen') {
    const hist = lsGet(LS_GENERATED);
    hist.push({ datetime: result.datetime, paper: result.paper, percentage: result.percentage,
      answers: qs.map((q, i) => ({ id: q.id, chapter: q.chapter, ok: session.answers[i] === q.correctShuffledIdx })) });
    lsSet(LS_GENERATED, hist);
  } else {
    saveSession(result);
  }
''')
    rep("(session.source === 'sra' ? ' — SRA Official'", "(session.source === 'gen' ? ' · Generated' : session.source === 'sra' ? ' — SRA Official'")
    rep("const src = saved.source === 'sra' ? ' · SRA Official'", "const src = saved.source === 'gen' ? ' · Generated'\n            : saved.source === 'sra' ? ' · SRA Official'")
    rep("`${correct} / ${qs.length} correct · ${pass?'Likely Pass':'Below Pass Mark'} (reference: 60%)`", "session.source === 'gen'\n      ? `${correct} / ${qs.length} correct · practice set, not a pass indicator`\n      : `${correct} / ${qs.length} correct · ${pass?'Likely Pass':'Below Pass Mark'} (reference: 60%)`")
open(dst, 'w', encoding='utf-8').write(h)
print('written', len(q), 'questions')

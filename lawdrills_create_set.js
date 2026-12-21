// Law Drills (Practice Works) set builder, used by the SQE1 daily update check.
// Before running, set: window.__LD = { name: '<set name>', paper: 'SQE 1 - FLK 1' | 'SQE 1 - FLK 2',
//                                    topics: ['<exact topic label>', ...] }
// Start on https://app.practice.works/practice/config?brand=lawdrills and run with
// javascript_tool (`await ` + this file). It opens the paper, Question Sets,
// New Question Set; names the set; clears every topic; ticks only the listed
// topics (exact labels from the topic tree); checks 20 multiple-choice
// questions at 1.8 min; then presses Create set. The page then moves to
// /practice/set/<id>: read the id from the tab URL. Never press Begin set.
// Returns 'CREATED', or 'STOP: <reason>' without creating anything.
(async () => {
  const P = window.__LD || {};
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const main = () => document.querySelector('main');
  const clickText = t => {
    const el = [...main().querySelectorAll('*')].find(e => e.children.length === 0 && e.textContent.trim() === t);
    if (!el) return false;
    (el.closest('button,a,[role=button],[role=radio],label') || el).click(); return true;
  };
  // Wait (up to 15 s) until test() holds; pages here render after load.
  const until = async test => { for (let i = 0; i < 60; i++) { try { if (test()) return true; } catch (e) {} await sleep(250); } return false; };
  if (!P.name || !P.paper || !(P.topics || []).length) return 'STOP: window.__LD not set';
  if (/\/login/.test(location.pathname)) return 'STOP: signed out';
  if (!await until(() => /Choose a paper|Change paper/.test(main().innerText))) return 'STOP: page not loaded';
  if (!/Change paper/.test(main().innerText)) {
    if (!clickText(P.paper)) return 'STOP: paper ' + P.paper + ' not found';
    await until(() => /Change paper/.test(main().innerText) && /Question Sets/.test(main().innerText));
  }
  const want = 'Functioning Legal Knowledge ' + (/2\s*$/.test(P.paper) ? '2' : '1');
  if (!main().innerText.includes(want)) return 'STOP: wrong paper open (press Change paper first)';
  if (!clickText('Question Sets')) return 'STOP: Question Sets not found';
  await until(() => /mode=sets/.test(location.search) && /Your Sets/.test(main().innerText));
  await sleep(1500);   // the list re-renders once more after the mode switch
  const findNew = () => [...main().querySelectorAll('button,a,[role=button]')].find(b => b.innerText.trim() === '+ New Question Set');
  const form = () => main().querySelector('input[placeholder="e.g. Tort revision"]');
  for (let t = 0; t < 3 && !form(); t++) {
    if (!await until(findNew)) return 'STOP: New Question Set not found';
    findNew().click();
    const w = Date.now(); while (!form() && Date.now() - w < 5000) await sleep(250);
  }
  if (!form()) return 'STOP: form did not open';
  await sleep(500);
  const ex = [...main().querySelectorAll('*')].filter(e => e.children.length === 0 && e.textContent.trim() === 'Expand all');
  if (ex.length) { (ex[ex.length - 1].closest('button,[role=button]') || ex[ex.length - 1]).click(); await sleep(1200); }
  const nameIn = main().querySelector('input[placeholder="e.g. Tort revision"]');
  if (!nameIn) return 'STOP: name field not found';
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(nameIn, P.name);
  nameIn.dispatchEvent(new Event('input', { bubbles: true })); nameIn.dispatchEvent(new Event('change', { bubbles: true }));
  const boxes = () => [...main().querySelectorAll('[role=checkbox]')];
  const on = c => c.getAttribute('aria-checked') === 'true';
  // Clear: untick checked boxes from the top until none is left.
  for (let k = 0; k < 400 && boxes().some(on); k++) { boxes().find(on).click(); await sleep(120); }
  if (boxes().some(on)) return 'STOP: could not clear topics';
  const missing = [];
  for (const t of P.topics) {
    const c = boxes().find(b => b.getAttribute('aria-label') === t);
    if (!c) { missing.push(t); continue; }
    if (!on(c)) { c.click(); await sleep(250); }
  }
  if (missing.length) return 'STOP: topic label not found: ' + missing.join(' | ');
  await sleep(500);
  const ticked = boxes().filter(on).map(b => b.getAttribute('aria-label'));
  const f = n => (main().querySelector('input[name=' + n + ']') || {}).value;
  if (f('name') !== P.name) return 'STOP: name not taken';
  if (f('count') !== '20' || f('perQMins') !== '1.8' || f('questionType') !== 'multichoice')
    return 'STOP: settings ' + [f('count'), f('perQMins'), f('questionType')].join('/');
  // A section heading ticks itself when all its topics are ticked (20 Dec 2026).
  // The form's subtopicIds holds only the topics, so if it has exactly the
  // requested count and every requested topic is ticked, any other ticked box
  // is such a heading and adds no questions.
  const ids = JSON.parse(f('subtopicIds') || '[]');
  if (ids.length !== P.topics.length || P.topics.some(t => !ticked.includes(t)))
    return 'STOP: topics ticked ' + ticked.join(' | ');
  if (P.dry) return 'DRY OK: ' + ticked.join(' | ');
  const cb = [...main().querySelectorAll('button')].find(b => b.innerText.trim() === 'Create set');
  if (!cb || cb.disabled) return 'STOP: Create set unavailable';
  cb.click();
  return 'CREATED';
})()

'use strict';
// 自作六法アプリ 本体。ビルド不要の素の JavaScript。
// 画面は URL の # 以降で切り替える（戻るボタンがそのまま使える）:
//   #/                     ホーム（検索窓・ブックマーク・法令一覧・オフライン保存）
//   #/law/<ID>             目次
//   #/law/<ID>/<条>[/<項>[/<号>]]  条文（項・号があればそこを色付けしてスクロール）
//   #/search/<語>/<範囲>    検索（範囲は all か 法令ID）
// 通達も法令と同じ形のデータで、「条」の代わりに通達番号（例 19の2-1）を使う。

const $ = (s, el = document) => el.querySelector(s);
const main = $('#main');
const DATA_CACHE = 'roppou-data';
const BM_KEY = 'roppou.bookmarks';
const LINK = /\u0001([^\u0002]*)\u0002([^\u0003]*)\u0003/g;
const state = { index: null, laws: new Map(), loading: new Map(), tmap: null };

// ---------- 小さな道具 ----------
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const href = (id, art, para, item) => `#/law/${id}/${encodeURIComponent(art)}` + (para ? `/${para}` + (item ? `/${item}` : '') : '');
const isTs = (m) => m && m.kind === 'tsutatsu';
const isCase = (m) => m && m.kind === 'case';
const isDoc = (m) => isTs(m) || isCase(m); // 法令以外（通達・判例・裁決）
const plain = (t) => (t || '').replace(LINK, '$2');
const today = () => new Date().toISOString().slice(0, 10);

function setBar(title, showBack = true) {
  $('#title').textContent = title;
  $('#back').style.visibility = showBack ? 'visible' : 'hidden';
  document.title = title === '六法' ? '六法' : `${title} - 六法`;
}
$('#back').addEventListener('click', () => (history.length > 1 ? history.back() : (location.hash = '#/')));

// 検索語に色を付ける（esc 済みの文字に対して使う）
function mark(html, terms) {
  if (!terms || !terms.length) return html;
  const re = new RegExp(terms.map((t) => esc(t).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|'), 'g');
  return html.replace(re, (m) => `<mark>${m}</mark>`);
}

// 本文中のリンク印をリンクに変える
function renderText(t, terms) {
  if (!t) return '';
  let out = '';
  let last = 0;
  for (const m of t.matchAll(LINK)) {
    out += mark(esc(t.slice(last, m.index)), terms);
    const [id, art, para, item] = m[1].split('|');
    out += `<a class="ref" href="${href(id, art, para, item)}">${mark(esc(m[2]), terms)}</a>`;
    last = m.index + m[0].length;
  }
  return out + mark(esc(t.slice(last)), terms);
}

// ---------- データ ----------
async function loadIndex() {
  if (!state.index) {
    const r = await fetch('data/index.json', { cache: 'no-cache' });
    if (!r.ok) throw new Error(r.status === 503 ? 'オフラインで、一覧の控えがありません' : `一覧 ${r.status}`);
    state.index = await r.json();
  }
  return state.index;
}
const meta = (id) => state.index.find((x) => x.id === id);
const dataUrl = (m) => `data/${m.id}.json?v=${m.v || m.fetched}`; // v は中身から作る版。中身が変わると別の URL になる

function loadLaw(id) {
  if (state.laws.has(id)) return Promise.resolve(state.laws.get(id));
  if (state.loading.has(id)) return state.loading.get(id);
  const m = meta(id);
  if (!m) return Promise.reject(new Error('この法令は収録していません'));
  const p = fetch(dataUrl(m))
    .then((r) => { if (!r.ok) throw new Error(`${m.title} ${r.status}`); return r.json(); })
    .then((law) => { prepare(law); state.laws.set(id, law); state.loading.delete(id); return law; })
    .catch((e) => { state.loading.delete(id); throw e; });
  state.loading.set(id, p);
  return p;
}

// 法令の条 → 関係する通達（tsutatsu_map.json）。通達の取得日が変わると別の URL になる
async function loadTmap() {
  if (state.tmap) return state.tmap;
  const ts = state.index.filter(isDoc);
  if (!ts.length) return (state.tmap = {});
  const v = state.index[0].mapv || ts.map((m) => m.fetched).sort().pop();
  try {
    const r = await fetch(tmapUrl());
    state.tmap = r.ok ? await r.json() : {};
  } catch { state.tmap = {}; }
  return state.tmap;
}
const tmapUrl = () => `data/tsutatsu_map.json?v=${state.index[0].mapv || state.index.filter(isDoc).map((m) => m.fetched).sort().pop()}`;

// 条ごとの行の範囲と、属する編・章・節を前もって作る
function prepare(law) {
  law.arts = [];
  const stack = [];
  law.rows.forEach((r, i) => {
    const [k, art, , , label, caption, , level] = r;
    if (k === 'h') {
      while (stack.length && stack[stack.length - 1].level >= level) stack.pop();
      stack.push({ level, label });
    } else if (k === 'a') {
      if (law.arts.length) law.arts[law.arts.length - 1].end = i;
      law.arts.push({ art, row: i, label, caption, crumbs: stack.map((h) => h.label) });
    }
  });
  if (law.arts.length) law.arts[law.arts.length - 1].end = law.rows.length;
  law.artIndex = new Map(law.arts.map((a, i) => [a.art, i]));
  law.plain = [];
}

// ---------- ブックマーク ----------
const getBm = () => { try { return JSON.parse(localStorage.getItem(BM_KEY)) || []; } catch { return []; } };
const setBm = (b) => localStorage.setItem(BM_KEY, JSON.stringify(b));
const isBm = (id, art) => getBm().some((b) => b.id === id && b.art === art);
function toggleBm(law, a) {
  const b = getBm();
  const i = b.findIndex((x) => x.id === law.id && x.art === a.art);
  if (i >= 0) b.splice(i, 1);
  else b.unshift({ id: law.id, title: law.title, art: a.art, label: a.label, caption: a.caption, added: today() });
  setBm(b);
  return i < 0;
}
function exportBm() {
  const blob = new Blob([JSON.stringify(getBm(), null, 1)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `roppou-bookmarks-${today()}.json`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
async function importBm(file) {
  const incoming = JSON.parse(await file.text());
  if (!Array.isArray(incoming)) throw new Error('形式が違います');
  const b = getBm();
  let added = 0;
  for (const x of incoming) {
    if (x && x.id && x.art && !b.some((y) => y.id === x.id && y.art === x.art)) { b.push(x); added++; }
  }
  setBm(b);
  return added;
}

// ---------- オフライン保存 ----------
async function savedCount() {
  if (!('caches' in window)) return null;
  const c = await caches.open(DATA_CACHE);
  const keys = new Set((await c.keys()).map((r) => new URL(r.url).pathname + new URL(r.url).search));
  const base = new URL('.', location.href).pathname;
  return state.index.filter((m) => keys.has(base + dataUrl(m))).length;
}
async function saveAll(btn, status) {
  btn.disabled = true;
  await fetch('data/index.json', { cache: 'no-cache' }); // 一覧も控えに入れる（オフラインで起動するため）
  let n = 0;
  for (const m of state.index) {
    status.textContent = `保存中… ${n}/${state.index.length}（${m.title}）`;
    await fetch(dataUrl(m));
    n++;
  }
  if (state.index.some(isDoc)) await fetch(tmapUrl()).catch(() => {});
  await pruneOld();
  status.textContent = `保存済み ${await savedCount()}/${state.index.length}。電波がなくても読めます。`;
  btn.disabled = false;
}
// 改正で新しい版を取ったら、古い版を消す
async function pruneOld() {
  if (!('caches' in window)) return;
  const c = await caches.open(DATA_CACHE);
  const keep = new Set(state.index.map((m) => new URL(dataUrl(m), location.href).href));
  if (state.index.some(isDoc)) keep.add(new URL(tmapUrl(), location.href).href);
  for (const req of await c.keys()) {
    if (/\/data\/[^/]+\.json\?v=/.test(req.url) && !keep.has(req.url)) await c.delete(req);
  }
}

// ---------- 画面: ホーム ----------
async function showHome() {
  setBar('六法', false);
  const groups = [];
  for (const m of state.index) {
    let g = groups.find((x) => x.name === m.group);
    if (!g) groups.push((g = { name: m.group, laws: [] }));
    g.laws.push(m);
  }
  const bm = getBm();
  main.innerHTML = `
    <form class="search" id="f"><input id="q" type="search" placeholder="法令・通達・判例から検索" enterkeyhint="search"><button class="btn primary">検索</button></form>
    <h2>ブックマーク</h2>
    ${bm.length ? `<ul class="list" id="bm">${bm.map((b, i) => `
      <li><a href="${href(b.id, b.art)}">${esc(b.title)} ${esc(b.label)}<span class="sub">${esc(b.caption)}</span></a>
      <button class="x" data-i="${i}" aria-label="外す">×</button></li>`).join('')}</ul>`
      : '<p class="muted">条文の画面の ☆ で登録できます。</p>'}
    ${groups.map((g) => `<h2>${esc(g.name)}</h2><ul class="list">${g.laws.map((m) => `
      <li><a href="#/law/${m.id}" class="${isTs(m) ? 'ts' : ''}">${esc(m.title)}<span class="sub">${isDoc(m) ? `${isTs(m) ? '通達' : '要旨'}・取得日 ${esc(m.fetched)}` : `施行日 ${esc(m.enf)}`}</span></a></li>`).join('')}</ul>`).join('')}
    <h2>オフライン</h2>
    <div class="row"><button class="btn" id="save">全部を端末に保存（約${Math.round(state.index.reduce((s, m) => s + m.size, 0) / 1048576)}MB）</button></div>
    <p class="muted" id="savestat"></p>
    <h2>ブックマークの控え</h2>
    <div class="row"><button class="btn" id="exp">書き出す</button><label class="btn">読み込む<input type="file" id="imp" accept="application/json,.json" hidden></label></div>
    <p class="muted" id="impstat"></p>
    <p class="meta">出典：法令は e-Gov法令検索（デジタル庁）。データ取得日 ${esc(state.index[0]?.fetched)}。附則・別表は未収録。<br>
    通達は国税庁ホームページ（<a href="https://www.nta.go.jp/law/tsutatsu/menu.htm" target="_blank" rel="noopener">法令解釈通達</a>）を加工して作成。<br>
    裁決は国税不服審判所ホームページ（<a href="https://www.kfs.go.jp/service/MP/index.html" target="_blank" rel="noopener">公表裁決事例要旨</a>）、判例は<a href="https://www.courts.go.jp/hanrei/search2/index.html" target="_blank" rel="noopener">裁判所ウェブサイト</a>の要旨を加工して作成。全文は各事例の原文リンクから。<br>
    このアプリは参考用です。最終確認は <a href="https://laws.e-gov.go.jp/" target="_blank" rel="noopener">e-Gov法令検索</a> の原文で行ってください。</p>`;
  $('#f').addEventListener('submit', (e) => {
    e.preventDefault();
    const q = $('#q').value.trim();
    if (q) location.hash = `#/search/${encodeURIComponent(q)}/all`;
  });
  $('#bm')?.addEventListener('click', (e) => {
    const i = e.target.dataset?.i;
    if (i === undefined) return;
    const b = getBm(); b.splice(Number(i), 1); setBm(b); showHome();
  });
  const stat = $('#savestat');
  const n = await savedCount().catch(() => null);
  stat.textContent = n === null ? 'この環境では保存できません。' : `保存済み ${n}/${state.index.length}`;
  $('#save').addEventListener('click', () => saveAll($('#save'), stat).catch((e) => (stat.textContent = `保存に失敗：${e.message}`)));
  $('#exp').addEventListener('click', exportBm);
  $('#imp').addEventListener('change', async (e) => {
    try { $('#impstat').textContent = `${await importBm(e.target.files[0])} 件を追加しました。`; showHome(); }
    catch (err) { $('#impstat').textContent = `読み込めませんでした：${err.message}`; }
  });
}

// ---------- 画面: 目次 ----------
// 「19の2」「19-2」「19条の2」→ '19_2'
function parseArtNo(s) {
  const z = s.replace(/[０-９]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xFEE0));
  const nums = z.match(/\d+/g);
  return nums ? nums.join('_') : null;
}

// 通達番号の入力（「19の2－1」「１９の２ー１」「19-2-1」）から番号を探す
function findTsNo(law, s) {
  const n = (x) => x.normalize('NFKC').replace(/[\s　]/g, '').replace(/[－ー―‐−]/g, '-').replace(/の/g, '-');
  const q = n(s);
  if (!q) return null;
  const hit = law.arts.find((a) => n(a.art.split('#')[0]) === q) || law.arts.find((a) => n(a.art).startsWith(q));
  return hit ? hit.art : null;
}

async function showToc(id) {
  const m = meta(id);
  setBar(m ? m.title : '目次');
  main.innerHTML = '<p class="muted">読み込み中…</p>';
  const law = await loadLaw(id);
  const parts = [];
  for (const r of law.rows) {
    if (r[0] === 'h') parts.push(`<div class="h l${r[7]}">${esc(r[4])}</div>`);
    else if (r[0] === 'a') parts.push(`<a class="art" href="${href(id, r[1])}">${esc(r[4])} <span class="cap">${esc(r[5])}</span></a>`);
  }
  const ts = isDoc(law);
  const cs = isCase(law);
  main.innerHTML = `
    ${cs ? '' : `<form class="jumpbox" id="j"><input class="jump" id="jn" inputmode="text" placeholder="${ts ? '通達番号へ移動（例：19の2-1）' : '条番号へ移動（例：19の2）'}"><button class="btn">移動</button></form>`}
    <div class="row"><a class="btn" href="#/search//${id}">${cs ? 'この中を検索' : ts ? 'この通達内を検索' : 'この法令内を検索'}</a></div>
    <p class="muted">${ts ? `${cs ? '要旨' : '国税庁 法令解釈通達'}・取得日 ${esc(law.fetched)}・${law.arts.length}件・<a href="${esc(law.src)}" target="_blank" rel="noopener">原文</a>`
      : `${esc(law.num)}・施行日 ${esc(law.enf)}・${law.arts.length}条`}</p>
    <div class="toc">${parts.join('')}</div>`;
  $('#j')?.addEventListener('submit', (e) => {
    e.preventDefault();
    const a = ts ? findTsNo(law, $('#jn').value) : parseArtNo($('#jn').value);
    if (a && law.artIndex.has(a)) location.hash = href(id, a);
    else $('#jn').value = '', $('#jn').placeholder = 'その条は見つかりません';
  });
}

// ---------- 画面: 条文 ----------
async function showArticle(id, art, para, item) {
  const m = meta(id);
  setBar(m ? m.title : '条文');
  const law = await loadLaw(id);
  const idx = law.artIndex.get(art);
  if (idx === undefined) {
    main.innerHTML = `<p>${esc(law.title)}にこの条は見つかりません（附則の条か、条番号の読み違いの可能性があります）。</p><p><a href="#/law/${id}">目次へ</a></p>`;
    return;
  }
  const a = law.arts[idx];
  const body = [];
  for (const r of law.rows.slice(a.row + 1, a.end)) {
    const [k, , p, it, label, caption, text, level] = r;
    if (k === 'p') {
      body.push(`<div class="para" id="p-${p}"><span class="num">${esc(label)}</span>${caption ? `<span class="pcap">${esc(caption)}</span>` : ''}${renderText(text)}</div>`);
    } else if (k === 'i') {
      body.push(`<div class="item" id="i-${p}-${it}"><span class="num">${esc(label)}</span>${renderText(text)}</div>`);
    } else if (k === 's') {
      body.push(`<div class="sub lv${level}"><span class="num">${esc(label)}</span>${renderText(text)}</div>`);
    } else if (k === 't') {
      let cells = [];
      try { cells = JSON.parse(text); } catch { /* 壊れた表は飛ばす */ }
      body.push(`<div class="tbl"><table>${cells.map((row) => `<tr>${row.map((c) => `<td>${esc(c).replace(/\n/g, '<br>')}</td>`).join('')}</tr>`).join('')}</table></div>`);
    } else if (k === 'n') {
      const src = r[8] || `https://laws.e-gov.go.jp/law/${id}`;
      if (isCase(law)) body.push(`<div class="note"><a href="${esc(src)}" target="_blank" rel="noopener">${esc(label)}を開く</a></div>`);
      else body.push(`<div class="note">（ここに${esc(label)}があります。<a href="${esc(src)}" target="_blank" rel="noopener">原文で確認</a>）</div>`);
    }
  }
  const prev = law.arts[idx - 1];
  const next = law.arts[idx + 1];
  main.innerHTML = `
    <div class="crumbs"><a href="#/law/${id}">${esc(law.title)}</a>${a.crumbs.map((c) => ' › ' + esc(c)).join('')}</div>
    <div class="arthead"><h3>${esc(a.label)}<span class="cap">${esc(a.caption)}</span></h3>
      <button class="star ${isBm(id, art) ? 'on' : ''}" id="star" aria-label="ブックマーク">${isBm(id, art) ? '★' : '☆'}</button></div>
    <div class="law">${body.join('')}</div>
    <nav class="artnav">
      <a class="${prev ? '' : 'disabled'}" href="${prev ? href(id, prev.art) : '#'}">‹ ${prev ? esc(prev.label) : ''}</a>
      <a href="#/law/${id}">目次</a>
      <a class="${next ? '' : 'disabled'}" href="${next ? href(id, next.art) : '#'}">${next ? esc(next.label) : ''} ›</a>
    </nav>
    <div id="related"></div>
    ${isCase(law) ? `<p class="meta">出典：${law.id === 'C-hanrei' ? '裁判所ウェブサイト' : '国税不服審判所ホームページ'}（<a href="${esc(law.rows[a.row][8] || law.src)}" target="_blank" rel="noopener">${law.id === 'C-hanrei' ? 'この判例の詳細' : 'この裁決の原文'}</a>）を加工して作成。データ取得日 ${esc(law.fetched)}<br>
    要旨は参考用。判断の前提となった事実や改正前の条文かどうかは、原文で確認してください。</p>`
    : isTs(law) ? `<p class="meta">出典：国税庁ホームページ（<a href="${esc(law.rows[a.row][8] || law.src)}" target="_blank" rel="noopener">この通達の原文</a>）を加工して作成。データ取得日 ${esc(law.fetched)}<br>
    参考用。最終確認は国税庁ホームページの原文で。</p>`
    : `<p class="meta">${esc(law.num)}・施行日 ${esc(law.enf)}・データ取得日 ${esc(law.fetched)}<br>
    参考用。最終確認は <a href="https://laws.e-gov.go.jp/law/${id}" target="_blank" rel="noopener">e-Gov法令検索の原文</a> で。</p>`}`;
  if (!isDoc(law)) showRelated(id, art);
  $('#star').addEventListener('click', (e) => {
    const on = toggleBm(law, a);
    e.target.classList.toggle('on', on);
    e.target.textContent = on ? '★' : '☆';
  });
  const target = (para && item && document.getElementById(`i-${para}-${item}`)) || (para && document.getElementById(`p-${para}`));
  if (target) {
    target.classList.add('target');
    target.scrollIntoView({ block: 'center' });
    setTimeout(() => target.classList.remove('target'), 2500);
  } else {
    window.scrollTo(0, 0);
  }
}

// 条文の下に「関係する通達」を出す（通達番号の頭が条番号のもの）
async function showRelated(id, art) {
  const list = ((await loadTmap())[id] || {})[art];
  const box = $('#related');
  if (!list || !box) return;
  const names = Object.fromEntries(state.index.filter(isDoc).map((m) => [m.id, m.title]));
  const ts = list.filter(([tid]) => !tid.startsWith('C-'));
  const cs = list.filter(([tid]) => tid.startsWith('C-'));
  // 件数が多い条（措置法69条の4など）は畳んでおく
  const block = (title, items, caseStyle) => items.length ? `<details class="rel" ${items.length <= 8 ? 'open' : ''}><summary>${title}（${items.length}件）</summary><ul class="list rel">${items.map(([tid, key, label, cap]) =>
    caseStyle
      ? `<li><a href="${href(tid, key)}">${esc(cap)}<span class="sub">${esc(label)}${tid === 'C-hanrei' ? '' : '・審判所'}</span></a></li>`
      : `<li><a href="${href(tid, key)}">${esc(label)} ${esc(cap)}<span class="sub">${esc(names[tid] || '')}</span></a></li>`).join('')}</ul></details>` : '';
  box.innerHTML = block('関係する通達', ts, false) + block('関係する判例・裁決', cs, true);
}

// ---------- 画面: 検索 ----------
const KIND_LABEL = { p: '項', i: '号', s: '号' };
function whereLabel(law, r) {
  const a = law.arts[law.artIndex.get(r[1])];
  let s = a ? a.label : '';
  if (isDoc(law)) return s + (isCase(law) && law.arts[law.artIndex.get(r[1])]?.caption ? ' ' + law.arts[law.artIndex.get(r[1])].caption.slice(0, 30) : '');
  if (r[2] && r[2] !== '1') s += `第${r[2]}項`;
  if (r[3]) s += `第${r[3].replace(/_/g, 'の')}号`;
  return s;
}

async function showSearch(q, scope) {
  setBar('検索');
  scope = scope || 'all';
  main.innerHTML = `
    <form class="search" id="f"><input id="q" type="search" value="${esc(q)}" placeholder="語句（空白で区切ると両方を含む）" enterkeyhint="search"></form>
    <form class="search"><select id="scope"><option value="all">すべて</option>${state.index.map((m) => `<option value="${m.id}" ${m.id === scope ? 'selected' : ''}>${esc(m.title)}</option>`).join('')}</select>
    <button class="btn primary" id="go">検索</button></form>
    <div id="res"></div>`;
  const submit = (e) => {
    e.preventDefault();
    const nq = $('#q').value.trim();
    location.hash = `#/search/${encodeURIComponent(nq)}/${$('#scope').value}`;
  };
  $('#f').addEventListener('submit', submit);
  $('#go').addEventListener('click', submit);
  if (!q) { $('#q').focus(); return; }

  const res = $('#res');
  const targets = scope === 'all' ? state.index : state.index.filter((m) => m.id === scope);
  let done = 0;
  res.innerHTML = '<p class="muted">法令を読み込み中…</p>';
  const laws = await Promise.all(targets.map((m) => loadLaw(m.id).then((l) => {
    done++;
    res.innerHTML = `<p class="muted">法令を読み込み中… ${done}/${targets.length}</p>`;
    return l;
  })));

  const terms = q.split(/[\s\u3000]+/).filter(Boolean);
  const LIMIT = 500;
  let total = 0;
  const out = [];
  const t0 = performance.now();
  for (const law of laws) {
    const hits = [];
    law.rows.forEach((r, i) => {
      if (!r[6] || r[0] === 'a' || r[0] === 'h') return;
      const s = law.plain[i] ?? (law.plain[i] = plain(r[6]));
      if (terms.every((t) => s.includes(t))) hits.push([r, s]);
    });
    total += hits.length;
    if (!hits.length) continue;
    out.push(`<div class="lawgroup">${esc(law.title)}（${hits.length}件）</div>`);
    for (const [r, s] of hits.slice(0, Math.max(0, LIMIT - (total - hits.length)))) {
      const at = s.indexOf(terms[0]);
      const from = Math.max(0, at - 30);
      const snip = (from > 0 ? '…' : '') + s.slice(from, at + 70) + (at + 70 < s.length ? '…' : '');
      out.push(`<a class="hit" href="${href(law.id, r[1], r[2], r[3])}"><span class="where">${esc(whereLabel(law, r))}</span><div class="snip">${mark(esc(snip), terms)}</div></a>`);
    }
  }
  const ms = Math.round(performance.now() - t0);
  res.innerHTML = `<p class="muted">${total}件${total > LIMIT ? `（先頭${LIMIT}件を表示）` : ''}・${ms}ミリ秒</p>` + (out.join('') || '<p>見つかりませんでした。</p>');
}

// ---------- 画面の切り替え ----------
async function route() {
  const parts = location.hash.replace(/^#\/?/, '').split('/').map((s) => decodeURIComponent(s));
  try {
    await loadIndex();
    if (parts[0] === 'law' && parts[2]) await showArticle(parts[1], parts[2], parts[3], parts[4]);
    else if (parts[0] === 'law' && parts[1]) await showToc(parts[1]);
    else if (parts[0] === 'search') await showSearch(parts[1] || '', parts[2]);
    else await showHome();
  } catch (e) {
    main.innerHTML = `<p class="err">読み込めませんでした（${esc(e.message || e)}）。</p><p class="muted">一度電波のある所で開いて「全法令を端末に保存」をすると、以後はオフラインでも読めます。</p>`;
  }
}
window.addEventListener('hashchange', route);
route();

if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('sw.js').catch(() => {});
}

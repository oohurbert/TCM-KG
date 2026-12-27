/* 中医智能查询 · 前端交互（无框架，纯 JS） */
'use strict';

const INDIRECT_BUDGET = 20;
const S = { terms: [], dict: null, cy: null, expanded: new Set(), seed: new Set(), focusSet: null, hiddenTypes: new Set(['Aftercare', 'Reaction', 'Contraindication']) };

const COLOR = {
  Symptom: '#2f6f8f', SymptomQualifier: '#79a7c3', Location: '#4a7c59', Nature: '#b06a2c',
  Syndrome: '#b3352c', Disease: '#7a5c3e', Pathogenesis: '#c98b6b', Formula: '#6a4c93', Herb: '#2f8f6f',
  Clause: '#8d8579', Alias: '#a8a29a', Disease: '#8a6d3b', Decoction: '#8a7b62',
  Aftercare: '#8a7b62', Reaction: '#a86a4f', Contraindication: '#a86a4f',
  Pulse: '#7a5c8f', Tongue: '#a8557a', TongueArea: '#c08fa8',
};
const SIZE = {
  Syndrome: 38, Disease: 18, Formula: 30, Symptom: 26, Herb: 18, Clause: 16, Pathogenesis: 15,
  Location: 17, Nature: 17, SymptomQualifier: 12, Alias: 12, Disease: 18,
  Decoction: 15, Aftercare: 14, Reaction: 14, Contraindication: 14,
  Pulse: 17, Tongue: 15, TongueArea: 12,
};
/* 边按「一条主链 + 五类辅助」分 8 组配色：
   主链 = 症状→证候→方→药，只有这三段带箭头；其余辅助边无箭头，减少视觉噪音。 */
const EDGE_GROUPS = {
  evidence: { name: '症状→证候', color: '#3B5BDB', w: 1.6, arrow: 'fwd' },
  treats:   { name: '证→方',     color: '#E8590C', w: 2.2, arrow: 'rev' },
  compose:  { name: '方→药',     color: '#2B8A3E', w: 1.4, arrow: 'fwd' },
  patho:    { name: '病机病位病性', color: '#868E96', w: 1.1, arrow: 'none', line: 'dashed' },
  tonguemai:{ name: '舌脉',      color: '#7048E8', w: 1.1, arrow: 'none' },
  clause:   { name: '条文文献',   color: '#A98467', w: 1.0, arrow: 'none', line: 'dotted' },
  note:     { name: '方剂附注',   color: '#495057', w: 1.0, arrow: 'none' },
  source:   { name: '方→出处条文', color: '#A98467', w: 1.2, arrow: 'rev', line: 'dotted' },
  disease:  { name: '病→证',     color: '#7A5C3E', w: 1.6, arrow: 'rev' },
  subst:    { name: '今用代用',   color: '#C2255C', w: 1.4, arrow: 'fwd', line: 'dashed' },
  subst_no: { name: '禁用勿代',   color: '#D6336C', w: 1.6, arrow: 'fwd' },
  belong:   { name: '归属同义',   color: '#0C8599', w: 1.2, arrow: 'none', line: 'dashed' },
  other:    { name: '其他',      color: '#CED4DA', w: 1.0, arrow: 'none' },
};
const REL_GROUP = {
  EVIDENCE: 'evidence',
  TREATS: 'treats',
  CONTAINS: 'compose', TB_HERB: 'compose', F_PREP: 'compose', PAOZHI: 'compose',
  MANIFESTS: 'patho', P_LOC: 'patho', P_NAT: 'patho', D_MANIFESTS: 'patho',
  S_LOC: 'patho', S_NAT: 'patho', Q_NAT: 'patho',
  HAS_PULSE: 'tonguemai', HAS_TONGUE: 'tonguemai', PU_NAT: 'tonguemai', PU_LOC: 'tonguemai',
  T_NAT: 'tonguemai', T_LOC: 'tonguemai', T_HAS: 'tonguemai', T_AREA: 'tonguemai',
  TA_LOC: 'tonguemai', PART_LOC: 'tonguemai', MENTIONS_PULSE: 'tonguemai', MENTIONS_TONGUE: 'tonguemai',
  PRESCRIBES: 'source', APPEARS_IN: 'clause', IN_CHAPTER: 'clause', IN_BOOK: 'clause',
  HAS_DECOCTION: 'note', F_AFTERCARE: 'note', F_REACTION: 'note', CONTRA: 'note',
  SYN_IS_A: 'belong', IN_DISEASE: 'disease', IND_D: 'belong', H_MERIDIAN: 'belong',
  PART_OF: 'belong', RELATES_TO: 'belong', HERB_SAME_AS: 'belong',
  SUBSTITUTE: 'subst',
};

const BUILD = 'P13.4';
// 自动取景的下限：由"最小字号"反推，节点标签基准 11px，低于 10px 就不再缩
const BASE_FONT = 11;   // 节点标签字号（与 style 里 node 的 font-size 一致）
const MIN_FONT = 10;    // 允许的最小可读字号
const MIN_ZOOM = MIN_FONT / BASE_FONT;
const MAX_AUTO_ZOOM = 1.35;
let _clampHinted = false;

/* 取景：优先"字号可读"，装不下就停在最小缩放（不缩成芝麻），由用户平移 */
function fitNice(cy, pad = 60, opts = {}) {
  if (!cy || !cy.elements().length) return false;
  // 只按"看得见的"元素取景：隐藏的类型（服用法/修饰等）display:none，但仍会被算进 bbox，会把画面顶偏
  const vis = cy.elements().filter(e => e.visible());
  const bb = (vis.length ? vis : cy.elements()).boundingBox();
  const zx = (cy.width() - 2 * pad) / Math.max(1, bb.w);
  const zy = (cy.height() - 2 * pad) / Math.max(1, bb.h);
  let z = Math.min(zx, zy, MAX_AUTO_ZOOM);
  let clamped = false;
  if (!opts.allowSmall && z < MIN_ZOOM) { z = MIN_ZOOM; clamped = true; }
  cy.zoom(z);
  (vis.length ? cy.center(vis) : cy.center());
  const tag = $('zoomTag');
  if (tag) {
    tag.hidden = !clamped;
    if (clamped) tag.textContent = `字号优先 · 未缩全图（${Math.round(MIN_FONT)}px 为下限，拖动看四周）`;
  }
  if (clamped && !opts.quiet && !_clampHinted) {
    _clampHinted = true;
    toast('图太大，已按最小字号显示（不缩全图）；拖动画布看四周，或点「适应」看整体');
  }
  return clamped;
}

const PROP_CN = {
  name: '名称', body_part: '部位', latin: '拉丁名', bcao_grade: '三品', toxicity: '毒性',
  primary_clause_uid: '主条文', primary_text: '条文摘要', herb_count: '药味数', category: '归类',
  system: '轨', source: '来源', std_code: '标准代码', book: '底本', chapter_no: '篇', no: '条序', text: '原文', note: '备注',
  dimension: '维度', value: '值', grp: '分组', water: '用水', fire: '火候', duration: '煎煮时长',
  yield: '取汁', dose_each: '每服量', temp: '服时温度', action: '动作', detail: '细则',
  standard: '效验标准', caution: '注意', kind: '类别', manifest: '表现', mechanism: '机理',
  handling: '处置', level: '层级', provider: '录入来源', edition: '版本', seq: '次序',
  flavor: '味', nature: '性', meridian: '归经', efficacy: '功效',
  raw: '方后注原文', source_text: '出处', source_type: '录入依据',
  bc_part: '本经·部', bc_seq: '本经序号', indication: '本经主治', bc_text: '本经原文', bc_source: '原文出处',
  position: '脉位', rate: '至数', force: '脉力', body: '脉体', tension: '张力',
  fluency: '流利度', rhythm: '脉律', feature: '体象', alias: '别名', quote: '原文',
  axis: '观察轴', area: '部位', zang: '候脏腑', jiao: '三焦', weight: '权重',
  tkind: '类型', tparent: '所属正方', tbook: '出处', tsec: '章节', comp_raw: '教材组成原文',
  usage: '用法', mechanism: '证治机理', analysis: '方解', features: '配伍特点',
  application: '运用', differentiation: '鉴别', song: '方歌', cases: '医案举例',
  quotes: '方论选录', syndrome_text: '主治证名（教材）', dose_raw: '剂量原文', dose_g: '折算',
  name_raw: '原文药名', prep: '炮制', aliases: '别名',
  overview: '概述', cause: '病因', pathogenesis: '病机', location_text: '病位',
  path_factor: '病理因素', principle: '治则',
  manifestations: '临床表现', mechanism_text: '证机概要', treatment: '治法',
};

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

function toast(msg, ms = 2200) {
  const t = $('toast');
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { t.hidden = true; }, ms);
}

async function api(path, params) {
  const qs = params ? '?' + new URLSearchParams(params).toString() : '';
  const r = await fetch(path + qs);
  const j = await r.json().catch(() => ({ error: '返回不是 JSON' }));
  if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status));
  return j;
}

/* ============================================================ 词典与快选 */
async function boot() {
  try {
    const d = await api('/api/bootstrap');
    S.dict = d;
    renderStats(d.stats);
    renderQuick();
    renderChips();
  } catch (e) {
    $('results').innerHTML = `<div class="missed">连不上本地服务：${esc(e.message)}<br>请确认 serve.py 窗口还开着。</div>`;
  }
}

function renderStats(st) {
  const L = st.labels || {};
  const parts = [
    ['症状', L.Symptom], ['方', L.Formula], ['药', L.Herb], ['证候', L.Syndrome],
    ['病机原子', L.Pathogenesis], ['病位', L.Location], ['病性', L.Nature], ['条文', L.Clause],
    ['脉象', L.Pulse], ['舌象', L.Tongue],
  ].filter(x => x[1] != null).map(([k, v]) => `${k} <b>${v}</b>`);
  $('stats').innerHTML = parts.join('');
}

function groupSymptoms() {
  const groups = {};
  for (const s of S.dict.symptoms) {
    const g = (s.loci && s.loci.length) ? s.loci[0] : '未定位';
    (groups[g] = groups[g] || []).push(s);
  }
  return groups;
}

function renderQuick() {
  const box = $('quick');
  let html = '';

  const dims = {};
  for (const q of S.dict.qualifiers) (dims[q.dimension] = dims[q.dimension] || []).push(q);
  html += `<div class="qgroup"><div class="gt">修饰（先选症状）</div><div class="tags">`;
  for (const [dim, arr] of Object.entries(dims)) {
    for (const q of arr) {
      html += `<span class="tag-q" data-qual="${esc(q.value)}" title="${esc(dim)}：${esc(q.value)}">${esc(q.value)}</span>`;
    }
  }
  html += `</div></div>`;

  const pulses = S.dict.pulses || [], tongues = S.dict.tongues || [];
  if (pulses.length || tongues.length) {
    html += `<div class="qgroup"><div class="gt">舌脉（可与症状同选）</div><div class="tags">`;
    for (const p of pulses) html += `<span class="tag-s tag-pu" data-sym="${esc(p.name)}" title="${esc(p.feature || '')}">${esc(p.name)}</span>`;
    html += `<span class="tag-more" id="moreTg">舌象 ${tongues.length} ▾</span>`;
    html += `</div><div class="tags tg-more" id="tgMore" hidden>`;
    for (const tg of tongues) html += `<span class="tag-s tag-tg" data-sym="${esc(tg.name)}" title="${esc(tg.axis || '')}">${esc(tg.name)}</span>`;
    html += `</div></div>`;
  }

  const groups = groupSymptoms();
  const order = ['肺', '脾', '胃', '心', '肝', '肾', '胆', '大肠', '小肠', '膀胱', '咽喉', '头面', '未定位'];
  const keys = Object.keys(groups).sort((a, b) => {
    const ia = order.indexOf(a), ib = order.indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
  });
  for (const k of keys) {
    html += `<div class="qgroup"><div class="gt">${esc(k)}</div><div class="tags">`;
    for (const s of groups[k]) {
      html += `<span class="tag-s" data-sym="${esc(s.name)}" title="${esc(s.name)}${s.aliases.length ? ' · 别名 ' + esc(s.aliases.join('/')) : ''}">${esc(s.name)}</span>`;
    }
    html += `</div></div>`;
  }
  box.innerHTML = html;

  box.querySelectorAll('.tag-s').forEach(el => el.onclick = () => toggleTerm(el.dataset.sym));
  if ($('moreTg')) $('moreTg').onclick = () => {
    const b = $('tgMore'), n = (S.dict.tongues || []).length;
    b.hidden = !b.hidden;
    $('moreTg').textContent = `舌象 ${n} ${b.hidden ? '▾' : '▴'}`;
  };
  box.querySelectorAll('.tag-q').forEach(el => el.onclick = (ev) => pickQualifier(el.dataset.qual, ev));
}

function pickQualifier(value, ev) {
  // 已选的症状优先，没选过就列全部——避免拼出"黄乏力"这种不通的搭配
  const chosen = S.dict.symptoms.filter(s => S.terms.includes(s.name));
  const pool = chosen.length ? chosen : S.dict.symptoms;
  const items = pool.map(s => ({
    label: value + s.name,
    sub: (chosen.length ? '已选 · ' : '') + (s.loci[0] || ''),
    onClick: () => toggleTerm(value + s.name),
  }));
  popover(ev, chosen.length ? `「${value}」修饰已选的哪一项？` : `「${value}」修饰哪一项？`, items);
}

/* ---------- 通用浮层 ---------- */
let POP = null;
function closePopover() { if (POP) { POP.remove(); POP = null; } }
function popover(ev, title, items) {
  closePopover();
  const d = document.createElement('div');
  d.className = 'ac';
  d.style.cssText = `position:fixed;left:${Math.min(ev.clientX, innerWidth - 300)}px;top:${ev.clientY + 12}px;width:260px;right:auto;z-index:80`;
  d.innerHTML = `<div style="padding:4px 8px;font-size:11px;color:#9a948a">${esc(title)}</div>` +
    items.map((it, i) => `<div data-i="${i}"><span>${esc(it.label)}</span><small>${esc(it.sub || '')}</small></div>`).join('');
  d.querySelectorAll('[data-i]').forEach(el => el.onclick = () => { items[+el.dataset.i].onClick(); closePopover(); });
  document.body.appendChild(d);
  POP = d;
  setTimeout(() => document.addEventListener('click', function h(e) {
    if (POP && !POP.contains(e.target)) { closePopover(); document.removeEventListener('click', h); }
  }), 0);
}

/* ============================================================ 已选症状 */
function toggleTerm(t) {
  const i = S.terms.indexOf(t);
  if (i >= 0) S.terms.splice(i, 1); else S.terms.push(t);
  renderChips();
  syncQuick();
}

function renderChips() {
  const box = $('chips');
  if (!S.terms.length) { box.innerHTML = ''; return; }
  box.innerHTML = S.terms.map((t, i) =>
    `<span class="chip ${/^[黄白红青紫黑淡稠稀黏多无少轻重]/.test(t) ? 'qual' : ''}">${esc(t)}<i data-i="${i}">×</i></span>`
  ).join('') + `<span class="clear" id="clearAll">清空</span>`;
  box.querySelectorAll('i').forEach(el => el.onclick = () => { S.terms.splice(+el.dataset.i, 1); renderChips(); syncQuick(); });
  $('clearAll').onclick = () => { S.terms = []; renderChips(); syncQuick(); };
}

function syncQuick() {
  $('quick').querySelectorAll('.tag-s').forEach(el => {
    el.classList.toggle('on', S.terms.includes(el.dataset.sym));
  });
}

/* ============================================================ 查询 */
async function doAsk() {
  const raw = $('q').value.trim();
  const terms = raw ? raw.split(/\s+/).filter(Boolean) : S.terms.slice();
  if (!terms.length) { toast('先输入或点选症状'); return; }
  if (raw) S.terms = dedupe([...S.terms, ...terms]);
  renderChips(); syncQuick();

  $('results').innerHTML = `<div class="empty">查询中…</div>`;
  let d;
  try {
    d = await api('/api/ask', { q: terms.join(' '), mw: 0.5 });
  } catch (e) {
    $('results').innerHTML = `<div class="missed">查询出错：${esc(e.message)}</div>`;
    return;
  }
  let fd = { formulas: [], herbs: [], clauses: [] };
  try { fd = await api('/api/find', { q: terms.join(' ') }); } catch (e) { /* 名字检索失败不影响辨证 */ }
  if (!S.quickCollapsed) { S.quickCollapsed = true; $('quick').classList.add('hidden'); }

  // 直接查方名/药名：把这一方/一药当一等公民，先取详情再渲染
  const exact = ((d.by_name || []).find(x => x.exact)) || null;   // 输入就是方名时，这首方排第一
  const sameName = (arr) => (arr || []).find(x => terms.includes(x.name)) || (arr || [])[0] || null;
  const primary = exact ? { id: exact.uid, name: exact.name }
    : (sameName(fd.formulas) || sameName(fd.herbs) || ((fd.syndromes || [])[0]) || null);
  let card = null;
  if (primary) {
    try { card = await api('/api/detail', { uid: primary.id }); } catch (e) { card = null; }
  }
  renderResults(d, terms, fd, card);
  if (d.graph) {
    try { buildGraph(d.graph); } catch (e) { toast('图没画出来：' + e.message); }
  }
  if (primary && !d.graph) {           // 只输了名字：直接把这一方/一药铺到图上
    try { await ensureOnCanvas([primary.id]); await expand(primary.id, true); }
    catch (e) { /* 铺图失败不影响左侧读数据 */ }
  }
}
const dedupe = (a) => [...new Set(a)];

function renderResults(d, terms, fd, card) {
  const box = $('results');
  let html = '';
  fd = fd || { formulas: [], herbs: [], clauses: [] };

  // 被名字检索命中的词，不再骂"识别不了"（自己刚找到又说没有，最气人）
  const hits = new Set();
  for (const x of [...fd.formulas, ...fd.herbs, ...(fd.syndromes || []), ...(fd.diseases || [])]) { hits.add(x.name.replace(/证$/, '')); hits.add(x.name); }
  const missed = (d.missed || []).filter(t => ![...hits].some(h => h.includes(t) || t.includes(h)));
  if (missed.length) {
    html += `<div class="missed">识别不了：${missed.map(esc).join('、')}（词典里没有，属正常）</div>`;
  }

  if (fd.formulas.length || fd.herbs.length || (fd.syndromes || []).length || (fd.diseases || []).length) {
    html += `<div class="sec">按名字找到</div><div class="namehits">`;
    for (const x of fd.formulas) html += `<span class="nh" data-gid="${esc(x.id)}">方·${esc(x.name)}<em>${esc(x.sub || '')}</em></span>`;
    for (const x of (fd.syndromes || [])) html += `<span class="nh zz" data-gid="${esc(x.id)}">证·${esc(x.name)}<em>${esc(x.sub || '')}</em></span>`;
    for (const x of fd.herbs) html += `<span class="nh herb" data-gid="${esc(x.id)}">药·${esc(x.name)}<em>${esc(x.sub || '')}</em></span>`;
    for (const x of (fd.diseases || [])) html += `<span class="nh dz" data-gid="${esc(x.id)}">病·${esc(x.name)}<em>${esc(x.sub || '')}</em></span>`;
    html += `</div>`;
  }

  if (card) html += entityCard(card, fd);

  if ((d.pulses || []).length || (d.tongues || []).length) {
    html += `<div class="sec">舌脉</div><div class="namehits">`;
    for (const p of (d.pulses || [])) html += `<span class="nh pu" data-gid="${esc(p.uid)}">脉·${esc(p.name)}<em>${esc((p.feature || '').slice(0, 18))}</em></span>`;
    for (const t of (d.tongues || [])) html += `<span class="nh tg" data-gid="${esc(t.uid)}">舌·${esc(t.name)}<em>${esc(t.axis || '')}</em></span>`;
    html += `</div>`;
  }

  if ((d.pulse_parts || []).length) {
    html += `<div class="sec">分部（寸关尺）</div><div class="namehits">`;
    for (const pp of d.pulse_parts)
      html += `<span class="nh pu" data-gid="${esc(pp.uid)}">${esc(pp.name)}<em>候 ${esc((pp.loci || []).join('、') || '—')}</em></span>`;
    html += `</div>`;
  }

  html += `<div class="sec">辨证${d.loci.length ? ' · 病位 ' + d.loci.map(x => esc(x.name)).join('、') : ''}${d.natures.length ? ' · 病性 ' + d.natures.map(x => esc(x.name)).join('、') : ''}</div>`;

  if (!d.syndromes.length) {
    html += `<div class="empty">症状/修饰不足以定出病性，直接走原文检索（见下）。</div>`;
  } else if (!(d.symptoms || []).length) {
    html += `<div class="empty">只有一个脉/舌，没有症状，证候判别仅供参考——按分寸看下面「原文命中」里标了「凭脉」的方更靠得住。</div>`;
  }
  for (const s of d.syndromes) {
    const uids = [s.uid, ...s.formulas.map(f => f.uid)].join(',');
    html += `<div class="card" data-uids="${esc(uids)}">
      <div class="card-h"><b>${esc(s.name)}</b><span class="tag fz">${esc(s.system === '内科病证' ? '内科' : s.system + '轨')}</span>
        <span class="tag">病机 ${s.hits}/${s.total}${s.bad ? ' · 对立 ' + s.bad : ''}</span>
        ${(s.pulse_hits || s.tongue_hits) ? `<span class="tag tm">脉${s.pulse_hits || 0} 舌${s.tongue_hits || 0}</span>` : ''}
        ${s.std_code ? `<span class="tag code">${esc(s.std_code)}</span>` : ''}
        <span class="score">${Math.round(s.score * 100)}%</span></div>
      <div class="bar"><i style="width:${Math.max(4, s.score * 100)}%"></i></div>
      <div class="atoms">${s.atoms.map(a => `<span class="atom ${a.hit ? 'hit' : ''}">${esc(a.loc_name)}·${esc(a.nat_name)}</span>`).join('')}</div>
      <div class="forms">${s.formulas.length
        ? s.formulas.map(f => `<span class="fm">${esc(f.name)}<em>${esc(f.source || '未标来源')}</em></span>`).join('')
        : '<span class="fm none">该证尚未挂方</span>'}</div>
    </div>`;
  }

  if ((d.syndromes_nk || []).length) {
    html += `<div class="sec">内科病证 · 《中医内科学》53 病 <i class="dim">教材归纳，待校；不进经方证排名</i></div>`;
    for (const s of d.syndromes_nk) {
      const uids = [s.uid, ...s.formulas.map(f => f.uid), ...(s.diseases || []).map(x => x.uid)].join(',');
      html += `<div class="card" data-uids="${esc(uids)}">
        <div class="card-h"><b>${esc(s.name)}</b><span class="tag fz">内科</span>
          ${s.group ? `<span class="tag">${esc(s.group)}</span>` : ''}
          <span class="tag tm">症${s.hits || 0} 脉${s.pulse_hits || 0} 舌${s.tongue_hits || 0}</span>
          <span class="score">${Math.round((s.score || 0) * 100)}%</span></div>
        ${(s.diseases || []).length ? `<div class="namehits">${s.diseases.map(x => `<span class="nh dz" data-gid="${esc(x.uid)}">病·${esc(x.name)}</span>`).join('')}</div>` : ''}
        ${s.treatment ? `<div class="tx eff">治法：${esc(s.treatment)}</div>` : ''}
        ${s.manifestations ? `<div class="tx ind">${esc(s.manifestations.slice(0, 160))}</div>` : ''}
        <div class="forms">${s.formulas.length
          ? s.formulas.map(f => `<span class="fm">${esc(f.name)}<em>${esc(f.source || '未标来源')}</em></span>`).join('')
          : '<span class="fm none">该证尚未挂方</span>'}</div>
      </div>`;
    }
  }

  if ((d.diseases || []).length) {
    html += `<div class="sec">疑似病 · 金匮病（GB/T 15657）＋《中医内科学》53 病</div>`;
    for (const x of d.diseases) {
      const uids = [x.uid, ...x.formulas.map(f => f.uid)].join(',');
      html += `<div class="card dz" data-uids="${esc(uids)}">
        <div class="card-h"><b>${esc(x.name)}</b><span class="tag dz">病</span>
          ${x.category ? `<span class="tag">${esc(x.category)}</span>` : ''}
          ${x.std_code ? `<span class="tag code">${esc(x.std_code)}</span>` : ''}
          <span class="tag">病机 ${x.hits}/${x.total}</span>
          <span class="score">${Math.round(x.score * 100)}%</span></div>
        <div class="atoms">${(x.atoms || []).map(a => `<span class="atom ${a.hit ? 'hit' : ''}">${esc(a.loc_name)}·${esc(a.nat_name)}</span>`).join('')}</div>
        <div class="forms">${x.formulas.length
          ? x.formulas.map(f => `<span class="fm">${esc(f.name)}<em>${esc(f.source || '未标来源')}</em></span>`).join('')
          : '<span class="fm none">该病尚未挂方</span>'}</div>
      </div>`;
    }
  }

  if ((d.by_name || []).length) {
    html += `<div class="sec">方名命中 <i class="dim">输入里有方名，先给这几首</i></div>`;
    for (const f of d.by_name) {
      html += `<div class="card fn" data-uid="${esc(f.uid)}">
        <div class="card-h"><b>${esc(f.name)}</b>${f.kind ? `<span class="tag">${esc(f.kind)}</span>` : ''}
          ${f.sec ? `<span class="tag">${esc(f.sec)}</span>` : ''}
          <span class="dim">点开看组成与主治</span></div>
        ${f.efficacy ? `<div class="tx eff">${esc(f.efficacy)}</div>` : ''}
      </div>`;
    }
  }

  if ((d.tb_hits || []).length) {
    html += `<div class="sec">教材主治命中 · 《方剂学》按主治/功用原文匹配</div>`;
    for (const f of d.tb_hits) {
      html += `<div class="card tb" data-uid="${esc(f.uid)}">
        <div class="card-h"><b>${esc(f.name)}</b>${f.kind ? `<span class="tag">${esc(f.kind)}</span>` : ''}
          ${f.sec ? `<span class="tag">${esc(f.sec)}</span>` : ''}
          <span class="tag tm">${esc(f.terms.join('·'))}</span></div>
        ${f.efficacy ? `<div class="tx eff">${esc(f.efficacy)}</div>` : ''}
        <div class="tx ind">${esc((f.indication || '').slice(0, 150))}</div>
      </div>`;
    }
  }

  if (d.clauses.length) {
    html += `<div class="sec">原文命中</div>`;
    for (const c of d.clauses) {
      html += `<div class="card" data-uids="${esc(c.formula_uid + ',' + c.clause_uid)}">
        <div class="card-h"><b>${esc(c.formula)}</b>${c.via === '脉' ? '<span class="tag tm">凭脉</span>' : ''}<span class="tag">${esc(c.clause_uid)}</span></div>
        <div class="clause">${esc(c.text || '（原文待录入）')}</div>
      </div>`;
    }
  }

  box.innerHTML = html;
  box.scrollTop = 0;
  box.querySelectorAll('.card.fn').forEach(el => el.onclick = async () => {
    const id = el.dataset.uid;
    if (S.cy.getElementById(id).length) { focusNodes([id]); showDetail(id); }
    else { await expand(id, true); await focusNodes([id]); showDetail(id); }
  });
  box.querySelectorAll('.ec-chip').forEach(el => el.onclick = async () => {
    const id = el.dataset.uid;
    try { await ensureOnCanvas([id]); await showDetail(id); }
    catch (e) { toast('读不出来：' + e.message); }
  });
  box.querySelectorAll('[data-do="expand"]').forEach(btn => btn.onclick = async () => {
    try { await ensureOnCanvas([btn.dataset.uid]); await expand(btn.dataset.uid, true); await showDetail(btn.dataset.uid); }
    catch (e) { toast('铺图失败：' + e.message); }
  });
  box.querySelectorAll('.nh').forEach(el => el.onclick = async () => {
    const id = el.dataset.gid;
    try {
      await ensureOnCanvas([id]);
      await expand(id, true);
      await showDetail(id);
    } catch (e) { toast('铺图失败：' + e.message); }
  });
  box.querySelectorAll('.card').forEach(card => {
    card.onclick = () => {
      box.querySelectorAll('.card').forEach(c => c.classList.remove('hl'));
      card.classList.add('hl');
      focusNodes(card.dataset.uids.split(','));
    };
  });
}


/* 单条实体的详情卡：查方就出组成/主治/条文，查药就出本经/归经/炮制 */
function sameComp(a, b) {
  if (!a || !b) return false;
  const A = a.items.map(x => x.id), B = b.items.map(x => x.id);
  if (A.join(',') === B.join(',')) return true;
  if (A.length !== B.length) return false;                 // 味数不同就是真差异，两版并列
  const hit = A.filter(x => B.includes(x)).length;
  return hit / A.length >= 0.6;                             // 同一组成、只是个别药名写法不同
}

function entityCard(d, fd) {
  const g = (rel) => (d.groups || []).find(x => x.rel === rel);
  const cut = (t, n) => { t = String(t || ''); return t.length > n ? t.slice(0, n) + '…' : t; };
  const chips = (items, cls) => items.map(i => {
    const ex = i.extra ? cut(i.extra, cls === 'prep' ? 14 : 18) : '';
    const mod = i.modern
      ? `<em class="mod" title="${esc(i.modern_note || '今用·待校')}">今用 ${esc(i.modern)}</em>` : '';
    return `<span class="ec-chip ${cls || ''}" data-uid="${esc(i.id)}" title="${esc(i.extra || '')}">${esc(i.name)}${i.prep ? `<i>${esc(i.prep)}</i>` : ''}${mod}${ex ? `<em>${esc(ex)}</em>` : ''}</span>`;
  }).join('');

  if (d.label === 'Formula') {
    const comp = g('组成');
    const fprep = g('所用饮片（炮制规格）');
    const syn = g('所治证候');
    const cl = g('原方条文');
    const dec = g('煎服法');
    const aft = g('服后调护'), rct = g('药后反应'), ctr = g('禁忌');
    const cnt = [aft && `调护 ${aft.items.length}`, rct && `药后反应 ${rct.items.length}`,
                 ctr && `禁忌 ${ctr.items.length}`].filter(Boolean).join(' · ');
    const P = d.props || {};
    const tb = g('组成·教材');
    const sec = (t, body) => (body ? `<div class="ent-sec">${t}</div><div class="tx">${esc(body)}</div>` : '');
    const drop = (t, body) => (body ? `<details class="txd"><summary>${t}</summary><div class="tx">${esc(body)}</div></details>` : '');
    return `<div class="ent">
      <div class="ent-h"><span class="tag fz">方剂</span><b>${esc(d.name)}</b>
        ${P.tkind ? `<span class="dim">${esc(P.tkind)}${P.tparent ? '·' + esc(P.tparent) : ''}</span>` : ''}
        ${P.tsec ? `<span class="tag">${esc(P.tsec)}</span>` : ''}
        ${P.tbook ? `<span class="dim">${esc(P.tbook)}</span>` : ''}
        ${P.category ? `<span class="dim">${esc(P.category)}</span>` : ''}
        ${P.source_type ? `<span class="tag">${esc(P.source_type)}</span>` : ''}
      </div>
      ${P.efficacy ? `<div class="ent-sec">功用</div><div class="tx eff">${esc(P.efficacy)}</div>` : ''}
      ${P.indication ? `<div class="ent-sec">主治 <i class="dim">教材</i></div><div class="tx">${esc(P.indication)}</div>` : ''}
      ${P.syndrome_text ? `<div class="ent-sec">主治证名 <i class="dim">教材原词，与国标证候未同名的不建边</i></div>
        <div class="ec-wrap"><span class="ec-chip syn">${esc(P.syndrome_text)}</span></div>` : ''}
      ${tb ? `<div class="ent-sec">组成${comp ? (sameComp(tb, comp) ? ` <i class="dim">${tb.items.length} 味 · 教材与原书一致</i>` : `·教材 <i class="dim">${tb.items.length} 味 · 与原文不一致，两版并列</i>`) : ` <i class="dim">${tb.items.length} 味 · 出自教材</i>`}</div>
        <div class="ec-wrap">${chips(tb.items, 'comp')}</div>` : ''}
      ${comp && (!tb || !sameComp(tb, comp)) ? `<div class="ent-sec">组成${tb ? '·原书条文' : ''} <i class="dim">${comp.items.length} 味</i></div>
        <div class="ec-wrap">${chips(comp.items, 'comp')}</div>` : ''}
      ${(d.subst || []).length ? `<div class="ent-sec">今用代用 <i class="dim">非等同，原文不改</i></div>
        <div class="tx">${d.subst.map(x => `${esc(x.from)} → ${esc(x.to)}<i class="dim">（${esc(x.kind)}${x.limit ? '；' + esc(x.limit) : ''}）</i>`).join('<br>')}</div>` : ''}
      ${drop('证治机理', P.mechanism)}${drop('方解', P.analysis)}${drop('配伍特点', P.features)}
      ${drop('运用', P.application)}${drop('鉴别', P.differentiation)}${drop('用法', P.usage)}
      ${P.song ? `<div class="ent-sec">方歌</div><div class="tx song">${esc(P.song)}</div>` : ''}
      ${drop('医案举例', P.cases)}${drop('方论选录', P.quotes)}
      ${fprep ? `<div class="ent-sec">所用饮片 <i class="dim">炮制规格，点开看方法与依据</i></div>
        <div class="ec-wrap">${chips(fprep.items, 'prep')}</div>` : ''}
      ${syn ? `<div class="ent-sec">所治证候</div><div class="ec-wrap">${chips(syn.items, 'syn')}</div>` : ''}
      ${cl ? `<div class="ent-sec">原方条文 <i class="dim">${esc(cl.items[0].id || '')}</i></div>
        <div class="clause">${esc((cl.items[0].name || '').slice(0, 260)) || '（原文待录入）'}</div>` : ''}
      ${dec ? `<div class="ent-sec">煎服法</div><div class="ec-wrap">${chips(dec.items)}</div>` : ''}
      ${cnt ? `<div class="ent-sec">方后注 <i class="dim">${esc(cnt)}</i></div>` : ''}
      <div class="ent-foot"><button class="btn mini" data-do="expand" data-uid="${esc(d.uid)}">在图上展开这一方</button>
        <span class="dim">双击方节点也能展开</span></div>
    </div>`;
  }

  if (d.label === 'Syndrome') {
    const P = d.props || {};
    const atoms = g('病机原子'), fs = g('治此证的方'), pu = g('典型脉象'), tg = g('典型舌象'), dz = g('所属病');
    const isa = g('细化自（标准证）'), synali = g('教材/别名');
    const isTB = (d.uid || '').startsWith('SYN:TB:');
    return `<div class="ent">
      <div class="ent-h"><span class="tag zz">证候</span><b>${esc(d.name)}</b>
        ${P.system ? `<span class="tag">${esc(P.system)}轨</span>` : ''}
        ${isTB ? '<span class="tag tb">教材（待校）</span>' : (P.std_code ? `<span class="tag code">${esc(P.std_code)}</span>` : '')}
      </div>
      ${P.source ? `<div class="ent-sec">来源</div><div class="tx">${esc(P.source)}</div>` : ''}
      ${P.note ? `<div class="ent-sec">备注</div><div class="tx">${esc(P.note)}</div>` : ''}
      ${P.def ? `<div class="ent-sec">标准原文 <i class="dim">GB/T 16751.2-2021</i></div><div class="ent-text">${esc(P.def)}</div>` : ''}
      ${isa ? `<div class="ent-sec">细化自 <i class="dim">这是个更具体的说法，标准里对应的是下面这条</i></div>
        <div class="ec-wrap">${chips(isa.items, 'zz')}</div>` : ''}
      ${synali ? `<div class="ent-sec">教材/别名</div><div class="ec-wrap">${chips(synali.items)}</div>` : ''}
      ${atoms ? `<div class="ent-sec">病机原子 <i class="dim">病位·病性</i></div>
        <div class="ec-wrap">${chips(atoms.items, 'atom')}</div>` : ''}
      ${pu ? `<div class="ent-sec">典型脉象</div><div class="ec-wrap">${chips(pu.items, 'pu')}</div>` : ''}
      ${tg ? `<div class="ent-sec">典型舌象</div><div class="ec-wrap">${chips(tg.items, 'tg')}</div>` : ''}
      ${fs ? `<div class="ent-sec">治此证的方 <i class="dim">${fs.items.length} 首</i></div>
        <div class="ec-wrap">${chips(fs.items.slice(0, 30), 'fml')}</div>` : '<div class="empty">此证尚未挂方</div>'}
      ${dz ? `<div class="ent-sec">所属病</div><div class="ec-wrap">${chips(dz.items, 'dz')}</div>` : ''}
      <div class="ent-foot"><button class="btn mini" data-do="expand" data-uid="${esc(d.uid)}">在图上展开这一证</button></div>
    </div>`;
  }

  if (d.label === 'Herb') {
    const prep = g('炮制');
    const mer = g('归经');
    const fs = g('含此药的方');
    const used = g('哪些方用这个炮制品');
    const ali = g('别名');
    const p = d.props || {};
    const grade = p.bcao_grade ? `${p.bcao_grade}` : '';
    const xing = [p.flavor, p.nature].filter(Boolean).join('·');
    const tox = p.toxicity || '待校';
    const toxCls = tox === '无毒' ? 'tox0' : tox === '有小毒' ? 'tox1'
      : (tox === '有毒' || tox === '大毒') ? 'warn' : 'toxq';
    return `<div class="ent">
      <div class="ent-h"><span class="tag gr">药</span><b>${esc(d.name)}</b>
        ${grade ? `<span class="tag">本经${esc(grade)}</span>`
          : (/饮片/.test(p.bc_source || '') ? '' : `<span class="dim">本经未收</span>`)}
        ${xing ? `<span class="dim">${esc(xing)}</span>` : ''}
        <span class="tag ${toxCls}" title="毒性为教材口径初填，逐味待校">${esc(tox)}</span>
      </div>
      ${p.indication ? `<div class="ent-sec">本经主治</div><div class="ent-text">${esc(p.indication)}</div>` : ''}
      ${mer ? `<div class="ent-sec">归经</div><div class="ec-wrap">${chips(mer.items, 'loc')}</div>` : ''}
      ${prep ? `<div class="ent-sec">炮制品 <i class="dim">点开看炮制方法与用途</i></div><div class="ec-wrap">${chips(prep.items, 'prep')}</div>` : ''}
      ${ali ? `<div class="ent-sec">别名</div><div class="ec-wrap">${chips(ali.items)}</div>` : ''}
      ${used ? `<div class="ent-sec">用这个炮制品的方 <i class="dim">${used.items.length} 首</i></div>
        <div class="ec-wrap">${chips(used.items.slice(0, 24), 'fml')}</div>` : ''}
      ${fs ? `<div class="ent-sec">含此药的方 <i class="dim">${fs.items.length} 首</i></div>
        <div class="ec-wrap">${chips(fs.items.slice(0, 24), 'fml')}</div>` : ''}
      <div class="ent-foot"><button class="btn mini" data-do="expand" data-uid="${esc(d.uid)}">在图上展开这味药</button></div>
    </div>`;
  }
  return '';
}

/* ============================================================ 图 */
function initCy() {
  S.cy = cytoscape({
    container: $('cy'),
    style: [
      {
        selector: 'node', style: {
          'background-color': 'data(color)', label: 'data(name)', color: '#3a352d',
          'font-size': '11px', 'text-valign': 'bottom', 'text-margin-y': 5,
          width: 'data(size)', height: 'data(size)',
          'border-width': 1.5, 'border-color': '#fffdfa',
          'text-max-width': '96px', 'text-wrap': 'ellipsis',
          'text-background-color': '#faf8f4', 'text-background-opacity': 0.75,
          'text-background-padding': '1px', 'min-zoomed-font-size': 7,
        },
      },
      { selector: 'node[type="Syndrome"]', style: { shape: 'round-rectangle', 'font-weight': 'bold', 'font-size': '11px' } },
      { selector: 'node[type="Formula"]', style: { shape: 'hexagon' } },
      { selector: 'node[type="Clause"]', style: { shape: 'rectangle', width: 22, height: 12 } },
      { selector: 'node[type="Decoction"], node[type="Aftercare"], node[type="Reaction"], node[type="Contraindication"]',
        style: { shape: 'diamond', 'font-size': '10px' } },
      { selector: 'node.seed', style: { 'border-width': 2.5, 'border-color': '#f0d9a8' } },
      { selector: 'node.tbsyn', style: { 'background-color': '#d9d0ef', 'border-style': 'dashed',
          'border-width': 2, 'border-color': '#8b7ab8', color: '#4a3d70', 'font-weight': 'normal' } },
      { selector: 'node:selected', style: { 'border-width': 3.5, 'border-color': '#b3352c', 'z-index': 20 } },
      { selector: 'node.dimmed', style: { opacity: 0.16 } },
      { selector: 'node.hidden', style: { display: 'none' } },
      {
        selector: 'edge', style: {
          width: 'data(w)', 'line-color': 'data(color)', 'target-arrow-color': 'data(color)',
          'target-arrow-shape': 'triangle', 'arrow-scale': 0.7, 'curve-style': 'bezier',
        },
      },
      { selector: 'edge.rev', style: { 'source-arrow-shape': 'triangle', 'target-arrow-shape': 'none',
          'source-arrow-color': 'data(color)' } },
      { selector: 'edge.plain', style: { 'target-arrow-shape': 'none', 'source-arrow-shape': 'none' } },
      { selector: 'edge.dash', style: { 'line-style': 'dashed' } },
      { selector: 'edge.dotdot', style: { 'line-style': 'dotted' } },
      { selector: 'edge.hit', style: { width: 'data(w2)' } },
      { selector: 'edge:selected', style: { width: 2.6, 'line-color': '#b3352c', 'target-arrow-color': '#b3352c' } },
    ],
    layout: { name: 'preset' },
    wheelSensitivity: 0.22,
    minZoom: 0.15,
    maxZoom: 3,
  });

  S.cy.on('dbltap', 'node', (e) => { expand(e.target.id(), true); });
  // 单击只出详情，不自动铺邻居（白芍这类有上百个方，一铺就把原图挤走）；展开走双击或详情里的「展开邻居」
  S.cy.on('tap', 'node', (e) => { showDetail(e.target.id()); });
  S.cy.on('tap', (e) => { if (e.target === S.cy) hideDetail(); });
}

let LAYOUT_MODE = 'layered';

/* 自研层次布局：按类型严格分列，从左到右
   症状 → 脉象/舌象 → 病位/病性 → 病机 → 病 → 证候 → 方 → 药 → 附注（煎服/服后/禁忌）→ 条文
   脉象、舌象是四诊所得，排在证候之前，和症状不同列；病单独一列在证候左侧（病→常见证型）；
   附注排在药之后（因在前果在后、主在前从在后），条文留最右当引证区；列/行间距按节点数与画布自适应 */
const LAYER = {
  Symptom: 0, SymptomQualifier: 0, Alias: 0,
  Pulse: 1, Tongue: 1, TongueArea: 1,
  Location: 2, Nature: 2,
  Pathogenesis: 3,
  Disease: 4,
  Syndrome: 5, TreatmentMethod: 5,
  Formula: 6,
  Herb: 7,
  Decoction: 8, Aftercare: 8, Reaction: 8, Contraindication: 8,
  Clause: 9,
};

function layeredRun(cy, animate) {
  const groups = {};
  cy.nodes().filter(n => n.visible()).forEach(n => {
    const L = LAYER[n.data('type')];
    const k = (L === undefined) ? 3 : L;
    (groups[k] = groups[k] || []).push(n);
  });
  // 间距随列内节点数和画布大小自适应，避免药味一多整图被 fit 缩成一片小点
  const vh = cy.height() || 700, vw = cy.width() || 1000;
  const present = Object.keys(groups).map(Number).sort((a, b) => a - b);
  // 空列（例如这次查询没有脉象/病位）要塌掉，按"实际存在的列"重新编号，否则整图会偏到画布外
  const rank = new Map(present.map((L, i) => [L, i]));
  const layers = present.length;
  const xGapMin = (layers >= 9) ? 108 : 128;   // 列多了自动压窄，9 列也要一屏放得下
  const xGap = Math.max(xGapMin, Math.min(205, (vw - 120) / Math.max(1, layers - 1)));
  const pos = {};
  const placedY = {};
  present.forEach(L => {
    const arr = groups[L];
    // 重心排序：让每个节点尽量靠近它在上一层已放置的邻居，减少连线交叉
    arr.forEach(n => {
      const ys = [];
      n.connectedEdges().forEach(e => {
        const other = e.source().id() === n.id() ? e.target() : e.source();
        if (placedY[other.id()] !== undefined) ys.push(placedY[other.id()]);
      });
      n._bary = ys.length ? ys.reduce((a, b) => a + b, 0) / ys.length : null;
      if (n._bary === null) n._bary = 1e6; // 无已知邻居的排后面
    });
    arr.sort((a, b) => (a._bary - b._bary) || a.data('name').localeCompare(b.data('name'), 'zh'));
    // 同层多种类型（如证候/病/治法）按固定次序排，其余按名字
    const TR = { Syndrome: 0, TreatmentMethod: 1, Disease: 2, Pulse: 0, Tongue: 1, TongueArea: 2 };
    arr.sort((a, b) => (TR[a.data('type')] ?? 0) - (TR[b.data('type')] ?? 0));
    // 纵向间距按本层最大的节点算：证候方块 38px + 下方标签，间距不够会把中文压在一起
    const maxSize = Math.max(...arr.map(n => SIZE[n.data('type')] || 16));
    const need = maxSize + 22;                       // 节点本身 + 标签行高
    const fit = (vh - 70) / Math.max(1, arr.length - 1);
    const yGap = arr.length > 1 ? Math.max(need, Math.min(need * 2.0, fit)) : 0;
    // 病名与证候同列但另起一段：证候排完留一道空隙再放病，免得"病"混在证里被误读
    const ys = [];
    let cursor = 0, prevT = null;
    arr.forEach((n, i) => {
      if (i > 0) {
        cursor += yGap;
        if (n.data('type') === 'Disease' && prevT !== 'Disease') cursor += Math.max(26, need * 0.9);
      }
      prevT = n.data('type');
      ys.push(cursor);
    });
    const total = cursor;
    const XOFF = {};
    arr.forEach((n, i) => {
      const y = ys[i] - total / 2;
      pos[n.id()] = { x: rank.get(L) * xGap + (XOFF[n.data('type')] || 0), y };
      placedY[n.id()] = y;
    });
  });
  const lay = cy.layout({
    name: 'preset',
    positions: (n) => pos[n.id()] || { x: 0, y: 0 },
    fit: false, animate, animationDuration: 380,
  });
  lay.run();
  // 布局带动画时，run() 当下拿到的还是旧坐标，等 layoutstop 再取景，否则会按旧 bbox 放大到上限、新节点飘出画布
  lay.one('layoutstop', () => fitNice(cy, 60, { quiet: animate }));
  setTimeout(() => fitNice(cy, 60, { quiet: true }), animate ? 420 : 0);
}

function LAYOUT(animate) {
  const base = { animate, animationDuration: 380, padding: 55, fit: true };
  if (LAYOUT_MODE === 'layered') return { name: 'preset' }; // 实际由 layeredRun 处理
  if (LAYOUT_MODE === 'breadthfirst') {
    return { ...base, name: 'breadthfirst', directed: true, spacingFactor: 1.15,
             nodeDimensionsIncludeLabels: true, avoidOverlap: true, grid: false, circle: false };
  }
  if (LAYOUT_MODE === 'concentric') {
    return { ...base, name: 'concentric', concentric: (n) => {
      const order = { Symptom: 10, SymptomQualifier: 9, Location: 7, Nature: 7, Pathogenesis: 6, Syndrome: 5, Formula: 3, Herb: 2, Clause: 1 };
      return order[n.data('type')] || 4;
    }, levelWidth: () => 2, minNodeSpacing: 34 };
  }
  if (LAYOUT_MODE === 'grid') return { ...base, name: 'grid', avoidOverlap: true, condense: true };
  return { ...base, name: 'cose', nodeRepulsion: 9000, idealEdgeLength: 95, edgeElasticity: 120,
           nodeOverlap: 30, gravity: 0.55, numIter: 700, componentSpacing: 45,
           coolingFactor: 0.96, minTemp: 1.0, randomize: !animate };
}

function runLayout(animate) {
  if (!S.cy) return;
  if (LAYOUT_MODE === 'layered') { layeredRun(S.cy, animate); return; }
  const lay = S.cy.layout(LAYOUT(animate));
  lay.run();
  lay.one('layoutstop', () => fitNice(S.cy, 55, { quiet: true }));
  setTimeout(() => fitNice(S.cy, 55, { quiet: true }), animate ? 620 : 0);
}

function elOf(n) {
  return {
    group: 'nodes',
    data: {
      id: n.id, name: n.name || n.id, type: n.type, cn: n.cn || n.type,
      color: COLOR[n.type] || '#8d8579', size: SIZE[n.type] || 16,
    },
    classes: [S.seed.has(n.id) ? 'seed' : '', (n.id || '').startsWith('SYN:TB:') ? 'tbsyn' : '']
      .filter(Boolean).join(' '),
  };
}
function eOf(e) {
  // 「禁用勿代」也是一种 SUBSTITUTE，但语义相反（喝不得），必须换成警示色，不能和"可用代"同色
  const gname = (e.rel === 'SUBSTITUTE' && String(e.kind || '').includes('禁')) ? 'subst_no'
              : (REL_GROUP[e.rel] || 'other');
  const g = EDGE_GROUPS[gname];
  const cls = [];
  if (e.hit) cls.push('hit');
  if (g.arrow === 'rev') cls.push('rev');        // 语义流向与数据方向相反：箭头画在起点
  if (g.arrow === 'none') cls.push('plain');     // 辅助边不画箭头
  if (g.line === 'dashed') cls.push('dash');
  if (g.line === 'dotted') cls.push('dotdot');
  return {
    group: 'edges',
    data: {
      id: e.source + '|' + e.target + '|' + e.rel, source: e.source, target: e.target,
      rel: e.rel, grp: gname, kind: e.kind || null,
      color: g.color, w: g.w, w2: g.w + 1.2,
    },
    classes: cls.join(' '),
  };
}

function buildGraph(g) {
  const cy = S.cy;
  cy.elements().remove();
  S.expanded.clear();
  S.seed = new Set(g.nodes.map(n => n.id));
  S.focusSet = null;

  const nodes = [], edges = [];
  for (const n of g.nodes) nodes.push(elOf(n));
  const seen = new Set();
  for (const e of g.edges) {
    const id = e.source + '|' + e.target + '|' + e.rel;
    if (seen.has(id)) continue;
    seen.add(id);
    edges.push(eOf(e));
  }
  cy.add([...nodes, ...edges]);
  applyHidden();
  runLayout(false);
  fitNice(cy, 70);
  renderLegend();
  if (!g.nodes.length) { toast('这一问没铺出图，换几个症状试试'); return; }

  // 首屏把方剂的药味铺出来：不用双击也能看见"药"
  // 间接层（方→药、方→条文……）一次最多铺 INDIRECT_BUDGET 个节点，超出的点方再看
  const fs = g.nodes.filter(n => String(n.id).startsWith('F:')).map(n => n.id);
  if (fs.length) {
    expandBudget(fs, INDIRECT_BUDGET).then(r => {
      if (r.added) fitNice(cy, 60);
      if (r.left) toast(`间接节点最多铺 ${INDIRECT_BUDGET} 个，还有 ${r.left} 个未展开，点方查看`);
    });
  }
}

/* 间接层预算展开：按顺序展开，累计新节点不超过 budget */
async function expandBudget(uids, budget) {
  const cy = S.cy;
  let added = 0, left = 0;
  for (const uid of uids || []) {
    if (budget <= 0) { left++; continue; }
    if (S.expanded.has(uid)) continue;
    S.expanded.add(uid);
    let d;
    try { d = await api('/api/neighbors', { uid }); }
    catch (e) { S.expanded.delete(uid); continue; }
    const fresh = (d.nodes || []).filter(n => !cy.getElementById(n.id).length);
    const pick = fresh.slice(0, budget);
    left += fresh.length - pick.length;
    if (pick.length) {
      const ids = new Set(pick.map(n => n.id));
      const addE = (d.edges || []).filter(e => ids.has(e.target) || (ids.has(e.source) && e.source === uid));
      cy.add([...pick.map(elOf), ...addE.map(eOf)]);
      added += pick.length;
      budget -= pick.length;
    }
  }
  if (added) { applyHidden(); runLayout(false); }
  return { added, left };
}

/* 批量展开：多次 expand 只触发一次重排，避免闪跳 */
async function expandMany(uids) {
  const todo = (uids || []).filter(u => u && !S.expanded.has(u));
  if (!todo.length) return 0;
  todo.forEach(u => S.expanded.add(u));
  const nodes = [], edges = [];
  for (const uid of todo) {
    try {
      const d = await api('/api/neighbors', { uid });
      for (const n of d.nodes) nodes.push(n);
      for (const e of d.edges) edges.push(e);
    } catch (e) { S.expanded.delete(uid); }
  }
  const cy = S.cy;
  const addN = [];
  const seenN = new Set();
  for (const n of nodes) {
    if (seenN.has(n.id) || cy.getElementById(n.id).length) continue;
    seenN.add(n.id); addN.push(elOf(n));
  }
  if (addN.length) cy.add(addN);
  const seenE = new Set();
  for (const e of edges) {
    const id = e.source + '|' + e.target + '|' + e.rel;
    if (seenE.has(id)) continue; seenE.add(id);
    if (cy.getElementById(id).length === 0 && cy.getElementById(e.source).length && cy.getElementById(e.target).length) cy.add(eOf(e));
  }
  if (addN.length) { applyHidden(); runLayout(true); renderLegend(); }
  return addN.length;
}

async function expand(uid, fromDouble) {
  if (!uid) return;
  if (S.expanded.has(uid)) return;
  S.expanded.add(uid); // 先占位，避免双触发（dbltap + 手动计时）重复请求
  try {
    const d = await api('/api/neighbors', { uid });
    const cy = S.cy;
    if (!d.nodes.length) { toast('这个节点没有更多关联'); return; }

    const add = [];
    for (const n of d.nodes) if (cy.getElementById(n.id).length === 0) add.push(elOf(n));
    for (const e of d.edges) {
      const id = e.source + '|' + e.target + '|' + e.rel;
      if (cy.getElementById(id).length === 0 && cy.getElementById(e.source).length && cy.getElementById(e.target).length) add.push(eOf(e));
    }
    // 邻居节点可能依赖彼此的边：先补节点再补边
    const nodesAdd = add.filter(x => x.group === 'nodes');
    const edgesAdd = add.filter(x => x.group === 'edges');
    cy.add(nodesAdd);
    for (const e of d.edges) {
      const id = e.source + '|' + e.target + '|' + e.rel;
      if (cy.getElementById(id).length === 0 && cy.getElementById(e.source).length && cy.getElementById(e.target).length) {
        cy.add(eOf(e));
      }
    }
    if (nodesAdd.length || edgesAdd.length) {
      // 处于「只看相关」时，新展开的邻居要并进可见集合，否则一展开就看不见
      if (S.focusSet) {
        S.focusSet.add(uid);
        nodesAdd.forEach(x => S.focusSet.add(x.data.id));
      }
      applyHidden();
      runLayout(true);
      renderLegend();
      toast(`展开 ${nodesAdd.length} 个节点`);
    } else {
      toast('没有新节点');
    }
  } catch (e) { S.expanded.delete(uid); toast('展开失败：' + e.message); }
}

/* 把节点本身补到画布上（/api/neighbors 只返回邻居，不含中心节点） */
async function ensureOnCanvas(uids) {
  const cy = S.cy;
  const add = [];
  for (const u of uids) {
    if (cy.getElementById(u).length) continue;
    try {
      const d = await api('/api/detail', { uid: u });
      add.push(elOf({ id: u, name: d.name, type: d.label }));
    } catch (e) { /* 取不到就跳过 */ }
  }
  if (add.length) cy.add(add);
  return add.length;
}

/* 以某个节点为视图中心取景：窗口装得下就放到最大可读字号，装不下停在可读下限，节点仍在正中 */
function focusOnNode(uid, pad = 90) {
  const cy = S.cy;
  if (!cy) return;
  const n = cy.getElementById(uid);
  if (!n.length) return;
  const vis = cy.elements().filter(e => e.visible());
  const bb = (vis.length ? vis : cy.elements()).boundingBox();
  let z = Math.min((cy.width() - 2 * pad) / Math.max(1, bb.w),
                   (cy.height() - 2 * pad) / Math.max(1, bb.h), MAX_AUTO_ZOOM);
  if (!(z > 0)) z = 1;
  const clamped = z < MIN_ZOOM;
  if (clamped) z = MIN_ZOOM;
  cy.animate({ zoom: z, center: { eles: n } }, { duration: 320 });
  const tag = $('zoomTag');
  if (tag) {
    tag.hidden = !clamped;
    if (clamped) tag.textContent = `字号优先 · 这组节点一屏放不下（${MIN_FONT}px 为下限），当前节点在正中，拖动画布看四周`;
  }
}

async function focusNodes(uids) {
  const cy = S.cy;
  const els = cy.collection();
  const missing = [];
  for (const u of uids) {
    const n = cy.getElementById(u);
    if (!n.length) { missing.push(u); continue; }
    // 被图例关掉、或被"只看结果相关"变淡的，先放出来再定位
    if (n.hasClass('hidden')) {
      S.hiddenTypes.delete(n.data('type'));
      applyHidden(); renderLegend();
    }
    els.merge(n);
  }
  if (missing.length) {
    const added = await ensureOnCanvas(missing);   // 节点本身先上画布
    const k = await expandMany(missing);           // 再把它的邻居铺出来
    if (added && !k) { runLayout(true); renderLegend(); }
    if (added || k) return focusNodes(uids);
    toast('图上没有这个节点，也没有可展开的邻居');
    return;
  }
  if (!els.length) { toast('图上没有这个节点'); return; }
  cy.elements().unselect();
  els.select();
  // 连同它的一跳邻居一起取景；缩放同样受"最小字号"约束，装不下就停在可读字号让用户拖
  const target = els.union(els.neighborhood());
  const pad = 120;
  const bb = target.boundingBox();
  let z = Math.min((cy.width() - 2 * pad) / Math.max(1, bb.w),
                   (cy.height() - 2 * pad) / Math.max(1, bb.h), 1.7);
  let clamped = false;
  if (z < MIN_ZOOM) { z = MIN_ZOOM; clamped = true; }
  // 用户要求：当前节点必须在视图中心，邻居装不下就裁，靠拖动补看
  cy.animate({ zoom: z, center: { eles: els } }, { duration: 320 });
  const tag = $('zoomTag');
  if (tag) {
    tag.hidden = !clamped;
    if (clamped) tag.textContent = `字号优先 · 邻居较多没缩全（${Math.round(MIN_FONT)}px 为下限），拖动看四周`;
  }
  if (clamped) toast('这个节点的邻居比较多，已按可读字号定位；拖动画布看周围');
}

function renderLegend() {
  const cy = S.cy;
  const types = {};
  cy.nodes().forEach(n => { const t = n.data('type'); types[t] = (types[t] || 0) + 1; });
  const box = $('legend');
  const keys = Object.keys(types).sort((a, b) => types[b] - types[a]);
  // 节点类型 + 边分组两段图例
  const rels = {};
  const groups = {};
  cy.edges().forEach(e => {
    const gk = e.data('grp') || REL_GROUP[e.data('rel')] || 'other';
    groups[gk] = (groups[gk] || 0) + 1;
  });
  const order = ['evidence', 'treats', 'disease', 'compose', 'subst', 'subst_no', 'patho', 'tonguemai', 'clause', 'source', 'note', 'belong', 'other'];
  const nodeHtml = keys.map(t =>
    `<div class="lg ${S.hiddenTypes.has(t) ? 'off' : ''}" data-t="${esc(t)}">
       <span class="dot" style="background:${COLOR[t] || '#8d8579'}"></span>
       <span>${esc(TYPE_CN(t))} <small style="color:#9a948a">${types[t]}</small></span>
     </div>`).join('');
  const edgeHtml = order.filter(k => groups[k]).map(k => {
    const g = EDGE_GROUPS[k];
    const dash = g.line === 'dashed' ? 'border-top-style:dashed' : (g.line === 'dotted' ? 'border-top-style:dotted' : '');
    return `<div class="lg" title="${esc(g.name)}">
       <span style="display:inline-block;width:14px;height:0;border-top:${Math.max(2, g.w + 0.8)}px solid ${g.color};${dash}"></span>
       <span>${esc(g.name)} <small style="color:#9a948a">${groups[k]}</small></span>
     </div>`;
  }).join('');
  box.innerHTML = nodeHtml + (edgeHtml ? `<div style="margin:6px 0 2px;font-size:11px;color:#9a948a">边</div>` + edgeHtml : '');
  box.querySelectorAll('.lg').forEach(el => el.onclick = () => {
    const t = el.dataset.t;
    if (S.hiddenTypes.has(t)) S.hiddenTypes.delete(t); else S.hiddenTypes.add(t);
    applyHidden(); renderLegend();
  });
}

function TYPE_CN(t) {
  const m = {
    Symptom: '症状', SymptomQualifier: '修饰', Location: '病位', Nature: '病性', Syndrome: '证候',
    Pathogenesis: '病机原子', Formula: '方', Herb: '药', Clause: '条文', Alias: '别名', Disease: '病',
    Decoction: '煎服法', Aftercare: '服后调护', Reaction: '药后反应', Contraindication: '禁忌',
    Pulse: '脉象', Tongue: '舌象', TongueArea: '舌部位', PulsePart: '脉部位',
  };
  return m[t] || t;
}

function applyHidden() {
  const cy = S.cy;
  if (!cy) return;
  const fs = S.focusSet;
  cy.nodes().forEach(n => {
    const offFocus = fs && !fs.has(n.id());
    n.toggleClass('hidden', S.hiddenTypes.has(n.data('type')) || !!offFocus);
    if (!offFocus && $('onlySeed').checked && !S.seed.has(n.id())) n.addClass('dimmed'); else n.removeClass('dimmed');
  });
  cy.edges().forEach(e => {
    const bad = e.source().hasClass('hidden') || e.target().hasClass('hidden');
    e.toggleClass('hidden', bad);
  });
}

/* ============================================================ 详情 */
function hideDetail() { $('detail').hidden = true; }

async function showDetail(uid) {
  const box = $('detail');
  box.hidden = false;
  box.innerHTML = `<div class="empty">读取 ${esc(uid)} …</div>`;
  try {
    const d = await api('/api/detail', { uid });
    const props = Object.entries(d.props || {}).filter(([k, v]) => v !== '' && v != null);
    box.innerHTML = `
      <div class="dh">
        <span class="tag" style="background:${COLOR[d.label] || '#eee'};color:#fff;border:none">${esc(d.cn)}</span>
        <b>${esc(d.name)}</b>
        <button class="btn mini" id="dp-expand">展开邻居</button>
        <button class="btn mini" id="dp-only" title="只留下这一节点和它直接相连的节点，其余全部隐藏；再点一次恢复">只看相关</button>
        <button class="btn mini" id="dp-focus">定位</button>
        <button class="btn mini" id="dp-edge" title="从这条数据连一条关系（两端用下拉/搜索选，不在图上点）">连边</button>
        <button class="btn mini" id="dp-edit" title="在数据表里改这条">改这条</button>
        <span class="close" id="dp-close">×</span>
      </div>
      ${d.label === 'Formula' ? entityCard(d) : (props.length ? `<dl class="props">${props.map(([k, v]) =>
        `<dt>${esc(PROP_CN[k] || k)}</dt><dd class="${k === 'bc_text' ? 'long' : ''}">${esc(String(v).slice(0, k === 'bc_text' ? 900 : 220))}</dd>`).join('')}</dl>` : '')}
      ${d.groups.map(g => `<div class="grp"><div class="gt2">${esc(g.rel)} · ${g.items.length}</div>
        <div class="items">${g.items.map(it =>
          `<span class="li" data-uid="${esc(it.id)}" data-type="${esc(it.type)}">${esc(it.name)}${it.extra ? `<em>${esc(it.extra)}</em>` : ''}</span>`).join('')}
        </div></div>`).join('')}
    `;
    $('dp-close').onclick = hideDetail;
    box.querySelectorAll('[data-do="expand"]').forEach(el => el.onclick = () => expand(el.dataset.uid, true));
    $('dp-expand').onclick = () => expand(uid, true);
    const onlyBtn = $('dp-only');
    const syncOnly = () => {
      const on = !!S.focusSet;
      onlyBtn.textContent = on ? '显示全部' : '只看相关';
      onlyBtn.classList.toggle('on', on);
    };
    syncOnly();
    onlyBtn.onclick = () => {
      if (S.focusSet) {
        S.focusSet = null;
      } else {
        const n = S.cy.getElementById(uid);
        if (!n.length) { toast('图上没有这个节点，先展开再筛'); return; }
        const keep = new Set([uid]);
        n.neighborhood().nodes().forEach(x => keep.add(x.id()));
        S.focusSet = keep;
      }
      applyHidden();
      syncOnly();
      // 隐藏之后必须重排：否则剩下的节点还待在原来的列位置上，边被拉得很长、自动取景只能缩小
      runLayout(false);
      if (S.focusSet) focusOnNode(uid);
      else fitNice(S.cy, 60, { quiet: true });
    };
    const onCanvas = S.cy.getElementById(uid).length > 0;
    $('dp-focus').textContent = onCanvas ? '定位' : '展开并定位';
    $('dp-focus').onclick = () => focusNodes([uid]);
    const ebtn = $('dp-edge'), dbtn = $('dp-edit');
    if (ebtn) ebtn.onclick = () => openEdge(uid, d);
    if (dbtn) dbtn.onclick = () => jumpToRow(uid);
    box.querySelectorAll('.li').forEach(el => el.onclick = () => {
      const id = el.dataset.uid;
      if (S.cy.getElementById(id).length) { focusNodes([id]); showDetail(id); }
      else { expand(id, true).then(() => showDetail(id)); }
    });
  } catch (e) {
    box.innerHTML = `<div class="missed">读不出来：${esc(e.message)}</div>`;
  }
}

/* ============================================================ 输入增强 */
function setupInput() {
  const inp = $('q');
  const ac = $('ac');
  let idx = -1;

  function candidates(tok) {
    if (!tok || !S.dict) return [];
    const out = [];
    for (const s of S.dict.symptoms) {
      if (s.name.includes(tok) || s.aliases.some(a => a.includes(tok))) {
        out.push({ label: s.name, sub: (s.loci[0] || '') + (s.aliases.length ? ' · ' + s.aliases.join('/') : ''), term: s.name });
      }
    }
    for (const p of (S.dict.pulses || [])) {
      if (p.name.includes(tok) || p.name.startsWith(tok)) out.push({ label: p.name, sub: '脉象 · ' + (p.feature || '').slice(0, 12), term: p.name });
    }
    for (const tg of (S.dict.tongues || [])) {
      if (tg.name.includes(tok)) out.push({ label: tg.name, sub: '舌象 · ' + (tg.axis || ''), term: tg.name });
    }
    for (const q of S.dict.qualifiers) {
      if (q.value.includes(tok)) out.push({ label: q.value, sub: '修饰 · ' + q.dimension, term: q.value });
    }
    return out.slice(0, 8);
  }

  function renderAc(list) {
    idx = -1;
    if (!list.length) { ac.hidden = true; return; }
    ac.innerHTML = list.map((it, i) => `<div data-i="${i}"><span>${esc(it.label)}</span><small>${esc(it.sub)}</small></div>`).join('');
    ac.hidden = false;
    ac.querySelectorAll('[data-i]').forEach(el => el.onclick = () => {
      pick(list[+el.dataset.i].term);
    });
    ac._list = list;
  }

  function pick(term) {
    const toks = inp.value.trim().split(/\s+/).filter(Boolean);
    toks.pop();
    toks.push(term);
    inp.value = toks.join(' ') + ' ';
    ac.hidden = true;
    inp.focus();
  }

  inp.addEventListener('input', () => {
    const toks = inp.value.trim().split(/\s+/).filter(Boolean);
    renderAc(candidates(toks[toks.length - 1] || ''));
  });

  inp.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { ac.hidden = true; return; }
    if (!ac.hidden && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
      e.preventDefault();
      const list = ac._list || [];
      if (!list.length) return;
      idx = (idx + (e.key === 'ArrowDown' ? 1 : -1) + list.length) % list.length;
      ac.querySelectorAll('[data-i]').forEach((el, i) => el.classList.toggle('on', i === idx));
      return;
    }
    if (e.key === 'Enter') {
      if (!ac.hidden && idx >= 0 && ac._list && ac._list[idx]) { e.preventDefault(); pick(ac._list[idx].term); return; }
      e.preventDefault();
      ac.hidden = true;
      doAsk();
    }
  });

  inp.addEventListener('blur', () => setTimeout(() => { ac.hidden = true; }, 180));

  $('go').onclick = doAsk;
  $('toggleQuick').onclick = () => $('quick').classList.toggle('hidden');
  document.addEventListener('keydown', (e) => { if (e.ctrlKey && e.key === 'Enter') doAsk(); });
}

/* ============================================================ 工具条 */
function setupToolbar() {
  $('layoutMode').onchange = (e) => { LAYOUT_MODE = e.target.value; runLayout(true); };
  $('relayout').onclick = () => runLayout(true);
  $('fit').onclick = () => {
    S.cy.fit(undefined, 60);
    const tag = $('zoomTag');
    if (tag) { tag.hidden = false; tag.textContent = '全图模式 · 字会变小，点「重排」回到字号优先'; }
  };
  $('png').onclick = () => {
    const uri = S.cy.png({ full: true, scale: 2, bg: '#faf8f4' });
    const a = document.createElement('a');
    a.href = uri; a.download = 'tcm-graph-' + Date.now() + '.png'; a.click();
    toast('已导出 PNG');
  };
  $('onlySeed').onchange = applyHidden;
}

/* ============================================================ 启动 */
window.addEventListener('DOMContentLoaded', () => {
  initCy();
  setupInput();
  setupToolbar();
  checkBuild();
  boot();
});

/* 前后端版本一致性：半截覆盖文件时报出来，别让人对着怪现象猜 */
async function checkBuild() {
  try {
    const d = await api('/api/version');
    if (d.build !== BUILD) {
      const el = document.createElement('div');
      el.className = 'buildwarn';
      el.textContent = `文件版本不一致：页面 ${BUILD} / 服务 ${d.build}。请把整包重新解压覆盖，别只拷部分文件。`;
      document.body.appendChild(el);
    }
    if (d.bencao === 0) {
      const el = document.createElement('div');
      el.className = 'buildwarn';
      el.textContent = '库里还没有本草层：请在 app 目录执行 python tcm.py import --dir data';
      document.body.appendChild(el);
    }
  } catch (e) { /* 老服务没有这个接口就算了 */ }
}

/* 支持地址栏直接带查询：/#q=咳嗽 黄痰 发热 */
window.addEventListener('load', () => {
  const h = decodeURIComponent(location.hash || '');
  const m = h.match(/q=([^&]+)/);
  if (m) {
    $('q').value = m[1].replace(/\+/g, ' ');
    doAsk().then(() => {
      const u = h.match(/uid=([^&]+)/);
      if (u) setTimeout(() => showDetail(u[1]), 500);
    });
  }
});

/* ============================================================ 数据管理（P5）
   铁律：能改的只有 data/*.csv，图库是保存后现算的。
   所以这里的每个写操作都会顺带重建，图上看不到"改了没生效"。      */
const A = { open: false, tables: null, cur: null, cols: [], rows: [], total: 0,
            q: '', tableMeta: null, opts: {} };

async function post(path, body) {
  const r = await fetch(path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  });
  const j = await r.json().catch(() => ({ error: '返回不是 JSON' }));
  if (!r.ok && !j.error) j.error = 'HTTP ' + r.status;
  return j;
}

function aMsg(txt, bad) {
  const el = $('aMsg');
  el.textContent = txt || '';
  el.className = 'a-msg' + (bad ? ' bad' : '');
}

/* ---------------- 打开 / 列表 */
async function openAdmin(target) {
  $('admin').hidden = false; A.open = true;
  if (!A.tables) {
    try { A.tables = (await api('/api/admin/tables')).tables; }
    catch (e) { aMsg('读表清单失败：' + e.message, true); return; }
  }
  renderAdminList();
  if (target && target.table) { A.q = target.q || ''; $('aQ').value = A.q; await loadTable(target.table); }
  else if (!A.cur) await loadTable(A.tables[0].id);
}

function renderAdminList() {
  const node = A.tables.filter(t => t.kind === 'node');
  const edge = A.tables.filter(t => t.kind === 'edge');
  const item = (t) => `<div class="a-t${t.id === A.cur ? ' on' : ''}" data-t="${esc(t.id)}">
      <span>${esc(t.title)}</span><em>${t.rows}</em></div>`;
  $('aList').innerHTML =
    `<div class="a-grp">节点（${node.length}）</div>${node.map(item).join('')}
     <div class="a-grp">关系（${edge.length}）</div>${edge.map(item).join('')}`;
  $('aList').querySelectorAll('.a-t').forEach(el => {
    el.onclick = () => { A.q = ''; $('aQ').value = ''; loadTable(el.dataset.t); };
  });
}

async function loadTable(id) {
  A.cur = id;
  const meta = A.tables.find(t => t.id === id);
  A.tableMeta = meta;
  const d = await api('/api/admin/rows', { t: id, q: A.q, limit: 120 });
  A.cols = meta.cols; A.rows = d.rows; A.total = d.total;
  $('aTitle').textContent = meta.title + '（' + id + '）';
  $('aNote').textContent = meta.kind === 'edge'
    ? `关系表 · ${meta.rel} · 一行一条边` : `节点表 · ${meta.label}`;
  $('aCount').textContent = `${A.total} 行` + (A.total > d.rows.length ? `（显示前 ${d.rows.length}）` : '');
  renderAdminList();
  renderGrid();
}

/* ---------------- 表格渲染 */
async function optsFor(label) {
  const key = label;
  if (A.opts[key]) return A.opts[key];
  try {
    const d = await api('/api/admin/opts', { label });
    A.opts[key] = d.items || [];
  } catch (e) { A.opts[key] = []; }
  return A.opts[key];
}

function cellHTML(col, val, i) {
  const v = val == null ? '' : String(val);
  const attrs = `data-i="${i}" data-c="${esc(col.name)}"`;
  if (col.long) return `<td class="wide"><textarea ${attrs} rows="1">${esc(v)}</textarea></td>`;
  return `<td><input ${attrs} value="${esc(v)}" ${col.pk ? 'class="pk"' : ''}></td>`;
}

function renderGrid() {
  const cols = A.cols;
  const head = cols.map(c => {
    const mark = c.pk ? ' ·主键' : (c.type === 'ref' ? ' ↗' : '');
    return `<th title="${esc(c.name)}${c.ref ? ' → ' + esc(c.ref) : ''}">${esc(c.cn)}${mark}</th>`;
  }).join('');
  const body = A.rows.map((r, i) => {
    const tds = cols.map(c => cellHTML(c, r[c.name], i)).join('');
    return `<tr data-i="${i}">${tds}
      <td class="act"><button class="btn mini" data-do="save" data-i="${i}">保存</button>
      <button class="btn mini danger" data-do="del" data-i="${i}">删</button></td></tr>`;
  }).join('');
  $('aGrid').innerHTML = `<table class="ag"><thead><tr>${head}<th class="act">操作</th></tr></thead>
    <tbody>${body || `<tr><td colspan="${cols.length + 1}" class="dim">这张表还没有行</td></tr>`}</tbody></table>`;
  $('aGrid').querySelectorAll('button[data-do]').forEach(b => {
    b.onclick = () => (b.dataset.do === 'save' ? saveRow(+b.dataset.i) : delRow(+b.dataset.i));
  });
  // 引用列：聚焦时拉候选，做成 datalist
  $('aGrid').querySelectorAll('input[data-c]').forEach(inp => {
    const c = cols.find(x => x.name === inp.dataset.c);
    if (!c || c.type !== 'ref' || !c.ref) return;
    inp.addEventListener('focus', async () => {
      const list = await optsFor(c.ref);
      let dl = document.getElementById('dl-' + c.ref);
      if (!dl) {
        dl = document.createElement('datalist');
        dl.id = 'dl-' + c.ref;
        dl.innerHTML = list.map(o => `<option value="${esc(o.id)}">${esc(o.name)}</option>`).join('');
        document.body.appendChild(dl);
      }
      inp.setAttribute('list', 'dl-' + c.ref);
      inp.title = c.ref + '：可选 ' + list.length + ' 个，直接输入也可';
    });
  });
}

function rowFromTR(i) {
  const tr = $('aGrid').querySelector(`tr[data-i="${i}"]`);
  const row = {};
  tr.querySelectorAll('[data-c]').forEach(el => { row[el.dataset.c] = el.value.trim(); });
  return { tr, row };
}

async function saveRow(i) {
  const { row } = rowFromTR(i);
  const r = await post('/api/admin/save', { table: A.cur, row });
  if (!r.ok) return aMsg('没存上：' + (r.error || '未知原因'), true);
  const ms = r.rebuild ? r.rebuild.ms : 0;
  aMsg(`${r.op} ${r.key || ''} · 重建 ${ms}ms` + (r.warn ? ' · ' + r.warn : ''), !!r.warn);
  if (r.warn) toast(r.warn, 4200);
  A.opts = {};
  await loadTable(A.cur);
  boot();
}

async function delRow(i) {
  const m = A.tableMeta;
  const row = Object.assign({}, A.rows[i]);
  const key = m.kind === 'node' ? row[m.key] : (row[m.a] + '|' + row[m.b]);
  if (!confirm('删除这一行？\n' + (m.kind === 'node' ? row[m.key] : key))) return;
  let r = await post('/api/admin/delete', { table: A.cur, key });
  if (!r.ok && r.need_force) {
    if (!confirm('这个节点还有别处在用：\n' + (r.error || '') + '\n\n确认连引用一起删？')) return;
    r = await post('/api/admin/delete', { table: A.cur, key, force: 1 });
  }
  if (!r.ok) return aMsg('删不掉：' + (r.error || ''), true);
  aMsg(`已删 ${r.deleted} 行` + (r.refs && r.refs.length ? '（引用：' + r.refs.join('、') + '）' : '')
       + ` · 重建 ${r.rebuild ? r.rebuild.ms : 0}ms`, r.refs && r.refs.length > 0);
  A.opts = {};
  await loadTable(A.cur);
  boot();
}

function newRow() {
  const blank = {};
  A.cols.forEach(c => { blank[c.name] = ''; });
  A.rows.unshift(blank);
  renderGrid();
  const inp = $('aGrid').querySelector('tbody tr input');
  if (inp) inp.focus();
}

async function undoLast() {
  const r = await post('/api/admin/undo', {});
  if (!r.ok) return aMsg('撤不了：' + (r.error || ''), true);
  aMsg('已撤销：' + r.undone);
  await loadTable(A.cur);
  boot();
}

/* ---------------- 抽屉里的"连一条边"（不在图上点） */
async function openEdge(uid, detail) {
  const box = $('detail');
  box.hidden = false;
  let d;
  try { d = await api('/api/admin/rels', { uid }); }
  catch (e) { return toast('读关系白名单失败：' + e.message, 3000); }
  if (!d.rels.length) return toast('这一类节点暂时没有可连的关系类型', 3000);
  const pane = document.createElement('div');
  pane.className = 'edge-pane';
  pane.innerHTML = `
    <div class="ep-h">连一条边 · 起点 <b>${esc((detail && detail.name) || uid)}</b></div>
    <div class="ep-row">
      <label>关系</label>
      <select id="ep-rel">${d.rels.map((x, i) =>
        `<option value="${i}">${x.dir === 'out' ? '本 → ' + esc(x.other_cn) : esc(x.other_cn) + ' → 本'} · ${esc(x.cn)}</option>`).join('')}</select>
    </div>
    <div class="ep-row">
      <label>另一端</label>
      <input id="ep-other" placeholder="输入名称筛选，或直接填 ID" autocomplete="off" list="ep-list">
      <datalist id="ep-list"></datalist>
    </div>
    <div class="ep-row" id="ep-wrow" hidden>
      <label>权重</label><input id="ep-w" value="1.0" size="6">
    </div>
    <div class="ep-row">
      <span class="dim" id="ep-hint"></span>
      <button class="btn mini primary" id="ep-ok">保存</button>
      <button class="btn mini" id="ep-cancel">取消</button>
    </div>`;
  box.querySelectorAll('.edge-pane').forEach(x => x.remove());
  box.insertBefore(pane, box.children[1] || null);   // 放在标题下面，不用往下滚

  const sel = $('ep-rel'), other = $('ep-other'), list = $('ep-list');
  let cur = null;
  async function pickRel() {
    cur = d.rels[+sel.value];
    const items = await optsFor(cur.other);
    list.innerHTML = items.map(o => `<option value="${esc(o.id)}">${esc(o.name)}</option>`).join('');
    $('ep-hint').textContent = `可选 ${items.length} 个${cur.other_cn}；写入 ${cur.table}`;
    $('ep-wrow').hidden = !cur.weight;
  }
  sel.onchange = pickRel;
  await pickRel();
  $('ep-ok').onclick = async () => {
    const v = other.value.trim();
    if (!v) return toast('另一端还没选', 2000);
    const row = {};
    row[cur.col] = uid; row[cur.ocol] = v;
    if (cur.weight) row[cur.weight] = $('ep-w').value.trim() || '1.0';
    const r = await post('/api/admin/save', { table: cur.table, row });
    if (!r.ok) return toast('没连上：' + r.error, 3600);
    toast(`已连：${(detail && detail.name) || uid} ${cur.dir === 'out' ? '→' : '←'} ${v} · 重建 ${r.rebuild ? r.rebuild.ms : 0}ms`, 3200);
    pane.remove();
    A.opts = {};
    if (S.terms.length) doAsk();
    showDetail(uid);
  };
  $('ep-cancel').onclick = () => pane.remove();
}

/* ---------------- 从详情跳进数据表 */
function jumpToRow(uid) {
  const guess = [
    ['SYN:', 'syndrome.csv'], ['PU:', 'pulse.csv'], ['T:', 'tongue.csv'], ['TA:', 'tongue_area.csv'],
    ['F:', 'formulas.csv'], ['H:', 'herbs.csv'], ['S:', 'symptoms.csv'], ['DIS:', 'disease.csv'],
    ['LOC:', 'location.csv'], ['NAT:', 'nature.csv'], ['P:', 'pathogenesis.csv'],
    ['DEC:', 'decoction.csv'], ['AFT:', 'aftercare.csv'], ['RCT:', 'reaction.csv'],
    ['CTR:', 'contra.csv'], ['A:', 'aliases.csv'],
    ['SHL:', 'clauses.csv'], ['JG:', 'clauses.csv'], ['WB:', 'clauses.csv'], ['BCAO:', 'clauses.csv'],
    ['NJS:', 'clauses.csv'], ['CHP:', 'chapters.csv'],
  ].find(([p]) => uid.startsWith(p));
  if (!guess) return toast('认不出这个节点属于哪张表', 2600);
  openAdmin({ table: guess[1], q: uid });
}

/* ---------------- 绑定 */
document.addEventListener('DOMContentLoaded', () => {
  const b = $('btnAdmin');
  if (b) b.onclick = () => openAdmin();
  const ac = $('aClose');
  if (ac) ac.onclick = () => { $('admin').hidden = true; A.open = false; };
  const au = $('aUndo');
  if (au) au.onclick = undoLast;
  const an = $('aNew');
  if (an) an.onclick = newRow;
  const aq = $('aQ');
  if (aq) aq.oninput = () => {
    A.q = aq.value.trim();
    clearTimeout(aq._t);
    aq._t = setTimeout(() => loadTable(A.cur), 320);
  };
});

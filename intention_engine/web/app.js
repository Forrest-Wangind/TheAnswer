'use strict';
const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));
let currentProfileId = null;
let lastSessionId = null;
let photoDataUrl = null;
let fbPhotoDataUrl = null;
let selectedRating = 4;
let selectedDomain = '英语';
let selectedLang = 'bilingual';
let editingProfileId = null;

async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  return r.json();
}
function post(path, obj) {
  return api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(obj) });
}
function fileToDataUrl(file) {
  return new Promise((resolve) => {
    if (!file) return resolve(null);
    const rd = new FileReader();
    rd.onload = () => resolve(rd.result);
    rd.readAsDataURL(file);
  });
}

// ---------- tabs ----------
$$('.tab').forEach(t => t.addEventListener('click', () => {
  $$('.tab').forEach(x => x.classList.remove('active'));
  $$('.panel').forEach(x => x.classList.remove('active'));
  t.classList.add('active');
  $('#tab-' + t.dataset.tab).classList.add('active');
  if (t.dataset.tab === 'profile') loadProfiles();
  if (t.dataset.tab === 'ask') refreshProfileSelect();
  if (t.dataset.tab === 'feedback' && lastSessionId) $('#fb-session').value = lastSessionId;
  if (t.dataset.tab === 'cards') loadCards();
  if (t.dataset.tab === 'lab') labInit();
  if (t.dataset.tab === 'history') loadHistory();
}));

// ---------- status ----------
let healthInfo = null;
async function checkHealth() {
  try {
    const h = await api('/api/health');
    healthInfo = h;
    const tag = h.token_configured ? '✓ token 已配置' : '⚠ token 未配置';
    $('#status').textContent = h.ok ? `服务在线 · ${h.backend} · ${tag}` : '服务异常';
    $('#status').style.background = h.token_configured ? 'rgba(255,255,255,.15)' : 'rgba(255,165,0,.45)';
    $('#backend-tag').textContent = `后端: ${h.backend || '?'}${h.model ? ' (' + h.model + ')' : ''}${h.token_configured ? '' : ' · 未配置token'}`;
  } catch (e) {
    $('#status').textContent = '服务离线（请先启动 server）';
  }
  loadCardsStats();
}

// ---------- cards ----------
async function loadCardsStats() {
  try {
    const d = await api('/api/cards');
    if (!d.ok) return;
    const s = d.stats;
    const el = $('#cards-stats');
    if (el) el.textContent = `卡片库：${s.count} 张 · ${s.stage === 'cold' ? '冷启动' : '已积累'} · ${Object.entries(s.domains).map(([k,v])=>k+v).join(' / ') || '空'}`;
  } catch (e) {}
}
async function loadCards() {
  try {
    const d = await api('/api/cards');
    if (!d.ok) { $('#cards-list').textContent = '加载失败'; return; }
    const s = d.stats;
    $('#cards-stats').textContent = `卡片库：${s.count} 张 · ${s.stage === 'cold' ? '冷启动' : '已积累'}`;
    const el = $('#cards-list');
    if (!d.cards.length) { el.innerHTML = '<p class="hint">卡片库为空（冷启动）。去"提问"页发一条请求，AI 会生成候选卡。</p>'; return; }
    el.innerHTML = '';
    d.cards.forEach(c => {
      const div = document.createElement('div');
      div.className = 'card-item';
      div.dataset.cardId = esc(c.card_id || '');
      const lp = c.linked_profile || {};
      div.innerHTML = `<div class="ci-head"><b>${esc(c.word_zh || c.word)}</b>
        <span class="tag">${esc(c.domain)}</span>
        ${c.confidence != null ? `<span class="tag">置信度 ${Number(c.confidence).toFixed(2)}</span>` : ''}
        <span class="tag">${esc(c.source || '')}</span>
        ${c.confirmed ? '<span class="tag ok">已确认</span>' : ''}
        <button class="tool danger ci-del" data-act="delete-card" style="margin-left:auto">删除</button></div>
        <div class="ci-hook">${esc(c.hook_one_liner || '')}</div>
        <div class="ci-meta">钩子：${esc(c.hook_type || '-')} · 用于 ${s.count ? esc((c.age_band||[]).join('/')) : '-'} · 复用 ${c.used_count || 0} 次 · ID ${esc(c.card_id || '')}</div>
        <div class="ci-link">关联画像：${esc((lp.audience||{}).role || '')} ${esc((lp.audience||{}).grade || (lp.audience||{}).age_band || '')} ↔ ${esc((lp.speaker||{}).role || '')}｜原始问题：${esc(c.linked_question || '')}</div>`;
      div.title = '点击进入详情（可编辑/保存/删除）';
      div.addEventListener('click', (ev) => {
        if (ev.target.closest('button')) return;
        openCardDetail('library', c.card_id, loadCards);
      });
      el.appendChild(div);
    });
  } catch (e) { $('#cards-list').textContent = '加载失败：' + e.message; }
}
$('#refresh-cards').addEventListener('click', loadCards);
$('#reset-cards').addEventListener('click', async () => {
  if (!confirm('确定清空卡片库、回到冷启动吗？此操作不可撤销。')) return;
  await post('/api/cards/reset', {});
  await loadCards();
  await loadCardsStats();
});
// 单卡删除（事件委托）
$('#cards-list').addEventListener('click', async (e) => {
  const btn = e.target.closest('[data-act="delete-card"]');
  if (!btn) return;
  const item = btn.closest('.card-item');
  const cid = item && item.dataset.cardId;
  const name = item ? (item.querySelector('.ci-head b')?.textContent || cid) : cid;
  if (!cid) return;
  if (!confirm(`确定删除卡片「${name}」（${cid}）？删除后不可恢复。`)) return;
  const msg = $('#cards-msg');
  const r = await post('/api/cards/delete', { card_id: cid });
  if (!r.ok) { msg.textContent = '删除失败：' + (r.error || '未知错误'); msg.classList.remove('hidden'); msg.classList.add('err'); return; }
  msg.textContent = `已删除卡片「${r.word || name}」（${cid}）✓`;
  msg.classList.remove('hidden', 'err');
  await loadCards();
  await loadCardsStats();
});

// ---------- profile ----------
$$('#domain-chips .chip').forEach(c => c.addEventListener('click', () => {
  $$('#domain-chips .chip').forEach(x => x.classList.remove('active'));
  c.classList.add('active');
  selectedDomain = c.dataset.domain;
}));

$$('#lang-chips .chip').forEach(c => c.addEventListener('click', () => {
  $$('#lang-chips .chip').forEach(x => x.classList.remove('active'));
  c.classList.add('active');
  selectedLang = c.dataset.lang;
}));

$('#save-profile').addEventListener('click', async () => {
  const profile = {
    audience: { role: $('#aud-role').value, gender: $('#aud-gender').value, birth: $('#aud-birth').value, grade: $('#aud-grade').value },
    speaker: { role: $('#spk-role').value, birth: $('#spk-birth').value, education: $('#spk-edu').value },
    domain: selectedDomain,
    answer_language: selectedLang,
  };
  if (editingProfileId) profile.profile_id = editingProfileId;
  const res = await post('/api/profiles', { profile });
  if (res.ok) {
    $('#profile-msg').textContent = editingProfileId ? '更新成功 ✓' : '保存成功 ✓';
    $('#profile-msg').classList.remove('err');
    const e = res.enriched;
    $('#profile-preview').classList.remove('hidden');
    $('#profile-preview').textContent =
      `具象化画像：受众年龄段=${e.audience.age_band}（${e.audience.stage || '未识别学段'}），` +
      `约${e.audience.age_years ?? '?'}岁，性别=${e.audience.gender || '未指定'}；` +
      `兴趣倾向参考=${e.audience.interest_hint || '-'}；` +
      `使用者表达风格=${e.speaker.expression_style}；领域=${e.domain}；` +
      `答案讲解语言=${e.answer_language === 'english' ? '全英语（仅英语类问题生效，其他学科自动回落中英结合）' : '中英结合'}` +
      (e.warnings.length ? '\n⚠ ' + e.warnings.join('\n⚠ ') : '');
    currentProfileId = res.profile.profile_id;
    exitEditMode();
    loadProfiles();
    refreshProfileSelect();
  } else {
    $('#profile-msg').textContent = '保存失败: ' + res.error;
    $('#profile-msg').classList.add('err');
  }
});

function setChipGroup(sel, attr, value) {
  let hit = false;
  $$(sel + ' .chip').forEach(c => {
    const on = c.dataset[attr] === value;
    c.classList.toggle('active', on);
    if (on) hit = true;
  });
  return hit;
}

function enterEditMode(p) {
  editingProfileId = p.profile_id;
  const a = p.audience || {}, s = p.speaker || {};
  $('#aud-role').value = a.role || '孩子';
  $('#aud-gender').value = a.gender || '';
  $('#aud-birth').value = a.birth || '';
  $('#aud-grade').value = a.grade || '';
  $('#spk-role').value = s.role || '';
  $('#spk-birth').value = s.birth || '';
  const edu = s.education || '本科';
  const eduSel = $('#spk-edu');
  if (Array.from(eduSel.options).some(o => o.value === edu)) eduSel.value = edu;
  selectedDomain = p.domain || '通用';
  setChipGroup('#domain-chips', 'domain', selectedDomain);
  selectedLang = p.answer_language || p.enriched?.answer_language || 'bilingual';
  setChipGroup('#lang-chips', 'lang', selectedLang);
  $('#save-profile').textContent = '更新画像';
  $('#cancel-edit').classList.remove('hidden');
  $('#profile-msg').textContent = `正在编辑 ${p.profile_id}（修改后点「更新画像」）`;
  $('#profile-msg').classList.remove('err');
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

function exitEditMode() {
  editingProfileId = null;
  $('#save-profile').textContent = '保存画像';
  $('#cancel-edit').classList.add('hidden');
}

$('#cancel-edit').addEventListener('click', () => {
  exitEditMode();
  $('#profile-msg').textContent = '已取消编辑';
  $('#profile-msg').classList.remove('err');
});

async function deleteProfile(p) {
  if (!confirm(`确定删除画像 ${p.profile_id}（${p.audience?.role || '受众'} ↔ ${p.speaker?.role || '使用者'}）？删除后不可恢复。`)) return;
  const res = await post('/api/profiles/delete', { profile_id: p.profile_id });
  if (!res.ok) { $('#profile-msg').textContent = '删除失败: ' + res.error; $('#profile-msg').classList.add('err'); return; }
  if (editingProfileId === p.profile_id) exitEditMode();
  if (currentProfileId === p.profile_id) { currentProfileId = null; $('#ask-profile').value = ''; }
  $('#profile-msg').textContent = '已删除 ✓';
  $('#profile-msg').classList.remove('err');
  await loadProfiles();
  await refreshProfileSelect();
}

async function loadProfiles() {
  const list = await api('/api/profiles');
  const el = $('#profile-list');
  if (!list.length) { el.textContent = '暂无画像，请先在上方填写并保存。'; return; }
  el.innerHTML = '';
  list.forEach(p => {
    const e = p.enriched || {};
    const div = document.createElement('div');
    div.className = 'profile-item' + (editingProfileId === p.profile_id ? ' editing' : '');
    const langTag = e.answer_language === 'english' ? '全英语' : '中英结合';
    div.innerHTML = `<div class="profile-main"><b>${esc(p.audience?.role || '受众')} ↔ ${esc(p.speaker?.role || '使用者')}</b>
      <div class="meta">${esc(p.domain || '')} · 受众${esc(e.audience?.age_band || '?')} · 使用者${esc(p.speaker?.education || '?')} · 讲解:${langTag} · ${esc(p.profile_id)}</div></div>
      <div class="profile-actions">
        <button class="tool" data-action="pick">选用</button>
        <button class="tool" data-action="edit">编辑</button>
        <button class="tool danger" data-action="delete">删除</button>
      </div>`;
    div.querySelector('[data-action="pick"]').addEventListener('click', (ev) => {
      ev.stopPropagation();
      currentProfileId = p.profile_id;
      $('#ask-profile').value = p.profile_id;
      alert('已选用画像 ' + p.profile_id + '，请到"提问"页。');
    });
    div.querySelector('[data-action="edit"]').addEventListener('click', (ev) => {
      ev.stopPropagation();
      enterEditMode(p);
      loadProfiles();
    });
    div.querySelector('[data-action="delete"]').addEventListener('click', (ev) => {
      ev.stopPropagation();
      deleteProfile(p);
    });
    el.appendChild(div);
  });
}

async function refreshProfileSelect() {
  const list = await api('/api/profiles');
  const sel = $('#ask-profile');
  sel.innerHTML = '';
  list.forEach(p => {
    const o = document.createElement('option');
    o.value = p.profile_id;
    const l = p.enriched?.answer_language === 'english' ? '全英语' : '中英结合';
    o.textContent = `${p.audience?.role || '受众'}(${p.enriched?.audience?.age_band || '?'}) ↔ ${p.speaker?.role || '使用者'} · ${p.domain} · ${l} · ${p.profile_id}`;
    sel.appendChild(o);
  });
  if (currentProfileId) sel.value = currentProfileId;
}

// ---------- ask ----------
$('#mic-btn').addEventListener('click', () => {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { alert('当前浏览器不支持语音识别，请用文字输入。'); return; }
  const rec = new SR();
  rec.lang = 'zh-CN';
  rec.onresult = (ev) => { $('#question').value = ev.results[0][0].transcript; };
  rec.onerror = () => alert('语音识别失败，请用文字输入。');
  rec.start();
  $('#mic-btn').textContent = '🎙 聆听中…';
  rec.onend = () => { $('#mic-btn').textContent = '🎤 语音输入'; };
});

$('#photo-input').addEventListener('change', async (e) => {
  photoDataUrl = await fileToDataUrl(e.target.files[0]);
  $('#photo-name').textContent = e.target.files[0] ? '已附加：' + e.target.files[0].name : '';
  $('#photo-preview').innerHTML = photoDataUrl ? `<img src="${photoDataUrl}" alt="附件">` : '';
  $('#photo-preview').classList.toggle('hidden', !photoDataUrl);
});

let pendingSelection = null;
$('#ask-btn').addEventListener('click', async () => {
  const question = $('#question').value.trim();
  if (!question) { $('#ask-msg').textContent = '请输入问题'; return; }
  const pid = $('#ask-profile').value;
  if (!pid) { $('#ask-msg').textContent = '请先在"画像预设"保存一个画像'; $('#ask-msg').classList.add('err'); return; }
  $('#ask-msg').textContent = '处理中…';
  $('#result-area').classList.add('hidden');
  $('#selection-area').classList.add('hidden');
  const body = { question, profile_id: pid };
  if (photoDataUrl) body.image = photoDataUrl;
  const res = await post('/api/ask', body);
  if (!res.ok) { $('#ask-msg').textContent = '失败: ' + res.error; $('#ask-msg').classList.add('err'); return; }

  if (res.need_selection) {
    $('#ask-msg').textContent = 'AI 不确定，请选择讲法'; $('#ask-msg').classList.remove('err');
    pendingSelection = { pending_id: res.pending_id, question: res.question, profile_id: pid, candidates: res.candidates };
    renderCandidates(res);
  } else {
    $('#ask-msg').textContent = '完成 ✓'; $('#ask-msg').classList.remove('err');
    lastSessionId = res.session_id;
    renderResult(res);
    loadCardsStats();
  }
});

function renderCandidates(res) {
  $('#selection-area').classList.remove('hidden');
  const d = res.decision || {};
  const assess = res.assessment ? `\n【知识水平评估】${res.assessment}` : '';
  $('#selection-hint').textContent = `AI 最高置信度 ${d.candidates && d.candidates[0] ? Number(d.candidates[0].confidence).toFixed(2) : '?'} < 阈值 ${d.threshold || '?'}，请从下列 ${res.candidates.length} 张中选一张（选中后将关联本画像与问题入库）。${assess}`;
  const el = $('#candidate-list');
  el.innerHTML = '';
  res.candidates.forEach((c, i) => {
    const div = document.createElement('div');
    div.className = 'candidate';
    div.innerHTML = `<div class="cand-head"><b>${i+1}. ${esc(c.word_zh || c.word)}</b>
      <span class="tag">${esc(c.hook_type || '')}</span>
      <span class="tag">置信度 ${c.confidence != null ? Number(c.confidence).toFixed(2) : '?'}</span></div>
      ${c.anchor ? `<div class="cand-anchor">锚点：${esc(c.anchor)}${c.anchor_reason ? '（' + esc(c.anchor_reason) + '）' : ''}</div>` : ''}
      <div class="cand-hook">${esc(c.hook_one_liner || '')}</div>
      <div class="cand-sentence">${esc(c.sentence_pattern || '')}</div>
      <button class="tool pick" data-idx="${i}">选用这张 →</button>`;
    div.querySelector('.pick').addEventListener('click', () => pickCandidate(i));
    el.appendChild(div);
  });
}

async function pickCandidate(idx) {
  if (!pendingSelection) return;
  const c = pendingSelection.candidates[idx];
  $('#selection-msg').textContent = '入库并生成答案中…';
  const res = await post('/api/cards/confirm', {
    card: c, pending_id: pendingSelection.pending_id,
    question: pendingSelection.question, profile_id: pendingSelection.profile_id,
  });
  if (!res.ok) { $('#selection-msg').textContent = '失败: ' + res.error; $('#selection-msg').classList.add('err'); return; }
  $('#selection-msg').textContent = '已选用并入库 ✓'; $('#selection-msg').classList.remove('err');
  $('#selection-area').classList.add('hidden');
  lastSessionId = res.session_id;
  renderResult(res);
  loadCardsStats();
}

function renderResult(res) {
  const intent = res.intent;
  $('#result-area').classList.remove('hidden');
  $('#orig-text').textContent = intent.original;
  $('#conc-text').textContent = intent.concretized;
  // 语言模式：全英文模式下 concretized 已改写为纯英文交付提示词
  const isEnDelivery = intent.delivery_language === 'english';
  $('#conc-lang-tag').textContent = isEnDelivery ? '全英文交付提示词 · 可复制给下游 AI' : '可复制给下游 AI';
  const note = $('#delivery-note');
  if (isEnDelivery) {
    const meta = intent.delivery_meta || {};
    const method = meta.method === 'ai_rewrite' ? 'AI 改写为纯英文' : '确定性英文模板兜底';
    note.textContent = `全英文模式：已改写为纯英文交付提示词（${method}，尝试 ${meta.attempts || 1} 次，汉字检查：${meta.has_cjk ? '仍有残留' : '通过 ✓'}）。`
      + `旁白/字幕均被要求只用英文；可直接复制到下游视频/图片 AI。`;
    note.classList.remove('hidden');
  } else {
    note.classList.add('hidden');
  }
  if (intent.concretized_zh) {
    $('#conc-zh-wrap').classList.remove('hidden');
    $('#conc-zh-text').textContent = intent.concretized_zh;
  } else {
    $('#conc-zh-wrap').classList.add('hidden');
  }
  const tb = $('#changes-table tbody');
  tb.innerHTML = '';
  (intent.changes || []).forEach(c => {
    const tr = document.createElement('tr');
    tr.innerHTML = `<td>${esc(c.from)}</td><td>${esc(c.to)}</td><td>${esc(c.reason)}</td><td>${esc(c.source || '')}</td>`;
    tb.appendChild(tr);
  });
  const ev = intent.evidence || {};
  const routeMap = { library: '库内复用', ai_auto: 'AI生成·自动采纳', user_selected: '用户选用入库', fallback: '规则兜底', skip: '非任务跳过' };
  const routeTag = res.route ? `【${routeMap[res.route] || res.route}】` : '';
  const confTag = ev.confidence != null ? `｜置信度 ${Number(ev.confidence).toFixed(2)}` : '';
  const anchorTag = ev.anchor ? `\n【具体锚点】${ev.anchor}${ev.anchor_reason ? '（' + ev.anchor_reason + '）' : ''}` : '';
  const assessTag = res.assessment ? `\n【知识水平评估】${res.assessment}` : '';
  $('#evidence').textContent = (ev.matched_card_id
    ? `${routeTag}讲法卡 ${ev.matched_card_id}｜钩子：${ev.hook_type || '-'}${confTag}｜理由：${ev.match_reason || ''}｜先备认知：${(ev.prior_knowledge || []).join('、')}`
    : (routeTag + (ev.match_reason || '未命中讲法卡'))) + anchorTag + assessTag;
  $('#warnings').textContent = (intent.warnings || []).length ? '⚠ ' + intent.warnings.join(' ｜ ') : '';
  $('#answer-text').textContent = res.answer;
  const langLabel = res.answer_language === 'english' ? '全英语讲解' : '中英结合讲解';
  const gd = res.language_decision;
  let langTag = '后端: ' + res.backend + ' · ' + langLabel;
  if (gd) {
    const cfg = gd.configured === 'english' ? '全英语' : '中英结合';
    langTag += `（画像=${cfg}`;
    if (gd.downgraded) langTag += ' · 因非英语学科已回落';
    langTag += ` · 学科=${gd.domain || '通用'}）`;
  }
  $('#backend-tag').textContent = langTag;
  // 回落原因显式展示，便于理解"为什么选了全英语却是中英结合"
  if (gd && gd.downgraded && gd.reason) {
    const w = $('#warnings');
    w.textContent = (w.textContent ? w.textContent + ' ｜ ' : '') + 'ℹ ' + gd.reason;
  }
  $('#fb-session').value = res.session_id;
}
function esc(s) { const d = document.createElement('div'); d.textContent = s ?? ''; return d.innerHTML; }

$('#go-feedback').addEventListener('click', () => {
  $$('.tab').forEach(x => x.classList.remove('active'));
  $$('.panel').forEach(x => x.classList.remove('active'));
  document.querySelector('.tab[data-tab="feedback"]').classList.add('active');
  $('#tab-feedback').classList.add('active');
  $('#fb-session').value = lastSessionId || '';
});

// ---------- feedback ----------
$$('#rating button').forEach(b => b.addEventListener('click', () => {
  $$('#rating button').forEach(x => x.classList.remove('sel'));
  b.classList.add('sel');
  selectedRating = Number(b.dataset.r);
}));
$('#fb-photo').addEventListener('change', async (e) => {
  fbPhotoDataUrl = await fileToDataUrl(e.target.files[0]);
  $('#fb-photo-name').textContent = e.target.files[0] ? '已附加：' + e.target.files[0].name : '';
});
$('#fb-submit').addEventListener('click', async () => {
  const fb = {
    session_id: $('#fb-session').value.trim(),
    rating: selectedRating,
    text: $('#fb-text').value.trim(),
  };
  if (fbPhotoDataUrl) fb.image = fbPhotoDataUrl;
  const res = await post('/api/feedback', { feedback: fb });
  $('#fb-msg').textContent = res.ok ? '反馈已记录 ✓' : ('失败: ' + res.error);
  $('#fb-msg').classList.toggle('err', !res.ok);
  if (res.ok) { $('#fb-text').value = ''; $('#fb-photo-name').textContent = ''; }
});

// ---------- tests ----------
let _lastTestResult = null;

// 把后端 summary 里的一组「定义」渲染成 ID 前缀图例
function renderIdLegend(def) {
  const ul = $('#id-prefix-legend');
  if (!ul || !def) return;
  ul.innerHTML = '';
  Object.keys(def).forEach(k => {
    const li = document.createElement('li');
    li.innerHTML = `<code>${esc(k)}</code> ${esc(String(def[k]).replace(/^[^=]*=\s*/, ''))}`;
    ul.appendChild(li);
  });
}

function renderTestSummary(s) {
  const box = $('#test-summary');
  box.classList.remove('hidden');
  const rate = s.card_match_rate ?? '—';
  const detail = s.card_match_detail || {};
  const passRate = s.total ? Math.round(100 * s.passed / s.total) : 0;
  box.innerHTML = `
    <div class="summary-grid">
      <div class="summary-item"><b>${s.total}</b><span>用例总数</span></div>
      <div class="summary-item ok"><b>${s.passed}</b><span>通过（${passRate}%）</span></div>
      <div class="summary-item ${s.failed ? 'bad' : ''}"><b>${s.failed}</b><span>失败</span></div>
      <div class="summary-item" title="${esc(s.card_match_def || '')}">
        <b>${esc(rate)}</b><span>讲法卡命中率 ⓘ</span>
      </div>
      <div class="summary-item"><b>${esc(s.backend ? s.backend.split('（')[0] : '—')}</b><span>答案后端</span></div>
    </div>
    <p class="hint rate-def">讲法卡命中率口径：${esc(s.card_match_def || '暂无说明')}</p>
    ${detail.hit !== undefined ? `<p class="hint">命中 ${detail.hit} / 具象化问答 ${detail.denominator} 条；其中 ${detail.fallback} 条走规则兜底（不计为命中）。</p>` : ''}`;
}

function renderTestTable(res) {
  const wrap = $('#test-table-wrap');
  wrap.classList.remove('hidden');
  const s = res.summary || {};
  const cases = res.cases || [];

  // 流程下拉：用 flow_desc 给出中文说明
  const flowSel = $('#filter-flow');
  flowSel.innerHTML = '<option value="">全部流程</option>';
  const flowDesc = s.flow_desc || {};
  Object.keys(s.flow_coverage || {}).sort().forEach(f => {
    const o = document.createElement('option');
    o.value = f;
    o.textContent = `${f}（${flowDesc[f] || f}）`;
    flowSel.appendChild(o);
  });

  $('#table-count').textContent = `共 ${cases.length} 条`;
  drawRows();
}

function drawRows() {
  const res = _lastTestResult;
  if (!res) return;
  const cases = res.cases || [];
  const flowDesc = (res.summary || {}).flow_desc || {};
  const fFlow = $('#filter-flow').value;
  const fResult = $('#filter-result').value;
  const kw = ($('#filter-kw').value || '').trim().toLowerCase();

  const shown = cases.filter(c => {
    if (fFlow && c.flow !== fFlow) return false;
    if (fResult === 'pass' && !c.pass) return false;
    if (fResult === 'fail' && c.pass) return false;
    if (kw) {
      const hay = [c.id, c.question, c.group, c.scene_category, c.domain].join(' ').toLowerCase();
      if (hay.indexOf(kw) === -1) return false;
    }
    return true;
  });

  const box = $('#test-table');
  box.innerHTML = '';
  $('#table-count').textContent = `显示 ${shown.length} / ${cases.length} 条`;
  if (!shown.length) {
    box.innerHTML = '<p class="hint">没有符合条件的用例。</p>';
    return;
  }

  shown.forEach(c => {
    const div = document.createElement('div');
    div.className = 'test-row' + (c.pass ? '' : ' row-fail');
    const asserts = c.assertions || [];
    const assertHtml = asserts.map(a => `
      <li class="${a.pass ? 'a-ok' : 'a-bad'}">
        <span class="a-flag">${a.pass ? '✓' : '✗'}</span>
        ${esc(a.name)}：<span class="a-val">期望 ${esc(String(a.expect))}</span> / <span class="a-val">实际 ${esc(String(a.actual))}</span>
      </li>`).join('');
    const meta = [
      c.group ? esc(c.group) : '',
      c.audience_age_band ? `年龄段 ${esc(c.audience_age_band)}` : '',
      c.audience_gender && c.audience_gender !== '未指定' ? `性别 ${esc(c.audience_gender)}` : '',
      c.used_card ? '用上讲法卡' : '未用讲法卡'
    ].filter(Boolean).join(' ｜ ');
    const matched = c.matched_card_id || c.evidence?.matched_card_id;

    div.innerHTML = `
      <details class="case-detail">
        <summary>
          <span class="${c.pass ? 'pass' : 'fail'}">${c.pass ? 'PASS' : 'FAIL'}</span>
          <b>${esc(c.id)}</b>
          <span class="case-q">${esc(c.question)}</span>
        </summary>
        <div class="case-body">
          <div class="case-flow">流程：${esc(c.flow)} — ${esc(flowDesc[c.flow] || c.flow || '—')}</div>
          <div class="hint">${meta}</div>
          <div class="assert-title">判定依据（${asserts.filter(a => a.pass).length}/${asserts.length} 断言成立）：</div>
          <ul class="assert-list">${assertHtml || '<li class="hint">无断言</li>'}</ul>
          ${c.failures && c.failures.length ? `<div class="case-fail">失败原因：${esc(c.failures.join('；'))}</div>` : ''}
          ${c.concretized ? `<div class="c">具象化：${esc(c.concretized)}</div>` : ''}
          <div class="hint">命中卡：${esc(matched || '无（兜底/不涉及）')}${(c.warnings||[]).length ? ' ｜ ⚠ ' + esc(c.warnings.join('；')) : ''}</div>
        </div>
      </details>`;
    box.appendChild(div);
  });
}

$('#run-tests').addEventListener('click', async () => {
  $('#test-msg').textContent = '运行中…';
  try {
    // 通过后端代理触发测试脚本
    const res = await post('/api/run-tests', {});
    if (!res.ok) { $('#test-msg').textContent = '失败: ' + res.error; return; }
    $('#test-msg').textContent = '完成 ✓';
    _lastTestResult = res;
    renderIdLegend((res.summary || {}).id_prefix_def);
    renderTestSummary(res.summary || {});
    renderTestTable(res);
  } catch (e) {
    $('#test-msg').textContent = '失败: ' + e.message;
  }
});

['#filter-flow', '#filter-result', '#filter-kw'].forEach(sel => {
  const el = $(sel);
  if (el) el.addEventListener(sel === '#filter-kw' ? 'input' : 'change', drawRows);
});

// ==================== 卡片实验台 (card lab) ====================
let labLabels = null;
let labCards = [];

function esc2(s){ return String(s==null?'':s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function fitLabel(fit){
  if(!fit) return '<span class="lab-fit fit-unknown">适配度缺失</span>';
  const uni=!!fit.is_universal;
  const ages=(fit.age_bands||[]).join('、')||'全龄';
  const gen=(fit.genders||[]).join('、')||'不限性别';
  const ints=(fit.interests||[]).join('、')||'不限兴趣';
  return `<span class="lab-fit ${uni?'fit-universal':'fit-specific'}">${uni?'通用卡':'受众专属'}</span>
    <span class="lab-fit-meta">适龄 ${esc2(ages)} · ${esc2(gen)} · ${esc2(ints)}</span>`;
}
function verdictBadge(v){
  const map={fit:['恰好适配','v-fit'],too_hard:['偏难','v-hard'],too_easy:['过易','v-easy'],pending:['待审核','v-pending']};
  const [t,c]=map[v]||['待审核','v-pending'];
  return `<span class="lab-verdict ${c}">${t}</span>`;
}
function msg(el, text, isErr){ el.textContent=text; el.className='msg'+(isErr?' err':''); }

async function labInit(){
  try{
    const [trainRes, stageRes, labelRes] = await Promise.all([
      api('/api/lab/training-set'), api('/api/lab/staging'), api('/api/lab/labels')
    ]);
    labLabels = labelRes;
    renderTraining(trainRes.items||[]);
    renderLabels(labelRes);
    renderStaging(stageRes.cards||[], stageRes.overview||{});
  }catch(e){ /* 页面首次加载，静默失败可接受，用户点刷新会重试 */ }
}

function renderTraining(items){
  $('#lab-train-count').textContent = `（${items.length} 条 · 年龄段/性别/兴趣 + 简单问题）`;
  if(!items.length){ $('#lab-training').innerHTML='<p class="hint">暂无训练数据</p>'; return; }
  let h='<table><thead><tr><th>编号</th><th>受众</th><th>学科/知识点</th><th>简单问题</th></tr></thead><tbody>';
  for(const it of items){
    const a=it.audience||{};
    h+=`<tr><td><code>${esc2(it.id)}</code></td>
      <td>${esc2(a.age_band)} · ${esc2(a.gender||'未指定')} · ${esc2(a.interest||'未指定')}</td>
      <td>${esc2(it.subject||'通用')} / ${esc2(it.knowledge_point||'')}</td>
      <td>${esc2(it.question||'')}</td></tr>`;
  }
  h+='</tbody></table>';
  $('#lab-training').innerHTML=h;
}

function renderLabels(labels){
  if(!labels || !(labels.age_bands||[]).length){ return; }
  $('#lab-labels-view').classList.remove('hidden');
  $('#lab-labels-view').innerHTML=`<div class="lab-labels">
    <b>受众适配标签库</b>（AI 生成，卡片适配度从中取值）：
    <div class="lab-label-row"><span>年龄段</span> ${(labels.age_bands||[]).map(x=>`<span class="lab-chip">${esc2(x)}</span>`).join('')}</div>
    <div class="lab-label-row"><span>兴趣</span> ${(labels.interests||[]).map(x=>`<span class="lab-chip">${esc2(x)}</span>`).join('')}</div>
  </div>`;
}

function renderStaging(cards, overview){
  labCards = cards;
  const ov=overview||{};
  const byFit=ov.by_fit||{}, byStatus=ov.by_status||{};
  $('#lab-stage-stats').textContent = `暂存 ${ov.staging_count||cards.length} 张 · 通用 ${byFit['通用卡']||0} / 专属 ${byFit['受众专属卡']||0} · 已审 ${byStatus['reviewed']||0}`;
  const box=$('#lab-staging');
  if(!cards.length){ box.innerHTML='<p class="hint">暂存区为空，请先执行上一步“AI 生成卡片”。</p>'; return; }
  let h='';
  for(const c of cards){
    const rv=c.ai_review;
    const v=rv?rv.verdict:'pending';
    const checked = rv && rv.verdict==='fit' ? false : false; // 默认全部不勾选，人工决定
    h+=`<div class="lab-case ${rv?'is-reviewed':''}">
      <div class="lab-case-head">
        <label class="lab-pick"><input type="checkbox" class="lab-check" value="${esc2(c.card_id)}" ${checked?'checked':''}> 选</label>
        <b>${esc2(c.word||'')}</b><span class="muted">${esc2(c.word_zh||'')}</span>
        <span class="tag">${esc2(c.domain||'')}</span>
        ${verdictBadge(v)}
      </div>
      <div class="lab-fit-row">${fitLabel(c.audience_fit)}</div>
      <div class="lab-q">关联问题：${esc2(c.linked_question||'')} <span class="muted">（${esc2((c.linked_audience||{}).age_band||'')} / ${esc2((c.linked_audience||{}).gender||'')} / ${esc2((c.linked_audience||{}).interest||'')}）</span></div>
      <div class="lab-hook">${esc2(c.hook_one_liner||'')}</div>
      <div class="lab-anchor">锚点：${esc2(c.anchor||'')} <span class="muted">— ${esc2(c.anchor_reason||'')}</span></div>
      <div class="lab-sentence">跟读句：${esc2(c.sentence_pattern||'')}</div>
      ${rv?`<div class="lab-review">
        <div><b>审核理由：</b>${esc2(rv.reason||'')} <span class="muted">（难度：${esc2(rv.difficulty_fit||'')}）</span></div>
        ${(rv.issues||[]).length?`<div class="lab-issues">⚠ ${esc2(rv.issues.join('；'))}</div>`:''}
        <div class="lab-suggestion"><b>建议：</b>${esc2(rv.suggestion||'')}</div>
      </div>`:''}
      <div class="lab-case-foot"><code>${esc2(c.card_id)}</code> · 置信度 ${c.confidence!=null?Number(c.confidence).toFixed(2):'?'} · 状态 ${esc2(c.status||'')}</div>
    </div>`;
  }
  box.innerHTML=h;
  // 点击暂存卡（避开 checkbox / 按钮）进入详情：可编辑、保存、删除
  Array.from(box.querySelectorAll('.lab-case')).forEach((node) => {
    node.title = '点击进入详情（可编辑/保存/删除）';
    node.addEventListener('click', (ev) => {
      if (ev.target.closest('input, button, label')) return;
      const id = (node.querySelector('.lab-case-foot code')?.textContent || '').trim();
      if (id) openCardDetail('staging', id, async () => {
        const st = await api('/api/lab/staging');
        renderStaging(st.cards || [], st.overview);
      });
    });
  });
}

$('#lab-gen-labels').addEventListener('click', async () => {
  msg($('#lab-gen-msg'),'生成标签中…');
  try{
    const r=await post('/api/labels/generate',{});
    if(!r.ok){ msg($('#lab-gen-msg'),'失败: '+r.error,true); return; }
    labLabels=r; renderLabels(r);
    msg($('#lab-gen-msg'),'标签已生成 ✓');
  }catch(e){ msg($('#lab-gen-msg'),'失败: '+e.message,true); }
});

$('#lab-gen').addEventListener('click', async () => {
  const btn=$('#lab-gen'); btn.disabled=true;
  msg($('#lab-gen-msg'),'AI 生成中（每条训练数据 2 张卡，可能耗时）…');
  try{
    const limit=parseInt($('#lab-limit').value,10)||null;
    const r=await post('/api/lab/generate',{limit});
    if(!r.ok){ msg($('#lab-gen-msg'),'失败: '+r.error,true); btn.disabled=false; return; }
    let t=`生成 ${r.generated} 张，已进暂存区（未入库）✓`;
    if(r.errors&&r.errors.length) t+=` · ${r.errors.length} 条失败`;
    msg($('#lab-gen-msg'),t, !!(r.errors&&r.errors.length));
    const st=await api('/api/lab/staging');
    renderStaging(st.cards||[],st.overview||{});
  }catch(e){ msg($('#lab-gen-msg'),'失败: '+e.message,true); }
  finally{ btn.disabled=false; }
});

$('#lab-review').addEventListener('click', async () => {
  const btn=$('#lab-review'); btn.disabled=true;
  msg($('#lab-review-msg'),'AI 审核中…');
  try{
    const r=await post('/api/lab/review',{});
    if(!r.ok){ msg($('#lab-review-msg'),'失败: '+r.error,true); btn.disabled=false; return; }
    const vc=r.verdict_count||{};
    msg($('#lab-review-msg'),`审核 ${r.reviewed} 张：恰好 ${vc.fit||0} / 偏难 ${vc.too_hard||0} / 过易 ${vc.too_easy||0} ✓`);
    const st=await api('/api/lab/staging');
    renderStaging(st.cards||[],st.overview||{});
  }catch(e){ msg($('#lab-review-msg'),'失败: '+e.message,true); }
  finally{ btn.disabled=false; }
});

$('#lab-refresh').addEventListener('click', async () => {
  const st=await api('/api/lab/staging');
  renderStaging(st.cards||[],st.overview||{});
  const tr=await api('/api/lab/training-set');
  renderTraining(tr.items||[]);
});

$('#lab-reset').addEventListener('click', async () => {
  if(!confirm('确定清空暂存区？正式卡片库不受影响。')) return;
  await post('/api/lab/reset',{});
  renderStaging([],{});
  msg($('#lab-review-msg'),'暂存区已清空');
});

$('#lab-select-fit').addEventListener('change', (e) => {
  const on=e.target.checked;
  $$('.lab-check').forEach(cb=>{
    const card=labCards.find(c=>c.card_id===cb.value);
    if(card && card.ai_review && card.ai_review.verdict==='fit') cb.checked=on;
  });
});

$('#lab-confirm').addEventListener('click', async () => {
  const ids=$$('.lab-check:checked').map(cb=>cb.value);
  if(!ids.length){ msg($('#lab-confirm-msg'),'请先勾选要入库的卡片',true); return; }
  if(!confirm(`确认将 ${ids.length} 张卡片写入正式卡片库？`)) return;
  const btn=$('#lab-confirm'); btn.disabled=true;
  msg($('#lab-confirm-msg'),'入库中…');
  try{
    const r=await post('/api/lab/confirm',{card_ids:ids});
    if(!r.ok){ msg($('#lab-confirm-msg'),'失败: '+r.error,true); btn.disabled=false; return; }
    msg($('#lab-confirm-msg'),`已确认 ${r.confirmed} 张入库 ✓`);
    $('#lab-confirm-result').classList.remove('hidden');
    $('#lab-confirm-result').innerHTML=`<div class="rate-def">✅ ${r.confirmed} 张卡片已写入正式库 <code>data/cards.json</code>。当前库内共 <b>${(r.library_stats||{}).count||0}</b> 张。暂存区剩余 ${(r.overview||{}).staging_count||0} 张（状态标记为已确认，可清空）。</div>`;
    const st=await api('/api/lab/staging');
    renderStaging(st.cards||[],st.overview||{});
    loadCardsStats();
  }catch(e){ msg($('#lab-confirm-msg'),'失败: '+e.message,true); }
  finally{ btn.disabled=false; }
});

$('#copy-conc').addEventListener('click', async () => {
  const text = $('#conc-text').textContent || '';
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
  } catch (e) {
    const ta = document.createElement('textarea');
    ta.value = text; document.body.appendChild(ta); ta.select();
    document.execCommand('copy'); document.body.removeChild(ta);
  }
  const btn = $('#copy-conc');
  const old = btn.textContent;
  btn.textContent = '已复制 ✓';
  setTimeout(() => { btn.textContent = old; }, 1500);
});

// ---------- 具象化意图历史 ----------
let histCache = [];
const ROUTE_LABEL = {
  library: '库内复用', ai_auto: 'AI生成·自动采纳', user_selected: '用户选用入库',
  fallback: '规则兜底', skip: '非任务跳过', select: '待选卡',
};
async function loadHistory() {
  const msg = $('#hist-msg'); msg.textContent = '加载中…'; msg.classList.remove('err');
  try {
    const r = await api('/api/sessions');
    if (!r.ok) throw new Error(r.error || '加载失败');
    histCache = r.sessions || [];
    msg.textContent = '';
    renderHistory();
  } catch (e) {
    msg.textContent = '加载失败: ' + e.message; msg.classList.add('err');
    $('#hist-count').textContent = '—';
    $('#hist-list').innerHTML = '';
  }
}
function renderHistory() {
  const kw = ($('#hist-search').value || '').trim().toLowerCase();
  const rows = kw
    ? histCache.filter(s => ((s.question || '') + ' ' + (s.concretized_preview || '')).toLowerCase().includes(kw))
    : histCache;
  $('#hist-count').textContent = `共 ${histCache.length} 条记录${kw ? `，命中 ${rows.length} 条` : ''}（按时间倒序）`;
  const el = $('#hist-list');
  if (!rows.length) { el.innerHTML = `<p class="hint">${kw ? '没有匹配的记录。' : '暂无历史记录，先在「提问 & 具象化」生成一次吧。'}</p>`; return; }
  el.innerHTML = '';
  rows.forEach(s => {
    const div = document.createElement('div');
    div.className = 'hist-item';
    const langTag = s.answer_language === 'english' ? '全英语' : '中英结合';
    const downTag = s.downgraded ? ' · 已回落' : '';
    const route = ROUTE_LABEL[s.route] || s.route || '-';
    const cardTag = s.card_id ? ` · 卡 ${esc(s.card_id)}` : '';
    div.innerHTML = `<div class="hist-head">
        <span class="hist-time">${esc(s.created_at || '')}</span>
        <span class="tag">${esc(route)}</span>
        <span class="tag">${esc(s.domain || '通用')}</span>
        <span class="tag">${esc(langTag + downTag)}</span>
        <span class="muted">${esc(s.profile_id || '无画像')}${esc(cardTag)}</span>
      </div>
      <div class="hist-q">${esc(s.question || '')}</div>
      <div class="hist-preview">${esc(s.concretized_preview || '（无具象化意图）')}</div>
      <div class="hist-actions">
        <button class="tool" data-act="detail">查看详情</button>
        <button class="tool danger" data-act="delete">删除</button>
      </div>`;
    div.querySelector('[data-act="detail"]').addEventListener('click', () => showHistoryDetail(s.session_id));
    div.querySelector('[data-act="delete"]').addEventListener('click', () => deleteHistory(s.session_id));
    el.appendChild(div);
  });
}
async function showHistoryDetail(sid) {
  const box = $('#hist-detail');
  box.classList.remove('hidden');
  box.innerHTML = '<p class="hint">加载详情中…</p>';
  try {
    const r = await api('/api/sessions/' + encodeURIComponent(sid));
    if (!r.ok) throw new Error(r.error || '加载失败');
    const s = r.session, intent = s.intent || {};
    const ev = intent.evidence || {};
    const gd = s.language_decision || {};
    let html = `<div class="hist-detail-head"><b>会话详情</b> <span class="muted">${esc(sid)}</span></div>`;
    html += detailRow('原问题', s.question);
    html += detailRow('具象化意图' + (intent.delivery_language === 'english' ? '（英文交付提示词）' : ''), intent.concretized);
    if (intent.concretized_zh) html += detailRow('原始中文意图', intent.concretized_zh);
    const changesHtml = (intent.changes || []).map(c =>
      `<tr><td>${esc(c.from)}</td><td>${esc(c.to)}</td><td>${esc(c.reason)}</td><td>${esc(c.source || '')}</td></tr>`).join('');
    if (changesHtml) html += `<div class="detail-label">改动说明</div><table class="detail-table"><thead><tr><th>从</th><th>到</th><th>为什么</th><th>来源</th></tr></thead><tbody>${changesHtml}</tbody></table>`;
    if (ev.matched_card_id || ev.anchor) {
      const bits = [];
      if (ev.matched_card_id) bits.push(`讲法卡 ${esc(ev.matched_card_id)}`);
      if (ev.anchor) bits.push(`锚点 ${esc(ev.anchor)}`);
      if (ev.hook_type) bits.push(`钩子 ${esc(ev.hook_type)}`);
      if (ev.confidence != null) bits.push(`置信度 ${Number(ev.confidence).toFixed(2)}`);
      if (ev.match_reason) bits.push(`理由 ${esc(ev.match_reason)}`);
      html += detailRow('证据', bits.join(' ｜ '));
    }
    if (Object.keys(gd).length) html += detailRow('语言决策',
      `画像=${esc(gd.configured === 'english' ? '全英语' : '中英结合')} · 生效=${esc(gd.language === 'english' ? '全英语' : '中英结合')} · 学科=${esc(gd.domain || '通用')}${gd.downgraded ? ' · 已回落' : ''}　${esc(gd.reason || '')}`);
    if ((intent.warnings || []).length) html += detailRow('告警', intent.warnings.join(' ｜ '));
    html += detailRow('答案', s.answer);
    html += `<div class="hist-detail-foot"><button class="tool" id="hist-copy">复制具象化意图</button>
      <button class="tool" id="hist-copy-ans">复制答案</button>
      <button class="tool" id="hist-close">收起</button></div>`;
    box.innerHTML = html;
    const conc = intent.concretized || '';
    $('#hist-copy').addEventListener('click', () => copyText(conc, $('#hist-copy')));
    $('#hist-copy-ans').addEventListener('click', () => copyText(s.answer || '', $('#hist-copy-ans')));
    $('#hist-close').addEventListener('click', () => box.classList.add('hidden'));
    box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  } catch (e) {
    box.innerHTML = `<p class="err">加载失败: ${esc(e.message)}</p>`;
  }
}
function detailRow(label, text) {
  return `<div class="detail-label">${esc(label)}</div><pre class="detail-value">${esc(text || '—')}</pre>`;
}
function copyText(text, btn) {
  if (!text) return;
  const done = () => { const o = btn.textContent; btn.textContent = '已复制 ✓'; setTimeout(() => btn.textContent = o, 1500); };
  navigator.clipboard.writeText(text).then(done).catch(() => {
    const ta = document.createElement('textarea'); ta.value = text; document.body.appendChild(ta); ta.select();
    document.execCommand('copy'); document.body.removeChild(ta); done();
  });
}
async function deleteHistory(sid) {
  if (!confirm(`确定删除这条历史记录（${sid}）？不可恢复。`)) return;
  const r = await post('/api/sessions/delete', { session_id: sid });
  const msg = $('#hist-msg');
  if (!r.ok) { msg.textContent = '删除失败: ' + r.error; msg.classList.add('err'); return; }
  msg.textContent = '已删除 ✓'; msg.classList.remove('err');
  $('#hist-detail').classList.add('hidden');
  await loadHistory();
}
$('#hist-refresh').addEventListener('click', loadHistory);
$('#hist-search').addEventListener('input', renderHistory);
$('#hist-clear').addEventListener('click', async () => {
  if (!confirm(`确定清空全部 ${histCache.length} 条历史记录？此操作不可恢复。`)) return;
  const r = await post('/api/sessions/clear', {});
  const msg = $('#hist-msg');
  if (!r.ok) { msg.textContent = '清空失败: ' + r.error; msg.classList.add('err'); return; }
  msg.textContent = `已清空 ${r.cleared} 条 ✓`; msg.classList.remove('err');
  $('#hist-detail').classList.add('hidden');
  await loadHistory();
});

// ---------- 卡片详情弹窗（入库库 / 实验台暂存区共用） ----------
let cardModalState = null; // {source, cardId, refresh}

// 可编辑字段配置：[key, label, 类型(text/textarea/number), 分组]
const CARD_EDIT_FIELDS = [
  ['word', '目标词/概念 (word)', 'text', '身份与定位'],
  ['word_zh', '中文解释 (word_zh)', 'text', '身份与定位'],
  ['domain', '学科 (domain)', 'text', '身份与定位'],
  ['hook_type', '钩子类型 (hook_type)', 'text', '身份与定位'],
  ['anchor', '类比锚点 (anchor)', 'text', '类比钩子'],
  ['anchor_reason', '锚点理由 (anchor_reason)', 'textarea', '类比钩子'],
  ['hook_one_liner', '一句话钩子 (hook_one_liner)', 'textarea', '类比钩子'],
  ['hook_explain', '钩子说明 (hook_explain)', 'textarea', '类比钩子'],
  ['sentence_pattern', '跟读短句 (sentence_pattern)', 'text', '教学内容'],
  ['prior_knowledge', '先备认知 (每行一条)', 'textarea', '教学内容'],
  ['story_scene', '画面描述 (story_scene)', 'textarea', '教学内容'],
  ['close_up_shot', '特写镜头 (close_up_shot)', 'textarea', '教学内容'],
  ['teaching_beats', '教学节拍 (每行一条)', 'textarea', '教学内容'],
  ['age_band', '适用年龄段 (逗号或换行)', 'text', '适用参数'],
  ['confidence', '置信度 0-1 (confidence)', 'number', '适用参数'],
];
const GEN_PARAM_FIELDS = [
  ['asset_type', '素材类型'], ['style', '画风'],
  ['duration_sec', '时长(秒)'], ['ratio', '宽高比'],
];

function cardFieldVal(card, key){
  const v = card[key];
  if (Array.isArray(v)) return v.join('\n');
  if (v == null) return '';
  return String(v);
}

async function openCardDetail(source, cardId, refresh){
  try {
    const r = await api(`/api/card/detail?source=${encodeURIComponent(source)}&id=${encodeURIComponent(cardId)}`);
    if(!r.ok){ alert('加载详情失败：' + (r.error||'未知错误')); return; }
    cardModalState = {source, cardId, refresh};
    const c = r.card;
    $('#card-modal-title').textContent = `卡片详情 · ${c.word_zh || c.word || cardId}`;
    // 元数据（只读）
    const meta = [
      ['ID', c.card_id], ['来源', c.source], ['阶段', c.stage],
      ['状态', c.status], ['确认', c.confirmed ? '已入库' : '未确认'],
      ['复用次数', c.used_count], ['创建于', c.created_at || c.generated_at],
    ].filter(([k,v]) => v != null && v !== '');
    $('#card-modal-meta').innerHTML = meta.map(([k,v]) =>
      `<span class="tag">${esc2(k)}：${esc2(String(v))}</span>`).join('');
    // 可编辑表单，按分组
    let html = '', lastGroup = '';
    for(const [key,label,type,group] of CARD_EDIT_FIELDS){
      if(group !== lastGroup){ html += `<div class="cf-group">${esc2(group)}</div>`; lastGroup = group; }
      const val = esc2(cardFieldVal(c, key));
      const attrs = type==='number' ? 'step="0.01" min="0" max="1"' : '';
      html += `<label class="cf-field"><span>${esc2(label)}</span>` +
        (type==='textarea'
          ? `<textarea data-cf="${key}" rows="2" ${attrs}>${val}</textarea>`
          : `<input data-cf="${key}" type="${type}" value="${val}" ${attrs}>`) +
        `</label>`;
    }
    // 生成参数
    const gp = c.gen_params || {};
    html += `<div class="cf-group">生成参数 (gen_params)</div><div class="cf-grid">`;
    for(const [key,label] of GEN_PARAM_FIELDS){
      html += `<label class="cf-field"><span>${esc2(label)}</span><input data-gp="${key}" type="text" value="${esc2(gp[key]==null?'':String(gp[key]))}"></label>`;
    }
    html += `</div>`;
    // 暂存卡：适配度字段
    if(source==='staging' && c.audience_fit){
      const fit = c.audience_fit;
      html += `<div class="cf-group">受众适配度 (audience_fit)</div><div class="cf-grid">`;
      html += `<label class="cf-check"><input data-fit-bool="is_universal" type="checkbox" ${fit.is_universal?'checked':''}> 通用卡 (is_universal)</label>`;
      html += `<label class="cf-field"><span>适合年龄段 (逗号分隔)</span><input data-fit-list="age_bands" type="text" value="${esc2((fit.age_bands||[]).join(', '))}"></label>`;
      html += `<label class="cf-field"><span>适合性别 (逗号分隔)</span><input data-fit-list="genders" type="text" value="${esc2((fit.genders||[]).join(', '))}"></label>`;
      html += `<label class="cf-field"><span>适合兴趣 (逗号分隔)</span><input data-fit-list="interests" type="text" value="${esc2((fit.interests||[]).join(', '))}"></label>`;
      html += `<label class="cf-field"><span>适配理由</span><textarea data-fit="reason" rows="2">${esc2(fit.reason||'')}</textarea></label>`;
      html += `</div>`;
    }
    // 只读：关联信息
    const lp = c.linked_profile || {};
    const linkBits = [];
    if(c.linked_question) linkBits.push(`原始问题：${c.linked_question}`);
    if(lp.audience && Object.keys(lp.audience).length) linkBits.push(`关联画像：${(lp.audience.role||'')} ${(lp.audience.grade||lp.audience.age_band||'')}`);
    if(c.linked_subject) linkBits.push(`学科：${c.linked_subject}`);
    if(linkBits.length) html += `<div class="cf-group">关联信息（只读）</div><div class="cf-link">${esc2(linkBits.join(' ｜ '))}</div>`;
    $('#card-modal-body').innerHTML = html;
    $('#card-modal-msg').className = 'msg hidden';
    $('#card-modal').classList.remove('hidden');
  } catch(e){ alert('打开详情失败：'+e.message); }
}

function closeCardDetail(){
  $('#card-modal').classList.add('hidden');
  cardModalState = null;
}

function collectCardFields(){
  const fields = {};
  $$('#card-modal-body [data-cf]').forEach(el => { fields[el.dataset.cf] = el.value; });
  const gp = {};
  $$('#card-modal-body [data-gp]').forEach(el => {
    let v = el.value;
    if(el.dataset.gp==='duration_sec'){ const n=parseInt(v,10); v = isNaN(n)?12:n; }
    gp[el.dataset.gp] = v;
  });
  if(Object.keys(gp).length) fields.gen_params = gp;
  const fitBool = $('#card-modal-body [data-fit-bool="is_universal"]');
  if(fitBool){
    const fit = {is_universal: fitBool.checked};
    $$('#card-modal-body [data-fit-list]').forEach(el => {
      fit[el.dataset.fitList] = el.value.split(/[,，\n]/).map(x=>x.trim()).filter(Boolean);
    });
    const reason = $('#card-modal-body [data-fit="reason"]');
    if(reason) fit.reason = reason.value;
    fields.audience_fit = fit;
  }
  return fields;
}

$('#card-modal-close').addEventListener('click', closeCardDetail);
$('#card-modal-cancel').addEventListener('click', closeCardDetail);
$('#card-modal').addEventListener('click', (e) => { if(e.target.id==='card-modal') closeCardDetail(); });
$('#card-modal-save').addEventListener('click', async () => {
  if(!cardModalState) return;
  const m = $('#card-modal-msg');
  const fields = collectCardFields();
  try{
    const r = await post('/api/card/update', {source: cardModalState.source, card_id: cardModalState.cardId, fields});
    if(!r.ok){ m.textContent='保存失败：'+(r.error||'未知错误'); m.className='msg err'; return; }
    m.textContent='已保存 ✓'; m.className='msg';
    if(typeof cardModalState.refresh==='function') await cardModalState.refresh();
  }catch(e){ m.textContent='保存失败：'+e.message; m.className='msg err'; }
});
$('#card-modal-delete').addEventListener('click', async () => {
  if(!cardModalState) return;
  const {source, cardId} = cardModalState;
  if(!confirm(`确定删除卡片 ${cardId}？此操作不可恢复。`)) return;
  const m = $('#card-modal-msg');
  try{
    const r = await post('/api/card/delete', {source, card_id: cardId});
    if(!r.ok){ m.textContent='删除失败：'+(r.error||'未知错误'); m.className='msg err'; return; }
    closeCardDetail();
    if(source==='library'){
      await loadCards(); await loadCardsStats();
    } else {
      const st=await api('/api/lab/staging');
      renderStaging(st.cards||[], st.overview);
    }
  }catch(e){ m.textContent='删除失败：'+e.message; m.className='msg err'; }
});

checkHealth();
loadProfiles();

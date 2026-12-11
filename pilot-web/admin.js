'use strict';
// Owner dashboard. All visitor text is rendered with textContent only.
(() => {
  const $ = id => document.getElementById(id);
  const STORE = 'merly-admin-key';
  let key = '', days = 7;
  try { key = localStorage.getItem(STORE) || ''; } catch { key = ''; }

  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const status = t => { $('status').textContent = t; };

  function bars(id, rows, opts = {}) {
    const box = $(id); box.replaceChildren();
    if (!rows || !rows.length) { box.append(el('p', 'empty', 'Chưa có dữ liệu')); return; }
    const max = Math.max(...rows.map(r => r[1]));
    for (const [label, count] of rows) {
      const row = el('div', 'bar' + (opts.warn ? ' warn' : ''));
      const track = el('div', 'track'); const fill = el('div', 'fill'); fill.style.width = (max ? Math.max(4, 100 * count / max) : 0) + '%'; track.append(fill);
      row.append(el('span', '', String(label)), track, el('b', '', String(count)));
      box.append(row);
    }
  }

  function kpis(d) {
    const pct = (a, b) => b ? Math.round(100 * a / b) + '%' : '—';
    const items = [
      [d.turns, 'lượt khách nhắn'], [d.visitors, 'khách (phiên chat)'],
      [pct(d.answered, d.turns), 'trả lời được'], [d.failed + d.limited, 'lượt không trả lời được'],
      [d.product_search_turns, 'lượt tìm/tra hàng'], [d.median_seconds == null ? '—' : d.median_seconds + 's', 'thời gian trả lời (trung vị)'],
      [d.advice_turns || 0, 'lời tư vấn chốt đơn sau khi chọn size']
    ];
    $('kpis').dataset.visitors = d.visitors || 0;
    $('kpis').replaceChildren(...items.map(([v, l]) => { const k = el('div', 'kpi'); k.append(el('b', '', String(v)), el('span', '', l)); return k; }));
  }

  const usd = (v, digits = 4) => v == null ? '—' : '$' + Number(v).toFixed(digits);
  function cost(c) {
    c = c || {};
    const tiles = [
      [usd(c.total_usd), 'tổng chi phí AI'], [usd(c.month_estimate_usd, 2), 'ước tính 30 ngày'],
      [usd(c.per_visitor_usd, 5), 'mỗi khách (phiên chat)'], [usd(c.per_cart_visitor_usd), 'mỗi khách có thêm vào giỏ'],
      [usd(c.per_turn_usd, 5), 'mỗi lượt gọi AI (' + (c.ai_turns || 0) + ' lượt)'],
      [c.ai_median_seconds == null ? '—' : c.ai_median_seconds + 's', 'thời gian AI trả lời (trung vị)']
    ];
    $('tab-cost').textContent = c.total_usd == null ? '' : usd(c.total_usd, 2);
    $('cost-kpis').replaceChildren(...tiles.map(([v, l]) => { const k = el('div', 'kpi'); k.append(el('b', '', String(v)), el('span', '', l)); return k; }));
    const price = c.price_per_m || {};
    let hint = 'Model ' + (c.model || '—') + ' · $' + (price.input ?? '—') + ' / $' + (price.output ?? '—') + ' cho 1 triệu token vào / ra. Ước tính theo token, chưa trừ giảm giá cache nên thường cao hơn hoá đơn thật một chút.';
    if (c.untracked_turns) hint += ' ' + c.untracked_turns + ' lượt AI trước khi bật tính phí chưa có số liệu.';
    $('cost-hint').textContent = hint;
    const cmp = $('cost-compare'); cmp.replaceChildren();
    for (const m of c.compare || []) {
      const ratio = c.total_usd ? Math.round(m.total_usd / c.total_usd) : null;
      cmp.append(el('p', 'hint', 'Nếu cùng lượng chat này dùng ' + m.model + ': ' + usd(m.total_usd) + ' (30 ngày ≈ ' + usd(m.month_estimate_usd, 2) + (ratio ? ', gấp ~' + ratio + ' lần' : '') + ').'));
    }
    bars('cost-day', (c.per_day || []).map(([d, v]) => [d, Number(v).toFixed(4)]));
    const top = $('cost-top'); top.replaceChildren();
    if (!c.top_turns || !c.top_turns.length) { top.append(el('p', 'empty', 'Chưa có dữ liệu')); return; }
    const table = el('table'); const head = el('tr');
    for (const h of ['Ngày', 'Khách hỏi', 'Token vào/ra', 'Chi phí']) head.append(el('th', '', h));
    table.append(head);
    for (const t of c.top_turns) {
      const tr = el('tr');
      tr.append(el('td', '', t.day), el('td', '', t.message || '—'), el('td', '', (t.input_tokens || 0).toLocaleString('vi-VN') + ' / ' + (t.output_tokens || 0).toLocaleString('vi-VN')), el('td', '', usd(t.usd, 5)));
      table.append(tr);
    }
    const wrap = el('div', 'scroll'); wrap.append(table); top.append(wrap);
  }

  function describe(c) {
    const parts = [];
    if (c.category) parts.push(c.category);
    if (c.model_code) parts.push('mã ' + c.model_code);
    if (c.size) parts.push('size ' + c.size);
    if (c.color) parts.push('màu ' + c.color);
    if (c.heel_cm != null) parts.push('gót ' + c.heel_cm + 'cm');
    if (c.occasion) parts.push(c.occasion);
    if (c.query) parts.push('"' + c.query + '"');
    return parts.join(' · ');
  }

  function unmet(rows) {
    const box = $('unmet'); box.replaceChildren();
    if (!rows.length) { box.append(el('p', 'empty', 'Chưa có — khách tìm gì cũng đã có hàng để giới thiệu.')); return; }
    const table = el('table'); const head = el('tr');
    for (const h of ['Khách tìm', 'Lượt', 'Kết quả']) head.append(el('th', '', h));
    table.append(head);
    for (const r of rows) {
      const tr = el('tr');
      tr.append(el('td', '', describe(r.criteria)), el('td', 'n', String(r.count)), el('td', '', Object.entries(r.outcomes).map(([k, v]) => k + ' ' + v).join(', ')));
      table.append(tr);
    }
    box.append(table);
  }

  // ---- Đoạn chat: danh sách bên trái, nội dung bên phải (điện thoại: bấm vào để mở, nút quay lại)
  let chatData = { all: [], review: new Set(), conversations: {}, reasons: {} }, filter = 'all', current = '';
  function chats(d) {
    const conv = d.conversations || {};
    const review = (d.review_sessions || []).filter(s => conv[s] && conv[s].length);
    const all = [...new Set([...(d.recent_sessions || []), ...review])].filter(s => conv[s] && conv[s].length);
    chatData = { all, review: new Set(review), conversations: conv, reasons: d.reasons || {} };
    $('n-all').textContent = all.length; $('n-review').textContent = review.length;
    $('tab-chats').textContent = review.length ? review.length + ' cần xem' : (all.length || '');
    $('tab-chats').classList.toggle('alert', review.length > 0);
    if (current && !conv[current]) current = '';
    if (!current && all.length && !matchMedia('(max-width: 820px)').matches) current = review[0] || all[0];
    chatList();
    if (current) openChat(current, false); else $('thread').replaceChildren(el('p', 'empty', all.length ? 'Chọn một đoạn chat để đọc.' : 'Chưa có đoạn chat nào trong khoảng thời gian này.'));
  }
  function chatList() {
    const ul = $('chatlist'); ul.replaceChildren();
    const list = filter === 'review' ? chatData.all.filter(s => chatData.review.has(s)) : chatData.all;
    if (!list.length) { ul.append(el('li', 'empty', filter === 'review' ? 'Không có đoạn chat nào cần xem lại.' : 'Chưa có')); return; }
    for (const s of list) {
      const turns = chatData.conversations[s]; const li = el('li');
      const b = el('button', s === current ? 'on' : ''); b.type = 'button';
      b.append(el('span', 'first', (turns[0].message || '—').slice(0, 90)));
      const meta = el('span', 'meta'); meta.append(el('span', '', turns[0].day), el('span', '', turns.length + ' lượt'));
      const cards = turns.reduce((n, t) => n + (t.shown || 0), 0); if (cards) meta.append(el('span', '', cards + ' thẻ SP'));
      if (chatData.review.has(s)) meta.append(el('span', 'flag', 'cần xem lại'));
      b.append(meta); b.addEventListener('click', () => openChat(s, true)); li.append(b); ul.append(li);
    }
  }
  function openChat(s, scroll) {
    current = s; chatList();
    const turns = chatData.conversations[s] || []; const box = $('thread'); box.replaceChildren();
    const head = el('div', 'thread-head'); const back = el('button', 'ghost back', '← Danh sách'); back.type = 'button';
    back.addEventListener('click', () => { document.querySelector('.reader').classList.remove('open'); current = ''; chatList(); });
    head.append(back, el('small', '', turns.length ? turns[0].day + ' · ' + turns.length + ' lượt · mã phiên ' + s : s));
    box.append(head);
    for (const t of turns) {
      const u = el('div', 'msg user'); u.append(el('i', '', 'Khách'), document.createTextNode(t.message || '')); box.append(u);
      if (t.status !== 'ok') { const e = el('div', 'msg err'); e.append(el('i', '', 'Không trả lời được'), document.createTextNode(chatData.reasons[t.reason] || t.reason || '')); box.append(e); }
      else { const b = el('div', 'msg bot'); b.append(el('i', '', 'Bot' + (t.shown ? ' · ' + t.shown + ' thẻ sản phẩm' : '')), document.createTextNode(t.reply || '')); box.append(b); }
    }
    box.append(teachForm(s));
    document.querySelector('.reader').classList.add('open');
    if (scroll && matchMedia('(max-width: 820px)').matches) box.scrollIntoView({ block: 'start' });
  }
  for (const b of document.querySelectorAll('[data-filter]')) b.addEventListener('click', () => {
    filter = b.dataset.filter; for (const o of document.querySelectorAll('[data-filter]')) o.classList.toggle('on', o === b); chatList();
  });

  // ---- Đơn hàng sau khi chat (đọc đơn Haravan có dấu chat trong giỏ hàng)
  const vnd = n => Number(n || 0).toLocaleString('vi-VN') + ' đ';
  async function orders() {
    const box = $('orders'), tiles = $('orders-kpis'); const span = Math.min(days, 30);
    box.replaceChildren(el('p', 'empty', 'Đang đọc đơn hàng…')); tiles.replaceChildren();
    let d;
    try { const r = await fetch('/api/admin/orders?days=' + span, { headers: { Authorization: 'Bearer ' + key }, cache: 'no-store' }); if (!r.ok) throw new Error(); d = await r.json(); }
    catch { box.replaceChildren(el('p', 'empty', 'Chưa đọc được đơn hàng từ Haravan, bấm "Tải lại" sau ít phút.')); return; }
    if (d.enabled === false) { box.replaceChildren(el('p', 'empty', 'Chưa bật đọc đơn hàng (thiếu mã Haravan).')); return; }
    const visitors = Number($('kpis').dataset.visitors || 0);
    const items = [
      [d.chat_orders, 'đơn có chat'], [vnd(d.chat_revenue), 'doanh thu đơn có chat'],
      [d.added_in_chat, 'đơn thêm vào giỏ ngay trong chat'],
      [d.web_orders ? Math.round(100 * d.chat_orders / d.web_orders) + '%' : '—', 'trên tổng ' + d.web_orders + ' đơn web'],
      [visitors ? Math.round(100 * d.chat_orders / visitors) + '%' : '—', 'khách chat ra đơn']
    ];
    tiles.replaceChildren(...items.map(([v, l]) => { const k = el('div', 'kpi'); k.append(el('b', '', String(v)), el('span', '', l)); return k; }));
    let hint = 'Đơn đặt trên web trong ' + (span === 1 ? 'hôm nay' : span + ' ngày') + ' mà khách đã chat với trợ lý trước đó. Đơn huỷ không tính' + (d.cancelled ? ' (' + d.cancelled + ' đơn huỷ)' : '') + '.';
    if (days > 30) hint += ' Phần đơn hàng chỉ đọc tối đa 30 ngày.';
    if (d.truncated) hint += ' Quá nhiều đơn, mới đọc được một phần.';
    $('orders-hint').textContent = hint;
    box.replaceChildren();
    if (!d.orders || !d.orders.length) { box.append(el('p', 'empty', 'Chưa có đơn nào sau khi chat. Đơn chỉ được nhận ra từ lúc bản cập nhật này chạy trên web.')); return; }
    const table = el('table'); const head = el('tr');
    for (const h of ['Đơn', 'Ngày', 'Giá trị', 'Từ chat', '']) head.append(el('th', '', h));
    table.append(head);
    for (const o of d.orders) {
      const tr = el('tr', o.cancelled ? 'muted' : '');
      const when = o.created_at ? new Date(o.created_at).toLocaleString('vi-VN', { dateStyle: 'short', timeStyle: 'short' }) : '—';
      const open = el('button', 'ghost small', 'Xem chat'); open.type = 'button'; open.addEventListener('click', () => showConversation(o.session));
      tr.append(el('td', '', o.name || String(o.id)), el('td', '', when), el('td', 'n', vnd(o.total) + (o.cancelled ? ' (huỷ)' : '')), el('td', '', o.added_in_chat ? 'Thêm vào giỏ trong chat' : 'Chat rồi tự mua'));
      const td = el('td'); td.append(open); tr.append(td); table.append(tr);
    }
    const wrap = el('div', 'scroll'); wrap.append(table); box.append(wrap);
  }
  async function showConversation(session) {
    showTab('chats'); window.scrollTo(0, 0);
    if (!chatData.conversations[session]) {
      try { const r = await fetch('/api/admin/conversation?session=' + session, { headers: { Authorization: 'Bearer ' + key }, cache: 'no-store' }); const d = await r.json(); if (!r.ok || !d.turns || !d.turns.length) throw new Error(); chatData.conversations[session] = d.turns; if (!chatData.all.includes(session)) chatData.all.unshift(session); }
      catch { $('thread').replaceChildren(el('p', 'empty', 'Đoạn chat của đơn này không còn lưu (dữ liệu chat tự xoá sau 30 ngày).')); document.querySelector('.reader').classList.add('open'); return; }
    }
    filter = 'all'; for (const o of document.querySelectorAll('[data-filter]')) o.classList.toggle('on', o.dataset.filter === 'all');
    openChat(session, true);
  }

  // ---- Sổ tay phối đồ: ghi chú của chủ shop -> AI soạn mục -> sửa -> bật; bot mở đúng mục khi cần
  const HB_ERRORS = {
    notes_length: 'Ghi chú cần 20–6000 ký tự.', no_money_or_percent: 'Sổ tay không ghi giá, số tiền hay phần trăm — khuyến mãi và giá lấy từ nguồn riêng.',
    no_links_or_phones: 'Sổ tay không chứa link hoặc số điện thoại.', title_length: 'Tiêu đề cần 3–80 ký tự.', description_length: '"Dùng khi" cần 10–200 ký tự.',
    body_length: 'Nội dung cần 40–4000 ký tự.', too_many_active: 'Đã bật đủ 30 mục, hãy tắt bớt.', writer_invalid: 'AI soạn chưa đúng dạng, thử ghi chú rõ hơn.',
    writer_unavailable: 'AI chưa soạn được, thử lại sau.', not_handbook: 'Ghi chú này không phải kiến thức phối đồ/tư vấn', not_found: 'Không tìm thấy mục này.'
  };
  async function hbApi(path, body) {
    const opt = { headers: { Authorization: 'Bearer ' + key }, cache: 'no-store' };
    if (body) { opt.method = 'POST'; opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    const r = await fetch('/api/admin/handbook' + path, opt); const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error((HB_ERRORS[data.error] || data.error || ('mã ' + r.status)) + (data.detail ? ' — ' + data.detail : ''));
    return data;
  }
  function hbSync(s) {
    const n = $('hb-sync'); if (!s) return;
    n.className = 'hint' + (s.in_sync ? '' : ' warn');
    n.textContent = s.in_sync ? s.active + '/' + s.max_active + ' mục đang bật, bot đã nhận bản mới nhất' + (s.synced_at ? ' (' + new Date(s.synced_at * 1000).toLocaleString('vi-VN') + ')' : '') + '.'
      : '⚠️ Bot chưa nhận bản mới nhất (' + (s.error || 'đang chờ') + '). Bấm "Tải lại" để gửi lại.';
    $('tab-handbook').textContent = s.active ? String(s.active) : '';
  }
  async function handbookLoad() {
    const box = $('hb-list'); let d;
    try { d = await hbApi(''); } catch (err) { box.replaceChildren(el('p', 'empty', 'Chưa tải được: ' + err.message)); return; }
    hbSync(d.sync); box.replaceChildren();
    if (!d.topics.length) box.append(el('p', 'empty', 'Chưa có mục nào. Ghi ý của anh/chị ở trên rồi bấm "AI soạn mục".'));
    for (const t of d.topics) box.append(hbCard(t));
  }
  function hbCard(t) {
    const c = el('div', 'lesson hb ' + t.status);
    const head = el('div', 'lesson-head'); head.append(el('span', 'badge ' + t.status, STATUS[t.status] || t.status), el('small', '', 'Cập nhật ' + new Date(t.updated * 1000).toLocaleString('vi-VN')));
    const title = el('input'); title.value = t.title; title.maxLength = 80; title.setAttribute('aria-label', 'Tiêu đề');
    const desc = el('input'); desc.value = t.description; desc.maxLength = 200; desc.setAttribute('aria-label', 'Dùng khi');
    const body = el('textarea'); body.value = t.body; body.maxLength = 4000; body.rows = 10; body.setAttribute('aria-label', 'Nội dung');
    const lab = (text, input) => { const l = el('label', 'field'); l.append(el('span', '', text), input); return l; };
    c.append(head, lab('Tiêu đề', title), lab('Dùng khi (bot đọc dòng này để biết lúc nào mở mục)', desc), lab('Nội dung', body));
    const notes = el('details'); notes.append(el('summary', '', 'Ghi chú gốc'), el('p', 'hint pre', t.notes)); c.append(notes);
    const row = el('div', 'actions'); const msg = el('small', 'hint', '');
    const act = (label, fn, cls) => { const b = el('button', cls || '', label); b.type = 'button'; b.addEventListener('click', async () => { b.disabled = true; try { const r = await fn(); if (r && r.sync) hbSync(r.sync); handbookLoad(); } catch (err) { msg.textContent = err.message; b.disabled = false; } }); row.append(b); };
    act('Lưu sửa', () => hbApi('/edit', { id: t.id, title: title.value, description: desc.value, body: body.value }));
    if (t.status === 'active') act('Tắt', () => hbApi('/status', { id: t.id, status: 'off' }));
    else act('Bật', () => hbApi('/status', { id: t.id, status: 'active' }), 'primary');
    act('Xoá', () => confirm('Xoá mục "' + t.title + '"?') ? hbApi('/delete', { id: t.id }) : Promise.resolve(), 'danger');
    c.append(row, msg);
    if (t.status === 'draft') c.append(el('p', 'hint', 'Đọc lại, sửa nếu cần rồi bấm "Bật" — bot chỉ dùng mục đang bật.'));
    return c;
  }
  $('hb-form').addEventListener('submit', async e => {
    e.preventDefault(); const b = $('hb-form').querySelector('button'); const note = $('hb-note');
    b.disabled = true; note.textContent = 'AI đang soạn mục…';
    try { await hbApi('/draft', { notes: $('hb-notes').value, title: $('hb-title').value }); $('hb-notes').value = ''; $('hb-title').value = ''; note.textContent = 'Đã soạn bản nháp bên dưới — đọc lại rồi bấm "Bật".'; handbookLoad(); }
    catch (err) { note.textContent = err.message; }
    b.disabled = false;
  });

  // ---- Tabs (giữ mục đang xem khi tải lại trang)
  const TABS = ['overview', 'chats', 'lessons', 'handbook', 'cost', 'settings'];
  function showTab(name) {
    if (!TABS.includes(name)) name = 'overview';
    for (const p of document.querySelectorAll('[data-panel]')) p.hidden = p.dataset.panel !== name;
    for (const b of document.querySelectorAll('[data-tab]')) { const on = b.dataset.tab === name; b.classList.toggle('on', on); b.setAttribute('aria-selected', on); }
    if (location.hash.slice(1) !== name) history.replaceState(null, '', '#' + name);
  }
  for (const b of document.querySelectorAll('[data-tab]')) b.addEventListener('click', () => { showTab(b.dataset.tab); window.scrollTo(0, 0); });
  window.addEventListener('hashchange', () => showTab(location.hash.slice(1)));
  const fitTop = () => document.documentElement.style.setProperty('--top', (document.querySelector('.top').offsetHeight + 10) + 'px');
  window.addEventListener('resize', fitTop);

  // ---- Dạy bot: góp ý trên hội thoại thật -> bài học (nguyên tắc) -> chạy thử -> bật
  async function api(path, body) {
    const opt = { headers: { Authorization: 'Bearer ' + key }, cache: 'no-store' };
    if (body) { opt.method = 'POST'; opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    const r = await fetch('/api/admin/lessons' + path, opt);
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error((LESSON_ERRORS[data.error] || data.error || ('mã ' + r.status)) + (data.detail ? ' — ' + data.detail : ''));
    return data;
  }
  const LESSON_ERRORS = {
    no_money_or_percent: 'Bài học không chứa số tiền/phần trăm — giá, khuyến mãi, chính sách sửa ở nguồn riêng.',
    no_links_or_phones: 'Bài học không chứa link hoặc số điện thoại.', text_length: 'Bài học cần 10–500 ký tự.',
    feedback_length: 'Góp ý cần 5–1000 ký tự.', too_many_active: 'Đã đủ 20 bài học đang bật, hãy tắt bớt.',
    writer_unavailable: 'AI chưa viết được bài học, thử lại sau.', writer_invalid: 'AI viết bài học chưa đúng dạng, thử góp ý rõ hơn.',
    feature_request: 'Góp ý này là yêu cầu tính năng (bot không tự làm được chỉ bằng cách trả lời khác đi), không dạy bằng bài học được. Hãy nhờ đội kỹ thuật làm',
    conversation_not_found: 'Không tìm thấy đoạn chat (có thể đã quá hạn lưu).', replay_running: 'Đang chạy thử, đợi xong đã.'
  };
  function teachForm(session) {
    const f = el('form', 'teach'); const t = el('textarea'); const b = el('button', '', 'Tạo bài học'); const note = el('small', 'hint', '');
    t.placeholder = 'Góp ý dạy bot: lẽ ra bot nên làm gì trong đoạn chat này? (viết tự nhiên)'; t.maxLength = 1000; t.rows = 2;
    f.append(el('b', '', '✍️ Dạy bot'), t, b, note);
    f.addEventListener('submit', async e => {
      e.preventDefault(); b.disabled = true; note.textContent = 'AI đang viết bài học…';
      try { await api('/draft', { session, feedback: t.value }); t.value = ''; note.textContent = 'Đã tạo bài học nháp ở mục "Dạy bot" — chạy thử rồi bật.'; lessons(); showTab('lessons'); window.scrollTo(0, 0); }
      catch (err) { note.textContent = err.message; }
      b.disabled = false;
    });
    return f;
  }
  let polling = null;
  async function lessons() {
    const box = $('lessons'); let d;
    try { d = await api(''); } catch (err) { box.replaceChildren(el('p', 'empty', 'Chưa tải được: ' + err.message)); return; }
    box.replaceChildren();
    if (!d.lessons.length) box.append(el('p', 'empty', 'Chưa có bài học. Mở một đoạn chat bên dưới và góp ý để dạy bot.'));
    const on = d.lessons.filter(l => l.status === 'active').length;
    $('lessons-count').textContent = on + '/' + d.max_active + ' bài học đang bật';
    const drafts = d.lessons.filter(l => l.status === 'draft').length;
    $('tab-lessons').textContent = drafts ? drafts + ' nháp' : on + '/' + d.max_active;
    for (const l of d.lessons) box.append(lessonCard(l));
    clearTimeout(polling);
    if (d.lessons.some(l => l.replay_status === 'running')) polling = setTimeout(lessons, 5000);
  }
  const STATUS = { draft: 'Nháp', active: 'Đang bật', off: 'Đã tắt' };
  const POLICY_NAMES = { shipping: 'giao hàng', size_exchange: 'đổi size', warranty: 'bảo hành', store_hours: 'giờ mở cửa', store_address: 'địa chỉ cửa hàng',
    sale_returns: 'đổi trả hàng giảm giá', new_customer: 'ưu đãi khách mới', loyalty: 'hạng thành viên', business_orders: 'đơn doanh nghiệp',
    tiktok_exchange: 'đổi hàng TikTok', product_links: 'link sản phẩm', customer_support: 'hỗ trợ khách' };
  function lessonCard(l) {
    const c = el('div', 'lesson ' + l.status);
    const head = el('div', 'lesson-head'); head.append(el('span', 'badge ' + l.status, STATUS[l.status] || l.status), el('small', '', new Date(l.updated * 1000).toLocaleString('vi-VN')));
    const text = el('textarea'); text.value = l.instruction; text.maxLength = 500; text.rows = 3;
    c.append(head, text, el('p', 'hint', 'Góp ý gốc: ' + l.feedback));
    if (l.policy_topics && l.policy_topics.length) c.append(el('p', 'hint', 'Số liệu lấy từ chính sách: ' + l.policy_topics.map(t => POLICY_NAMES[t] || t).join(', ')));
    if (l.policy_note) c.append(el('p', 'warn', '⚠️ Số liệu trong góp ý khác chính sách đã duyệt: ' + l.policy_note + ' — bot sẽ nói theo chính sách; muốn đổi thì cập nhật chính sách.'));
    const row = el('div', 'actions'); const msg = el('small', 'hint', '');
    const act = (label, fn, cls) => { const b = el('button', cls || '', label); b.type = 'button'; b.addEventListener('click', async () => { b.disabled = true; try { await fn(); lessons(); } catch (err) { msg.textContent = err.message; b.disabled = false; } }); row.append(b); };
    act('Lưu sửa', () => api('/edit', { id: l.id, instruction: text.value }));
    act(l.replay_status === 'running' ? 'Đang chạy thử…' : 'Chạy thử', () => api('/replay', { id: l.id }));
    if (l.status === 'active') act('Tắt', () => api('/status', { id: l.id, status: 'off' }));
    else act('Bật', () => api('/status', { id: l.id, status: 'active' }), 'primary');
    act('Xoá', () => confirm('Xoá bài học này?') ? api('/delete', { id: l.id }) : Promise.resolve(), 'danger');
    c.append(row, msg);
    if (l.status !== 'active' && l.replay_status !== 'done') c.append(el('p', 'hint', 'Nên bấm "Chạy thử" để xem bot trả lời lại các đoạn chat cũ trước khi bật.'));
    if (l.replay_status === 'failed') c.append(el('p', 'warn', 'Chạy thử lỗi, thử lại sau.'));
    if (l.replay_status === 'done' && Array.isArray(l.replay)) {
      const det = el('details'); det.append(el('summary', '', 'Kết quả chạy thử (' + l.replay.length + ' đoạn chat)'));
      det.append(el('p', 'hint', 'Lưu ý: chỗ khác nhau về còn/hết hàng có thể do tồn kho đã đổi từ lúc chat gốc, không phải do bài học.'));
      l.replay.forEach((conv, i) => {
        det.append(el('h4', '', i === 0 ? 'Đoạn chat được góp ý' : 'Đoạn chat khác #' + i));
        for (const t of conv) {
          const u = el('div', 'msg user'); u.append(el('i', '', 'Khách'), document.createTextNode(t.message || '')); det.append(u);
          const pair = el('div', 'compare');
          const b0 = el('div', 'msg before'); b0.append(el('i', '', 'Trước'), document.createTextNode(t.before || '—'));
          const b1 = el('div', 'msg bot'); b1.append(el('i', '', 'Sau khi học'), document.createTextNode(t.after || '—'));
          pair.append(b0, b1); det.append(pair);
        }
      });
      c.append(det);
    }
    return c;
  }

  // ---- Owner settings (tin nhắc ưu đãi)
  async function settings() {
    const f = $('settings'); let d;
    try { const r = await fetch('/api/admin/settings', { headers: { Authorization: 'Bearer ' + key }, cache: 'no-store' }); if (!r.ok) throw new Error(); d = await r.json(); }
    catch { $('settings-note').textContent = 'Chưa tải được cài đặt.'; return; }
    for (const [k, v] of Object.entries(d.settings)) { const i = f.elements[k]; if (!i) continue; if (i.type === 'checkbox') i.checked = v; else i.value = v; }
  }
  $('settings').addEventListener('submit', async e => {
    e.preventDefault(); const f = e.target; const body = {};
    for (const i of f.querySelectorAll('input[name]')) body[i.name] = i.type === 'checkbox' ? i.checked : Number(i.value);
    if (!Number.isInteger(body.nudge_after_seconds) || body.nudge_after_seconds < 5 || body.nudge_after_seconds > 60) { $('settings-note').textContent = 'Thời gian 5–60 giây.'; return; }
    try { const r = await fetch('/api/admin/settings', { method: 'POST', headers: { Authorization: 'Bearer ' + key, 'Content-Type': 'application/json' }, body: JSON.stringify(body) }); if (!r.ok) throw new Error(); $('settings-note').textContent = 'Đã lưu lúc ' + new Date().toLocaleTimeString('vi-VN'); }
    catch { $('settings-note').textContent = 'Lưu chưa được, thử lại.'; }
  });

  async function load() {
    status('Đang tải…');
    let r;
    try { r = await fetch('/api/admin/insights?days=' + days + '&chats=20', { headers: { Authorization: 'Bearer ' + key }, cache: 'no-store' }); }
    catch { status('Không kết nối được, thử lại sau.'); return; }
    if (r.status === 401) { logout('Mã truy cập không đúng.'); return; }
    if (!r.ok) { status('Chưa tải được thống kê (mã ' + r.status + ').'); return; }
    const d = await r.json();
    $('login').hidden = true; $('dashboard').hidden = false; fitTop();
    kpis(d);
    cost(d.ai_cost);
    bars('per-day', d.per_day);
    bars('funnel', (d.funnel || []).filter(f => f.name !== 'add_to_cart_failed' || f.count).map(f => [f.label, f.visitors]));
    unmet(d.unmet_demand || []);
    bars('sizes', d.sizes); bars('colors', d.colors); bars('categories', d.categories); bars('heels', d.heels);
    bars('models', d.models); bars('outcomes', d.outcomes); bars('topics', d.policy_topics); bars('failures', d.failure_reasons, { warn: true }); bars('incomplete', d.incomplete_reasons, { warn: true });
    chats(d);
    lessons(); settings(); orders(); handbookLoad();
    $('footer').textContent = (d.no_data ? 'Chưa có lượt chat nào được ghi. ' : '') + 'Số điện thoại, email và dãy số dài đã được che. Dữ liệu tự xoá sau ' + (d.retention_days || 30) + ' ngày.';
    status('Cập nhật lúc ' + new Date().toLocaleTimeString('vi-VN'));
  }

  function logout(message) {
    key = ''; try { localStorage.removeItem(STORE); } catch { /* storage unavailable */ }
    $('dashboard').hidden = true; $('login').hidden = false; $('key').value = '';
    status(''); if (message) alert(message);
  }

  $('login').addEventListener('submit', e => {
    e.preventDefault(); key = $('key').value.trim();
    if ($('remember').checked) { try { localStorage.setItem(STORE, key); } catch { /* storage unavailable */ } }
    load();
  });
  for (const b of document.querySelectorAll('[data-days]')) b.addEventListener('click', () => {
    days = Number(b.dataset.days); for (const o of document.querySelectorAll('[data-days]')) o.classList.toggle('on', o === b); load();
  });
  $('reload').addEventListener('click', load);
  $('logout').addEventListener('click', () => logout());
  showTab(location.hash.slice(1));
  if (key) load();
})();

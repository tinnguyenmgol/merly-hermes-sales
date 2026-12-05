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

  function chats(id, sessions, conversations, reasons) {
    const box = $(id); box.replaceChildren();
    const list = (sessions || []).filter(s => conversations[s] && conversations[s].length);
    if (!list.length) { box.append(el('p', 'empty', 'Chưa có')); return; }
    for (const s of list) {
      const turns = conversations[s];
      const d = el('details'); const sum = el('summary');
      sum.append(document.createTextNode((turns[0].message || '').slice(0, 80) + ' '), el('small', '', '· ' + turns[0].day + ' · ' + turns.length + ' lượt · ' + s));
      d.append(sum);
      for (const t of turns) {
        const u = el('div', 'msg user'); u.append(el('i', '', 'Khách'), document.createTextNode(t.message || '')); d.append(u);
        if (t.status !== 'ok') { const e = el('div', 'msg err'); e.append(el('i', '', 'Không trả lời được'), document.createTextNode(reasons[t.reason] || t.reason || '')); d.append(e); }
        else { const b = el('div', 'msg bot'); b.append(el('i', '', 'Bot' + (t.shown ? ' · ' + t.shown + ' thẻ sản phẩm' : '')), document.createTextNode(t.reply || '')); d.append(b); }
      }
      d.append(teachForm(s));
      box.append(d);
    }
  }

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
      try { await api('/draft', { session, feedback: t.value }); t.value = ''; note.textContent = 'Đã tạo bài học nháp ở mục "Dạy bot" — chạy thử rồi bật.'; lessons(); $('lessons-box').scrollIntoView({ behavior: 'smooth' }); }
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
    try { r = await fetch('/api/admin/insights?days=' + days + '&chats=10', { headers: { Authorization: 'Bearer ' + key }, cache: 'no-store' }); }
    catch { status('Không kết nối được, thử lại sau.'); return; }
    if (r.status === 401) { logout('Mã truy cập không đúng.'); return; }
    if (!r.ok) { status('Chưa tải được thống kê (mã ' + r.status + ').'); return; }
    const d = await r.json();
    $('login').hidden = true; $('dashboard').hidden = false;
    kpis(d);
    cost(d.ai_cost);
    bars('per-day', d.per_day);
    bars('funnel', (d.funnel || []).filter(f => f.name !== 'add_to_cart_failed' || f.count).map(f => [f.label, f.visitors]));
    unmet(d.unmet_demand || []);
    bars('sizes', d.sizes); bars('colors', d.colors); bars('categories', d.categories); bars('heels', d.heels);
    bars('models', d.models); bars('outcomes', d.outcomes); bars('topics', d.policy_topics); bars('failures', d.failure_reasons, { warn: true }); bars('incomplete', d.incomplete_reasons, { warn: true });
    chats('review', d.review_sessions, d.conversations || {}, d.reasons || {});
    chats('recent', d.recent_sessions, d.conversations || {}, d.reasons || {});
    lessons(); settings();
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
  if (key) load();
})();

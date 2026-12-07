'use strict';
const $ = id => document.getElementById(id);
const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const currency = value => Number(value).toLocaleString('vi-VN') + 'đ';
let state = null, selectedSection = null, editingEntry = null;
let currentPage = 'catalog', toastTimer;
const pageTitles = {catalog:'Danh mục & panel', orders:'Đơn hàng', community:'Lời chào & auto-role', settings:'Thiết lập server'};

function notify(message) {
  $('toast').textContent = message; $('toast').hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => $('toast').hidden = true, 4500);
}
function showError(error, target = 'global-error') {
  const node = $(target); node.textContent = error.message || String(error); node.hidden = false;
}
async function api(path, {method = 'GET', data} = {}) {
  const headers = {};
  if (data !== undefined) headers['Content-Type'] = 'application/json';
  if (state?.csrf) headers['X-CSRF-Token'] = state.csrf;
  const response = await fetch('/api' + path, {method, headers, credentials:'same-origin',
    body: data === undefined ? undefined : JSON.stringify(data)});
  let result;
  try { result = await response.json(); } catch { throw new Error('Không đọc được phản hồi của máy chủ. Hãy kiểm tra bot/đường dẫn web.'); }
  if (!response.ok) {
    if (response.status === 401) showLogin();
    throw new Error((result.error || 'Thao tác chưa thành công.') + (result.reference ? ` [${result.reference}]` : ''));
  }
  return result;
}
async function task(button, fn, errorTarget = 'global-error') {
  const wasDisabled = button?.disabled;
  if (button) button.disabled = true;
  $(errorTarget).textContent = ''; $(errorTarget).hidden = true;
  try { await fn(); } catch (error) { showError(error, errorTarget); }
  finally {
    if (button) button.disabled = wasDisabled || false;
    if (state) {
      const current = section();
      $('sample-entries').disabled = !current || current.entries.length > 0;
      $('publish-section').disabled = !current || !current.entries.length;
      $('add-entry').disabled = !current;
    }
  }
}
function showLogin() {
  state = null; $('workspace').hidden = true; $('login-screen').hidden = false;
  document.querySelectorAll('dialog[open]').forEach(node => node.close());
}
function options(id, rows, selected, empty = 'Chọn một mục…') {
  const select = $(id), values = Array.isArray(selected) ? selected.map(String) : [String(selected ?? '')];
  select.innerHTML = (select.multiple ? '' : `<option value="">${esc(empty)}</option>`) + rows.map(row =>
    `<option value="${esc(row.id)}"${values.includes(String(row.id)) ? ' selected' : ''}>${esc(row.name)}</option>`).join('');
}
function section() { return state?.sections.find(item => item.id === selectedSection); }
function entryPrice(entry) {
  if (entry.price_min != null) return (entry.price_max != null && entry.price_min !== entry.price_max ?
    `${currency(entry.price_min)} – ${currency(entry.price_max)}` : `Từ ${currency(entry.price_min)}`) + ' · tham khảo';
  return 'Trao đổi để báo giá';
}
async function reload(preferred = selectedSection, first = false) {
  const next = await api('/state'); state = next;
  selectedSection = first ? (next.sections[0]?.id || null) : preferred;
  if (selectedSection && !next.sections.some(item => item.id === selectedSection)) selectedSection = null;
  $('login-screen').hidden = true; $('workspace').hidden = false;
  $('guild-name').textContent = state.guild.name; $('guild-avatar').textContent = state.guild.name.slice(0, 1).toUpperCase();
  $('user-name').textContent = state.user.name; $('discord-link').href = 'https://discord.com/channels/' + state.guild.id;
  $('connection').textContent = 'Đã kết nối';
  $('setup-alert').hidden = Boolean(state.settings.staff_role_id);
  $('metric-sections').textContent = state.sections.length;
  $('metric-panels').textContent = state.sections.filter(item => item.message_id).length;
  $('section-count').textContent = state.sections.length;
  renderSections(); renderEditor(); renderSettings();
}
function renderSections() {
  $('section-list').innerHTML = state.sections.map(item => `<button class="section-chip${item.id === selectedSection ? ' active' : ''}" data-section="${esc(item.id)}"># ${esc(item.name)}</button>`).join('');
}
function renderEditor() {
  const item = section();
  $('section-name').value = item?.name || ''; $('section-description').value = item?.description || '';
  options('section-channel', state.channels, item?.channel_id, 'Chọn kênh bán hàng');
  $('editor-title').textContent = item ? 'Cấu hình danh mục' : 'Tạo danh mục mới';
  $('delete-section').hidden = !item;
  $('draft-status').textContent = !item ? 'Chưa lưu' : item.message_id && item.revision === item.published_revision ? 'Đã đăng' : 'Bản nháp';
  $('draft-status').className = 'pill ' + (item?.message_id && item.revision === item.published_revision ? 'green' : 'neutral');
  $('add-entry').disabled = !item; $('sample-entries').disabled = !item || item.entries.length > 0;
  $('publish-section').disabled = !item || !item.entries.length;
  $('published-link').hidden = !item?.message_id;
  if (item?.message_id) $('published-link').href = `https://discord.com/channels/${state.guild.id}/${item.channel_id}/${item.message_id}`;
  renderEntries(); preview();
}
function renderEntries() {
  const entries = section()?.entries || [];
  $('entry-list').innerHTML = entries.length ? entries.map(entry => `<div class="entry-row"><span class="entry-symbol">↗</span><div class="entry-body"><h3>${esc(entry.title)}</h3><p>${esc(entryPrice(entry))}</p><p>${esc(entry.description)}</p></div><div class="entry-tools"><button data-edit-entry="${esc(entry.id)}">Sửa</button><button data-delete-entry="${esc(entry.id)}" aria-label="Xóa mục ${esc(entry.title)}">×</button></div></div>`).join('') :
    '<div class="empty"><strong>Thêm mục vào bảng giá</strong>Khoảng giá tham khảo hoặc dịch vụ trao đổi trong ticket.</div>';
}
function preview() {
  $('preview-name').textContent = $('section-name').value || 'Gian hàng của bạn';
  $('preview-description').textContent = $('section-description').value;
  const ch = state?.channels.find(item => item.id === $('section-channel').value);
  $('preview-channel').textContent = ch?.name || 'kênh-của-bạn';
  $('preview-entries').innerHTML = (section()?.entries || []).map(entry =>
    `<div class="preview-entry"><strong>${esc(entry.title)}</strong><span>${esc(entryPrice(entry))}</span><p>${esc(entry.description)}</p></div>`
  ).join('');
}
function renderSettings() {
  options('staff-role', state.roles, state.settings.staff_role_id);
  options('log-channel', state.channels, state.settings.log_channel_id);
  options('queue-channel', state.channels, state.order_channels?.queue_channel_id);
  options('feedback-channel', state.channels, state.order_channels?.feedback_channel_id);
  options('welcome-channel', state.channels, state.community.welcome_channel_id);
  options('autorole-roles', state.roles, state.community.auto_role_ids);
  options('ticket-channel', state.channels, ''); options('ticket-category', state.categories, '');
  $('welcome-enabled').checked = Boolean(state.community.welcome_enabled);
  $('welcome-message').value = state.community.welcome_message;
}
function changePage(page) {
  currentPage = page;
  document.querySelectorAll('.page').forEach(node => node.hidden = node.id !== 'page-' + page);
  document.querySelectorAll('.nav-item').forEach(node => node.classList.toggle('active', node.dataset.page === page));
  $('breadcrumb-title').textContent = pageTitles[page]; $('global-error').hidden = true;
  if (page === 'orders') task($('reload-orders'), loadOrders);
  window.scrollTo({top:0, behavior:'smooth'});
}
const statuses = {open:'Mới tạo', quoted:'Chờ thanh toán', claimed:'Trong Queue', completed:'Hoàn thành', cancelled:'Đã hủy'};
let orderPage = 1, orderRequest = 0;
async function loadOrders(page = orderPage) {
  const request = ++orderRequest;
  const {items: rows, total} = await api('/orders?page=' + page);
  if (request !== orderRequest) return;
  orderPage = page;
  $('order-page').textContent = `Trang ${page} / ${Math.max(1, Math.ceil(total / 10))} · ${total} đơn`;
  $('order-prev').disabled = page === 1;
  $('order-next').disabled = page * 10 >= total;
  $('order-table').innerHTML = rows.length ? rows.map(order => {
    const canClaim = ['open', 'quoted'].includes(order.status);
    const canComplete = order.status === 'claimed';
    const canCancel = !['completed', 'cancelled'].includes(order.status);
    const fb = order.feedback_rating ? `<small>${'⭐'.repeat(order.feedback_rating)} ${esc(order.feedback_comment || '')}</small>` : '';
    const btns = [
      canClaim ? `<button class="button quiet small" data-order="${esc(order.code)}" data-action="claim">Claim</button>` : '',
      canComplete ? `<button class="button quiet small" data-order="${esc(order.code)}" data-action="complete">Hoàn thành</button>` : '',
      canCancel ? `<button class="button quiet small" data-order="${esc(order.code)}" data-action="cancel">Hủy</button>` : ''
    ].filter(Boolean).join(' ');
    return `<tr><td><strong>${esc(order.code)}</strong><small>Khách ${esc(order.buyer_id)}</small></td><td>${esc(order.title)}</td><td>${order.amount != null ? esc(currency(order.amount)) : 'Chưa báo giá'}</td><td><span class="pill ${order.status === 'completed' ? 'green' : 'purple'}">${esc(statuses[order.status] || order.status)}</span>${fb}</td><td>${btns || '—'}</td></tr>`;
  }).join('') : '<tr><td colspan="5" class="empty">Chưa có đơn hàng trong server này.</td></tr>';
}
function openEntry(entry = null) {
  if (!section()) return;
  editingEntry = entry?.id || null;
  $('entry-dialog-title').textContent = entry ? 'Chỉnh sửa mục' : 'Thêm mục mới';
  $('entry-title').value = entry?.title || '';
  $('entry-description').value = entry?.description || '';
  $('entry-low').value = entry?.price_min ?? ''; $('entry-high').value = entry?.price_max ?? '';
  $('entry-error').textContent = ''; $('entry-dialog').showModal();
}

$('login-form').addEventListener('submit', event => {
  event.preventDefault(); const code = $('login-code').value.trim();
  task(event.submitter, async () => { await api('/login', {method:'POST', data:{code}}); $('login-code').value = ''; await reload(null, true); }, 'login-error');
});
$('logout').addEventListener('click', () => task($('logout'), async () => { await api('/logout', {method:'POST', data:{}}); showLogin(); }));
$('refresh').addEventListener('click', () => task($('refresh'), async () => { await reload(); if (currentPage === 'orders') await loadOrders(); notify('Đã làm mới dữ liệu.'); }));
document.querySelectorAll('[data-page]').forEach(button => button.addEventListener('click', () => changePage(button.dataset.page)));
$('new-section').addEventListener('click', () => { selectedSection = null; renderSections(); renderEditor(); $('section-name').focus(); });
$('section-list').addEventListener('click', event => { const button = event.target.closest('[data-section]'); if (button) { selectedSection = button.dataset.section; renderSections(); renderEditor(); } });
['section-name', 'section-description', 'section-channel'].forEach(id => $(id).addEventListener('input', preview));
$('section-form').addEventListener('submit', event => {
  event.preventDefault();
  task(event.submitter, async () => {
    const result = await api('/sections' + (selectedSection ? '/' + selectedSection : ''), {method:'POST', data:{
      name:$('section-name').value, description:$('section-description').value,
      channel_id:$('section-channel').value}});
    await reload(result.id); notify('Đã lưu danh mục. Thêm các mục rồi đăng panel lên Discord.');
  });
});
$('delete-section').addEventListener('click', () => {
  if (!selectedSection || !confirm('Xóa danh mục và các mục của nó? Panel cũ sẽ ngừng nhận khách; đơn/ticket hiện có vẫn được giữ.')) return;
  task($('delete-section'), async () => { await api('/sections/' + selectedSection, {method:'DELETE'}); await reload(null, true); notify('Đã xóa danh mục.'); });
});
$('add-entry').addEventListener('click', () => openEntry());
$('entry-list').addEventListener('click', event => {
  const edit = event.target.closest('[data-edit-entry]'), remove = event.target.closest('[data-delete-entry]');
  if (edit) openEntry(section()?.entries.find(entry => entry.id === edit.dataset.editEntry));
  if (remove && confirm('Xóa mục này khỏi bản nháp? Đăng lại panel để cập nhật nội dung hiển thị.')) task(remove, async () => {
    await api(`/sections/${selectedSection}/entries/${remove.dataset.deleteEntry}`, {method:'DELETE'}); await reload(); notify('Đã xóa mục.');
  });
});
$('entry-form').addEventListener('submit', event => {
  event.preventDefault();
  task(event.submitter, async () => {
    await api(`/sections/${selectedSection}/entries` + (editingEntry ? '/' + editingEntry : ''), {method:'POST', data:{
      title:$('entry-title').value, description:$('entry-description').value, kind:'inquiry', sku:'',
      price_min:!$('entry-low').value ? null : Number($('entry-low').value),
      price_max:!$('entry-high').value ? null : Number($('entry-high').value)}});
    $('entry-dialog').close(); await reload(); notify('Đã lưu mục. Bấm Đăng / cập nhật panel khi sẵn sàng.');
  }, 'entry-error');
});
$('sample-entries').addEventListener('click', () => task($('sample-entries'), async () => {
  await api(`/sections/${selectedSection}/entries`, {method:'POST', data:{title:'Acc reg (tùy độ hiếm)', description:'Trao đổi về rank, skin và độ hiếm trước khi chốt giá.', kind:'inquiry', price_min:35000, price_max:90000}});
  await api(`/sections/${selectedSection}/entries`, {method:'POST', data:{title:'Acc nhu cầu riêng', description:'Gửi yêu cầu và ngân sách của bạn trong ticket.', kind:'inquiry'}});
  await reload(); notify('Đã thêm hai mục mẫu. Bạn có thể sửa nội dung trước khi đăng.');
}));
$('publish-section').addEventListener('click', () => task($('publish-section'), async () => {
  const result = await api(`/sections/${selectedSection}/publish`, {method:'POST', data:{}});
  await reload(); notify('Panel đã được đăng/cập nhật lên Discord.'); $('published-link').href = result.url;
}));
$('order-prev').addEventListener('click', () => task(null, () => loadOrders(orderPage - 1)));
$('order-next').addEventListener('click', () => task(null, () => loadOrders(orderPage + 1)));
$('reload-orders').addEventListener('click', () => task($('reload-orders'), loadOrders));
$('order-table').addEventListener('click', event => {
  const button = event.target.closest('[data-order]'); if (!button) return;
  if (button.dataset.action === 'cancel' && !confirm('Xác nhận hủy đơn hàng này?')) return;
  if (button.dataset.action === 'claim' && !confirm('Xác nhận đã nhận tiền và đưa đơn vào hàng đợi Queue?')) return;
  task(button, async () => { await api(`/orders/${button.dataset.order}/${button.dataset.action}`, {method:'POST', data:{}}); await loadOrders(); notify('Đã cập nhật đơn hàng.'); });
});
$('settings-form').addEventListener('submit', event => {
  event.preventDefault(); task(event.submitter, async () => { await api('/settings', {method:'POST', data:{staff_role_id:$('staff-role').value, log_channel_id:$('log-channel').value}}); await reload(); notify('Đã lưu cấu hình nhân viên và kênh log.'); });
});
$('order-channels-form').addEventListener('submit', event => {
  event.preventDefault(); task(event.submitter, async () => { await api('/order-channels', {method:'POST', data:{queue_channel_id:$('queue-channel').value, feedback_channel_id:$('feedback-channel').value}}); await reload(); notify('Đã lưu kênh Queue và Feedback.'); });
});
$('ticket-panel-form').addEventListener('submit', event => {
  event.preventDefault(); task(event.submitter, async () => { await api('/ticket-panel', {method:'POST', data:{kind:$('ticket-kind').value, channel_id:$('ticket-channel').value, category_id:$('ticket-category').value}}); notify('Đã đăng/cập nhật panel ticket.'); });
});
$('welcome-form').addEventListener('submit', event => {
  event.preventDefault(); task(event.submitter, async () => { await api('/welcome', {method:'POST', data:{enabled:$('welcome-enabled').checked, channel_id:$('welcome-channel').value, message:$('welcome-message').value}}); await reload(); notify('Đã lưu lời chào.'); });
});
$('autorole-form').addEventListener('submit', event => {
  event.preventDefault(); task(event.submitter, async () => { await api('/autoroles', {method:'POST', data:{role_ids:[...$('autorole-roles').selectedOptions].map(option => option.value)}}); await reload(); notify('Đã lưu auto-role.'); });
});
document.querySelectorAll('.close-dialog').forEach(button => button.addEventListener('click', () => button.closest('dialog').close()));
reload(null, true).catch(error => { showLogin(); if (!error.message.includes('hết hạn')) showError(error, 'login-error'); });

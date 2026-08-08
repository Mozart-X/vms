/* ============================================================
   Bhotekoshi Group - Vehicle Management System
   Frontend controller. All data lives in the Django backend;
   this file only renders it and posts changes back.
   ============================================================ */

const DOC_TYPES = window.VMS_DOC_TYPES || [];
const TABLE_DOC_TYPES = DOC_TYPES.filter(d => d.show_in_table);
const URLS = window.VMS_URLS || {};
const IS_ADMIN = !!window.VMS_IS_ADMIN;

let state = {
    vehicles: [],
    counts: { total: 0, active: 0, expiring: 0, expired: 0 },
    filter: 'all',
    query: '',
    detail: null,        // currently open vehicle (full detail)
    users: [],
    recipients: [],
    smsSettings: null,
    tyrePositions: [],
    pendingFiles: [],        // File objects queued for upload
    existingAttachments: [], // already saved, shown in the edit form
};

let formModal, viewModal, usersModal, notificationsModal, renewModal;
let searchTimer = null;

/* ------------------------------------------------------------
   Small helpers
   ------------------------------------------------------------ */
function csrfToken() {
    const input = document.querySelector('input[name="csrfmiddlewaretoken"]');
    if (input) return input.value;
    const match = document.cookie.match(/csrftoken=([^;]+)/);
    return match ? match[1] : '';
}

function el(id) { return document.getElementById(id); }
function val(id) { const node = el(id); return node ? node.value.trim() : ''; }
function setVal(id, value) { const node = el(id); if (node) node.value = (value === null || value === undefined) ? '' : value; }
function checked(id) { const node = el(id); return node ? node.checked : false; }
function setChecked(id, value) { const node = el(id); if (node) node.checked = !!value; }

function esc(text) {
    if (text === null || text === undefined) return '';
    return String(text)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function toast(message, kind) {
    const colours = { success: 'text-bg-success', error: 'text-bg-danger', warn: 'text-bg-warning', info: 'text-bg-dark' };
    const wrap = document.createElement('div');
    wrap.className = `toast align-items-center ${colours[kind] || colours.info} border-0 mb-2`;
    wrap.setAttribute('role', 'alert');
    wrap.innerHTML = `<div class="d-flex">
        <div class="toast-body">${esc(message)}</div>
        <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button>
    </div>`;
    el('toastArea').appendChild(wrap);
    const instance = new bootstrap.Toast(wrap, { delay: kind === 'error' ? 7000 : 3800 });
    instance.show();
    wrap.addEventListener('hidden.bs.toast', () => wrap.remove());
}

function showAlert(id, message, kind) {
    const node = el(id);
    if (!node) return;
    if (!message) { node.classList.add('d-none'); node.textContent = ''; return; }
    node.className = `alert alert-${kind || 'danger'} py-2`;
    node.style.fontSize = '0.85rem';
    node.textContent = message;
}

async function apiGet(url) {
    const response = await fetch(url, { headers: { 'X-Requested-With': 'XMLHttpRequest' } });
    if (response.status === 403 || response.redirected) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.error || 'Your session has expired. Please sign in again.');
    }
    const data = await response.json();
    if (!data.ok) throw new Error(data.error || 'Request failed.');
    return data;
}

async function apiPost(url, payload, files) {
    let bodyData;
    const headers = { 'X-CSRFToken': csrfToken(), 'X-Requested-With': 'XMLHttpRequest' };

    if (files && files.length) {
        bodyData = new FormData();
        bodyData.append('payload', JSON.stringify(payload || {}));
        files.forEach(file => bodyData.append('photos', file, file.name));
    } else {
        bodyData = JSON.stringify(payload || {});
        headers['Content-Type'] = 'application/json';
    }

    const response = await fetch(url, { method: 'POST', headers, body: bodyData });
    let data;
    try { data = await response.json(); }
    catch (e) { throw new Error(`Server error (HTTP ${response.status}). Please try again.`); }
    if (!data.ok) throw new Error(data.error || 'Request failed.');
    return data;
}

function todayISO() {
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
}

/* ------------------------------------------------------------
   Boot
   ------------------------------------------------------------ */
document.addEventListener('DOMContentLoaded', async function () {
    formModal = new bootstrap.Modal(el('addVehicleModal'));
    viewModal = new bootstrap.Modal(el('viewVehicleModal'));
    renewModal = new bootstrap.Modal(el('renewModal'));
    if (el('usersModal')) usersModal = new bootstrap.Modal(el('usersModal'));
    if (el('notificationsModal')) notificationsModal = new bootstrap.Modal(el('notificationsModal'));

    el('searchBox').addEventListener('keyup', onSearchKeyup);
    el('modalFileInput').addEventListener('change', handleFileUpload);
    el('viewNoteInput').addEventListener('keydown', e => { if (e.key === 'Enter') addVehicleNote(); });

    try {
        const boot = await apiGet(URLS.bootstrap);
        state.tyrePositions = boot.tyre_positions || [];
    } catch (e) { /* non-fatal - the list is only used for suggestions */ }

    loadVehicles();
});

function logoutUser() {
    window.location.href = URLS.logout;
}

/* ------------------------------------------------------------
   Loading & rendering the fleet table
   ------------------------------------------------------------ */
function onSearchKeyup() {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
        state.query = el('searchBox').value.trim();
        loadVehicles();
    }, 250);
}

async function loadVehicles() {
    const wrapper = el('tableWrapper');
    wrapper.classList.add('table-loading');
    try {
        const params = new URLSearchParams({ scope: state.filter, q: state.query });
        const data = await apiGet(`${URLS.vehicles}?${params.toString()}`);
        state.vehicles = data.vehicles;
        state.counts = data.counts;
        renderTable();
        updateDashboardMetrics();
    } catch (e) {
        toast(e.message, 'error');
    } finally {
        wrapper.classList.remove('table-loading');
    }
}

function updateDashboardMetrics() {
    el('countTotal').innerText = state.counts.total;
    el('countActive').innerText = state.counts.active;
    el('countExpiring').innerText = state.counts.expiring;
    el('countExpired').innerText = state.counts.expired;
}

function filterTable(type, navNode) {
    state.filter = type;
    const label = el('currentFilterLabel');
    label.style.backgroundColor = '';        // reset any inline colour from a previous filter
    if (type === 'all') { label.innerHTML = 'Showing: All'; label.className = 'badge bg-secondary ms-2'; }
    else if (type === 'active') { label.innerHTML = 'Showing: Fully Active'; label.className = 'badge bg-success ms-2'; }
    else if (type === 'expiring') { label.innerHTML = 'Showing: Expiring Soon'; label.className = 'badge ms-2'; label.style.backgroundColor = '#d97706'; }
    else if (type === 'expired') { label.innerHTML = 'Showing: Expired'; label.className = 'badge bg-danger ms-2'; }

    document.querySelectorAll('.sidebar ul li').forEach(li => li.classList.remove('active'));
    if (navNode) navNode.classList.add('active');
    else {
        const first = document.querySelector('.sidebar ul li[data-nav="all"]');
        if (first) first.classList.add('active');
    }

    loadVehicles();
}

function docCellHTML(doc) {
    if (!doc || !doc.expiry_date) return '<span class="text-muted">-</span>';
    const date = esc(doc.expiry_date);
    if (doc.status === 'expired') {
        return `<span class="text-danger fw-bold" title="${esc(doc.days_phrase)}">${date} <i class="fa-solid fa-triangle-exclamation"></i></span>`;
    }
    if (doc.status === 'expiring') {
        return `<span class="fw-bold" style="color: #d97706;" title="${esc(doc.days_phrase)}">${date} <i class="fa-solid fa-clock"></i></span>`;
    }
    return `<span title="${esc(doc.days_phrase)}">${date}</span>`;
}

function statusBadgeHTML(status) {
    if (status === 'expired') return '<span class="badge bg-danger">Expired</span>';
    if (status === 'expiring') return '<span class="badge" style="background-color: #d97706;">Expiring Soon</span>';
    return '<span class="badge bg-success">Active</span>';
}

function renderTable() {
    const tbody = el('vehicleTableBody');
    const columns = 4 + TABLE_DOC_TYPES.length;
    tbody.innerHTML = '';

    if (!state.vehicles.length) {
        const message = state.query
            ? `No vehicles match "${esc(state.query)}".`
            : 'No vehicles match this view.';
        tbody.innerHTML = `<tr><td colspan="${columns}" class="text-center text-muted py-4">${message}</td></tr>`;
        return;
    }

    state.vehicles.forEach(v => {
        const driverBits = [];
        if (v.driver_name) driverBits.push(esc(v.driver_name));
        if (v.driver_phone) driverBits.push(esc(v.driver_phone));
        const driverLine = driverBits.length
            ? `<span class="row-subtext"><i class="fa-solid fa-id-card"></i>${driverBits.join(' &middot; ')}</span>`
            : '<span class="row-subtext text-muted"><i class="fa-solid fa-id-card"></i>No driver assigned</span>';
        const tyreLine = v.tyre_total
            ? `<span class="row-subtext"><i class="fa-solid fa-circle-dot"></i>${v.tyre_count} tyre${v.tyre_count === 1 ? '' : 's'} fitted${v.tyre_total > v.tyre_count ? ` (${v.tyre_total} recorded)` : ''}</span>`
            : '';

        const docCells = TABLE_DOC_TYPES
            .map(dt => `<td>${docCellHTML(v.documents[dt.code])}</td>`)
            .join('');

        const row = document.createElement('tr');
        row.innerHTML = `
            <td><strong>${esc(v.veh_no)}</strong>${driverLine}${tyreLine}</td>
            <td>${esc(v.model) || '-'}</td>
            ${docCells}
            <td>${statusBadgeHTML(v.status)}</td>
            <td class="text-center text-nowrap">
                <button class="action-btn btn-view" title="View full details" onclick="viewVehicle(${v.id})"><i class="fa-solid fa-eye"></i></button>
                <button class="action-btn btn-renew" title="Record a renewal" onclick="openRenewModal(${v.id})"><i class="fa-solid fa-rotate"></i></button>
                <button class="action-btn btn-edit" title="Edit" onclick="editVehicle(${v.id})"><i class="fa-solid fa-pen-to-square"></i></button>
                <button class="action-btn btn-delete" title="Delete" onclick="deleteVehicle(${v.id})"><i class="fa-solid fa-trash"></i></button>
            </td>
        `;
        tbody.appendChild(row);
    });
}

/* ------------------------------------------------------------
   Add / Edit form
   ------------------------------------------------------------ */
function toggleTyres() {
    const section = el('tyreSection');
    section.classList.toggle('d-none');
    if (!section.classList.contains('d-none') && !el('tyreRows').children.length) addTyreRow();
}

function toggleDocExtra(code) {
    const node = el(`doc-${code}-extra`);
    if (node) node.classList.toggle('d-none');
}

function positionOptions(selected) {
    const options = ['<option value=""></option>'];
    state.tyrePositions.forEach(p => {
        options.push(`<option value="${esc(p)}"${p === selected ? ' selected' : ''}>${esc(p)}</option>`);
    });
    if (selected && !state.tyrePositions.includes(selected)) {
        options.push(`<option value="${esc(selected)}" selected>${esc(selected)}</option>`);
    }
    return options.join('');
}

function addTyreRow(tyre) {
    tyre = tyre || {};
    const container = el('tyreRows');
    const index = container.children.length;
    const div = document.createElement('div');
    div.className = 'repeat-row';
    div.dataset.tyreId = tyre.id || '';
    div.innerHTML = `
        <div class="repeat-row-head">
            <span class="repeat-row-title">Tyre ${index + 1}${tyre.run_km ? ` <span class="mini-pill">${tyre.run_km} km run</span>` : ''}</span>
            <button type="button" class="btn-row-remove" title="Remove this tyre row" onclick="removeTyreRow(this)"><i class="fa-solid fa-trash"></i></button>
        </div>
        <div class="row g-2">
            <div class="col-md-4">
                <div class="date-label">Position</div>
                <select class="form-select form-select-sm tyre-position">${positionOptions(tyre.position || '')}</select>
            </div>
            <div class="col-md-4">
                <div class="date-label">Tyre / Serial Number</div>
                <input type="text" class="form-control form-control-sm tyre-serial" value="${esc(tyre.serial_number)}">
            </div>
            <div class="col-md-4">
                <div class="date-label">Status</div>
                <select class="form-select form-select-sm tyre-status">
                    <option value="active"${(tyre.status || 'active') === 'active' ? ' selected' : ''}>Fitted / In use</option>
                    <option value="spare"${tyre.status === 'spare' ? ' selected' : ''}>Spare</option>
                    <option value="removed"${tyre.status === 'removed' ? ' selected' : ''}>Removed / Scrapped</option>
                </select>
            </div>
            <div class="col-md-3">
                <div class="date-label">Brand</div>
                <input type="text" class="form-control form-control-sm tyre-brand" value="${esc(tyre.brand)}">
            </div>
            <div class="col-md-3">
                <div class="date-label">Size</div>
                <input type="text" class="form-control form-control-sm tyre-size" value="${esc(tyre.size)}" placeholder="1000-20">
            </div>
            <div class="col-md-3">
                <div class="date-label">Fitted Date</div>
                <input type="date" class="form-control form-control-sm tyre-fitted-date" value="${esc(tyre.fitted_date)}">
            </div>
            <div class="col-md-3">
                <div class="date-label">Fitted at km</div>
                <input type="number" min="0" class="form-control form-control-sm tyre-fitted-km" value="${esc(tyre.fitted_km)}">
            </div>
            <div class="col-md-3">
                <div class="date-label">Removed Date</div>
                <input type="date" class="form-control form-control-sm tyre-removed-date" value="${esc(tyre.removed_date)}">
            </div>
            <div class="col-md-3">
                <div class="date-label">Removed at km</div>
                <input type="number" min="0" class="form-control form-control-sm tyre-removed-km" value="${esc(tyre.removed_km)}">
            </div>
            <div class="col-md-3">
                <div class="date-label">Price</div>
                <input type="number" step="0.01" min="0" class="form-control form-control-sm tyre-price" value="${esc(tyre.price)}">
            </div>
            <div class="col-md-3">
                <div class="date-label">Notes</div>
                <input type="text" class="form-control form-control-sm tyre-notes" value="${esc(tyre.notes)}">
            </div>
        </div>
    `;
    container.appendChild(div);
}

function removeTyreRow(button) {
    const row = button.closest('.repeat-row');
    if (row) row.remove();
    renumberTyreRows();
}

function renumberTyreRows() {
    Array.from(el('tyreRows').children).forEach((row, index) => {
        const title = row.querySelector('.repeat-row-title');
        if (title) title.innerHTML = `Tyre ${index + 1}`;
    });
}

function collectTyres() {
    return Array.from(el('tyreRows').children).map(row => ({
        id: row.dataset.tyreId || null,
        position: row.querySelector('.tyre-position').value,
        serial_number: row.querySelector('.tyre-serial').value.trim(),
        brand: row.querySelector('.tyre-brand').value.trim(),
        size: row.querySelector('.tyre-size').value.trim(),
        status: row.querySelector('.tyre-status').value,
        fitted_date: row.querySelector('.tyre-fitted-date').value,
        fitted_km: row.querySelector('.tyre-fitted-km').value,
        removed_date: row.querySelector('.tyre-removed-date').value,
        removed_km: row.querySelector('.tyre-removed-km').value,
        price: row.querySelector('.tyre-price').value,
        notes: row.querySelector('.tyre-notes').value.trim(),
    })).filter(t => t.position || t.serial_number || t.brand || t.size || t.fitted_date || t.notes);
}

function resetVehicleForm() {
    el('vehicleForm').reset();
    setVal('editVehicleId', '');
    el('tyreRows').innerHTML = '';
    el('tyreSection').classList.add('d-none');
    DOC_TYPES.forEach(dt => {
        const extra = el(`doc-${dt.code}-extra`);
        if (extra) extra.classList.add('d-none');
    });
    state.pendingFiles = [];
    state.existingAttachments = [];
    renderPreviews();
    showAlert('formAlert', '');
}

function openAddModal() {
    resetVehicleForm();
    el('modalTitle').innerHTML = '<i class="fa-solid fa-truck"></i> Register New Vehicle';
    el('changeNoteBlock').classList.add('d-none');
    el('saveVehicleBtn').innerText = 'Save Vehicle';
    formModal.show();
}

async function editVehicle(id) {
    let vehicle = state.detail && state.detail.id === id ? state.detail : null;
    if (!vehicle) {
        try {
            const data = await apiGet(`/api/vehicles/${id}/`);
            vehicle = data.vehicle;
        } catch (e) { toast(e.message, 'error'); return; }
    }
    state.detail = vehicle;

    resetVehicleForm();
    setVal('editVehicleId', vehicle.id);
    el('modalTitle').innerHTML = `<i class="fa-solid fa-pen-to-square"></i> Edit ${esc(vehicle.veh_no)}`;
    el('changeNoteBlock').classList.remove('d-none');
    el('saveVehicleBtn').innerText = 'Save Changes';

    setVal('modalVehNo', vehicle.veh_no);
    setVal('modalModel', vehicle.model);
    setVal('modalChassis', vehicle.chassis);
    setVal('modalEngine', vehicle.engine);
    setVal('modalDriverName', vehicle.driver_name);
    setVal('modalDriverPhone', vehicle.driver_phone);
    setVal('modalDriverLicence', vehicle.driver_licence);
    setVal('modalDriverLicenceExpiry', vehicle.driver_licence_expiry);
    setVal('modalOdometer', vehicle.odometer_km);
    setVal('modalOwner', vehicle.owner_name);
    setVal('modalRemarks', vehicle.remarks);

    DOC_TYPES.forEach(dt => {
        const doc = vehicle.documents[dt.code] || {};
        setVal(`doc-${dt.code}-renewal`, doc.renewal_date || '');
        setVal(`doc-${dt.code}-expiry`, doc.expiry_date || '');
        setVal(`doc-${dt.code}-number`, doc.document_number || '');
        setVal(`doc-${dt.code}-issuer`, doc.issued_by || '');
        setVal(`doc-${dt.code}-amount`, doc.amount || '');
        setVal(`doc-${dt.code}-notes`, doc.notes || '');
        if (doc.document_number || doc.issued_by || doc.amount || doc.notes) {
            const extra = el(`doc-${dt.code}-extra`);
            if (extra) extra.classList.remove('d-none');
        }
    });

    (vehicle.tyres || []).forEach(t => addTyreRow(t));
    if ((vehicle.tyres || []).length) el('tyreSection').classList.remove('d-none');

    state.existingAttachments = (vehicle.attachments || []).slice();
    renderPreviews();
    formModal.show();
}

async function saveVehicle() {
    const vehNo = val('modalVehNo');
    if (!vehNo) {
        showAlert('formAlert', 'Vehicle Number is required.');
        el('modalVehNo').focus();
        return;
    }

    const documents = {};
    DOC_TYPES.forEach(dt => {
        documents[dt.code] = {
            renewal_date: val(`doc-${dt.code}-renewal`),
            expiry_date: val(`doc-${dt.code}-expiry`),
            document_number: val(`doc-${dt.code}-number`),
            issued_by: val(`doc-${dt.code}-issuer`),
            amount: val(`doc-${dt.code}-amount`),
            notes: val(`doc-${dt.code}-notes`),
        };
    });

    const payload = {
        veh_no: vehNo,
        model: val('modalModel'),
        chassis: val('modalChassis'),
        engine: val('modalEngine'),
        driver_name: val('modalDriverName'),
        driver_phone: val('modalDriverPhone'),
        driver_licence: val('modalDriverLicence'),
        driver_licence_expiry: val('modalDriverLicenceExpiry'),
        odometer_km: val('modalOdometer'),
        owner_name: val('modalOwner'),
        remarks: val('modalRemarks'),
        change_note: val('modalChangeNote'),
        documents: documents,
        tyres: collectTyres(),
    };

    const editId = val('editVehicleId');
    const url = editId ? `/api/vehicles/${editId}/save/` : URLS.vehicleCreate;
    const button = el('saveVehicleBtn');
    const originalLabel = button.innerText;
    button.disabled = true;
    button.innerText = 'Saving...';

    try {
        const data = await apiPost(url, payload, state.pendingFiles);
        state.detail = data.vehicle;
        if (data.warning) toast(data.warning, 'warn');
        toast(editId ? `${data.vehicle.veh_no} updated.` : `${data.vehicle.veh_no} registered.`, 'success');
        formModal.hide();
        await loadVehicles();
    } catch (e) {
        showAlert('formAlert', e.message);
    } finally {
        button.disabled = false;
        button.innerText = originalLabel;
    }
}

async function deleteVehicle(id) {
    const vehicle = state.vehicles.find(v => v.id === id);
    const label = vehicle ? vehicle.veh_no : 'this vehicle';
    if (!confirm(`Are you sure you want to delete ${label}? The vehicle and its documents will be removed. Its change history is kept.`)) return;
    try {
        await apiPost(`/api/vehicles/${id}/delete/`, {});
        toast(`${label} deleted.`, 'success');
        if (state.detail && state.detail.id === id) state.detail = null;
        await loadVehicles();
    } catch (e) { toast(e.message, 'error'); }
}

/* ------------------------------------------------------------
   Attachments
   ------------------------------------------------------------ */
function handleFileUpload(event) {
    const files = Array.from(event.target.files || []);
    if (!files.length) return;

    files.forEach(file => {
        if (file.type === 'application/pdf') {
            state.pendingFiles.push(file);
            renderPreviews();
            return;
        }
        if (!file.type.startsWith('image/')) {
            toast(`${file.name} is not an image or PDF - skipped.`, 'warn');
            return;
        }
        compressImage(file, 1400, 0.72, blob => {
            const compressed = new File([blob], file.name.replace(/\.[^.]+$/, '') + '.jpg',
                                        { type: 'image/jpeg' });
            state.pendingFiles.push(compressed);
            renderPreviews();
        });
    });

    el('modalFileInput').value = '';
}

function compressImage(file, maxWidth, quality, callback) {
    const reader = new FileReader();
    reader.onload = function (e) {
        const img = new Image();
        img.onload = function () {
            let width = img.width;
            let height = img.height;

            if (width > maxWidth) {
                height = Math.round((height * maxWidth) / width);
                width = maxWidth;
            }

            const canvas = document.createElement('canvas');
            canvas.width = width;
            canvas.height = height;
            const ctx = canvas.getContext('2d');
            ctx.drawImage(img, 0, 0, width, height);
            canvas.toBlob(blob => callback(blob || file), 'image/jpeg', quality);
        };
        img.onerror = () => toast(`${file.name} could not be read.`, 'warn');
        img.src = e.target.result;
    };
    reader.readAsDataURL(file);
}

function renderPreviews() {
    const container = el('attachmentPreviews');
    container.innerHTML = '';

    state.existingAttachments.forEach(att => {
        const div = document.createElement('div');
        div.className = 'preview-img-container';
        const thumb = att.is_image
            ? `<img src="${esc(att.url)}" class="preview-img" title="${esc(att.name)}">`
            : `<a href="${esc(att.url)}" target="_blank" class="preview-img d-flex align-items-center justify-content-center bg-light text-decoration-none" title="${esc(att.name)}"><i class="fa-solid fa-file-pdf fa-2x text-danger"></i></a>`;
        div.innerHTML = `${thumb}
            <button type="button" class="remove-img-btn" title="Delete this file" onclick="deleteExistingAttachment(${att.id})"><i class="fa-solid fa-times"></i></button>`;
        container.appendChild(div);
    });

    state.pendingFiles.forEach((file, index) => {
        const div = document.createElement('div');
        div.className = 'preview-img-container';
        const isImage = file.type.startsWith('image/');
        const src = isImage ? URL.createObjectURL(file) : '';
        div.innerHTML = `${isImage
                ? `<img src="${src}" class="preview-img" title="${esc(file.name)}">`
                : `<span class="preview-img d-flex align-items-center justify-content-center bg-light" title="${esc(file.name)}"><i class="fa-solid fa-file-pdf fa-2x text-danger"></i></span>`}
            <button type="button" class="remove-img-btn" title="Remove" onclick="removeAttachment(${index})"><i class="fa-solid fa-times"></i></button>
            <span class="mini-pill" style="position:absolute;bottom:4px;left:4px;">new</span>`;
        container.appendChild(div);
    });

    if (!container.children.length) {
        container.innerHTML = '<span class="date-label">No photos attached yet.</span>';
    }
}

function removeAttachment(index) {
    state.pendingFiles.splice(index, 1);
    renderPreviews();
}

async function deleteExistingAttachment(id) {
    if (!confirm('Delete this file permanently?')) return;
    try {
        await apiPost(`/api/attachments/${id}/delete/`, {});
        state.existingAttachments = state.existingAttachments.filter(a => a.id !== id);
        renderPreviews();
        toast('File deleted.', 'success');
    } catch (e) { toast(e.message, 'error'); }
}

/* ------------------------------------------------------------
   View details
   ------------------------------------------------------------ */
function docStatusLine(doc) {
    if (!doc) return '<span class="text-muted">No data recorded</span>';
    const renewal = doc.renewal_date || 'Not Set';
    let expiry = doc.expiry_date || 'Not Set';
    if (doc.expiry_date) {
        if (doc.status === 'expired') {
            expiry = `<span class="text-danger fw-bold">${esc(doc.expiry_date)} <i class="fa-solid fa-triangle-exclamation"></i></span>`;
        } else if (doc.status === 'expiring') {
            expiry = `<span class="fw-bold" style="color: #d97706;">${esc(doc.expiry_date)} <i class="fa-solid fa-clock"></i></span>`;
        } else {
            expiry = `<span class="text-primary">${esc(doc.expiry_date)}</span>`;
        }
    }
    const extras = [];
    if (doc.document_number) extras.push(`No. ${esc(doc.document_number)}`);
    if (doc.issued_by) extras.push(esc(doc.issued_by));
    if (doc.amount) extras.push(`Rs ${esc(doc.amount)}`);
    if (doc.renewal_count) extras.push(`${doc.renewal_count} renewal${doc.renewal_count === 1 ? '' : 's'} logged`);

    return `<strong>Renewal:</strong> ${esc(renewal)} <br> <strong>Expiry:</strong> ${expiry}
        ${doc.expiry_date ? `<span class="row-subtext"><i class="fa-solid fa-hourglass-half"></i>${esc(doc.days_phrase)}</span>` : ''}
        ${extras.length ? `<span class="row-subtext"><i class="fa-solid fa-circle-info"></i>${extras.join(' &middot; ')}</span>` : ''}
        ${doc.notes ? `<span class="row-subtext"><i class="fa-solid fa-note-sticky"></i>${esc(doc.notes)}</span>` : ''}`;
}

async function viewVehicle(id) {
    try {
        const data = await apiGet(`/api/vehicles/${id}/`);
        state.detail = data.vehicle;
    } catch (e) { toast(e.message, 'error'); return; }

    const v = state.detail;
    el('viewVehNo').innerText = v.veh_no;
    el('viewModel').innerText = v.model || 'N/A';
    el('viewChassis').innerText = v.chassis || 'N/A';
    el('viewEngine').innerText = v.engine || 'N/A';
    el('viewOdometer').innerText = v.odometer_km ? `${v.odometer_km} km` : 'N/A';
    el('viewOwner').innerText = v.owner_name || 'N/A';
    el('viewDriverName').innerText = v.driver_name || 'Not assigned';
    el('viewDriverPhone').innerHTML = v.driver_phone
        ? `<a href="tel:${esc(v.driver_phone)}">${esc(v.driver_phone)}</a>` : 'N/A';
    el('viewDriverLicence').innerText = v.driver_licence
        ? `${v.driver_licence}${v.driver_licence_expiry ? ` (expires ${v.driver_licence_expiry})` : ''}`
        : 'N/A';

    const remarks = el('viewRemarks');
    remarks.innerText = v.remarks || 'None';
    remarks.className = v.remarks ? '' : 'text-muted';

    el('viewDocuments').innerHTML = DOC_TYPES.map(dt => `
        <p><strong>${esc(dt.name)}:</strong><br>${docStatusLine(v.documents[dt.code])}</p>
    `).join('');

    // Tyres
    const tyres = v.tyres || [];
    el('viewTyre').innerHTML = tyres.length ? `
        <table class="detail-table">
            <thead><tr>
                <th>Position</th><th>Serial No.</th><th>Brand</th><th>Size</th>
                <th>Fitted</th><th>Removed</th><th>Run</th><th>Status</th><th>Notes</th>
            </tr></thead>
            <tbody>${tyres.map(t => `<tr>
                <td>${esc(t.position) || '-'}</td>
                <td><strong>${esc(t.serial_number) || '-'}</strong></td>
                <td>${esc(t.brand) || '-'}</td>
                <td>${esc(t.size) || '-'}</td>
                <td>${esc(t.fitted_date) || '-'}${t.fitted_km !== '' ? `<span class="row-subtext">${esc(t.fitted_km)} km</span>` : ''}</td>
                <td>${esc(t.removed_date) || '-'}${t.removed_km !== '' ? `<span class="row-subtext">${esc(t.removed_km)} km</span>` : ''}</td>
                <td>${t.run_km !== null && t.run_km !== undefined ? `${t.run_km} km` : '-'}</td>
                <td>${esc(t.status_display)}</td>
                <td>${esc(t.notes) || '-'}</td>
            </tr>`).join('')}</tbody>
        </table>` : '<p class="text-muted mb-0">No tyre records.</p>';

    // Gallery
    const gallery = el('viewGallery');
    gallery.innerHTML = '';
    if ((v.attachments || []).length) {
        v.attachments.forEach(att => {
            if (att.is_image) {
                const img = document.createElement('img');
                img.src = att.url;
                img.className = 'view-img';
                img.title = `${att.name} - uploaded ${att.uploaded_at}`;
                img.onclick = () => window.open(att.url, '_blank');
                gallery.appendChild(img);
            } else {
                const link = document.createElement('a');
                link.href = att.url;
                link.target = '_blank';
                link.className = 'view-img d-flex flex-column align-items-center justify-content-center bg-light text-decoration-none text-danger';
                link.innerHTML = `<i class="fa-solid fa-file-pdf fa-3x"></i><span class="date-label mt-2">${esc(att.name)}</span>`;
                gallery.appendChild(link);
            }
        });
    } else {
        gallery.innerHTML = '<p class="text-muted mb-0">No photos attached.</p>';
    }

    // Renewals
    const renewals = v.renewals || [];
    el('viewRenewals').innerHTML = renewals.length ? `
        <table class="detail-table">
            <thead><tr><th>Recorded</th><th>Document</th><th>Previous Expiry</th><th>New Expiry</th><th>Amount</th><th>Note</th><th>By</th></tr></thead>
            <tbody>${renewals.map(r => `<tr>
                <td>${esc(r.recorded_at)}</td>
                <td>${esc(r.document)}</td>
                <td class="text-danger">${esc(r.previous_expiry) || '-'}</td>
                <td class="fw-bold" style="color:#0f7b4f;">${esc(r.expiry_date) || '-'}</td>
                <td>${r.amount ? 'Rs ' + esc(r.amount) : '-'}</td>
                <td>${esc(r.note) || '-'}</td>
                <td>${esc(r.recorded_by) || 'system'}</td>
            </tr>`).join('')}</tbody>
        </table>` : '<p class="text-muted mb-0">No renewals recorded yet. Use the green <i class="fa-solid fa-rotate"></i> button on the fleet table to log one.</p>';

    renderHistory(v.logs || []);

    el('viewEditBtn').onclick = () => { viewModal.hide(); editVehicle(v.id); };
    viewModal.show();
}

function renderHistory(logs) {
    const container = el('viewHistory');
    if (!logs.length) {
        container.innerHTML = '<p class="text-muted mb-0">No changes recorded yet.</p>';
        return;
    }
    container.innerHTML = logs.map(entry => {
        let body;
        if (entry.field && (entry.old_value || entry.new_value)) {
            body = `<strong>${esc(entry.entity_label || entry.entity)}</strong> &mdash; ${esc(entry.field)}:
                <span class="old">${esc(entry.old_value) || 'blank'}</span>
                <i class="fa-solid fa-arrow-right mx-1" style="font-size:0.7rem;"></i>
                <span class="new">${esc(entry.new_value) || 'blank'}</span>`;
        } else {
            body = `<strong>${esc(entry.entity_label || entry.entity || 'Vehicle')}</strong> &mdash; ${esc(entry.note || entry.action_display)}`;
        }
        const note = (entry.note && entry.field) ? `<div class="history-meta"><i class="fa-solid fa-quote-left"></i> ${esc(entry.note)}</div>` : '';
        return `<div class="history-item action-${esc(entry.action)}">
            <div class="history-meta">${esc(entry.created_at)} &middot; ${esc(entry.user)} &middot; ${esc(entry.action_display)}</div>
            <div class="history-body">${body}</div>
            ${note}
        </div>`;
    }).join('');
}

async function addVehicleNote() {
    if (!state.detail) return;
    const text = val('viewNoteInput');
    if (!text) { toast('Type a note first.', 'warn'); return; }
    try {
        const data = await apiPost(`/api/vehicles/${state.detail.id}/note/`, { note: text });
        state.detail.logs = [data.entry].concat(state.detail.logs || []);
        renderHistory(state.detail.logs);
        setVal('viewNoteInput', '');
        toast('Note added to the history.', 'success');
    } catch (e) { toast(e.message, 'error'); }
}

/* ------------------------------------------------------------
   Quick renewal
   ------------------------------------------------------------ */
function openRenewModal(id, code) {
    const vehicle = state.vehicles.find(v => v.id === id) || state.detail;
    if (!vehicle) return;
    state.renewVehicle = vehicle;
    setVal('renewVehicleId', id);
    el('renewVehicleLabel').innerText = vehicle.veh_no;
    showAlert('renewAlert', '');

    // Default to whichever document is most urgent.
    let target = code;
    if (!target) {
        let best = null;
        DOC_TYPES.forEach(dt => {
            const doc = vehicle.documents[dt.code];
            if (!doc || doc.days_left === null || doc.days_left === undefined) return;
            if (!best || doc.days_left < best.days) best = { code: dt.code, days: doc.days_left };
        });
        target = best ? best.code : (DOC_TYPES[0] && DOC_TYPES[0].code);
    }
    setVal('renewDocCode', target);
    setVal('renewRenewalDate', todayISO());
    setVal('renewExpiryDate', '');
    setVal('renewDocNumber', '');
    setVal('renewAmount', '');
    setVal('renewNote', '');
    onRenewDocChange();
    renewModal.show();
}

function onRenewDocChange() {
    const vehicle = state.renewVehicle;
    const code = val('renewDocCode');
    const doc = vehicle && vehicle.documents ? vehicle.documents[code] : null;
    const hint = el('renewCurrent');
    if (doc && doc.expiry_date) {
        hint.innerHTML = `Currently expires <strong>${esc(doc.expiry_date)}</strong> (${esc(doc.days_phrase)}).`;
    } else {
        hint.innerHTML = 'No expiry date recorded yet for this document.';
    }
    if (doc && doc.document_number) setVal('renewDocNumber', doc.document_number);
}

async function saveRenewal() {
    const id = val('renewVehicleId');
    const expiry = val('renewExpiryDate');
    if (!expiry) {
        showAlert('renewAlert', 'Enter the new expiry date.');
        return;
    }
    try {
        const data = await apiPost(`/api/vehicles/${id}/renew/`, {
            code: val('renewDocCode'),
            renewal_date: val('renewRenewalDate'),
            expiry_date: expiry,
            document_number: val('renewDocNumber'),
            amount: val('renewAmount'),
            note: val('renewNote'),
        });
        state.detail = data.vehicle;
        toast(`Renewal saved for ${data.vehicle.veh_no}.`, 'success');
        renewModal.hide();
        await loadVehicles();
    } catch (e) { showAlert('renewAlert', e.message); }
}

/* ------------------------------------------------------------
   Excel export
   ------------------------------------------------------------ */
function exportExcel() {
    const params = new URLSearchParams({ scope: state.filter, q: state.query });
    toast('Preparing the Excel workbook...', 'info');
    window.location.href = `${URLS.exportExcel}?${params.toString()}`;
}

/* ------------------------------------------------------------
   User management
   ------------------------------------------------------------ */
async function openUsersModal() {
    if (!IS_ADMIN) { toast('Access denied: administrator rights required.', 'error'); return; }
    resetUserForm();
    try {
        const data = await apiGet(URLS.users);
        state.users = data.users;
        renderUsersTable();
        usersModal.show();
    } catch (e) { toast(e.message, 'error'); }
}

function renderUsersTable() {
    const tbody = el('usersTableList');
    tbody.innerHTML = '';
    const me = (window.VMS_USERNAME || '').toLowerCase();

    state.users.forEach((u, index) => {
        const isMe = u.username.toLowerCase() === me;
        const tr = document.createElement('tr');
        tr.innerHTML = `
            <td><strong>${esc(u.username)}</strong> ${isMe ? '<span class="badge bg-primary ms-1">You</span>' : ''}</td>
            <td><span class="text-muted">&bull;&bull;&bull;&bull;&bull;&bull;&bull;&bull;</span></td>
            <td>${u.is_admin ? '<span class="badge bg-dark">Administrator</span>' : '<span class="badge bg-secondary">Staff</span>'}</td>
            <td class="text-muted" style="font-size: 0.8rem;">${esc(u.last_login)}</td>
            <td class="text-center">
                <button class="action-btn btn-edit" title="Edit" onclick="editUserAccount(${index})"><i class="fa-solid fa-pen"></i></button>
                <button class="action-btn btn-delete" title="Delete" onclick="deleteUserAccount(${index})" ${isMe ? 'disabled' : ''}><i class="fa-solid fa-trash"></i></button>
            </td>
        `;
        tbody.appendChild(tr);
    });
}

async function saveUserAccount(event) {
    event.preventDefault();
    showAlert('userAlert', '');
    const username = val('accountUsername');
    const password = val('accountPassword');
    const editIndex = val('editUserIndex');

    if (!username) return;
    if (editIndex === '' && !password) {
        showAlert('userAlert', 'A password is required for a new user.');
        return;
    }

    const payload = { username, password, is_admin: checked('accountIsAdmin') };
    const url = editIndex === ''
        ? URLS.userCreate
        : `/api/users/${state.users[editIndex].id}/save/`;

    try {
        await apiPost(url, payload);
        const data = await apiGet(URLS.users);
        state.users = data.users;
        resetUserForm();
        renderUsersTable();
        toast(editIndex === '' ? 'User added.' : 'User updated.', 'success');
    } catch (e) { showAlert('userAlert', e.message); }
}

function editUserAccount(index) {
    const u = state.users[index];
    setVal('editUserIndex', index);
    setVal('accountUsername', u.username);
    setVal('accountPassword', '');
    setChecked('accountIsAdmin', u.is_admin);
    el('accountPassword').placeholder = 'Leave blank to keep the current password';

    el('userFormTitle').innerText = 'Edit User';
    el('saveUserBtn').innerText = 'Update User';
    el('saveUserBtn').className = 'btn btn-warning w-100';
    el('cancelEditUserBtn').classList.remove('d-none');
}

async function deleteUserAccount(index) {
    const u = state.users[index];
    if (!confirm(`Delete user ${u.username}?`)) return;
    try {
        await apiPost(`/api/users/${u.id}/delete/`, {});
        const data = await apiGet(URLS.users);
        state.users = data.users;
        renderUsersTable();
        toast('User deleted.', 'success');
    } catch (e) { showAlert('userAlert', e.message); }
}

function resetUserForm() {
    el('userAccountForm').reset();
    setVal('editUserIndex', '');
    el('accountPassword').placeholder = 'Set a password';
    el('userFormTitle').innerText = 'Add New User';
    el('saveUserBtn').innerText = 'Add User';
    el('saveUserBtn').className = 'btn btn-success w-100';
    el('cancelEditUserBtn').classList.add('d-none');
    showAlert('userAlert', '');
}

/* ------------------------------------------------------------
   Notifications / SMS
   ------------------------------------------------------------ */
async function openNotificationsModal() {
    if (!IS_ADMIN) { toast('Access denied: administrator rights required.', 'error'); return; }
    try {
        await loadSmsConfig();
        notificationsModal.show();
    } catch (e) { toast(e.message, 'error'); }
}

/* ``refillForm`` is false when only the recipient list or log changed, so a
   half-typed token or template is never wiped out from under the user. */
async function loadSmsConfig(refillForm = true) {
    const data = await apiGet(URLS.sms);
    state.smsSettings = data.settings;
    state.recipients = data.recipients;
    if (refillForm) fillSmsForm(data.settings);
    renderRecipients();
    renderSmsLog(data.log);
}

function fillSmsForm(s) {
    setChecked('smsEnabled', s.enabled);

    const provider = el('smsProvider');
    provider.innerHTML = s.provider_choices
        .map(c => `<option value="${esc(c.value)}"${c.value === s.provider ? ' selected' : ''}>${esc(c.label)}</option>`)
        .join('');

    setVal('smsApiToken', '');
    el('smsApiToken').placeholder = s.has_token
        ? `Saved token ${s.token_masked} - type a new one to replace it`
        : 'PASTE_YOUR_API_TOKEN_HERE';
    el('smsTokenHint').innerHTML = s.has_token
        ? `<i class="fa-solid fa-circle-check text-success"></i> A token is stored (${esc(s.token_masked)}). Leave this box empty to keep it.`
        : '<i class="fa-solid fa-circle-exclamation text-warning"></i> No token yet. Until you add one, reminders are written to the log below instead of being sent.';

    setVal('smsApiUrl', s.api_url);
    setVal('smsSenderId', s.sender_id);
    setVal('smsHttpMethod', s.http_method);
    setVal('smsTokenParam', s.token_param);
    setVal('smsSenderParam', s.sender_param);
    setVal('smsToParam', s.to_param);
    setVal('smsMessageParam', s.message_param);
    setVal('smsExtraParams', s.extra_params);

    setVal('smsAlertDays', s.alert_days);
    setVal('smsRepeatEvery', s.repeat_every_days);
    setVal('smsDailyLimit', s.daily_send_limit);
    setChecked('smsNotifyOnExpiry', s.notify_on_expiry);
    setChecked('smsRepeatReminders', s.repeat_reminders);
    setChecked('smsNotifyDriver', s.notify_driver);
    setVal('smsTemplate', s.message_template);

    el('smsLastRun').innerHTML = `Last check: <strong>${esc(s.last_run_at)}</strong>${s.last_run_summary ? ` &middot; ${esc(s.last_run_summary)}` : ''}`;

    let liveText;
    if (s.is_live) {
        liveText = '<span class="status-dot on"></span> Gateway live - messages will be delivered';
    } else if (!s.enabled) {
        liveText = '<span class="status-dot off"></span> Automatic reminders are off';
    } else if (!s.has_token) {
        liveText = '<span class="status-dot warn"></span> Reminders on, but no API token yet - messages are only logged';
    } else if (s.provider === 'console') {
        liveText = '<span class="status-dot warn"></span> Reminders on, but Provider is still "Log only" - pick your provider to go live';
    } else if (!s.api_url) {
        liveText = '<span class="status-dot warn"></span> Reminders on, but the Gateway URL is empty - messages are only logged';
    } else {
        liveText = '<span class="status-dot warn"></span> Reminders on, but the gateway is incomplete - messages are only logged';
    }
    el('smsLiveState').innerHTML = liveText;

    const dot = el('smsStatusDot');
    if (dot) dot.className = `status-dot ${s.is_live ? 'on' : (s.enabled ? 'warn' : 'off')}`;
}

function clearApiToken() {
    if (!confirm('Remove the stored API token? Reminders will fall back to log-only mode.')) return;
    state.clearToken = true;
    setVal('smsApiToken', '');
    el('smsTokenHint').innerHTML = '<i class="fa-solid fa-triangle-exclamation text-danger"></i> Token will be removed when you press Save Settings.';
}

async function saveSmsSettings() {
    const payload = {
        enabled: checked('smsEnabled'),
        provider: val('smsProvider'),
        api_url: val('smsApiUrl'),
        sender_id: val('smsSenderId'),
        http_method: val('smsHttpMethod'),
        token_param: val('smsTokenParam'),
        sender_param: val('smsSenderParam'),
        to_param: val('smsToParam'),
        message_param: val('smsMessageParam'),
        extra_params: val('smsExtraParams'),
        alert_days: val('smsAlertDays'),
        repeat_every_days: val('smsRepeatEvery'),
        daily_send_limit: val('smsDailyLimit'),
        notify_on_expiry: checked('smsNotifyOnExpiry'),
        repeat_reminders: checked('smsRepeatReminders'),
        notify_driver: checked('smsNotifyDriver'),
        message_template: val('smsTemplate'),
    };
    const token = val('smsApiToken');
    if (state.clearToken && !token) payload.api_token = '__clear__';
    else if (token) payload.api_token = token;

    try {
        const data = await apiPost(URLS.smsSave, payload);
        state.clearToken = false;
        state.smsSettings = data.settings;
        fillSmsForm(data.settings);
        showAlert('smsAlert', 'Settings saved.', 'success');
        toast('Notification settings saved.', 'success');
        if (!data.settings.is_live && data.settings.enabled) {
            toast(el('smsLiveState').innerText.trim(), 'warn');
        }
    } catch (e) { showAlert('smsAlert', e.message); }
}

function renderRecipients() {
    const tbody = el('recipientsList');
    if (!state.recipients.length) {
        tbody.innerHTML = '<tr><td colspan="6" class="text-center text-muted py-3">No numbers added yet. Add at least one to receive reminders.</td></tr>';
        return;
    }
    tbody.innerHTML = state.recipients.map(r => `
        <tr>
            <td>${esc(r.name) || '<span class="text-muted">-</span>'}</td>
            <td><strong>${esc(r.phone)}</strong></td>
            <td class="text-center"><input type="checkbox" class="form-check-input" ${r.receive_expiring ? 'checked' : ''} onchange="updateRecipient(${r.id}, 'receive_expiring', this.checked)"></td>
            <td class="text-center"><input type="checkbox" class="form-check-input" ${r.receive_expired ? 'checked' : ''} onchange="updateRecipient(${r.id}, 'receive_expired', this.checked)"></td>
            <td class="text-center"><input type="checkbox" class="form-check-input" ${r.is_active ? 'checked' : ''} onchange="updateRecipient(${r.id}, 'is_active', this.checked)"></td>
            <td class="text-center"><button class="action-btn btn-delete" onclick="deleteRecipient(${r.id})"><i class="fa-solid fa-trash"></i></button></td>
        </tr>
    `).join('');
}

async function addRecipient() {
    const phone = val('recipientPhone');
    if (!phone) { showAlert('smsAlert', 'Enter a phone number first.'); return; }
    try {
        await apiPost(URLS.recipientCreate, { name: val('recipientName'), phone, is_active: true, receive_expiring: true, receive_expired: true });
        setVal('recipientName', '');
        setVal('recipientPhone', '');
        await loadSmsConfig(false);
        showAlert('smsAlert', 'Number added. Remember to press Save Settings if you changed anything above.', 'success');
    } catch (e) { showAlert('smsAlert', e.message); }
}

async function updateRecipient(id, field, value) {
    const rec = state.recipients.find(r => r.id === id);
    if (!rec) return;
    const payload = { name: rec.name, phone: rec.phone, is_active: rec.is_active, receive_expiring: rec.receive_expiring, receive_expired: rec.receive_expired };
    payload[field] = value;
    try {
        await apiPost(`/api/sms/recipients/${id}/save/`, payload);
        rec[field] = value;
    } catch (e) { showAlert('smsAlert', e.message); await loadSmsConfig(false); }
}

async function deleteRecipient(id) {
    if (!confirm('Remove this number from the reminder list?')) return;
    try {
        await apiPost(`/api/sms/recipients/${id}/delete/`, {});
        await loadSmsConfig(false);
    } catch (e) { showAlert('smsAlert', e.message); }
}

async function sendTestSms() {
    const phone = val('smsTestPhone');
    if (!phone) { showAlert('smsAlert', 'Enter a number to test with.'); return; }
    try {
        const data = await apiPost(URLS.smsTest, { phone });
        const kind = data.status === 'sent' ? 'success' : (data.status === 'simulated' ? 'warning' : 'danger');
        showAlert('smsAlert', `Test message: ${data.status_display}. ${data.response || ''}`, kind);
        await loadSmsConfig(false);
    } catch (e) { showAlert('smsAlert', e.message); }
}

async function runAlerts(dryRun) {
    try {
        const data = await apiPost(URLS.smsRun, { dry_run: !!dryRun });
        const s = data.summary;
        const lines = (s.messages || []).map(m => `
            <tr><td>${esc(m.vehicle)}</td><td>${esc(m.phone)}</td><td>${esc(m.status)}</td><td>${esc(m.text)}</td></tr>`).join('');
        el('smsRunOutput').innerHTML = `
            <div class="alert alert-${s.due ? 'info' : 'secondary'} py-2 mb-2" style="font-size: 0.85rem;">
                ${dryRun ? 'Preview' : 'Run finished'}: <strong>${s.due}</strong> reminder(s) due
                ${dryRun ? '' : ` &middot; ${s.sent} sent &middot; ${s.simulated} logged only &middot; ${s.failed} failed`}
                ${s.note ? `<br>${esc(s.note)}` : ''}
            </div>
            ${lines ? `<div style="max-height:200px;overflow-y:auto;"><table class="detail-table">
                <thead><tr><th>Vehicle</th><th>To</th><th>Status</th><th>Message</th></tr></thead>
                <tbody>${lines}</tbody></table></div>` : ''}`;
        if (!dryRun) await loadSmsConfig(false);
    } catch (e) { showAlert('smsAlert', e.message); }
}

function renderSmsLog(log) {
    const tbody = el('smsLogList');
    if (!log || !log.length) {
        tbody.innerHTML = '<tr><td colspan="5" class="text-center text-muted py-3">Nothing sent yet.</td></tr>';
        return;
    }
    const badge = { sent: 'bg-success', failed: 'bg-danger', simulated: 'bg-secondary' };
    tbody.innerHTML = log.map(e => `
        <tr>
            <td class="text-nowrap">${esc(e.created_at)}</td>
            <td>${esc(e.phone)}</td>
            <td>${esc(e.vehicle) || '-'}</td>
            <td><span class="badge ${badge[e.status] || 'bg-secondary'}">${esc(e.status_display)}</span></td>
            <td>${esc(e.message)}${e.response ? `<span class="row-subtext">${esc(e.response)}</span>` : ''}</td>
        </tr>
    `).join('');
}

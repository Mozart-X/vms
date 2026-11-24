/* ============================================================
   Bhotekoshi Group - Vehicle Management System
   Frontend controller. All data lives in the Django backend;
   this file only renders it and posts changes back.
   ============================================================ */

const DOC_TYPES = window.VMS_DOC_TYPES || [];
const TABLE_DOC_TYPES = DOC_TYPES.filter(d => d.show_in_table);
const URLS = window.VMS_URLS || {};
const IS_ADMIN = !!window.VMS_IS_ADMIN;

/* ============================================================
   Bikram Sambat converter.

   Built from the very same table the server uses, delivered packed into the
   page (one character per month, length = 29 + digit). All arithmetic is in
   UTC days so timezones and DST can never shift a date.
   ============================================================ */
const NP = (function () {
    const node = document.getElementById('nepaliCalendarData');
    if (!node) return null;

    let raw;
    try { raw = JSON.parse(node.textContent); }
    catch (e) { return null; }

    const DAY = 86400000;
    const minYear = raw.min_year, maxYear = raw.max_year;
    const monthDays = {};
    const yearStart = {};        // year -> days elapsed since the epoch
    let elapsed = 0;
    for (let y = minYear; y <= maxYear; y++) {
        const base = (y - minYear) * 12;
        const months = [];
        for (let m = 0; m < 12; m++) months.push(29 + Number(raw.packed[base + m]));
        monthDays[y] = months;
        yearStart[y] = elapsed;
        elapsed += months.reduce((a, b) => a + b, 0);
    }
    const totalDays = elapsed;
    const epochMs = Date.parse(raw.min_ad + 'T00:00:00Z');

    function isoToDayIndex(iso) {
        const ms = Date.parse(iso + 'T00:00:00Z');
        if (Number.isNaN(ms)) return null;
        return Math.round((ms - epochMs) / DAY);
    }

    function dayIndexToIso(index) {
        const d = new Date(epochMs + index * DAY);
        return d.toISOString().slice(0, 10);
    }

    function daysInMonth(year, month) {
        const row = monthDays[year];
        return (row && month >= 1 && month <= 12) ? row[month - 1] : null;
    }

    function verified(year) {
        return year >= raw.verified_min && year <= raw.verified_max;
    }

    /** AD 'YYYY-MM-DD' -> {year, month, day, str, verified} or null */
    function fromAd(iso) {
        if (!iso) return null;
        const index = isoToDayIndex(iso);
        if (index === null || index < 0 || index >= totalDays) return null;
        let year = minYear + Math.floor((index * 4) / 1461);
        year = Math.max(minYear, Math.min(year, maxYear));
        while (year < maxYear && yearStart[year + 1] <= index) year++;
        while (year > minYear && yearStart[year] > index) year--;
        let rest = index - yearStart[year];
        for (let m = 0; m < 12; m++) {
            if (rest < monthDays[year][m]) {
                return make(year, m + 1, rest + 1);
            }
            rest -= monthDays[year][m];
        }
        return null;
    }

    /** BS parts -> AD 'YYYY-MM-DD' or null */
    function toAd(year, month, day) {
        const limit = daysInMonth(year, month);
        if (!limit || day < 1 || day > limit) return null;
        let index = yearStart[year] + day - 1;
        for (let m = 0; m < month - 1; m++) index += monthDays[year][m];
        return dayIndexToIso(index);
    }

    function pad(n) { return String(n).padStart(2, '0'); }

    function make(year, month, day) {
        return {
            year: year, month: month, day: day,
            str: `${year}-${pad(month)}-${pad(day)}`,
            monthName: raw.months_en[month - 1],
            monthNameNp: raw.months_np[month - 1],
            verified: verified(year),
        };
    }

    /** Read whatever the user typed: 2083-4-22, 2083/04/22, Devanagari... */
    function parse(text) {
        if (!text) return null;
        let s = String(text).trim();
        const devanagari = '०१२३४५६७८९';
        for (let i = 0; i < 10; i++) s = s.split(devanagari[i]).join(String(i));
        const parts = s.split(/[^\d]+/).filter(Boolean);
        if (parts.length !== 3) return null;
        let [year, month, day] = parts.map(Number);
        if (year < 100) year += 2000;
        if (!daysInMonth(year, month)) return null;
        if (day < 1 || day > daysInMonth(year, month)) return null;
        return make(year, month, day);
    }

    /** AD iso -> '2083-04-22' (or '' when unconvertible) */
    function adToBsString(iso) {
        const bs = fromAd(iso);
        return bs ? bs.str : '';
    }

    /** AD iso -> '22 Shrawan 2083' */
    function adToBsLong(iso) {
        const bs = fromAd(iso);
        return bs ? `${bs.day} ${bs.monthName} ${bs.year}` : '';
    }

    return {
        fromAd, toAd, parse, adToBsString, adToBsLong, daysInMonth, verified,
        minYear, maxYear, minAd: raw.min_ad, maxAd: raw.max_ad,
        verifiedMin: raw.verified_min, verifiedMax: raw.verified_max,
    };
})();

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
    calendar: 'ad',          // which calendar the fleet table shows
};

let formModal, viewModal, usersModal, notificationsModal, renewModal, tyreChangeModal;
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
   Paired A.D. / B.S. date fields

   Every A.D. input carries data-bs-twin and every B.S. input carries
   data-ad-twin. Typing in either one fills the other, so it does not matter
   which calendar the paperwork in front of you uses.
   ------------------------------------------------------------ */
function bsHintFor(input, bs) {
    // Warn when the Nepali year is one the almanac has not fixed yet.
    input.classList.remove('is-bad');
    if (bs && !bs.verified) {
        input.title = `B.S. ${bs.year} is beyond the officially published almanac `
            + `(verified to ${NP.verifiedMax}), so this conversion may be a day out. `
            + `The A.D. date is what the system stores and uses.`;
    } else if (bs) {
        input.title = `${bs.day} ${bs.monthName} ${bs.year} B.S.`;
    } else {
        input.title = '';
    }
}

function syncBsFromAd(adInput) {
    if (!NP) return;
    const twin = document.getElementById(adInput.dataset.bsTwin || '');
    if (!twin) return;
    const value = adInput.value;
    if (!value) { twin.value = ''; twin.classList.remove('is-bad'); twin.title = ''; return; }
    const bs = NP.fromAd(value);
    twin.value = bs ? bs.str : '';
    bsHintFor(twin, bs);
    if (!bs) {
        twin.title = `${value} is outside the supported Nepali calendar range `
            + `(${NP.minAd} to ${NP.maxAd}).`;
    }
}

function syncAdFromBs(bsInput) {
    if (!NP) return;
    const twin = document.getElementById(bsInput.dataset.adTwin || '');
    if (!twin) return;
    const text = bsInput.value.trim();
    if (!text) { twin.value = ''; bsInput.classList.remove('is-bad'); bsInput.title = ''; return; }
    const bs = NP.parse(text);
    if (!bs) {
        bsInput.classList.add('is-bad');
        bsInput.title = `Not a Bikram Sambat date. Use year-month-day, `
            + `e.g. 2083-04-22 (B.S. ${NP.minYear}-${NP.maxYear}).`;
        return;
    }
    bsInput.value = bs.str;                     // tidy up 2083/4/5 -> 2083-04-05
    twin.value = NP.toAd(bs.year, bs.month, bs.day) || '';
    bsHintFor(bsInput, bs);
}

function wireDatePairs(root) {
    if (!NP) return;
    (root || document).querySelectorAll('input.bs-ad[data-bs-twin]').forEach(input => {
        if (input.dataset.paired) return;
        input.dataset.paired = '1';
        input.addEventListener('change', () => syncBsFromAd(input));
        input.addEventListener('input', () => syncBsFromAd(input));
    });
    (root || document).querySelectorAll('input.bs-np[data-ad-twin]').forEach(input => {
        if (input.dataset.paired) return;
        input.dataset.paired = '1';
        input.addEventListener('change', () => syncAdFromBs(input));
        input.addEventListener('blur', () => syncAdFromBs(input));
    });
}

/** Refresh every B.S. box from its A.D. partner - used after filling a form. */
function refreshDatePairs(root) {
    if (!NP) return;
    (root || document).querySelectorAll('input.bs-ad[data-bs-twin]')
        .forEach(syncBsFromAd);
}

/* ------------------------------------------------------------
   Suggested expiry dates

   Each document type carries how long it normally runs for (Pollution 6
   months, the rest 12 - editable in the admin). Entering the renewal date
   fills the expiry in for you, but it is only ever a suggestion: the moment
   you touch the expiry field yourself it stops being overwritten, because the
   date printed on the paper always wins.
   ------------------------------------------------------------ */
function addMonths(iso, months) {
    const parts = iso.split('-').map(Number);
    if (parts.length !== 3 || parts.some(Number.isNaN)) return '';
    const [y, m, d] = parts;
    const target = new Date(Date.UTC(y, m - 1 + months, d));
    // Rolling onto a shorter month (31 Jan + 1 month) must not spill over.
    if (target.getUTCDate() !== d) target.setUTCDate(0);
    return target.toISOString().slice(0, 10);
}

/** Wire a renewal field to its expiry field for a given validity period. */
function wireExpirySuggestion(renewalId, expiryId, months, hintId) {
    const renewal = el(renewalId);
    const expiry = el(expiryId);
    if (!renewal || !expiry || !months) return;
    if (renewal.dataset.suggests) return;
    renewal.dataset.suggests = '1';

    // Anything the user types into the expiry box makes it theirs for good.
    expiry.addEventListener('input', () => {
        if (!expiry.dataset.applyingSuggestion) expiry.dataset.manual = '1';
    });

    const suggest = () => {
        if (!renewal.value) return;
        if (expiry.dataset.manual === '1' && expiry.value) return;
        const guess = addMonths(renewal.value, months);
        if (!guess) return;
        expiry.dataset.applyingSuggestion = '1';
        expiry.value = guess;
        expiry.dispatchEvent(new Event('input'));   // keeps the B.S. twin in step
        delete expiry.dataset.applyingSuggestion;
        const hint = hintId ? el(hintId) : null;
        if (hint) {
            hint.innerHTML = `<i class="fa-solid fa-wand-magic-sparkles"></i> `
                + `Suggested ${months} month${months === 1 ? '' : 's'} on — `
                + `change it if the document says otherwise.`;
        }
    };
    renewal.addEventListener('change', suggest);
}

function wireAllExpirySuggestions() {
    DOC_TYPES.forEach(dt => {
        wireExpirySuggestion(`doc-${dt.code}-renewal`, `doc-${dt.code}-expiry`,
                             dt.default_validity_months, `doc-${dt.code}-hint`);
    });
}

/** Forget "the user typed this" marks, so a fresh form suggests again. */
function resetExpirySuggestions(root) {
    (root || document).querySelectorAll('input.bs-ad').forEach(input => {
        delete input.dataset.manual;
    });
    DOC_TYPES.forEach(dt => {
        const hint = el(`doc-${dt.code}-hint`);
        if (hint) hint.innerHTML = '';
    });
}

/* Which calendar the fleet table shows. A.D. is the default, so the table
   looks exactly as it always did unless the switch is turned on. */
function preferredCalendar() {
    try { return localStorage.getItem('vms_calendar') === 'bs' ? 'bs' : 'ad'; }
    catch (e) { return 'ad'; }
}

function toggleCalendar() {
    state.calendar = el('bsToggle').checked ? 'bs' : 'ad';
    try { localStorage.setItem('vms_calendar', state.calendar); } catch (e) { /* private mode */ }
    renderTable();
}

/* ------------------------------------------------------------
   Boot
   ------------------------------------------------------------ */
document.addEventListener('DOMContentLoaded', async function () {
    formModal = new bootstrap.Modal(el('addVehicleModal'));
    viewModal = new bootstrap.Modal(el('viewVehicleModal'));
    renewModal = new bootstrap.Modal(el('renewModal'));
    tyreChangeModal = new bootstrap.Modal(el('tyreChangeModal'));
    if (el('usersModal')) usersModal = new bootstrap.Modal(el('usersModal'));
    if (el('notificationsModal')) notificationsModal = new bootstrap.Modal(el('notificationsModal'));

    el('fleetSearch').addEventListener('keyup', onSearchKeyup);
    document.querySelectorAll('#sidebar ul li').forEach(li =>
        li.addEventListener('click', () => toggleNav(false)));
    el('modalFileInput').addEventListener('change', handleFileUpload);
    el('viewNoteInput').addEventListener('keydown', e => { if (e.key === 'Enter') addVehicleNote(); });

    // Nepali dates: pair up the A.D./B.S. boxes and restore the table preference
    wireDatePairs(document);
    wireAllExpirySuggestions();
    state.calendar = preferredCalendar();
    const bsSwitch = el('bsToggle');
    if (bsSwitch) bsSwitch.checked = state.calendar === 'bs';
    if (!NP && bsSwitch) {
        bsSwitch.disabled = true;
        bsSwitch.parentElement.title = 'Nepali calendar data failed to load.';
    }

    try {
        const boot = await apiGet(URLS.bootstrap);
        state.tyrePositions = boot.tyre_positions || [];
        state.tyreReasons = boot.tyre_reasons || [];
        state.tyreOutcomes = boot.tyre_outcomes || [];
        showSmsFailBanner((boot.sms || {}).failures_recent || 0);
    } catch (e) { /* non-fatal - these only populate dropdowns */ }

    loadVehicles();
});

function showSmsFailBanner(count) {
    const banner = el('smsFailBanner');
    if (!banner) return;
    if (count > 0) {
        el('smsFailText').innerText =
            `${count} SMS reminder${count === 1 ? '' : 's'} failed to send in the last 3 days. `
            + `The gateway may be rejecting messages (e.g. wrong/expired API token). `
            + `Reminders are NOT reaching anyone until this is fixed.`;
        banner.classList.remove('d-none');
        banner.classList.add('d-flex');
    } else {
        banner.classList.add('d-none');
        banner.classList.remove('d-flex');
    }
    const dot = el('smsStatusDot');
    if (dot && count > 0) { dot.className = 'status-dot off'; dot.title = `${count} SMS failed recently`; }
}

function toggleNav(force) {
    const sidebar = el('sidebar');
    const backdrop = el('navBackdrop');
    if (!sidebar) return;
    const open = force === undefined ? !sidebar.classList.contains('open') : force;
    sidebar.classList.toggle('open', open);
    if (backdrop) backdrop.classList.toggle('show', open);
}

function logoutUser() {
    window.location.href = URLS.logout;
}

/* ------------------------------------------------------------
   Loading & rendering the fleet table
   ------------------------------------------------------------ */
function onSearchKeyup() {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
        state.query = el('fleetSearch').value.trim();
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
    const retired = state.counts.retired || 0;
    const badge = el('retiredCount');
    if (badge) {
        badge.innerText = retired;
        badge.style.display = retired ? '' : 'none';
    }
}

function filterTable(type, navNode) {
    state.filter = type;
    const label = el('currentFilterLabel');
    label.style.backgroundColor = '';        // reset any inline colour from a previous filter
    if (type === 'all') { label.innerHTML = 'Showing: All'; label.className = 'badge bg-secondary ms-2'; }
    else if (type === 'active') { label.innerHTML = 'Showing: Fully Active'; label.className = 'badge bg-success ms-2'; }
    else if (type === 'expiring') { label.innerHTML = 'Showing: Expiring Soon'; label.className = 'badge ms-2'; label.style.backgroundColor = '#d97706'; }
    else if (type === 'expired') { label.innerHTML = 'Showing: Expired'; label.className = 'badge bg-danger ms-2'; }
    else if (type === 'retired') { label.innerHTML = 'Showing: Retired'; label.className = 'badge ms-2'; label.style.backgroundColor = '#6c757d'; }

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

    // A.D. is the default so the table reads exactly as it always has; the
    // switch above the table promotes B.S. and demotes A.D. to a sub-line.
    const showBs = state.calendar === 'bs' && doc.expiry_date_bs;
    const primary = esc(showBs ? doc.expiry_date_bs : doc.expiry_date);
    const secondary = showBs
        ? `<span class="alt-date">${esc(doc.expiry_date)} A.D.</span>`
        : '';
    const hint = esc(`${doc.days_phrase} · ${doc.expiry_date} A.D. `
                     + (doc.expiry_date_bs ? `= ${doc.expiry_date_bs} B.S.` : ''));

    if (doc.status === 'expired') {
        return `<span class="text-danger fw-bold" title="${hint}">${primary} <i class="fa-solid fa-triangle-exclamation"></i></span>${secondary}`;
    }
    if (doc.status === 'expiring') {
        return `<span class="fw-bold" style="color: #d97706;" title="${hint}">${primary} <i class="fa-solid fa-clock"></i></span>${secondary}`;
    }
    return `<span title="${hint}">${primary}</span>${secondary}`;
}

function statusBadgeHTML(status) {
    if (status === 'expired') return '<span class="badge bg-danger">Expired</span>';
    if (status === 'expiring') return '<span class="badge" style="background-color: #d97706;">Expiring Soon</span>';
    return '<span class="badge bg-success">Active</span>';
}

/* Two layouts from the same data: the classic table on wide screens (desktop)
   and one card per vehicle on narrow screens (phone/tablet). CSS shows whichever
   fits the viewport, so both are kept in sync without reacting to resizes. */
function renderTable() {
    renderVehicleCards();
    renderVehicleRows();
}

/* Cards: number/name header, a chip per document type (renewal + expiry date,
   colour-coded by status), then the action buttons - all boxed together. Chips
   grow automatically as document types are added in the admin. */
function renderVehicleCards() {
    const container = el('vehicleCards');
    if (!container) return;
    if (!state.vehicles.length) {
        container.innerHTML = `<div class="vehicle-empty text-center text-muted py-5">${emptyMessage()}</div>`;
        return;
    }
    container.innerHTML = state.vehicles.map(vehicleCardHTML).join('');
}

function emptyMessage() {
    return state.query ? `No vehicles match "${esc(state.query)}".`
                       : 'No vehicles match this view.';
}

/* The original desktop table. */
function renderVehicleRows() {
    const tbody = el('vehicleTableBody');
    if (!tbody) return;
    const columns = 4 + TABLE_DOC_TYPES.length;
    tbody.innerHTML = '';
    if (!state.vehicles.length) {
        tbody.innerHTML = `<tr><td colspan="${columns}" class="text-center text-muted py-4">${emptyMessage()}</td></tr>`;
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
        if (!v.is_active) row.classList.add('retired-row');
        row.innerHTML = `
            <td><strong>${esc(v.veh_no)}</strong>${driverLine}${tyreLine}</td>
            <td>${esc(v.model) || '-'}</td>
            ${docCells}
            <td>${v.is_active ? statusBadgeHTML(v.status) : '<span class="badge bg-secondary"><i class="fa-solid fa-ban"></i> Retired</span>'}</td>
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

function docChipHTML(doc, dt) {
    const label = esc(dt.short_name || dt.name);
    if (!doc || !doc.expiry_date) {
        return `<div class="doc-chip unset">
            <div class="dc-name">${label}</div>
            <div class="dc-date"><span class="dc-k">Exp</span> not set</div>
        </div>`;
    }
    const bs = state.calendar === 'bs';
    const exp = (bs && doc.expiry_date_bs) ? doc.expiry_date_bs : doc.expiry_date;
    const ren = doc.renewal_date
        ? ((bs && doc.renewal_date_bs) ? doc.renewal_date_bs : doc.renewal_date)
        : '—';
    // Same status icons the desktop table uses: a warning triangle once expired,
    // a clock while it is counting down.
    const icon = doc.status === 'expired'
        ? ' <i class="fa-solid fa-triangle-exclamation"></i>'
        : doc.status === 'expiring'
            ? ' <i class="fa-solid fa-clock"></i>'
            : '';
    return `<div class="doc-chip status-${esc(doc.status)}" title="${esc(doc.days_phrase)}">
        <div class="dc-name">${label}</div>
        <div class="dc-date"><span class="dc-k">Ren</span> ${esc(ren)}</div>
        <div class="dc-date dc-exp"><span class="dc-k">Exp</span> ${esc(exp)}${icon}</div>
    </div>`;
}

function vehicleCardHTML(v) {
    const retired = !v.is_active;
    const statusClass = retired ? 'retired' : v.status;
    const driver = v.driver_name
        ? `${esc(v.driver_name)}${v.driver_phone ? ' &middot; ' + esc(v.driver_phone) : ''}`
        : 'No driver assigned';
    const tyreLine = v.tyre_total
        ? ` &middot; <i class="fa-solid fa-circle-dot"></i> ${v.tyre_count} tyre${v.tyre_count === 1 ? '' : 's'}`
        : '';
    const chips = DOC_TYPES.map(dt => docChipHTML(v.documents[dt.code], dt)).join('');
    const badge = retired
        ? '<span class="badge bg-secondary"><i class="fa-solid fa-ban"></i> Retired</span>'
        : statusBadgeHTML(v.status);
    return `
    <div class="vehicle-card status-${statusClass}">
        <div class="vc-head">
            <div class="vc-title">
                <span class="vc-no">${esc(v.veh_no)}</span>
                ${v.model ? `<span class="vc-model">${esc(v.model)}</span>` : ''}
            </div>
            ${badge}
        </div>
        <div class="vc-driver"><i class="fa-solid fa-id-card"></i> ${driver}${tyreLine}</div>
        <div class="vc-docs">${chips}</div>
        <div class="vc-actions">
            <button class="action-btn btn-view" title="View full details" onclick="viewVehicle(${v.id})"><i class="fa-solid fa-eye"></i></button>
            <button class="action-btn btn-renew" title="Record a renewal" onclick="openRenewModal(${v.id})"><i class="fa-solid fa-rotate"></i></button>
            <button class="action-btn btn-edit" title="Edit" onclick="editVehicle(${v.id})"><i class="fa-solid fa-pen-to-square"></i></button>
            <button class="action-btn btn-delete" title="Delete" onclick="deleteVehicle(${v.id})"><i class="fa-solid fa-trash"></i></button>
        </div>
    </div>`;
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
                <input type="date" class="form-control form-control-sm tyre-fitted-date tyre-date" value="${esc(tyre.fitted_date)}">
                <span class="alt-date tyre-date-bs"></span>
            </div>
            <div class="col-md-3">
                <div class="date-label">Fitted at km</div>
                <input type="number" min="0" class="form-control form-control-sm tyre-fitted-km" value="${esc(tyre.fitted_km)}">
            </div>
            <div class="col-md-3">
                <div class="date-label">Removed Date</div>
                <input type="date" class="form-control form-control-sm tyre-removed-date tyre-date" value="${esc(tyre.removed_date)}">
                <span class="alt-date tyre-date-bs"></span>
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
    wireTyreDates(div);
}

/* Tyre dates are entered in A.D.; the Nepali date is shown underneath so you
   can still check it against the paperwork. */
function wireTyreDates(row) {
    if (!NP) return;
    row.querySelectorAll('input.tyre-date').forEach(input => {
        const label = input.parentElement.querySelector('.tyre-date-bs');
        const paint = () => {
            const bs = input.value ? NP.fromAd(input.value) : null;
            label.textContent = bs ? `${bs.str} B.S.` : '';
            label.classList.toggle('approx', !!bs && !bs.verified);
            label.title = bs && !bs.verified
                ? `B.S. ${bs.year} is beyond the published almanac - may be a day out.`
                : '';
        };
        input.addEventListener('change', paint);
        input.addEventListener('input', paint);
        paint();
    });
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
    refreshDatePairs(el('vehicleForm'));   // clears the B.S. boxes too
    resetExpirySuggestions(el('vehicleForm'));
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
    setChecked('modalIsActive', vehicle.is_active);

    DOC_TYPES.forEach(dt => {
        const doc = vehicle.documents[dt.code] || {};
        setVal(`doc-${dt.code}-renewal`, doc.renewal_date || '');
        setVal(`doc-${dt.code}-expiry`, doc.expiry_date || '');
        setVal(`doc-${dt.code}-number`, doc.document_number || '');
        setVal(`doc-${dt.code}-issuer`, doc.issued_by || '');
        setVal(`doc-${dt.code}-amount`, doc.amount || '');
        setVal(`doc-${dt.code}-notes`, doc.notes || '');
        // A date already on record is the real one - never let a suggestion
        // overwrite it if the renewal date is edited.
        if (doc.expiry_date) {
            const field = el(`doc-${dt.code}-expiry`);
            if (field) field.dataset.manual = '1';
        }
        if (doc.document_number || doc.issued_by || doc.amount || doc.notes) {
            const extra = el(`doc-${dt.code}-extra`);
            if (extra) extra.classList.remove('d-none');
        }
    });

    (vehicle.tyres || []).forEach(t => addTyreRow(t));
    if ((vehicle.tyres || []).length) el('tyreSection').classList.remove('d-none');

    state.existingAttachments = (vehicle.attachments || []).slice();
    renderPreviews();
    refreshDatePairs(el('vehicleForm'));   // fill every B.S. box from its A.D. twin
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
            renewal_date_bs: val(`doc-${dt.code}-renewal-bs`),
            expiry_date_bs: val(`doc-${dt.code}-expiry-bs`),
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
        driver_licence_expiry_bs: val('modalDriverLicenceExpiryBs'),
        odometer_km: val('modalOdometer'),
        owner_name: val('modalOwner'),
        remarks: val('modalRemarks'),
        is_active: checked('modalIsActive'),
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
        if (editId) {
            await loadVehicles();
        } else {
            // A brand-new vehicle has no expiring/expired documents yet, so it
            // does not match an active "Expiring"/"Expired" filter or a running
            // search - which makes a successful save look like nothing happened
            // (the vehicle is there in /admin but hidden on the dashboard).
            // Snap back to the full, unfiltered list so what was just added is
            // always visible.
            state.query = '';
            if (el('fleetSearch')) el('fleetSearch').value = '';
            filterTable('all');
        }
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
/** Nepali sub-line for a date, flagged when the B.S. year is only projected.
    Renders as "22 Shrawan 2083 B.S. (2083-04-22)". */
function bsLine(bsValue, longText) {
    if (!bsValue) return '';
    const year = parseInt(bsValue.slice(0, 4), 10);
    const approx = NP && !NP.verified(year);
    const mark = approx
        ? ` <i class="fa-solid fa-circle-question approx-flag" title="B.S. ${year} is beyond the officially published almanac, so this may be a day out. The A.D. date is what the system stores and uses."></i>`
        : '';
    const text = longText
        ? `${esc(longText)} B.S. (${esc(bsValue)})`
        : `${esc(bsValue)} B.S.`;
    return `<span class="alt-date${approx ? ' approx' : ''}">${text}${mark}</span>`;
}

function docStatusLine(doc) {
    if (!doc) return '<span class="text-muted">No data recorded</span>';
    const renewal = doc.renewal_date
        ? `${esc(doc.renewal_date)}${doc.renewal_date_bs ? ` <span class="text-muted">(${esc(doc.renewal_date_bs)} B.S.)</span>` : ''}`
        : 'Not Set';
    let expiry = doc.expiry_date || 'Not Set';
    if (doc.expiry_date) {
        if (doc.status === 'expired') {
            expiry = `<span class="text-danger fw-bold">${esc(doc.expiry_date)} <i class="fa-solid fa-triangle-exclamation"></i></span>`;
        } else if (doc.status === 'expiring') {
            expiry = `<span class="fw-bold" style="color: #d97706;">${esc(doc.expiry_date)} <i class="fa-solid fa-clock"></i></span>`;
        } else {
            expiry = `<span class="text-primary">${esc(doc.expiry_date)}</span>`;
        }
        expiry += bsLine(doc.expiry_date_bs, doc.expiry_date_bs_long);
    }
    const extras = [];
    if (doc.document_number) extras.push(`No. ${esc(doc.document_number)}`);
    if (doc.issued_by) extras.push(esc(doc.issued_by));
    if (doc.amount) extras.push(`Rs ${esc(doc.amount)}`);
    if (doc.renewal_count) extras.push(`${doc.renewal_count} renewal${doc.renewal_count === 1 ? '' : 's'} logged`);

    return `<strong>Renewal:</strong> ${renewal} <br> <strong>Expiry:</strong> ${expiry}
        ${doc.expiry_date ? `<span class="row-subtext"><i class="fa-solid fa-hourglass-half"></i>${esc(doc.days_phrase)}</span>` : ''}
        ${extras.length ? `<span class="row-subtext"><i class="fa-solid fa-circle-info"></i>${extras.join(' &middot; ')}</span>` : ''}
        ${doc.notes ? `<span class="row-subtext"><i class="fa-solid fa-note-sticky"></i>${esc(doc.notes)}</span>` : ''}`;
}

async function viewVehicle(id) {
    try {
        const data = await apiGet(`/api/vehicles/${id}/`);
        state.detail = data.vehicle;
    } catch (e) { toast(e.message, 'error'); return; }

    renderVehicleDetail(state.detail);
    viewModal.show();
}

function renderVehicleDetail(v) {
    el('viewVehNo').innerText = v.veh_no;
    el('viewModel').innerText = v.model || 'N/A';
    el('viewChassis').innerText = v.chassis || 'N/A';
    el('viewEngine').innerText = v.engine || 'N/A';
    el('viewOdometer').innerText = v.odometer_km ? `${v.odometer_km} km` : 'N/A';
    el('viewOwner').innerText = v.owner_name || 'N/A';
    el('viewDriverName').innerText = v.driver_name || 'Not assigned';
    el('viewDriverPhone').innerHTML = v.driver_phone
        ? `<a href="tel:${esc(v.driver_phone)}">${esc(v.driver_phone)}</a>` : 'N/A';
    el('viewDriverLicence').innerHTML = v.driver_licence
        ? esc(v.driver_licence)
          + (v.driver_licence_expiry
              ? ` <span class="text-muted">(expires ${esc(v.driver_licence_expiry)})</span>`
                + bsLine(v.driver_licence_expiry_bs)
              : '')
        : 'N/A';

    const remarks = el('viewRemarks');
    remarks.innerText = v.remarks || 'None';
    remarks.className = v.remarks ? '' : 'text-muted';

    el('viewDocuments').innerHTML = DOC_TYPES.map(dt => {
        const history = documentHistory(v, dt.name);
        const count = history.renewals.length + history.changes.length;
        return `
        <div class="doc-block" id="docblock-${esc(dt.code)}">
            <div class="doc-block-head" onclick="toggleDocHistory('${esc(dt.code)}')"
                 title="Click to see everything that has happened to this document">
                <strong>${esc(dt.name)}</strong>
                <span class="doc-block-count">
                    <i class="fa-solid fa-clock-rotate-left"></i>
                    ${count} record${count === 1 ? '' : 's'}
                    <i class="fa-solid fa-chevron-down doc-block-chevron"></i>
                </span>
            </div>
            <div class="doc-block-body">${docStatusLine(v.documents[dt.code])}</div>
            <div class="doc-block-history d-none" id="dochist-${esc(dt.code)}">
                ${renderDocumentHistory(history)}
            </div>
        </div>`;
    }).join('');

    // Tyres
    const tyres = v.tyres || [];
    el('viewTyre').innerHTML = tyres.length ? `
        <table class="detail-table">
            <thead><tr>
                <th>Position</th><th>Serial No.</th><th>Brand</th><th>Size</th>
                <th>Fitted</th><th>Removed</th><th>Run</th><th>Status</th><th>Notes</th>
                <th class="text-center">Change</th>
            </tr></thead>
            <tbody>${tyres.map(t => `<tr${t.status === 'removed' ? ' class="text-muted"' : ''}>
                <td>${esc(t.position) || '-'}</td>
                <td><strong>${esc(t.serial_number) || '-'}</strong></td>
                <td>${esc(t.brand) || '-'}</td>
                <td>${esc(t.size) || '-'}</td>
                <td>${esc(t.fitted_date) || '-'}${bsLine(t.fitted_date_bs)}${t.fitted_km !== '' ? `<span class="row-subtext">${esc(t.fitted_km)} km</span>` : ''}</td>
                <td>${esc(t.removed_date) || '-'}${bsLine(t.removed_date_bs)}${t.removed_km !== '' ? `<span class="row-subtext">${esc(t.removed_km)} km</span>` : ''}</td>
                <td>${t.run_km !== null && t.run_km !== undefined ? `${t.run_km} km` : '-'}</td>
                <td>${esc(t.status_display)}</td>
                <td>${esc(t.notes) || '-'}</td>
                <td class="text-center">${t.status === 'removed'
                    ? '<span class="text-muted">—</span>'
                    : `<button class="action-btn btn-renew" title="Record this tyre being changed" onclick="openTyreChangeModal(${t.id})"><i class="fa-solid fa-right-left"></i></button>`}</td>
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
                <td class="text-danger">${esc(r.previous_expiry) || '-'}${bsLine(r.previous_expiry_bs)}</td>
                <td class="fw-bold" style="color:#0f7b4f;">${esc(r.expiry_date) || '-'}${bsLine(r.expiry_date_bs)}</td>
                <td>${r.amount ? 'Rs ' + esc(r.amount) : '-'}</td>
                <td>${esc(r.note) || '-'}</td>
                <td>${esc(r.recorded_by) || 'system'}</td>
            </tr>`).join('')}</tbody>
        </table>` : '<p class="text-muted mb-0">No renewals recorded yet. Use the green <i class="fa-solid fa-rotate"></i> button on the fleet table to log one.</p>';

    renderTyreChanges(v.tyre_changes || []);
    renderHistory(v.logs || []);

    el('viewEditBtn').onclick = () => { viewModal.hide(); editVehicle(v.id); };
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

/* ------------------------------------------------------------
   Per-document history

   Everything that has happened to one document: each renewal (what the expiry
   was before, what it became, what it cost) and each individual field edit.
   Both come from data already loaded with the vehicle, so opening one of these
   costs nothing.
   ------------------------------------------------------------ */
function documentHistory(vehicle, docName) {
    return {
        name: docName,
        renewals: (vehicle.renewals || []).filter(r => r.document === docName),
        changes: (vehicle.logs || []).filter(
            l => l.entity === 'document' && l.entity_label === docName),
    };
}

function renderDocumentHistory(history) {
    if (!history.renewals.length && !history.changes.length) {
        return '<p class="text-muted mb-0" style="font-size:0.8rem;">'
            + 'Nothing recorded for this document yet. Renewals and edits will appear here.</p>';
    }

    let html = '';

    if (history.renewals.length) {
        html += `<div class="doc-hist-title">Renewals</div>
        <table class="detail-table mb-2">
            <thead><tr>
                <th>Recorded</th><th>Was Expiring</th><th>Renewed On</th>
                <th>Now Expires</th><th>Amount</th><th>Narration</th><th>By</th>
            </tr></thead>
            <tbody>${history.renewals.map(r => `<tr>
                <td class="text-nowrap">${esc(r.recorded_at)}</td>
                <td class="text-danger">${esc(r.previous_expiry) || '-'}${bsLine(r.previous_expiry_bs)}</td>
                <td>${esc(r.renewal_date) || '-'}${bsLine(r.renewal_date_bs)}</td>
                <td class="fw-bold" style="color:#0f7b4f;">${esc(r.expiry_date) || '-'}${bsLine(r.expiry_date_bs)}</td>
                <td>${r.amount ? 'Rs ' + esc(r.amount) : '-'}</td>
                <td>${esc(r.note) || '-'}</td>
                <td>${esc(r.recorded_by) || 'system'}</td>
            </tr>`).join('')}</tbody>
        </table>`;
    }

    if (history.changes.length) {
        html += `<div class="doc-hist-title">Every change</div>
        <div class="history-list" style="max-height:220px;">
            ${history.changes.map(entry => {
                const body = (entry.field && (entry.old_value || entry.new_value))
                    ? `${esc(entry.field)}:
                       <span class="old">${esc(entry.old_value) || 'blank'}</span>
                       <i class="fa-solid fa-arrow-right mx-1" style="font-size:0.65rem;"></i>
                       <span class="new">${esc(entry.new_value) || 'blank'}</span>`
                    : esc(entry.note || entry.action_display);
                return `<div class="history-item action-${esc(entry.action)}">
                    <div class="history-meta">${esc(entry.created_at)} &middot; ${esc(entry.user)} &middot; ${esc(entry.action_display)}</div>
                    <div class="history-body">${body}</div>
                    ${entry.note && entry.field ? `<div class="history-meta"><i class="fa-solid fa-quote-left"></i> ${esc(entry.note)}</div>` : ''}
                </div>`;
            }).join('')}
        </div>`;
    }

    return html;
}

function toggleDocHistory(code) {
    const panel = el(`dochist-${code}`);
    const block = el(`docblock-${code}`);
    if (!panel) return;
    const opening = panel.classList.contains('d-none');
    panel.classList.toggle('d-none', !opening);
    if (block) block.classList.toggle('open', opening);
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
    delete el('renewExpiryDate').dataset.manual;

    // wire the suggestion once
    const renewalField = el('renewRenewalDate');
    if (!renewalField.dataset.suggests) {
        renewalField.dataset.suggests = '1';
        renewalField.addEventListener('change', suggestRenewExpiry);
        el('renewExpiryDate').addEventListener('input', function () {
            if (!this.dataset.applyingSuggestion) this.dataset.manual = '1';
        });
    }

    refreshDatePairs(el('renewModal'));
    onRenewDocChange();
    renewModal.show();
}

function onRenewDocChange() {
    const vehicle = state.renewVehicle;
    const code = val('renewDocCode');
    const doc = vehicle && vehicle.documents ? vehicle.documents[code] : null;
    const hint = el('renewCurrent');
    const moves = el('renewMovesNote');

    if (doc && doc.expiry_date) {
        hint.innerHTML = `Currently expires <strong>${esc(doc.expiry_date)}</strong>`
            + (doc.expiry_date_bs ? ` (${esc(doc.expiry_date_bs)} B.S.)` : '')
            + ` — ${esc(doc.days_phrase)}.`;
        moves.innerHTML = `<i class="fa-solid fa-box-archive"></i> `
            + `The current expiry <strong>${esc(doc.expiry_date)}</strong> moves into the `
            + `renewal record, and the countdown restarts from the new date below.`;
    } else {
        hint.innerHTML = 'No expiry date recorded yet for this document.';
        moves.innerHTML = `<i class="fa-solid fa-box-archive"></i> `
            + `Nothing to archive — this will be the first recorded validity.`;
    }
    if (doc && doc.document_number) setVal('renewDocNumber', doc.document_number);

    // Re-point the suggestion at the newly selected document's validity period.
    const expiry = el('renewExpiryDate');
    delete expiry.dataset.manual;
    const option = el('renewDocCode').selectedOptions[0];
    state.renewValidity = option ? parseInt(option.dataset.validity, 10) || 0 : 0;
    el('renewSuggestHint').innerHTML = '';
    suggestRenewExpiry();
}

/** Fill the new expiry from the renewal date using this document's validity. */
function suggestRenewExpiry() {
    const renewal = val('renewRenewalDate');
    const expiry = el('renewExpiryDate');
    const months = state.renewValidity;
    if (!renewal || !months) return;
    if (expiry.dataset.manual === '1' && expiry.value) return;

    const guess = addMonths(renewal, months);
    if (!guess) return;
    expiry.dataset.applyingSuggestion = '1';
    expiry.value = guess;
    expiry.dispatchEvent(new Event('input'));
    delete expiry.dataset.applyingSuggestion;
    el('renewSuggestHint').innerHTML = `<i class="fa-solid fa-wand-magic-sparkles"></i> `
        + `Suggested ${months} month${months === 1 ? '' : 's'} from the renewal date — `
        + `change it if the document says otherwise.`;
}

async function saveRenewal() {
    const id = val('renewVehicleId');
    const expiry = val('renewExpiryDate');
    if (!expiry) {
        showAlert('renewAlert', val('renewExpiryDateBs')
            ? 'That Bikram Sambat expiry date could not be read. Use year-month-day, e.g. 2084-04-22.'
            : 'Enter the new expiry date, in either A.D. or B.S.');
        return;
    }
    try {
        const data = await apiPost(`/api/vehicles/${id}/renew/`, {
            code: val('renewDocCode'),
            renewal_date: val('renewRenewalDate'),
            renewal_date_bs: val('renewRenewalDateBs'),
            expiry_date: expiry,
            expiry_date_bs: val('renewExpiryDateBs'),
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
   Changing a tyre

   This records a real-world event, so it lives here rather than in the edit
   form: the old tyre is retired with its removal date and odometer, and the
   new one is fitted in the same position. Same idea as Renew for documents.
   ------------------------------------------------------------ */
function openTyreChangeModal(tyreId) {
    const v = state.detail;
    if (!v) return;
    showAlert('tyreChangeAlert', '');
    setVal('tyreChangeVehicleId', v.id);
    el('tyreChangeVehicleLabel').innerText = v.veh_no;

    const fittable = (v.tyres || []).filter(t => t.status !== 'removed');
    const options = ['<option value="">— nothing coming off (fitting a new tyre) —</option>'];
    fittable.forEach(t => {
        const bits = [t.position || 'no position', t.serial_number || 'no serial'];
        if (t.brand) bits.push(t.brand);
        options.push(`<option value="${t.id}"${String(t.id) === String(tyreId) ? ' selected' : ''}>${esc(bits.join(' · '))}</option>`);
    });
    el('tyreChangeOld').innerHTML = options.join('');

    el('tyreChangeReason').innerHTML = (state.tyreReasons || [])
        .map(r => `<option value="${esc(r.value)}">${esc(r.label)}</option>`).join('');
    el('tyreChangeOutcome').innerHTML = (state.tyreOutcomes || [])
        .map(r => `<option value="${esc(r.value)}">${esc(r.label)}</option>`).join('');

    setVal('tyreChangeDate', todayISO());
    setVal('tyreChangeOdo', v.odometer_km || '');
    setVal('tyreChangeNewSerial', '');
    setVal('tyreChangeNewBrand', '');
    setVal('tyreChangeNewSize', '');
    setVal('tyreChangeNewPrice', '');
    setVal('tyreChangeNewNotes', '');
    setVal('tyreChangeNarration', '');
    setVal('tyreChangeCost', '');
    state.noReplacement = false;
    state.tyreChangeRun = 0;
    el('tyreChangeRunningNote').innerHTML = '';
    applyNoReplacement();
    refreshDatePairs(el('tyreChangeModal'));
    onTyreChangeOldSelect();
    tyreChangeModal.show();
}

function selectedOldTyre() {
    const id = val('tyreChangeOld');
    if (!id || !state.detail) return null;
    return (state.detail.tyres || []).find(t => String(t.id) === id) || null;
}

function onTyreChangeOldSelect() {
    const tyre = selectedOldTyre();
    const info = el('tyreChangeOldInfo');
    if (!tyre) {
        info.innerHTML = 'Nothing is being taken off — the new tyre will be added on its own.';
    } else {
        const parts = [];
        if (tyre.brand || tyre.size) parts.push(esc([tyre.brand, tyre.size].filter(Boolean).join(' ')));
        if (tyre.fitted_date) parts.push(`fitted ${esc(tyre.fitted_date)}`);
        if (tyre.fitted_km !== '' && tyre.fitted_km !== null) parts.push(`at ${esc(tyre.fitted_km)} km`);
        info.innerHTML = parts.length ? parts.join(' · ') : 'No fitting details recorded.';
    }
    updateRunKmHint();
}

function updateRunKmHint() {
    const tyre = selectedOldTyre();
    const hint = el('tyreChangeRunHint');
    const odo = parseInt(val('tyreChangeOdo'), 10);
    if (!tyre || Number.isNaN(odo) || tyre.fitted_km === '' || tyre.fitted_km === null) {
        hint.innerHTML = '';
        return;
    }
    const run = odo - Number(tyre.fitted_km);
    hint.innerHTML = run < 0
        ? `<span class="text-danger">That reading is ${Math.abs(run)} km <strong>below</strong> the fitting reading (${esc(tyre.fitted_km)} km) — check it.</span>`
        : `This tyre will be recorded as having run <strong>${run.toLocaleString()} km</strong>.`;
}

function toggleNoReplacement() {
    state.noReplacement = !state.noReplacement;
    applyNoReplacement();
}

function applyNoReplacement() {
    const off = !!state.noReplacement;
    el('tyreChangeNewBlock').classList.toggle('d-none', off);
    el('tyreChangeNoNew').classList.toggle('d-none', !off);
    el('noReplacementLabel').innerText = off
        ? 'Enter the new tyre instead' : 'No replacement fitted yet';
}

/** ``keepOpen`` records this tyre and immediately resets the form for the next
    one, for the days when several tyres go on at once. Each one still becomes
    its own separate record. */
async function saveTyreChange(keepOpen) {
    const id = val('tyreChangeVehicleId');
    const changedDate = val('tyreChangeDate');
    if (!changedDate) {
        showAlert('tyreChangeAlert', val('tyreChangeDateBs')
            ? 'That Bikram Sambat date could not be read. Use year-month-day, e.g. 2083-04-22.'
            : 'Enter the date the tyre was changed.');
        return;
    }

    const payload = {
        old_tyre_id: val('tyreChangeOld') || null,
        changed_date: changedDate,
        changed_date_bs: val('tyreChangeDateBs'),
        odometer_km: val('tyreChangeOdo'),
        reason: val('tyreChangeReason'),
        outcome: val('tyreChangeOutcome'),
        narration: val('tyreChangeNarration'),
        cost: val('tyreChangeCost'),
    };
    if (!state.noReplacement) {
        payload.new_tyre = {
            serial_number: val('tyreChangeNewSerial'),
            brand: val('tyreChangeNewBrand'),
            size: val('tyreChangeNewSize'),
            price: val('tyreChangeNewPrice'),
            notes: val('tyreChangeNewNotes'),
        };
    }

    const button = el(keepOpen ? 'tyreChangeSaveAnotherBtn' : 'tyreChangeSaveBtn');
    const label = button.innerHTML;
    button.disabled = true;
    button.innerText = 'Saving...';
    try {
        const data = await apiPost(`/api/vehicles/${id}/tyre-change/`, payload);
        state.detail = data.vehicle;
        state.tyreChangeRun = (state.tyreChangeRun || 0) + 1;
        renderVehicleDetail(data.vehicle);     // refresh the details view behind
        await loadVehicles();

        if (keepOpen) {
            const done = state.tyreChangeRun;
            reopenTyreChangeForNext();
            el('tyreChangeRunningNote').innerHTML =
                `<i class="fa-solid fa-check text-success"></i> ${done} `
                + `tyre change${done === 1 ? '' : 's'} recorded in this sitting.`;
            toast('Recorded. Ready for the next tyre.', 'success');
        } else {
            toast('Tyre change recorded.', 'success');
            tyreChangeModal.hide();
        }
    } catch (e) {
        showAlert('tyreChangeAlert', e.message);
    } finally {
        button.disabled = false;
        button.innerHTML = label;
    }
}

/** Reset the change form for the next tyre, keeping date and odometer, since
    tyres changed together share them. */
function reopenTyreChangeForNext() {
    const v = state.detail;
    const keptDate = val('tyreChangeDate');
    const keptOdo = val('tyreChangeOdo');
    const keptNarration = val('tyreChangeNarration');

    const fittable = (v.tyres || []).filter(t => t.status !== 'removed');
    const options = ['<option value="">— nothing coming off (fitting a new tyre) —</option>'];
    fittable.forEach(t => {
        const bits = [t.position || 'no position', t.serial_number || 'no serial'];
        if (t.brand) bits.push(t.brand);
        options.push(`<option value="${t.id}">${esc(bits.join(' · '))}</option>`);
    });
    el('tyreChangeOld').innerHTML = options.join('');

    setVal('tyreChangeNewSerial', '');
    setVal('tyreChangeNewBrand', '');
    setVal('tyreChangeNewSize', '');
    setVal('tyreChangeNewPrice', '');
    setVal('tyreChangeNewNotes', '');
    setVal('tyreChangeCost', '');
    setVal('tyreChangeDate', keptDate);
    setVal('tyreChangeOdo', keptOdo);
    setVal('tyreChangeNarration', keptNarration);
    showAlert('tyreChangeAlert', '');
    refreshDatePairs(el('tyreChangeModal'));
    onTyreChangeOldSelect();
}

function renderTyreChanges(changes) {
    const container = el('viewTyreChanges');
    if (!changes || !changes.length) {
        container.innerHTML = '<p class="text-muted mb-0">No tyre changes recorded yet. '
            + 'Use <i class="fa-solid fa-right-left"></i> Change a Tyre above when one is replaced.</p>';
        return;
    }
    container.innerHTML = `
        <table class="detail-table">
            <thead><tr>
                <th>Date</th><th>Position</th><th>Off</th><th>On</th>
                <th>Ran</th><th>Odometer</th><th>Reason</th><th>Old tyre</th>
                <th>Cost</th><th>Narration</th><th>By</th>
            </tr></thead>
            <tbody>${changes.map(c => `<tr>
                <td class="text-nowrap">${esc(c.changed_date)}${bsLine(c.changed_date_bs)}</td>
                <td>${esc(c.position) || '-'}</td>
                <td class="text-danger">${esc(c.old_label) || '-'}</td>
                <td class="fw-bold" style="color:#0f7b4f;">${esc(c.new_label) || '<span class="text-muted fw-normal">not replaced</span>'}</td>
                <td>${c.run_km !== null && c.run_km !== undefined ? `${c.run_km.toLocaleString()} km` : '-'}</td>
                <td>${c.odometer_km !== '' ? `${esc(c.odometer_km)} km` : '-'}</td>
                <td>${esc(c.reason_display)}</td>
                <td>${esc(c.outcome_display)}</td>
                <td>${c.cost ? 'Rs ' + esc(c.cost) : '-'}</td>
                <td>${esc(c.narration) || '-'}</td>
                <td>${esc(c.recorded_by) || 'system'}</td>
            </tr>`).join('')}</tbody>
        </table>`;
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

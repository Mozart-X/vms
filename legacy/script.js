// --- AUTHENTICATION CHECK ---
if (!sessionStorage.getItem('vms_logged_in')) {
    window.location.href = 'login.html';
}

const currentUser = sessionStorage.getItem('vms_current_user') || 'saroj';

function logoutUser() {
    sessionStorage.removeItem('vms_logged_in');
    sessionStorage.removeItem('vms_current_user');
    window.location.href = 'login.html';
}

// --- CORE APPLICATION ---
let fleetData = JSON.parse(localStorage.getItem('vms_fleet_data')) || [];
let usersData = JSON.parse(localStorage.getItem('vms_users')) || [{ username: 'saroj', password: 'planet' }];
let currentFilterType = 'all';

let formModal;
let viewModal;
let usersModal;
let currentAttachments = []; 

document.addEventListener("DOMContentLoaded", function() {
    formModal = new bootstrap.Modal(document.getElementById('addVehicleModal'));
    viewModal = new bootstrap.Modal(document.getElementById('viewVehicleModal'));
    usersModal = new bootstrap.Modal(document.getElementById('usersModal'));
    
    // Capitalize the first letter for display
    const displayName = currentUser.charAt(0).toUpperCase() + currentUser.slice(1);
    document.getElementById('loggedInUserLabel').innerHTML = `<i class="fa-solid fa-user"></i> ${displayName}`;

    // --- ACCESS CONTROL: Hide "Manage Users" if not saroj ---
    if (currentUser.toLowerCase() !== 'saroj') {
        const manageUsersBtn = document.getElementById('manageUsersNav');
        if (manageUsersBtn) {
            manageUsersBtn.style.display = 'none';
        }
    }

    updateDashboardMetrics();
    applyFilters(); 

    document.getElementById('searchBox').addEventListener('keyup', applyFilters);
    document.getElementById('modalFileInput').addEventListener('change', handleFileUpload);
});

// --- MULTI-USER MANAGEMENT ---
function openUsersModal() {
    // Extra security check just in case
    if (currentUser.toLowerCase() !== 'saroj') {
        alert("Access Denied: Only the admin (saroj) can manage users.");
        return;
    }
    resetUserForm();
    renderUsersTable();
    usersModal.show();
}

function renderUsersTable() {
    const tbody = document.getElementById('usersTableList');
    tbody.innerHTML = '';

    usersData.forEach((u, index) => {
        const isMe = u.username.toLowerCase() === currentUser.toLowerCase();
        
        const tr = document.createElement('tr');
        tr.innerHTML = `
            <td><strong>${u.username}</strong> ${isMe ? '<span class="badge bg-primary ms-1">You</span>' : ''}</td>
            <td>${u.password}</td>
            <td class="text-center">
                <button class="action-btn btn-edit" title="Edit" onclick="editUserAccount(${index})"><i class="fa-solid fa-pen"></i></button>
                <button class="action-btn btn-delete" title="Delete" onclick="deleteUserAccount(${index})" ${isMe ? 'disabled' : ''}><i class="fa-solid fa-trash"></i></button>
            </td>
        `;
        tbody.appendChild(tr);
    });
}

function saveUserAccount(event) {
    event.preventDefault();
    const uName = document.getElementById('accountUsername').value.trim();
    const uPass = document.getElementById('accountPassword').value.trim();
    const editIndex = document.getElementById('editUserIndex').value;

    if (!uName || !uPass) return;

    const exists = usersData.find((u, i) => u.username.toLowerCase() === uName.toLowerCase() && i.toString() !== editIndex);
    if (exists) {
        alert("This username already exists!");
        return;
    }

    if (editIndex !== '') {
        usersData[editIndex] = { username: uName, password: uPass };
        if (usersData[editIndex].username.toLowerCase() === currentUser.toLowerCase()) {
            sessionStorage.setItem('vms_current_user', uName); 
            document.getElementById('loggedInUserLabel').innerHTML = `<i class="fa-solid fa-user"></i> ${uName.charAt(0).toUpperCase() + uName.slice(1)}`;
        }
    } else {
        usersData.push({ username: uName, password: uPass });
    }

    localStorage.setItem('vms_users', JSON.stringify(usersData));
    resetUserForm();
    renderUsersTable();
}

function editUserAccount(index) {
    const u = usersData[index];
    document.getElementById('editUserIndex').value = index;
    document.getElementById('accountUsername').value = u.username;
    document.getElementById('accountPassword').value = u.password;
    
    document.getElementById('userFormTitle').innerText = "Edit User";
    document.getElementById('saveUserBtn').innerText = "Update User";
    document.getElementById('saveUserBtn').className = "btn btn-warning w-100";
    document.getElementById('cancelEditUserBtn').classList.remove('d-none');
}

function deleteUserAccount(index) {
    if (usersData[index].username.toLowerCase() === currentUser.toLowerCase()) {
        alert("You cannot delete your own active account.");
        return;
    }
    if (confirm(`Delete user ${usersData[index].username}?`)) {
        usersData.splice(index, 1);
        localStorage.setItem('vms_users', JSON.stringify(usersData));
        renderUsersTable();
    }
}

function resetUserForm() {
    document.getElementById('userAccountForm').reset();
    document.getElementById('editUserIndex').value = '';
    document.getElementById('userFormTitle').innerText = "Add New User";
    document.getElementById('saveUserBtn').innerText = "Add User";
    document.getElementById('saveUserBtn').className = "btn btn-success w-100";
    document.getElementById('cancelEditUserBtn').classList.add('d-none');
}

// --- IMAGE HANDLING ---
function handleFileUpload(event) {
    const files = event.target.files;
    if (!files || files.length === 0) return;

    if (currentAttachments.length + files.length > 3) {
        alert("You can only attach a maximum of 3 photos per vehicle to save space.");
        document.getElementById('modalFileInput').value = '';
        return;
    }

    for (let file of files) {
        compressImage(file, 800, 0.6, function(base64Img) {
            currentAttachments.push(base64Img);
            renderPreviews();
        });
    }
    
    document.getElementById('modalFileInput').value = ''; 
}

function compressImage(file, maxWidth, quality, callback) {
    const reader = new FileReader();
    reader.onload = function(e) {
        const img = new Image();
        img.onload = function() {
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
            
            callback(canvas.toDataURL('image/jpeg', quality));
        }
        img.src = e.target.result;
    }
    reader.readAsDataURL(file);
}

function renderPreviews() {
    const container = document.getElementById('attachmentPreviews');
    container.innerHTML = '';
    
    currentAttachments.forEach((imgSrc, index) => {
        const div = document.createElement('div');
        div.className = 'preview-img-container';
        div.innerHTML = `
            <img src="${imgSrc}" class="preview-img">
            <button type="button" class="remove-img-btn" onclick="removeAttachment(${index})"><i class="fa-solid fa-times"></i></button>
        `;
        container.appendChild(div);
    });
}

function removeAttachment(index) {
    currentAttachments.splice(index, 1);
    renderPreviews();
}

// --- STANDARD LOGIC ---
function toggleTyres() {
    document.getElementById('tyreSection').classList.toggle('d-none');
}

function extractExpiryAD(doc) {
    if (!doc) return null;
    return typeof doc === 'string' ? doc : doc.expAD; 
}

function parseLocalDate(dateString) {
    if (!dateString) return null;
    const parts = dateString.split('-'); 
    if (parts.length !== 3) return new Date(dateString);
    return new Date(parts[0], parts[1] - 1, parts[2]); 
}

function getVehicleCategory(vehicle) {
    const today = new Date();
    today.setHours(0,0,0,0);
    const next15Days = new Date(today);
    next15Days.setDate(today.getDate() + 15);

    const dates = [
        extractExpiryAD(vehicle.tax), 
        extractExpiryAD(vehicle.insurance), 
        extractExpiryAD(vehicle.permit), 
        extractExpiryAD(vehicle.jach), 
        extractExpiryAD(vehicle.pollution)
    ];
    
    let isExpired = false;
    let isExpiringSoon = false;

    for (let d of dates) {
        const expDate = parseLocalDate(d);
        if (expDate) {
            if (expDate < today) isExpired = true;
            else if (expDate <= next15Days) isExpiringSoon = true;
        }
    }

    if (isExpired) return 'expired';
    if (isExpiringSoon) return 'expiring';
    return 'active';
}

function getStatusHTML(vehicle) {
    const cat = getVehicleCategory(vehicle);
    if (cat === 'expired') return `<span class="badge bg-danger">Expired</span>`;
    if (cat === 'expiring') return `<span class="badge" style="background-color: #d97706;">Expiring Soon</span>`;
    return `<span class="badge bg-success">Active</span>`;
}

function formatTableDoc(doc) {
    let expAD = typeof doc === 'string' ? doc : (doc ? doc.expAD : null);
    if (!expAD) return '<span class="text-muted">-</span>';

    const today = new Date();
    today.setHours(0,0,0,0);
    const next15 = new Date(today);
    next15.setDate(today.getDate() + 15);

    let parsedAD = parseLocalDate(expAD);

    if (parsedAD) {
        if (parsedAD < today) return `<span class="text-danger fw-bold">${expAD} <i class="fa-solid fa-triangle-exclamation"></i></span>`;
        if (parsedAD <= next15) return `<span class="fw-bold" style="color: #d97706;">${expAD} <i class="fa-solid fa-clock"></i></span>`;
    }
    return expAD;
}

function formatViewDoc(doc) {
    if (!doc) return 'No data recorded';
    
    let renStr = 'Not Set';
    let expStr = (typeof doc === 'string') ? doc : (doc.expAD || 'Not Set');
    let expHtml = `<span class="text-primary">${expStr}</span>`;

    if (typeof doc !== 'string' && doc.renAD) renStr = doc.renAD;
    
    if (expStr !== 'Not Set') {
        const today = new Date();
        today.setHours(0,0,0,0);
        const next15 = new Date(today);
        next15.setDate(today.getDate() + 15);
        let parsedAD = parseLocalDate(expStr);
        
        if (parsedAD) {
            if (parsedAD < today) expHtml = `<span class="text-danger fw-bold">${expStr} <i class="fa-solid fa-triangle-exclamation"></i></span>`;
            else if (parsedAD <= next15) expHtml = `<span class="fw-bold" style="color: #d97706;">${expStr} <i class="fa-solid fa-clock"></i></span>`;
        }
    }
    return typeof doc === 'string' ? `<strong>Expiry:</strong> ${expHtml}` : `<strong>Renewal:</strong> ${renStr} <br> <strong>Expiry:</strong> ${expHtml}`;
}

function filterTable(type) {
    currentFilterType = type;
    const label = document.getElementById('currentFilterLabel');
    if (type === 'all') { label.innerHTML = 'Showing: All'; label.className = 'badge bg-secondary ms-2'; }
    else if (type === 'active') { label.innerHTML = 'Showing: Fully Active'; label.className = 'badge bg-success ms-2'; }
    else if (type === 'expiring') { label.innerHTML = 'Showing: Expiring Soon'; label.className = 'badge ms-2'; label.style.backgroundColor = '#d97706'; }
    else if (type === 'expired') { label.innerHTML = 'Showing: Expired'; label.className = 'badge bg-danger ms-2'; }
    applyFilters();
}

function applyFilters() {
    const term = document.getElementById('searchBox').value.toLowerCase();
    const filteredData = fleetData.filter(v => {
        return v.vehNo.toLowerCase().includes(term) && 
               (currentFilterType === 'all' || getVehicleCategory(v) === currentFilterType);
    });
    renderTable(filteredData);
}

function renderTable(dataArray) {
    const tbody = document.getElementById('vehicleTableBody');
    tbody.innerHTML = '';

    if(dataArray.length === 0) {
        tbody.innerHTML = `<tr><td colspan="9" class="text-center text-muted py-4">No vehicles match this view.</td></tr>`;
        return;
    }

    dataArray.forEach(v => {
        const realIdx = fleetData.indexOf(v); 
        const row = document.createElement('tr');
        row.innerHTML = `
            <td><strong>${v.vehNo}</strong></td>
            <td>${v.model || '-'}</td>
            <td>${formatTableDoc(v.tax)}</td>
            <td>${formatTableDoc(v.insurance)}</td>
            <td>${formatTableDoc(v.permit)}</td>
            <td>${formatTableDoc(v.jach)}</td>
            <td>${formatTableDoc(v.pollution)}</td>
            <td>${getStatusHTML(v)}</td>
            <td class="text-center">
                <button class="action-btn btn-view" title="View" onclick="viewVehicle(${realIdx})"><i class="fa-solid fa-eye"></i></button>
                <button class="action-btn btn-edit" title="Edit" onclick="editVehicle(${realIdx})"><i class="fa-solid fa-pen-to-square"></i></button>
                <button class="action-btn btn-delete" title="Delete" onclick="deleteVehicle(${realIdx})"><i class="fa-solid fa-trash"></i></button>
            </td>
        `;
        tbody.appendChild(row);
    });
}

function updateDashboardMetrics() {
    let active = 0, expired = 0, expiring = 0;
    fleetData.forEach(v => {
        const cat = getVehicleCategory(v);
        if (cat === 'expired') expired++;
        else if (cat === 'expiring') expiring++;
        else if (cat === 'active') active++;
    });

    document.getElementById('countTotal').innerText = fleetData.length;
    document.getElementById('countActive').innerText = active;
    document.getElementById('countExpiring').innerText = expiring;
    document.getElementById('countExpired').innerText = expired;
}

function openAddModal() {
    document.getElementById('vehicleForm').reset();
    document.getElementById('editVehicleId').value = ''; 
    document.getElementById('modalTitle').innerHTML = '<i class="fa-solid fa-truck"></i> Register New Vehicle';
    document.getElementById('tyreSection').classList.add('d-none');
    currentAttachments = [];
    renderPreviews();
    formModal.show();
}

function saveVehicle() {
    const vehNo = document.getElementById('modalVehNo').value.trim();
    if (!vehNo) { alert("Vehicle Number is required!"); return; }

    const editIndex = document.getElementById('editVehicleId').value;
    const buildDoc = (prefix) => ({
        renAD: document.getElementById(prefix + 'RenAD').value,
        expAD: document.getElementById(prefix + 'ExpAD').value
    });

    const vehicleObj = {
        vehNo: vehNo.toUpperCase(),
        model: document.getElementById('modalModel').value,
        chassis: document.getElementById('modalChassis').value,
        engine: document.getElementById('modalEngine').value,
        tyre: document.getElementById('modalTyre').value,
        tax: buildDoc('tax'),
        insurance: buildDoc('ins'),
        permit: buildDoc('permit'),
        jach: buildDoc('jach'),
        pollution: buildDoc('poll'),
        attachments: currentAttachments 
    };

    if (editIndex === '') {
        if(fleetData.find(v => v.vehNo === vehicleObj.vehNo)) { alert("This Vehicle Number already exists!"); return; }
        fleetData.push(vehicleObj);
    } else {
        fleetData[editIndex] = vehicleObj;
    }

    try {
        localStorage.setItem('vms_fleet_data', JSON.stringify(fleetData));
    } catch(e) {
        alert("Browser Storage is Full! Please delete some vehicles or large attachments.");
        return;
    }
    
    updateDashboardMetrics();
    applyFilters(); 
    formModal.hide();
}

function editVehicle(index) {
    const v = fleetData[index];
    document.getElementById('editVehicleId').value = index;
    document.getElementById('modalTitle').innerHTML = '<i class="fa-solid fa-pen-to-square"></i> Edit Vehicle';
    
    document.getElementById('modalVehNo').value = v.vehNo;
    document.getElementById('modalModel').value = v.model;
    document.getElementById('modalChassis').value = v.chassis;
    document.getElementById('modalEngine').value = v.engine;
    
    if(v.tyre) {
        document.getElementById('modalTyre').value = v.tyre;
        document.getElementById('tyreSection').classList.remove('d-none');
    } else {
        document.getElementById('modalTyre').value = '';
        document.getElementById('tyreSection').classList.add('d-none');
    }
    
    const fillDoc = (doc, prefix) => {
        if(!doc || typeof doc === 'string') {
            document.getElementById(prefix + 'RenAD').value = '';
            document.getElementById(prefix + 'ExpAD').value = (typeof doc === 'string') ? doc : '';
        } else {
            document.getElementById(prefix + 'RenAD').value = doc.renAD || '';
            document.getElementById(prefix + 'ExpAD').value = doc.expAD || '';
        }
    };

    fillDoc(v.tax, 'tax');
    fillDoc(v.insurance, 'ins');
    fillDoc(v.permit, 'permit');
    fillDoc(v.jach, 'jach');
    fillDoc(v.pollution, 'poll');

    currentAttachments = v.attachments ? [...v.attachments] : [];
    renderPreviews();
    formModal.show();
}

function viewVehicle(index) {
    const v = fleetData[index];
    document.getElementById('viewVehNo').innerText = v.vehNo;
    document.getElementById('viewModel').innerText = v.model || 'N/A';
    document.getElementById('viewChassis').innerText = v.chassis || 'N/A';
    document.getElementById('viewEngine').innerText = v.engine || 'N/A';
    
    const viewTyreEl = document.getElementById('viewTyre');
    if (v.tyre && v.tyre.trim() !== '') {
        viewTyreEl.innerText = v.tyre;
        viewTyreEl.className = "";
    } else {
        viewTyreEl.innerText = "N/A";
        viewTyreEl.className = "text-muted";
    }
    
    document.getElementById('viewTax').innerHTML = formatViewDoc(v.tax);
    document.getElementById('viewInsurance').innerHTML = formatViewDoc(v.insurance);
    document.getElementById('viewPermit').innerHTML = formatViewDoc(v.permit);
    document.getElementById('viewJach').innerHTML = formatViewDoc(v.jach);
    document.getElementById('viewPollution').innerHTML = formatViewDoc(v.pollution);

    const gallery = document.getElementById('viewGallery');
    gallery.innerHTML = '';
    if (v.attachments && v.attachments.length > 0) {
        v.attachments.forEach(imgSrc => {
            const img = document.createElement('img');
            img.src = imgSrc;
            img.className = 'view-img';
            img.onclick = () => {
                const newTab = window.open();
                newTab.document.write(`<img src="${imgSrc}" style="max-width:100%;">`);
            };
            gallery.appendChild(img);
        });
    } else {
        gallery.innerHTML = '<p class="text-muted mb-0">No photos attached.</p>';
    }

    viewModal.show();
}

function deleteVehicle(index) {
    if(confirm(`Are you sure you want to delete ${fleetData[index].vehNo}? This cannot be undone.`)) {
        fleetData.splice(index, 1);
        localStorage.setItem('vms_fleet_data', JSON.stringify(fleetData));
        updateDashboardMetrics();
        applyFilters();
    }
}
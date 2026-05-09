// ═══════════════════════════════════════════════════════
// VotaIgreja v2 — Main JS
// ═══════════════════════════════════════════════════════

// ── THEME ──────────────────────────────────────────────
function initTheme() {
  const saved = localStorage.getItem('vi_theme') || 'light';
  document.documentElement.setAttribute('data-theme', saved);
  const btn = document.getElementById('themeBtn');
  if (btn) btn.textContent = saved === 'dark' ? '☀️' : '🌙';
}
function toggleTheme() {
  const cur  = document.documentElement.getAttribute('data-theme') || 'light';
  const next = cur === 'dark' ? 'light' : 'dark';
  document.documentElement.setAttribute('data-theme', next);
  localStorage.setItem('vi_theme', next);
  const btn = document.getElementById('themeBtn');
  if (btn) btn.textContent = next === 'dark' ? '☀️' : '🌙';
}
initTheme();

// ── SIDEBAR ────────────────────────────────────────────
function toggleSidebar() {
  const sb  = document.getElementById('sidebar');
  const ov  = document.getElementById('sidebarOverlay');
  if (sb) { sb.classList.toggle('open'); ov && ov.classList.toggle('open'); }
}

// ── PHOTO UPLOAD PREVIEW ────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('.photo-upload').forEach(zone => {
    const input   = zone.querySelector('input[type="file"]');
    const preview = zone.querySelector('.photo-preview');
    const icon    = zone.querySelector('.photo-upload-icon');
    const hint    = zone.querySelector('p');
    if (!input) return;
    zone.addEventListener('click', () => input.click());
    input.addEventListener('change', () => {
      const file = input.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = e => {
        if (preview) {
          let img = preview.querySelector('img') || document.createElement('img');
          img.src = e.target.result;
          preview.appendChild(img);
          preview.style.display = 'block';
        }
        if (icon) icon.style.display = 'none';
        if (hint) hint.textContent = file.name;
      };
      reader.readAsDataURL(file);
    });
    zone.addEventListener('dragover', e => { e.preventDefault(); zone.style.borderColor = 'var(--gold)'; });
    zone.addEventListener('dragleave', () => zone.style.borderColor = '');
    zone.addEventListener('drop', e => {
      e.preventDefault(); zone.style.borderColor = '';
      if (e.dataTransfer.files[0]) {
        const dt = new DataTransfer();
        dt.items.add(e.dataTransfer.files[0]);
        input.files = dt.files;
        input.dispatchEvent(new Event('change'));
      }
    });
  });
});

// ── CANDIDATE SELECTION (single) ────────────────────────
document.querySelectorAll('.candidate-card[data-mode="single"]').forEach(card => {
  card.addEventListener('click', () => {
    document.querySelectorAll('.candidate-card[data-mode="single"]').forEach(c => c.classList.remove('selected'));
    card.classList.add('selected');
    const radio = card.querySelector('input[type="radio"]');
    if (radio) radio.checked = true;
    const btn = document.getElementById('vote-submit-btn');
    if (btn) { btn.disabled = false; btn.classList.remove('btn-outline'); btn.classList.add('btn-gold'); }
    saveDraft();
  });
});

// ── CANDIDATE SELECTION (multiple) ──────────────────────
document.querySelectorAll('.candidate-card[data-mode="multiple"]').forEach(card => {
  card.addEventListener('click', () => {
    const cb  = card.querySelector('input[type="checkbox"]');
    if (!cb) return;
    cb.checked = !cb.checked;
    card.classList.toggle('selected', cb.checked);
    updateMultipleSubmit();
    saveDraft();
  });
});
function updateMultipleSubmit() {
  const maxChoices = parseInt(document.getElementById('max-choices')?.value || '99');
  const selected   = document.querySelectorAll('.candidate-card[data-mode="multiple"].selected').length;
  const btn        = document.getElementById('vote-submit-btn');
  const counter    = document.getElementById('selection-counter');
  if (counter) counter.textContent = `${selected} selecionado(s)`;
  if (btn) { btn.disabled = selected === 0; btn.classList.toggle('btn-gold', selected > 0); btn.classList.toggle('btn-outline', selected === 0); }
  // Bloquear seleção além do limite
  if (selected >= maxChoices) {
    document.querySelectorAll('.candidate-card[data-mode="multiple"]:not(.selected)').forEach(c => c.style.opacity = '.4');
  } else {
    document.querySelectorAll('.candidate-card[data-mode="multiple"]').forEach(c => c.style.opacity = '');
  }
}

// ── VOTE CONFIRM MODAL ──────────────────────────────────
const voteForm    = document.getElementById('vote-form');
const confirmModal= document.getElementById('vote-confirm-modal');
const confirmName = document.getElementById('confirm-candidate-name');
if (voteForm && confirmModal) {
  voteForm.addEventListener('submit', e => {
    e.preventDefault();
    const sel = document.querySelector('.candidate-card[data-mode="single"].selected');
    if (sel && confirmName) confirmName.textContent = sel.querySelector('.candidate-name')?.textContent || '';
    confirmModal.classList.add('active');
  });
}
function confirmVote() { if (voteForm) voteForm.submit(); }
function cancelVote()  { confirmModal && confirmModal.classList.remove('active'); }

// ── SESSION DRAFT (recuperação de sessão) ───────────────
let draftSaveTimer;
function saveDraft() {
  clearTimeout(draftSaveTimer);
  draftSaveTimer = setTimeout(() => {
    const eid = document.getElementById('election-id')?.value;
    if (!eid) return;
    const sel = [...document.querySelectorAll('.candidate-card.selected')].map(c => c.dataset.candidateId);
    // Salvar no localStorage
    localStorage.setItem(`vi_draft_${eid}`, JSON.stringify(sel));
    // Salvar na sessão Flask
    fetch(`/votar/eleicao/${eid}/draft`, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({selection: sel})
    }).catch(() => {});
  }, 500);
}

function restoreDraft() {
  const eid = document.getElementById('election-id')?.value;
  if (!eid) return;
  const raw = localStorage.getItem(`vi_draft_${eid}`);
  if (!raw) return;
  try {
    const ids = JSON.parse(raw);
    ids.forEach(id => {
      const card = document.querySelector(`.candidate-card[data-candidate-id="${id}"]`);
      if (card) { card.click(); }
    });
    if (ids.length > 0) showToast('Seleção anterior restaurada.', 'info');
  } catch(e) {}
}
document.addEventListener('DOMContentLoaded', restoreDraft);

// ── CANDIDATE BUILDER ───────────────────────────────────
let candidateCount = 0;
function addCandidateRow() {
  candidateCount++;
  const container = document.getElementById('candidates-container');
  if (!container) return;
  const row = document.createElement('div');
  row.className = 'candidate-row';
  row.id = `cr-${candidateCount}`;
  row.innerHTML = `
    <div class="candidate-row-header">
      <span class="candidate-row-num">Candidato #${candidateCount}</span>
      <button type="button" class="btn btn-sm btn-outline" onclick="document.getElementById('cr-${candidateCount}').remove()">
        <i class="bi bi-trash"></i>
      </button>
    </div>
    <div class="form-row">
      <div class="form-group">
        <label class="form-label">Nome <span class="required">*</span></label>
        <input type="text" name="candidate_name[]" class="form-control" placeholder="Nome completo" required>
      </div>
      <div class="form-group">
        <label class="form-label">Foto</label>
        <input type="file" name="candidate_photo[]" class="form-control" accept="image/*">
      </div>
    </div>
    <div class="form-row-3">
      <div class="form-group">
        <label class="form-label">Igreja</label>
        <input type="text" name="candidate_church[]" class="form-control" placeholder="Igreja ou ministério">
      </div>
      <div class="form-group">
        <label class="form-label">Distrito</label>
        <input type="text" name="candidate_district[]" class="form-control" placeholder="Distrito">
      </div>
      <div class="form-group">
        <label class="form-label">Idade</label>
        <input type="number" name="candidate_age[]" class="form-control" placeholder="Idade" min="1" max="120">
      </div>
    </div>
    <div class="form-group">
      <label class="form-label">Descrição (opcional)</label>
      <textarea name="candidate_desc[]" class="form-control" rows="2" placeholder="Bio ou apresentação..."></textarea>
    </div>`;
  container.appendChild(row);
}

// ── VOTE TYPE TOGGLE ────────────────────────────────────
function onVoteTypeChange(val) {
  const maxDiv     = document.getElementById('max-choices-group');
  const winnersDiv = document.getElementById('num-winners-group');
  if (maxDiv) maxDiv.style.display = val === 'single' ? 'none' : 'block';
  if (winnersDiv) winnersDiv.style.display = val === 'ranking' ? 'block' : 'none';
  // Para ranking: sincroniza num_winners com max_choices por padrão
  if (val === 'ranking') {
    const maxInput     = document.getElementById('max-choices-input');
    const winnersInput = document.getElementById('num-winners-input');
    if (maxInput && winnersInput) {
      winnersInput.value = maxInput.value || 1;
    }
  }
}

function onMaxChoicesChange(val) {
  // Se tipo for ranking, mantém num_winners sincronizado com max_choices
  const voteTypeEl = document.querySelector('select[name="vote_type"]');
  if (voteTypeEl && voteTypeEl.value === 'ranking') {
    const winnersInput = document.getElementById('num-winners-input');
    if (winnersInput) winnersInput.value = val;
  }
}

// ── DB TYPE TABS ────────────────────────────────────────
function selectDbType(type) {
  document.querySelectorAll('.db-type-tab').forEach(t => t.classList.remove('active'));
  document.querySelectorAll('.db-fields').forEach(f => f.style.display = 'none');
  document.getElementById(`db-${type}`)?.classList.add('active');
  document.getElementById(`fields-${type}`)?.style.setProperty('display', 'block');
  document.getElementById('db-type-value').value = type;
}

// ── LIVE RESULTS REFRESH ────────────────────────────────
function refreshResults(electionId, endpoint) {
  fetch(endpoint || `/votar/eleicao/${electionId}/resultados-json`)
    .then(r => r.json())
    .then(data => {
      if (data.is_paused) {
        document.getElementById('paused-indicator')?.style.setProperty('display', 'flex');
      }
      const total = data.total || 0;
      document.querySelectorAll('[data-rank-index]').forEach(el => {
        const i    = parseInt(el.dataset.rankIndex);
        const item = data.ranking[i];
        if (!item) return;
        const bar   = el.querySelector('.rank-bar-fill, .telao-bar-fill');
        const pct   = el.querySelector('.rank-pct, .telao-pct');
        const votes = el.querySelector('.rank-votes, .telao-votes');
        if (bar)   bar.style.width   = item.pct + '%';
        if (pct)   pct.textContent   = item.pct + '%';
        if (votes) votes.textContent = item.votes + (item.votes === 1 ? ' voto' : ' votos');
      });
      const totalEl = document.getElementById('total-votes-count');
      if (totalEl) totalEl.textContent = total;
    }).catch(() => {});
}

// ── CONFIRM DELETE ──────────────────────────────────────
function confirmDelete(msg, formId) {
  if (confirm(msg || 'Confirmar exclusão?')) document.getElementById(formId)?.submit();
}

// ── COPY LINK ───────────────────────────────────────────
function copyLink(text) {
  navigator.clipboard?.writeText(text).then(() => showToast('Link copiado!', 'success'))
    .catch(() => {
      const el = document.createElement('textarea');
      el.value = text; document.body.appendChild(el);
      el.select(); document.execCommand('copy');
      document.body.removeChild(el);
      showToast('Link copiado!', 'success');
    });
}

// ── TOAST ───────────────────────────────────────────────
function showToast(msg, type = 'info') {
  const toast = document.createElement('div');
  toast.className = `alert alert-${type}`;
  toast.style.cssText = 'position:fixed;bottom:24px;right:24px;z-index:9999;min-width:240px;animation:slideIn .3s ease';
  const icons = {success:'check-circle-fill', danger:'exclamation-triangle-fill', info:'info-circle-fill', warning:'exclamation-circle-fill'};
  toast.innerHTML = `<i class="bi bi-${icons[type]||'info-circle-fill'}"></i><span>${msg}</span>`;
  document.body.appendChild(toast);
  setTimeout(() => toast.remove(), 3500);
}

// ── AUTO-DISMISS AUTH ALERTS ────────────────────────────
setTimeout(() => document.querySelectorAll('.auth-alerts .alert').forEach(a => a.remove()), 5000);

// ── IMPORT TYPE TOGGLE ──────────────────────────────────
function toggleImportFields() {
  const t = document.getElementById('import-type-select')?.value;
  document.getElementById('election-field')?.style.setProperty('display', t === 'candidates' ? 'block' : 'none');
}

/**
 * Pandas MCP Web Service - Chat-first UI
 */

const API_BASE = '/api';

let currentFileId = null;
let uploadedFiles = [];

// message_id -> chart_suggestion
const chatSuggestions = new Map();

const elements = {};

document.addEventListener('DOMContentLoaded', () => {
  initializeElements();
  initializeEventListeners();
  checkServerHealth();
  loadUploadedFiles();
});

function initializeElements() {
  elements.navBtns = document.querySelectorAll('.nav-btn');

  elements.views = {
    upload: document.getElementById('uploadView'),
    files: document.getElementById('filesView'),
    chat: document.getElementById('chatView'),
  };

  // Upload
  elements.uploadZone = document.getElementById('uploadZone');
  elements.fileInput = document.getElementById('fileInput');
  elements.uploadProgress = document.getElementById('uploadProgress');
  elements.progressFill = document.getElementById('progressFill');
  elements.progressText = document.getElementById('progressText');
  elements.uploadResult = document.getElementById('uploadResult');
  elements.uploadFileName = document.getElementById('uploadFileName');
  elements.analyzeBtn = document.getElementById('analyzeBtn');

  // Files
  elements.fileGrid = document.getElementById('fileGrid');
  elements.filesEmpty = document.getElementById('filesEmpty');

  // Chat
  elements.chatFileSelect = document.getElementById('chatFileSelect');
  elements.chatMessages = document.getElementById('chatMessages');
  elements.chatInput = document.getElementById('chatInput');
  elements.sendChatBtn = document.getElementById('sendChatBtn');
  elements.chatNavBtn = document.getElementById('chatNavBtn');
  elements.summaryReportBtn = document.getElementById('summaryReportBtn');

  // Status
  elements.connectionStatus = document.getElementById('connectionStatus');
  elements.statusText = document.getElementById('statusText');

  // Toast
  elements.toastContainer = document.getElementById('toastContainer');
}

function initializeEventListeners() {
  // Navigation (only buttons with data-view)
  elements.navBtns.forEach(btn => {
    btn.addEventListener('click', () => {
      const view = btn.dataset.view;
      if (view && !btn.disabled) {
        switchView(view);
      }
    });
  });

  // Upload
  elements.uploadZone.addEventListener('click', () => elements.fileInput.click());
  elements.fileInput.addEventListener('change', handleFileSelect);
  elements.uploadZone.addEventListener('dragover', handleDragOver);
  elements.uploadZone.addEventListener('dragleave', handleDragLeave);
  elements.uploadZone.addEventListener('drop', handleDrop);
  elements.analyzeBtn.addEventListener('click', () => switchView('chat'));

  // Chat
  elements.chatFileSelect.addEventListener('change', () => {
    const fileId = elements.chatFileSelect.value;
    if (fileId) setCurrentFile(fileId);
  });

  elements.sendChatBtn.addEventListener('click', sendChatMessage);
  elements.chatInput.addEventListener('keypress', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendChatMessage();
    }
  });

  elements.summaryReportBtn.addEventListener('click', generateChatReport);
}

function switchView(viewName) {
  elements.navBtns.forEach(btn => {
    if (!btn.dataset.view) return;
    btn.classList.toggle('active', btn.dataset.view === viewName);
  });

  Object.values(elements.views).forEach(view => view.classList.remove('active'));
  elements.views[viewName].classList.add('active');

  if (viewName === 'files') {
    loadUploadedFiles();
  }
}

async function checkServerHealth() {
  try {
    const response = await fetch('/health');
    if (!response.ok) throw new Error('Server unhealthy');
    elements.connectionStatus.classList.add('connected');
    elements.connectionStatus.classList.remove('error');
    elements.statusText.textContent = 'Connected';
  } catch {
    elements.connectionStatus.classList.add('error');
    elements.connectionStatus.classList.remove('connected');
    elements.statusText.textContent = 'Disconnected';
  }
}

function handleFileSelect(event) {
  const file = event.target.files[0];
  if (file) uploadFile(file);
}

function handleDragOver(event) {
  event.preventDefault();
  elements.uploadZone.classList.add('drag-over');
}

function handleDragLeave() {
  elements.uploadZone.classList.remove('drag-over');
}

function handleDrop(event) {
  event.preventDefault();
  elements.uploadZone.classList.remove('drag-over');
  const file = event.dataTransfer.files[0];
  if (file) uploadFile(file);
}

async function uploadFile(file) {
  const formData = new FormData();
  formData.append('file', file);

  elements.uploadZone.style.display = 'none';
  elements.uploadProgress.style.display = 'block';
  elements.progressFill.style.width = '0%';

  try {
    const response = await fetch(`${API_BASE}/upload`, {
      method: 'POST',
      body: formData,
    });

    if (!response.ok) {
      const error = await response.json();
      throw new Error(error.detail || 'Upload failed');
    }

    const result = await response.json();

    elements.progressFill.style.width = '100%';
    elements.progressText.textContent = 'Upload complete!';

    setTimeout(() => {
      elements.uploadProgress.style.display = 'none';
      elements.uploadResult.style.display = 'block';
      elements.uploadFileName.textContent = `${result.filename} (${formatFileSize(result.size)})`;
      setCurrentFile(result.file_id);
      loadUploadedFiles();
    }, 250);

  } catch (e) {
    elements.uploadProgress.style.display = 'none';
    elements.uploadZone.style.display = 'block';
    showToast(`Upload failed: ${e.message}`, 'error');
  }
}

async function loadUploadedFiles() {
  try {
    const response = await fetch(`${API_BASE}/files`);
    const data = await response.json();
    uploadedFiles = data.files || [];
    renderFiles();
    updateChatFileSelector();
  } catch (e) {
    showToast(`Failed to load files: ${e.message}`, 'error');
  }
}

function renderFiles() {
  if (!elements.fileGrid) return;
  elements.fileGrid.innerHTML = '';

  if (!uploadedFiles.length) {
    if (elements.filesEmpty) elements.filesEmpty.style.display = 'block';
    return;
  }

  if (elements.filesEmpty) elements.filesEmpty.style.display = 'none';

  uploadedFiles.forEach(f => {
    const card = document.createElement('div');
    card.className = 'file-card';
    card.innerHTML = `
      <div class="file-card-header">
        <h3>${escapeHtml(f.filename || f.file_id)}</h3>
        <span class="file-type">${escapeHtml(f.extension || '')}</span>
      </div>
      <div class="file-card-body">
        <p><strong>Size:</strong> ${formatFileSize(f.size || 0)}</p>
      </div>
      <div class="file-card-actions">
        <button class="btn btn-primary">Use In Chat</button>
      </div>
    `;

    card.querySelector('button').addEventListener('click', () => {
      setCurrentFile(f.file_id);
      switchView('chat');
    });

    elements.fileGrid.appendChild(card);
  });
}

function updateChatFileSelector() {
  const sel = elements.chatFileSelect;
  if (!sel) return;

  sel.innerHTML = '<option value="">-- Select a file --</option>';
  uploadedFiles.forEach(f => {
    const opt = document.createElement('option');
    opt.value = f.file_id;
    opt.textContent = f.filename || f.file_id;
    sel.appendChild(opt);
  });

  if (currentFileId && uploadedFiles.some(f => f.file_id === currentFileId)) {
    sel.value = currentFileId;
  }
}

function setCurrentFile(fileId) {
  currentFileId = fileId;
  if (elements.chatNavBtn) elements.chatNavBtn.disabled = !currentFileId;
  if (elements.summaryReportBtn) elements.summaryReportBtn.disabled = !currentFileId;
  if (elements.chatFileSelect) elements.chatFileSelect.value = currentFileId;
  showToast('File selected', 'success');
}

async function sendChatMessage() {
  const text = (elements.chatInput.value || '').trim();
  if (!currentFileId) {
    showToast('Select a file first', 'error');
    return;
  }
  if (!text) return;

  appendChatBubble({ role: 'user', text });
  elements.chatInput.value = '';

  try {
    const response = await fetch(`${API_BASE}/chat/${currentFileId}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text }),
    });

    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Chat failed');
    }

    const data = await response.json();
    const messageId = data.message_id;

    if (data.chart_suggestion) {
      chatSuggestions.set(messageId, data.chart_suggestion);
    }

    appendChatBubble({
      role: 'assistant',
      text: data.answer,
      messageId,
      // Show the manual "可视化" button only when no auto-chart was generated
      canVisualize: !!data.can_visualize && !data.chart,
      // Inline auto-generated chart (may be null)
      chart: data.chart || null,
    });
  } catch (e) {
    appendChatBubble({ role: 'assistant', text: `Error: ${e.message}` });
  }
}

function appendChatBubble({ role, text, messageId = null, canVisualize = false, chart = null }) {
  if (!elements.chatMessages) return;

  // Clear placeholder
  if (elements.chatMessages.children.length === 1 && elements.chatMessages.children[0].textContent.includes('Start by asking')) {
    elements.chatMessages.innerHTML = '';
  }

  const bubble = document.createElement('div');
  bubble.style.border = '1px solid #e5e5e5';
  bubble.style.borderRadius = '10px';
  bubble.style.padding = '12px';
  bubble.style.background = role === 'user' ? '#f8f9fa' : '#ffffff';

  const header = document.createElement('div');
  header.style.fontWeight = '600';
  header.style.marginBottom = '8px';
  header.textContent = role === 'user' ? 'You' : 'Assistant';
  bubble.appendChild(header);

  const body = document.createElement('pre');
  body.style.whiteSpace = 'pre-wrap';
  body.style.margin = '0';
  body.textContent = text;
  bubble.appendChild(body);

  // Render auto-generated chart immediately when provided by the orchestrator
  if (chart && chart.png_base64) {
    const img = document.createElement('img');
    img.style.display = 'block';
    img.style.marginTop = '12px';
    img.style.maxWidth = '100%';
    img.style.borderRadius = '8px';
    img.style.border = '1px solid #e5e5e5';
    img.src = `data:image/png;base64,${chart.png_base64}`;
    bubble.appendChild(img);
  }

  // Show manual "可视化" button only when no auto-chart was already generated
  if (role === 'assistant' && messageId && canVisualize) {
    const btn = document.createElement('button');
    btn.className = 'btn btn-primary';
    btn.style.marginTop = '10px';
    btn.textContent = '可视化';
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      await visualizeMessage(messageId, bubble);
    });
    bubble.appendChild(btn);
  }

  elements.chatMessages.appendChild(bubble);
  elements.chatMessages.scrollTop = elements.chatMessages.scrollHeight;
}

async function visualizeMessage(messageId, containerEl) {
  if (!currentFileId) return;

  const suggestion = chatSuggestions.get(messageId) || { chart_types: ['bar'] };

  try {
    const response = await fetch(`${API_BASE}/chat-chart/${currentFileId}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        message_id: messageId,
        chart_types: suggestion.chart_types || ['bar'],
        title: 'Visualization',
        request_params: suggestion.request_params || null,
      }),
    });

    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Chart failed');
    }

    const data = await response.json();
    const chart = data.chart;

    const img = document.createElement('img');
    img.style.display = 'block';
    img.style.marginTop = '12px';
    img.style.maxWidth = '100%';
    img.style.borderRadius = '8px';
    img.style.border = '1px solid #e5e5e5';
    img.src = `data:image/png;base64,${chart.png_base64}`;
    containerEl.appendChild(img);

  } catch (e) {
    showToast(`Visualization failed: ${e.message}`, 'error');
  }
}

async function generateChatReport() {
  if (!currentFileId) {
    showToast('Select a file first', 'error');
    return;
  }

  try {
    const response = await fetch(`${API_BASE}/report-from-chat/${currentFileId}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title: 'Data Analysis Report' }),
    });

    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Report failed');
    }

    const data = await response.json();
    if (data.report_url) {
      window.open(data.report_url, '_blank');
    }

  } catch (e) {
    showToast(`Report failed: ${e.message}`, 'error');
  }
}

function showToast(message, type = 'info') {
  if (!elements.toastContainer) return;
  const toast = document.createElement('div');
  toast.className = `toast ${type}`;
  toast.textContent = message;
  elements.toastContainer.appendChild(toast);
  setTimeout(() => toast.remove(), 2500);
}

function formatFileSize(bytes) {
  if (!bytes) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  let size = bytes;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  return `${size.toFixed(1)} ${units[unit]}`;
}

function escapeHtml(str) {
  return String(str)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#039;');
}

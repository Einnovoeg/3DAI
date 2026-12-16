import { ModelViewer } from './viewer.js';
import { VRButton } from 'three/addons/webxr/VRButton.js';

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

const FALLBACK_FORMATS = [
  { id: 'stl', label: 'STL · slicer', extension: '.stl', note: 'Universal triangle mesh for slicers.', available: true },
  { id: 'stl_ascii', label: 'STL (ASCII)', extension: '.stl', note: 'Readable STL, larger than binary.', available: true },
  { id: 'obj', label: 'OBJ · DCC', extension: '.obj', note: 'Widely supported DCC interchange.', available: true },
  { id: 'ply', label: 'PLY · mesh', extension: '.ply', note: 'Mesh/point-cloud interchange.', available: true },
  { id: 'glb', label: 'GLB · web / AR / VR', extension: '.glb', note: 'Best preview, WebXR and AR format.', available: true },
  { id: 'gltf', label: 'glTF · web', extension: '.gltf', note: 'JSON glTF with embedded buffer.', available: true },
  { id: '3mf', label: '3MF · modern slicer', extension: '.3mf', note: 'Keeps units; modern slicers.', available: true },
  { id: 'amf', label: 'AMF · print exchange', extension: '.amf', note: 'Additive manufacturing XML in millimetres.', available: true },
  { id: 'off', label: 'OFF · mesh exchange', extension: '.off', note: 'Readable polygon mesh for DCC and CAD tools.', available: true },
  { id: 'x3d', label: 'X3D · Web3D', extension: '.x3d', note: 'Web3D scene in metres, Y-up.', available: true },
  { id: 'usdz', label: 'USDZ · Apple AR', extension: '.usdz', note: 'Apple AR Quick Look.', available: true },
  { id: 'usda', label: 'USDA · USD text', extension: '.usda', note: 'Editable USD text.', available: true },
  { id: 'usdc', label: 'USDC · binary USD', extension: '.usdc', note: 'Requires Blender.', available: false },
  { id: 'dae', label: 'DAE · Collada', extension: '.dae', note: 'Requires Blender.', available: false },
  { id: 'fbx', label: 'FBX · game / DCC', extension: '.fbx', note: 'Requires Blender.', available: false },
  { id: 'blend', label: 'Blender project', extension: '.blend', note: 'Requires Blender.', available: false },
];

const MESH_TYPES = new Set(['stl', 'stl_ascii', 'obj', 'ply', 'glb', 'gltf', '3mf', 'amf', 'off', 'x3d', 'usdz', 'usda', 'usdc', 'dae', 'fbx', 'blend']);
const IMAGE_TYPES = new Set(['png', 'jpg', 'jpeg', 'webp', 'gif']);
const ENGINE_LABELS = {
  auto: 'Auto route',
  ai3d: 'AI image → 3D',
  relief: 'Photo relief',
  lithophane: 'Lithophane',
  procedural: 'Procedural sculptor',
  designer: 'AI designer',
  cloud: 'Cloud image → 3D',
  import: 'Mesh import',
  convert: 'Mesh import',
  command: 'Custom engine',
  voice: 'Voice prompt',
};

const TAB_META = {
  studio: {
    kicker: 'Studio',
    title: 'Any input. One printable object.',
    subtitle: 'Type, speak, drop a photo, a video or an STL. 3DAI turns it into a mesh you can print, edit, view in VR and export anywhere.',
  },
  library: {
    kicker: 'Archive',
    title: 'Everything you have forged.',
    subtitle: 'Your objects and their files live on this machine. Reopen any finished model for a fresh export or a VR session.',
  },
  convert: {
    kicker: 'Interchange',
    title: 'Any 3D file. Any other format.',
    subtitle: 'Repair, rescale and convert STL, OBJ, PLY, GLB, glTF, 3MF, USD, DAE, FBX or Blender files without leaving your computer.',
  },
  vr: {
    kicker: 'WebXR Studio',
    title: 'Inspect your object with a fit-to-view camera.',
    subtitle: 'Step into a WebXR scene, orbit on desktop, and grab the model with controllers. No headset required to preview.',
  },
  settings: {
    kicker: 'Settings',
    title: 'Tune the forge.',
    subtitle: 'Local engines work out of the box. Add optional cloud keys for image-to-3D, AI shape design and voice transcription.',
  },
};

const state = {
  meta: null,
  formats: FALLBACK_FORMATS,
  jobs: [],
  defaults: {},
  config: {},
  models: null,
  modelTimer: null,
  activeJob: null,
  convertFile: null,
  selectedFiles: [],
  thumbUrls: [],
  convertThumbUrl: null,
  submitting: false,
  pollToken: null,
  pollTimer: null,
  pollFailures: 0,
  spatialToken: null,
  spatialTimer: null,
  viewer: null,
  viewerJobId: null,
  loadToken: null,
  vrViewer: null,
  vrJobId: null,
  vrJob: null,
  headset: null,
  activeTab: 'studio',
  voice: null,
  listening: false,
};

// ---------------------------------------------------------------------------
// Small helpers

function icon(name, className = 'icon') {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', className);
  const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  use.setAttribute('href', `#i-${name}`);
  svg.append(use);
  return svg;
}

function textNode(text) {
  return document.createTextNode(text ?? '');
}

function formatBytes(bytes) {
  const value = Number(bytes) || 0;
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  if (value < 1024 * 1024 * 1024) return `${(value / (1024 * 1024)).toFixed(1)} MB`;
  return `${(value / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function compactNumber(value) {
  const number = Number(value) || 0;
  if (number >= 1_000_000) return `${(number / 1_000_000).toFixed(2)}M`;
  if (number >= 1000) return `${(number / 1000).toFixed(1)}k`;
  return String(number);
}

function formatDate(iso) {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
}

function extOf(name = '') {
  return String(name).split('.').pop().toLowerCase();
}

function kindOf(file) {
  const ext = extOf(file.name);
  const mime = file.type || '';
  if (mime.startsWith('image/') || ['png', 'jpg', 'jpeg', 'webp', 'gif', 'bmp', 'tif', 'tiff', 'heic', 'heif', 'avif'].includes(ext)) return 'image';
  if (mime.startsWith('video/') || ['mp4', 'mov', 'm4v', 'webm', 'avi', 'mkv', 'ogv'].includes(ext)) return 'video';
  if (mime.startsWith('audio/') || ['mp3', 'wav', 'm4a', 'aac', 'flac', 'ogg', 'oga', 'opus', 'aiff', 'aif'].includes(ext)) return 'audio';
  if (['stl', 'obj', 'ply', 'glb', 'gltf', '3mf', 'amf', 'off', 'x3d', 'fbx', 'blend', 'usdz', 'usd', 'usda', 'usdc', 'dae'].includes(ext)) return 'mesh';
  return 'file';
}

function fileIconName(kind) {
  if (kind === 'image') return 'image';
  if (kind === 'video') return 'video';
  if (kind === 'audio') return 'audio';
  if (kind === 'mesh') return 'mesh';
  return 'upload';
}

function modeLabel(job) {
  return ENGINE_LABELS[job?.generator?.engine || job?.engine || job?.mode] || 'Model';
}

function dimsText(report) {
  const values = report?.bounds_mm;
  if (!Array.isArray(values) || !values.length) return '—';
  return `${values.map((value) => `${Number(value).toFixed(1)}`).join(' × ')} mm`;
}

function toast(message, type = 'info', timeout = 4200) {
  const container = $('#toasts');
  if (!container) return;
  const node = document.createElement('div');
  node.className = `toast ${type}`;
  node.textContent = message;
  container.append(node);
  while (container.children.length > 4) container.firstElementChild.remove();
  window.setTimeout(() => node.remove(), timeout);
}

async function api(path, { method = 'GET', body } = {}) {
  const options = { method, headers: {} };
  if (body instanceof FormData) {
    options.body = body;
  } else if (body !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const raw = await response.text();
  let data = null;
  try {
    data = raw ? JSON.parse(raw) : null;
  } catch {
    data = null;
  }
  if (!response.ok) {
    const message = data?.detail || raw || `Request failed with HTTP ${response.status}.`;
    throw new Error(message);
  }
  return data;
}

function setEngineState(tone, label) {
  const dot = $('#engine-state .status-dot');
  const text = $('#engine-state-text');
  if (dot) {
    dot.classList.remove('busy', 'error');
    if (tone === 'busy') dot.classList.add('busy');
    if (tone === 'error') dot.classList.add('error');
  }
  if (text) text.textContent = label;
}

function setButtonBusy(button, busy, label = 'Working…') {
  if (!button) return;
  if (busy) {
    if (!button.dataset.idleHtml) button.dataset.idleHtml = button.innerHTML;
    button.disabled = true;
    button.textContent = label;
  } else {
    button.disabled = false;
    if (button.dataset.idleHtml) {
      button.innerHTML = button.dataset.idleHtml;
      delete button.dataset.idleHtml;
    }
  }
}

// ---------------------------------------------------------------------------
// Installable app

let installPrompt = null;

function isStandalone() {
  return (
    window.matchMedia('(display-mode: standalone)').matches ||
    window.navigator.standalone === true
  );
}

function isIos() {
  return (
    /iphone|ipad|ipod/i.test(navigator.userAgent) ||
    (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)
  );
}

function updateInstallUI() {
  const installed = isStandalone();
  const top = $('#install-btn');
  const settingsButton = $('#install-settings-btn');
  const note = $('#install-note');
  if (top) top.hidden = installed || !installPrompt;
  if (settingsButton) settingsButton.hidden = installed || !installPrompt;
  if (!note) return;
  if (installed) note.textContent = '3DAI is installed on this device and opens fullscreen.';
  else if (installPrompt) note.textContent = 'Install 3DAI as an app on this device.';
  else if (isIos()) note.textContent = 'On iPhone or iPad: tap Share, then “Add to Home Screen”.';
  else note.textContent = 'Use your browser menu: “Install 3DAI”, or open this page in Safari on a phone.';
}

async function installApp() {
  if (!installPrompt) {
    toast(
      isIos() ? 'Tap Share, then “Add to Home Screen”.' : 'Use your browser menu: “Install 3DAI”.',
      'info',
      6000,
    );
    return;
  }
  installPrompt.prompt();
  const choice = await installPrompt.userChoice;
  installPrompt = null;
  if (choice.outcome === 'accepted') toast('3DAI is installed.', 'success');
  updateInstallUI();
}

function bindInstall() {
  window.addEventListener('beforeinstallprompt', (event) => {
    event.preventDefault();
    installPrompt = event;
    updateInstallUI();
  });
  window.addEventListener('appinstalled', () => {
    installPrompt = null;
    updateInstallUI();
  });
  const display = window.matchMedia('(display-mode: standalone)');
  if (display.addEventListener) display.addEventListener('change', updateInstallUI);
  $('#install-btn')?.addEventListener('click', installApp);
  $('#install-settings-btn')?.addEventListener('click', installApp);
  updateInstallUI();
}

function registerAppShell() {
  if (!('serviceWorker' in navigator)) return;
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('./sw.js').catch(() => {
      /* A browser without service workers still runs the app normally. */
    });
  });
}

function selectValue(select, value) {
  if (!select) return;
  const match = [...select.options].find((option) => option.value === String(value));
  if (match) select.value = match.value;
}

// ---------------------------------------------------------------------------
// Tabs

function switchTab(name, { updateHash = true } = {}) {
  if (!TAB_META[name]) return;
  state.activeTab = name;
  $$('.nav-item').forEach((button) => {
    const active = button.dataset.tab === name;
    button.classList.toggle('is-active', active);
    if (active) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  });
  $$('.tab-panel').forEach((panel) => panel.classList.toggle('is-active', panel.dataset.panel === name));
  const meta = TAB_META[name];
  $('#page-kicker').textContent = meta.kicker;
  $('#page-title').textContent = meta.title;
  $('#page-subtitle').textContent = meta.subtitle;
  if (updateHash) {
    const url = new URL(window.location.href);
    url.hash = name === 'studio' ? '' : name;
    window.history.replaceState(null, '', url);
  }
  if (name === 'library') refreshJobs().catch(() => {});
  if (name === 'vr') enterVRStudio();
}

function bindNavigation() {
  $$('[data-tab]').forEach((button) => {
    button.addEventListener('click', () => switchTab(button.dataset.tab));
  });
  $$('[data-tab-jump]').forEach((button) => {
    button.addEventListener('click', () => switchTab(button.dataset.tabJump));
  });
  window.addEventListener('hashchange', () => {
    const name = window.location.hash.replace('#', '');
    if (TAB_META[name] && name !== state.activeTab) switchTab(name, { updateHash: false });
  });
}

// ---------------------------------------------------------------------------
// Formats

function normalizeFormats(list) {
  return Array.isArray(list) && list.length ? list : FALLBACK_FORMATS;
}

function formatPill(item, { checked = false, disabled = false } = {}) {
  const label = document.createElement('label');
  label.className = `format-pill${disabled || !item.available ? ' is-disabled' : ''}`;
  label.title = `${item.label || item.id} — ${item.note || ''}`;
  const input = document.createElement('input');
  input.type = 'checkbox';
  input.value = item.id;
  input.checked = checked && !disabled;
  input.disabled = disabled || !item.available;
  const text = document.createElement('span');
  text.className = 'fmt';
  text.textContent = String(item.extension || item.id).replace('.', '').toUpperCase();
  label.append(input, text);
  return label;
}

function renderFormatChoices() {
  const formats = normalizeFormats(state.formats);
  const defaults = new Set(state.defaults?.formats || ['stl', 'glb', '3mf', 'obj']);
  const main = $('#format-options');
  if (main) {
    main.replaceChildren();
    for (const item of formats) main.append(formatPill(item, { checked: defaults.has(item.id) }));
    if (!main.querySelector('input:checked')) {
      const first = main.querySelector('input:not(:disabled)');
      if (first) first.checked = true;
    }
  }
  const convert = $('#convert-formats');
  if (convert) {
    convert.replaceChildren();
    for (const item of formats) {
      convert.append(formatPill(item, { checked: ['stl', 'glb', '3mf'].includes(item.id) }));
    }
    if (!convert.querySelector('input:checked')) {
      const first = convert.querySelector('input:not(:disabled)');
      if (first) first.checked = true;
    }
  }
}

function renderExtraFormats(job) {
  const target = $('#extra-formats');
  if (!target) return;
  target.replaceChildren();
  if (!job) return;
  const existing = new Set((job.outputs || []).map((item) => item.type));
  for (const item of normalizeFormats(state.formats)) {
    const label = formatPill(item, { checked: false });
    if (existing.has(item.id)) {
      const badge = document.createElement('span');
      badge.className = 'fmt-existing';
      badge.textContent = '✓';
      badge.title = 'Already in this job';
      label.append(badge);
    }
    target.append(label);
  }
}

function collectFormats(selector) {
  return $$(`${selector} input:checked`).map((input) => input.value);
}

// ---------------------------------------------------------------------------
// State, settings and capabilities

function applyDefaults() {
  const defaults = state.defaults || {};
  const config = state.config || {};
  const maxInput = $('#max-mm');
  if (maxInput) maxInput.value = Number(config.default_max_mm) || Number(defaults.max_mm) || 120;
  const quality = $('#quality');
  if (quality) selectValue(quality, config.default_quality || defaults.quality || 'standard');
  const spatialWidth = $('#spatial-width');
  if (spatialWidth) selectValue(spatialWidth, defaults.spatial_width || 900);
  const numberOr = (value, fallback) => (Number.isFinite(Number(value)) ? Number(value) : fallback);
  const separation = $('#spatial-separation');
  if (separation) separation.value = numberOr(defaults.spatial_separation, 3.5);
  const setCheck = (selector, value) => {
    const input = $(selector);
    if (input) input.checked = value !== false;
  };
  setCheck('#spatial-video', defaults.spatial_video);
  setCheck('#spatial-photo', defaults.spatial_photo);
  setCheck('#spatial-flat', defaults.spatial_flat);
  const seconds = $('#spatial-seconds');
  if (seconds) seconds.value = numberOr(defaults.spatial_video_seconds, 2);
  const disparity = $('#spatial-disparity');
  if (disparity) disparity.value = numberOr(defaults.spatial_disparity_adjustment, 2);
  updateRangeLabels();
}

function updateRangeLabels() {
  const relief = $('#relief-depth');
  if (relief) $('#relief-depth-val').textContent = `${Number(relief.value).toFixed(1)} mm`;
  const base = $('#base-thickness');
  if (base) $('#base-thickness-val').textContent = `${Number(base.value).toFixed(1)} mm`;
  const smooth = $('#smooth');
  if (smooth) $('#smooth-val').textContent = smooth.value;
  const separation = $('#spatial-separation');
  if (separation) $('#spatial-separation-val').textContent = `${Number(separation.value).toFixed(1)}%`;
  const seconds = $('#spatial-seconds');
  if (seconds) {
    const value = Number(seconds.value);
    $('#spatial-seconds-val').textContent = `${Number.isInteger(value) ? value : value.toFixed(1)} s`;
  }
  const disparity = $('#spatial-disparity');
  if (disparity) {
    const value = Number(disparity.value);
    $('#spatial-disparity-val').textContent = `${value > 0 ? '+' : ''}${Number.isInteger(value) ? value : value.toFixed(1)}%`;
  }
  const vrScale = $('#vr-scale');
  if (vrScale) $('#vr-scale-val').textContent = `${vrScale.value}%`;
}

function applyConfig(config = {}) {
  state.config = config;
  const set = (selector, value) => {
    const input = $(selector);
    if (input && value !== undefined && value !== null) input.value = value;
  };
  set('#sett-provider', config.cloud_provider || 'auto');
  set('#sett-fal-endpoint', config.fal_endpoint || '');
  set('#sett-rep-model', config.replicate_model || '');
  set('#sett-llm-base', config.llm_base_url || '');
  set('#sett-llm-model', config.llm_model || '');
  set('#sett-llm-vision', config.llm_vision_model || '');
  set('#sett-transcribe-model', config.transcribe_model || '');
  set('#sett-transcribe-cmd', config.transcribe_cmd || '');
  set('#sett-command', config.command_template || '');
  set('#sett-default-mm', Number(config.default_max_mm) || 120);
  set('#sett-default-quality', config.default_quality || 'standard');

  const secretPlaceholder = (selector, configured, missing) => {
    const input = $(selector);
    if (!input) return;
    input.value = '';
    input.placeholder = configured ? 'Configured — leave blank to keep' : missing;
  };
  secretPlaceholder('#sett-fal-key', config.fal_key_set, 'fal API key');
  secretPlaceholder('#sett-rep-token', config.replicate_token_set, 'Replicate token');
  secretPlaceholder('#sett-llm-key', config.llm_api_key_set, 'Leave blank to keep current');
  if (config.config_path) $('#data-path').textContent = `Config: ${config.config_path}`;
}

function applyCapabilities(capabilities = {}) {
  const list = $('#cap-list');
  if (!list) return;
  list.replaceChildren();
  const add = (label, value, ok, title = '') => {
    const row = document.createElement('div');
    const name = document.createElement('span');
    name.textContent = label;
    const status = document.createElement('strong');
    status.textContent = value;
    status.className = ok ? 'cap-ok' : 'cap-off';
    if (title) row.title = title;
    row.append(name, status);
    list.append(row);
  };
  add('Python', capabilities.python || '—', true);
  add('ffmpeg / ffprobe', capabilities.ffmpeg && capabilities.ffprobe ? 'ready' : 'missing', Boolean(capabilities.ffmpeg && capabilities.ffprobe));
  if (capabilities.blender) {
    const name = String(capabilities.blender).split('/').filter(Boolean).pop() || 'Blender';
    const ready = Boolean(capabilities.blender_ready);
    add(
      'Blender',
      ready ? name : 'found · needs repair',
      ready,
      ready ? '' : (capabilities.blender_error || 'Blender is installed but its bundled Python could not start.'),
    );
  } else {
    add('Blender', 'not found', false);
  }
  add('cloudflared', capabilities.cloudflared ? 'available' : 'not found', Boolean(capabilities.cloudflared));
  add('HEIC images', capabilities.heif ? 'supported' : 'not available', Boolean(capabilities.heif));
  if (capabilities.ai3d) {
    const ready = Boolean(capabilities.ai3d.ready);
    add('Stable Fast 3D', ready ? 'ready' : 'not installed', ready, capabilities.ai3d.reason || 'Local photo → 3D model');
  }
  if (capabilities.depth) {
    const ready = Boolean(capabilities.depth.ready);
    add('Depth Anything V2', ready ? 'ready' : 'not installed', ready, capabilities.depth.reason || 'AI depth for reliefs');
  }
  if (capabilities.transcription) {
    const ready = Boolean(capabilities.transcription.ready);
    add('Voice fallback', ready ? (capabilities.transcription.mode === 'command' ? 'local command' : 'endpoint') : 'not set', ready, capabilities.transcription.message || 'Speech-to-text fallback');
  }
  add('CPU cores', String(capabilities.cpus || '—'), true);
}

function renderModels(setup) {
  const list = $('#model-list');
  if (!list) return;
  list.replaceChildren();
  const components = setup?.components || [];
  if (!components.length) {
    const note = document.createElement('p');
    note.className = 'inline-note';
    note.textContent = 'Checking model files…';
    list.append(note);
    return;
  }
  const downloads = setup?.downloads || {};
  for (const item of components) {
    const task = downloads[item.id] || null;
    const running = task?.status === 'running';
    const failed = task?.status === 'error';
    const row = document.createElement('div');
    row.className = 'model-row';
    row.title = `${item.title}: ${item.purpose || ''}`.trim();
    const head = document.createElement('div');
    head.className = 'model-head';
    const name = document.createElement('strong');
    name.textContent = item.title;
    const status = document.createElement('span');
    status.className = item.ready ? 'cap-ok' : (running ? 'model-busy' : 'cap-off');
    status.textContent = running
      ? `Downloading… ${Number(task.progress) || 0}%`
      : (item.ready ? 'Ready' : (failed ? 'Download failed' : 'Missing'));
    head.append(name, status);
    row.append(head);
    const detail = document.createElement('div');
    detail.className = 'model-detail';
    detail.textContent = failed
      ? (task.error || 'Download failed.')
      : running
        ? (task.stage || 'Downloading…')
        : `${item.size} · ${item.ready ? 'installed' : 'not installed'}`;
    row.append(detail);
    if (running) {
      const bar = document.createElement('progress');
      bar.max = 100;
      bar.value = Number(task.progress) || 0;
      bar.title = task.stage || 'Download progress';
      row.append(bar);
    }
    if (!item.ready || failed) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'ghost compact model-download';
      button.dataset.model = item.id;
      button.textContent = failed ? 'Try again' : 'Download';
      button.title = `Download ${item.title} (${item.size}) into the local model folder`;
      button.addEventListener('click', () => startModelDownload(item.id, button));
      row.append(button);
    } else if (item.dir) {
      const folder = document.createElement('div');
      folder.className = 'model-folder';
      folder.textContent = item.dir;
      row.append(folder);
    }
    list.append(row);
  }
}

async function startModelDownload(component, button) {
  if (button) {
    button.disabled = true;
    button.textContent = 'Starting…';
  }
  try {
    const setup = await api('/api/models/download', { method: 'POST', body: { component } });
    state.models = setup;
    renderModels(setup);
    toast('Model download started. Keep this page open.', 'info');
    scheduleModelPoll();
  } catch (error) {
    if (button) {
      button.disabled = false;
      button.textContent = 'Download';
    }
    toast(error.message, 'error');
  }
}

function scheduleModelPoll() {
  window.clearTimeout(state.modelTimer);
  const downloads = state.models?.downloads || {};
  if (!Object.values(downloads).some((task) => task.status === 'running')) return;
  state.modelTimer = window.setTimeout(async () => {
    try {
      const setup = await api('/api/models');
      state.models = setup;
      renderModels(setup);
      if (Object.values(setup.downloads || {}).some((task) => task.status === 'running')) {
        scheduleModelPoll();
        return;
      }
      const data = await api('/api/state');
      state.meta = { ...(state.meta || {}), ...data };
      state.models = data.model_setup || setup;
      applyCapabilities(data.capabilities || {});
      renderModels(state.models);
      toast('Model download finished. New jobs can use it now.', 'success');
    } catch (error) {
      toast(error.message, 'error');
    }
  }, 1500);
}


async function loadState() {
  const data = await api('/api/state');
  state.meta = data;
  state.formats = normalizeFormats(data.formats);
  state.defaults = data.defaults || {};
  state.config = data.config || {};
  state.jobs = data.jobs || [];
  state.models = data.model_setup || null;
  $('#version-label').textContent = data.version || '1.1.0';
  applyConfig(state.config);
  applyCapabilities(data.capabilities || {});
  renderModels(state.models);
  renderFormatChoices();
  applyDefaults();
  renderLibrary();
  renderVRSelect();
  setEngineState('ok', 'Local engine');
  await openInitial();
}

async function saveSettings(event) {
  event.preventDefault();
  const button = $('#settings-save');
  const payload = {
    cloud_provider: $('#sett-provider').value,
    fal_endpoint: $('#sett-fal-endpoint').value.trim(),
    replicate_model: $('#sett-rep-model').value.trim(),
    llm_base_url: $('#sett-llm-base').value.trim(),
    llm_model: $('#sett-llm-model').value.trim(),
    llm_vision_model: $('#sett-llm-vision').value.trim(),
    transcribe_model: $('#sett-transcribe-model').value.trim(),
    transcribe_cmd: $('#sett-transcribe-cmd').value.trim(),
    command_template: $('#sett-command').value.trim(),
    default_max_mm: Number($('#sett-default-mm').value) || 120,
    default_quality: $('#sett-default-quality').value,
  };
  for (const [selector, key] of [
    ['#sett-fal-key', 'fal_key'],
    ['#sett-rep-token', 'replicate_token'],
    ['#sett-llm-key', 'llm_api_key'],
  ]) {
    const value = $(selector).value.trim();
    if (value) payload[key] = value;
  }
  setButtonBusy(button, true, 'Saving…');
  try {
    const data = await api('/api/config', { method: 'POST', body: payload });
    state.meta = { ...(state.meta || {}), ...data };
    state.config = data.config || {};
    applyConfig(state.config);
    applyCapabilities(data.capabilities || {});
    state.models = data.model_setup || state.models;
    renderModels(state.models);
    applyDefaults();
    toast('Settings saved. New jobs use these defaults.', 'success');
  } catch (error) {
    toast(error.message, 'error');
  } finally {
    setButtonBusy(button, false);
  }
}

// ---------------------------------------------------------------------------
// File handling and prompts

function revokeThumbUrls() {
  for (const url of state.thumbUrls) URL.revokeObjectURL(url);
  state.thumbUrls = [];
  if (state.convertThumbUrl) {
    URL.revokeObjectURL(state.convertThumbUrl);
    state.convertThumbUrl = null;
  }
}

function makeFileChip(file, onRemove) {
  const chip = document.createElement('div');
  chip.className = 'file-chip';
  const kind = kindOf(file);
  let visual = null;
  if (kind === 'image') {
    visual = document.createElement('img');
    visual.className = 'file-thumb';
    visual.alt = '';
    const url = URL.createObjectURL(file);
    state.thumbUrls.push(url);
    visual.src = url;
    visual.addEventListener('error', () => {
      const fallback = document.createElement('span');
      fallback.className = 'file-icon';
      fallback.append(icon('image'));
      visual.replaceWith(fallback);
    });
  } else {
    visual = document.createElement('span');
    visual.className = 'file-icon';
    visual.append(icon(fileIconName(kind)));
  }
  const meta = document.createElement('div');
  meta.className = 'file-meta';
  const name = document.createElement('strong');
  name.textContent = file.name;
  const sub = document.createElement('span');
  sub.textContent = `${kind === 'file' ? 'input' : kind} · ${formatBytes(file.size)}`;
  meta.append(name, sub);
  const remove = document.createElement('button');
  remove.type = 'button';
  remove.className = 'icon-btn';
  remove.title = `Remove ${file.name}`;
  remove.setAttribute('aria-label', `Remove ${file.name}`);
  remove.append(icon('x'));
  remove.addEventListener('click', onRemove);
  chip.append(visual, meta);
  const describe = document.createElement('button');
  describe.type = 'button';
  describe.className = 'icon-btn';
  describe.title = `Describe ${file.name}`;
  describe.setAttribute('aria-label', `Describe ${file.name}`);
  describe.append(icon('sparkle'));
  describe.addEventListener('click', () => describeFile(file, describe));
  chip.append(describe, remove);
  return chip;
}

function renderSelectedFiles() {
  const target = $('#file-list');
  if (!target) return;
  for (const url of state.thumbUrls) URL.revokeObjectURL(url);
  state.thumbUrls = [];
  target.replaceChildren();
  state.selectedFiles.forEach((file, index) => {
    target.append(
      makeFileChip(file, () => {
        state.selectedFiles.splice(index, 1);
        renderSelectedFiles();
        updateEngineUI();
      })
    );
  });
}

function addStudioFiles(fileList) {
  const incoming = [...fileList].filter(Boolean);
  if (!incoming.length) return;
  const free = Math.max(0, 12 - state.selectedFiles.length);
  if (incoming.length > free) toast('Attach at most 12 inputs. Extra files were ignored.', 'warn');
  const seen = new Set(state.selectedFiles.map((file) => `${file.name}:${file.size}:${file.lastModified}`));
  for (const file of incoming.slice(0, free)) {
    const key = `${file.name}:${file.size}:${file.lastModified}`;
    if (seen.has(key)) continue;
    state.selectedFiles.push(file);
    seen.add(key);
  }
  renderSelectedFiles();
  updateEngineUI();
}

function renderConvertFile() {
  const target = $('#convert-file-list');
  if (!target) return;
  target.replaceChildren();
  if (state.convertThumbUrl) {
    URL.revokeObjectURL(state.convertThumbUrl);
    state.convertThumbUrl = null;
  }
  if (!state.convertFile) return;
  const file = state.convertFile;
  const kind = kindOf(file);
  let visual;
  if (kind === 'image') {
    visual = document.createElement('img');
    visual.className = 'file-thumb';
    visual.alt = '';
    state.convertThumbUrl = URL.createObjectURL(file);
    visual.src = state.convertThumbUrl;
  } else {
    visual = document.createElement('span');
    visual.className = 'file-icon';
    visual.append(icon(fileIconName(kind)));
  }
  const meta = document.createElement('div');
  meta.className = 'file-meta';
  const name = document.createElement('strong');
  name.textContent = file.name;
  const sub = document.createElement('span');
  sub.textContent = `${extOf(file.name).toUpperCase()} · ${formatBytes(file.size)}`;
  meta.append(name, sub);
  const remove = document.createElement('button');
  remove.type = 'button';
  remove.className = 'icon-btn';
  remove.setAttribute('aria-label', 'Remove file');
  remove.append(icon('x'));
  remove.addEventListener('click', () => {
    state.convertFile = null;
    renderConvertFile();
  });
  target.append(visual, meta, remove);
}

function bindDropzone(zone, input, onFiles) {
  if (!zone || !input) return;
  zone.addEventListener('click', (event) => {
    if (event.target.closest('button') && event.target.closest('button') !== zone.querySelector('#browse-btn, #convert-browse')) return;
    input.click();
  });
  zone.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      input.click();
    }
  });
  for (const type of ['dragenter', 'dragover']) {
    zone.addEventListener(type, (event) => {
      event.preventDefault();
      zone.classList.add('is-drag');
    });
  }
  for (const type of ['dragleave', 'dragend']) {
    zone.addEventListener(type, () => zone.classList.remove('is-drag'));
  }
  zone.addEventListener('drop', (event) => {
    event.preventDefault();
    zone.classList.remove('is-drag');
    onFiles(event.dataTransfer.files);
  });
  input.addEventListener('change', () => {
    onFiles(input.files);
    input.value = '';
  });
}

function updateEngineUI() {
  const mode = $('#mode')?.value || 'auto';
  const hasImage = state.selectedFiles.some((file) => kindOf(file) === 'image');
  const hasVideo = state.selectedFiles.some((file) => kindOf(file) === 'video');
  const hasMesh = state.selectedFiles.some((file) => kindOf(file) === 'mesh');
  const hasAudio = state.selectedFiles.some((file) => kindOf(file) === 'audio');
  const reliefGroup = $('#relief-options');
  if (reliefGroup) reliefGroup.style.display = ['relief', 'lithophane'].includes(mode) ? '' : 'none';
  const note = $('#engine-note');
  if (!note) return;
  const prompt = $('#prompt')?.value || '';
  let text = '';
  switch (mode) {
    case 'ai3d':
      text = hasImage
        ? '<strong>Local AI image → 3D.</strong> Stable Fast 3D rebuilds the subject as a textured mesh on this Mac, then 3DAI scales it for printing. The background is removed automatically.'
        : '<strong>Local AI image → 3D.</strong> Add a photo of one subject. Stable Fast 3D runs locally; nothing is uploaded.';
      break;
    case 'relief':
      text = hasImage || hasVideo
        ? '<strong>Photo relief.</strong> Brightness becomes height, with a printable base and optional frame. The first image (or best video keyframe) is used.'
        : '<strong>Photo relief.</strong> Add an image or video first. Brightness is carved as depth, with a printable base.';
      break;
    case 'lithophane':
      text = hasImage || hasVideo
        ? '<strong>Lithophane.</strong> Thickness follows brightness. Print it vertically and backlight it. The first image is used.'
        : '<strong>Lithophane.</strong> Add a portrait or high-contrast image. Print vertically, then backlight.';
      break;
    case 'procedural':
      text = '<strong>Procedural sculptor.</strong> A local SDF library interprets the prompt as a vase, gear, robot, planet, pendant or 17 other printable forms. No API key.';
      break;
    case 'designer':
      text = state.config?.llm_api_key_set
        ? '<strong>AI designer.</strong> Your language model writes a safe signed-distance expression, then 3DAI meshes it locally. Falls back to the procedural library.'
        : '<strong>AI designer.</strong> Needs an OpenAI-compatible base URL and key in Settings. Without one, 3DAI uses the procedural library.';
      break;
    case 'cloud':
      text = '<strong>Cloud image → 3D.</strong> Sends the chosen image to fal.ai or Replicate and downloads the generated mesh. Uses your provider credits.';
      break;
    case 'import':
      text = hasMesh
        ? '<strong>Mesh import.</strong> Loads your 3D file, repairs it, keeps millimetres and writes the new formats. Use the Convert tab for a drag-and-drop workflow.'
        : '<strong>Mesh import.</strong> Add an STL, OBJ, PLY, GLB/glTF, 3MF, USDZ, DAE, FBX or BLEND file.';
      break;
    case 'command':
      text = state.config?.command_template
        ? '<strong>Custom engine.</strong> Your command runs locally with the input, prompt and output placeholders. It must write a mesh to the output path.'
        : '<strong>Custom engine.</strong> Add a command template in Settings first. Any installed 3D tool can be wired in.';
      break;
    default: {
      if (hasMesh && !prompt.trim() && !hasImage) text = '<strong>Auto.</strong> A 3D file is attached, so this will repair and convert it. Add a prompt only if you want a new object instead.';
      else if (hasAudio) text = '<strong>Auto.</strong> The audio is transcribed first; then the prompt drives a procedural form, or a relief if an image is also attached.';
      else if (hasImage || hasVideo) text = /lithophane|light[- ]?shade/i.test(prompt)
        ? '<strong>Auto.</strong> The prompt mentions a lithophane, so brightness will become thickness for backlighting.'
        : state.capabilities?.ai3d?.ready && hasImage && !/relief|plaque|engrav|coin|medallion/i.test(prompt)
          ? '<strong>Auto.</strong> A photo is attached and the local 3D model is installed, so this becomes a full 3D reconstruction. Type “relief” for a flat plaque instead.'
          : '<strong>Auto.</strong> An image or video is attached, so this will become a printable relief. Type “lithophane” for a backlit version.';
      else text = '<strong>Auto.</strong> No image or mesh attached, so the prompt becomes a procedural sculpture. Speak or type any subject.';
    }
  }
  note.innerHTML = text;
}

function bindPrompt() {
  const prompt = $('#prompt');
  const hint = $('#prompt-hint');
  const update = () => {
    const length = prompt.value.trim().length;
    hint.textContent = length ? `${length} characters` : 'A shape, a material, a feeling';
    updateEngineUI();
  };
  prompt.addEventListener('input', update);
  $$('#prompt-examples button').forEach((button) => {
    button.addEventListener('click', () => {
      prompt.value = button.dataset.prompt || button.textContent;
      prompt.focus();
      update();
    });
  });
  $('#mode').addEventListener('change', updateEngineUI);
}

// ---------------------------------------------------------------------------
// Voice input

function setVoiceStatus(message, tone = '') {
  const node = $('#voice-status');
  if (!node) return;
  node.textContent = message || '';
  node.style.color = tone === 'error' ? 'var(--red)' : '';
}

function setListening(active) {
  state.listening = active;
  const button = $('#voice-btn');
  if (!button) return;
  button.classList.toggle('is-recording', active);
  button.setAttribute('aria-pressed', active ? 'true' : 'false');
  button.title = active ? 'Stop dictation' : 'Dictate a prompt';
}

function appendTranscript(text) {
  if (!text) return;
  const prompt = $('#prompt');
  const base = state.voice?.base || '';
  prompt.value = `${base}${base ? '\n' : ''}${text}`.trim();
  prompt.dispatchEvent(new Event('input'));
}

function startBrowserDictation() {
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Recognition) return false;
  const recognition = new Recognition();
  recognition.lang = navigator.language || 'en-US';
  recognition.interimResults = true;
  recognition.continuous = false;
  recognition.maxAlternatives = 1;
  state.voice = { recognition, base: $('#prompt').value.trim(), final: '' };
  recognition.onstart = () => {
    setListening(true);
    setVoiceStatus('Listening… speak your prompt.');
  };
  recognition.onresult = (event) => {
    let transcript = '';
    for (let index = 0; index < event.results.length; index += 1) {
      transcript += event.results[index][0].transcript;
    }
    state.voice.final = transcript.trim();
    appendTranscript(state.voice.final);
    setVoiceStatus(`“${state.voice.final}”`);
  };
  recognition.onerror = (event) => {
    const messages = {
      'not-allowed': 'Microphone permission was denied. Allow it in the browser, or type instead.',
      'service-not-allowed': 'Speech recognition is blocked by this browser.',
      'no-speech': 'No speech was detected. Try again.',
      'audio-capture': 'No microphone was found.',
      network: 'The browser speech service could not be reached.',
    };
    setVoiceStatus(messages[event.error] || `Dictation stopped: ${event.error}`, 'error');
    state.voice = null;
    setListening(false);
  };
  recognition.onend = () => {
    const final = state.voice?.final;
    if (final) setVoiceStatus('Transcript added. Forge when ready.');
    else if (state.voice) setVoiceStatus('No speech detected.', 'error');
    state.voice = null;
    setListening(false);
  };
  try {
    recognition.start();
    return true;
  } catch (error) {
    setVoiceStatus(error.message || 'Could not start dictation.', 'error');
    state.voice = null;
    setListening(false);
    return false;
  }
}

async function startRecorderFallback() {
  if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
    setVoiceStatus('This browser cannot record audio. Type the prompt instead.', 'error');
    return;
  }
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch {
    setVoiceStatus('Microphone permission was denied.', 'error');
    return;
  }
  const chunks = [];
  const mimeType = MediaRecorder.isTypeSupported('audio/webm') ? 'audio/webm' : '';
  const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
  state.voice = { recorder, stream, chunks };
  recorder.addEventListener('dataavailable', (event) => {
    if (event.data.size) chunks.push(event.data);
  });
  recorder.addEventListener('stop', async () => {
    stream.getTracks().forEach((track) => track.stop());
    const blob = new Blob(chunks, { type: recorder.mimeType || 'audio/webm' });
    state.voice = null;
    setListening(false);
    if (!blob.size) {
      setVoiceStatus('No audio was captured.', 'error');
      return;
    }
    setVoiceStatus('Transcribing…');
    const form = new FormData();
    form.append('file', blob, 'dictation.webm');
    try {
      const data = await api('/api/transcribe', { method: 'POST', body: form });
      const text = String(data?.text || '').trim();
      if (text) {
        appendTranscript(text);
        setVoiceStatus('Transcript added. Forge when ready.');
      } else {
        setVoiceStatus('No speech was detected.', 'error');
      }
    } catch (error) {
      setVoiceStatus(error.message, 'error');
    }
  });
  recorder.start();
  setListening(true);
  setVoiceStatus('Recording… click the mic again to transcribe.');
}

function toggleVoice() {
  if (state.listening) {
    if (state.voice?.recognition) state.voice.recognition.stop();
    else if (state.voice?.recorder?.state === 'recording') state.voice.recorder.stop();
    return;
  }
  if (!startBrowserDictation()) startRecorderFallback();
}

// ---------------------------------------------------------------------------
// Describe a file

async function describeFile(file, button) {
  if (!file) return;
  if (button) {
    button.disabled = true;
    button.setAttribute('aria-busy', 'true');
  }
  setVoiceStatus('Reading the file…');
  const form = new FormData();
  form.append('file', file, file.name);
  form.append('kind', kindOf(file));
  try {
    const data = await api('/api/describe', { method: 'POST', body: form });
    const description = String(data?.description || '').trim();
    if (!description) throw new Error('The describer returned nothing.');
    const prompt = $('#prompt');
    const base = prompt.value.trim();
    prompt.value = base ? `${base}\n${description}` : description;
    prompt.dispatchEvent(new Event('input'));
    setVoiceStatus(data.source === 'vision' ? 'Described with your vision model.' : 'Described with local analysis.');
    toast(`Description of ${file.name} added to the prompt.`, 'success');
  } catch (error) {
    setVoiceStatus(error.message, 'error');
    toast(error.message, 'error');
  } finally {
    if (button) {
      button.disabled = false;
      button.removeAttribute('aria-busy');
    }
  }
}

async function describeSelectedFile() {
  const file = state.selectedFiles[0];
  if (!file) {
    toast('Add an image, video, audio clip or 3D file to describe first.', 'warn');
    return;
  }
  await describeFile(file, $('#describe-btn'));
}

// ---------------------------------------------------------------------------
// Job creation and polling

function collectOptions() {
  const numberOrNull = (value) => {
    const number = Number(value);
    return Number.isFinite(number) && number > 0 ? number : null;
  };
  return {
    quality: $('#quality').value,
    max_mm: numberOrNull($('#max-mm').value),
    shape: $('#relief-shape').value,
    relief_depth: Number($('#relief-depth').value),
    base_thickness: Number($('#base-thickness').value),
    invert: $('#invert').checked,
    frame: $('#frame').checked,
    height_source: $('#height-source')?.value || 'tone',
    repair: $('#repair').checked,
    watertight: $('#watertight').checked,
    smooth: Number($('#smooth').value),
    decimate: Number($('#decimate').value),
    resize: $('#resize').checked,
    formats: collectFormats('#format-options'),
    video_frames: 10,
  };
}

function setSubmitting(active) {
  state.submitting = active;
  const button = $('#generate-btn');
  if (!button) return;
  if (active) {
    button.disabled = true;
    button.textContent = 'Forging the model…';
  } else {
    button.disabled = false;
    button.innerHTML = '<svg class="icon"><use href="#i-wand"/></svg> Forge the model <span class="key-hint">⌘ ↵</span>';
  }
}

function clearStageForNewJob() {
  if (state.viewer) {
    state.viewer.clear();
    state.viewerJobId = null;
  }
  $('#job-error').hidden = true;
  $('#result-body').hidden = true;
  $('#viewer-toolbar').hidden = true;
  $('#viewer-overlay').hidden = false;
  $('#viewer-overlay-text').textContent = 'Forging…';
  $('#viewer-overlay').querySelector('.spinner')?.removeAttribute('hidden');
  $('#viewer-dims').textContent = '';
}

async function forge(event) {
  event.preventDefault();
  if (state.submitting) return;
  const prompt = $('#prompt').value.trim();
  if (!prompt && !state.selectedFiles.length) {
    toast('Add a prompt, image, video, audio clip or 3D file first.', 'warn');
    $('#prompt').focus();
    return;
  }
  const formats = collectFormats('#format-options');
  if (!formats.length) {
    toast('Choose at least one export format in Shape, size & repair.', 'warn');
    return;
  }
  const form = new FormData();
  form.append('prompt', prompt);
  form.append('mode', $('#mode').value);
  form.append('options', JSON.stringify(collectOptions()));
  for (const file of state.selectedFiles) form.append('files', file, file.name);
  setSubmitting(true);
  setEngineState('busy', 'Forging…');
  try {
    const job = await api('/api/jobs', { method: 'POST', body: form });
    state.activeJob = job;
    clearStageForNewJob();
    renderJob(job);
    switchTab('studio');
    startPolling(job.id);
    toast('Job queued — watching the forge.', 'info');
    if (window.innerWidth < 980) $('#stage-panel').scrollIntoView({ behavior: 'smooth', block: 'start' });
  } catch (error) {
    setSubmitting(false);
    setEngineState('error', 'Could not start');
    toast(error.message, 'error', 7000);
  }
}

function stopPolling() {
  if (state.pollTimer) window.clearTimeout(state.pollTimer);
  state.pollTimer = null;
  state.pollToken = null;
}

function startPolling(jobId) {
  stopPolling();
  const token = Symbol('poll');
  state.pollToken = token;
  state.pollFailures = 0;
  const tick = async () => {
    if (state.pollToken !== token) return;
    try {
      const job = await api(`/api/jobs/${jobId}`);
      if (state.pollToken !== token) return;
      // If the user opened another object while this job ran, keep watching
      // it in the background without replacing the stage they are viewing.
      const watched = !state.activeJob || state.activeJob.id === jobId;
      if (watched) {
        state.activeJob = job;
        renderJob(job);
      }
      if (job.status === 'done') {
        if (watched) {
          await loadPreview(job);
          if (state.pollToken !== token) return;
        }
        finishJob(job);
        return;
      }
      if (job.status === 'error') {
        finishJob(job);
        return;
      }
      state.pollFailures = 0;
      state.pollTimer = window.setTimeout(tick, 1200);
    } catch (error) {
      if (state.pollToken !== token) return;
      state.pollFailures += 1;
      if (state.pollFailures === 1) toast('Lost contact with the engine; retrying…', 'warn');
      if (state.pollFailures > 10) {
        setEngineState('error', 'Connection lost');
        setSubmitting(false);
        toast(error.message, 'error', 7000);
        return;
      }
      state.pollTimer = window.setTimeout(tick, 1800);
    }
  };
  tick();
}

function finishJob(job) {
  stopPolling();
  setSubmitting(false);
  if (job.status === 'done') {
    setEngineState('ok', 'Ready');
    toast('Model ready. Print check, downloads and spatial export are below.', 'success');
  } else {
    setEngineState('error', 'Job failed');
    toast(job.error || 'The job failed. Check the log for details.', 'error', 7000);
  }
  refreshJobs().catch(() => {});
}

// ---------------------------------------------------------------------------
// Stage rendering

function renderJob(job) {
  if (!job) return;
  state.activeJob = job;
  $('#empty-stage').hidden = true;
  $('#job-view').hidden = false;
  $('#stage-title').textContent = job.title || 'Untitled object';
  const running = job.status === 'queued' || job.status === 'running';
  const done = job.status === 'done';
  const failed = job.status === 'error';

  $('#job-progress').hidden = !(running || failed);
  $('#job-error').hidden = !failed;
  $('#result-body').hidden = !done;
  $('#viewer-toolbar').hidden = !done;
  if (failed) $('#job-error').textContent = job.error || 'This job failed.';

  const progress = Math.max(0, Math.min(100, Number(job.progress) || 0));
  $('#job-stage').textContent = job.stage || (done ? 'Ready' : 'Working…');
  $('#job-pct').textContent = done ? '100%' : `${progress}%`;
  $('#progress-fill').style.width = `${done ? 100 : progress}%`;
  const logs = job.logs || [];
  $('#job-log-line').textContent = logs.length ? String(logs[logs.length - 1].message || '') : '';

  if (!done) {
    $('#result-body').hidden = true;
    if (state.viewerJobId !== job.id) {
      $('#viewer-overlay').hidden = failed;
      $('#viewer-overlay-text').textContent = failed ? 'No preview' : 'Forging…';
      $('#viewer-overlay').querySelector('.spinner')?.toggleAttribute('hidden', failed);
    }
  } else {
    $('#viewer-overlay').querySelector('.spinner')?.removeAttribute('hidden');
    if (state.viewerJobId !== job.id) {
      $('#viewer-overlay').hidden = false;
      $('#viewer-overlay-text').textContent = 'Preparing preview…';
    } else {
      $('#viewer-overlay').hidden = true;
    }
  }

  renderReport(job);
  renderOutputs(job);
  renderExtraFormats(job);
  renderSpatial(job);
  renderMedia(job);
  renderLogs(job);
  updateStageDims(job);
}

function addStat(container, label, value, tone = '') {
  const box = document.createElement('div');
  box.className = `stat ${tone}`.trim();
  const caption = document.createElement('span');
  caption.textContent = label;
  const valueNode = document.createElement('strong');
  valueNode.textContent = value;
  box.append(caption, valueNode);
  container.append(box);
}

function renderReport(job) {
  const grid = $('#report-grid');
  const warningBox = $('#report-warnings');
  grid.replaceChildren();
  warningBox.replaceChildren();
  const report = job.report;
  if (!report) return;
  addStat(grid, 'Watertight', report.watertight ? 'Yes' : 'No', report.watertight ? 'good' : 'bad');
  addStat(grid, 'Size', dimsText(report), report.status === 'ready' ? '' : 'warn');
  addStat(grid, 'Volume', `${report.volume_cm3 ?? '—'} cm³`, '');
  addStat(grid, 'Triangles', compactNumber(report.triangles), '');
  const warnings = [...(report.warnings || [])];
  if (job.generator?.fallback_reason) warnings.unshift(`AI designer fallback: ${job.generator.fallback_reason}`);
  if (!warnings.length) {
    const line = document.createElement('div');
    line.className = 'warning-line good';
    line.append(icon('check'));
    line.append(textNode(report.recommendation || 'Print check passed. Ready for a slicer.'));
    warningBox.append(line);
  } else {
    for (const message of warnings) {
      const line = document.createElement('div');
      line.className = 'warning-line';
      line.textContent = message;
      warningBox.append(line);
    }
  }
}

function renderOutputs(job) {
  const target = $('#output-list');
  const summary = $('#output-summary');
  if (!target) return;
  target.replaceChildren();
  const outputs = (job.outputs || []).filter((item) => MESH_TYPES.has(String(item.type).toLowerCase()));
  const seen = new Set();
  const unique = [];
  for (const item of outputs) {
    if (!item.name || seen.has(item.name)) continue;
    seen.add(item.name);
    unique.push(item);
  }
  if (!unique.length) {
    summary.textContent = 'No mesh files';
    return;
  }
  const total = unique.reduce((sum, item) => sum + (Number(item.size) || 0), 0);
  summary.textContent = `${unique.length} file${unique.length === 1 ? '' : 's'} · ${formatBytes(total)}`;
  for (const item of unique) {
    const card = document.createElement('a');
    card.className = 'output-card';
    card.href = item.download_url || item.url;
    card.download = String(item.name).split('/').pop();
    card.rel = 'noopener';
    card.title = `Download ${item.label || String(item.type).toUpperCase()} (${formatBytes(item.size)})`;
    const ext = document.createElement('span');
    ext.className = 'output-ext';
    ext.textContent = String(item.type || extOf(item.name) || 'mesh').replace('stl_ascii', 'stl').slice(0, 7);
    const meta = document.createElement('span');
    meta.className = 'output-meta';
    const title = document.createElement('strong');
    title.textContent = item.label || `${String(item.type).toUpperCase()} export`;
    const detail = document.createElement('span');
    detail.textContent = `${formatBytes(item.size)} · download`;
    meta.append(title, detail);
    const arrow = icon('download');
    arrow.classList.add('download-mark');
    card.append(ext, meta, arrow);
    target.append(card);
  }
}

function renderSpatial(job) {
  const status = $('#spatial-state');
  const gallery = $('#spatial-gallery');
  const button = $('#spatial-btn');
  if (!status || !gallery) return;
  const spatial = job.spatial || { status: 'idle' };
  if (state.spatialJobId !== job.id) {
    state.spatialJobId = job.id;
    const options = job.options || {};
    const defaults = state.defaults || {};
    const numberOr = (value, fallback) => (Number.isFinite(Number(value)) ? Number(value) : fallback);
    const width = options.spatial_width || defaults.spatial_width || 900;
    selectValue($('#spatial-width'), width);
    const separation = options.spatial_separation || defaults.spatial_separation || 3.5;
    $('#spatial-separation').value = separation;
    const setCheck = (selector, value) => {
      const input = $(selector);
      if (input) input.checked = value !== false;
    };
    setCheck('#spatial-video', options.spatial_video ?? defaults.spatial_video);
    setCheck('#spatial-photo', options.spatial_photo ?? defaults.spatial_photo);
    setCheck('#spatial-flat', options.spatial_flat ?? defaults.spatial_flat);
    $('#spatial-seconds').value = numberOr(options.spatial_video_seconds ?? defaults.spatial_video_seconds, 2);
    $('#spatial-disparity').value = numberOr(options.spatial_disparity_adjustment ?? defaults.spatial_disparity_adjustment, 2);
    updateRangeLabels();
  }
  status.className = 'spatial-state';
  if (spatial.status === 'running') {
    status.textContent = `${spatial.stage || 'Rendering spatial export'} · ${Math.round(spatial.progress || 0)}%`;
    button.disabled = true;
    button.textContent = 'Rendering spatial export…';
  } else if (spatial.status === 'done') {
    const files = (job.outputs || []).filter((item) => item.group === 'spatial');
    const parts = [];
    if (spatial.video === 'ready') parts.push('MV-HEVC video');
    if (spatial.photo === 'ready') parts.push('HEIC photo');
    if (spatial.flat === 'ready') parts.push('flat stereo pack');
    const warnings = Array.isArray(spatial.warnings) ? spatial.warnings : [];
    status.textContent = `${files.length} spatial files ready${parts.length ? ' · ' + parts.join(' + ') : ''}.${warnings.length ? ' Warnings: ' + warnings.join(' | ') : ''}`;
    status.classList.add(warnings.length ? 'warn' : 'done');
    button.disabled = false;
    button.innerHTML = '<svg class="icon"><use href="#i-image"/></svg> Re-render spatial export';
  } else if (spatial.status === 'error') {
    status.textContent = spatial.error || 'Spatial rendering failed.';
    status.classList.add('err');
    button.disabled = false;
    button.innerHTML = '<svg class="icon"><use href="#i-image"/></svg> Retry spatial export';
  } else {
    status.textContent = 'Apple spatial video (.mov), spatial photo (.heic) and flat fallback pack.';
    button.disabled = false;
    button.innerHTML = '<svg class="icon"><use href="#i-image"/></svg> Render spatial export';
  }
  gallery.replaceChildren();
  if (spatial.status !== 'done') return;
  const previewable = ['png', 'jpg', 'jpeg', 'webp'];
  const galleryTypes = [...previewable, 'heic', 'mpo', 'mov', 'mp4'];
  const files = (job.outputs || []).filter((item) => item.group === 'spatial' && galleryTypes.includes(String(item.type).toLowerCase()));
  for (const item of files) {
    const type = String(item.type).toLowerCase();
    const card = document.createElement('a');
    card.className = 'spatial-thumb';
    card.href = item.url;
    card.target = '_blank';
    card.rel = 'noopener';
    if (previewable.includes(type)) {
      const image = document.createElement('img');
      image.src = item.url;
      image.alt = item.label || 'Spatial view';
      image.loading = 'lazy';
      card.append(image);
    } else {
      const holder = document.createElement('div');
      holder.className = 'spatial-file-art';
      holder.append(icon(type === 'heic' ? 'image' : type === 'mov' || type === 'mp4' ? 'video' : 'image'));
      holder.append(textNode(type.toUpperCase()));
      card.append(holder);
    }
    const footer = document.createElement('span');
    const label = document.createElement('span');
    label.textContent = String(item.label || item.name).split(' · ')[0];
    const download = document.createElement('span');
    download.textContent = 'open ↗';
    footer.append(label, download);
    card.append(footer);
    gallery.append(card);
  }
  const links = [
    ['spatial_manifest.json', 'Spatial metadata (JSON)'],
    ['spatial_verification.json', 'Readback verification (JSON)'],
    ['spatial_diagnostics.json', 'Diagnostics (JSON)'],
  ];
  for (const [suffix, text] of links) {
    const file = (job.outputs || []).find((item) => item.group === 'spatial' && String(item.name).endsWith('/' + suffix));
    if (!file) continue;
    const link = document.createElement('a');
    link.className = 'spatial-manifest';
    link.href = file.download_url || file.url;
    link.textContent = text;
    link.download = suffix;
    gallery.append(link);
  }
}

function renderMedia(job) {
  const block = $('#media-block');
  const strip = $('#frame-strip');
  if (!block || !strip) return;
  const frames = job.media?.frames || [];
  block.hidden = !frames.length;
  strip.replaceChildren();
  if (!frames.length) return;
  for (const frame of frames) {
    const card = document.createElement('a');
    card.className = `frame-item${frame.best ? ' is-best' : ''}`;
    card.href = frame.url;
    card.target = '_blank';
    card.rel = 'noopener';
    const image = document.createElement('img');
    image.src = frame.url;
    image.alt = `Video frame at ${frame.time}s`;
    image.loading = 'lazy';
    const label = document.createElement('span');
    label.textContent = `${Number(frame.time || 0).toFixed(2)}s${frame.best ? ' · best' : ''}`;
    card.append(image, label);
    strip.append(card);
  }
}

function renderLogs(job) {
  const log = $('#job-log');
  if (!log) return;
  const lines = (job.logs || []).map((entry) => {
    const time = entry.time ? new Date(entry.time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '';
    const level = String(entry.level || 'info').toUpperCase();
    return `[${time}] ${level.padEnd(5)} ${entry.message}`;
  });
  log.textContent = lines.join('\n') || 'No log entries yet.';
  log.scrollTop = log.scrollHeight;
  if (job.status === 'error') {
    const details = log.closest('details');
    if (details) details.open = true;
  }
}

function updateStageDims(job) {
  const node = $('#viewer-dims');
  if (!node) return;
  node.textContent = job?.report ? dimsText(job.report) : '';
}

async function loadPreview(job) {
  if (!job?.preview_url) {
    toast('No GLB preview was produced for this job.', 'error');
    return;
  }
  if (!state.viewer) {
    state.viewer = new ModelViewer($('#preview-viewer'), { mode: 'preview' });
    state.viewer.setAutoRotate($('#viewer-rotate')?.classList.contains('is-on') ?? false);
  }
  const token = Symbol('load');
  state.loadToken = token;
  $('#viewer-overlay').hidden = false;
  $('#viewer-overlay-text').textContent = 'Loading model…';
  $('#viewer-overlay').querySelector('.spinner')?.removeAttribute('hidden');
  try {
    await state.viewer.load(`${job.preview_url}?v=${Date.now()}`);
    if (state.loadToken !== token) return;
    state.viewerJobId = job.id;
    $('#viewer-overlay').hidden = true;
    $('#viewer-dims').textContent = dimsText(job.report);
    state.viewer.setWireframe($('#viewer-wireframe')?.classList.contains('is-on') ?? false);
    $('#viewer-toolbar').hidden = false;
  } catch (error) {
    if (state.loadToken !== token) return;
    $('#viewer-overlay').hidden = false;
    $('#viewer-overlay').querySelector('.spinner')?.setAttribute('hidden', '');
    $('#viewer-overlay-text').textContent = `Preview failed: ${error.message}`;
    toast(`Preview failed: ${error.message}`, 'error', 7000);
  }
}

async function refreshJobs() {
  const data = await api('/api/jobs?limit=60');
  state.jobs = data.jobs || [];
  renderLibrary();
  renderVRSelect();
}

async function openJob(jobId, { switchTo = 'studio', vr = false, force = false } = {}) {
  const job = await api(`/api/jobs/${jobId}`);
  if (switchTo) switchTab(switchTo);
  if (vr) {
    await loadVRJob(job, { force });
  } else {
    state.activeJob = job;
    renderJob(job);
    if (job.status === 'done') await loadPreview(job);
    if (job.status === 'queued' || job.status === 'running') startPolling(job.id);
  }
  return job;
}

// ---------------------------------------------------------------------------
// Spatial

async function runSpatial() {
  const job = state.activeJob;
  if (!job || job.status !== 'done') {
    toast('Finish a model before rendering a spatial export.', 'warn');
    return;
  }
  const width = Number($('#spatial-width').value) || 900;
  const separation = Number($('#spatial-separation').value) || 3.5;
  const video = $('#spatial-video')?.checked !== false;
  const photo = $('#spatial-photo')?.checked !== false;
  const flat = $('#spatial-flat')?.checked !== false;
  if (!video && !photo && !flat) {
    toast('Choose at least one spatial output: Apple video, Apple photo or flat stereo pack.', 'warn');
    return;
  }
  const secondsValue = Number($('#spatial-seconds')?.value);
  const seconds = Number.isFinite(secondsValue) ? secondsValue : 2;
  const disparityValue = Number($('#spatial-disparity')?.value);
  const disparity = Number.isFinite(disparityValue) ? disparityValue : 2;
  const button = $('#spatial-btn');
  button.disabled = true;
  button.textContent = 'Starting spatial render…';
  try {
    const updated = await api(`/api/jobs/${job.id}/spatial`, {
      method: 'POST',
      body: { width, separation, video, photo, flat, seconds, fps: 30, disparity_adjustment: disparity },
    });
    state.activeJob = updated;
    renderJob(updated);
    pollSpatial(updated.id);
    toast('Spatial export started.', 'info');
  } catch (error) {
    button.disabled = false;
    button.innerHTML = '<svg class="icon"><use href="#i-image"/></svg> Render spatial export';
    toast(error.message, 'error');
  }
}

function stopSpatialPolling() {
  if (state.spatialTimer) window.clearTimeout(state.spatialTimer);
  state.spatialTimer = null;
  state.spatialToken = null;
}

function pollSpatial(jobId) {
  stopSpatialPolling();
  const token = Symbol('spatial');
  state.spatialToken = token;
  const tick = async () => {
    if (state.spatialToken !== token) return;
    try {
      const job = await api(`/api/jobs/${jobId}`);
      if (state.spatialToken !== token) return;
      state.activeJob = job;
      renderJob(job);
      const status = job.spatial?.status;
      if (status === 'done') {
        stopSpatialPolling();
        const warnings = Array.isArray(job.spatial?.warnings) ? job.spatial.warnings : [];
        toast(warnings.length ? 'Spatial export ready with warnings.' : 'Spatial export ready.', warnings.length ? 'warn' : 'success', 6000);
        refreshJobs().catch(() => {});
        return;
      }
      if (status === 'error') {
        stopSpatialPolling();
        toast(job.spatial?.error || 'Spatial rendering failed.', 'error', 7000);
        return;
      }
      state.spatialTimer = window.setTimeout(tick, 1300);
    } catch (error) {
      if (state.spatialToken !== token) return;
      state.spatialTimer = window.setTimeout(tick, 1800);
    }
  };
  tick();
}

async function exportMore() {
  const job = state.activeJob;
  if (!job || job.status !== 'done') {
    toast('Finish a model before exporting.', 'warn');
    return;
  }
  const formats = collectFormats('#extra-formats');
  if (!formats.length) {
    toast('Choose at least one extra format.', 'warn');
    return;
  }
  const button = $('#add-formats-btn');
  setButtonBusy(button, true, 'Exporting…');
  try {
    const updated = await api(`/api/jobs/${job.id}/export`, { method: 'POST', body: { formats } });
    state.activeJob = updated;
    renderJob(updated);
    toast('Extra formats added to the download list.', 'success');
  } catch (error) {
    toast(error.message, 'error');
  } finally {
    setButtonBusy(button, false);
  }
}

// ---------------------------------------------------------------------------
// Library

function renderLibrary() {
  const grid = $('#library-grid');
  const empty = $('#library-empty');
  const search = ($('#library-search')?.value || '').trim().toLowerCase();
  if (!grid) return;
  grid.replaceChildren();
  const jobs = state.jobs.filter((job) => {
    if (!search) return true;
    return `${job.title || ''} ${job.prompt || ''} ${job.id || ''}`.toLowerCase().includes(search);
  });
  empty.hidden = Boolean(jobs.length);
  grid.hidden = !jobs.length;
  for (const job of jobs) {
    const card = document.createElement('article');
    card.className = 'library-card';
    const thumb = document.createElement('div');
    thumb.className = 'library-thumb';
    if (job.thumbnail_url) {
      const image = document.createElement('img');
      image.src = job.thumbnail_url;
      image.alt = '';
      image.loading = 'lazy';
      thumb.append(image);
    } else {
      const placeholder = document.createElement('div');
      placeholder.className = 'library-placeholder';
      placeholder.append(icon(job.status === 'error' ? 'x' : 'cube'));
      thumb.append(placeholder);
    }
    const badge = document.createElement('span');
    badge.className = `library-status ${job.status}`;
    badge.textContent = job.status === 'done' ? 'ready' : job.status;
    thumb.append(badge);

    const body = document.createElement('div');
    body.className = 'library-body';
    const title = document.createElement('h3');
    title.textContent = job.title || 'Untitled object';
    title.title = title.textContent;
    const meta = document.createElement('p');
    const details = [modeLabel(job), formatDate(job.created_at)];
    if (job.report) details.splice(1, 0, dimsText(job.report));
    meta.textContent = details.filter(Boolean).join(' · ');
    const actions = document.createElement('div');
    actions.className = 'library-actions';
    const open = document.createElement('button');
    open.type = 'button';
    open.className = 'ghost';
    open.textContent = job.status === 'done' ? 'Open' : 'View';
    open.title = job.status === 'done' ? `Open ${job.title || 'this object'} in Studio` : `View ${job.title || 'this object'}`;
    open.addEventListener('click', () => {
      openJob(job.id, { switchTo: 'studio' }).catch((error) => toast(error.message, 'error'));
    });
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'icon-btn';
    remove.title = 'Delete this object';
    remove.setAttribute('aria-label', 'Delete this object');
    remove.append(icon('trash'));
    remove.disabled = job.status === 'running' || job.status === 'queued';
    remove.addEventListener('click', () => deleteJob(job));
    actions.append(open, remove);
    body.append(title, meta, actions);
    card.append(thumb, body);
    grid.append(card);
  }
}

async function deleteJob(job) {
  if (!window.confirm(`Delete “${job.title || 'this object'}” and all of its files? This cannot be undone.`)) return;
  try {
    await api(`/api/jobs/${job.id}`, { method: 'DELETE' });
    if (state.activeJob?.id === job.id) {
      state.activeJob = null;
      state.viewer?.clear();
      state.viewerJobId = null;
      $('#job-view').hidden = true;
      $('#empty-stage').hidden = false;
      $('#stage-title').textContent = 'Nothing forged yet';
      $('#viewer-toolbar').hidden = true;
    }
    if (state.vrJob?.id === job.id) {
      state.vrJob = null;
      state.vrJobId = null;
      state.vrViewer?.clear();
      $('#vr-empty').hidden = false;
    }
    toast('Object deleted.', 'success');
    await refreshJobs();
  } catch (error) {
    toast(error.message, 'error');
  }
}

// ---------------------------------------------------------------------------
// Import / convert

async function convert(event) {
  event.preventDefault();
  if (!state.convertFile) {
    toast('Choose an STL, OBJ, PLY, GLB, 3MF, USD, DAE, FBX or BLEND file first.', 'warn');
    return;
  }
  if (kindOf(state.convertFile) !== 'mesh') {
    toast('That file is not a recognized 3D mesh.', 'error');
    return;
  }
  const formats = collectFormats('#convert-formats');
  if (!formats.length) {
    toast('Choose at least one output format.', 'warn');
    return;
  }
  const options = {
    formats,
    repair: $('#convert-repair').checked,
    resize: $('#convert-resize').checked,
    max_mm: Number($('#convert-max-mm').value) || 120,
    quality: 'standard',
  };
  const form = new FormData();
  form.append('prompt', '');
  form.append('mode', 'import');
  form.append('options', JSON.stringify(options));
  form.append('files', state.convertFile, state.convertFile.name);
  const button = $('#convert-btn');
  setButtonBusy(button, true, 'Converting…');
  try {
    const job = await api('/api/jobs', { method: 'POST', body: form });
    state.activeJob = job;
    state.convertFile = null;
    renderConvertFile();
    clearStageForNewJob();
    renderJob(job);
    switchTab('studio');
    setSubmitting(true);
    startPolling(job.id);
    setButtonBusy(button, false);
    toast('Conversion queued.', 'info');
    if (window.innerWidth < 980) $('#stage-panel').scrollIntoView({ behavior: 'smooth', block: 'start' });
  } catch (error) {
    setButtonBusy(button, false);
    toast(error.message, 'error', 7000);
  }
}

// ---------------------------------------------------------------------------
// VR studio and headset

function ensureVRViewer() {
  if (state.vrViewer) return state.vrViewer;
  const container = $('#vr-viewer');
  if (!container) return null;
  state.vrViewer = new ModelViewer(container, { mode: 'vr' });
  const renderer = state.vrViewer.getRenderer();
  const slot = $('#vr-enter-slot');
  try {
    const button = VRButton.createButton(renderer);
    button.id = 'VRButton';
    slot.replaceChildren(button);
  } catch (error) {
    slot.textContent = 'WebXR unavailable';
  }
  state.vrViewer.setUserScale(Number($('#vr-scale').value) || 100);
  return state.vrViewer;
}

function enterVRStudio() {
  ensureVRViewer();
  renderVRSelect();
  refreshHeadset().catch(() => {});
  updateHeadsetLink();
  const current = state.activeJob;
  if (current?.status === 'done' && state.vrJobId !== current.id && !state.vrJob) {
    loadVRJob(current).catch((error) => toast(error.message, 'error'));
  } else if (state.vrJob && state.vrJobId !== state.vrJob.id) {
    loadVRJob(state.vrJob).catch((error) => toast(error.message, 'error'));
  }
}

function renderVRSelect() {
  const select = $('#vr-job-select');
  if (!select) return;
  const previous = select.value;
  const done = state.jobs.filter((job) => job.status === 'done');
  select.replaceChildren();
  const placeholder = document.createElement('option');
  placeholder.value = '';
  placeholder.textContent = done.length ? 'Choose a ready object…' : 'No finished objects yet';
  select.append(placeholder);
  for (const job of done) {
    const option = document.createElement('option');
    option.value = job.id;
    option.textContent = job.title || `Object ${job.id}`;
    select.append(option);
  }
  select.disabled = !done.length;
  const wanted = state.vrJob?.id || previous;
  if (wanted && done.some((job) => job.id === wanted)) select.value = wanted;
}

async function loadVRJob(job, { force = false } = {}) {
  if (!job) return;
  const viewer = ensureVRViewer();
  if (!viewer) return;
  state.vrJob = job;
  renderVRSelect();
  const select = $('#vr-job-select');
  if (select) select.value = job.id;
  updateHeadsetLink();
  if (!force && state.vrJobId === job.id) {
    $('#vr-empty').hidden = true;
    return;
  }
  if (!job.preview_url) {
    $('#vr-empty').hidden = false;
    $('#vr-empty').textContent = 'This object has no WebGL preview.';
    return;
  }
  $('#vr-empty').hidden = false;
  $('#vr-empty').replaceChildren(icon('cube', 'icon big'), textNode('Loading model…'));
  try {
    await viewer.load(`${job.preview_url}?v=${Date.now()}`);
    state.vrJobId = job.id;
    viewer.setUserScale(Number($('#vr-scale').value) || 100);
    viewer.resetView();
    $('#vr-empty').hidden = true;
    $('#vr-overlay-note').textContent = 'Drag to orbit · in a headset, point and press trigger to grab';
  } catch (error) {
    $('#vr-empty').hidden = false;
    $('#vr-empty').replaceChildren(icon('x', 'icon big'), textNode(`Could not load the model: ${error.message}`));
    toast(error.message, 'error');
  }
}

function headsetBaseUrl() {
  return (
    state.headset?.https_url ||
    state.headset?.lan_url ||
    state.headset?.local_url ||
    window.location.origin
  ).replace(/\/$/, '');
}

function buildShareLink() {
  const base = headsetBaseUrl();
  const params = new URLSearchParams();
  if (state.vrJob?.id) params.set('job', state.vrJob.id);
  if (state.headset?.access_token) params.set('token', state.headset.access_token);
  const query = params.toString();
  return `${base}/${query ? `?${query}` : ''}#vr`;
}

function updateHeadsetLink() {
  const link = buildShareLink();
  const field = $('#vr-link');
  if (field) field.value = link;
  const wrap = $('#vr-qr-wrap');
  const qr = $('#vr-qr');
  const secure = Boolean(state.headset?.https_url);
  if (wrap) wrap.hidden = !secure;
  if (secure && qr) qr.src = `/api/qr?data=${encodeURIComponent(link)}`;
  const note = $('#vr-headset-note');
  if (note) {
    if (secure) note.textContent = 'Temporary view-only tunnel. The link includes a session token, so treat it as a secret; generate and export on the computer. Stop the tunnel when finished.';
    else if (state.headset && !state.headset.cloudflared_available) note.textContent = 'cloudflared is not installed, so headset access over HTTPS is unavailable. Local WebXR still works on this computer.';
    else note.textContent = 'On this computer, the VR button works at the local address. For a standalone headset, start the secure tunnel.';
  }
}

async function refreshHeadset() {
  try {
    const headset = await api('/api/headset');
    state.headset = headset;
    const status = $('#vr-headset-state');
    if (status) {
      status.classList.remove('ok', 'err');
      if (headset.tunnel_running && headset.https_url) {
        status.textContent = 'Tokenized view-only tunnel live. Scan the code or copy the link.';
        status.classList.add('ok');
      } else if (!headset.cloudflared_available) {
        status.textContent = 'No tunnel. cloudflared is not installed on this computer.';
        status.classList.add('err');
      } else {
        status.textContent = 'No tunnel running. Local WebXR is available on this computer.';
      }
    }
    const start = $('#vr-tunnel-btn');
    const stop = $('#vr-tunnel-stop');
    if (start) {
      start.hidden = Boolean(headset.tunnel_running);
      start.disabled = !headset.cloudflared_available;
      start.textContent = 'Start tokenized tunnel';
    }
    if (stop) stop.hidden = !headset.tunnel_running;
    if (!state.vrJob && headset.https_url) {
      // Keep the generic VR link, but show that the tunnel is ready.
    }
    updateHeadsetLink();
  } catch (error) {
    const status = $('#vr-headset-state');
    if (status) {
      status.textContent = `Headset status unavailable: ${error.message}`;
      status.className = 'headset-state err';
    }
  }
}

async function startTunnel() {
  const button = $('#vr-tunnel-btn');
  setButtonBusy(button, true, 'Starting tunnel…');
  try {
    const headset = await api('/api/headset/tunnel', { method: 'POST' });
    state.headset = headset;
    await refreshHeadset();
    toast('Tokenized view-only tunnel ready. Scan the code on your headset.', 'success');
  } catch (error) {
    toast(error.message, 'error', 8000);
    const status = $('#vr-headset-state');
    if (status) {
      status.textContent = error.message;
      status.className = 'headset-state err';
    }
  } finally {
    setButtonBusy(button, false);
  }
}

async function stopTunnel() {
  const button = $('#vr-tunnel-stop');
  setButtonBusy(button, true, 'Stopping…');
  try {
    const headset = await api('/api/headset/tunnel', { method: 'DELETE' });
    state.headset = headset;
    await refreshHeadset();
    toast('Tunnel stopped.', 'success');
  } catch (error) {
    toast(error.message, 'error');
  } finally {
    setButtonBusy(button, false);
  }
}

async function copyHeadsetLink() {
  const link = buildShareLink();
  try {
    await navigator.clipboard.writeText(link);
    toast('Headset link copied.', 'success');
  } catch {
    const field = $('#vr-link');
    field?.select();
    try {
      document.execCommand('copy');
      toast('Headset link copied.', 'success');
    } catch {
      toast('Copy failed; select the link manually.', 'warn');
    }
  }
}

// ---------------------------------------------------------------------------
// Initial load

async function openInitial() {
  const params = new URLSearchParams(window.location.search);
  const requestedJob = params.get('job');
  const hash = window.location.hash.replace('#', '');
  if (requestedJob) {
    switchTab('vr', { updateHash: false });
    try {
      await openJob(requestedJob, { switchTo: null, vr: true, force: true });
    } catch (error) {
      toast(`That shared object could not be opened: ${error.message}`, 'error');
    }
    return;
  }
  if (hash && TAB_META[hash]) switchTab(hash, { updateHash: false });
  const running = state.jobs.find((job) => job.status === 'running' || job.status === 'queued');
  if (running) {
    try {
      await openJob(running.id, { switchTo: null });
      return;
    } catch {
      // Fall through to the most recent finished object.
    }
  }
  const latestDone = state.jobs.find((job) => job.status === 'done');
  if (latestDone) {
    try {
      await openJob(latestDone.id, { switchTo: null });
      if (state.activeTab === 'vr' && state.activeJob?.status === 'done') {
        await loadVRJob(state.activeJob);
      }
    } catch {
      // Leave the stage empty if the record cannot be read.
    }
  }
}

// ---------------------------------------------------------------------------
// Bind everything

function bindStudio() {
  bindDropzone($('#dropzone'), $('#file-input'), addStudioFiles);
  $('#forge-form').addEventListener('submit', forge);
  $('#voice-btn').addEventListener('click', toggleVoice);
  $('#describe-btn').addEventListener('click', describeSelectedFile);
  for (const id of ['#relief-depth', '#base-thickness', '#smooth', '#spatial-separation', '#spatial-seconds', '#spatial-disparity', '#vr-scale']) {
    $(id)?.addEventListener('input', updateRangeLabels);
  }
  $('#viewer-reset').addEventListener('click', () => state.viewer?.resetView());
  $('#viewer-rotate').addEventListener('click', () => {
    const button = $('#viewer-rotate');
    const on = !button.classList.contains('is-on');
    button.classList.toggle('is-on', on);
    state.viewer?.setAutoRotate(on);
  });
  $('#viewer-wireframe').addEventListener('click', () => {
    const button = $('#viewer-wireframe');
    const on = !button.classList.contains('is-on');
    button.classList.toggle('is-on', on);
    state.viewer?.setWireframe(on);
  });
  $('#viewer-expand').addEventListener('click', () => {
    const shell = $('#viewer-shell');
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    else shell.requestFullscreen?.().catch(() => toast('Fullscreen is not available here.', 'warn'));
  });
  $('#quick-vr').addEventListener('click', () => {
    if (!state.activeJob || state.activeJob.status !== 'done') {
      toast('Finish an object before stepping into VR.', 'warn');
      return;
    }
    switchTab('vr');
    loadVRJob(state.activeJob).catch((error) => toast(error.message, 'error'));
  });
  $('#quick-spatial').addEventListener('click', () => {
    const spatial = state.activeJob?.spatial?.status;
    if (spatial === 'done' || spatial === 'running') {
      $('#spatial-block').scrollIntoView({ behavior: 'smooth', block: 'center' });
    } else {
      runSpatial();
    }
  });
  $('#quick-export').addEventListener('click', () => {
    const details = $('#extra-export');
    details.open = true;
    details.scrollIntoView({ behavior: 'smooth', block: 'center' });
    details.querySelector('input')?.focus();
  });
  $('#spatial-btn').addEventListener('click', runSpatial);
  $('#add-formats-btn').addEventListener('click', exportMore);
  $('#extra-export').addEventListener('toggle', () => {
    if ($('#extra-export').open) renderExtraFormats(state.activeJob);
  });
  document.addEventListener('keydown', (event) => {
    if ((event.metaKey || event.ctrlKey) && event.key === 'Enter' && state.activeTab === 'studio') {
      event.preventDefault();
      if (!state.submitting) $('#forge-form').requestSubmit();
    }
  });
}

function bindConvert() {
  bindDropzone($('#convert-dropzone'), $('#convert-file-input'), (files) => {
    const file = [...files][0];
    if (!file) return;
    state.convertFile = file;
    renderConvertFile();
  });
  $('#convert-form').addEventListener('submit', convert);
}

function bindLibrary() {
  $('#library-search').addEventListener('input', renderLibrary);
  $('#library-refresh').addEventListener('click', () => refreshJobs().catch((error) => toast(error.message, 'error')));
}

function bindVR() {
  $('#vr-job-select').addEventListener('change', async (event) => {
    const id = event.target.value;
    if (!id) {
      state.vrJob = null;
      state.vrViewer?.clear();
      state.vrJobId = null;
      $('#vr-empty').hidden = false;
      updateHeadsetLink();
      return;
    }
    try {
      const job = await api(`/api/jobs/${id}`);
      await loadVRJob(job);
    } catch (error) {
      toast(error.message, 'error');
    }
  });
  $('#vr-reset').addEventListener('click', () => {
    $('#vr-scale').value = 100;
    updateRangeLabels();
    state.vrViewer?.setUserScale(100);
    state.vrViewer?.resetView();
    state.vrViewer?.resetTransform();
  });
  $('#vr-scale').addEventListener('input', () => {
    updateRangeLabels();
    state.vrViewer?.setUserScale(Number($('#vr-scale').value));
  });
  $('#vr-tunnel-btn').addEventListener('click', startTunnel);
  $('#vr-tunnel-stop').addEventListener('click', stopTunnel);
  $('#vr-copy').addEventListener('click', copyHeadsetLink);
}

function bindHelp() {
  const dialog = $('#help-dialog');
  const open = () => {
    if (!dialog.open) dialog.showModal();
  };
  $('#help-btn').addEventListener('click', open);
  $('#help-dialog').addEventListener('close', () => $('#help-btn')?.focus());
  $('#help-close').addEventListener('click', () => dialog.close());
  $('#help-done').addEventListener('click', () => dialog.close());
  dialog.addEventListener('click', (event) => {
    if (event.target === dialog) dialog.close();
  });
  document.addEventListener('keydown', (event) => {
    const tag = document.activeElement?.tagName;
    const typing = ['INPUT', 'TEXTAREA', 'SELECT'].includes(tag) || document.activeElement?.isContentEditable;
    if (event.key === '?' && !typing) {
      event.preventDefault();
      open();
    }
    if (event.key === 'Escape' && dialog.open) dialog.close();
  });
}

function bindSettings() {
  $('#settings-form').addEventListener('submit', saveSettings);
}

// ---------------------------------------------------------------------------
// Tooltips: every interactive element shows a short hint on hover.

const INTERACTIVE_SELECTOR = 'button, a, input, select, textarea, summary';

/** Derive a readable hover hint for one control. */
function tooltipFor(element) {
  if (element.dataset.tooltip) return element.dataset.tooltip;
  const aria = element.getAttribute('aria-label');
  if (aria) return aria;
  const tag = element.tagName;
  if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') {
    if (element.id) {
      const label = document.querySelector(`label[for="${CSS.escape(element.id)}"]`);
      if (label) return label.textContent.trim().replace(/\s+/g, ' ');
    }
    if (element.placeholder) return element.placeholder;
    if (element.type === 'checkbox') return 'Toggle this option';
  }
  const text = (element.textContent || '').trim().replace(/\s+/g, ' ');
  if (text) return text.slice(0, 140);
  return element.id ? element.id.replace(/[-_]/g, ' ') : '';
}

/** Add missing title attributes to controls inside `root` (inclusive). */
function applyTooltips(root = document.body) {
  if (!root || root.nodeType !== 1) return;
  if (root.matches?.(INTERACTIVE_SELECTOR) && !root.title) {
    const tip = tooltipFor(root);
    if (tip) root.title = tip;
  }
  root.querySelectorAll?.(INTERACTIVE_SELECTOR).forEach((element) => {
    if (!element.title) {
      const tip = tooltipFor(element);
      if (tip) element.title = tip;
    }
  });
}

/** Watch the page so controls created by scripts also get hover hints. */
function observeTooltips() {
  applyTooltips();
  const observer = new MutationObserver((mutations) => {
    for (const mutation of mutations) {
      mutation.addedNodes.forEach((node) => applyTooltips(node));
    }
  });
  observer.observe(document.body, { childList: true, subtree: true });
}

async function boot() {
  bindNavigation();
  bindStudio();
  bindConvert();
  bindLibrary();
  bindVR();
  bindHelp();
  bindSettings();
  bindInstall();
  observeTooltips();
  registerAppShell();
  bindPrompt();
  updateRangeLabels();
  renderSelectedFiles();
  renderFormatChoices();
  updateEngineUI();
  try {
    await loadState();
  } catch (error) {
    setEngineState('error', 'Engine unreachable');
    toast(`Could not reach the 3DAI engine: ${error.message}`, 'error', 8000);
  }
  refreshHeadset().catch(() => {});
  window.setInterval(() => {
    if (state.activeTab === 'library') refreshJobs().catch(() => {});
  }, 30000);
}

boot();

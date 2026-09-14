// ==UserScript==
// @name         Bitrix Card Snapshot (Stage 1, read-only)
// @namespace    bitrix-card-fill
// @version      1.1.0
// @description  Snapshots the Bitrix admin product card form as JSON (read-only). Stage 2: can send the snapshot to the local echo bridge over WebSocket and log the reply. Never modifies DOM fields, never saves, never sends data anywhere except the configured local bridge on demand.
// @match        *://*/bitrix/admin/iblock_element_edit.php*
// @match        file:///*.htm*
// @match        file:///*.html*
// @grant        unsafeWindow
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_registerMenuCommand
// @run-at       document-idle
// ==/UserScript==
//
// Stage-1 test mode: the file:// @match lines above exist only so the script
// can be verified on a locally saved copy of a real card page
// (materials/card-edit-page-examples/AS-1050/*.htm opened via file://).
// On file:// pages the runtime allowlist check is bypassed with a
// "test mode (local file)" console note. No admin domain string may ever
// appear in this file (project Decision #4).

(function () {
  'use strict';

  var MARKER = '[bitrix-card-fill]';
  var ALLOWLIST_KEY = 'adminDomains';
  // Stage 2 echo-test settings (per-install GM storage, never committed).
  var BRIDGE_URL_KEY = 'bridgeWsUrl';
  var BRIDGE_TOKEN_KEY = 'bridgeToken';
  var BRIDGE_DEFAULT_URL = 'ws://127.0.0.1:8765/';
  var BRIDGE_TIMEOUT_MS = 10000;

  // Config: which fields are "locked" (flagged, never auto-filled later).
  // Extend by adding { namePattern } and/or { labelPattern } entries.
  // ARTICLE and BARCODE have no fixed input names on this site (they are
  // props with Russian labels), so they are matched by label text.
  var LOCKED_FIELDS = [
    { namePattern: /^NAME$/ },
    { namePattern: /^CODE$/ },
    { labelPattern: /артикул/i },
    { labelPattern: /штрих[-\s]?код|штрихкод|barcode/i },
    { namePattern: /^CML2_BAR_CODE$/ },
    { namePattern: /^CAT_BASE_QUANTITY$/ },
    { labelPattern: /^\s*(остаток|количество)/i }
  ];

  // Hidden inputs that ARE real snapshot fields (everything else hidden
  // is skipped: sessid, N-twins of checkboxes, BX internals, ...).
  var HIDDEN_FIELD_NAMES = ['PREVIEW_TEXT', 'DETAIL_PICTURE', 'PREVIEW_PICTURE'];

  function log() {
    var args = [MARKER].concat(Array.prototype.slice.call(arguments));
    console.log.apply(console, args);
  }

  function warn() {
    var args = [MARKER].concat(Array.prototype.slice.call(arguments));
    console.warn.apply(console, args);
  }

  function getStored(key, def) {
    try {
      if (typeof GM_getValue === 'function') { return GM_getValue(key, def); }
    } catch (e) { /* Tampermonkey API unavailable (e.g. plain page context) */ }
    try {
      var raw = window.localStorage.getItem('bitrix-card-fill:' + key);
      return raw === null ? def : JSON.parse(raw);
    } catch (e) { return def; }
  }

  function setStored(key, value) {
    try {
      if (typeof GM_setValue === 'function') { GM_setValue(key, value); return; }
    } catch (e) { /* fall through to localStorage */ }
    try { window.localStorage.setItem('bitrix-card-fill:' + key, JSON.stringify(value)); } catch (e) {}
  }

  function isInAllowlist(host, list) {
    if (!Array.isArray(list)) { return false; }
    var h = String(host || '').toLowerCase();
    return list.some(function (d) { return String(d || '').toLowerCase() === h; });
  }

  function registerMenuCommand() {
    try {
      if (typeof GM_registerMenuCommand !== 'function') { return; }
      GM_registerMenuCommand('Add current domain to allowlist', function () {
        var host = window.location.hostname;
        if (!host || window.location.protocol === 'file:') {
          log('test mode: no domain to add (local file).');
          return;
        }
        var list = getStored(ALLOWLIST_KEY, []);
        if (!Array.isArray(list)) { list = []; }
        if (!isInAllowlist(host, list)) {
          list.push(host);
          setStored(ALLOWLIST_KEY, list);
        }
        log('domain added to allowlist:', host, 'Reload the page to run the snapshot.');
      });
      GM_registerMenuCommand('Set bridge URL and token (echo test)', function () {
        var curUrl = getStored(BRIDGE_URL_KEY, BRIDGE_DEFAULT_URL);
        var url = prompt('Bridge WebSocket URL:', curUrl || BRIDGE_DEFAULT_URL);
        if (url === null) { return; } // cancelled
        var curToken = getStored(BRIDGE_TOKEN_KEY, '');
        var token = prompt('Bridge token (from the .env file, BRIDGE_TOKEN):', curToken || '');
        if (token === null) { return; } // cancelled
        setStored(BRIDGE_URL_KEY, String(url).trim() || BRIDGE_DEFAULT_URL);
        setStored(BRIDGE_TOKEN_KEY, String(token));
        log('bridge settings saved (per-install storage, never committed).');
      });
      GM_registerMenuCommand('Send snapshot to bridge (echo test)', function () {
        sendSnapshotToBridge();
      });
    } catch (e) { /* menu command is nice-to-have only */ }
  }

  function isTestMode() {
    return window.location.protocol === 'file:';
  }

  function checkAccess() {
    // Returns { ok: boolean, mode: 'admin'|'test' }.
    if (isTestMode()) { return { ok: true, mode: 'test' }; }
    var list = getStored(ALLOWLIST_KEY, []);
    if (isInAllowlist(window.location.hostname, list)) { return { ok: true, mode: 'admin' }; }
    warn(
      'domain "' + window.location.hostname + '" is not in the allowlist, snapshot skipped. ' +
      'To enable: open the Tampermonkey dashboard for this script, find script storage, ' +
      'and set key "' + ALLOWLIST_KEY + '" (GM_setValue) to a JSON array of admin domains, e.g. ["admin.example.com"]. ' +
      'Or run the menu command "Add current domain to allowlist".'
    );
    return { ok: false, mode: 'admin' };
  }

  function queryParam(name) {
    try {
      var v = new URLSearchParams(window.location.search).get(name);
      return v === null || v === '' ? null : v;
    } catch (e) { return null; }
  }

  function hiddenValue(name) {
    var el = document.querySelector('input[type="hidden"][name="' + name + '"]');
    return el ? (el.value === '' ? null : el.value) : null;
  }

  function cssEscape(s) {
    if (typeof CSS !== 'undefined' && typeof CSS.escape === 'function') { return CSS.escape(s); }
    return String(s).replace(/["\\]/g, '\\$&');
  }

  // Selector built on name/id attributes ONLY — never cosmetic classes.
  function buildSelector(el) {
    var name = el.getAttribute('name');
    if (name) {
      var tag = (el.tagName || 'input').toLowerCase();
      return tag + '[name="' + cssEscape(name) + '"]';
    }
    if (el.id) { return '#' + cssEscape(el.id); }
    return (el.tagName || '?').toLowerCase();
  }

  function isTemplateNode(el) {
    var name = el.getAttribute('name') || '';
    if (name.indexOf('--NAME--') !== -1 || name.indexOf('#IND#') !== -1) { return true; }
    var node = el;
    while (node && node !== document.body) {
      if (node.id && node.id.indexOf('grain_table_row_template_') === 0) { return true; }
      node = node.parentElement;
    }
    return false;
  }

  // Innermost TR that looks like a Bitrix field row (>= 2 cells):
  // prop inputs often sit in inner single-cell tables nested inside the
  // real row, so the innermost TR alone is not the label row; scanning
  // outward stops at the field row without overshooting into page layout.
  function fieldRow(el) {
    var fallback = null;
    var node = el;
    while (node && node !== document.body) {
      if (node.tagName === 'TR') {
        if (!fallback) { fallback = node; }
        var cells = node.querySelectorAll(':scope > td');
        if (cells.length >= 2) { return node; }
      }
      node = node.parentElement;
    }
    return fallback;
  }

  function rowLabel(el) {
    var row = fieldRow(el);
    if (row) {
      var cells = row.querySelectorAll(':scope > td');
      if (cells.length < 2) { cells = row.querySelectorAll('td'); }
      if (cells.length >= 2) {
        // First cell of the row is the label cell on Bitrix admin forms.
        var t = (cells[0].textContent || '').replace(/\s+/g, ' ').trim();
        if (t) { return t; }
      }
    }
    if (el.id) {
      var lab = document.querySelector('label[for="' + cssEscape(el.id) + '"]');
      if (lab && lab.textContent.trim()) { return lab.textContent.replace(/\s+/g, ' ').trim(); }
    }
    return '';
  }

  function hasSearchPopup(el) {
    var row = fieldRow(el);
    var scope = row || (el.parentElement || document);
    var btns = scope.querySelectorAll('input[type="button"]');
    for (var i = 0; i < btns.length; i++) {
      if (btns[i].value === '...') { return true; }
    }
    return false;
  }

  function tabNameFor(el) {
    var node = el;
    while (node && node !== document.body) {
      if (node.id && /^(edit\d+|cedit\d+|seo_adv_seo_adv)$/.test(node.id)) {
        var tabBtn = document.querySelector('#tab_cont_' + node.id);
        if (tabBtn && tabBtn.textContent.trim()) {
          return tabBtn.textContent.replace(/\s+/g, ' ').trim();
        }
        return node.id;
      }
      node = node.parentElement;
    }
    return null;
  }

  function isLocked(name, label) {
    for (var i = 0; i < LOCKED_FIELDS.length; i++) {
      var rule = LOCKED_FIELDS[i];
      if (rule.namePattern && rule.namePattern.test(name || '')) { return true; }
      if (rule.labelPattern && rule.labelPattern.test(label || '')) { return true; }
    }
    return false;
  }

  function selectInfo(sel) {
    var options = [];
    var selected = [];
    var opts = sel.querySelectorAll('option');
    for (var i = 0; i < opts.length; i++) {
      options.push({ value: opts[i].value, text: (opts[i].textContent || '').trim() });
      if (opts[i].selected) { selected.push(opts[i].value); }
    }
    return { options: options, selected: selected };
  }

  function snapshot() {
    var form = document.querySelector('form[name^="form_element_"]') || document;

    var cardId = queryParam('ID') || hiddenValue('ID');
    if (!cardId) {
      var idInput = document.querySelector('input[name="ID"]');
      cardId = (idInput && idInput.value) || null;
    }
    var iblockId = queryParam('IBLOCK_ID') || hiddenValue('IBLOCK_ID');
    if (!iblockId) {
      var m = (form.getAttribute && form.getAttribute('name')) || '';
      var mm = m.match(/form_element_(\d+)_form/);
      if (mm) { iblockId = mm[1]; }
    }

    // Category hint: breadcrumb chain + selected sections.
    var crumbs = [];
    var crumbEls = document.querySelectorAll('.adm-navchain-item-text, .adm-navchain-item');
    for (var c = 0; c < crumbEls.length; c++) {
      var t = (crumbEls[c].textContent || '').replace(/\s+/g, ' ').trim();
      if (t && crumbs.indexOf(t) === -1) { crumbs.push(t); }
    }
    var sections = [];
    var sectionSel = document.querySelector('select[name="IBLOCK_SECTION[]"]');
    if (sectionSel) {
      var sopts = sectionSel.querySelectorAll('option');
      for (var s = 0; s < sopts.length; s++) {
        if (sopts[s].selected && sopts[s].value !== '0') {
          sections.push({ value: sopts[s].value, text: (sopts[s].textContent || '').trim() });
        }
      }
    }

    var fields = [];
    var seenCheckbox = {};

    var els = form.querySelectorAll('input, select, textarea');
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      var name = el.getAttribute('name') || '';
      var tag = el.tagName.toLowerCase();
      if (!name) { continue; }
      if (isTemplateNode(el)) { continue; }
      if (name === 'bxu_files[]') { continue; } // upload control, not the value carrier
      if (tag === 'input' && (el.type === 'button' || el.type === 'submit' || el.type === 'reset' || el.type === 'image')) { continue; }

      // Bitrix checkbox pairs: hidden "N" twin + checkbox "Y" with the same
      // name. Emit ONE logical entry per name, value = checked boolean.
      if (tag === 'input' && el.type === 'hidden' && HIDDEN_FIELD_NAMES.indexOf(name) === -1) {
        var twin = form.querySelector('input[type="checkbox"][name="' + cssEscape(name) + '"]');
        if (twin) { continue; }
        continue; // any other hidden input is not a snapshot field
      }
      if (tag === 'input' && el.type === 'checkbox') {
        if (seenCheckbox[name]) { continue; }
        seenCheckbox[name] = true;
        var boxes = form.querySelectorAll('input[type="checkbox"][name="' + cssEscape(name) + '"]');
        var checkedValues = [];
        for (var b = 0; b < boxes.length; b++) {
          if (boxes[b].checked) { checkedValues.push(boxes[b].value); }
        }
        var label = rowLabel(el);
        fields.push({
          label: label,
          field_id: name,
          selector: buildSelector(el),
          type: boxes.length > 1 ? 'checkbox-group' : 'checkbox',
          options: null,
          value: boxes.length > 1 ? checkedValues : (boxes[0] ? boxes[0].checked : false),
          locked: isLocked(name, label),
          tab: tabNameFor(el)
        });
        continue;
      }

      var label2 = rowLabel(el);
      var entry = {
        label: label2,
        field_id: name,
        selector: buildSelector(el),
        type: null,
        options: null,
        value: null,
        locked: isLocked(name, label2),
        tab: tabNameFor(el)
      };

      if (tag === 'select') {
        var info = selectInfo(el);
        entry.type = el.multiple ? 'select-multiple' : 'select';
        entry.options = info.options;
        entry.value = el.multiple ? info.selected : el.value;
      } else if (tag === 'textarea') {
        entry.type = 'textarea';
        entry.value = el.value;
      } else if (el.type === 'hidden') {
        // One of HIDDEN_FIELD_NAMES (checked above): PREVIEW_TEXT is a
        // hidden-only input; DETAIL_PICTURE/PREVIEW_PICTURE value carriers.
        entry.type = (name === 'DETAIL_PICTURE' || name === 'PREVIEW_PICTURE') ? 'file' : 'hidden';
        entry.value = el.value;
      } else if (el.type === 'file') {
        entry.type = 'file';
        entry.value = el.value;
      } else if (el.type === 'radio') {
        entry.type = 'radio';
        entry.value = el.checked ? el.value : null;
      } else {
        entry.type = 'text';
        entry.value = el.value;
        if (hasSearchPopup(el)) { entry.note = 'linked/search (popup "..." button sibling)'; }
      }
      fields.push(entry);
    }

    // PROTOCOL FIX fallback: DETAIL_PICTURE / PREVIEW_PICTURE value carriers
    // are rendered client-side by BX.UI.FileInput, so on a saved (static)
    // page copy they may be absent from the DOM. If the picture rows exist
    // but no carrier was captured, still emit the field entries (empty).
    ['DETAIL_PICTURE', 'PREVIEW_PICTURE'].forEach(function (picName) {
      var already = fields.some(function (f) { return f.field_id === picName; });
      if (already) { return; }
      var row = document.getElementById('tr_' + picName);
      if (!row) { return; }
      var labelCell = row.querySelector('td');
      fields.push({
        label: labelCell ? (labelCell.textContent || '').replace(/\s+/g, ' ').trim() : picName,
        field_id: picName,
        selector: 'input[name="' + picName + '"]',
        type: 'file',
        options: null,
        value: '',
        locked: false,
        tab: tabNameFor(row),
        note: 'widget not rendered in DOM (saved copy); live page carries the value in a hidden input'
      });
    });

    return {
      card_id: cardId,
      iblock_id: iblockId,
      category_hint: {
        breadcrumb: crumbs,
        sections: sections
      },
      fields: fields
    };
  }

  // ---- Stage 2 echo test (additive: snapshot logic above is untouched) ----
  // Read-only roundtrip: sends the snapshot JSON to the local bridge and
  // logs the echo reply. Writes nothing to page fields; the toast below is
  // a transient overlay only (auto-removed, no Save, no field edits).

  function toast(text, isError) {
    try {
      var box = document.createElement('div');
      box.textContent = MARKER + ' ' + text;
      box.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:2147483647;' +
        'max-width:420px;padding:10px 14px;font:13px sans-serif;color:#fff;' +
        'background:' + (isError ? '#a4262c' : '#2e7d32') + ';border-radius:8px;' +
        'box-shadow:0 2px 10px rgba(0,0,0,.4);opacity:.96;';
      document.body.appendChild(box);
      setTimeout(function () { try { box.remove(); } catch (e) {} }, 6000);
    } catch (e) { /* overlay is nice-to-have; console always has the truth */ }
  }

  function sendSnapshotToBridge() {
    var access = checkAccess();
    if (!access.ok) {
      toast('domain not in allowlist, snapshot not sent.', true);
      return;
    }
    var url = getStored(BRIDGE_URL_KEY, null);
    var token = getStored(BRIDGE_TOKEN_KEY, null);
    if (!url || !token) {
      try {
        var u = prompt('Bridge WebSocket URL:', url || BRIDGE_DEFAULT_URL);
        if (u === null) { return; }
        var t = prompt('Bridge token (from the .env file, BRIDGE_TOKEN):', token || '');
        if (t === null) { return; }
        url = String(u).trim() || BRIDGE_DEFAULT_URL;
        token = String(t);
        setStored(BRIDGE_URL_KEY, url);
        setStored(BRIDGE_TOKEN_KEY, token);
      } catch (e) {
        warn('cannot prompt for bridge settings:', e);
        return;
      }
    }
    var snap;
    try {
      snap = snapshot();
    } catch (e) {
      warn('snapshot failed, nothing sent:', e);
      toast('snapshot failed, nothing sent.', true);
      return;
    }
    var ws;
    try {
      ws = new WebSocket(url);
    } catch (e) {
      warn('bridge connection failed (' + url + '):', e);
      toast('bridge connection failed: ' + e, true);
      return;
    }
    var done = false;
    var timer = setTimeout(function () {
      if (done) { return; }
      done = true;
      try { ws.close(); } catch (e) {}
      warn('bridge timeout after ' + BRIDGE_TIMEOUT_MS + ' ms (' + url + '). ' +
        'Is `docker compose up -d` running in WSL?');
      toast('bridge timeout: is the bridge running (docker compose up -d)?', true);
    }, BRIDGE_TIMEOUT_MS);
    ws.onopen = function () {
      try {
        ws.send(JSON.stringify({ type: 'snapshot', token: token, payload: snap }));
      } catch (e) {
        clearTimeout(timer);
        done = true;
        warn('bridge send failed:', e);
        toast('bridge send failed: ' + e, true);
      }
    };
    ws.onmessage = function (ev) {
      if (done) { return; }
      done = true;
      clearTimeout(timer);
      var reply;
      try {
        reply = JSON.parse(ev.data);
      } catch (e) {
        warn('bridge echo: non-JSON reply:', ev.data);
        toast('bridge echo: non-JSON reply (see console).', true);
        try { ws.close(); } catch (e2) {}
        return;
      }
      if (reply && reply.type === 'echo') {
        var n = (reply.payload && reply.payload.fields) ? reply.payload.fields.length : '?';
        log('bridge echo OK: ' + n + ' fields echoed, received_at=' + reply.received_at);
        try {
          console.table([{ card_id: reply.payload.card_id,
            iblock_id: reply.payload.iblock_id, fields: n,
            received_at: reply.received_at }]);
        } catch (e) {}
        toast('bridge echo OK: ' + n + ' fields echoed.', false);
      } else if (reply && reply.type === 'error') {
        warn('bridge rejected the snapshot: code=' + reply.code + ' message=' + reply.message);
        toast('bridge rejected: ' + reply.code + ' (see console).', true);
      } else {
        warn('bridge echo: unexpected reply:', reply);
        toast('bridge echo: unexpected reply (see console).', true);
      }
      try { ws.close(); } catch (e) {}
    };
    ws.onerror = function () {
      if (done) { return; }
      done = true;
      clearTimeout(timer);
      warn('bridge connection refused or unreachable (' + url + '). ' +
        'Check `docker compose ps` / `docker logs` in WSL.');
      toast('bridge unreachable: connection refused (see console).', true);
    };
  }

  function main() {
    registerMenuCommand();
    var access = checkAccess();
    if (!access.ok) { return; }
    if (access.mode === 'test') {
      log('test mode (local file): allowlist check bypassed.');
    }
    var snap = snapshot();
    // Exposed for test-mode verification (read-only handle, no DOM impact).
    // Tampermonkey runs in a sandboxed context, so plain window.* is not
    // visible from the page console: publish via unsafeWindow and keep a
    // durable copy in localStorage (browser storage only, the card is untouched).
    try { window.__bitrixCardSnapshot = snap; } catch (e) {}
    try {
      if (typeof unsafeWindow !== 'undefined' && unsafeWindow) {
        unsafeWindow.__bitrixCardSnapshot = snap;
      }
    } catch (e) {}
    try {
      window.localStorage.setItem('bitrix-card-fill:last-snapshot', JSON.stringify(snap));
    } catch (e) { /* storage may be unavailable in some contexts — stay silent */ }
    log('card_snapshot ' + JSON.stringify(snap, null, 2));
    log('snapshot done: ' + snap.fields.length + ' fields, card_id=' + snap.card_id + ', iblock_id=' + snap.iblock_id);
  }

  main();
})();

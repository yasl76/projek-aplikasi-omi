#!/usr/bin/env node
/**
 * verify_ui_offline.js
 * Zero-dependency Node.js vm + re-parsing Mock-DOM UI & Offline Verification Harness
 * for Pareto Studio v3 (Features 1, 14, 15, 16, 17, 18, 19, 20).
 */

'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

const PROJECT_ROOT = path.resolve(__dirname, '..', '..');
const FRONTEND_DIR = path.join(PROJECT_ROOT, 'frontend');
const INDEX_HTML_PATH = path.join(FRONTEND_DIR, 'index.html');

const W3C_NS_ALLOWLIST = new Set([
  'http://www.w3.org/2000/svg',
  'http://www.w3.org/1999/xhtml',
  'http://www.w3.org/1999/xlink',
]);

const KNOWN_CDN_PATTERNS = [
  'cdn.tailwindcss.com',
  'fonts.googleapis.com',
  'fonts.gstatic.com',
  'cdnjs.cloudflare.com',
  'unpkg.com',
  'cdn.jsdelivr.net',
  'fontawesome.com',
  'code.jquery.com',
  'ajax.googleapis.com',
  'stackpath.bootstrapcdn.com',
  'maxcdn.bootstrapcdn.com',
  'esm.sh',
  'skypack.dev',
];

const LEGACY_CSS_CLASSES = [
  'pb-channel-card',
  'smart-banner',
  'radar-alert-card',
  'radar-pulse-dot',
  'portfolio-card',
  'portfolio-metrics-grid',
  'badge-qual-vital',
  'badge-qual-crit',
  'badge-qual-oos',
  'badge-qual-reorder',
  'badge-qual-overload',
  'badge-qual-ignore',
];

const REQUIRED_TTN_JENIS_BARANG = [
  'Susu',
  'Roti & Bakery',
  'Buah & Fresh',
  'Minuman',
  'Sembako & Dapur',
  'Snack',
  'Personal Care & Medis',
  'Home Care',
  'Rokok',
  'ATK / Lainnya',
];

const VOID_TAGS = new Set([
  'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link',
  'meta', 'param', 'source', 'track', 'wbr',
]);

// ---------------------------------------------------------------------------
// 1. Offline Asset & Legacy Cleanup Verification
// ---------------------------------------------------------------------------
function walkFrontendFiles(dir) {
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      out.push(...walkFrontendFiles(full));
    } else if (/\.(html|css|js)$/i.test(entry.name)) {
      out.push(full);
    }
  }
  return out;
}

function maskPreservingNewlines(text) {
  return String(text || '').replace(/[^\r\n]/g, ' ');
}

function stripCommentsPreservingStrings(content, ext) {
  const e = String(ext || '').toLowerCase();
  if (e === '.css') {
    return content.replace(
      /"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|(\/\*[\s\S]*?\*\/)/g,
      (m, comment) => (comment !== undefined ? maskPreservingNewlines(comment) : m)
    );
  }
  if (e === '.js') {
    return content.replace(
      /"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|(\/\*[\s\S]*?\*\/)|(\/\/[^\r\n]*)/g,
      (m, blk, line) => (blk !== undefined ? maskPreservingNewlines(blk) : (line !== undefined ? maskPreservingNewlines(line) : m))
    );
  }
  if (e === '.html') {
    let cleaned = content.replace(/<!--[\s\S]*?-->/g, (m) => maskPreservingNewlines(m));
    cleaned = cleaned.replace(
      /(<style\b[^>]*>)([\s\S]*?)(<\/style>)/gi,
      (_, open, body, close) => open + stripCommentsPreservingStrings(body, '.css') + close
    );
    cleaned = cleaned.replace(
      /(<script\b[^>]*>)([\s\S]*?)(<\/script>)/gi,
      (_, open, body, close) => open + stripCommentsPreservingStrings(body, '.js') + close
    );
    return cleaned;
  }
  return content;
}

function scanFrontendDirExternalUrls(frontendDir = FRONTEND_DIR) {
  const files = walkFrontendFiles(frontendDir);
  const urlRe = /https?:\/\/[^\s"'`<>)\]]+/gi;
  const externalUrls = [];

  for (const file of files) {
    const rel = path.relative(frontendDir === FRONTEND_DIR ? PROJECT_ROOT : frontendDir, file);
    const ext = path.extname(file).toLowerCase();
    const content = fs.readFileSync(file, 'utf8');
    const rawLines = content.split(/\r?\n/);

    rawLines.forEach((rawLine, idx) => {
      const lowerLine = rawLine.toLowerCase();
      for (const cdn of KNOWN_CDN_PATTERNS) {
        if (lowerLine.includes(cdn)) {
          externalUrls.push(`${rel}:${idx + 1} -> CDN:${cdn}`);
        }
      }
    });

    const stripped = stripCommentsPreservingStrings(content, ext);
    const lines = stripped.split(/\r?\n/);
    lines.forEach((line, idx) => {
      const matches = line.match(urlRe) || [];
      for (const rawUrl of matches) {
        const clean = rawUrl.replace(/[.,;:]+$/, '');
        if (!W3C_NS_ALLOWLIST.has(clean)) {
          externalUrls.push(`${rel}:${idx + 1} -> ${clean}`);
        }
      }
    });
  }
  return externalUrls;
}

function verifyOfflineAssets(frontendDir = FRONTEND_DIR) {
  const files = walkFrontendFiles(frontendDir);
  const externalUrls = scanFrontendDirExternalUrls(frontendDir);

  for (const file of files) {
    const rel = path.relative(frontendDir === FRONTEND_DIR ? PROJECT_ROOT : frontendDir, file);
    const content = fs.readFileSync(file, 'utf8');
    const lower = content.toLowerCase();

    for (const cdn of KNOWN_CDN_PATTERNS) {
      assert.strictEqual(
        lower.includes(cdn),
        false,
        `Forbidden CDN pattern "${cdn}" found in ${rel}`
      );
    }

    assert.strictEqual(
      content.includes('get_friday_radar_alert'),
      false,
      `Legacy API get_friday_radar_alert still referenced in ${rel}`
    );
    assert.strictEqual(
      content.includes('get_whatsapp_alert_text'),
      false,
      `Legacy API get_whatsapp_alert_text still referenced in ${rel}`
    );
  }

  assert.deepStrictEqual(externalUrls, [], `External URLs found: ${externalUrls.join('; ')}`);

  const twPath = path.join(frontendDir, 'css', 'tailwind.min.css');
  assert.ok(fs.existsSync(twPath), 'frontend/css/tailwind.min.css must exist');
  const twCss = fs.readFileSync(twPath, 'utf8');
  assert.ok(Buffer.byteLength(twCss, 'utf8') > 2048, 'tailwind.min.css must be > 2KB');
  assert.strictEqual(twCss.includes('@tailwind base'), false, 'tailwind.min.css must be compiled');
  assert.strictEqual(twCss.includes('@tailwind utilities'), false, 'tailwind.min.css must be compiled');

  const indexHtmlPath = path.join(frontendDir, 'index.html');
  const html = fs.readFileSync(indexHtmlPath, 'utf8');
  assert.ok(
    /css\/tailwind\.min\.css/i.test(html),
    'index.html must reference local css/tailwind.min.css'
  );

  const styleCssPath = path.join(frontendDir, 'css', 'style.css');
  const styleCss = fs.existsSync(styleCssPath) ? fs.readFileSync(styleCssPath, 'utf8') : '';
  for (const legacyCls of LEGACY_CSS_CLASSES) {
    assert.strictEqual(
      styleCss.includes('.' + legacyCls),
      false,
      `Legacy CSS class .${legacyCls} still present in style.css`
    );
  }
}

// ---------------------------------------------------------------------------
// 2. Re-Parsing Mock DOM Implementation
// ---------------------------------------------------------------------------
function decodeHtmlEntities(str) {
  return String(str || '')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&rarr;/g, '->')
    .replace(/&nbsp;/g, ' ');
}

function escapeHtmlAttr(str) {
  return String(str || '')
    .replace(/&/g, '&amp;')
    .replace(/"/g, '&quot;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function parseAttributes(attrStr) {
  const attrs = {};
  if (!attrStr) return attrs;
  const re = /([a-zA-Z0-9_:@-]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>/]+)))?/g;
  let m;
  while ((m = re.exec(attrStr)) !== null) {
    const key = m[1].toLowerCase();
    const val = m[2] !== undefined ? m[2] : (m[3] !== undefined ? m[3] : (m[4] !== undefined ? m[4] : ''));
    attrs[key] = decodeHtmlEntities(val);
  }
  return attrs;
}

class MockClassList {
  constructor(el) {
    this._el = el;
  }
  _getList() {
    return String(this._el._className || '')
      .trim()
      .split(/\s+/)
      .filter(Boolean);
  }
  _setList(arr) {
    this._el._className = Array.from(new Set(arr)).join(' ');
    this._el.attributes.class = this._el._className;
  }
  add(...tokens) {
    const cur = this._getList();
    tokens.forEach((t) => {
      if (t && !cur.includes(t)) cur.push(t);
    });
    this._setList(cur);
  }
  remove(...tokens) {
    const rem = new Set(tokens);
    this._setList(this._getList().filter((c) => !rem.has(c)));
  }
  contains(token) {
    return this._getList().includes(token);
  }
  toggle(token, force) {
    const has = this.contains(token);
    const shouldAdd = force !== undefined ? Boolean(force) : !has;
    if (shouldAdd) this.add(token);
    else this.remove(token);
    return shouldAdd;
  }
}

function camelToKebab(prop) {
  return prop.replace(/[A-Z]/g, (m) => '-' + m.toLowerCase());
}

function kebabToCamel(prop) {
  return prop.replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
}

function createStyleProxy(initialCssText = '') {
  const store = {};
  function applyCssText(cssText) {
    for (const k of Object.keys(store)) delete store[k];
    String(cssText || '')
      .split(';')
      .map((s) => s.trim())
      .filter(Boolean)
      .forEach((pair) => {
        const colon = pair.indexOf(':');
        if (colon > 0) {
          const prop = pair.slice(0, colon).trim().toLowerCase();
          const val = pair.slice(colon + 1).trim();
          store[kebabToCamel(prop)] = val;
        }
      });
  }
  applyCssText(initialCssText);

  return new Proxy(store, {
    get(target, prop) {
      if (prop === 'cssText') {
        return Object.entries(target)
          .map(([k, v]) => `${camelToKebab(k)}: ${v}`)
          .join('; ');
      }
      if (prop === 'setProperty') {
        return (k, v) => { target[kebabToCamel(String(k).toLowerCase())] = String(v); };
      }
      if (prop === 'getPropertyValue') {
        return (k) => target[kebabToCamel(String(k).toLowerCase())] || '';
      }
      return target[prop] !== undefined ? target[prop] : '';
    },
    set(target, prop, val) {
      if (prop === 'cssText') {
        applyCssText(val);
        return true;
      }
      target[prop] = val;
      return true;
    },
  });
}

class MockTextNode {
  constructor(text, ownerDocument) {
    this.nodeType = 3;
    this.nodeValue = String(text || '');
    this.ownerDocument = ownerDocument;
    this.parentElement = null;
  }
  get textContent() {
    return this.nodeValue;
  }
  set textContent(v) {
    this.nodeValue = String(v || '');
  }
}

class MockElement {
  constructor(tagName, ownerDocument, attrs = {}) {
    this.nodeType = 1;
    this.tagName = String(tagName || 'div').toUpperCase();
    this.ownerDocument = ownerDocument;
    this.attributes = { ...attrs };
    this._className = this.attributes.class || '';
    this.classList = new MockClassList(this);
    this.style = createStyleProxy(this.attributes.style || '');
    this.children = [];
    this.childNodes = [];
    this.parentElement = null;
    this.listeners = {};
    this._value = this.attributes.value !== undefined ? String(this.attributes.value) : '';
    this._checked = 'checked' in this.attributes;
    this._selected = 'selected' in this.attributes;
    this.disabled = 'disabled' in this.attributes;
    this.dataset = new Proxy(
      {},
      {
        get: (_, prop) => this.attributes['data-' + camelToKebab(String(prop))],
        set: (_, prop, val) => {
          this.attributes['data-' + camelToKebab(String(prop))] = String(val);
          return true;
        },
      }
    );
  }

  get id() {
    return this.attributes.id || '';
  }
  set id(v) {
    this.attributes.id = String(v || '');
    if (this.ownerDocument && v) {
      this.ownerDocument._registerId(this.attributes.id, this, false);
    }
  }

  get className() {
    return this._className;
  }
  set className(v) {
    this._className = String(v || '');
    this.attributes.class = this._className;
  }

  get value() {
    if (this.tagName === 'SELECT') {
      const opts = this.options;
      const sel = opts.find((o) => o._selected);
      if (sel) return sel.value;
      if (this._value) return this._value;
      return opts.length > 0 ? opts[0].value : '';
    }
    if (this.tagName === 'OPTION') {
      return Object.prototype.hasOwnProperty.call(this.attributes, 'value')
        ? this._value
        : this.textContent.trim();
    }
    return this._value;
  }
  set value(v) {
    const str = String(v === undefined || v === null ? '' : v);
    this._value = str;
    this.attributes.value = str;
    if (this.tagName === 'SELECT') {
      this.options.forEach((opt) => {
        opt._selected = opt.value === str;
      });
    }
  }

  get checked() {
    return Boolean(this._checked);
  }
  set checked(v) {
    this._checked = Boolean(v);
  }

  get selected() {
    return Boolean(this._selected);
  }
  set selected(v) {
    this._selected = Boolean(v);
    if (v && this.parentElement && this.parentElement.tagName === 'SELECT') {
      this.parentElement._value = this.value;
    }
  }

  get options() {
    return this.querySelectorAll('option');
  }

  get textContent() {
    return this.childNodes
      .map((n) => (n.nodeType === 3 ? n.nodeValue : n.textContent))
      .join('');
  }
  set textContent(v) {
    this.childNodes = [];
    this.children = [];
    if (v !== undefined && v !== null && String(v) !== '') {
      const tn = new MockTextNode(String(v), this.ownerDocument);
      tn.parentElement = this;
      this.childNodes.push(tn);
    }
  }

  get innerHTML() {
    return this.childNodes
      .map((n) => {
        if (n.nodeType === 3) return n.nodeValue;
        const attrsStr = Object.entries(n.attributes)
          .map(([k, v]) => ` ${k}="${escapeHtmlAttr(v)}"`)
          .join('');
        const tag = n.tagName.toLowerCase();
        if (VOID_TAGS.has(tag) && n.childNodes.length === 0) {
          return `<${tag}${attrsStr}>`;
        }
        return `<${tag}${attrsStr}>${n.innerHTML}</${tag}>`;
      })
      .join('');
  }
  set innerHTML(html) {
    this._removeSubtreeIds();
    this.childNodes = [];
    this.children = [];
    if (html !== undefined && html !== null && String(html).trim() !== '') {
      const parsed = this.ownerDocument._parseFragment(String(html));
      for (const node of parsed) {
        this._attachNode(node);
      }
      if (this.tagName === 'SELECT') {
        const selOpt = this.options.find((o) => o._selected) || this.options[0];
        if (selOpt) this._value = selOpt.value;
      }
    }
  }

  _removeSubtreeIds() {
    if (!this.ownerDocument) return;
    for (const c of this.children) {
      if (c.id) this.ownerDocument._unregisterId(c.id, c);
      c._removeSubtreeIds();
    }
  }

  _attachNode(node) {
    node.parentElement = this;
    this.childNodes.push(node);
    if (node.nodeType === 1) {
      this.children.push(node);
      if (this.ownerDocument) {
        this.ownerDocument._indexTreeIds(node);
      }
    }
    return node;
  }

  appendChild(node) {
    if (!node) return node;
    if (node.parentElement) {
      node.parentElement.removeChild(node);
    }
    return this._attachNode(node);
  }

  removeChild(node) {
    const idx = this.childNodes.indexOf(node);
    if (idx !== -1) this.childNodes.splice(idx, 1);
    const cidx = this.children.indexOf(node);
    if (cidx !== -1) this.children.splice(cidx, 1);
    node.parentElement = null;
    if (node.nodeType === 1) node._removeSubtreeIds();
    return node;
  }

  insertAdjacentHTML(position, html) {
    const nodes = this.ownerDocument._parseFragment(String(html || ''));
    if (position === 'beforeend') {
      nodes.forEach((n) => this.appendChild(n));
    } else if (position === 'afterbegin') {
      nodes.reverse().forEach((n) => {
        n.parentElement = this;
        this.childNodes.unshift(n);
        if (n.nodeType === 1) {
          this.children.unshift(n);
          this.ownerDocument._indexTreeIds(n);
        }
      });
    }
  }

  setAttribute(name, value) {
    const k = String(name).toLowerCase();
    const v = String(value);
    this.attributes[k] = v;
    if (k === 'id') {
      this.ownerDocument._registerId(v, this, false);
    } else if (k === 'class') {
      this._className = v;
    } else if (k === 'value') {
      this._value = v;
    } else if (k === 'style') {
      this.style = createStyleProxy(v);
    } else if (k === 'checked') {
      this._checked = true;
    } else if (k === 'selected') {
      this._selected = true;
    }
  }

  getAttribute(name) {
    const k = String(name).toLowerCase();
    if (k === 'class') return this._className || null;
    return Object.prototype.hasOwnProperty.call(this.attributes, k)
      ? this.attributes[k]
      : null;
  }

  hasAttribute(name) {
    return Object.prototype.hasOwnProperty.call(this.attributes, String(name).toLowerCase());
  }

  removeAttribute(name) {
    const k = String(name).toLowerCase();
    delete this.attributes[k];
    if (k === 'class') this._className = '';
    if (k === 'checked') this._checked = false;
    if (k === 'selected') this._selected = false;
  }

  addEventListener(type, fn) {
    if (!this.listeners[type]) this.listeners[type] = [];
    this.listeners[type].push(fn);
  }

  removeEventListener(type, fn) {
    if (!this.listeners[type]) return;
    this.listeners[type] = this.listeners[type].filter((f) => f !== fn);
  }

  dispatchEvent(evt) {
    const eventObj = typeof evt === 'string' ? { type: evt, target: this } : (evt || {});
    if (!eventObj.target) eventObj.target = this;
    if (!eventObj.preventDefault) {
      eventObj.defaultPrevented = false;
      eventObj.preventDefault = () => { eventObj.defaultPrevented = true; };
    }
    let stopped = Boolean(eventObj.cancelBubble);
    const origStop = eventObj.stopPropagation;
    eventObj.stopPropagation = () => {
      stopped = true;
      eventObj.cancelBubble = true;
      if (typeof origStop === 'function') origStop.call(eventObj);
    };

    const type = eventObj.type;
    const bubbles = eventObj.bubbles !== false;
    let cur = this;
    while (cur) {
      eventObj.currentTarget = cur;
      const inlineHandler = cur['on' + type];
      if (typeof inlineHandler === 'function') {
        inlineHandler.call(cur, eventObj);
      } else if (cur.attributes && cur.attributes['on' + type] && cur.ownerDocument) {
        cur.ownerDocument._execInline(cur.attributes['on' + type], cur, eventObj);
      }

      const list = (cur.listeners && cur.listeners[type]) || [];
      for (const fn of list.slice()) {
        fn.call(cur, eventObj);
      }

      if (!bubbles || stopped || eventObj.cancelBubble) break;
      if (cur.parentElement) {
        cur = cur.parentElement;
      } else if (cur.ownerDocument && cur === cur.ownerDocument.documentElement) {
        cur = cur.ownerDocument;
      } else {
        break;
      }
    }
    return !eventObj.defaultPrevented;
  }

  click() {
    if (this.tagName === 'INPUT' && (this.attributes.type || '').toLowerCase() === 'checkbox') {
      this._checked = !this._checked;
    }
    this.dispatchEvent({ type: 'click', target: this });
    if (this.tagName === 'INPUT' && (this.attributes.type || '').toLowerCase() === 'checkbox') {
      this.dispatchEvent({ type: 'change', target: this });
    }
  }

  focus() {}
  blur() {}
  scrollIntoView() {}

  getBoundingClientRect() {
    return { left: 0, top: 0, width: 700, height: 240, right: 700, bottom: 240 };
  }

  contains(other) {
    if (!other) return false;
    if (other === this) return true;
    return this.children.some((c) => c.contains(other));
  }

  closest(selector) {
    let cur = this;
    while (cur && cur.nodeType === 1) {
      if (matchesSimpleSelector(cur, selector)) return cur;
      cur = cur.parentElement;
    }
    return null;
  }

  querySelectorAll(selector) {
    return querySelectorAllFrom(this, selector);
  }

  querySelector(selector) {
    return querySelectorAllFrom(this, selector)[0] || null;
  }
}

function matchesSingleCompound(el, token) {
  if (!el || el.nodeType !== 1) return false;
  let rest = token.trim();
  if (!rest) return false;

  // Negation pseudo-classes :not(...) MUST be stripped before attributes/classes/ids
  const notSelectors = [];
  rest = rest.replace(/:not\(([^()]+)\)/g, (_, inner) => {
    notSelectors.push(inner.trim());
    return '';
  });

  // State pseudo-classes (:checked, :disabled, :enabled, :selected)
  let requireChecked = false;
  let requireDisabled = false;
  let requireEnabled = false;
  let requireSelected = false;
  rest = rest.replace(/:(checked|disabled|enabled|selected)\b/g, (_, pseudo) => {
    if (pseudo === 'checked') requireChecked = true;
    else if (pseudo === 'disabled') requireDisabled = true;
    else if (pseudo === 'enabled') requireEnabled = true;
    else if (pseudo === 'selected') requireSelected = true;
    return '';
  });

  // Attribute selectors [k="v"] or [k]
  const attrMatches = [];
  rest = rest.replace(/\[([^\]]+)\]/g, (_, inner) => {
    attrMatches.push(inner);
    return '';
  });

  // Tag
  let tagMatch = null;
  const tagHead = rest.match(/^[a-zA-Z0-9_-]+/);
  if (tagHead) {
    tagMatch = tagHead[0].toUpperCase();
    rest = rest.slice(tagHead[0].length);
  }

  const idMatches = [];
  const clsMatches = [];
  const partRe = /([#.])([a-zA-Z0-9_-]+)/g;
  let pm;
  while ((pm = partRe.exec(rest)) !== null) {
    if (pm[1] === '#') idMatches.push(pm[2]);
    else clsMatches.push(pm[2]);
  }

  if (tagMatch && el.tagName !== tagMatch) return false;
  for (const id of idMatches) {
    if (el.id !== id) return false;
  }
  for (const cls of clsMatches) {
    if (!el.classList.contains(cls)) return false;
  }
  for (const attrExpr of attrMatches) {
    const eqIdx = attrExpr.indexOf('=');
    if (eqIdx === -1) {
      if (!el.hasAttribute(attrExpr.trim())) return false;
    } else {
      const k = attrExpr.slice(0, eqIdx).trim().toLowerCase();
      const rawV = attrExpr.slice(eqIdx + 1).trim().replace(/^["']|["']$/g, '');
      if (String(el.getAttribute(k) || '') !== rawV) return false;
    }
  }
  if (requireChecked && !el.checked) return false;
  if (requireDisabled && !el.disabled) return false;
  if (requireEnabled && el.disabled) return false;
  if (requireSelected && !el.selected) return false;
  for (const neg of notSelectors) {
    if (neg && matchesSimpleSelector(el, neg)) return false;
  }
  return true;
}

function matchesSimpleSelector(el, selector) {
  const parts = String(selector || '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
  return parts.some((part) => {
    const tokens = part.replace(/>/g, ' > ').trim().split(/\s+/);
    if (!matchesSingleCompound(el, tokens[tokens.length - 1])) return false;
    let cur = el;
    for (let i = tokens.length - 2; i >= 0; i--) {
      if (tokens[i] === '>') {
        i--;
        cur = cur.parentElement;
        if (!cur || !matchesSingleCompound(cur, tokens[i])) return false;
      } else {
        let p = cur.parentElement;
        while (p && !matchesSingleCompound(p, tokens[i])) {
          p = p.parentElement;
        }
        if (!p) return false;
        cur = p;
      }
    }
    return true;
  });
}

function collectDescendants(root, out = []) {
  for (const child of root.children) {
    out.push(child);
    collectDescendants(child, out);
  }
  return out;
}

function querySelectorAllFrom(root, selector) {
  const all = collectDescendants(root, []);
  return all.filter((el) => matchesSimpleSelector(el, selector));
}

class MockDocument {
  constructor() {
    this.idMap = new Map();
    this.duplicateIds = [];
    this.listeners = {};
    this.inlineExecutor = null;
    this.documentElement = new MockElement('html', this);
    this.head = new MockElement('head', this);
    this.body = new MockElement('body', this);
    this.documentElement.appendChild(this.head);
    this.documentElement.appendChild(this.body);
  }

  _registerId(id, el, trackDuplicates) {
    if (!id) return;
    if (trackDuplicates && this.idMap.has(id) && this.idMap.get(id) !== el) {
      this.duplicateIds.push(id);
    }
    this.idMap.set(id, el);
  }

  _unregisterId(id, el) {
    if (this.idMap.get(id) === el) {
      this.idMap.delete(id);
    }
  }

  _indexTreeIds(el, trackDuplicates = false) {
    if (el.id) this._registerId(el.id, el, trackDuplicates);
    for (const c of el.children) {
      this._indexTreeIds(c, trackDuplicates);
    }
  }

  _execInline(code, thisEl, eventObj) {
    if (this.inlineExecutor) {
      this.inlineExecutor(code, thisEl, eventObj);
    }
  }

  _parseFragment(html, trackDuplicates = false) {
    const rootNodes = [];
    const stack = [];
    const cleaned = String(html || '').replace(/<!--[\s\S]*?-->/g, '');
    const tokenRe = /<(\/?)([a-zA-Z0-9:-]+)((?:"[^"]*"|'[^']*'|[^>"'])*)>|([^<]+)/g;
    let m;

    const attach = (node) => {
      if (stack.length > 0) {
        stack[stack.length - 1]._attachNode(node);
      } else {
        rootNodes.push(node);
      }
    };

    while ((m = tokenRe.exec(cleaned)) !== null) {
      if (m[4] !== undefined) {
        const text = decodeHtmlEntities(m[4]);
        if (text) attach(new MockTextNode(text, this));
        continue;
      }
      const isClose = m[1] === '/';
      const tag = m[2].toLowerCase();
      let rawAttrs = m[3] || '';
      const selfClosing = rawAttrs.trim().endsWith('/');
      if (selfClosing) rawAttrs = rawAttrs.replace(/\/\s*$/, '');

      if (isClose) {
        for (let i = stack.length - 1; i >= 0; i--) {
          if (stack[i].tagName.toLowerCase() === tag) {
            stack.length = i;
            break;
          }
        }
        continue;
      }

      if (tag === '!doctype') continue;

      const attrs = parseAttributes(rawAttrs);
      const el = new MockElement(tag, this, attrs);
      attach(el);
      if (el.id) this._registerId(el.id, el, trackDuplicates);

      if (!selfClosing && !VOID_TAGS.has(tag)) {
        // Handle <script> or <style> raw text body cleanly
        if (tag === 'script' || tag === 'style') {
          const closeTag = `</${tag}>`;
          const closeIdx = cleaned.toLowerCase().indexOf(closeTag, tokenRe.lastIndex);
          if (closeIdx !== -1) {
            const inner = cleaned.slice(tokenRe.lastIndex, closeIdx);
            if (inner) el.appendChild(new MockTextNode(inner, this));
            tokenRe.lastIndex = closeIdx + closeTag.length;
            continue;
          }
        }
        stack.push(el);
      }
    }

    return rootNodes;
  }

  loadHtml(htmlString) {
    const nodes = this._parseFragment(htmlString, true);
    const findTag = (list, t) => {
      for (const n of list) {
        if (n.nodeType === 1 && n.tagName === t) return n;
        if (n.children) {
          const f = findTag(n.children, t);
          if (f) return f;
        }
      }
      return null;
    };
    const parsedHead = findTag(nodes, 'HEAD');
    const parsedBody = findTag(nodes, 'BODY');
    if (parsedHead) {
      parsedHead.children.forEach((c) => this.head.appendChild(c));
    }
    if (parsedBody) {
      parsedBody.children.forEach((c) => this.body.appendChild(c));
    } else {
      nodes.forEach((n) => this.body.appendChild(n));
    }
    this._indexTreeIds(this.documentElement, false);
  }

  createElement(tag) {
    return new MockElement(tag, this);
  }
  createElementNS(_ns, tag) {
    return new MockElement(tag, this);
  }
  createTextNode(text) {
    return new MockTextNode(text, this);
  }
  getElementById(id) {
    if (!id) return null;
    const cached = this.idMap.get(id);
    if (cached) return cached;
    return this.querySelector('#' + id);
  }
  querySelectorAll(sel) {
    return querySelectorAllFrom(this.documentElement, sel);
  }
  querySelector(sel) {
    return querySelectorAllFrom(this.documentElement, sel)[0] || null;
  }
  addEventListener(type, fn) {
    if (!this.listeners[type]) this.listeners[type] = [];
    this.listeners[type].push(fn);
  }
  dispatchEvent(evt) {
    const e = typeof evt === 'string' ? { type: evt } : evt;
    (this.listeners[e.type] || []).forEach((fn) => fn(e));
  }
}

function isElementVisible(el) {
  let cur = el;
  while (cur && cur.nodeType === 1) {
    if (cur.style && String(cur.style.display).toLowerCase() === 'none') return false;
    if (cur.classList && cur.classList.contains('hidden')) return false;
    cur = cur.parentElement;
  }
  return true;
}

// ---------------------------------------------------------------------------
// 3. Sandbox, Deterministic Timers & Rich Realistic v3 Mock PyWebView Bridge
// ---------------------------------------------------------------------------
async function runUiVerification() {
  verifyOfflineAssets();

  const html = fs.readFileSync(INDEX_HTML_PATH, 'utf8');
  const doc = new MockDocument();
  doc.loadHtml(html);

  assert.deepStrictEqual(
    doc.duplicateIds,
    [],
    `Duplicate element IDs found in frontend/index.html: ${doc.duplicateIds.join(', ')}`
  );

  // Deterministic timer queue
  let nextTimerId = 1;
  let nowMs = 0;
  const timers = [];
  const runtimeErrors = [];
  const consoleErrors = [];
  const clipboardLog = [];
  const apiCallLog = [];
  const persistedCategories = {};

  function mockSetTimeout(fn, delay = 0) {
    const id = nextTimerId++;
    timers.push({ id, fn, runAt: nowMs + (Number(delay) || 0) });
    return id;
  }
  function mockClearTimeout(id) {
    const idx = timers.findIndex((t) => t.id === id);
    if (idx !== -1) timers.splice(idx, 1);
  }
  async function flushMicrotasks(rounds = 8) {
    for (let i = 0; i < rounds; i++) {
      await Promise.resolve();
    }
  }
  async function flushTimers(advanceMs = 1000) {
    nowMs += advanceMs;
    let progressed = true;
    while (progressed) {
      progressed = false;
      timers.sort((a, b) => a.runAt - b.runAt);
      const idx = timers.findIndex((t) => t.runAt <= nowMs);
      if (idx !== -1) {
        const [item] = timers.splice(idx, 1);
        try {
          item.fn();
        } catch (err) {
          runtimeErrors.push(String(err && err.stack ? err.stack : err));
        }
        progressed = true;
        await flushMicrotasks();
      }
    }
  }

  function recordApi(method, args) {
    apiCallLog.push({ method, args: Array.from(args) });
  }

  const mockPeriods = [
    { id: 1, period_label: 'Jun 2026', store_name: 'TITAN EKSEKUTIF MART', year: 2026, month_no: 6, total_items: 1080, total_sales: 105000000, imported_at: '2026-07-01' },
    { id: 2, period_label: 'Jul 2026', store_name: 'TITAN EKSEKUTIF MART', year: 2026, month_no: 7, total_items: 1095, total_sales: 112000000, imported_at: '2026-08-01' },
    { id: 3, period_label: 'Agu 2026', store_name: 'TITAN EKSEKUTIF MART', year: 2026, month_no: 8, total_items: 1105, total_sales: 116333150, imported_at: '2026-09-01' },
  ];

  const mockPeriodItems = [
    { id: 1, plu: '0007770', name: 'K/API KOPI SPC.60GR', qty_sold: 25, unit_price: 8500, sales_amount: 212500, qty_stock: 0, pkm: 11, pareto_class: 'A', cum_pct: 12.0, rank_no: 1, category_code: 'MINUMAN', category_label: 'Minuman Kemasan', status_code: 'STABLE_A', history_display: 'A -> A -> A' },
    { id: 2, plu: '0747870', name: 'DK KACANG SUKRO 95 G', qty_sold: 15, unit_price: 7700, sales_amount: 115500, qty_stock: 9, pkm: 12, pareto_class: 'B', cum_pct: 84.0, rank_no: 2, category_code: 'SNACK', category_label: 'Makanan Ringan & Biskuit', status_code: 'UP', history_display: 'C -> B' },
    { id: 3, plu: '7400010', name: "TITAN TELUR AYAM NEGERI 6'S", qty_sold: 18, unit_price: 18000, sales_amount: 324000, qty_stock: 0, pkm: 8, pareto_class: 'A', cum_pct: 25.0, rank_no: 3, category_code: 'GROSIR_74', category_label: 'Grosir & Fresh Titan (74)', status_code: 'STABLE_A', history_display: 'A -> A' },
  ];

  const mockPbItemsAll = [
    {
      plu: '0007770', plu_raw: '0007770', plu_norm: '7770',
      name: 'K/API KOPI SPC.60GR', pareto_class: 'A', category_code: 'MINUMAN',
      category_label: 'Minuman Kemasan', retail_dept: 'Minuman Kemasan',
      qty_stock: 0, pkm: 11, qty_sold: 25, sales_amount: 212500, unit_price: 8500,
      rekomendasi_order: 11, status_sederhana: 'Habis',
      kode_modis: 'BRE01O01489', modis_location: 'BRE01O01489 • S5-U5',
    },
    {
      plu: '0747870', plu_raw: '0747870', plu_norm: '747870',
      name: 'DK KACANG SUKRO 95 G', pareto_class: 'B', category_code: 'SNACK',
      category_label: 'Makanan Ringan & Biskuit', retail_dept: 'Makanan Ringan',
      qty_stock: 3, pkm: 12, qty_sold: 15, sales_amount: 115500, unit_price: 7700,
      rekomendasi_order: 9, status_sederhana: 'Menipis',
      kode_modis: 'SNB08DO01546', modis_location: 'SNB08DO01546 • S45-U5',
    },
    {
      plu: '0012345', plu_raw: '0012345', plu_norm: '12345',
      name: 'ITEM DEAD STOK TEST', pareto_class: 'C', category_code: 'GENERAL',
      category_label: 'Perlengkapan Lainnya / ATK', retail_dept: 'Perlengkapan Lainnya',
      qty_stock: 2, pkm: 5, qty_sold: 0, sales_amount: 0, unit_price: 5000,
      rekomendasi_order: 0, status_sederhana: 'Menipis',
      kode_modis: 'CLB03TP02240', modis_location: 'CLB • S1-U4',
    },
  ];

  const mockTtnItems = [
    {
      plu: '7400010', name: "TITAN TELUR AYAM NEGERI 6'S", pareto_class: 'A',
      qty_stock: 0, qty_sold: 18, pkm: 8, sales_amount: 324000,
      is_oos: true, is_deficit: false, status: 'OOS',
      ttn_jenis: 'Sembako & Dapur', category_label: 'Sembako & Dapur',
    },
    {
      plu: '7400090', name: 'TITAN KANZA TRASH BAG ROLL (S) 45x55', pareto_class: 'B',
      qty_stock: -1, qty_sold: 3, pkm: 4, sales_amount: 45000,
      is_oos: true, is_deficit: true, status: 'OOS',
      ttn_jenis: 'Home Care', category_label: 'Home Care',
    },
    {
      plu: '7400020', name: 'TITAN GREENFIELD LOW FAT', pareto_class: 'A',
      qty_stock: 6, qty_sold: 17, pkm: 10, sales_amount: 280000,
      is_oos: false, is_deficit: false, status: 'AVAILABLE',
      ttn_jenis: 'Susu', category_label: 'Susu',
    },
  ];

  const mockHealthItems = [
    {
      plu: '0007770', plu_norm: '7770', name: 'K/API KOPI SPC.60GR',
      divisi_code: '101', divisi_name: 'BREAKFAST FOOD',
      kode_modis: 'BRE01O01489', modis_location: 'BRE01O01489 • S5-U5',
      qty_akhir: 0, qty_sales: 25, qty_mpp: 0, rp_mpp: 0, rp_akhir: 0,
      issue_type: 'OOS', status: 'OOS',
    },
    {
      plu: '7400090', plu_norm: '7400090', name: 'TITAN KANZA TRASH BAG',
      divisi_code: '550', divisi_name: 'FREE PLU',
      kode_modis: '', modis_location: '-',
      qty_akhir: -1, qty_sales: 3, qty_mpp: 0, rp_mpp: 0, rp_akhir: -15000,
      issue_type: 'NEG', status: 'Stok Minus',
    },
    {
      plu: '1612140', plu_norm: '1612140', name: 'LE MINERALE GLN 15L',
      divisi_code: '104', divisi_name: 'BEVERAGE',
      kode_modis: 'BEV01O01498', modis_location: 'BEV01O01498 • S1-U1',
      qty_akhir: 0, qty_sales: 10, qty_mpp: 11, rp_mpp: 162000, rp_akhir: 0,
      issue_type: 'MPP', status: 'MPP',
    },
  ];

  const apiBridge = {
    get_periods: async () => {
      recordApi('get_periods', arguments);
      return { success: true, periods: mockPeriods };
    },
    get_period_data: async (periodId) => {
      recordApi('get_period_data', arguments);
      const enrichedPeriodItems = mockPeriodItems.map((it, idx) => ({
        ...it,
        has_modis: idx !== 1,
        kode_modis: idx === 0 ? 'BRE01O01489' : (idx === 1 ? '' : 'SNB08DO01546'),
        rack_short: idx === 0 ? 'BRE' : (idx === 1 ? '' : 'SNB'),
        nama_modis: idx === 0 ? 'BREAKFAST' : (idx === 1 ? '' : 'SNACK BISCUIT'),
        modis_racks: idx === 0 ? ['BRE01O01489', 'R09800012'] : (idx === 1 ? [] : ['SNB08DO01546']),
        modis_primary_pill: idx === 0 ? 'BRE • S5-U5' : (idx === 1 ? '' : 'SNB • S2-U3'),
        modis_location: idx === 0 ? 'BRE01O01489 (BRE) • S5-U5 | R09800012 (R(Promo)) • S1-U1' : (idx === 1 ? '' : 'SNB08DO01546 (SNB) • S2-U3'),
        modis_extra_count: idx === 0 ? 1 : 0,
        item_type: idx === 1 ? 'TTN' : 'REGULER',
        lpp_qty_akhir: idx === 0 ? 0 : 12,
        lpp_status: idx === 0 ? 'OOS' : 'AVAILABLE',
      }));
      return {
        success: true,
        period: mockPeriods.find((p) => p.id === Number(periodId)) || mockPeriods[2],
        kpi: {
          total_sales: 116333150, total_qty: 10176, total_sku: 1105,
          class_a_sales: 93000000, class_a_sku: 250, class_a_sku_pct: 22.6, class_a_pct: 80.0,
          class_b_sales: 17450000, class_b_sku: 320, class_b_sku_pct: 29.0, class_b_pct: 15.0,
          class_c_sales: 5883150, class_c_sku: 535, class_c_sku_pct: 48.4, class_c_pct: 5.0,
        },
        has_modis: true,
        has_lpp: true,
        lpp_report_date: '2026-10-31',
        modis_racks: [
          { kode_modis: 'BRE01O01489', rack_short: 'BRE', nama_modis: 'BREAKFAST', sku_count: 1 },
          { kode_modis: 'SNB08DO01546', rack_short: 'SNB', nama_modis: 'SNACK BISCUIT', sku_count: 1 },
        ],
        rack_summary: [
          { kode_modis: 'BRE01O01489', rack_short: 'BRE', nama_modis: 'BREAKFAST', total_sales: 212500, sales_pct: 45.0, sku_count: 1, class_a_sku: 1, class_b_sku: 0, class_c_sku: 0, oos_sku: 1 },
          { kode_modis: 'SNB08DO01546', rack_short: 'SNB', nama_modis: 'SNACK BISCUIT', total_sales: 120000, sales_pct: 30.0, sku_count: 1, class_a_sku: 0, class_b_sku: 1, class_c_sku: 0, oos_sku: 0 },
          { kode_modis: 'NON_MODIS', rack_short: 'Non-MODIS', nama_modis: 'Belum Ada di MODIS', total_sales: 100000, sales_pct: 25.0, sku_count: 1, class_a_sku: 1, class_b_sku: 0, class_c_sku: 0, oos_sku: 0 },
        ],
        items: enrichedPeriodItems,
      };
    },
    get_multi_period_recap: async () => {
      recordApi('get_multi_period_recap', arguments);
      return {
        success: true,
        periods: [
          { id: 1, period_label: 'Jun 2026', total_sales: 105000000, total_items: 1080, growth_pct: null },
          { id: 2, period_label: 'Jul 2026', total_sales: 112000000, total_items: 1095, growth_pct: 6.7 },
          { id: 3, period_label: 'Agu 2026', total_sales: 116333150, total_items: 1105, growth_pct: 3.9 },
        ],
        summary: {
          num_periods: 3, total_sales: 333333150, avg_monthly_sales: 111111050, total_sku: 1105,
          class_a_sales: 266666520, class_a_sku: 240, class_a_sku_pct: 21.7, class_a_pct: 80.0, stable_a_sku: 180,
          class_b_sales: 50000000, class_b_sku: 310, class_b_sku_pct: 28.0, class_b_pct: 15.0, upgraded_sku: 25,
          class_c_sales: 16666630, class_c_sku: 555, class_c_sku_pct: 50.3, class_c_pct: 5.0, downgraded_sku: 18,
        },
        items: mockPeriodItems,
      };
    },
    get_top_flop_pareto_data: async (periodId, metric = 'sales') => {
      recordApi('get_top_flop_pareto_data', arguments);
      return {
        success: true,
        metric,
        top_50: mockPeriodItems,
        flop_50: mockPeriodItems.slice().reverse(),
        items: mockPeriodItems,
      };
    },
    get_standard_categories: async () => {
      recordApi('get_standard_categories', arguments);
      return {
        success: true,
        categories: [
          { code: 'GROSIR_74', label: 'Grosir & Fresh Titan', icon: '🌾' },
          { code: 'MINUMAN', label: 'Minuman Kemasan', icon: '🥤' },
          { code: 'SNACK', label: 'Makanan Ringan', icon: '🍪' },
          { code: 'SEMBAKO', label: 'Sembako & Dapur', icon: '🍚' },
        ],
      };
    },
    get_modis_summary: async () => {
      recordApi('get_modis_summary', arguments);
      return {
        success: true,
        has_modis: true,
        total_racks: 29,
        total_placements: 1590,
        distinct_plu: 1557,
        racks: [
          { kode_modis: 'BRE01O01489', nama_modis: 'BREAKFAST' },
          { kode_modis: 'CLB03TP02240', nama_modis: 'CHILLER BEVERAGE' },
          { kode_modis: 'SNB08DO01546', nama_modis: 'SNACK BISCUIT' },
        ],
        last_updated: '2026-10-31',
      };
    },
    upload_modis_dialog: async () => {
      recordApi('upload_modis_dialog', arguments);
      return { success: true, total_racks: 29, total_placements: 1590, distinct_plu: 1557 };
    },
    get_lpp_snapshots: async () => {
      recordApi('get_lpp_snapshots', arguments);
      return {
        success: true,
        snapshots: [
          {
            id: 2,
            report_date: '2026-10-31',
            source_filename: 'LAPORAN POSISI PERSEDIAAN BY DIVISI (1).xls',
            total_sku: 1457,
            oos_count: 89,
            neg_stock_count: 8,
            dead_stock_count: 264,
            total_rp_mpp: 1507178,
          },
          {
            id: 1,
            report_date: '2026-09-30',
            source_filename: 'LAPORAN POSISI PERSEDIAAN BY DIVISI.xls',
            total_sku: 1443,
            oos_count: 72,
            neg_stock_count: 5,
            dead_stock_count: 210,
            total_rp_mpp: 1120000,
          },
        ],
      };
    },
    upload_lpp_divisi_dialog: async () => {
      recordApi('upload_lpp_divisi_dialog', arguments);
      return { success: true, report_date: '2026-10-31', total_sku: 1457 };
    },
    get_active_pb_session_info: async () => {
      recordApi('get_active_pb_session_info', arguments);
      return {
        success: true,
        has_session: true,
        session: {
          id: 1,
          session_date: '2026-10-31',
          session_label: 'LPP 31-10-2026',
          source_filename: 'LAPORAN POSISI PERSEDIAAN BY DIVISI (1).xls',
          total_items: 1457,
        },
      };
    },
    get_pb_data: async (periodId, cat, cls, urg, search, budget, stockFilter, channel, useSession, modisRack = 'ALL') => {
      recordApi('get_pb_data', arguments);
      const filtered = mockPbItemsAll.filter((it) => {
        if (modisRack && modisRack !== 'ALL' && it.kode_modis !== modisRack) return false;
        if (search && !it.plu.includes(search) && !it.name.toLowerCase().includes(String(search).toLowerCase())) return false;
        return true;
      });
      return {
        success: true,
        is_daily_session: true,
        lpp_snapshot: { report_date: '2026-10-31', source_filename: 'LAPORAN POSISI PERSEDIAAN BY DIVISI (1).xls' },
        modis_racks: [
          { kode_modis: 'BRE01O01489', nama_modis: 'BREAKFAST' },
          { kode_modis: 'CLB03TP02240', nama_modis: 'CHILLER BEVERAGE' },
          { kode_modis: 'SNB08DO01546', nama_modis: 'SNACK BISCUIT' },
        ],
        metrics: {
          total_estimasi_budget: filtered.reduce((a, b) => a + b.rekomendasi_order * b.unit_price, 0),
          total_order_units: filtered.reduce((a, b) => a + b.rekomendasi_order, 0),
          total_oos: 1,
          total_safety_kritis: 2,
          total_reorder: 2,
          total_overload: 0,
          total_overload_capital: 0,
        },
        items: filtered,
      };
    },
    export_pb_excel: async () => {
      recordApi('export_pb_excel', arguments);
      return { success: true, path: 'mock_pb.xlsx' };
    },
    get_ttn_stock_tracking: async () => {
      recordApi('get_ttn_stock_tracking', arguments);
      const enriched = mockTtnItems.map((it) => ({
        ...it,
        ttn_jenis: persistedCategories[it.plu] || it.ttn_jenis,
        category_label: persistedCategories[it.plu] || it.category_label,
      }));
      return {
        success: true,
        dates: ['2026-10-31', '2026-09-30'],
        selected_date: '2026-10-31',
        kpi: {
          total_sku: enriched.length,
          in_stock_sku: enriched.filter((x) => x.qty_stock > 0).length,
          oos_sku: enriched.filter((x) => x.qty_stock <= 0).length,
          deficit_sku: enriched.filter((x) => x.qty_stock < 0).length,
          oos_rate_pct: 66.7,
          total_sales: 649000,
          total_stock_qty: 5,
        },
        items: enriched,
      };
    },
    save_custom_category: async (plu, code, label) => {
      recordApi('save_custom_category', arguments);
      persistedCategories[String(plu)] = label || code;
      return { success: true, saved_count: 1 };
    },
    save_custom_categories: async (mappings) => {
      recordApi('save_custom_categories', arguments);
      (mappings || []).forEach((m) => {
        persistedCategories[String(m.plu)] = m.category_label || m.category_code;
      });
      return { success: true, saved_count: (mappings || []).length };
    },
    save_custom_categories_batch: async (mappings) => {
      recordApi('save_custom_categories_batch', arguments);
      (mappings || []).forEach((m) => {
        persistedCategories[String(m.plu)] = m.category_label || m.category_code;
      });
      return { success: true, saved_count: (mappings || []).length };
    },
    export_ttn_stock_excel: async () => {
      recordApi('export_ttn_stock_excel', arguments);
      return { success: true, path: 'mock_ttn.xlsx' };
    },
    get_planogram_audit: async (periodScope = 'LAST_3', excludeSpecial = false) => {
      recordApi('get_planogram_audit', [periodScope, excludeSpecial]);
      const racks = [
        { kode_modis: 'BRE01O01489', nama_modis: 'BREAKFAST', is_special: false, total_sku: 72, productive_count: 40, slow_c_count: 14, dead_count: 18, efficiency_pct: 55.6, dead_pct: 25.0, total_sales: 12000000, sales_per_sku: 166667, dead_capital_rp: 293395, rack_grade: 'EVALUASI', rack_grade_label: '🟡 Evaluasi' },
        { kode_modis: 'YCGFO02026', nama_modis: 'Y/CHOCIE GRILL FOOD', is_special: true, total_sku: 9, productive_count: 2, slow_c_count: 0, dead_count: 7, efficiency_pct: 22.2, dead_pct: 77.8, total_sales: 2957000, sales_per_sku: 328556, dead_capital_rp: 283050, rack_grade: 'KRITIS', rack_grade_label: '🔴 Kritis' },
      ].filter((r) => !excludeSpecial || !r.is_special);
      const items = [
        { plu: '0065260', plu_norm: '65260', name: 'INDOCAFE COFFEEMIX 30X20G', kode_modis: 'BRE01O01489', nama_modis: 'BREAKFAST', all_racks: ['BRE01O01489'], location_label: 'BRE01O01489 • S2-U4', pareto_history: '0 bln', total_sales: 0, qty_stock: 6, has_lpp_row: true, dead_capital_rp: 293395, audit_status: 'REMOVE_OR_CLEAR', sub_status: 'DEAD_WITH_STOCK', sub_label: '💀 Mati + Ada Stok', action_suggestion: 'Obral habiskan stok' },
        { plu: '9005861', plu_norm: '9005861', name: 'TESSA TOILET TISS.04', kode_modis: 'NON_MODIS', nama_modis: 'Non-MODIS (PAPER PRODUCT)', all_racks: ['NON_MODIS'], location_label: 'Non-MODIS (PAPER PRODUCT)', pareto_history: 'A-A-A', total_sales: 528000, qty_stock: 14, has_lpp_row: true, dead_capital_rp: 0, audit_status: 'ADD_TO_RACK', sub_status: 'ADD_TO_RACK', sub_label: '⭐ Bintang Non-MODIS', action_suggestion: 'Beri slot rak MODIS' },
        { plu: '0007770', plu_norm: '7770', name: 'K/API KOPI SPC.60GR', kode_modis: 'BRE01O01489', nama_modis: 'BREAKFAST', all_racks: ['BRE01O01489'], location_label: 'BRE01O01489 • S1-U2', pareto_history: 'A-A-A', total_sales: 650000, qty_stock: 10, has_lpp_row: true, dead_capital_rp: 0, audit_status: 'PRODUCTIVE', sub_status: 'PRODUCTIVE', sub_label: '✅ Produktif A/B', action_suggestion: 'Pertahankan slot' },
      ];
      return {
        success: true,
        has_modis: true,
        has_lpp: true,
        latest_lpp_date: '2026-10-31',
        periods_used: [{ id: 1, period_label: 'Agustus 2026', days_span: 31, period_type: 'MONTHLY_FULL' }],
        total_audit_days: 31,
        kpi: { total_modis_sku: 81, active_racks: racks.length, productive_count: 42, efficiency_pct: 51.9, dead_count: 25, dead_with_stock_count: 10, total_dead_capital_rp: 576445, slow_c_count: 14, star_non_modis_count: 1 },
        rack_scorecards: racks,
        items,
      };
    },
    export_planogram_audit_excel: async (periodScope = 'LAST_3', modisRack = 'ALL', auditTab = 'ALL', searchQuery = '', excludeSpecial = false) => {
      recordApi('export_planogram_audit_excel', [periodScope, modisRack, auditTab, searchQuery, excludeSpecial]);
      return { success: true, path: 'mock_planogram_audit.xlsx', total_racks: 2, total_items: 3 };
    },
    get_available_years: async () => {
      recordApi('get_available_years', arguments);
      return { success: true, years: [2026] };
    },
    search_trend_items: async () => {
      recordApi('search_trend_items', arguments);
      return {
        success: true,
        items: [
          { plu: '0007770', name: 'K/API KOPI SPC.60GR', pareto_class: 'A', sales_amount: 212500, qty_sold: 25, is_74: false },
        ],
      };
    },
    get_item_trend: async (plu, year) => {
      recordApi('get_item_trend', arguments);
      const months = ['Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des'];
      const vals = [900000, 950000, 1020000, 980000, 1100000, 1150000, 1250000, 1260000, 1180000, 1300000, 1200000, 1350000];
      return {
        success: true,
        plu: '0007770',
        item_name: 'K/API KOPI SPC.60GR',
        year: year || 2026,
        department: 'Minuman Kemasan',
        category_label: 'Minuman Kemasan',
        modis_location: 'BRE01O01489 • S5-U5',
        lpp_stock_status: 'Stok LPP: 9 Pcs (Aman)',
        lpp_qty_akhir: 9,
        points: months.map((m, idx) => ({
          month: idx + 1,
          month_label: m,
          has_data: true,
          sales_amount: vals[idx],
          qty_sold: Math.round(vals[idx] / 8500),
          pareto_class: idx >= 6 ? 'A' : 'B',
        })),
        recommendation: {
          trend_type: 'UP',
          badge_text: 'NAIK',
          headline: 'Tren Penjualan Positif',
          action: 'Pertahankan stok di rak BRE01O01489.',
        },
      };
    },
  };

  const windowListeners = {};
  const sandbox = {
    console: {
      log: () => {},
      info: () => {},
      warn: () => {},
      error: (...args) => consoleErrors.push(args.map(String).join(' ')),
    },
    document: doc,
    navigator: {
      clipboard: {
        writeText: async (txt) => {
          clipboardLog.push(String(txt));
        },
      },
    },
    location: { href: 'file:///index.html' },
    confirm: () => true,
    alert: () => {},
    setTimeout: mockSetTimeout,
    clearTimeout: mockClearTimeout,
    Option: function MockOption(text, value = '', defaultSelected = false, selected = false) {
      const opt = doc.createElement('option');
      opt.textContent = text;
      opt.value = value !== undefined ? String(value) : String(text);
      opt.selected = Boolean(defaultSelected || selected);
      return opt;
    },
    Event: function MockEvent(type, opts = {}) {
      this.type = type;
      Object.assign(this, opts);
    },
    pywebview: { api: apiBridge },
    addEventListener: (type, fn) => {
      if (!windowListeners[type]) windowListeners[type] = [];
      windowListeners[type].push(fn);
    },
    dispatchEvent: (evt) => {
      const e = typeof evt === 'string' ? { type: evt } : evt;
      (windowListeners[e.type] || []).forEach((fn) => fn(e));
    },
    Array, Object, String, Number, Boolean, Math, Date, JSON, RegExp, Set, Map, Promise, Error,
    parseInt, parseFloat, isNaN, isFinite, encodeURIComponent, decodeURIComponent,
  };
  sandbox.window = sandbox;
  sandbox.self = sandbox;
  sandbox.globalThis = sandbox;

  const ctx = vm.createContext(sandbox);
  doc.inlineExecutor = (code, thisEl, eventObj) => {
    try {
      ctx.__inlineEl = thisEl;
      ctx.__inlineEvent = eventObj;
      const wrapped = `(function(event){ ${code} }).call(__inlineEl, __inlineEvent)`;
      vm.runInContext(wrapped, ctx);
    } catch (err) {
      runtimeErrors.push(`Inline handler [${code}]: ${err && err.stack ? err.stack : err}`);
    }
  };

  // Load <script src="..."> tags in exact HTML order
  const scriptRe = /<script\s+[^>]*src=["']([^"']+)["'][^>]*>/gi;
  const scriptPaths = [];
  let sm;
  while ((sm = scriptRe.exec(html)) !== null) {
    scriptPaths.push(sm[1]);
  }
  assert.ok(scriptPaths.length >= 8, `Expected >= 8 script tags, found ${scriptPaths.length}`);

  for (const relSrc of scriptPaths) {
    const absScript = path.join(FRONTEND_DIR, relSrc.replace(/\//g, path.sep));
    assert.ok(fs.existsSync(absScript), `Referenced script missing: ${absScript}`);
    const code = fs.readFileSync(absScript, 'utf8');
    try {
      vm.runInContext(code, ctx, { filename: relSrc });
    } catch (err) {
      runtimeErrors.push(`Loading ${relSrc}: ${err && err.stack ? err.stack : err}`);
    }
  }

  // Boot app
  doc.dispatchEvent({ type: 'DOMContentLoaded' });
  sandbox.dispatchEvent({ type: 'pywebviewready' });
  await flushMicrotasks();
  await flushTimers(500);

  // -------------------------------------------------------------------------
  // Scenario 1: Contextual Header Period Dropdown
  // -------------------------------------------------------------------------
  const periodSelect = doc.getElementById('global-period-select');
  assert.ok(periodSelect, '#global-period-select must exist');

  ctx.switchNav('dashboard');
  await flushMicrotasks();
  assert.ok(isElementVisible(periodSelect), 'Period dropdown must be visible on dashboard');

  ctx.switchNav('pareto');
  await flushMicrotasks();
  assert.ok(isElementVisible(periodSelect), 'Period dropdown must be visible on pareto');

  ctx.switchNav('pb');
  await flushMicrotasks();
  assert.strictEqual(isElementVisible(periodSelect), false, 'Period dropdown must be hidden on pb');

  ctx.switchNav('trend');
  await flushMicrotasks();
  assert.strictEqual(isElementVisible(periodSelect), false, 'Period dropdown must be hidden on trend');

  ctx.switchNav('dashboard');
  await flushMicrotasks();
  assert.ok(isElementVisible(periodSelect), 'Period dropdown must reappear on dashboard');

  // Invalid nav target must not throw
  ctx.switchNav('nonexistent_view_xyz');
  await flushMicrotasks();

  // -------------------------------------------------------------------------
  // Scenario 2: #periods-modal MODIS Status & Upload
  // -------------------------------------------------------------------------
  ctx.openPeriodsModal();
  await flushMicrotasks();
  const periodsModal = doc.getElementById('periods-modal');
  assert.ok(periodsModal, '#periods-modal must exist');
  assert.ok(isElementVisible(periodsModal), '#periods-modal should be visible after openPeriodsModal()');
  const modalHtml = periodsModal.innerHTML.toLowerCase();
  assert.ok(modalHtml.includes('modis'), '#periods-modal must contain MODIS panel');

  const modisBtn = periodsModal.querySelectorAll('button').find((b) => {
    const oc = (b.getAttribute('onclick') || '').toLowerCase();
    const txt = b.textContent.toLowerCase();
    return oc.includes('modis') || txt.includes('modis');
  });
  assert.ok(modisBtn, '#periods-modal must have a MODIS upload button');
  modisBtn.click();
  await flushMicrotasks();
  assert.ok(
    apiCallLog.some((c) => c.method === 'upload_modis_dialog'),
    'Clicking MODIS upload button must invoke upload_modis_dialog'
  );
  ctx.closePeriodsModal();

  // -------------------------------------------------------------------------
  // Scenario 3: Dashboard SVG Chart Point + Top/Flop 50
  // -------------------------------------------------------------------------
  const compCard = doc.getElementById('dash-monthly-comparison-card');
  assert.ok(compCard, '#dash-monthly-comparison-card must exist');
  const dashSvg = compCard.querySelector('svg');
  assert.ok(dashSvg, 'Dashboard comparison card must render an <svg> Chart Point');
  const dashCircles = dashSvg.querySelectorAll('circle');
  assert.ok(dashCircles.length >= 3, 'Dashboard SVG Chart Point must render monthly <circle> nodes');
  assert.ok(
    compCard.innerHTML.toLowerCase().includes('mom') || compCard.innerHTML.includes('%'),
    'Dashboard Chart Point must render % MoM information'
  );

  // Check simplified Lokasi Rak / Jalur column & 4 compact pills in Dashboard (v3.5)
  const dashHtmlText = doc.getElementById('view-dashboard').innerHTML;
  assert.ok(dashHtmlText.includes('Lokasi Rak / Jalur'), 'Dashboard table must include Lokasi Rak / Jalur column');
  assert.strictEqual(doc.getElementById('btn-dash-filter-top50'), null, 'Dashboard must not duplicate Top 50 button');
  assert.strictEqual(doc.getElementById('btn-dash-filter-flop50'), null, 'Dashboard must not duplicate Flop 50 button');
  if (typeof ctx.setDashboardTableFilter === 'function') {
    const dashFilterBtns = doc.getElementById('dash-table-filter-pills').querySelectorAll('button');
    assert.strictEqual(dashFilterBtns.length, 4, 'Dashboard must expose exactly 4 compact filter pills');
    for (const btn of dashFilterBtns) {
      btn.click();
      await flushMicrotasks();
    }
  }

  // -------------------------------------------------------------------------
  // Scenario 4: PB Indogrosir Sub-Tab (No Checkboxes, Override, Copy PLU, MODIS)
  // -------------------------------------------------------------------------
  ctx.switchNav('pb');
  await flushMicrotasks();
  if (typeof ctx.switchPbSubTab === 'function') {
    ctx.switchPbSubTab('indogrosir');
    await flushMicrotasks();
  }
  const pbBody = doc.getElementById('pb-table-body');
  assert.ok(pbBody, '#pb-table-body must exist');
  assert.strictEqual(
    pbBody.querySelectorAll('input[type="checkbox"]').length,
    0,
    'PB Indogrosir table must have ZERO checkboxes'
  );
  assert.ok(pbBody.innerHTML.includes('0007770'), 'PB table must render 7-digit PLU 0007770');

  // Verify qty_sold=0 item has Order = 0
  const pbInputs = pbBody.querySelectorAll('input[type="number"]');
  assert.ok(pbInputs.length >= 2, 'PB table must render inline Order (Pcs) inputs');
  const deadInput = pbInputs.find((inp) => String(inp.value) === '0');
  assert.ok(deadInput, 'qty_sold=0 item must have Order = 0');

  // Inline override 0007770 -> 24
  const kopiInput = pbInputs[0];
  kopiInput.value = '24';
  kopiInput.dispatchEvent({ type: 'input', target: kopiInput });
  kopiInput.dispatchEvent({ type: 'change', target: kopiInput });
  await flushMicrotasks();
  const footerBudget = doc.getElementById('pb-footer-budget');
  assert.ok(footerBudget && footerBudget.textContent.includes('Rp'), 'PB footer budget must update live');

  // Row Copy button
  const rowCopyBtn = pbBody.querySelectorAll('button').find((b) =>
    b.textContent.includes('Copy') || (b.getAttribute('onclick') || '').toLowerCase().includes('copy')
  );
  assert.ok(rowCopyBtn, 'PB row must have a Copy PLU button');
  rowCopyBtn.click();
  await flushMicrotasks();
  assert.ok(
    clipboardLog.some((txt) => txt === '0007770'),
    `Row Copy must preserve leading zeros ('0007770'), got: ${JSON.stringify(clipboardLog)}`
  );

  // Toolbar Copy Semua PLU Order
  const pbPanel = doc.getElementById('pb-panel-indogrosir');
  const copyAllBtn = pbPanel.querySelectorAll('button').find((b) =>
    b.textContent.toLowerCase().includes('copy semua')
  );
  assert.ok(copyAllBtn, 'PB toolbar must have Copy Semua PLU Order button');
  copyAllBtn.click();
  await flushMicrotasks();

  // MODIS rack filter
  const modisSelect = pbPanel.querySelectorAll('select').find((s) =>
    (s.id || '').toLowerCase().includes('modis') || (s.getAttribute('onchange') || '').toLowerCase().includes('modis')
  );
  assert.ok(modisSelect, 'PB toolbar must include MODIS rack filter select');
  modisSelect.value = 'BRE01O01489';
  modisSelect.dispatchEvent({ type: 'change', target: modisSelect });
  await flushMicrotasks();

  // -------------------------------------------------------------------------
  // Scenario 5: TTN Sub-Tab (Checkboxes, Quick-Select, 10-Option Jenis Barang, Export)
  // -------------------------------------------------------------------------
  ctx.switchPbSubTab('ttn');
  await flushMicrotasks();
  const ttnBody = doc.getElementById('ttn-table-body');
  assert.ok(ttnBody, '#ttn-table-body must exist');
  assert.strictEqual(
    ttnBody.querySelectorAll('input[type="number"]').length,
    0,
    'TTN table must have ZERO Qty Order number inputs'
  );
  const ttnCheckboxes = ttnBody.querySelectorAll('input[type="checkbox"]');
  assert.ok(ttnCheckboxes.length >= 3, 'TTN rows must have checkboxes');

  // Simplified TTN selection (v3.5): filter OOS pill + header Select All checkbox
  const ttnPanel = doc.getElementById('pb-panel-ttn');
  const quickBtns = ttnPanel.querySelectorAll('button');
  assert.strictEqual(doc.getElementById('btn-ttn-select-oos'), null, 'Redundant Pilih Semua OOS button must be removed');
  const oosPill = doc.getElementById('ttn-pill-oos');
  assert.ok(oosPill, 'TTN panel must expose Habis (OOS) pill');
  oosPill.click();
  await flushMicrotasks();
  ctx.toggleSelectAllTtn(true);
  await flushMicrotasks();

  // 10-option Jenis Barang dropdown
  const jenisSelect = ttnBody.querySelector('select');
  assert.ok(jenisSelect, 'TTN row must have Jenis Barang <select>');
  const optTexts = jenisSelect.options.map((o) => o.textContent.trim());
  for (const reqOpt of REQUIRED_TTN_JENIS_BARANG) {
    assert.ok(
      optTexts.some((t) => t.includes(reqOpt)),
      `TTN Jenis Barang dropdown missing required option "${reqOpt}"`
    );
  }
  const targetOpt = jenisSelect.options.find(
    (o) => o.value === 'Minuman' || o.textContent.trim().includes('Minuman')
  );
  assert.ok(targetOpt, 'TTN Jenis Barang dropdown must contain a Minuman option');
  jenisSelect.value = targetOpt.value;
  jenisSelect.dispatchEvent({ type: 'change', target: jenisSelect });
  await flushMicrotasks();
  assert.ok(
    apiCallLog.some((c) => c.method === 'save_custom_category' || c.method === 'save_custom_categories' || c.method === 'save_custom_categories_batch'),
    'Changing TTN Jenis Barang dropdown must trigger persistent save API'
  );

  // Checked-only export
  const ttnExportBtn = doc.getElementById('btn-ttn-export') || quickBtns.find((b) => b.textContent.toLowerCase().includes('ekspor'));
  assert.ok(ttnExportBtn, 'TTN export button must exist');
  ttnExportBtn.click();
  await flushMicrotasks();
  const ttnExportCall = apiCallLog.find((c) => c.method === 'export_ttn_stock_excel');
  assert.ok(ttnExportCall, 'Clicking Ekspor Excel TTN must invoke export_ttn_stock_excel');

  // -------------------------------------------------------------------------
  // Scenario 6: Audit Rak & Planogram MODIS Sub-Tab (v3.5 — pengganti Kesehatan Stok)
  // -------------------------------------------------------------------------
  const sidebarFooter = doc.querySelector('.sidebar-footer');
  assert.ok(sidebarFooter && sidebarFooter.textContent.includes('v3.0'), 'Sidebar footer must show v3.0');

  const planoSubBtn = doc.getElementById('btn-pb-subtab-planogram');
  assert.ok(planoSubBtn, 'View PB must expose Audit Rak & Planogram sub-tab button');
  assert.strictEqual(doc.getElementById('btn-pb-subtab-health'), null, 'Old Kesehatan Stok sub-tab must be removed');
  planoSubBtn.click();
  await flushMicrotasks();
  assert.ok(
    apiCallLog.some((c) => c.method === 'get_planogram_audit'),
    'Opening Audit Rak sub-tab must invoke get_planogram_audit'
  );

  const planoTbody = doc.getElementById('planogram-table-body');
  const planoScoreBody = doc.getElementById('planogram-scorecard-body');
  assert.ok(planoTbody && planoTbody.innerHTML.includes('INDOCAFE'), 'Default REMOVE_OR_CLEAR tab must render dead MODIS items');
  assert.ok(planoScoreBody && planoScoreBody.innerHTML.includes('BRE01O01489'), 'Rapor Rak scorecard must render MODIS racks');

  // Switch to Bintang Non-MODIS tab
  ctx.setPlanogramActionTab('ADD_TO_RACK');
  assert.ok(planoTbody.innerHTML.includes('TESSA TOILET'), 'ADD_TO_RACK tab must render Non-MODIS stars');

  // Search filter + Export Audit Excel
  const planoSearchInp = doc.getElementById('planogram-search-input');
  planoSearchInp.value = 'TESSA';
  ctx.currentPlanogramSearch = 'tessa';
  ctx.applyPlanogramFilters();
  const planoExportBtn = doc.getElementById('btn-planogram-export');
  assert.ok(planoExportBtn, 'Audit Rak sub-tab must have Ekspor Audit Excel button');
  planoExportBtn.click();
  await flushMicrotasks();
  const lastPlanoExport = apiCallLog.filter((c) => c.method === 'export_planogram_audit_excel').pop();
  assert.ok(lastPlanoExport, 'Clicking Ekspor Audit Excel must invoke export_planogram_audit_excel');
  assert.strictEqual(lastPlanoExport.args[2], 'ADD_TO_RACK', 'export_planogram_audit_excel must forward active tab');
  assert.strictEqual(lastPlanoExport.args[3], 'tessa', 'export_planogram_audit_excel must forward search query');

  // Verify LPP_QTY upload after LPP_BY_DIVISI snapshot (is_lpp_divisi_basis === false) shows Laporan Stok Harian Aktif
  vm.runInContext(`
    globalThis.__prevPbData = currentPbData;
    globalThis.__prevPbSession = activePbSession;
    globalThis.__prevPbUseDaily = pbUseDailySession;
    currentPbData = {
      ...(currentPbData || {}),
      is_daily_session: true,
      is_lpp_divisi_basis: false,
      lpp_snapshot: { report_date: '2026-10-31', source_filename: 'LPP_DIV.xls' },
    };
    activePbSession = {
      id: 2,
      session_date: '2026-11-01',
      source_filename: 'lpp_qty_harian.xls',
      total_items: 500,
    };
    pbUseDailySession = true;
    updatePbSourceBanner();
  `, ctx);
  const pbBannerTitle = doc.getElementById('pb-source-title');
  assert.ok(
    pbBannerTitle && pbBannerTitle.textContent.includes('Laporan Stok Harian Aktif'),
    `is_lpp_divisi_basis=false must display Laporan Stok Harian Aktif, got: ${pbBannerTitle ? pbBannerTitle.textContent : ''}`
  );
  vm.runInContext(`
    currentPbData = globalThis.__prevPbData;
    activePbSession = globalThis.__prevPbSession;
    pbUseDailySession = globalThis.__prevPbUseDaily;
    delete globalThis.__prevPbData;
    delete globalThis.__prevPbSession;
    delete globalThis.__prevPbUseDaily;
    updatePbSourceBanner();
  `, ctx);

  // -------------------------------------------------------------------------
  // Scenario 7: Tren 12 Bulan SVG, Crosshair & Collision Avoidance
  // -------------------------------------------------------------------------
  ctx.switchNav('trend');
  await flushMicrotasks();
  const trendInput = doc.getElementById('trend-smart-search');
  trendInput.value = 'Kopi';
  ctx.onTrendSmartSearchInput('Kopi');
  await flushTimers(300);
  const dropdown = doc.getElementById('trend-autocomplete-dropdown');
  assert.ok(dropdown && dropdown.querySelectorAll('.trend-search-item').length >= 1, 'Trend autocomplete must populate items');

  // Verify BUG-1: PLU_74 / GROSIR_74 without is_74 and with is_74 render Fresh Titan
  ctx.renderTrendAutocompleteDropdown([
    {
      plu: '7400270', name: 'TITAN PLU74 NO FLAG', pareto_class: 'A',
      sales_amount: 120000, qty_sold: 10, category_type: 'PLU_74', category_code: 'GROSIR_74',
    },
    {
      plu: '7400010', name: 'TITAN WITH IS74', pareto_class: 'B',
      sales_amount: 85000, qty_sold: 5, is_74: true,
    },
    {
      plu: '0007770', name: 'K/API KOPI SPC.60GR', pareto_class: 'A',
      sales_amount: 212500, qty_sold: 25, is_74: false, category_type: 'REGULER_DC', category_code: 'MINUMAN',
    },
  ]);
  const trendDropItems = dropdown.querySelectorAll('.trend-search-item');
  assert.strictEqual(trendDropItems.length, 3, 'Expected 3 trend autocomplete regression items');
  assert.ok(
    trendDropItems[0].innerHTML.includes('Fresh Titan') && !trendDropItems[0].innerHTML.includes('Reguler DC'),
    'PLU_74 item without is_74 must display Fresh Titan'
  );
  assert.ok(
    trendDropItems[1].innerHTML.includes('Fresh Titan'),
    'Item with is_74=true must display Fresh Titan'
  );
  assert.ok(
    trendDropItems[2].innerHTML.includes('Reguler DC'),
    'REGULER_DC item must display Reguler DC'
  );

  await ctx.loadTrendForItem('0007770', 2026);
  await flushMicrotasks();
  const trendSvg = doc.getElementById('trend-svg');
  assert.ok(trendSvg && trendSvg.children.length > 5, '#trend-svg must render chart elements');
  assert.ok(
    trendSvg.innerHTML.toLowerCase().includes('crosshair') || trendSvg.querySelectorAll('line').length >= 2,
    '#trend-svg must render crosshair / guide lines'
  );

  const trendViewText = doc.getElementById('view-trend').innerHTML;
  assert.ok(trendViewText.includes('BRE01O01489'), 'Trend view must display MODIS rack location');

  // -------------------------------------------------------------------------
  // Scenario 7b: Analisis Pareto v3.1 MODIS Pills, Filter Rak, Productivity Panel & Copy PLU
  // -------------------------------------------------------------------------
  ctx.switchNav('pareto');
  await flushMicrotasks();

  const paretoBody = doc.getElementById('pareto-table-body');
  assert.ok(paretoBody && paretoBody.innerHTML.includes('BRE • S5-U5'), 'Pareto table must render MODIS rack pill');
  assert.ok(paretoBody.innerHTML.includes('+1 rak'), 'Pareto table must render +N rak badge for multi-rack items');
  assert.ok(paretoBody.innerHTML.includes('OOS'), 'Pareto table must render LPP OOS badge');
  assert.ok(paretoBody.innerHTML.includes('Non-MODIS'), 'Pareto table must mark unmapped items as Non-MODIS');

  // Toggle collapsible Rack Productivity Summary panel
  ctx.toggleParetoRackSummary();
  const rackSummaryEl = doc.getElementById('pareto-rack-summary-container');
  assert.ok(rackSummaryEl && rackSummaryEl.innerHTML.includes('BRE') && rackSummaryEl.innerHTML.includes('Non-MODIS'), 'Rack productivity summary cards must render when expanded');

  // Filter by NON_MODIS
  const paretoModisSel = doc.getElementById('pareto-modis-select');
  assert.ok(paretoModisSel, '#pareto-modis-select must exist');
  paretoModisSel.value = 'NON_MODIS';
  await ctx.onParetoModisChange();
  assert.strictEqual(paretoBody.querySelectorAll('tr').length, 1, 'NON_MODIS filter must show only unmapped item');

  // Reset MODIS filter and test Copy PLU in Pareto
  paretoModisSel.value = 'ALL';
  await ctx.onParetoModisChange();
  await ctx.copySingleParetoPlu('0007770', null);
  assert.ok(clipboardLog.includes('0007770'), 'copySingleParetoPlu must preserve 7-digit leading zero PLU');

  // -------------------------------------------------------------------------
  // Scenario 8: Zero Runtime / Console Errors
  // -------------------------------------------------------------------------
  assert.deepStrictEqual(runtimeErrors, [], `Runtime errors detected: ${runtimeErrors.join(' | ')}`);
  assert.deepStrictEqual(consoleErrors, [], `Console errors detected: ${consoleErrors.join(' | ')}`);

  console.log(
    JSON.stringify({
      status: 'PASS',
      scriptsLoaded: scriptPaths.length,
      apiCallsRecorded: apiCallLog.length,
      clipboardEntries: clipboardLog,
      runtimeErrors: runtimeErrors.length,
      consoleErrors: consoleErrors.length,
    })
  );
}

if (require.main === module) {
  runUiVerification().catch((err) => {
    console.error('UI_OFFLINE_VERIFY_FAILED:', err && err.stack ? err.stack : err);
    process.exit(1);
  });
}

module.exports = {
  VOID_TAGS,
  W3C_NS_ALLOWLIST,
  KNOWN_CDN_PATTERNS,
  stripCommentsPreservingStrings,
  scanFrontendDirExternalUrls,
  verifyOfflineAssets,
  MockElement,
  MockTextNode,
  MockDocument,
  matchesSingleCompound,
  matchesSimpleSelector,
  isElementVisible,
  runUiVerification,
};

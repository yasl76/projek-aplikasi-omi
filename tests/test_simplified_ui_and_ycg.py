"""
Opaque-Box 4-Tier E2E Test Suite for Simplified UI, PKM Enrichment, PB Indogrosir,
TTN OOS-First Stock Tracking, YCG Exclusion, and Backend/Frontend Optimization.

Derived strictly from:
- ORIGINAL_REQUEST.md (R1-R5)
- PROJECT.md (§ Feature Inventory & § Interface Contracts)
- TEST_INFRA.md (Tier 1-4 Coverage Thresholds)

Strict Isolation Guarantees:
- Every SQLite test class isolates DB operations inside `tempfile.mkdtemp()` via `set_db_path()` + `init_db()`.
- Production DB (`data/pareto_store.db`) SHA-256 and file size are verified invariant before & after every class.
- `is_ycg_excluded` is never imported at module top-level so `unittest discover` stays safe during parallel dev.
"""

import ast
import contextlib
import hashlib
import inspect
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from html.parser import HTMLParser
from unittest.mock import MagicMock, patch

import openpyxl
import pandas as pd

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import src.api as api_module
import src.category_engine as category_engine
import src.database as db_module
import src.pb_engine as pb_engine
from src.api import JsApi
from src.database import (
    get_active_pb_session,
    get_all_periods,
    get_connection,
    get_custom_product_categories,
    get_latest_items_lookup,
    get_pb_session_items,
    get_period_items,
    get_ttn_stock_tracking_data,
    init_db,
    save_custom_product_categories_batch,
    save_pb_session,
    save_period_data,
    save_ttn_stock_records_batch,
    set_db_path,
)
from src.pb_engine import calculate_pb_recommendations, export_pb_excel

PROD_DB_PATH = os.path.join(REPO_ROOT, 'data', 'pareto_store.db')
FRONTEND_DIR = os.path.join(REPO_ROOT, 'frontend')
INDEX_HTML_PATH = os.path.join(FRONTEND_DIR, 'index.html')
STYLE_CSS_PATH = os.path.join(FRONTEND_DIR, 'css', 'style.css')
JS_DIR = os.path.join(FRONTEND_DIR, 'js')
REAL_LPP_XLS_PATH = os.path.join(REPO_ROOT, 'data', 'lpp okt.xls')
REAL_PARETO_AUG_XLS_PATH = os.path.join(REPO_ROOT, 'Laporan Pareto Aug.xls')

STANDARD_CAT_CODES = {
    'GROSIR_74', 'ROKOK', 'MINUMAN', 'SEMBAKO',
    'SNACK', 'PERSONAL_CARE', 'HOME_CARE', 'GENERAL',
}

REMOVED_DOM_IDS = [
    'view-recap',
    'view-ttn',
    'view-periods',
    'friday-smart-banner',
    'radar-alert-card',
    'whatsapp-modal',
    'pareto-portfolio-card',
    'pareto-qual-pills',
    'pareto-category-pills',
    'trend-class-pills',
    'trend-cat-pills',
    'recap-start-select',
    'recap-end-select',
    'pareto-prefix-select',
    'trend-item-select',
]

VOID_HTML_TAGS = {
    'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input',
    'link', 'meta', 'param', 'source', 'track', 'wbr',
}


def sha256_file(path):
    if not os.path.exists(path):
        return None
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def read_text_utf8(path):
    with open(path, 'r', encoding='utf-8') as f:
        return f.read()


def get_is_ycg_excluded_fn():
    fn = getattr(category_engine, 'is_ycg_excluded', None)
    if fn is None:
        raise AssertionError('src.category_engine.is_ycg_excluded is not implemented yet')
    return fn


def make_mock_window(dialog_return=None):
    win = MagicMock()
    win.create_file_dialog.return_value = dialog_return
    return win


def write_synthetic_excel(path, rows, headers=None, banner_rows=None):
    """Creates a synthetic .xlsx workbook cleanly and closes the workbook handle."""
    if headers is None:
        headers = ['No', 'PLU', 'Nama Barang', 'Qty', 'Harga', 'Penjualan', 'Stok', 'PKM']
    wb = openpyxl.Workbook()
    try:
        ws = wb.active
        row_cursor = 1
        if banner_rows:
            for b_row in banner_rows:
                if isinstance(b_row, (list, tuple)):
                    for c_idx, val in enumerate(b_row, 1):
                        ws.cell(row=row_cursor, column=c_idx, value=val)
                else:
                    ws.cell(row=row_cursor, column=1, value=str(b_row))
                row_cursor += 1
        for c_idx, h in enumerate(headers, 1):
            ws.cell(row=row_cursor, column=c_idx, value=h)
        row_cursor += 1
        for r_idx, r in enumerate(rows, 1):
            if isinstance(r, dict):
                default_map = {
                    'No': r_idx,
                    'PLU': r.get('plu', ''),
                    'Nama Barang': r.get('name', ''),
                    'Qty': r.get('qty_sold', 0),
                    'Harga': r.get('unit_price', 0),
                    'Penjualan': r.get('sales_amount', 0),
                    'Stok': r.get('qty_stock', 0),
                    'PKM': r.get('pkm', 0),
                }
                for c_idx, h in enumerate(headers, 1):
                    val = r.get(h, default_map.get(h, ''))
                    ws.cell(row=row_cursor, column=c_idx, value=val)
            else:
                for c_idx, val in enumerate(r, 1):
                    ws.cell(row=row_cursor, column=c_idx, value=val)
            row_cursor += 1
        os.makedirs(os.path.dirname(path), exist_ok=True)
        wb.save(path)
    finally:
        wb.close()


def make_period_df(items):
    """Builds a valid DataFrame for save_period_data() without any TOTAL item names."""
    rows = []
    total_sales = sum(float(it.get('sales_amount', 0.0)) for it in items) or 1.0
    cum = 0.0
    sorted_items = sorted(items, key=lambda x: float(x.get('sales_amount', 0.0)), reverse=True)
    for idx, it in enumerate(sorted_items, 1):
        sa = float(it.get('sales_amount', 0.0))
        cum += (sa / total_sales) * 100.0
        p_cls = it.get('pareto_class')
        if not p_cls:
            p_cls = 'A' if cum <= 80.0 or idx == 1 else ('B' if cum <= 95.0 else 'C')
        rows.append({
            'no': idx,
            'plu': str(it['plu']),
            'name': str(it['name']),
            'qty_sold': float(it.get('qty_sold', 0.0)),
            'unit_price': float(it.get('unit_price', 0.0)),
            'sales_amount': sa,
            'qty_stock': float(it.get('qty_stock', 0.0)),
            'pkm': float(it.get('pkm', 0.0)),
            'pareto_class': p_cls,
            'cum_pct': round(min(100.0, cum), 2),
            'rank_no': idx,
            'category_code': it.get('category_code', 'GENERAL'),
            'category_label': it.get('category_label', 'Perlengkapan Lainnya / ATK'),
        })
    return pd.DataFrame(rows)


class DomTreeInspector(HTMLParser):
    """Non-brittle HTML tree/stack parser extracting IDs, navs, tables, selects, scripts & subtree text."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tag_stack = []
        self.id_counts = {}
        self.elements_by_id = {}
        self.elements_list = []
        self.nav_buttons = []
        self.mobile_nav_buttons = []
        self.script_srcs = []
        self.header_buttons = []
        self.header_ids = set()
        self.tables = []
        self.view_texts = {}
        self.select_options = {}
        self._table_stack = []
        self._current_select_id = None
        self._current_option = None

    def _current_ancestor_id(self, prefix):
        for tag, attrs in reversed(self.tag_stack):
            el_id = attrs.get('id', '')
            if el_id and el_id.startswith(prefix):
                return el_id
        return None

    def _in_tag(self, target_tag):
        return any(t == target_tag for t, _ in self.tag_stack)

    def _has_ancestor_class(self, cls_name):
        for _, attrs in self.tag_stack:
            classes = attrs.get('class', '').split()
            if cls_name in classes:
                return True
        return False

    def handle_starttag(self, tag, attrs):
        tag_l = tag.lower()
        attr_dict = {k.lower(): (v if v is not None else '') for k, v in attrs}
        classes = attr_dict.get('class', '').split()
        el_id = attr_dict.get('id', '').strip()

        if el_id:
            self.id_counts[el_id] = self.id_counts.get(el_id, 0) + 1
            self.elements_by_id[el_id] = {
                'tag': tag_l,
                'attrs': attr_dict,
                'classes': classes,
                'in_header': self._in_tag('header'),
                'view_id': self._current_ancestor_id('view-'),
                'panel_id': self._current_ancestor_id('pb-panel-'),
                'modal_id': self._current_ancestor_id('') if any(
                    'modal' in a.get('id', '') for _, a in self.tag_stack
                ) else None,
            }
            if self._in_tag('header'):
                self.header_ids.add(el_id)

        parent_id = None
        for _, p_attrs in reversed(self.tag_stack):
            if p_attrs.get('id'):
                parent_id = p_attrs['id']
                break

        self.elements_list.append({
            'id': el_id or None,
            'tag': tag_l,
            'classes': classes,
            'attrs': attr_dict,
            'parentId': parent_id,
            'inHeader': self._in_tag('header'),
        })

        if 'nav-btn' in classes:
            self.nav_buttons.append({
                'tag': tag_l,
                'data-nav': attr_dict.get('data-nav', ''),
                'onclick': attr_dict.get('onclick', ''),
                'classes': classes,
            })
        if 'mobile-nav-btn' in classes:
            self.mobile_nav_buttons.append({
                'tag': tag_l,
                'data-nav': attr_dict.get('data-nav', ''),
                'onclick': attr_dict.get('onclick', ''),
                'classes': classes,
            })
        if self._in_tag('header') and tag_l == 'button':
            self.header_buttons.append(attr_dict)

        if tag_l == 'script' and attr_dict.get('src'):
            self.script_srcs.append(attr_dict['src'])

        if tag_l == 'select' and el_id:
            self._current_select_id = el_id
            self.select_options.setdefault(el_id, [])

        if tag_l == 'option' and self._current_select_id:
            self._current_option = {
                'value': attr_dict.get('value', ''),
                'text': '',
                'selected': 'selected' in attr_dict,
            }

        if tag_l == 'table':
            modal_anc = None
            for _, a in reversed(self.tag_stack):
                aid = a.get('id', '')
                if 'modal' in aid:
                    modal_anc = aid
                    break
            self._table_stack.append({
                'id': el_id or None,
                'view_id': self._current_ancestor_id('view-'),
                'panel_id': self._current_ancestor_id('pb-panel-'),
                'modal_id': modal_anc,
                'has_table_container': self._has_ancestor_class('table-container'),
                'headers': [],
                'th_count': 0,
                'initial_colspans': [],
                'tbody_id': None,
                '_in_thead': False,
                '_in_th': False,
                '_cur_th_text': [],
            })
        elif self._table_stack:
            cur_tbl = self._table_stack[-1]
            if tag_l == 'thead':
                cur_tbl['_in_thead'] = True
            elif tag_l == 'th' and cur_tbl['_in_thead']:
                cur_tbl['_in_th'] = True
                cur_tbl['_cur_th_text'] = []
                cur_tbl['th_count'] += 1
            elif tag_l == 'tbody' and el_id:
                cur_tbl['tbody_id'] = el_id
            elif tag_l == 'td' and attr_dict.get('colspan'):
                try:
                    cur_tbl['initial_colspans'].append(int(attr_dict['colspan']))
                except ValueError:
                    pass

        if tag_l not in VOID_HTML_TAGS:
            self.tag_stack.append((tag_l, attr_dict))

    def handle_data(self, data):
        if self._current_option is not None:
            self._current_option['text'] += data
        if self._table_stack and self._table_stack[-1]['_in_th']:
            self._table_stack[-1]['_cur_th_text'].append(data)
        for _, attrs in self.tag_stack:
            aid = attrs.get('id', '')
            if aid.startswith('view-') or aid.startswith('pb-panel-') or 'modal' in aid:
                self.view_texts[aid] = self.view_texts.get(aid, '') + data

    def handle_endtag(self, tag):
        tag_l = tag.lower()
        if tag_l == 'option' and self._current_option is not None and self._current_select_id:
            self._current_option['text'] = self._current_option['text'].strip()
            self.select_options[self._current_select_id].append(self._current_option)
            self._current_option = None
        if tag_l == 'select':
            self._current_select_id = None

        if self._table_stack:
            cur_tbl = self._table_stack[-1]
            if tag_l == 'th' and cur_tbl['_in_th']:
                cur_tbl['headers'].append(''.join(cur_tbl['_cur_th_text']).strip())
                cur_tbl['_in_th'] = False
            elif tag_l == 'thead':
                cur_tbl['_in_thead'] = False
            elif tag_l == 'table':
                finished = self._table_stack.pop()
                finished.pop('_in_thead', None)
                finished.pop('_in_th', None)
                finished.pop('_cur_th_text', None)
                self.tables.append(finished)

        if tag_l not in VOID_HTML_TAGS:
            for idx in range(len(self.tag_stack) - 1, -1, -1):
                if self.tag_stack[idx][0] == tag_l:
                    del self.tag_stack[idx:]
                    break


def parse_index_html():
    html_text = read_text_utf8(INDEX_HTML_PATH)
    parser = DomTreeInspector()
    parser.feed(html_text)
    parser.close()
    return html_text, parser


NODE_VM_HARNESS = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const payload = JSON.parse(fs.readFileSync(0, 'utf8'));
const frontendDir = payload.frontendDir;
const domElementsSpec = payload.elements || [];
const scriptSrcs = payload.scriptSrcs || [];
const mockResponses = payload.mockResponses || {};
const userCode = payload.code || '';

class MockClassList {
  constructor(el) {
    this.el = el;
    this._set = new Set();
  }
  _syncFromClassName(clsStr) {
    this._set.clear();
    String(clsStr || '').split(/\s+/).filter(Boolean).forEach(c => this._set.add(c));
  }
  _syncToEl() {
    this.el._className = Array.from(this._set).join(' ');
  }
  add(...names) {
    names.forEach(n => { if (n) this._set.add(String(n)); });
    this._syncToEl();
  }
  remove(...names) {
    names.forEach(n => this._set.delete(String(n)));
    this._syncToEl();
  }
  toggle(name, force) {
    const n = String(name);
    if (force === true) { this._set.add(n); this._syncToEl(); return true; }
    if (force === false) { this._set.delete(n); this._syncToEl(); return false; }
    if (this._set.has(n)) { this._set.delete(n); this._syncToEl(); return false; }
    this._set.add(n); this._syncToEl(); return true;
  }
  contains(name) {
    return this._set.has(String(name));
  }
}

const byId = new Map();
const allNodes = [];

function parseAttrString(attrStr) {
  const attrs = {};
  const re = /([a-zA-Z0-9_:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/g;
  let m;
  while ((m = re.exec(attrStr)) !== null) {
    attrs[m[1].toLowerCase()] = m[2] !== undefined ? m[2] : (m[3] !== undefined ? m[3] : m[4]);
  }
  return attrs;
}

class MockElement {
  constructor(tagName, attrs = {}) {
    this.tagName = String(tagName || 'div').toUpperCase();
    this.attributes = { ...attrs };
    this._id = attrs.id || '';
    this._className = attrs.class || '';
    this.classList = new MockClassList(this);
    this.classList._syncFromClassName(this._className);
    this.style = {};
    if (attrs.style) {
      String(attrs.style).split(';').forEach(pair => {
        const idx = pair.indexOf(':');
        if (idx > 0) {
          const k = pair.slice(0, idx).trim().replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
          const v = pair.slice(idx + 1).trim();
          this.style[k] = v;
        }
      });
    }
    this.dataset = {};
    Object.keys(this.attributes).forEach(k => {
      if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        this.dataset[camel] = this.attributes[k];
      }
    });
    this.children = [];
    this.parentElement = null;
    this.parentNode = null;
    this.options = [];
    this.selectedIndex = 0;
    this.value = attrs.value !== undefined ? String(attrs.value) : '';
    this.disabled = Boolean(attrs.disabled !== undefined);
    this.checked = Boolean(attrs.checked !== undefined);
    this._textContent = '';
    this._rawInnerHTML = '';
    this._listeners = {};
    allNodes.push(this);
    if (this._id) byId.set(this._id, this);
  }
  get id() { return this._id; }
  set id(v) {
    if (this._id && byId.get(this._id) === this) byId.delete(this._id);
    this._id = String(v || '');
    this.attributes.id = this._id;
    if (this._id) byId.set(this._id, this);
  }
  get className() { return this._className; }
  set className(v) {
    this._className = String(v || '');
    this.attributes.class = this._className;
    this.classList._syncFromClassName(this._className);
  }
  setAttribute(k, v) {
    const kl = String(k).toLowerCase();
    const vs = String(v);
    this.attributes[kl] = vs;
    if (kl === 'id') this.id = vs;
    else if (kl === 'class') this.className = vs;
    else if (kl === 'value') this.value = vs;
    else if (kl.startsWith('data-')) {
      const camel = kl.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
      this.dataset[camel] = vs;
    }
  }
  getAttribute(k) {
    const kl = String(k).toLowerCase();
    if (kl === 'id') return this._id || null;
    if (kl === 'class') return this._className || null;
    if (kl === 'value') return this.value;
    return this.attributes[kl] !== undefined ? this.attributes[kl] : null;
  }
  appendChild(child) {
    if (!child) return child;
    child.parentElement = this;
    child.parentNode = this;
    this.children.push(child);
    if (this.tagName === 'SELECT' && child.tagName === 'OPTION') {
      this.options.push(child);
      if (this.options.length === 1 && !this.value) this.value = child.value;
      if (child.selected) this.value = child.value;
    }
    return child;
  }
  get textContent() {
    if (this.children.length === 0) return this._textContent;
    return this._textContent + this.children.map(c => c.textContent).join(' ');
  }
  set textContent(v) {
    this._textContent = String(v === null || v === undefined ? '' : v);
    this.children = [];
    this._rawInnerHTML = this._textContent;
  }
  get innerHTML() {
    if (this._rawInnerHTML && this.children.length === 0) return this._rawInnerHTML;
    return this.children.map(c => {
      const attrs = Object.entries(c.attributes).map(([k, v]) => `${k}="${v}"`).join(' ');
      return `<${c.tagName.toLowerCase()}${attrs ? ' ' + attrs : ''}>${c.innerHTML}</${c.tagName.toLowerCase()}>`;
    }).join('') || this._rawInnerHTML || this._textContent;
  }
  set innerHTML(html) {
    const s = String(html === null || html === undefined ? '' : html);
    this._rawInnerHTML = s;
    this.children = [];
    this._textContent = '';
    if (this.tagName === 'SELECT') this.options = [];
    if (!s) return;
    // Lightweight tag tree parser for fragments rendered into tbody / divs / selects
    const voidTags = new Set(['input', 'br', 'hr', 'img', 'meta', 'link']);
    const stack = [this];
    const tokenRe = /<\/?([a-zA-Z0-9-]+)([^>]*)>|([^<]+)/g;
    let m;
    while ((m = tokenRe.exec(s)) !== null) {
      if (m[3] !== undefined) {
        const txt = m[3].trim();
        if (txt && stack.length > 0) {
          const cur = stack[stack.length - 1];
          cur._textContent = cur._textContent ? (cur._textContent + ' ' + txt) : txt;
        }
        continue;
      }
      const rawTag = m[0];
      const tagName = m[1].toLowerCase();
      const attrStr = m[2] || '';
      const isClose = rawTag.startsWith('</');
      const isSelfClose = rawTag.endsWith('/>') || voidTags.has(tagName);
      if (isClose) {
        for (let i = stack.length - 1; i >= 1; i--) {
          if (stack[i].tagName.toLowerCase() === tagName) {
            stack.length = i;
            break;
          }
        }
      } else {
        const attrs = parseAttrString(attrStr);
        const child = new MockElement(tagName, attrs);
        stack[stack.length - 1].appendChild(child);
        if (!isSelfClose) stack.push(child);
      }
    }
  }
  addEventListener(ev, fn) {
    this._listeners[ev] = this._listeners[ev] || [];
    this._listeners[ev].push(fn);
  }
  contains(node) {
    if (node === this) return true;
    return this.children.some(c => c.contains(node));
  }
  closest(sel) {
    let cur = this;
    while (cur) {
      if (matchesSimpleSelector(cur, sel)) return cur;
      cur = cur.parentElement;
    }
    return null;
  }
  scrollIntoView() {}
  getBoundingClientRect() { return { left: 0, top: 0, width: 700, height: 240 }; }
  querySelectorAll(sel) { return queryNodes(this, sel); }
  querySelector(sel) { return queryNodes(this, sel)[0] || null; }
  click() {
    if (typeof this.onclick === 'function') this.onclick();
    if (this._listeners.click) this._listeners.click.forEach(fn => fn({ target: this }));
  }
}

function matchesSingleCompound(el, compound) {
  let rem = compound.trim();
  if (!rem) return false;
  // Attribute selector [data-nav="pb"]
  const attrMatches = [];
  rem = rem.replace(/\[([^\]=]+)(?:=["']?([^"'\]]*)["']?)?\]/g, (_, k, v) => {
    attrMatches.push([k.trim().toLowerCase(), v]);
    return '';
  });
  for (const [k, v] of attrMatches) {
    const actual = el.getAttribute(k);
    if (actual === null) return false;
    if (v !== undefined && actual !== v) return false;
  }
  // ID
  const idMatch = rem.match(/#([a-zA-Z0-9_-]+)/);
  if (idMatch) {
    if (el.id !== idMatch[1]) return false;
    rem = rem.replace(idMatch[0], '');
  }
  // Classes
  const clsRe = /\.([a-zA-Z0-9_-]+)/g;
  let cm;
  while ((cm = clsRe.exec(rem)) !== null) {
    if (!el.classList.contains(cm[1])) return false;
  }
  rem = rem.replace(/\.([a-zA-Z0-9_-]+)/g, '');
  // Tag
  if (rem.trim()) {
    if (el.tagName.toLowerCase() !== rem.trim().toLowerCase()) return false;
  }
  return true;
}

function matchesSimpleSelector(el, sel) {
  return String(sel).split(',').some(part => {
    const tokens = part.trim().split(/\s+/).filter(Boolean);
    if (tokens.length === 0) return false;
    if (!matchesSingleCompound(el, tokens[tokens.length - 1])) return false;
    let cur = el.parentElement;
    for (let i = tokens.length - 2; i >= 0; i--) {
      while (cur && !matchesSingleCompound(cur, tokens[i])) {
        cur = cur.parentElement;
      }
      if (!cur) return false;
      cur = cur.parentElement;
    }
    return true;
  });
}

function walkDescendants(root, out = []) {
  for (const ch of root.children) {
    out.push(ch);
    walkDescendants(ch, out);
  }
  return out;
}

function queryNodes(root, sel) {
  const candidates = root === docRoot ? allNodes : walkDescendants(root);
  const seen = new Set();
  const res = [];
  for (const el of candidates) {
    if (!seen.has(el) && matchesSimpleSelector(el, sel)) {
      seen.add(el);
      res.push(el);
    }
  }
  return res;
}

const docRoot = new MockElement('document', {});
// Populate DOM from parsed frontend/index.html elements
const nodeBySpecIdx = [];
for (const spec of domElementsSpec) {
  const el = new MockElement(spec.tag, spec.attrs || {});
  nodeBySpecIdx.push({ el, spec });
}
const specIdMap = new Map();
for (const { el, spec } of nodeBySpecIdx) {
  if (spec.id) specIdMap.set(spec.id, el);
}
for (const { el, spec } of nodeBySpecIdx) {
  if (spec.parentId && specIdMap.has(spec.parentId)) {
    specIdMap.get(spec.parentId).appendChild(el);
  } else {
    docRoot.appendChild(el);
  }
}

const docListeners = {};
const winListeners = {};
const timers = [];
let nextTimerId = 1;

function spySetTimeout(fn, ms) {
  const id = nextTimerId++;
  const entry = { id, fn, ms: Number(ms) || 0, cleared: false, executed: false };
  timers.push(entry);
  return id;
}
function spyClearTimeout(id) {
  const t = timers.find(x => x.id === id);
  if (t) t.cleared = true;
}
function flushTimers(maxMs = Infinity) {
  let count = 0;
  for (const t of timers) {
    if (!t.cleared && !t.executed && t.ms <= maxMs) {
      t.executed = true;
      count++;
      if (typeof t.fn === 'function') t.fn();
    }
  }
  return count;
}

const apiCalls = [];
const apiTarget = {};
const apiProxy = new Proxy(apiTarget, {
  get(_, prop) {
    const method = String(prop);
    return async (...args) => {
      apiCalls.push({ method, args });
      if (Object.prototype.hasOwnProperty.call(mockResponses, method)) {
        const val = mockResponses[method];
        if (Array.isArray(val) && val.__queue) {
          return val.length > 0 ? val.shift() : { success: true };
        }
        return val;
      }
      return { success: true };
    };
  }
});

const sandbox = {
  console,
  Math,
  Number,
  String,
  Boolean,
  Array,
  Object,
  JSON,
  Map,
  Set,
  Promise,
  parseInt,
  parseFloat,
  isNaN,
  encodeURIComponent,
  decodeURIComponent,
  confirm: () => true,
  alert: () => {},
  setTimeout: spySetTimeout,
  clearTimeout: spyClearTimeout,
  __flushTimers: flushTimers,
  __getTimers: () => timers.map(t => ({ id: t.id, ms: t.ms, cleared: t.cleared, executed: t.executed })),
  __apiCalls: apiCalls,
  __mockResponses: mockResponses,
  Option: function(text, value) {
    const opt = new MockElement('option', { value: value !== undefined ? String(value) : String(text || '') });
    opt.text = String(text || '');
    opt.textContent = opt.text;
    opt.value = value !== undefined ? String(value) : String(text || '');
    return opt;
  },
  document: {
    getElementById: (id) => byId.get(String(id)) || null,
    querySelector: (sel) => queryNodes(docRoot, sel)[0] || null,
    querySelectorAll: (sel) => queryNodes(docRoot, sel),
    createElement: (tag) => new MockElement(tag, {}),
    createElementNS: (_, tag) => new MockElement(tag, {}),
    addEventListener: (ev, fn) => {
      docListeners[ev] = docListeners[ev] || [];
      docListeners[ev].push(fn);
    },
  },
  window: {
    pywebview: { api: apiProxy },
    addEventListener: (ev, fn) => {
      winListeners[ev] = winListeners[ev] || [];
      winListeners[ev].push(fn);
    },
  },
  navigator: { clipboard: { writeText: async () => {} } },
};
sandbox.window.document = sandbox.document;
sandbox.globalThis = sandbox;

const ctx = vm.createContext(sandbox);
for (const relSrc of scriptSrcs) {
  const fullPath = path.join(frontendDir, relSrc);
  if (!fs.existsSync(fullPath)) {
    throw new Error('Missing script on disk: ' + fullPath);
  }
  const code = fs.readFileSync(fullPath, 'utf8');
  vm.runInContext(code, ctx, { filename: relSrc });
}

(async () => {
  try {
    const fn = vm.runInContext(`(async () => {\n${userCode}\n})`, ctx);
    const result = await fn();
    process.stdout.write(JSON.stringify({ ok: true, result: result === undefined ? null : result }));
  } catch (err) {
    process.stdout.write(JSON.stringify({ ok: false, error: String(err && err.stack ? err.stack : err) }));
    process.exitCode = 1;
  }
})();
"""


def run_node_vm(js_code, mock_responses=None):
    """Runs `js_code` inside Node.js `vm` loaded with real `frontend/index.html` DOM + real `frontend/js/*.js`."""
    _, parser = parse_index_html()
    payload = {
        'frontendDir': FRONTEND_DIR,
        'elements': parser.elements_list,
        'scriptSrcs': parser.script_srcs,
        'mockResponses': mock_responses or {},
        'code': js_code,
    }
    proc = subprocess.run(
        ['node', '-e', NODE_VM_HARNESS],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        encoding='utf-8',
        timeout=25,
    )
    if not proc.stdout.strip():
        raise AssertionError(f"Node VM produced empty output (rc={proc.returncode}, stderr={proc.stderr})")
    parsed = json.loads(proc.stdout.strip())
    if not parsed.get('ok'):
        raise AssertionError(f"Node VM execution failed:\n{parsed.get('error')}\nstderr:\n{proc.stderr}")
    return parsed.get('result')


class IsolatedDbTestCase(unittest.TestCase):
    """Base TestCase isolating SQLite per test and verifying production DB immutability."""

    @classmethod
    def setUpClass(cls):
        cls._old_db = os.environ.get('PARETO_DB_PATH')
        cls.prod_db_hash_before = sha256_file(PROD_DB_PATH)
        cls.prod_db_size_before = os.path.getsize(PROD_DB_PATH) if os.path.exists(PROD_DB_PATH) else 0
        cls.temp_dir = tempfile.mkdtemp(prefix='omi_e2e_')
        cls._db_counter = 0

    def setUp(self):
        self.__class__._db_counter += 1
        self.test_db_path = os.path.join(self.temp_dir, f'isolated_{self.__class__._db_counter}.db')
        set_db_path(self.test_db_path)
        init_db()

    @classmethod
    def tearDownClass(cls):
        set_db_path(getattr(cls, '_old_db', None))
        if hasattr(cls, 'temp_dir') and os.path.exists(cls.temp_dir):
            shutil.rmtree(cls.temp_dir, ignore_errors=True)
        hash_after = sha256_file(PROD_DB_PATH)
        size_after = os.path.getsize(PROD_DB_PATH) if os.path.exists(PROD_DB_PATH) else 0
        assert hash_after == cls.prod_db_hash_before, (
            f"Production DB mutated! SHA {cls.prod_db_hash_before} -> {hash_after}"
        )
        assert size_after == cls.prod_db_size_before, (
            f"Production DB size mutated! {cls.prod_db_size_before} -> {size_after}"
        )


def find_css_media_block(css_text, query_pattern):
    """Extracts the balanced brace body for a @media rule without assuming EOF."""
    m = re.search(query_pattern, css_text)
    if not m:
        return None
    brace_start = css_text.find('{', m.end())
    if brace_start == -1:
        return None
    depth = 0
    for idx in range(brace_start, len(css_text)):
        ch = css_text[idx]
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return css_text[brace_start + 1:idx]
    return None


# ==============================================================================
# TIER 1: FEATURE COVERAGE (>=5 isolated checks per feature across F1-F14)
# ==============================================================================
class TestTier1FeatureCoverage(IsolatedDbTestCase):
    """Tier 1: Contract & primary happy-path coverage for all 14 features (F1-F14)."""

    # --- F1: 4-Tab Sidebar & Mobile Bottom Nav ---
    def test_tier1_f01_01_sidebar_has_exactly_4_core_tabs(self):
        _, parser = parse_index_html()
        self.assertEqual(len(parser.nav_buttons), 4)
        self.assertEqual([b['data-nav'] for b in parser.nav_buttons], ['dashboard', 'pareto', 'pb', 'trend'])

    def test_tier1_f01_02_mobile_bottom_nav_has_exactly_4_core_tabs(self):
        _, parser = parse_index_html()
        self.assertEqual(len(parser.mobile_nav_buttons), 4)
        self.assertEqual([b['data-nav'] for b in parser.mobile_nav_buttons], ['dashboard', 'pareto', 'pb', 'trend'])

    def test_tier1_f01_03_exactly_4_view_containers_dashboard_initial_active(self):
        _, parser = parse_index_html()
        views = {
            el_id: info
            for el_id, info in parser.elements_by_id.items()
            if 'view-container' in info['classes']
        }
        self.assertEqual(set(views.keys()), {'view-dashboard', 'view-pareto', 'view-pb', 'view-trend'})
        self.assertIn('active', views['view-dashboard']['classes'])

    def test_tier1_f01_04_switchnav_syncs_views_nav_buttons_and_title(self):
        res = run_node_vm("""
            switchNav('pb');
            return {
              pbActive: document.getElementById('view-pb').classList.contains('active'),
              dashActive: document.getElementById('view-dashboard').classList.contains('active'),
              activeNavs: document.querySelectorAll('[data-nav="pb"]').map(b => b.classList.contains('active')),
              title: document.getElementById('page-title-text').textContent.trim(),
            };
        """)
        self.assertTrue(res['pbActive'])
        self.assertFalse(res['dashActive'])
        self.assertEqual(res['activeNavs'], [True, True])
        self.assertTrue(len(res['title']) > 0)

    def test_tier1_f01_05_no_fragile_numeric_nav_indexing_in_js(self):
        for fname in os.listdir(JS_DIR):
            if not fname.endswith('.js'):
                continue
            content = read_text_utf8(os.path.join(JS_DIR, fname))
            self.assertIsNone(
                re.search(r'\.nav-btn[^;\n]*\[\s*\d+\s*\]', content),
                f"Fragile numeric .nav-btn[N] indexing found in {fname}",
            )

    # --- F2: Header Kelola Periode Modal (#periods-modal) ---
    def test_tier1_f02_01_periods_modal_exists_and_view_periods_removed(self):
        _, parser = parse_index_html()
        self.assertIn('periods-modal', parser.elements_by_id)
        self.assertNotIn('view-periods', parser.elements_by_id)

    def test_tier1_f02_02_header_has_period_select_and_open_periods_modal_button(self):
        _, parser = parse_index_html()
        self.assertIn('global-period-select', parser.header_ids)
        has_trigger = any('openPeriodsModal' in b.get('onclick', '') for b in parser.header_buttons)
        self.assertTrue(has_trigger, 'Header must contain a button triggering openPeriodsModal()')

    def test_tier1_f02_03_periods_modal_contains_table_upload_and_close_controls(self):
        _, parser = parse_index_html()
        self.assertIn('period-mgmt-body', parser.elements_by_id)
        self.assertEqual(parser.elements_by_id['period-mgmt-body']['modal_id'], 'periods-modal')
        html_text = read_text_utf8(INDEX_HTML_PATH)
        self.assertIn('triggerUploadExcel()', html_text)
        self.assertIn('closePeriodsModal()', html_text)

    def test_tier1_f02_04_open_and_close_periods_modal_behavior(self):
        res = run_node_vm("""
            allPeriods = [{ id: 10, period_label: 'Agustus 2026', store_name: 'OMI', total_items: 50, total_sales: 10000000, imported_at: '2026-08-31' }];
            openPeriodsModal();
            const modal = document.getElementById('periods-modal');
            const openDisplay = modal.style.display;
            const openActive = modal.classList.contains('active');
            const rowsWhenOpen = document.getElementById('period-mgmt-body').children.length;
            closePeriodsModal();
            const closedDisplay = modal.style.display;
            const closedActive = modal.classList.contains('active');
            return { openDisplay, openActive, rowsWhenOpen, closedDisplay, closedActive };
        """)
        self.assertTrue(res['openDisplay'] in ('flex', 'block') or res['openActive'])
        self.assertEqual(res['rowsWhenOpen'], 1)
        self.assertTrue(res['closedDisplay'] == 'none' and not res['closedActive'])

    def test_tier1_f02_05_render_period_management_table_renders_rows_and_delete(self):
        res = run_node_vm("""
            allPeriods = [
              { id: 10, period_label: 'Agustus 2026', store_name: 'OMI A', total_items: 50, total_sales: 10000000, imported_at: '2026-08-31' },
              { id: 11, period_label: 'September 2026', store_name: 'OMI A', total_items: 60, total_sales: 12000000, imported_at: '2026-09-30' }
            ];
            renderPeriodManagementTable();
            const tbody = document.getElementById('period-mgmt-body');
            return { rowCount: tbody.children.length, html: tbody.innerHTML };
        """)
        self.assertEqual(res['rowCount'], 2)
        self.assertIn('deletePeriod(10', res['html'])
        self.assertIn('Agustus 2026', res['html'])

    # --- F3: Removal of Obsolete UI Views, Banners & Scripts ---
    def test_tier1_f03_01_recap_js_deleted_and_not_in_html(self):
        self.assertFalse(os.path.exists(os.path.join(JS_DIR, 'recap.js')))
        _, parser = parse_index_html()
        self.assertNotIn('js/recap.js', parser.script_srcs)

    def test_tier1_f03_02_removed_view_and_modal_ids_absent(self):
        _, parser = parse_index_html()
        for rid in ('view-recap', 'view-ttn', 'view-periods', 'whatsapp-modal'):
            self.assertNotIn(rid, parser.elements_by_id, f'Obsolete ID #{rid} still present in index.html')

    def test_tier1_f03_03_removed_banners_and_portfolio_cards_absent(self):
        _, parser = parse_index_html()
        for rid in ('friday-smart-banner', 'radar-alert-card', 'pareto-portfolio-card'):
            self.assertNotIn(rid, parser.elements_by_id, f'Obsolete banner/card #{rid} still present')
        pb_text = parser.view_texts.get('view-pb', '')
        self.assertNotIn('Panduan Alur PB Hari Jumat', pb_text)

    def test_tier1_f03_04_removed_filter_pill_containers_absent(self):
        _, parser = parse_index_html()
        for rid in ('pareto-qual-pills', 'pareto-category-pills', 'trend-class-pills', 'trend-cat-pills'):
            self.assertNotIn(rid, parser.elements_by_id, f'Obsolete pill group #{rid} still present')

    def test_tier1_f03_05_all_scripts_exist_ordered_and_pass_node_check(self):
        _, parser = parse_index_html()
        self.assertTrue(len(parser.script_srcs) >= 2)
        self.assertEqual(parser.script_srcs[0], 'js/utils.js')
        self.assertEqual(parser.script_srcs[-1], 'js/app.js')
        for rel in parser.script_srcs:
            fpath = os.path.join(FRONTEND_DIR, rel)
            self.assertTrue(os.path.exists(fpath), f'Missing script on disk: {rel}')
            proc = subprocess.run(['node', '--check', fpath], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, f'node --check failed for {rel}: {proc.stderr}')

    # --- F4: Clean Executive Dashboard (#view-dashboard) ---
    def test_tier1_f04_01_dashboard_has_4_kpi_cards_pareto_bar_and_top10_table(self):
        _, parser = parse_index_html()
        for kid in ('kpi-total-sales', 'kpi-a-sales', 'kpi-b-sales', 'kpi-c-sales', 'bar-a', 'bar-b', 'bar-c', 'dashboard-top10-body'):
            self.assertIn(kid, parser.elements_by_id)
            self.assertEqual(parser.elements_by_id[kid]['view_id'], 'view-dashboard')
        dash_tables = [t for t in parser.tables if t['tbody_id'] == 'dashboard-top10-body']
        self.assertEqual(len(dash_tables), 1)
        self.assertTrue(dash_tables[0]['has_table_container'])

    def test_tier1_f04_02_backend_get_period_data_computes_exact_kpi_totals(self):
        items = [
            {'plu': str(1000 + i), 'name': f'ITEM VITAL {i}', 'qty_sold': 10 * i, 'unit_price': 10000, 'sales_amount': 100000 * i}
            for i in range(1, 13)
        ]
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI TEST',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df(items))
        res = JsApi().get_period_data(pid)
        self.assertTrue(res['success'])
        self.assertEqual(res['kpi']['total_sku'], 12)
        self.assertAlmostEqual(res['kpi']['total_sales'], sum(x['sales_amount'] for x in items), places=2)
        self.assertAlmostEqual(res['kpi']['total_qty'], sum(x['qty_sold'] for x in items), places=2)

    def test_tier1_f04_03_render_dashboard_kpi_populates_formatted_rupiah(self):
        res = run_node_vm("""
            renderDashboardKPI({
              kpi: {
                total_sales: 15000000, total_qty: 1200, total_sku: 45,
                class_a_sales: 12000000, class_a_pct: 80.0, class_a_sku: 9, class_a_sku_pct: 20.0,
                class_b_sales: 2250000, class_b_pct: 15.0, class_b_sku: 12, class_b_sku_pct: 26.7,
                class_c_sales: 750000, class_c_pct: 5.0, class_c_sku: 24, class_c_sku_pct: 53.3
              }
            });
            return {
              totalSales: document.getElementById('kpi-total-sales').textContent,
              aSales: document.getElementById('kpi-a-sales').textContent,
              barA: document.getElementById('bar-a').style.width,
            };
        """)
        self.assertIn('15.000.000', res['totalSales'])
        self.assertIn('12.000.000', res['aSales'])
        self.assertEqual(res['barA'], '80%')

    def test_tier1_f04_04_render_dashboard_top10_caps_at_10_rows(self):
        res = run_node_vm("""
            const items = Array.from({ length: 15 }, (_, i) => ({
              plu: String(1000 + i), name: 'SKU ' + i, pareto_class: 'A',
              qty_sold: 100 - i, sales_amount: (100 - i) * 5000, cum_pct: (i + 1) * 5
            }));
            renderDashboardTop10(items);
            return document.getElementById('dashboard-top10-body').children.length;
        """)
        self.assertEqual(res, 10)

    def test_tier1_f04_05_dashboard_top10_colspan_matches_header_count(self):
        _, parser = parse_index_html()
        dash_tbl = [t for t in parser.tables if t['tbody_id'] == 'dashboard-top10-body'][0]
        self.assertIn(dash_tbl['th_count'], dash_tbl['initial_colspans'])

    # --- F5: Pareto Single-Row Toolbar (#pareto-category-select) & 180ms Debounce ---
    def test_tier1_f05_01_pareto_category_select_has_all_8_departments(self):
        _, parser = parse_index_html()
        self.assertIn('pareto-category-select', parser.elements_by_id)
        self.assertEqual(parser.elements_by_id['pareto-category-select']['tag'], 'select')
        opts = {o['value'] for o in parser.select_options.get('pareto-category-select', [])}
        self.assertIn('ALL', opts)
        self.assertTrue(STANDARD_CAT_CODES.issubset(opts), f'Missing categories in #pareto-category-select: {STANDARD_CAT_CODES - opts}')

    def test_tier1_f05_02_pareto_search_and_mode_controls_present(self):
        _, parser = parse_index_html()
        for cid in ('pareto-search', 'pareto-category-select', 'btn-mode-all', 'btn-mode-topflop'):
            self.assertIn(cid, parser.elements_by_id)
            self.assertEqual(parser.elements_by_id[cid]['view_id'], 'view-pareto')

    def test_tier1_f05_03_pareto_search_configures_180ms_debounce(self):
        res = run_node_vm("""
            currentPeriodData = { items: [{ plu: '1001', name: 'AQUA 600ML', pareto_class: 'A', qty_sold: 10, unit_price: 3000, sales_amount: 30000, cum_pct: 100, category_code: 'MINUMAN', category_label: 'Minuman' }] };
            document.getElementById('pareto-search').value = 'AQUA';
            onParetoFilterChange();
            return __getTimers();
        """)
        active_timers = [t for t in res if not t['cleared']]
        self.assertEqual(len(active_timers), 1)
        self.assertEqual(active_timers[0]['ms'], 180)

    def test_tier1_f05_04_rapid_typing_debounces_to_single_filter_execution(self):
        res = run_node_vm("""
            currentPeriodData = {
              items: [
                { plu: '1001', name: 'AQUA 600ML', pareto_class: 'A', qty_sold: 10, unit_price: 3000, sales_amount: 30000, cum_pct: 50, category_code: 'MINUMAN', category_label: 'Minuman' },
                { plu: '1002', name: 'INDOMIE GORENG', pareto_class: 'A', qty_sold: 10, unit_price: 3000, sales_amount: 30000, cum_pct: 100, category_code: 'SEMBAKO', category_label: 'Sembako' }
              ]
            };
            let filterRuns = 0;
            const origApply = applyParetoFilters;
            applyParetoFilters = async (...args) => { filterRuns++; return origApply(...args); };
            const input = document.getElementById('pareto-search');
            for (const q of ['a', 'aq', 'aqu', 'aqua']) {
              input.value = q;
              onParetoFilterChange();
            }
            const beforeFlushRuns = filterRuns;
            __flushTimers(180);
            await Promise.resolve();
            const timers = __getTimers();
            return {
              beforeFlushRuns,
              afterFlushRuns: filterRuns,
              clearedCount: timers.filter(t => t.cleared).length,
              filteredLen: currentFilteredItems.length,
              matchedPlu: currentFilteredItems[0] ? currentFilteredItems[0].plu : null,
            };
        """)
        self.assertEqual(res['beforeFlushRuns'], 0)
        self.assertEqual(res['afterFlushRuns'], 1)
        self.assertEqual(res['clearedCount'], 3)
        self.assertEqual(res['filteredLen'], 1)
        self.assertEqual(res['matchedPlu'], '1001')

    def test_tier1_f05_05_pareto_category_dropdown_filters_by_department(self):
        res = run_node_vm("""
            currentPeriodData = {
              items: [
                { plu: '1001', name: 'AQUA 600ML', pareto_class: 'A', qty_sold: 10, unit_price: 3000, sales_amount: 30000, cum_pct: 50, category_code: 'MINUMAN', category_label: 'Minuman' },
                { plu: '1002', name: 'SURYA 12', pareto_class: 'A', qty_sold: 10, unit_price: 25000, sales_amount: 250000, cum_pct: 100, category_code: 'ROKOK', category_label: 'Rokok' }
              ]
            };
            const sel = document.getElementById('pareto-category-select');
            sel.value = 'MINUMAN';
            if (typeof onParetoCategoryChange === 'function') {
              await onParetoCategoryChange();
            } else if (sel.attributes.onchange) {
              await eval(sel.attributes.onchange);
            } else {
              paretoCategoryFilter = sel.value;
              await applyParetoFilters();
            }
            return currentFilteredItems.map(i => i.plu);
        """)
        self.assertEqual(res, ['1001'])

    # --- F6: Pareto Top 50 & Flop 50 Dual Metric + 10-Col Table ---
    def test_tier1_f06_01_pareto_table_has_exactly_10_columns_and_colspan_10(self):
        _, parser = parse_index_html()
        pareto_tbl = [t for t in parser.tables if t['tbody_id'] == 'pareto-table-body'][0]
        self.assertEqual(pareto_tbl['th_count'], 10)
        self.assertIn(10, pareto_tbl['initial_colspans'])
        self.assertTrue(pareto_tbl['has_table_container'])
        joined = ' '.join(pareto_tbl['headers']).lower()
        self.assertNotIn('kualifikasi', joined)
        self.assertNotIn('target min-max', joined)

    def test_tier1_f06_02_pareto_mode_and_metric_buttons_exist(self):
        _, parser = parse_index_html()
        for bid in ('btn-mode-all', 'btn-mode-topflop', 'btn-metric-sales', 'btn-metric-qty'):
            self.assertIn(bid, parser.elements_by_id)
            self.assertEqual(parser.elements_by_id[bid]['view_id'], 'view-pareto')

    def test_tier1_f06_03_backend_top_flop_sales_returns_50_plus_50(self):
        items = [
            {'plu': f'{2000 + i}', 'name': f'PRODUK {i:03d}', 'qty_sold': i, 'unit_price': 1000, 'sales_amount': i * 1000.0}
            for i in range(1, 121)
        ]
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df(items))
        res = JsApi().get_top_flop_pareto_data(pid, metric='sales')
        self.assertTrue(res['success'])
        self.assertEqual(res['total_count'], 100)
        self.assertEqual(res['top_count'], 50)
        self.assertEqual(res['flop_count'], 50)
        top_sales = [x['sales_amount'] for x in res['items'] if x['performance_group'] == 'TOP_50']
        self.assertEqual(top_sales, sorted(top_sales, reverse=True))
        self.assertEqual(top_sales[0], 120000.0)

    def test_tier1_f06_04_backend_top_flop_qty_vs_sales_switches_leader(self):
        items = [
            {'plu': 'X001', 'name': 'PERMEN Eceran', 'qty_sold': 1000.0, 'unit_price': 500.0, 'sales_amount': 500000.0},
            {'plu': 'Y001', 'name': 'SUSU KALENG', 'qty_sold': 20.0, 'unit_price': 100000.0, 'sales_amount': 2000000.0},
        ]
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df(items))
        api = JsApi()
        res_sales = api.get_top_flop_pareto_data(pid, metric='sales')
        res_qty = api.get_top_flop_pareto_data(pid, metric='qty')
        self.assertEqual(res_sales['items'][0]['plu'], 'Y001')
        self.assertEqual(res_qty['items'][0]['plu'], 'X001')

    def test_tier1_f06_05_frontend_top_flop_renders_colspan_10_dividers_and_badges(self):
        mock_tf = {
            'success': True,
            'metric': 'qty',
            'items': [
                {'plu': '1001', 'name': 'TOP ITEM', 'pareto_class': 'A', 'qty_sold': 500, 'unit_price': 2000, 'sales_amount': 1000000, 'cum_pct': 60, 'performance_group': 'TOP_50', 'perf_rank': 1, 'perf_badge': 'Top #1', 'category_code': 'MINUMAN', 'category_label': 'Minuman'},
                {'plu': '1002', 'name': 'FLOP ITEM', 'pareto_class': 'C', 'qty_sold': 1, 'unit_price': 5000, 'sales_amount': 5000, 'cum_pct': 100, 'performance_group': 'FLOP_50', 'perf_rank': 1, 'perf_badge': 'Flop #1', 'category_code': 'GENERAL', 'category_label': 'Lainnya'},
            ],
        }
        res = run_node_vm("""
            currentPeriodId = 1;
            currentPeriodData = { items: __mockResponses.get_top_flop_pareto_data.items };
            await setParetoMode('TOP_FLOP');
            await setTopFlopMetric('qty');
            const tbody = document.getElementById('pareto-table-body');
            return {
              html: tbody.innerHTML,
              topDividers: tbody.querySelectorAll('.divider-top-50').length,
              flopDividers: tbody.querySelectorAll('.divider-flop-50').length,
              topBadges: tbody.querySelectorAll('.badge-top-rank').length,
              flopBadges: tbody.querySelectorAll('.badge-flop-rank').length,
            };
        """, mock_responses={'get_top_flop_pareto_data': mock_tf})
        self.assertEqual(res['topDividers'], 1)
        self.assertEqual(res['flopDividers'], 1)
        self.assertEqual(res['topBadges'], 1)
        self.assertEqual(res['flopBadges'], 1)
        self.assertIn('colspan="10"', res['html'])
        self.assertNotIn('colspan="13"', res['html'])

    # --- F7: Quick-Edit Category Modal (#quick-edit-category-modal) & save_custom_categories ---
    def test_tier1_f07_01_quick_edit_category_modal_exists_with_select_and_save(self):
        _, parser = parse_index_html()
        self.assertIn('quick-edit-category-modal', parser.elements_by_id)
        modal_selects = [
            el for el in parser.elements_list
            if el['tag'] == 'select' and el['id'] and parser.elements_by_id.get(el['id'], {}).get('modal_id') == 'quick-edit-category-modal'
        ]
        self.assertTrue(len(modal_selects) >= 1, 'Quick-edit modal must contain a category <select>')

    def test_tier1_f07_02_pareto_rows_render_clickable_badge_category(self):
        res = run_node_vm("""
            currentPeriodData = {
              items: [{
                plu: '88001', name: 'KACANG ATOM', pareto_class: 'B',
                qty_sold: 20, unit_price: 5000, sales_amount: 100000, cum_pct: 100,
                category_code: 'GENERAL', category_label: 'Perlengkapan Lainnya / ATK', category_icon: '📦'
              }]
            };
            await applyParetoFilters();
            const badge = document.querySelector('#pareto-table-body .badge-category');
            return {
              found: Boolean(badge),
              onclickAttr: badge ? badge.getAttribute('onclick') : null,
            };
        """)
        self.assertTrue(res['found'])
        self.assertIsNotNone(res['onclickAttr'])
        self.assertIn('88001', res['onclickAttr'])

    def test_tier1_f07_03_save_custom_categories_persists_across_tables(self):
        df = make_period_df([
            {'plu': '9001', 'name': 'BARANG TEST', 'qty_sold': 10, 'unit_price': 5000, 'sales_amount': 50000, 'category_code': 'GENERAL'}
        ])
        save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, df)
        save_pb_session({'session_label': 'Sess', 'source_filename': 's.xlsx', 'store_name': 'OMI', 'session_date': '15-08-2026'}, df)

        res = JsApi().save_custom_categories([{
            'plu': '9001',
            'name': 'BARANG TEST',
            'category_code': 'SNACK',
            'category_label': 'Makanan Ringan & Biskuit',
        }])
        self.assertTrue(res['success'])
        self.assertEqual(res['saved_count'], 1)

        custom_rows = get_custom_product_categories()
        self.assertEqual(len(custom_rows), 1)
        self.assertEqual(custom_rows[0]['category_code'], 'SNACK')
        sess_df = get_pb_session_items()
        self.assertEqual(sess_df.iloc[0]['category_code'], 'SNACK')

    def test_tier1_f07_04_get_period_data_reflects_saved_custom_category(self):
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '9001', 'name': 'BARANG TEST', 'qty_sold': 10, 'unit_price': 5000, 'sales_amount': 50000}
        ]))
        api = JsApi()
        api.save_custom_categories([{
            'plu': '9001', 'name': 'BARANG TEST',
            'category_code': 'SNACK', 'category_label': 'Makanan Ringan & Biskuit',
        }])
        pdata = api.get_period_data(pid)
        self.assertTrue(pdata['success'])
        item = pdata['items'][0]
        self.assertEqual(item['category_code'], 'SNACK')
        self.assertTrue(item['is_custom_category'])

    def test_tier1_f07_05_frontend_quick_edit_modal_saves_and_updates_ui(self):
        res = run_node_vm("""
            currentPeriodId = 1;
            currentPeriodData = {
              items: [{
                plu: '88001', name: 'KACANG ATOM', pareto_class: 'B',
                qty_sold: 20, unit_price: 5000, sales_amount: 100000, cum_pct: 100,
                category_code: 'GENERAL', category_label: 'Perlengkapan Lainnya / ATK', category_icon: '📦'
              }]
            };
            await applyParetoFilters();
            const badge = document.querySelector('#pareto-table-body .badge-category');
            eval(badge.getAttribute('onclick'));
            const modal = document.getElementById('quick-edit-category-modal');
            const sel = modal.querySelector('select');
            sel.value = 'SNACK';
            const saveBtn = modal.querySelectorAll('button').find(b =>
              (b.getAttribute('onclick') || '').toLowerCase().includes('save')
            );
            if (!saveBtn) throw new Error('No save button inside #quick-edit-category-modal');
            await eval(saveBtn.getAttribute('onclick'));
            const saveCall = __apiCalls.find(c => c.method === 'save_custom_categories');
            return {
              saveCallArgs: saveCall ? saveCall.args : null,
              updatedCode: currentPeriodData.items[0].category_code,
              modalDisplay: modal.style.display,
            };
        """, mock_responses={'save_custom_categories': {'success': True, 'saved_count': 1}})
        self.assertIsNotNone(res['saveCallArgs'])
        self.assertEqual(res['saveCallArgs'][0][0]['plu'], '88001')
        self.assertEqual(res['saveCallArgs'][0][0]['category_code'], 'SNACK')
        self.assertEqual(res['updatedCode'], 'SNACK')
        self.assertEqual(res['modalDisplay'], 'none')

    # --- F8: Streamlined 12-Month Trend (#view-trend) ---
    def test_tier1_f08_01_trend_view_elements_and_unique_metric_ids_exist(self):
        _, parser = parse_index_html()
        for tid in (
            'trend-smart-search', 'trend-autocomplete-dropdown', 'trend-year-select',
            'trend-svg', 'btn-trend-metric-sales', 'btn-trend-metric-qty', 'rec-headline',
        ):
            self.assertIn(tid, parser.elements_by_id)
            self.assertEqual(parser.elements_by_id[tid]['view_id'], 'view-trend')

    def test_tier1_f08_02_trend_13_filter_pills_removed_and_not_referenced(self):
        _, parser = parse_index_html()
        self.assertNotIn('trend-class-pills', parser.elements_by_id)
        self.assertNotIn('trend-cat-pills', parser.elements_by_id)
        trend_js = read_text_utf8(os.path.join(JS_DIR, 'trend.js'))
        self.assertNotIn('trend-class-pills', trend_js)
        self.assertNotIn('trend-cat-pills', trend_js)

    def test_tier1_f08_03_backend_get_item_trend_returns_12_monthly_points(self):
        for m, label, sa, qty in [
            (6, 'Juni 2026', 600000.0, 200.0),
            (7, 'Juli 2026', 900000.0, 300.0),
            (8, 'Agustus 2026', 1200000.0, 400.0),
        ]:
            save_period_data({
                'period_label': label, 'store_name': 'OMI',
                'period_start': f'01-0{m}-2026', 'period_end': f'28-0{m}-2026', 'year': 2026, 'month_no': m,
            }, make_period_df([
                {'plu': '13002', 'name': 'AQUA 600ML', 'qty_sold': qty, 'unit_price': 3000.0, 'sales_amount': sa}
            ]))
        res = JsApi().get_item_trend('13002', year=2026)
        self.assertTrue(res['success'])
        self.assertEqual(len(res['points']), 12)
        self.assertEqual(res['points'][5]['sales_amount'], 600000.0)
        self.assertEqual(res['points'][7]['qty_sold'], 400.0)
        self.assertEqual(res['points'][0]['sales_amount'], 0.0)
        self.assertTrue(res['recommendation']['headline'])

    def test_tier1_f08_04_backend_search_trend_items_returns_matching_skus(self):
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '13002', 'name': 'AQUA AIR MINERAL 600ML', 'qty_sold': 100, 'unit_price': 3000, 'sales_amount': 300000},
            {'plu': '15001', 'name': 'BERAS PREMIUM', 'qty_sold': 20, 'unit_price': 65000, 'sales_amount': 1300000},
        ]))
        res = JsApi().search_trend_items(query='Aqua', period_id=pid)
        self.assertTrue(res['success'])
        self.assertEqual([x['plu'] for x in res['items']], ['13002'])

    def test_tier1_f08_05_trend_metric_toggle_isolated_from_pareto_buttons(self):
        points = [
            {'month_no': m, 'month_name': ['Jan','Feb','Mar','Apr','Mei','Jun','Jul','Agu','Sep','Okt','Nov','Des'][m-1],
             'has_data': m == 8, 'sales_amount': 1500000 if m == 8 else 0, 'qty_sold': 500 if m == 8 else 0,
             'qty_stock': 20, 'pkm': 40, 'pareto_class': 'A'}
            for m in range(1, 13)
        ]
        res = run_node_vm("""
            await loadTrendForItem('13002', 2026);
            setTrendMetric('QTY');
            return {
              trendQtyActive: document.getElementById('btn-trend-metric-qty').classList.contains('active'),
              trendSalesActive: document.getElementById('btn-trend-metric-sales').classList.contains('active'),
              paretoQtyActive: document.getElementById('btn-metric-qty').classList.contains('active'),
              svgChildren: document.getElementById('trend-svg').children.length,
            };
        """, mock_responses={
            'get_item_trend': {
                'success': True, 'plu': '13002', 'item_name': 'AQUA 600ML', 'year': 2026,
                'points': points,
                'recommendation': {'headline': 'Stabil', 'action': 'Pertahankan stok', 'badge_text': 'STABIL', 'trend_type': 'STABLE'},
            }
        })
        self.assertTrue(res['trendQtyActive'])
        self.assertFalse(res['trendSalesActive'])
        self.assertFalse(res['paretoQtyActive'])
        self.assertGreater(res['svgChildren'], 0)

    # --- F9: Unified #view-pb with Sub-Tabs & YCG Notice ---
    def test_tier1_f09_01_view_pb_has_subtabs_panels_and_ycg_notice(self):
        _, parser = parse_index_html()
        self.assertIn('pb-panel-indogrosir', parser.elements_by_id)
        self.assertIn('pb-panel-ttn', parser.elements_by_id)
        self.assertEqual(parser.elements_by_id['pb-panel-indogrosir']['view_id'], 'view-pb')
        self.assertEqual(parser.elements_by_id['pb-panel-ttn']['view_id'], 'view-pb')
        html_text = read_text_utf8(INDEX_HTML_PATH)
        self.assertIn("switchPbSubTab('indogrosir')", html_text)
        self.assertIn("switchPbSubTab('ttn')", html_text)
        pb_text = parser.view_texts.get('view-pb', '')
        self.assertRegex(pb_text, re.compile(r'ycg', re.I))

    def test_tier1_f09_02_pb_panel_ttn_preserves_all_ttn_ids_and_history_modal(self):
        _, parser = parse_index_html()
        for tid in (
            'ttn-kpi-total', 'ttn-kpi-in-stock', 'ttn-kpi-oos', 'ttn-kpi-oos-rate',
            'ttn-search-input', 'ttn-date-select', 'ttn-status-pills',
            'ttn-table-body', 'ttn-footer-total-sales',
        ):
            self.assertIn(tid, parser.elements_by_id)
            self.assertEqual(parser.elements_by_id[tid]['panel_id'], 'pb-panel-ttn')
        self.assertIn('ttn-history-modal', parser.elements_by_id)

    def test_tier1_f09_03_pb_indogrosir_table_has_9_operational_cols_without_doh_str(self):
        _, parser = parse_index_html()
        pb_tbl = [t for t in parser.tables if t['tbody_id'] == 'pb-table-body'][0]
        self.assertEqual(pb_tbl['th_count'], 9)
        self.assertIn(9, pb_tbl['initial_colspans'])
        self.assertTrue(pb_tbl['has_table_container'])
        hdr_text = ' '.join(pb_tbl['headers']).upper()
        self.assertNotIn('DOH', hdr_text)
        self.assertNotIn('STR', hdr_text)
        self.assertNotIn('MIN', hdr_text)

    def test_tier1_f09_04_switch_pb_subtab_ttn_toggles_panels_and_loads_ttn(self):
        res = run_node_vm("""
            switchNav('pb');
            switchPbSubTab('ttn');
            return {
              indDisplay: document.getElementById('pb-panel-indogrosir').style.display,
              ttnDisplay: document.getElementById('pb-panel-ttn').style.display,
              calledMethods: __apiCalls.map(c => c.method),
            };
        """, mock_responses={
            'get_pb_data': {'success': True, 'items': [], 'metrics': {}},
            'get_ttn_stock_tracking': {'success': True, 'dates': [], 'items': [], 'kpi': {}},
        })
        self.assertEqual(res['indDisplay'], 'none')
        self.assertNotEqual(res['ttnDisplay'], 'none')
        self.assertIn('get_ttn_stock_tracking', res['calledMethods'])

    def test_tier1_f09_05_switch_pb_subtab_indogrosir_restores_dc_panel(self):
        res = run_node_vm("""
            switchNav('pb');
            switchPbSubTab('ttn');
            __apiCalls.length = 0;
            switchPbSubTab('indogrosir');
            return {
              indDisplay: document.getElementById('pb-panel-indogrosir').style.display,
              ttnDisplay: document.getElementById('pb-panel-ttn').style.display,
              pbCalls: __apiCalls.filter(c => c.method === 'get_pb_data'),
              defaultChannel: currentPbChannel,
            };
        """, mock_responses={
            'get_pb_data': {'success': True, 'items': [], 'metrics': {}},
            'get_ttn_stock_tracking': {'success': True, 'dates': [], 'items': [], 'kpi': {}},
        })
        self.assertNotEqual(res['indDisplay'], 'none')
        self.assertEqual(res['ttnDisplay'], 'none')
        self.assertEqual(res['defaultChannel'], 'DC')
        self.assertTrue(len(res['pbCalls']) >= 1)

    # --- F10: Absolute YCG Exclusion ---
    def test_tier1_f10_01_is_ycg_excluded_detects_all_ycg_variants(self):
        is_ycg = get_is_ycg_excluded_fn()
        for plu, name in [
            ('10001', 'KOPI YCG'),
            ('10002', 'kopi ycg 250g'),
            ('1837180', 'KNVRS PLSTK SEAL YCG'),
            ('7400555', 'TITAN KOPI YCG SPECIAL'),
            ('YCG-001', 'ES KOPI SUSU'),
        ]:
            with self.subTest(plu=plu, name=name):
                self.assertTrue(is_ycg(plu, name))

    def test_tier1_f10_02_calculate_pb_recommendations_excludes_ycg_and_counts(self):
        df = pd.DataFrame([
            {'plu': '13002', 'name': 'AQUA 600ML', 'qty_sold': 100, 'unit_price': 3000, 'sales_amount': 300000, 'qty_stock': 0, 'pkm': 40, 'pareto_class': 'A'},
            {'plu': '19001', 'name': 'KOPI YCG', 'qty_sold': 50, 'unit_price': 5000, 'sales_amount': 250000, 'qty_stock': 0, 'pkm': 20, 'pareto_class': 'A'},
            {'plu': '1837180', 'name': 'KNVRS PLSTK SEAL YCG', 'qty_sold': 20, 'unit_price': 2000, 'sales_amount': 40000, 'qty_stock': 0, 'pkm': 10, 'pareto_class': 'B'},
            {'plu': '7400001', 'name': 'TITAN YCG SPECIAL', 'qty_sold': 30, 'unit_price': 8000, 'sales_amount': 240000, 'qty_stock': 0, 'pkm': 15, 'pareto_class': 'B'},
        ])
        pb_df, metrics = calculate_pb_recommendations(df)
        self.assertEqual(list(pb_df['plu']), ['13002'])
        self.assertEqual(metrics.get('excluded_ycg_count'), 3)

    def test_tier1_f10_03_upload_pb_session_dialog_excludes_ycg(self):
        xlsx_path = os.path.join(self.temp_dir, 'pb_ycg.xlsx')
        write_synthetic_excel(
            xlsx_path,
            [
                {'plu': '07005', 'name': 'INDOMIE GORENG', 'qty_sold': 0, 'unit_price': 3100, 'sales_amount': 0, 'qty_stock': 0, 'pkm': 30},
                {'plu': '19001', 'name': 'KOPI YCG', 'qty_sold': 0, 'unit_price': 5000, 'sales_amount': 0, 'qty_stock': 0, 'pkm': 20},
                {'plu': '1837180', 'name': 'KNVRS PLSTK SEAL YCG', 'qty_sold': 0, 'unit_price': 2000, 'sales_amount': 0, 'qty_stock': 0, 'pkm': 10},
            ],
            banner_rows=['LAPORAN POSISI PERSEDIAAN'],
        )
        api = JsApi(window=make_mock_window([xlsx_path]))
        res = api.upload_pb_session_dialog()
        self.assertTrue(res['success'])
        self.assertEqual(res.get('excluded_ycg_count'), 2)
        sess_items = get_pb_session_items(res['session_id'])
        self.assertEqual(list(sess_items['plu']), ['07005'])

    def test_tier1_f10_04_import_daily_pareto_dialog_excludes_ttn_ycg(self):
        xlsx_path = os.path.join(self.temp_dir, 'ttn_ycg.xlsx')
        write_synthetic_excel(
            xlsx_path,
            [
                {'plu': '7400010', 'name': 'TELUR AYAM', 'qty_sold': 10, 'unit_price': 28000, 'sales_amount': 280000, 'qty_stock': 0, 'pkm': 20},
                {'plu': '7400020', 'name': 'TITAN ROTI YCG', 'qty_sold': 5, 'unit_price': 15000, 'sales_amount': 75000, 'qty_stock': 0, 'pkm': 10},
                {'plu': '10050', 'name': 'TITAN KOPI YCG', 'qty_sold': 5, 'unit_price': 12000, 'sales_amount': 60000, 'qty_stock': 0, 'pkm': 10},
            ],
            banner_rows=['LAPORAN POSISI PERSEDIAAN', 'Periode s/d : 15-10-2026'],
        )
        res = JsApi().import_daily_pareto_dialog(file_path=xlsx_path)
        self.assertTrue(res['success'])
        self.assertGreaterEqual(res.get('excluded_ycg_count', 0), 2)
        ttn = get_ttn_stock_tracking_data('2026-10-15')
        self.assertEqual([x['plu'] for x in ttn['items']], ['7400010'])

    def test_tier1_f10_05_monthly_get_period_data_retains_ycg_for_pos_reconciliation(self):
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '13002', 'name': 'AQUA 600ML', 'qty_sold': 200, 'unit_price': 5000, 'sales_amount': 1000000},
            {'plu': '19001', 'name': 'KOPI YCG', 'qty_sold': 100, 'unit_price': 5000, 'sales_amount': 500000},
        ]))
        res = JsApi().get_period_data(pid)
        self.assertTrue(res['success'])
        self.assertEqual({x['plu'] for x in res['items']}, {'13002', '19001'})
        self.assertAlmostEqual(res['kpi']['total_sales'], 1500000.0, places=2)

    def test_tier1_f10_06_ttn_tracking_excludes_ycg_from_items_and_kpi(self):
        save_ttn_stock_records_batch([
            {'report_date': '2026-10-15', 'plu': '7400010', 'name': 'TELUR AYAM', 'qty_stock': 5, 'qty_sold': 10, 'unit_price': 20000, 'sales_amount': 200000, 'pkm': 10, 'pareto_class': 'A', 'status': 'AVAILABLE'},
            {'report_date': '2026-10-15', 'plu': '7400020', 'name': 'TITAN ROTI YCG', 'qty_stock': 0, 'qty_sold': 10, 'unit_price': 15000, 'sales_amount': 150000, 'pkm': 10, 'pareto_class': 'A', 'status': 'OOS'},
        ])
        ttn = get_ttn_stock_tracking_data('2026-10-15')
        self.assertEqual([x['plu'] for x in ttn['items']], ['7400010'])
        self.assertEqual(ttn['kpi']['total_sku'], 1)
        self.assertEqual(ttn['kpi']['oos_sku'], 0)
        self.assertAlmostEqual(ttn['kpi']['total_sales'], 200000.0, places=2)

    # --- F11: PKM Enrichment from Latest Monthly Pareto ---
    def test_tier1_f11_01_get_latest_items_lookup_returns_pkm(self):
        save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '13002', 'name': 'AQUA AIR MINERAL 600ML', 'qty_sold': 500, 'unit_price': 3500, 'sales_amount': 1750000, 'pkm': 48.0, 'pareto_class': 'A'}
        ]))
        plu_map, name_map = get_latest_items_lookup()
        self.assertEqual(plu_map['13002']['pkm'], 48.0)
        self.assertEqual(name_map['AQUA AIR MINERAL 600ML']['pkm'], 48.0)

    def test_tier1_f11_02_upload_pb_session_enriches_pkm_for_pure_stock_lpp(self):
        save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '13002', 'name': 'AQUA AIR MINERAL 600ML', 'qty_sold': 500, 'unit_price': 3500, 'sales_amount': 1750000, 'pkm': 48.0, 'pareto_class': 'A'}
        ]))
        xlsx_path = os.path.join(self.temp_dir, 'lpp_no_pkm.xlsx')
        write_synthetic_excel(
            xlsx_path,
            [{'plu': '13002', 'name': 'AQUA AIR MINERAL 600ML', 'qty_sold': 0, 'unit_price': 0, 'sales_amount': 0, 'qty_stock': 5}],
            headers=['No', 'PLU', 'Nama Barang', 'Qty', 'Harga', 'Penjualan', 'Stok'],
            banner_rows=['LAPORAN POSISI PERSEDIAAN'],
        )
        res = JsApi(window=make_mock_window([xlsx_path])).upload_pb_session_dialog()
        self.assertTrue(res['success'])
        row = get_pb_session_items(res['session_id']).iloc[0]
        self.assertEqual(float(row['pkm']), 48.0)
        self.assertEqual(row['pareto_class'], 'A')
        self.assertEqual(float(row['unit_price']), 3500.0)
        self.assertEqual(float(row['qty_sold']), 500.0)
        self.assertEqual(float(row['sales_amount']), 1750000.0)

    def test_tier1_f11_03_upload_pb_session_enriches_pkm_even_when_sales_gt_zero(self):
        save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '13002', 'name': 'AQUA AIR MINERAL 600ML', 'qty_sold': 500, 'unit_price': 3500, 'sales_amount': 1750000, 'pkm': 48.0, 'pareto_class': 'A'}
        ]))
        xlsx_path = os.path.join(self.temp_dir, 'daily_sales_no_pkm.xlsx')
        write_synthetic_excel(
            xlsx_path,
            [{'plu': '13002', 'name': 'AQUA AIR MINERAL 600ML', 'qty_sold': 20, 'unit_price': 3500, 'sales_amount': 70000, 'qty_stock': 5, 'pkm': 0}],
            banner_rows=['LAPORAN POSISI PERSEDIAAN'],
        )
        res = JsApi(window=make_mock_window([xlsx_path])).upload_pb_session_dialog()
        self.assertTrue(res['success'])
        row = get_pb_session_items(res['session_id']).iloc[0]
        self.assertEqual(float(row['pkm']), 48.0)
        self.assertEqual(float(row['qty_sold']), 20.0)
        self.assertEqual(float(row['sales_amount']), 70000.0)

    def test_tier1_f11_04_import_daily_pareto_enriches_ttn_pkm(self):
        save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '7400001', 'name': 'TELUR AYAM 1KG', 'qty_sold': 80, 'unit_price': 28000, 'sales_amount': 2240000, 'pkm': 24.0, 'pareto_class': 'A'},
            {'plu': '7400002', 'name': 'ROTI TITAN', 'qty_sold': 60, 'unit_price': 15000, 'sales_amount': 900000, 'pkm': 16.0, 'pareto_class': 'B'},
        ]))
        xlsx_path = os.path.join(self.temp_dir, 'ttn_no_pkm.xlsx')
        write_synthetic_excel(
            xlsx_path,
            [
                {'plu': '7400001', 'name': 'TELUR AYAM 1KG', 'qty_sold': 0, 'unit_price': 0, 'sales_amount': 0, 'qty_stock': 0, 'pkm': 0},
                {'plu': '7400002', 'name': 'ROTI TITAN', 'qty_sold': 5, 'unit_price': 15000, 'sales_amount': 75000, 'qty_stock': 3, 'pkm': 0},
            ],
            banner_rows=['LAPORAN POSISI PERSEDIAAN', 'Periode s/d : 15-10-2026'],
        )
        res = JsApi().import_daily_pareto_dialog(file_path=xlsx_path)
        self.assertTrue(res['success'])
        items_by_plu = {x['plu']: x for x in get_ttn_stock_tracking_data('2026-10-15')['items']}
        self.assertEqual(items_by_plu['7400001']['pkm'], 24.0)
        self.assertEqual(items_by_plu['7400002']['pkm'], 16.0)

    def test_tier1_f11_05_latest_period_wins_for_pkm_lookup(self):
        save_period_data({
            'period_label': 'Juli 2026', 'store_name': 'OMI',
            'period_start': '01-07-2026', 'period_end': '31-07-2026', 'year': 2026, 'month_no': 7,
        }, make_period_df([
            {'plu': '13002', 'name': 'AQUA 600ML', 'qty_sold': 100, 'unit_price': 3000, 'sales_amount': 300000, 'pkm': 30.0}
        ]))
        save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '13002', 'name': 'AQUA 600ML', 'qty_sold': 200, 'unit_price': 3000, 'sales_amount': 600000, 'pkm': 60.0}
        ]))
        plu_map, _ = get_latest_items_lookup()
        self.assertEqual(plu_map['13002']['pkm'], 60.0)

    # --- F12: PB Indogrosir (channel_tab='DC', status_sederhana, order_overrides) ---
    def test_tier1_f12_01_channel_tab_dc_filters_out_74_and_titan(self):
        df = pd.DataFrame([
            {'plu': '13002', 'name': 'AQUA 600ML', 'qty_sold': 100, 'unit_price': 3500, 'sales_amount': 350000, 'qty_stock': 0, 'pkm': 40, 'pareto_class': 'A'},
            {'plu': '7400001', 'name': 'TELUR AYAM', 'qty_sold': 80, 'unit_price': 28000, 'sales_amount': 2240000, 'qty_stock': 0, 'pkm': 20, 'pareto_class': 'A'},
            {'plu': '10055', 'name': 'TITAN ROTI TAWAR', 'qty_sold': 50, 'unit_price': 15000, 'sales_amount': 750000, 'qty_stock': 0, 'pkm': 10, 'pareto_class': 'B'},
        ])
        pb_dc, _ = calculate_pb_recommendations(df, channel_tab='DC')
        self.assertEqual(list(pb_dc['plu']), ['13002'])
        pb_all, _ = calculate_pb_recommendations(df)
        self.assertEqual(set(pb_all['plu']), {'13002', '7400001', '10055'})

    def test_tier1_f12_02_status_sederhana_maps_all_4_operational_statuses(self):
        df = pd.DataFrame([
            {'plu': '1001', 'name': 'ITEM HABIS', 'qty_sold': 100, 'unit_price': 3000, 'sales_amount': 300000, 'qty_stock': 0, 'pkm': 20, 'pareto_class': 'A'},
            {'plu': '1002', 'name': 'ITEM MENIPIS', 'qty_sold': 100, 'unit_price': 3000, 'sales_amount': 300000, 'qty_stock': 5, 'pkm': 20, 'pareto_class': 'A'},
            {'plu': '1003', 'name': 'ITEM AMAN', 'qty_sold': 60, 'unit_price': 3000, 'sales_amount': 180000, 'qty_stock': 20, 'pkm': 20, 'pareto_class': 'A'},
            {'plu': '1004', 'name': 'ITEM BERLEBIH', 'qty_sold': 2, 'unit_price': 3000, 'sales_amount': 6000, 'qty_stock': 40, 'pkm': 20, 'pareto_class': 'C'},
        ])
        pb_main, _ = calculate_pb_recommendations(df, threshold=25.0, channel_tab='DC')
        pb_over, _ = calculate_pb_recommendations(df, stock_filter='OVERLOAD', channel_tab='DC')
        status_map = dict(zip(pb_main['plu'], pb_main['status_sederhana']))
        status_map.update(dict(zip(pb_over['plu'], pb_over['status_sederhana'])))
        self.assertEqual(status_map.get('1001'), 'Habis')
        self.assertEqual(status_map.get('1002'), 'Menipis')
        self.assertEqual(status_map.get('1003'), 'Aman')
        self.assertEqual(status_map.get('1004'), 'Berlebih')

    def test_tier1_f12_03_api_get_pb_data_serializes_status_sederhana_and_ycg_count(self):
        df = make_period_df([
            {'plu': '1001', 'name': 'INDOMIE GORENG', 'qty_sold': 100, 'unit_price': 3000, 'sales_amount': 300000, 'qty_stock': 0, 'pkm': 20, 'pareto_class': 'A'},
            {'plu': '19001', 'name': 'KOPI YCG', 'qty_sold': 50, 'unit_price': 5000, 'sales_amount': 250000, 'qty_stock': 0, 'pkm': 20, 'pareto_class': 'B'},
        ])
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, df)
        res = JsApi().get_pb_data(period_id=pid, channel_tab='DC', use_session=False)
        self.assertTrue(res['success'])
        self.assertEqual(len(res['items']), 1)
        self.assertEqual(res['items'][0]['status_sederhana'], 'Habis')
        self.assertEqual(res['metrics'].get('excluded_ycg_count'), 1)

    def test_tier1_f12_04_export_pb_excel_applies_order_overrides_and_totals(self):
        df = make_period_df([
            {'plu': '1001', 'name': 'AQUA 600ML', 'qty_sold': 100, 'unit_price': 3000, 'sales_amount': 300000, 'qty_stock': 0, 'pkm': 40, 'pareto_class': 'A'},
            {'plu': '1002', 'name': 'INDOMIE GORENG', 'qty_sold': 80, 'unit_price': 2500, 'sales_amount': 200000, 'qty_stock': 0, 'pkm': 30, 'pareto_class': 'A'},
        ])
        save_pb_session({'session_label': 'PB Test', 'source_filename': 'pb.xlsx', 'store_name': 'OMI', 'session_date': '15-10-2026'}, df)
        out_xlsx = os.path.join(self.temp_dir, 'pb_override.xlsx')
        api = JsApi(window=make_mock_window(out_xlsx))
        res = api.export_pb_excel(
            channel_tab='DC',
            use_session=True,
            order_overrides={'1001': 12, '1002': 8},
        )
        self.assertTrue(res['success'])
        wb = openpyxl.load_workbook(out_xlsx)
        try:
            ws = wb.active
            self.assertEqual(ws.cell(row=5, column=4).value, '20 Pcs')
            self.assertEqual(ws.cell(row=5, column=5).value, 'Rp 56.000')
            rows_by_plu = {
                str(ws.cell(row=r, column=2).value): (
                    ws.cell(row=r, column=17).value,
                    ws.cell(row=r, column=18).value,
                )
                for r in range(8, ws.max_row + 1)
                if ws.cell(row=r, column=2).value
            }
            self.assertEqual(rows_by_plu['1001'], (12, 36000.0))
            self.assertEqual(rows_by_plu['1002'], (8, 20000.0))
        finally:
            wb.close()

    def test_tier1_f12_05_export_pb_excel_retains_legacy_headers(self):
        df = make_period_df([
            {'plu': '1001', 'name': 'AQUA 600ML', 'qty_sold': 100, 'unit_price': 3000, 'sales_amount': 300000, 'qty_stock': 0, 'pkm': 40, 'pareto_class': 'A'},
        ])
        save_pb_session({'session_label': 'PB Test', 'source_filename': 'pb.xlsx', 'store_name': 'OMI', 'session_date': '15-10-2026'}, df)
        out_xlsx = os.path.join(self.temp_dir, 'pb_headers.xlsx')
        res = JsApi(window=make_mock_window(out_xlsx)).export_pb_excel(channel_tab='DC', use_session=True)
        self.assertTrue(res['success'])
        wb = openpyxl.load_workbook(out_xlsx)
        try:
            ws = wb.active
            headers = [ws.cell(row=7, column=c).value for c in range(1, 23)]
            for required in ('Safety Stock', 'Min Stock', 'Max Stock', 'Status & Zona Stok'):
                self.assertIn(required, headers)
        finally:
            wb.close()

    def test_tier1_f12_06_frontend_order_overrides_updates_budget_and_export_call(self):
        mock_pb = {
            'success': True,
            'is_daily_session': True,
            'session_info': {'source_filename': 'pb.xlsx', 'total_items': 1, 'session_date': '15-10-2026'},
            'metrics': {
                'total_estimasi_budget': 50000, 'total_order_units': 5, 'total_oos': 1,
                'total_safety_kritis': 1, 'total_reorder': 0, 'total_overload': 0, 'total_overload_capital': 0,
            },
            'items': [{
                'plu': '1001', 'name': 'BERAS 5KG', 'retail_dept': 'Sembako', 'pareto_class': 'A',
                'qty_stock': 0, 'pkm': 10, 'qty_sold': 50, 'unit_price': 10000,
                'rekomendasi_order': 5, 'estimasi_biaya': 50000, 'status_sederhana': 'Habis',
            }],
        }
        res = run_node_vm("""
            currentPeriodId = 1;
            switchNav('pb');
            await Promise.resolve();
            const inp = document.querySelector('#pb-table-body input');
            if (!inp) throw new Error('Expected inline Order (Pcs) <input> in #pb-table-body');
            inp.value = '20';
            if (inp.attributes.onchange) await eval(inp.attributes.onchange.replace(/this/g, 'inp'));
            else if (inp.attributes.oninput) await eval(inp.attributes.oninput.replace(/this/g, 'inp'));
            else if (typeof onPbOrderOverrideChange === 'function') onPbOrderOverrideChange('1001', '20');
            const footerBudget = document.getElementById('pb-footer-budget').textContent;
            await exportPbExcelFile();
            const expCall = __apiCalls.find(c => c.method === 'export_pb_excel');
            return {
              overrideVal: pbOrderOverrides['1001'],
              footerBudget,
              exportArgs: expCall ? expCall.args : null,
            };
        """, mock_responses={'get_pb_data': mock_pb, 'export_pb_excel': {'success': True}})
        self.assertEqual(res['overrideVal'], 20)
        self.assertIn('200.000', res['footerBudget'])
        self.assertIsNotNone(res['exportArgs'])
        self.assertEqual(res['exportArgs'][-2], {'1001': 20})
        self.assertEqual(res['exportArgs'][-1], 'ALL')

    # --- F13: Stok TTN OOS-First Sort & Daily LPP Import ---
    def test_tier1_f13_01_ttn_sorts_oos_and_deficit_first_by_highest_sales(self):
        save_ttn_stock_records_batch([
            {'report_date': '2026-10-15', 'plu': '7400001', 'name': 'AVAIL TOP', 'qty_stock': 50, 'qty_sold': 200, 'unit_price': 25000, 'sales_amount': 5000000, 'pkm': 30, 'pareto_class': 'A', 'status': 'AVAILABLE'},
            {'report_date': '2026-10-15', 'plu': '7400002', 'name': 'OOS MED', 'qty_stock': 0, 'qty_sold': 40, 'unit_price': 30000, 'sales_amount': 1200000, 'pkm': 20, 'pareto_class': 'A', 'status': 'OOS'},
            {'report_date': '2026-10-15', 'plu': '7400003', 'name': 'DEFICIT', 'qty_stock': -3, 'qty_sold': 25, 'unit_price': 32000, 'sales_amount': 800000, 'pkm': 15, 'pareto_class': 'B', 'status': 'OOS'},
            {'report_date': '2026-10-15', 'plu': '7400004', 'name': 'OOS TOP', 'qty_stock': 0, 'qty_sold': 100, 'unit_price': 25000, 'sales_amount': 2500000, 'pkm': 25, 'pareto_class': 'A', 'status': 'OOS'},
            {'report_date': '2026-10-15', 'plu': '7400005', 'name': 'AVAIL LOW', 'qty_stock': 10, 'qty_sold': 10, 'unit_price': 30000, 'sales_amount': 300000, 'pkm': 10, 'pareto_class': 'C', 'status': 'AVAILABLE'},
        ])
        ttn = get_ttn_stock_tracking_data('2026-10-15')
        self.assertEqual([x['plu'] for x in ttn['items']], ['7400004', '7400002', '7400003', '7400001', '7400005'])

    def test_tier1_f13_02_ttn_oos_tie_breaks_by_qty_sold_then_name(self):
        save_ttn_stock_records_batch([
            {'report_date': '2026-10-15', 'plu': '7400011', 'name': 'ZEBRA TITAN', 'qty_stock': 0, 'qty_sold': 10, 'unit_price': 50000, 'sales_amount': 500000, 'pkm': 10, 'pareto_class': 'B', 'status': 'OOS'},
            {'report_date': '2026-10-15', 'plu': '7400012', 'name': 'ALPHA TITAN', 'qty_stock': 0, 'qty_sold': 10, 'unit_price': 50000, 'sales_amount': 500000, 'pkm': 10, 'pareto_class': 'B', 'status': 'OOS'},
            {'report_date': '2026-10-15', 'plu': '7400013', 'name': 'BETA TITAN', 'qty_stock': 0, 'qty_sold': 25, 'unit_price': 20000, 'sales_amount': 500000, 'pkm': 10, 'pareto_class': 'B', 'status': 'OOS'},
        ])
        ttn = get_ttn_stock_tracking_data('2026-10-15')
        self.assertEqual([x['plu'] for x in ttn['items']], ['7400013', '7400012', '7400011'])

    def test_tier1_f13_03_import_daily_pareto_isolates_ttn_from_periods_and_pb_sessions(self):
        xlsx_path = os.path.join(self.temp_dir, 'ttn_only.xlsx')
        write_synthetic_excel(
            xlsx_path,
            [
                {'plu': '7400001', 'name': 'TELUR AYAM', 'qty_sold': 10, 'unit_price': 25000, 'sales_amount': 250000, 'qty_stock': 0, 'pkm': 10},
                {'plu': '13002', 'name': 'AQUA 600ML', 'qty_sold': 50, 'unit_price': 3500, 'sales_amount': 175000, 'qty_stock': 20, 'pkm': 30},
            ],
            banner_rows=['LAPORAN POSISI PERSEDIAAN', 'Periode s/d : 15-10-2026'],
        )
        res = JsApi().import_daily_pareto_dialog(file_path=xlsx_path)
        self.assertTrue(res['success'])
        self.assertEqual(res['ttn_count'], 1)
        self.assertEqual(len(get_all_periods()), 0)
        self.assertIsNone(get_active_pb_session())

    def test_tier1_f13_04_ttn_status_filters_preserve_full_date_kpi(self):
        save_ttn_stock_records_batch([
            {'report_date': '2026-10-15', 'plu': '7400001', 'name': 'AVAIL 1', 'qty_stock': 12, 'qty_sold': 5, 'unit_price': 10000, 'sales_amount': 50000, 'pkm': 10, 'pareto_class': 'B', 'status': 'AVAILABLE'},
            {'report_date': '2026-10-15', 'plu': '7400002', 'name': 'OOS 1', 'qty_stock': 0, 'qty_sold': 15, 'unit_price': 10000, 'sales_amount': 150000, 'pkm': 10, 'pareto_class': 'A', 'status': 'OOS'},
        ])
        oos_res = get_ttn_stock_tracking_data('2026-10-15', status_filter='OOS')
        avail_res = get_ttn_stock_tracking_data('2026-10-15', status_filter='AVAILABLE')
        self.assertEqual([x['plu'] for x in oos_res['items']], ['7400002'])
        self.assertEqual([x['plu'] for x in avail_res['items']], ['7400001'])
        self.assertEqual(oos_res['kpi']['total_sku'], 2)

    def test_tier1_f13_05_ttn_multidate_populates_descending_dates_and_item_history(self):
        save_ttn_stock_records_batch([
            {'report_date': '2026-10-14', 'plu': '7400001', 'name': 'TELUR AYAM', 'qty_stock': 10, 'qty_sold': 5, 'unit_price': 25000, 'sales_amount': 125000, 'pkm': 20, 'pareto_class': 'A', 'status': 'AVAILABLE'},
            {'report_date': '2026-10-15', 'plu': '7400001', 'name': 'TELUR AYAM', 'qty_stock': 0, 'qty_sold': 12, 'unit_price': 25000, 'sales_amount': 300000, 'pkm': 20, 'pareto_class': 'A', 'status': 'OOS'},
        ])
        ttn = get_ttn_stock_tracking_data()
        self.assertEqual(ttn['dates'], ['2026-10-15', '2026-10-14'])
        self.assertEqual([h['date'] for h in ttn['items'][0]['history']], ['2026-10-14', '2026-10-15'])

    # --- F14: Backend get_period_data Trimming, conn.close() & Frontend Lazy Loading ---
    def test_tier1_f14_01_get_period_data_skips_trimmed_weekly_qualification_helpers(self):
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '13002', 'name': 'AQUA 600ML', 'qty_sold': 100, 'unit_price': 3500, 'sales_amount': 350000, 'qty_stock': 15, 'pkm': 40}
        ]))
        api = JsApi()
        self.assertFalse(hasattr(db_module, 'get_latest_weekly_stock_snapshot'))
        self.assertFalse(hasattr(db_module, 'get_weekly_snapshot_items_map'))
        patches = [
            patch('src.database.get_distinct_plu_prefixes', side_effect=AssertionError('Must not call get_distinct_plu_prefixes')),
            patch('src.database.get_latest_lpp_snapshot', side_effect=AssertionError('Must not call get_latest_lpp_snapshot')),
            patch('src.database.get_lpp_snapshot_items_map', side_effect=AssertionError('Must not call get_lpp_snapshot_items_map')),
            patch('src.pb_engine.evaluate_class_aware_stock_qualification', side_effect=AssertionError('Must not call evaluate_class_aware_stock_qualification')),
        ]
        for attr in ('get_distinct_plu_prefixes', 'get_latest_lpp_snapshot', 'get_lpp_snapshot_items_map', 'evaluate_class_aware_stock_qualification'):
            if hasattr(api_module, attr):
                patches.append(patch(f'src.api.{attr}', side_effect=AssertionError(f'Must not call {attr}')))
        with contextlib.ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            res = api.get_period_data(pid)
        self.assertTrue(res['success'])
        self.assertEqual(len(res['items']), 1)

    def test_tier1_f14_02_get_period_data_returns_required_core_item_keys(self):
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '13002', 'name': 'AQUA 600ML', 'qty_sold': 100, 'unit_price': 3500, 'sales_amount': 350000, 'qty_stock': 15, 'pkm': 40}
        ]))
        res = JsApi().get_period_data(pid)
        self.assertTrue(res['success'])
        item = res['items'][0]
        for key in ('rank_no', 'plu', 'name', 'pareto_class', 'qty_sold', 'unit_price', 'sales_amount', 'cum_pct', 'qty_stock', 'pkm', 'category_code', 'category_label', 'category_icon', 'is_custom_category'):
            self.assertIn(key, item, f'Missing core key {key} in get_period_data item')

    def test_tier1_f14_03_database_functions_wrap_connections_with_try_finally_close(self):
        db_dir = os.path.join(REPO_ROOT, 'src', 'db')
        db_files = [os.path.join(REPO_ROOT, 'src', 'database.py')]
        if os.path.isdir(db_dir):
            for fname in sorted(os.listdir(db_dir)):
                if fname.endswith('.py'):
                    db_files.append(os.path.join(db_dir, fname))

        funcs_with_conn = []
        for db_file in db_files:
            db_src = read_text_utf8(db_file)
            rel_label = os.path.relpath(db_file, REPO_ROOT).replace('\\', '/')
            tree = ast.parse(db_src)
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef):
                    src_seg = ast.get_source_segment(db_src, node) or ''
                    if (
                        'get_connection()' in src_seg
                        or '_call_get_connection()' in src_seg
                        or 'sqlite3.connect(' in src_seg
                    ):
                        if node.name in ('get_connection', '_call_get_connection'):
                            continue
                        funcs_with_conn.append((rel_label, node.name, node))

        self.assertGreater(len(funcs_with_conn), 10)
        for rel_label, fname, fnode in funcs_with_conn:
            has_finally_close = False
            for child in ast.walk(fnode):
                if isinstance(child, ast.Try):
                    finally_src = ' '.join(ast.dump(s) for s in child.finalbody)
                    if 'close' in finally_src:
                        has_finally_close = True
                        break
            self.assertTrue(has_finally_close, f'{rel_label}:{fname} must wrap connection in try...finally: conn.close()')

    def test_tier1_f14_04_frontend_boot_lazy_loads_dashboard_only(self):
        res = run_node_vm("""
            await loadPeriodsInitial();
            const methods = __apiCalls.map(c => c.method);
            const paretoRowsAtBoot = document.getElementById('pareto-table-body').children.length;
            return { methods, paretoRowsAtBoot };
        """, mock_responses={
            'get_periods': {'success': True, 'periods': [{'id': 1, 'period_label': 'Agustus 2026', 'store_name': 'OMI', 'year': 2026, 'total_items': 1, 'total_sales': 350000}]},
            'get_period_data': {
                'success': True,
                'period': {'id': 1, 'period_label': 'Agustus 2026'},
                'kpi': {'total_sales': 350000, 'total_qty': 100, 'total_sku': 1, 'class_a_sales': 350000, 'class_a_pct': 100, 'class_a_sku': 1, 'class_a_sku_pct': 100, 'class_b_sales': 0, 'class_b_pct': 0, 'class_b_sku': 0, 'class_b_sku_pct': 0, 'class_c_sales': 0, 'class_c_pct': 0, 'class_c_sku': 0, 'class_c_sku_pct': 0},
                'items': [{'plu': '13002', 'name': 'AQUA 600ML', 'pareto_class': 'A', 'qty_sold': 100, 'unit_price': 3500, 'sales_amount': 350000, 'cum_pct': 100, 'category_code': 'MINUMAN', 'category_label': 'Minuman', 'category_icon': '🥤'}],
            },
            'get_available_years': {'success': True, 'years': [2026]},
        })
        self.assertIn('get_periods', res['methods'])
        self.assertIn('get_period_data', res['methods'])
        for forbidden in ('get_pb_data', 'get_ttn_stock_tracking', 'get_friday_radar_alert', 'get_multi_period_recap', 'get_top_flop_pareto_data'):
            self.assertNotIn(forbidden, res['methods'])
        # Pareto table must NOT be rendered while dashboard is active
        self.assertEqual(res['paretoRowsAtBoot'], 1)  # initial placeholder row only

    def test_tier1_f14_05_frontend_lazy_loads_pb_and_trend_on_switchnav(self):
        res = run_node_vm("""
            currentPeriodId = 1;
            currentPeriodData = { items: [{ plu: '13002', name: 'AQUA 600ML', pareto_class: 'A', qty_sold: 100, unit_price: 3500, sales_amount: 350000, cum_pct: 100, category_code: 'MINUMAN', category_label: 'Minuman' }] };
            switchNav('pareto');
            await Promise.resolve();
            const paretoRows = document.getElementById('pareto-table-body').children.length;
            switchNav('pb');
            await Promise.resolve();
            switchNav('trend');
            await Promise.resolve();
            return { paretoRows, methods: __apiCalls.map(c => c.method) };
        """, mock_responses={
            'get_pb_data': {'success': True, 'items': [], 'metrics': {}},
            'search_trend_items': {'success': True, 'items': []},
        })
        self.assertEqual(res['paretoRows'], 1)
        self.assertIn('get_pb_data', res['methods'])
        self.assertIn('search_trend_items', res['methods'])


# ==============================================================================
# TIER 2: BOUNDARY & CORNER CASES (>=5 checks per feature across F1-F14)
# ==============================================================================
class TestTier2BoundaryAndCornerCases(IsolatedDbTestCase):
    """Tier 2: Boundary Value Analysis, null/empty/malformed inputs & corner cases across F1-F14."""

    # --- F1 Boundary Cases ---
    def test_tier2_f01_01_switchnav_nonexistent_does_not_throw_and_recovers(self):
        res = run_node_vm("""
            switchNav('nonexistent_view');
            switchNav('dashboard');
            return document.getElementById('view-dashboard').classList.contains('active');
        """)
        self.assertTrue(res)

    def test_tier2_f01_02_switchnav_null_empty_undefined_is_noop(self):
        res = run_node_vm("""
            switchNav('pareto');
            switchNav(null);
            switchNav('');
            switchNav(undefined);
            return document.getElementById('view-pareto').classList.contains('active');
        """)
        self.assertTrue(res)

    def test_tier2_f01_03_switchnav_removed_views_is_safe(self):
        res = run_node_vm("""
            switchNav('recap');
            switchNav('ttn');
            switchNav('periods');
            return true;
        """)
        self.assertTrue(res)

    def test_tier2_f01_04_rapid_tab_cycling_leaves_strictly_one_active_view_and_nav(self):
        res = run_node_vm("""
            for (const v of ['dashboard', 'pareto', 'pb', 'trend', 'dashboard', 'trend']) {
              switchNav(v);
            }
            return {
              activeViews: document.querySelectorAll('.view-container.active').length,
              activeDesktop: document.querySelectorAll('.nav-btn.active').length,
              activeMobile: document.querySelectorAll('.mobile-nav-btn.active').length,
            };
        """)
        self.assertEqual(res, {'activeViews': 1, 'activeDesktop': 1, 'activeMobile': 1})

    def test_tier2_f01_05_every_nav_btn_onclick_matches_its_data_nav(self):
        _, parser = parse_index_html()
        for btn in parser.nav_buttons + parser.mobile_nav_buttons:
            dn = btn['data-nav']
            self.assertIn(f"switchNav('{dn}'", btn['onclick'].replace('"', "'"))

    # --- F2 Boundary Cases ---
    def test_tier2_f02_01_empty_periods_table_renders_single_colspan_7_row(self):
        res = run_node_vm("""
            allPeriods = [];
            renderPeriodManagementTable();
            return document.getElementById('period-mgmt-body').innerHTML;
        """)
        self.assertIn('colspan="7"', res)

    def test_tier2_f02_02_open_periods_modal_handles_missing_element_gracefully(self):
        res = run_node_vm("""
            const m = document.getElementById('periods-modal');
            if (m) m.id = 'periods-modal-removed';
            openPeriodsModal();
            closePeriodsModal();
            return true;
        """)
        self.assertTrue(res)

    def test_tier2_f02_03_period_label_with_single_quote_safely_escaped(self):
        res = run_node_vm("""
            allPeriods = [{ id: 1, period_label: "O'MI Agustus 2026", store_name: "OMI'S", total_items: 5, total_sales: 1000, imported_at: '2026-08-31' }];
            renderPeriodManagementTable();
            const btn = document.querySelector('#period-mgmt-body button');
            return { hasBtn: Boolean(btn), html: document.getElementById('period-mgmt-body').innerHTML };
        """)
        self.assertTrue(res['hasBtn'])
        self.assertIn('Agustus 2026', res['html'])

    def test_tier2_f02_04_deleting_active_period_reloads_periods_list(self):
        res = run_node_vm("""
            allPeriods = [{ id: 99, period_label: 'Agustus 2026', store_name: 'OMI', total_items: 1, total_sales: 1000 }];
            currentPeriodId = 99;
            await deletePeriod(99, 'Agustus 2026');
            return __apiCalls.map(c => c.method);
        """, mock_responses={
            'delete_period_by_id': {'success': True},
            'get_periods': {'success': True, 'periods': []},
        })
        self.assertIn('delete_period_by_id', res)
        self.assertIn('get_periods', res)

    def test_tier2_f02_05_periods_modal_table_wrapped_in_table_container(self):
        _, parser = parse_index_html()
        tbl = [t for t in parser.tables if t['tbody_id'] == 'period-mgmt-body'][0]
        self.assertTrue(tbl['has_table_container'])
        self.assertEqual(tbl['th_count'], 7)

    # --- F3 Boundary Cases ---
    def test_tier2_f03_01_no_js_calls_get_element_by_id_with_removed_or_missing_ids(self):
        _, parser = parse_index_html()
        html_ids = set(parser.elements_by_id.keys())
        dynamic_prefixes = ('unclass-sel-', 'view-', 'pb-order-', 'pill-cat-', 'ttn-pill-')
        for fname in os.listdir(JS_DIR):
            if not fname.endswith('.js'):
                continue
            js_text = read_text_utf8(os.path.join(JS_DIR, fname))
            for match in re.finditer(r"document\.getElementById\(\s*['\"]([^'\"]+)['\"]\s*\)", js_text):
                target_id = match.group(1)
                self.assertNotIn(target_id, REMOVED_DOM_IDS, f'{fname} still references removed ID #{target_id}')
                if not any(target_id.startswith(p) for p in dynamic_prefixes):
                    self.assertIn(target_id, html_ids, f'{fname} references missing ID #{target_id} not in index.html')

    def test_tier2_f03_02_app_js_removes_radar_and_recap_references(self):
        app_js = read_text_utf8(os.path.join(JS_DIR, 'app.js'))
        for forbidden in ('loadDashboardFridayRadarAlert', 'loadMultiPeriodRecap', 'recapData'):
            self.assertNotIn(forbidden, app_js)

    def test_tier2_f03_03_recap_methods_exist_and_legacy_radar_removed_from_jsapi(self):
        api = JsApi()
        for m in ('get_multi_period_recap', 'export_recap_excel'):
            self.assertTrue(callable(getattr(api, m, None)), f'Method JsApi.{m} must remain callable')
        for removed in ('get_friday_radar_alert', 'get_whatsapp_alert_text'):
            self.assertFalse(hasattr(api, removed), f'Removed legacy method JsApi.{removed} must not exist')

    def test_tier2_f03_04_html_has_zero_duplicate_element_ids(self):
        _, parser = parse_index_html()
        dups = {k: v for k, v in parser.id_counts.items() if v > 1}
        self.assertEqual(dups, {}, f'Duplicate HTML IDs detected: {dups}')

    def test_tier2_f03_05_view_pb_free_of_friday_sop_and_doh_str_jargon(self):
        _, parser = parse_index_html()
        pb_text = parser.view_texts.get('view-pb', '')
        for jargon in ('SOP HARI JUMAT', 'Panduan Alur PB Hari Jumat', 'Weekend Alert', 'DOH', 'STR%'):
            self.assertNotIn(jargon, pb_text)

    # --- F4 Boundary Cases ---
    def test_tier2_f04_01_empty_period_no_zerodivision_backend_or_frontend(self):
        pid = save_period_data({
            'period_label': 'Kosong 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, pd.DataFrame(columns=['no', 'plu', 'name', 'qty_sold', 'unit_price', 'sales_amount', 'qty_stock', 'pkm', 'pareto_class', 'cum_pct', 'rank_no']))
        res = JsApi().get_period_data(pid)
        self.assertTrue(res['success'])
        self.assertEqual(res['kpi']['total_sales'], 0.0)
        self.assertEqual(res['kpi']['class_a_pct'], 0.0)
        html_out = run_node_vm("""
            renderDashboardKPI({ kpi: { total_sales: 0, total_qty: 0, total_sku: 0, class_a_sales: 0, class_a_pct: 0, class_a_sku: 0, class_a_sku_pct: 0, class_b_sales: 0, class_b_pct: 0, class_b_sku: 0, class_b_sku_pct: 0, class_c_sales: 0, class_c_pct: 0, class_c_sku: 0, class_c_sku_pct: 0 } });
            renderDashboardTop10([]);
            return document.getElementById('dashboard-top10-body').children.length;
        """)
        self.assertEqual(html_out, 1)

    def test_tier2_f04_02_fewer_than_10_items_renders_exact_count(self):
        res = run_node_vm("""
            renderDashboardTop10([
              { plu: '1', name: 'A', pareto_class: 'A', qty_sold: 10, sales_amount: 1000, cum_pct: 40 },
              { plu: '2', name: 'B', pareto_class: 'A', qty_sold: 5, sales_amount: 500, cum_pct: 80 },
              { plu: '3', name: 'C', pareto_class: 'B', qty_sold: 2, sales_amount: 200, cum_pct: 100 }
            ]);
            return document.getElementById('dashboard-top10-body').children.length;
        """)
        self.assertEqual(res, 3)

    def test_tier2_f04_03_100_percent_class_a_period(self):
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '1001', 'name': 'SOLE A', 'qty_sold': 10, 'unit_price': 10000, 'sales_amount': 100000, 'pareto_class': 'A'}
        ]))
        kpi = JsApi().get_period_data(pid)['kpi']
        self.assertEqual(kpi['class_a_pct'], 100.0)
        self.assertEqual(kpi['class_b_pct'], 0.0)
        self.assertEqual(kpi['class_c_pct'], 0.0)

    def test_tier2_f04_04_zero_sales_single_item_guards_zero_division(self):
        pid = save_period_data({
            'period_label': 'Zero 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '1001', 'name': 'ZERO ITEM', 'qty_sold': 0, 'unit_price': 0, 'sales_amount': 0, 'pareto_class': 'C'}
        ]))
        res = JsApi().get_period_data(pid)
        self.assertTrue(res['success'])
        self.assertEqual(res['kpi']['class_c_pct'], 0.0)

    def test_tier2_f04_05_dashboard_view_has_no_friday_radar_or_whatsapp_text(self):
        _, parser = parse_index_html()
        dash_text = parser.view_texts.get('view-dashboard', '')
        self.assertNotIn('RADAR KELAS A', dash_text)
        self.assertNotIn('WhatsApp', dash_text)

    # --- F5 Boundary Cases ---
    def test_tier2_f05_01_search_matches_numeric_plu_substring(self):
        res = run_node_vm("""
            currentPeriodData = {
              items: [
                { plu: '740199', name: 'TELUR MERAH', pareto_class: 'A', qty_sold: 10, unit_price: 20000, sales_amount: 200000, cum_pct: 50, category_code: 'GROSIR_74', category_label: 'Grosir' },
                { plu: '13002', name: 'AQUA 600ML', pareto_class: 'A', qty_sold: 10, unit_price: 3000, sales_amount: 30000, cum_pct: 100, category_code: 'MINUMAN', category_label: 'Minuman' }
              ]
            };
            document.getElementById('pareto-search').value = '7401';
            onParetoFilterChange();
            __flushTimers(180);
            await Promise.resolve();
            return currentFilteredItems.map(i => i.plu);
        """)
        self.assertEqual(res, ['740199'])

    def test_tier2_f05_02_search_regex_and_sql_metacharacters_do_not_crash(self):
        res = run_node_vm("""
            currentPeriodData = {
              items: [{ plu: '1001', name: 'AQUA 600ML', pareto_class: 'A', qty_sold: 10, unit_price: 3000, sales_amount: 30000, cum_pct: 100, category_code: 'MINUMAN', category_label: 'Minuman' }]
            };
            for (const q of [".*+?^$()[]{}|\\\\'", "'; DROP TABLE items;--"]) {
              document.getElementById('pareto-search').value = q;
              onParetoFilterChange();
              __flushTimers(180);
              await Promise.resolve();
            }
            return currentFilteredItems.length;
        """)
        self.assertEqual(res, 0)

    def test_tier2_f05_03_clearing_search_restores_all_items_and_resets_page(self):
        res = run_node_vm("""
            currentPeriodData = {
              items: [
                { plu: '1001', name: 'AQUA', pareto_class: 'A', qty_sold: 10, unit_price: 3000, sales_amount: 30000, cum_pct: 50, category_code: 'MINUMAN', category_label: 'Minuman' },
                { plu: '1002', name: 'INDOMIE', pareto_class: 'B', qty_sold: 10, unit_price: 3000, sales_amount: 30000, cum_pct: 100, category_code: 'SEMBAKO', category_label: 'Sembako' }
              ]
            };
            currentPage = 3;
            document.getElementById('pareto-search').value = 'AQUA';
            onParetoFilterChange();
            __flushTimers(180);
            await Promise.resolve();
            document.getElementById('pareto-search').value = '';
            onParetoFilterChange();
            __flushTimers(180);
            await Promise.resolve();
            return { len: currentFilteredItems.length, page: currentPage };
        """)
        self.assertEqual(res, {'len': 2, 'page': 1})

    def test_tier2_f05_04_combining_category_class_and_search_returns_intersection(self):
        res = run_node_vm("""
            currentPeriodData = {
              items: [
                { plu: '1', name: 'A MILD 16', pareto_class: 'A', qty_sold: 10, unit_price: 30000, sales_amount: 300000, cum_pct: 40, category_code: 'ROKOK', category_label: 'Rokok' },
                { plu: '2', name: 'SURYA MILD', pareto_class: 'B', qty_sold: 10, unit_price: 25000, sales_amount: 250000, cum_pct: 80, category_code: 'ROKOK', category_label: 'Rokok' },
                { plu: '3', name: 'KOPI MILD', pareto_class: 'A', qty_sold: 10, unit_price: 10000, sales_amount: 100000, cum_pct: 100, category_code: 'MINUMAN', category_label: 'Minuman' }
              ]
            };
            paretoCategoryFilter = 'ROKOK';
            paretoClassFilter = 'A';
            document.getElementById('pareto-search').value = 'MILD';
            onParetoFilterChange();
            __flushTimers(180);
            await Promise.resolve();
            return currentFilteredItems.map(i => i.plu);
        """)
        self.assertEqual(res, ['1'])

    def test_tier2_f05_05_top_flop_mode_resets_category_select_to_all(self):
        res = run_node_vm("""
            currentPeriodId = 1;
            currentPeriodData = { items: [] };
            document.getElementById('pareto-category-select').value = 'ROKOK';
            paretoCategoryFilter = 'ROKOK';
            await setParetoMode('TOP_FLOP');
            return {
              selectVal: document.getElementById('pareto-category-select').value,
              filterVal: paretoCategoryFilter,
            };
        """, mock_responses={'get_top_flop_pareto_data': {'success': True, 'items': []}})
        self.assertEqual(res['selectVal'], 'ALL')
        self.assertEqual(res['filterVal'], 'ALL')

    # --- F6 Boundary Cases ---
    def test_tier2_f06_01_top_flop_with_fewer_than_100_items_non_overlapping(self):
        items = [
            {'plu': f'{3000 + i}', 'name': f'SKU {i:02d}', 'qty_sold': i, 'unit_price': 1000, 'sales_amount': i * 1000.0}
            for i in range(1, 61)
        ]
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df(items))
        res = JsApi().get_top_flop_pareto_data(pid, metric='sales')
        self.assertTrue(res['success'])
        self.assertLessEqual(res['total_count'], 100)
        plus = [x['plu'] for x in res['items']]
        self.assertEqual(len(plus), len(set(plus)))

    def test_tier2_f06_02_top_flop_invalid_metric_and_invalid_period(self):
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([{'plu': '1001', 'name': 'AQUA', 'qty_sold': 10, 'unit_price': 3000, 'sales_amount': 30000}]))
        api = JsApi()
        res_bad_metric = api.get_top_flop_pareto_data(pid, metric='invalid_xyz')
        self.assertTrue(res_bad_metric['success'])
        self.assertEqual(res_bad_metric['metric'], 'sales')
        self.assertFalse(api.get_top_flop_pareto_data('abc')['success'])
        self.assertFalse(api.get_top_flop_pareto_data(999999)['success'])

    def test_tier2_f06_03_top_flop_empty_period(self):
        pid = save_period_data({
            'period_label': 'Kosong', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, pd.DataFrame(columns=['no', 'plu', 'name', 'qty_sold', 'unit_price', 'sales_amount', 'qty_stock', 'pkm', 'pareto_class', 'cum_pct', 'rank_no']))
        res = JsApi().get_top_flop_pareto_data(pid, metric='sales')
        self.assertTrue(res['success'])
        self.assertEqual(res['total_count'], 0)
        self.assertEqual(res['items'], [])

    def test_tier2_f06_04_top_flop_tie_breaking(self):
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': 'T1', 'name': 'BETA', 'qty_sold': 10, 'unit_price': 10000, 'sales_amount': 100000},
            {'plu': 'T2', 'name': 'ALPHA', 'qty_sold': 20, 'unit_price': 5000, 'sales_amount': 100000},
        ]))
        res = JsApi().get_top_flop_pareto_data(pid, metric='sales')
        self.assertEqual(res['items'][0]['plu'], 'T2')

    def test_tier2_f06_05_pareto_js_contains_zero_colspan_13_references(self):
        pareto_js = read_text_utf8(os.path.join(JS_DIR, 'pareto.js'))
        self.assertNotIn('colspan="13"', pareto_js)
        self.assertNotIn("colspan='13'", pareto_js)

    # --- F7 Boundary Cases ---
    def test_tier2_f07_01_reupdating_same_plu_upserts_without_duplicate(self):
        api = JsApi()
        api.save_custom_categories([{'plu': '9001', 'name': 'TEST', 'category_code': 'SNACK', 'category_label': 'Snack'}])
        api.save_custom_categories([{'plu': '9001', 'name': 'TEST', 'category_code': 'MINUMAN', 'category_label': 'Minuman'}])
        rows = get_custom_product_categories()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['category_code'], 'MINUMAN')

    def test_tier2_f07_02_new_monthly_period_inherits_custom_category(self):
        JsApi().save_custom_categories([{'plu': '9001', 'name': 'BARANG UNIK', 'category_code': 'MINUMAN', 'category_label': 'Minuman Kemasan'}])
        pid = save_period_data({
            'period_label': 'September 2026', 'store_name': 'OMI',
            'period_start': '01-09-2026', 'period_end': '30-09-2026', 'year': 2026, 'month_no': 9,
        }, make_period_df([{'plu': '9001', 'name': 'BARANG UNIK', 'qty_sold': 10, 'unit_price': 5000, 'sales_amount': 50000}]))
        items = JsApi().get_period_data(pid)['items']
        self.assertEqual(items[0]['category_code'], 'MINUMAN')

    def test_tier2_f07_03_save_custom_categories_empty_and_non_list_inputs(self):
        api = JsApi()
        res_empty = api.save_custom_categories([])
        self.assertTrue(res_empty['success'])
        self.assertEqual(res_empty['saved_count'], 0)
        self.assertFalse(api.save_custom_categories(None)['success'])
        self.assertFalse(api.save_custom_categories({'plu': '1'})['success'])

    def test_tier2_f07_04_blank_plu_skipped_and_alias_normalized(self):
        api = JsApi()
        res = api.save_custom_categories([
            {'plu': '   ', 'name': 'BLANK', 'category_code': 'SNACK', 'category_label': 'Snack'},
            {'plu': '9002', 'name': 'ALIAS ITEM', 'category_code': 'BEVERAGES', 'category_label': 'Minuman Kemasan'},
        ])
        self.assertTrue(res['success'])
        rows = {r['plu']: r['category_code'] for r in get_custom_product_categories()}
        self.assertNotIn('', rows)
        self.assertEqual(rows.get('9002'), 'MINUMAN')

    def test_tier2_f07_05_padded_plu_still_updates_items_table(self):
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([{'plu': '9001', 'name': 'BARANG TEST', 'qty_sold': 10, 'unit_price': 5000, 'sales_amount': 50000}]))
        JsApi().save_custom_categories([{'plu': ' 9001 ', 'name': 'BARANG TEST', 'category_code': 'ROKOK', 'category_label': 'Rokok'}])
        items = JsApi().get_period_data(pid)['items']
        self.assertEqual(items[0]['category_code'], 'ROKOK')

    # --- F8 Boundary Cases ---
    def test_tier2_f08_01_search_trend_nonexistent_returns_empty(self):
        res = JsApi().search_trend_items(query='ZZZZ_NO_MATCH')
        self.assertTrue(res['success'])
        self.assertEqual(res['items'], [])

    def test_tier2_f08_02_get_item_trend_year_with_no_data_returns_12_zeros(self):
        res = JsApi().get_item_trend('13002', year=2099)
        self.assertTrue(res['success'])
        self.assertEqual(len(res['points']), 12)
        self.assertTrue(all(p['sales_amount'] == 0.0 for p in res['points']))

    def test_tier2_f08_03_get_item_trend_empty_or_none_safe(self):
        api = JsApi()
        for target in ('', None):
            res = api.get_item_trend(target, year=2026)
            self.assertIsInstance(res, dict)
            self.assertIn('success', res)

    def test_tier2_f08_04_search_trend_sql_wildcards_safe(self):
        api = JsApi()
        for q in ('100%', '_test', "';--"):
            res = api.search_trend_items(query=q)
            self.assertTrue(res['success'])

    def test_tier2_f08_05_trend_js_never_queries_pareto_metric_ids(self):
        trend_js = read_text_utf8(os.path.join(JS_DIR, 'trend.js'))
        self.assertIn('btn-trend-metric-sales', trend_js)
        self.assertIn('btn-trend-metric-qty', trend_js)
        self.assertNotIn("'btn-metric-sales'", trend_js)
        self.assertNotIn('"btn-metric-sales"', trend_js)
        self.assertNotIn("'btn-metric-qty'", trend_js)
        self.assertNotIn('"btn-metric-qty"', trend_js)

    # --- F9 Boundary Cases ---
    def test_tier2_f09_01_switch_pb_subtab_invalid_or_null_safe(self):
        res = run_node_vm("""
            switchPbSubTab('invalid_tab');
            switchPbSubTab(null);
            return true;
        """, mock_responses={
            'get_pb_data': {'success': True, 'items': [], 'metrics': {}},
            'get_ttn_stock_tracking': {'success': True, 'dates': [], 'items': [], 'kpi': {}},
        })
        self.assertTrue(res)

    def test_tier2_f09_02_switching_subtabs_does_not_leak_ttn_into_pb_table(self):
        res = run_node_vm("""
            switchNav('pb');
            await Promise.resolve();
            switchPbSubTab('ttn');
            await Promise.resolve();
            switchPbSubTab('indogrosir');
            await Promise.resolve();
            return {
              pbHtml: document.getElementById('pb-table-body').innerHTML,
              ttnHtml: document.getElementById('ttn-table-body').innerHTML,
            };
        """, mock_responses={
            'get_pb_data': {
                'success': True, 'metrics': {},
                'items': [{'plu': '1001', 'name': 'AQUA DC', 'retail_dept': 'Minuman', 'pareto_class': 'A', 'qty_stock': 0, 'pkm': 10, 'qty_sold': 50, 'unit_price': 3000, 'rekomendasi_order': 10, 'estimasi_biaya': 30000, 'status_sederhana': 'Habis'}],
            },
            'get_ttn_stock_tracking': {
                'success': True, 'dates': ['2026-10-15'], 'selected_date': '2026-10-15',
                'kpi': {'total_sku': 1, 'in_stock_sku': 0, 'oos_sku': 1, 'oos_rate_pct': 100.0},
                'items': [{'plu': '74001', 'name': 'TELUR TTN', 'pareto_class': 'A', 'qty_stock': 0, 'qty_sold': 10, 'sales_amount': 200000, 'is_oos': True}],
            },
        })
        self.assertIn('AQUA DC', res['pbHtml'])
        self.assertNotIn('TELUR TTN', res['pbHtml'])
        self.assertIn('TELUR TTN', res['ttnHtml'])
        self.assertNotIn('AQUA DC', res['ttnHtml'])

    def test_tier2_f09_03_ttn_js_has_zero_references_to_view_ttn(self):
        ttn_js = read_text_utf8(os.path.join(JS_DIR, 'ttn.js'))
        self.assertNotIn('view-ttn', ttn_js)

    def test_tier2_f09_04_pb_and_ttn_tables_wrapped_in_scrollable_table_container(self):
        _, parser = parse_index_html()
        for tbody_id in ('pb-table-body', 'ttn-table-body'):
            tbl = [t for t in parser.tables if t['tbody_id'] == tbody_id][0]
            self.assertTrue(tbl['has_table_container'], f'{tbody_id} must be inside .table-container')
        css_text = read_text_utf8(STYLE_CSS_PATH)
        self.assertIn('.table-container', css_text)
        self.assertIn('overflow-x: auto', css_text)

    def test_tier2_f09_05_empty_pb_and_ttn_tbody_colspans_match_headers(self):
        res = run_node_vm("""
            renderPbTable([]);
            cachedTtnData = null;
            renderTtnTable();
            return {
              pbHtml: document.getElementById('pb-table-body').innerHTML,
              ttnHtml: document.getElementById('ttn-table-body').innerHTML,
            };
        """)
        self.assertIn('colspan="9"', res['pbHtml'])
        self.assertIn('colspan="12"', res['ttnHtml'])

    # --- F10 Boundary Cases ---
    def test_tier2_f10_01_is_ycg_excluded_non_ycg_lookalikes_and_null_types(self):
        is_ycg = get_is_ycg_excluded_fn()
        self.assertFalse(is_ycg('10099', 'MYCGAWA'))
        self.assertFalse(is_ycg('10098', 'YC G COFFEE'))
        self.assertFalse(is_ycg(None, None))
        self.assertFalse(is_ycg(7400123, None))
        self.assertFalse(is_ycg('', ''))

    def test_tier2_f10_02_is_ycg_excluded_case_whitespace_and_punctuation_variants(self):
        is_ycg = get_is_ycg_excluded_fn()
        self.assertTrue(is_ycg('101', '  ycg  '))
        self.assertTrue(is_ycg('102', 'Kopi-Ycg/250ml'))
        self.assertTrue(is_ycg('103', 'TITAN YCG'))

    def test_tier2_f10_03_all_ycg_input_to_pb_returns_empty_safely(self):
        df = pd.DataFrame([
            {'plu': '19001', 'name': 'KOPI YCG', 'qty_sold': 50, 'unit_price': 5000, 'sales_amount': 250000, 'qty_stock': 0, 'pkm': 20, 'pareto_class': 'A'},
            {'plu': '19002', 'name': 'SEAL YCG', 'qty_sold': 30, 'unit_price': 2000, 'sales_amount': 60000, 'qty_stock': 0, 'pkm': 10, 'pareto_class': 'B'},
        ])
        pb_df, metrics = calculate_pb_recommendations(df)
        self.assertTrue(pb_df.empty)
        self.assertEqual(metrics.get('excluded_ycg_count'), 2)
        self.assertEqual(metrics['total_order_units'], 0)
        self.assertEqual(metrics['total_estimasi_budget'], 0.0)

    def test_tier2_f10_04_monthly_fallback_pb_excludes_ycg_while_period_keeps_it(self):
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '13002', 'name': 'AQUA 600ML', 'qty_sold': 100, 'unit_price': 3500, 'sales_amount': 350000, 'qty_stock': 0, 'pkm': 30},
            {'plu': '19001', 'name': 'KOPI YCG', 'qty_sold': 100, 'unit_price': 5000, 'sales_amount': 500000, 'qty_stock': 0, 'pkm': 30},
        ]))
        api = JsApi()
        self.assertEqual(len(api.get_period_data(pid)['items']), 2)
        pb_res = api.get_pb_data(period_id=pid, channel_tab='DC', use_session=False)
        self.assertEqual([x['plu'] for x in pb_res['items']], ['13002'])

    def test_tier2_f10_05_ttn_kpi_and_counts_consistent_when_ycg_row_in_db(self):
        save_ttn_stock_records_batch([
            {'report_date': '2026-10-15', 'plu': '7400001', 'name': 'TELUR TITAN', 'qty_stock': 10, 'qty_sold': 5, 'unit_price': 25000, 'sales_amount': 125000, 'pkm': 10, 'pareto_class': 'A', 'status': 'AVAILABLE'},
            {'report_date': '2026-10-15', 'plu': '7400002', 'name': 'ROTI TITAN', 'qty_stock': 0, 'qty_sold': 8, 'unit_price': 15000, 'sales_amount': 120000, 'pkm': 10, 'pareto_class': 'B', 'status': 'OOS'},
            {'report_date': '2026-10-15', 'plu': '7400999', 'name': 'TITAN YCG FREE', 'qty_stock': 0, 'qty_sold': 9, 'unit_price': 10000, 'sales_amount': 90000, 'pkm': 10, 'pareto_class': 'B', 'status': 'OOS'},
        ])
        kpi = get_ttn_stock_tracking_data('2026-10-15')['kpi']
        self.assertEqual(kpi['total_sku'], 2)
        self.assertEqual(kpi['in_stock_sku'] + kpi['oos_sku'], kpi['total_sku'])

    def test_tier2_f10_06_export_ttn_stock_excel_contains_zero_ycg_rows(self):
        save_ttn_stock_records_batch([
            {'report_date': '2026-10-15', 'plu': '7400001', 'name': 'TELUR TITAN', 'qty_stock': 10, 'qty_sold': 5, 'unit_price': 25000, 'sales_amount': 125000, 'pkm': 10, 'pareto_class': 'A', 'status': 'AVAILABLE'},
            {'report_date': '2026-10-15', 'plu': '7400999', 'name': 'TITAN YCG FREE', 'qty_stock': 0, 'qty_sold': 9, 'unit_price': 10000, 'sales_amount': 90000, 'pkm': 10, 'pareto_class': 'B', 'status': 'OOS'},
        ])
        out_xlsx = os.path.join(self.temp_dir, 'ttn_export.xlsx')
        res = JsApi().export_ttn_stock_excel(report_date='2026-10-15', save_path=out_xlsx)
        self.assertTrue(res['success'])
        wb = openpyxl.load_workbook(out_xlsx)
        try:
            ws = wb.active
            all_text = ' '.join(str(cell.value) for row in ws.iter_rows() for cell in row if cell.value is not None)
            self.assertNotIn('7400999', all_text)
            self.assertNotIn('TITAN YCG FREE', all_text)
        finally:
            wb.close()

    # --- F11 Boundary Cases ---
    def test_tier2_f11_01_explicit_positive_pkm_not_overwritten(self):
        save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([{'plu': '13002', 'name': 'AQUA 600ML', 'qty_sold': 500, 'unit_price': 3500, 'sales_amount': 1750000, 'pkm': 48.0}]))
        xlsx_path = os.path.join(self.temp_dir, 'explicit_pkm.xlsx')
        write_synthetic_excel(
            xlsx_path,
            [{'plu': '13002', 'name': 'AQUA 600ML', 'qty_sold': 10, 'unit_price': 3500, 'sales_amount': 35000, 'qty_stock': 2, 'pkm': 25}],
            banner_rows=['LAPORAN POSISI PERSEDIAAN'],
        )
        res = JsApi(window=make_mock_window([xlsx_path])).upload_pb_session_dialog()
        self.assertEqual(float(get_pb_session_items(res['session_id']).iloc[0]['pkm']), 25.0)

    def test_tier2_f11_02_name_based_fallback_enriches_pkm_when_plu_differs(self):
        save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([{'plu': '13002', 'name': 'AQUA AIR MINERAL 600ML', 'qty_sold': 500, 'unit_price': 3500, 'sales_amount': 1750000, 'pkm': 48.0}]))
        xlsx_path = os.path.join(self.temp_dir, 'name_fallback.xlsx')
        write_synthetic_excel(
            xlsx_path,
            [{'plu': 'ALT-999', 'name': '  aqua air mineral 600ml ', 'qty_sold': 0, 'unit_price': 0, 'sales_amount': 0, 'qty_stock': 2, 'pkm': 0}],
            banner_rows=['LAPORAN POSISI PERSEDIAAN'],
        )
        res = JsApi(window=make_mock_window([xlsx_path])).upload_pb_session_dialog()
        self.assertEqual(float(get_pb_session_items(res['session_id']).iloc[0]['pkm']), 48.0)

    def test_tier2_f11_03_unknown_sku_keeps_pkm_zero_safely(self):
        xlsx_path = os.path.join(self.temp_dir, 'unknown_sku.xlsx')
        write_synthetic_excel(
            xlsx_path,
            [{'plu': '99999', 'name': 'BARANG BARU', 'qty_sold': 5, 'unit_price': 1000, 'sales_amount': 5000, 'qty_stock': 1, 'pkm': 0}],
            banner_rows=['LAPORAN POSISI PERSEDIAAN'],
        )
        res = JsApi(window=make_mock_window([xlsx_path])).upload_pb_session_dialog()
        self.assertTrue(res['success'])
        self.assertEqual(float(get_pb_session_items(res['session_id']).iloc[0]['pkm']), 0.0)

    def test_tier2_f11_04_empty_db_pb_and_ttn_upload_succeed_with_pkm_zero(self):
        pb_xlsx = os.path.join(self.temp_dir, 'pb_empty_db.xlsx')
        ttn_xlsx = os.path.join(self.temp_dir, 'ttn_empty_db.xlsx')
        write_synthetic_excel(
            pb_xlsx,
            [{'plu': '1001', 'name': 'AQUA', 'qty_sold': 0, 'unit_price': 0, 'sales_amount': 0, 'qty_stock': 2}],
            banner_rows=['LAPORAN POSISI PERSEDIAAN'],
        )
        write_synthetic_excel(
            ttn_xlsx,
            [{'plu': '7400001', 'name': 'TELUR', 'qty_sold': 0, 'unit_price': 0, 'sales_amount': 0, 'qty_stock': 0}],
            banner_rows=['LAPORAN POSISI PERSEDIAAN', 'Periode s/d : 15-10-2026'],
        )
        api = JsApi(window=make_mock_window([pb_xlsx]))
        self.assertTrue(api.upload_pb_session_dialog()['success'])
        self.assertTrue(api.import_daily_pareto_dialog(file_path=ttn_xlsx)['success'])

    def test_tier2_f11_05_null_pkm_in_monthly_db_yields_float_zero_in_lookup(self):
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([{'plu': '13002', 'name': 'AQUA', 'qty_sold': 10, 'unit_price': 3000, 'sales_amount': 30000, 'pkm': 0.0}]))
        conn = get_connection()
        try:
            conn.execute('UPDATE items SET pkm = NULL WHERE period_id = ?', (pid,))
            conn.commit()
        finally:
            conn.close()
        plu_map, _ = get_latest_items_lookup()
        self.assertEqual(plu_map['13002']['pkm'], 0.0)
        self.assertIsInstance(plu_map['13002']['pkm'], float)

    # --- F12 Boundary Cases ---
    def test_tier2_f12_01_status_sederhana_fallback_when_pkm_is_zero(self):
        df = pd.DataFrame([
            {'plu': '1001', 'name': 'DEFICIT NO PKM', 'qty_sold': 100, 'unit_price': 3000, 'sales_amount': 300000, 'qty_stock': -2, 'pkm': 0, 'pareto_class': 'A'},
            {'plu': '1002', 'name': 'KRITIS NO PKM', 'qty_sold': 180, 'unit_price': 3000, 'sales_amount': 540000, 'qty_stock': 3, 'pkm': 0, 'pareto_class': 'A'},
            {'plu': '1003', 'name': 'AMAN NO PKM', 'qty_sold': 60, 'unit_price': 3000, 'sales_amount': 180000, 'qty_stock': 15, 'pkm': 0, 'pareto_class': 'C'},
            {'plu': '1004', 'name': 'OVERLOAD NO PKM', 'qty_sold': 2, 'unit_price': 3000, 'sales_amount': 6000, 'qty_stock': 80, 'pkm': 0, 'pareto_class': 'C'},
        ])
        pb_main, _ = calculate_pb_recommendations(df, threshold=20.0, channel_tab='DC')
        pb_over, _ = calculate_pb_recommendations(df, stock_filter='OVERLOAD', channel_tab='DC')
        s_map = dict(zip(pb_main['plu'], pb_main['status_sederhana']))
        s_map.update(dict(zip(pb_over['plu'], pb_over['status_sederhana'])))
        self.assertEqual(s_map.get('1001'), 'Habis')
        self.assertEqual(s_map.get('1002'), 'Menipis')
        self.assertEqual(s_map.get('1003'), 'Aman')
        self.assertEqual(s_map.get('1004'), 'Berlebih')

    def test_tier2_f12_02_status_sederhana_exact_1_5x_pkm_boundary(self):
        df = pd.DataFrame([
            {'plu': '1001', 'name': 'EXACT 1.5X', 'qty_sold': 90, 'unit_price': 3000, 'sales_amount': 270000, 'qty_stock': 30, 'pkm': 20, 'pareto_class': 'A'},
            {'plu': '1002', 'name': 'OVER 1.5X', 'qty_sold': 2, 'unit_price': 3000, 'sales_amount': 6000, 'qty_stock': 31, 'pkm': 20, 'pareto_class': 'C'},
        ])
        pb_main, _ = calculate_pb_recommendations(df, threshold=35.0, channel_tab='DC')
        pb_over, _ = calculate_pb_recommendations(df, stock_filter='OVERLOAD', channel_tab='DC')
        self.assertEqual(dict(zip(pb_main['plu'], pb_main['status_sederhana'])).get('1001'), 'Aman')
        self.assertEqual(dict(zip(pb_over['plu'], pb_over['status_sederhana'])).get('1002'), 'Berlebih')

    def test_tier2_f12_03_export_pb_excel_order_overrides_clamps_negative_and_invalid(self):
        df = make_period_df([
            {'plu': '1001', 'name': 'AQUA', 'qty_sold': 100, 'unit_price': 3000, 'sales_amount': 300000, 'qty_stock': 0, 'pkm': 40, 'pareto_class': 'A'},
            {'plu': '1002', 'name': 'INDOMIE', 'qty_sold': 80, 'unit_price': 2500, 'sales_amount': 200000, 'qty_stock': 0, 'pkm': 30, 'pareto_class': 'A'},
            {'plu': '1003', 'name': 'TEH BOTOL', 'qty_sold': 60, 'unit_price': 4000, 'sales_amount': 240000, 'qty_stock': 0, 'pkm': 20, 'pareto_class': 'B'},
        ])
        save_pb_session({'session_label': 'PB', 'source_filename': 'pb.xlsx', 'store_name': 'OMI', 'session_date': '15-10-2026'}, df)
        out_xlsx = os.path.join(self.temp_dir, 'pb_clamp.xlsx')
        res = JsApi(window=make_mock_window(out_xlsx)).export_pb_excel(
            channel_tab='DC',
            use_session=True,
            order_overrides={'1001': -5, '1002': 0, '1003': 'abc', '9999': 10},
        )
        self.assertTrue(res['success'])
        wb = openpyxl.load_workbook(out_xlsx)
        try:
            ws = wb.active
            rows_by_plu = {
                str(ws.cell(row=r, column=2).value): (ws.cell(row=r, column=17).value, ws.cell(row=r, column=18).value)
                for r in range(8, ws.max_row + 1)
                if ws.cell(row=r, column=2).value
            }
            self.assertEqual(rows_by_plu['1001'], (0, 0.0))
            self.assertEqual(rows_by_plu['1002'], (0, 0.0))
            self.assertGreaterEqual(int(rows_by_plu['1003'][0]), 0)
        finally:
            wb.close()

    def test_tier2_f12_04_export_pb_excel_none_or_empty_overrides_matches_baseline(self):
        df = make_period_df([
            {'plu': '1001', 'name': 'AQUA', 'qty_sold': 100, 'unit_price': 3000, 'sales_amount': 300000, 'qty_stock': 0, 'pkm': 40, 'pareto_class': 'A'},
        ])
        save_pb_session({'session_label': 'PB', 'source_filename': 'pb.xlsx', 'store_name': 'OMI', 'session_date': '15-10-2026'}, df)
        out_none = os.path.join(self.temp_dir, 'pb_none.xlsx')
        out_empty = os.path.join(self.temp_dir, 'pb_empty.xlsx')
        JsApi(window=make_mock_window(out_none)).export_pb_excel(channel_tab='DC', use_session=True, order_overrides=None)
        JsApi(window=make_mock_window(out_empty)).export_pb_excel(channel_tab='DC', use_session=True, order_overrides={})
        wb1, wb2 = openpyxl.load_workbook(out_none), openpyxl.load_workbook(out_empty)
        try:
            self.assertEqual(wb1.active.cell(row=8, column=17).value, wb2.active.cell(row=8, column=17).value)
        finally:
            wb1.close()
            wb2.close()

    def test_tier2_f12_05_frontend_order_override_clamps_negative_and_nan(self):
        mock_pb = {
            'success': True, 'metrics': {},
            'items': [{'plu': '1001', 'name': 'BERAS', 'retail_dept': 'Sembako', 'pareto_class': 'A', 'qty_stock': 0, 'pkm': 10, 'qty_sold': 50, 'unit_price': 10000, 'rekomendasi_order': 5, 'estimasi_biaya': 50000, 'status_sederhana': 'Habis'}],
        }
        res = run_node_vm("""
            switchNav('pb');
            await Promise.resolve();
            const inp = document.querySelector('#pb-table-body input');
            for (const bad of ['-3', 'abc', '']) {
              inp.value = bad;
              if (inp.attributes.onchange) await eval(inp.attributes.onchange.replace(/this/g, 'inp'));
              else if (inp.attributes.oninput) await eval(inp.attributes.oninput.replace(/this/g, 'inp'));
            }
            return {
              overrideVal: pbOrderOverrides['1001'],
              footerBudget: document.getElementById('pb-footer-budget').textContent,
            };
        """, mock_responses={'get_pb_data': mock_pb})
        self.assertEqual(res['overrideVal'], 0)
        self.assertNotIn('NaN', res['footerBudget'])
        self.assertNotIn('-', res['footerBudget'])

    def test_tier2_f12_06_dead_stock_zero_sold_excluded_when_sales_session_active(self):
        df = pd.DataFrame([
            {'plu': '1001', 'name': 'ACTIVE SKU', 'qty_sold': 50, 'unit_price': 3000, 'sales_amount': 150000, 'qty_stock': 0, 'pkm': 10, 'pareto_class': 'A'},
            {'plu': '1002', 'name': 'DEAD SKU', 'qty_sold': 0, 'unit_price': 3000, 'sales_amount': 0, 'qty_stock': 0, 'pkm': 10, 'pareto_class': 'C'},
        ])
        pb_df, _ = calculate_pb_recommendations(df, channel_tab='DC')
        self.assertEqual(list(pb_df['plu']), ['1001'])

    # --- F13 Boundary Cases ---
    def test_tier2_f13_01_ttn_negative_fractional_stock_sorts_in_oos_bucket(self):
        save_ttn_stock_records_batch([
            {'report_date': '2026-10-15', 'plu': '7400001', 'name': 'AVAIL', 'qty_stock': 1.0, 'qty_sold': 10, 'unit_price': 50000, 'sales_amount': 500000, 'pkm': 10, 'pareto_class': 'A', 'status': 'AVAILABLE'},
            {'report_date': '2026-10-15', 'plu': '7400002', 'name': 'DEFICIT FRAC', 'qty_stock': -0.5, 'qty_sold': 2, 'unit_price': 10000, 'sales_amount': 20000, 'pkm': 10, 'pareto_class': 'C', 'status': 'OOS'},
        ])
        ttn = get_ttn_stock_tracking_data('2026-10-15')
        self.assertEqual([x['plu'] for x in ttn['items']], ['7400002', '7400001'])
        self.assertTrue(ttn['items'][0]['is_oos'])
        self.assertTrue(ttn['items'][0]['is_deficit'])

    def test_tier2_f13_02_ttn_empty_history_returns_zeroed_kpi(self):
        ttn = get_ttn_stock_tracking_data()
        self.assertTrue(ttn['success'])
        self.assertEqual(ttn['dates'], [])
        self.assertIsNone(ttn['selected_date'])
        self.assertEqual(ttn['items'], [])
        self.assertEqual(ttn['kpi']['total_sku'], 0)

    def test_tier2_f13_03_ttn_mixed_ycg_kpi_accuracy(self):
        save_ttn_stock_records_batch([
            {'report_date': '2026-10-15', 'plu': '7400001', 'name': 'AVAIL', 'qty_stock': 5, 'qty_sold': 10, 'unit_price': 10000, 'sales_amount': 100000, 'pkm': 10, 'pareto_class': 'A', 'status': 'AVAILABLE'},
            {'report_date': '2026-10-15', 'plu': '7400002', 'name': 'OOS', 'qty_stock': 0, 'qty_sold': 10, 'unit_price': 10000, 'sales_amount': 100000, 'pkm': 10, 'pareto_class': 'A', 'status': 'OOS'},
            {'report_date': '2026-10-15', 'plu': '7400999', 'name': 'TITAN YCG', 'qty_stock': 0, 'qty_sold': 10, 'unit_price': 10000, 'sales_amount': 100000, 'pkm': 10, 'pareto_class': 'A', 'status': 'OOS'},
        ])
        kpi = get_ttn_stock_tracking_data('2026-10-15')['kpi']
        self.assertEqual(kpi['total_sku'], 2)
        self.assertEqual(kpi['oos_sku'], 1)
        self.assertEqual(kpi['in_stock_sku'], 1)
        self.assertEqual(kpi['oos_rate_pct'], 50.0)

    def test_tier2_f13_04_ttn_search_with_sql_wildcards_safe(self):
        save_ttn_stock_records_batch([
            {'report_date': '2026-10-15', 'plu': '7400001', 'name': 'TELUR AYAM', 'qty_stock': 5, 'qty_sold': 10, 'unit_price': 10000, 'sales_amount': 100000, 'pkm': 10, 'pareto_class': 'A', 'status': 'AVAILABLE'},
        ])
        res = get_ttn_stock_tracking_data('2026-10-15', search_query='NO_MATCH_%_')
        self.assertTrue(res['success'])
        self.assertEqual(res['items'], [])

    def test_tier2_f13_05_ttn_tiny_positive_stock_classified_available(self):
        save_ttn_stock_records_batch([
            {'report_date': '2026-10-15', 'plu': '7400001', 'name': 'TINY STOCK', 'qty_stock': 0.001, 'qty_sold': 1, 'unit_price': 10000, 'sales_amount': 10000, 'pkm': 5, 'pareto_class': 'C', 'status': 'AVAILABLE'},
        ])
        ttn = get_ttn_stock_tracking_data('2026-10-15')
        self.assertEqual(ttn['kpi']['in_stock_sku'], 1)
        self.assertEqual(ttn['kpi']['oos_sku'], 0)

    # --- F14 Boundary Cases ---
    def test_tier2_f14_01_fault_injection_guarantees_conn_close_called(self):
        mock_conn = MagicMock()
        with patch.object(db_module, 'init_db', return_value=None), \
             patch.object(db_module, 'get_connection', return_value=mock_conn), \
             patch('src.database.pd.read_sql_query', side_effect=RuntimeError('injected DB read fault')):
            with self.assertRaises(RuntimeError):
                db_module.get_period_items(1)
        mock_conn.close.assert_called_once()

    def test_tier2_f14_02_get_period_data_invalid_period_ids_return_error_cleanly(self):
        api = JsApi()
        self.assertFalse(api.get_period_data(999999)['success'])
        self.assertFalse(api.get_period_data('bad_id')['success'])

    def test_tier2_f14_03_get_period_data_1200_items_fast_smoke_guard(self):
        items = [
            {'plu': f'{50000 + i}', 'name': f'PRODUK {i:04d}', 'qty_sold': 10 + (i % 50), 'unit_price': 5000, 'sales_amount': (10 + (i % 50)) * 5000.0}
            for i in range(1200)
        ]
        pid = save_period_data({
            'period_label': 'Besar 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df(items))
        api = JsApi()
        t0 = time.perf_counter()
        res = api.get_period_data(pid)
        elapsed = time.perf_counter() - t0
        self.assertTrue(res['success'])
        self.assertEqual(len(res['items']), 1200)
        self.assertLess(elapsed, 15.0)

    def test_tier2_f14_04_period_change_on_dashboard_defers_pareto_until_opened(self):
        res = run_node_vm("""
            allPeriods = [
              { id: 1, period_label: 'Juli 2026', store_name: 'OMI', year: 2026, total_items: 1, total_sales: 100000 },
              { id: 2, period_label: 'Agustus 2026', store_name: 'OMI', year: 2026, total_items: 1, total_sales: 200000 }
            ];
            currentPeriodId = 1;
            const gSel = document.getElementById('global-period-select');
            gSel.appendChild(new Option('Juli', 1));
            gSel.appendChild(new Option('Agustus', 2));
            gSel.value = '2';
            await onPeriodChange();
            const rowsBeforeNav = document.getElementById('pareto-table-body').children.length;
            switchNav('pareto');
            await Promise.resolve();
            const paretoHtmlAfterNav = document.getElementById('pareto-table-body').innerHTML;
            return { rowsBeforeNav, paretoHtmlAfterNav, calledMethods: __apiCalls.map(c => c.method) };
        """, mock_responses={
            'get_period_data': {
                'success': True, 'period': {'id': 2, 'period_label': 'Agustus 2026'},
                'kpi': {'total_sales': 200000, 'total_qty': 20, 'total_sku': 1, 'class_a_sales': 200000, 'class_a_pct': 100, 'class_a_sku': 1, 'class_a_sku_pct': 100, 'class_b_sales': 0, 'class_b_pct': 0, 'class_b_sku': 0, 'class_b_sku_pct': 0, 'class_c_sales': 0, 'class_c_pct': 0, 'class_c_sku': 0, 'class_c_sku_pct': 0},
                'items': [{'plu': '2222', 'name': 'PERIODE AGUSTUS SKU', 'pareto_class': 'A', 'qty_sold': 20, 'unit_price': 10000, 'sales_amount': 200000, 'cum_pct': 100, 'category_code': 'SEMBAKO', 'category_label': 'Sembako', 'category_icon': '🍚'}],
            }
        })
        self.assertEqual(res['rowsBeforeNav'], 1)
        self.assertIn('PERIODE AGUSTUS SKU', res['paretoHtmlAfterNav'])
        self.assertNotIn('get_pb_data', res['calledMethods'])

    def test_tier2_f14_05_prod_db_hash_strictly_invariant(self):
        self.assertEqual(sha256_file(PROD_DB_PATH), self.prod_db_hash_before)


# ==============================================================================
# TIER 3: PAIRWISE CROSS-FEATURE COMBINATION TESTS (16 Tests >= 14)
# ==============================================================================
class TestTier3PairwiseCombinations(IsolatedDbTestCase):
    """Tier 3: 16 pairwise cross-feature combinations across DB, API, Excel, and UI."""

    def test_tier3_01_f10_x_f14_monthly_keeps_ycg_while_pb_excludes_ycg(self):
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '1001', 'name': 'AQUA', 'qty_sold': 100, 'unit_price': 3000, 'sales_amount': 300000, 'qty_stock': 0, 'pkm': 30},
            {'plu': '1002', 'name': 'INDOMIE', 'qty_sold': 100, 'unit_price': 3000, 'sales_amount': 300000, 'qty_stock': 0, 'pkm': 30},
            {'plu': '19001', 'name': 'KOPI YCG', 'qty_sold': 100, 'unit_price': 5000, 'sales_amount': 500000, 'qty_stock': 0, 'pkm': 20},
        ]))
        api = JsApi()
        period_res = api.get_period_data(pid)
        pb_res = api.get_pb_data(period_id=pid, channel_tab='DC', use_session=False)
        self.assertEqual(period_res['kpi']['total_sales'], 1100000.0)
        self.assertEqual(len(period_res['items']), 3)
        self.assertEqual({x['plu'] for x in pb_res['items']}, {'1001', '1002'})
        self.assertEqual(pb_res['metrics']['excluded_ycg_count'], 1)

    def test_tier3_02_f11_x_f12_lpp_enriched_pkm_drives_pb_status_and_order(self):
        save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '1001', 'name': 'AQUA 600ML', 'qty_sold': 300, 'unit_price': 3500, 'sales_amount': 1050000, 'pkm': 60.0, 'pareto_class': 'A'}
        ]))
        lpp_xlsx = os.path.join(self.temp_dir, 'lpp_pkm_pb.xlsx')
        write_synthetic_excel(
            lpp_xlsx,
            [{'plu': '1001', 'name': 'AQUA 600ML', 'qty_sold': 0, 'unit_price': 0, 'sales_amount': 0, 'qty_stock': 10}],
            headers=['No', 'PLU', 'Nama Barang', 'Qty', 'Harga', 'Penjualan', 'Stok'],
            banner_rows=['LAPORAN POSISI PERSEDIAAN'],
        )
        api = JsApi(window=make_mock_window([lpp_xlsx]))
        self.assertTrue(api.upload_pb_session_dialog()['success'])
        pb_res = api.get_pb_data(channel_tab='DC', use_session=True)
        item = pb_res['items'][0]
        self.assertEqual(item['pkm'], 60.0)
        self.assertEqual(item['status_sederhana'], 'Menipis')
        self.assertGreaterEqual(item['rekomendasi_order'], 50)

    def test_tier3_03_f10_x_f11_pb_upload_enriches_regular_and_excludes_ycg(self):
        save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '1001', 'name': 'AQUA 600ML', 'qty_sold': 200, 'unit_price': 3500, 'sales_amount': 700000, 'pkm': 40.0, 'pareto_class': 'A'},
            {'plu': '1002', 'name': 'KOPI YCG', 'qty_sold': 100, 'unit_price': 5000, 'sales_amount': 500000, 'pkm': 50.0, 'pareto_class': 'A'},
        ]))
        xlsx_path = os.path.join(self.temp_dir, 'mixed_enrich.xlsx')
        write_synthetic_excel(
            xlsx_path,
            [
                {'plu': '1001', 'name': 'AQUA 600ML', 'qty_sold': 0, 'unit_price': 0, 'sales_amount': 0, 'qty_stock': 2},
                {'plu': '1002', 'name': 'KOPI YCG', 'qty_sold': 0, 'unit_price': 0, 'sales_amount': 0, 'qty_stock': 0},
            ],
            headers=['No', 'PLU', 'Nama Barang', 'Qty', 'Harga', 'Penjualan', 'Stok'],
            banner_rows=['LAPORAN POSISI PERSEDIAAN'],
        )
        res = JsApi(window=make_mock_window([xlsx_path])).upload_pb_session_dialog()
        self.assertTrue(res['success'])
        self.assertEqual(res['excluded_ycg_count'], 1)
        sess_df = get_pb_session_items(res['session_id'])
        self.assertEqual(list(sess_df['plu']), ['1001'])
        self.assertEqual(float(sess_df.iloc[0]['pkm']), 40.0)

    def test_tier3_04_f11_x_f13_ttn_import_enriches_pkm_and_sorts_oos_first(self):
        save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '7400001', 'name': 'TELUR AYAM', 'qty_sold': 80, 'unit_price': 28000, 'sales_amount': 2240000, 'pkm': 24.0, 'pareto_class': 'A'}
        ]))
        xlsx_path = os.path.join(self.temp_dir, 'ttn_enrich_sort.xlsx')
        write_synthetic_excel(
            xlsx_path,
            [
                {'plu': '7400002', 'name': 'ROTI TITAN', 'qty_sold': 30, 'unit_price': 15000, 'sales_amount': 450000, 'qty_stock': 10, 'pkm': 10},
                {'plu': '7400001', 'name': 'TELUR AYAM', 'qty_sold': 20, 'unit_price': 28000, 'sales_amount': 560000, 'qty_stock': 0, 'pkm': 0},
            ],
            banner_rows=['LAPORAN POSISI PERSEDIAAN', 'Periode s/d : 15-10-2026'],
        )
        res = JsApi().import_daily_pareto_dialog(file_path=xlsx_path)
        self.assertTrue(res['success'])
        ttn = get_ttn_stock_tracking_data('2026-10-15')
        self.assertEqual(ttn['items'][0]['plu'], '7400001')
        self.assertEqual(ttn['items'][0]['pkm'], 24.0)

    def test_tier3_05_f10_x_f13_ttn_import_excludes_ttn_and_regular_ycg_accurate_kpi(self):
        xlsx_path = os.path.join(self.temp_dir, 'ttn_lpp_ycg.xlsx')
        write_synthetic_excel(
            xlsx_path,
            [
                {'plu': '7400001', 'name': 'TELUR TITAN', 'qty_sold': 10, 'unit_price': 25000, 'sales_amount': 250000, 'qty_stock': 5, 'pkm': 10},
                {'plu': '7400002', 'name': 'SUSU TITAN', 'qty_sold': 15, 'unit_price': 12000, 'sales_amount': 180000, 'qty_stock': 0, 'pkm': 10},
                {'plu': '7400003', 'name': 'TITAN YCG', 'qty_sold': 10, 'unit_price': 10000, 'sales_amount': 100000, 'qty_stock': 0, 'pkm': 10},
                {'plu': '10001', 'name': 'YCG REGULER', 'qty_sold': 10, 'unit_price': 10000, 'sales_amount': 100000, 'qty_stock': 0, 'pkm': 10},
            ],
            banner_rows=['LAPORAN POSISI PERSEDIAAN', 'Periode s/d : 15-10-2026'],
        )
        res = JsApi().import_daily_pareto_dialog(file_path=xlsx_path)
        self.assertTrue(res['success'])
        ttn = get_ttn_stock_tracking_data('2026-10-15')
        self.assertEqual(ttn['kpi']['total_sku'], 2)
        self.assertEqual(ttn['kpi']['oos_sku'], 1)
        self.assertEqual(ttn['kpi']['oos_rate_pct'], 50.0)

    def test_tier3_06_f07_x_f14_custom_category_persists_in_trimmed_get_period_data(self):
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([{'plu': '88001', 'name': 'ITEM MISTERI', 'qty_sold': 10, 'unit_price': 5000, 'sales_amount': 50000}]))
        api = JsApi()
        api.save_custom_categories([{'plu': '88001', 'name': 'ITEM MISTERI', 'category_code': 'MINUMAN', 'category_label': 'Minuman Kemasan'}])
        self.assertFalse(hasattr(db_module, 'get_latest_weekly_stock_snapshot'))
        with patch('src.database.get_latest_lpp_snapshot', side_effect=AssertionError('Must not be called')):
            pdata = api.get_period_data(pid)
        self.assertEqual(pdata['items'][0]['category_code'], 'MINUMAN')

    def test_tier3_07_f07_x_f12_custom_category_updates_pb_session_and_filter(self):
        df = make_period_df([{'plu': '88001', 'name': 'ITEM MISTERI', 'qty_sold': 50, 'unit_price': 5000, 'sales_amount': 250000, 'qty_stock': 0, 'pkm': 20}])
        save_pb_session({'session_label': 'PB', 'source_filename': 'p.xlsx', 'store_name': 'OMI', 'session_date': '15-10-2026'}, df)
        api = JsApi()
        api.save_custom_categories([{'plu': '88001', 'name': 'ITEM MISTERI', 'category_code': 'SNACK', 'category_label': 'Makanan Ringan & Biskuit'}])
        pb_res = api.get_pb_data(category_tab='SNACK', channel_tab='DC', use_session=True)
        self.assertEqual([x['plu'] for x in pb_res['items']], ['88001'])

    def test_tier3_08_f05_x_f07_quick_edit_then_dropdown_and_debounced_search(self):
        res = run_node_vm("""
            currentPeriodId = 1;
            currentPeriodData = {
              items: [{
                plu: '88001', name: 'ITEM MISTERI', pareto_class: 'B',
                qty_sold: 20, unit_price: 5000, sales_amount: 100000, cum_pct: 100,
                category_code: 'GENERAL', category_label: 'Lainnya', category_icon: '📦'
              }]
            };
            await applyParetoFilters();
            const badge = document.querySelector('#pareto-table-body .badge-category');
            eval(badge.getAttribute('onclick'));
            const modal = document.getElementById('quick-edit-category-modal');
            modal.querySelector('select').value = 'MINUMAN';
            const saveBtn = modal.querySelectorAll('button').find(b => (b.getAttribute('onclick') || '').toLowerCase().includes('save'));
            await eval(saveBtn.getAttribute('onclick'));
            document.getElementById('pareto-category-select').value = 'MINUMAN';
            paretoCategoryFilter = 'MINUMAN';
            document.getElementById('pareto-search').value = 'MISTERI';
            onParetoFilterChange();
            __flushTimers(180);
            await Promise.resolve();
            return currentFilteredItems.map(i => ({ plu: i.plu, cat: i.category_code }));
        """, mock_responses={'save_custom_categories': {'success': True, 'saved_count': 1}})
        self.assertEqual(res, [{'plu': '88001', 'cat': 'MINUMAN'}])

    def test_tier3_09_f06_x_f07_custom_category_reflected_in_top_flop_data(self):
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([{'plu': '88001', 'name': 'ITEM MISTERI', 'qty_sold': 50, 'unit_price': 5000, 'sales_amount': 250000}]))
        api = JsApi()
        api.save_custom_categories([{'plu': '88001', 'name': 'ITEM MISTERI', 'category_code': 'SNACK', 'category_label': 'Makanan Ringan & Biskuit'}])
        tf = api.get_top_flop_pareto_data(pid, metric='qty')
        self.assertEqual(tf['items'][0]['category_code'], 'SNACK')

    def test_tier3_10_f12_x_f11_daily_sales_pkm_enrichment_then_excel_override_export(self):
        save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '1001', 'name': 'AQUA 600ML', 'qty_sold': 300, 'unit_price': 3500, 'sales_amount': 1050000, 'pkm': 50.0, 'pareto_class': 'A'}
        ]))
        daily_xlsx = os.path.join(self.temp_dir, 'daily_sales.xlsx')
        write_synthetic_excel(
            daily_xlsx,
            [{'plu': '1001', 'name': 'AQUA 600ML', 'qty_sold': 20, 'unit_price': 3500, 'sales_amount': 70000, 'qty_stock': 5, 'pkm': 0}],
            banner_rows=['LAPORAN POSISI PERSEDIAAN'],
        )
        out_xlsx = os.path.join(self.temp_dir, 'exported_pb.xlsx')
        api = JsApi(window=make_mock_window([daily_xlsx]))
        self.assertTrue(api.upload_pb_session_dialog()['success'])
        api.set_window(make_mock_window(out_xlsx))
        self.assertTrue(api.export_pb_excel(channel_tab='DC', use_session=True, order_overrides={'1001': 25})['success'])
        wb = openpyxl.load_workbook(out_xlsx)
        try:
            ws = wb.active
            self.assertEqual(ws.cell(row=8, column=8).value, 50.0)
            self.assertEqual(ws.cell(row=8, column=17).value, 25)
            self.assertEqual(ws.cell(row=8, column=18).value, 87500.0)
        finally:
            wb.close()

    def test_tier3_11_f01_x_f09_switchnav_pb_and_subtab_ttn_keep_nav_active(self):
        res = run_node_vm("""
            switchNav('pb');
            await Promise.resolve();
            switchPbSubTab('ttn');
            await Promise.resolve();
            return {
              pbNavActive: document.querySelector('[data-nav="pb"]').classList.contains('active'),
              pbViewActive: document.getElementById('view-pb').classList.contains('active'),
              ttnDisplay: document.getElementById('pb-panel-ttn').style.display,
            };
        """, mock_responses={
            'get_pb_data': {'success': True, 'items': [], 'metrics': {}},
            'get_ttn_stock_tracking': {'success': True, 'dates': [], 'items': [], 'kpi': {}},
        })
        self.assertTrue(res['pbNavActive'])
        self.assertTrue(res['pbViewActive'])
        self.assertNotEqual(res['ttnDisplay'], 'none')

    def test_tier3_12_f02_x_f14_upload_excel_from_modal_reloads_and_clears_cache(self):
        res = run_node_vm("""
            topFlopDataCache['1_sales'] = [{ plu: 'OLD' }];
            openPeriodsModal();
            await triggerUploadExcel();
            return {
              cacheKeys: Object.keys(topFlopDataCache).length,
              methods: __apiCalls.map(c => c.method),
            };
        """, mock_responses={
            'upload_excel_dialog': {'success': True, 'period_id': 2, 'period_label': 'September 2026', 'has_unclassified': False},
            'get_periods': {'success': True, 'periods': [{'id': 2, 'period_label': 'September 2026', 'store_name': 'OMI', 'year': 2026, 'total_items': 1, 'total_sales': 50000}]},
            'get_period_data': {'success': True, 'period': {'id': 2}, 'kpi': {'total_sales': 50000, 'total_qty': 10, 'total_sku': 1, 'class_a_sales': 50000, 'class_a_pct': 100, 'class_a_sku': 1, 'class_a_sku_pct': 100, 'class_b_sales': 0, 'class_b_pct': 0, 'class_b_sku': 0, 'class_b_sku_pct': 0, 'class_c_sales': 0, 'class_c_pct': 0, 'class_c_sku': 0, 'class_c_sku_pct': 0}, 'items': []},
            'get_available_years': {'success': True, 'years': [2026]},
        })
        self.assertIn('upload_excel_dialog', res['methods'])
        self.assertIn('get_period_data', res['methods'])
        self.assertNotIn('get_pb_data', res['methods'])

    def test_tier3_13_f04_x_f06_dashboard_top10_aligns_with_sales_top_flop_and_qty_reorders(self):
        items = [{'plu': f'S{i:03d}', 'name': f'ITEM {i:03d}', 'qty_sold': 200 - i, 'unit_price': 1000 + i * 100, 'sales_amount': (200 - i) * (1000 + i * 100)} for i in range(1, 121)]
        items.append({'plu': 'QTYMAX', 'name': 'PERMEN GROSIR', 'qty_sold': 5000, 'unit_price': 100, 'sales_amount': 500000})
        pid = save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df(items))
        api = JsApi()
        pdata = api.get_period_data(pid)
        tf_sales = api.get_top_flop_pareto_data(pid, metric='sales')
        tf_qty = api.get_top_flop_pareto_data(pid, metric='qty')
        self.assertEqual([x['plu'] for x in pdata['items'][:10]], [x['plu'] for x in tf_sales['items'][:10]])
        self.assertEqual(tf_qty['items'][0]['plu'], 'QTYMAX')

    def test_tier3_14_f08_x_f03_trend_works_without_13_pills_or_pareto_id_collision(self):
        _, parser = parse_index_html()
        self.assertNotIn('trend-class-pills', parser.elements_by_id)
        self.assertNotIn('trend-cat-pills', parser.elements_by_id)
        self.assertEqual(parser.id_counts.get('btn-metric-qty', 0), 1)
        self.assertEqual(parser.id_counts.get('btn-trend-metric-qty', 0), 1)

    def test_tier3_15_f12_x_f13_same_daily_excel_feeds_pb_dc_and_ttn_without_cross_leak(self):
        xlsx_path = os.path.join(self.temp_dir, 'combined_daily.xlsx')
        write_synthetic_excel(
            xlsx_path,
            [
                {'plu': '1001', 'name': 'AQUA 600ML', 'qty_sold': 50, 'unit_price': 3500, 'sales_amount': 175000, 'qty_stock': 0, 'pkm': 30},
                {'plu': '7400001', 'name': 'TELUR AYAM', 'qty_sold': 20, 'unit_price': 28000, 'sales_amount': 560000, 'qty_stock': 0, 'pkm': 15},
            ],
            banner_rows=['LAPORAN POSISI PERSEDIAAN', 'Periode s/d : 15-10-2026'],
        )
        api = JsApi(window=make_mock_window([xlsx_path]))
        self.assertTrue(api.upload_pb_session_dialog()['success'])
        self.assertTrue(api.import_daily_pareto_dialog(file_path=xlsx_path)['success'])
        pb_items = api.get_pb_data(channel_tab='DC', use_session=True)['items']
        ttn_items = api.get_ttn_stock_tracking('2026-10-15')['items']
        self.assertEqual([x['plu'] for x in pb_items], ['1001'])
        self.assertEqual([x['plu'] for x in ttn_items], ['7400001'])

    def test_tier3_16_f01_x_f03_responsive_mobile_nav_and_table_container_css(self):
        css_text = read_text_utf8(STYLE_CSS_PATH)
        media_body = find_css_media_block(css_text, r'@media\s*\(\s*max-width\s*:\s*768px\s*\)')
        self.assertIsNotNone(media_body, 'Missing @media (max-width: 768px) block in style.css')
        self.assertIn('.sidebar', media_body)
        self.assertIn('display: none', media_body)
        self.assertIn('.mobile-bottom-nav', media_body)


# ==============================================================================
# TIER 4: REAL-WORLD APPLICATION SCENARIOS (7 End-to-End Store Workloads)
# ==============================================================================
class TestTier4RealWorldScenarios(IsolatedDbTestCase):
    """Tier 4: Realistic multi-step store owner & cashier workflows end-to-end."""

    def test_tier4_01_monthly_store_close_with_ycg_and_quick_edit_category(self):
        """Scenario 1: Monthly close (110 items w/ YCG) -> trimmed get_period_data + Top/Flop + quick-edit SKU."""
        items = [
            {'plu': f'{3000 + i}', 'name': f'BARANG TOKO {i:03d}', 'qty_sold': 10 + i, 'unit_price': 5000, 'sales_amount': (10 + i) * 5000.0, 'qty_stock': 5, 'pkm': 20}
            for i in range(1, 108)
        ]
        items.extend([
            {'plu': '19001', 'name': 'KOPI YCG 250G', 'qty_sold': 90, 'unit_price': 10000, 'sales_amount': 900000.0, 'qty_stock': 0, 'pkm': 20},
            {'plu': '1837180', 'name': 'KNVRS PLSTK SEAL YCG', 'qty_sold': 60, 'unit_price': 5000, 'sales_amount': 300000.0, 'qty_stock': 0, 'pkm': 15},
            {'plu': '88123', 'name': 'PRODUK SPESIAL MUSIMAN', 'qty_sold': 40, 'unit_price': 10000, 'sales_amount': 400000.0, 'qty_stock': 2, 'pkm': 10},
        ])
        xlsx_path = os.path.join(self.temp_dir, 'monthly_close.xlsx')
        write_synthetic_excel(xlsx_path, items, banner_rows=['Periode : 01-08-2026 s/d 31-08-2026'])

        api = JsApi(window=make_mock_window([xlsx_path]))
        up_res = api.upload_excel_dialog()
        self.assertTrue(up_res['success'])
        pid = up_res['period_id']

        self.assertFalse(hasattr(db_module, 'get_latest_weekly_stock_snapshot'))
        with patch('src.database.get_distinct_plu_prefixes', side_effect=AssertionError('Not allowed')), \
             patch('src.database.get_latest_lpp_snapshot', side_effect=AssertionError('Not allowed')), \
             patch('src.pb_engine.evaluate_class_aware_stock_qualification', side_effect=AssertionError('Not allowed')):
            pdata = api.get_period_data(pid)

        self.assertEqual(len(pdata['items']), 110)
        self.assertAlmostEqual(pdata['kpi']['total_sales'], sum(x['sales_amount'] for x in items), places=2)

        tf_sales = api.get_top_flop_pareto_data(pid, metric='sales')
        tf_qty = api.get_top_flop_pareto_data(pid, metric='qty')
        self.assertEqual(tf_sales['total_count'], 100)
        self.assertEqual(tf_qty['total_count'], 100)

        api.save_custom_categories([{'plu': '88123', 'name': 'PRODUK SPESIAL MUSIMAN', 'category_code': 'SNACK', 'category_label': 'Makanan Ringan & Biskuit'}])
        pdata2 = api.get_period_data(pid)
        edited = next(x for x in pdata2['items'] if x['plu'] == '88123')
        self.assertEqual(edited['category_code'], 'SNACK')

        pb_dc = api.get_pb_data(period_id=pid, channel_tab='DC', use_session=False)
        self.assertEqual(pb_dc['metrics']['excluded_ycg_count'], 2)
        self.assertFalse(any('YCG' in x['name'].upper() for x in pb_dc['items']))

    def test_tier4_02_weekly_pb_indogrosir_from_lpp_no_pkm_overrides_and_export(self):
        """Scenario 2: LPP without PKM enriches PKM from monthly, excludes 74/YCG, applies cashier overrides to Excel."""
        save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '13002', 'name': 'AQUA 600ML', 'qty_sold': 500, 'unit_price': 3500, 'sales_amount': 1750000, 'pkm': 48.0, 'pareto_class': 'A'},
            {'plu': '15001', 'name': 'BERAS 5KG', 'qty_sold': 100, 'unit_price': 65000, 'sales_amount': 6500000, 'pkm': 20.0, 'pareto_class': 'A'},
            {'plu': '7400001', 'name': 'ROTI TITAN', 'qty_sold': 80, 'unit_price': 15000, 'sales_amount': 1200000, 'pkm': 15.0, 'pareto_class': 'A'},
            {'plu': '19001', 'name': 'KOPI YCG', 'qty_sold': 60, 'unit_price': 5000, 'sales_amount': 300000, 'pkm': 30.0, 'pareto_class': 'B'},
        ]))
        lpp_xlsx = os.path.join(self.temp_dir, 'friday_lpp.xlsx')
        write_synthetic_excel(
            lpp_xlsx,
            [
                {'plu': '13002', 'name': 'AQUA 600ML', 'qty_sold': 0, 'unit_price': 0, 'sales_amount': 0, 'qty_stock': 6},
                {'plu': '15001', 'name': 'BERAS 5KG', 'qty_sold': 0, 'unit_price': 0, 'sales_amount': 0, 'qty_stock': 0},
                {'plu': '7400001', 'name': 'ROTI TITAN', 'qty_sold': 0, 'unit_price': 0, 'sales_amount': 0, 'qty_stock': 0},
                {'plu': '19001', 'name': 'KOPI YCG', 'qty_sold': 0, 'unit_price': 0, 'sales_amount': 0, 'qty_stock': 0},
            ],
            headers=['No', 'PLU', 'Nama Barang', 'Qty', 'Harga', 'Penjualan', 'Stok'],
            banner_rows=['LAPORAN POSISI PERSEDIAAN'],
        )
        api = JsApi(window=make_mock_window([lpp_xlsx]))
        up_res = api.upload_pb_session_dialog()
        self.assertTrue(up_res['success'])
        self.assertEqual(up_res['excluded_ycg_count'], 1)
        self.assertEqual(len(get_all_periods()), 1)

        pb_dc = api.get_pb_data(channel_tab='DC', use_session=True)
        by_plu = {x['plu']: x for x in pb_dc['items']}
        self.assertEqual(set(by_plu.keys()), {'13002', '15001'})
        self.assertEqual(by_plu['15001']['status_sederhana'], 'Habis')
        self.assertEqual(by_plu['13002']['status_sederhana'], 'Menipis')

        out_xlsx = os.path.join(self.temp_dir, 'friday_pb_export.xlsx')
        api.set_window(make_mock_window(out_xlsx))
        exp_res = api.export_pb_excel(channel_tab='DC', use_session=True, order_overrides={'13002': 36, '15001': 10})
        self.assertTrue(exp_res['success'])
        wb = openpyxl.load_workbook(out_xlsx)
        try:
            ws = wb.active
            self.assertEqual(ws.cell(row=5, column=4).value, '46 Pcs')
            self.assertEqual(ws.cell(row=5, column=5).value, 'Rp 776.000')
            exported_plus = [str(ws.cell(row=r, column=2).value) for r in range(8, ws.max_row + 1) if ws.cell(row=r, column=2).value]
            self.assertEqual(set(exported_plus), {'13002', '15001'})
        finally:
            wb.close()

    def test_tier4_03_daily_ttn_restock_priority_with_multidate_and_real_lpp_check(self):
        """Scenario 3: Multi-date TTN OOS/deficit priority + YCG exclusion + export + optional real LPP check."""
        save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([
            {'plu': '7400001', 'name': 'TELUR 10S', 'qty_sold': 50, 'unit_price': 25000, 'sales_amount': 1250000, 'pkm': 30.0},
            {'plu': '7400002', 'name': 'ROTI TITAN', 'qty_sold': 80, 'unit_price': 15000, 'sales_amount': 1200000, 'pkm': 20.0},
            {'plu': '7400003', 'name': 'GALON TITAN', 'qty_sold': 100, 'unit_price': 30000, 'sales_amount': 3000000, 'pkm': 15.0},
        ]))
        day1 = os.path.join(self.temp_dir, 'ttn_day1.xlsx')
        day2 = os.path.join(self.temp_dir, 'ttn_day2.xlsx')
        write_synthetic_excel(day1, [
            {'plu': '7400001', 'name': 'TELUR 10S', 'qty_sold': 40, 'unit_price': 25000, 'sales_amount': 1000000, 'qty_stock': 5, 'pkm': 0},
        ], banner_rows=['LAPORAN POSISI PERSEDIAAN', 'Periode s/d : 14-10-2026'])
        write_synthetic_excel(day2, [
            {'plu': '7400001', 'name': 'TELUR 10S', 'qty_sold': 60, 'unit_price': 25000, 'sales_amount': 1500000, 'qty_stock': -2, 'pkm': 0},
            {'plu': '7400002', 'name': 'ROTI TITAN', 'qty_sold': 110, 'unit_price': 20000, 'sales_amount': 2200000, 'qty_stock': 0, 'pkm': 0},
            {'plu': '7400003', 'name': 'GALON TITAN', 'qty_sold': 100, 'unit_price': 30000, 'sales_amount': 3000000, 'qty_stock': 25, 'pkm': 0},
            {'plu': '7400099', 'name': 'TITAN KOPI YCG', 'qty_sold': 90, 'unit_price': 10000, 'sales_amount': 900000, 'qty_stock': 0, 'pkm': 0},
        ], banner_rows=['LAPORAN POSISI PERSEDIAAN', 'Periode s/d : 15-10-2026'])

        api = JsApi()
        self.assertTrue(api.import_daily_pareto_dialog(file_path=day1)['success'])
        self.assertTrue(api.import_daily_pareto_dialog(file_path=day2)['success'])
        ttn = api.get_ttn_stock_tracking('2026-10-15')
        self.assertEqual([x['plu'] for x in ttn['items']], ['7400002', '7400001', '7400003'])
        self.assertEqual(ttn['kpi']['total_sku'], 3)
        self.assertEqual(ttn['kpi']['oos_sku'], 2)
        self.assertEqual(ttn['kpi']['deficit_sku'], 1)
        self.assertAlmostEqual(ttn['kpi']['total_sales'], 6700000.0, places=2)

        if os.path.exists(REAL_LPP_XLS_PATH):
            real_res = api.import_daily_pareto_dialog(file_path=REAL_LPP_XLS_PATH)
            self.assertTrue(real_res['success'])
            real_ttn = api.get_ttn_stock_tracking(real_res['report_date'])
            self.assertFalse(any('YCG' in x['name'].upper() or 'YCG' in x['plu'].upper() for x in real_ttn['items']))

    def test_tier4_04_dual_stream_concurrent_pb_and_ttn_without_cross_contamination(self):
        """Scenario 4: Interleaved PB -> TTN -> PB rev2 uploads maintain strict isolation."""
        save_period_data({
            'period_label': 'Agustus 2026', 'store_name': 'OMI',
            'period_start': '01-08-2026', 'period_end': '31-08-2026', 'year': 2026, 'month_no': 8,
        }, make_period_df([{'plu': '1001', 'name': 'AQUA', 'qty_sold': 100, 'unit_price': 3500, 'sales_amount': 350000, 'pkm': 30}]))

        pb1 = os.path.join(self.temp_dir, 'pb1.xlsx')
        ttn1 = os.path.join(self.temp_dir, 'ttn1.xlsx')
        pb2 = os.path.join(self.temp_dir, 'pb2.xlsx')
        write_synthetic_excel(
            pb1,
            [{'plu': '1001', 'name': 'AQUA', 'qty_sold': 10, 'unit_price': 3500, 'sales_amount': 35000, 'qty_stock': 1}],
            banner_rows=['LAPORAN POSISI PERSEDIAAN'],
        )
        write_synthetic_excel(
            ttn1,
            [{'plu': '7400001', 'name': 'TELUR TITAN', 'qty_sold': 20, 'unit_price': 25000, 'sales_amount': 500000, 'qty_stock': 0}],
            banner_rows=['LAPORAN POSISI PERSEDIAAN', 'Periode s/d : 15-10-2026'],
        )
        write_synthetic_excel(
            pb2,
            [
                {'plu': '1002', 'name': 'INDOMIE REV2', 'qty_sold': 50, 'unit_price': 3100, 'sales_amount': 155000, 'qty_stock': 0, 'pkm': 40},
                {'plu': '19001', 'name': 'KOPI YCG', 'qty_sold': 20, 'unit_price': 5000, 'sales_amount': 100000, 'qty_stock': 0, 'pkm': 20},
            ],
            banner_rows=['LAPORAN POSISI PERSEDIAAN'],
        )

        api = JsApi(window=make_mock_window([pb1]))
        self.assertTrue(api.upload_pb_session_dialog()['success'])
        self.assertTrue(api.import_daily_pareto_dialog(file_path=ttn1)['success'])
        api.set_window(make_mock_window([pb2]))
        self.assertTrue(api.upload_pb_session_dialog()['success'])

        self.assertEqual(len(get_all_periods()), 1)
        self.assertEqual([x['plu'] for x in api.get_pb_data(channel_tab='DC', use_session=True)['items']], ['1002'])
        self.assertEqual([x['plu'] for x in api.get_ttn_stock_tracking('2026-10-15')['items']], ['7400001'])

    def test_tier4_05_cashier_startup_period_switch_and_lazy_nav_flow(self):
        """Scenario 5: Full Node VM boot -> Periods modal -> switch period -> Pareto debounce -> Trend toggle."""
        points = [
            {'month_no': m, 'month_name': ['Jan','Feb','Mar','Apr','Mei','Jun','Jul','Agu','Sep','Okt','Nov','Des'][m-1],
             'has_data': m == 8, 'sales_amount': 1000000 if m == 8 else 0, 'qty_sold': 250 if m == 8 else 0,
             'qty_stock': 10, 'pkm': 30, 'pareto_class': 'A'}
            for m in range(1, 13)
        ]
        res = run_node_vm("""
            await loadPeriodsInitial();
            const bootCalls = __apiCalls.map(c => c.method);
            openPeriodsModal();
            const modalVisible = document.getElementById('periods-modal').style.display !== 'none';
            closePeriodsModal();
            document.getElementById('global-period-select').value = '1';
            await onPeriodChange();
            const afterSwitchCalls = __apiCalls.map(c => c.method);
            switchNav('pareto');
            await Promise.resolve();
            document.getElementById('pareto-search').value = 'AQUA';
            onParetoFilterChange();
            __flushTimers(180);
            await Promise.resolve();
            const filteredPareto = currentFilteredItems.map(i => i.plu);
            switchNav('trend');
            await Promise.resolve();
            await loadTrendForItem('13002', 2026);
            setTrendMetric('QTY');
            return {
              bootCalls,
              modalVisible,
              afterSwitchCalls,
              filteredPareto,
              trendQtyActive: document.getElementById('btn-trend-metric-qty').classList.contains('active'),
            };
        """, mock_responses={
            'get_periods': {
                'success': True,
                'periods': [
                    {'id': 1, 'period_label': 'Juli 2026', 'store_name': 'OMI', 'year': 2026, 'total_items': 1, 'total_sales': 300000},
                    {'id': 2, 'period_label': 'Agustus 2026', 'store_name': 'OMI', 'year': 2026, 'total_items': 1, 'total_sales': 500000},
                ],
            },
            'get_period_data': {
                'success': True, 'period': {'id': 2, 'period_label': 'Agustus 2026'},
                'kpi': {'total_sales': 500000, 'total_qty': 100, 'total_sku': 1, 'class_a_sales': 500000, 'class_a_pct': 100, 'class_a_sku': 1, 'class_a_sku_pct': 100, 'class_b_sales': 0, 'class_b_pct': 0, 'class_b_sku': 0, 'class_b_sku_pct': 0, 'class_c_sales': 0, 'class_c_pct': 0, 'class_c_sku': 0, 'class_c_sku_pct': 0},
                'items': [{'plu': '13002', 'name': 'AQUA 600ML', 'pareto_class': 'A', 'qty_sold': 100, 'unit_price': 5000, 'sales_amount': 500000, 'cum_pct': 100, 'category_code': 'MINUMAN', 'category_label': 'Minuman', 'category_icon': '🥤'}],
            },
            'get_available_years': {'success': True, 'years': [2026]},
            'search_trend_items': {'success': True, 'items': []},
            'get_item_trend': {
                'success': True, 'plu': '13002', 'item_name': 'AQUA 600ML', 'year': 2026,
                'points': points,
                'recommendation': {'headline': 'Naik', 'action': 'Tambah stok', 'badge_text': 'NAIK', 'trend_type': 'UP'},
            },
        })
        self.assertTrue(res['modalVisible'])
        self.assertEqual(res['filteredPareto'], ['13002'])
        self.assertTrue(res['trendQtyActive'])
        for forbidden in ('get_pb_data', 'get_ttn_stock_tracking', 'get_friday_radar_alert'):
            self.assertNotIn(forbidden, res['bootCalls'])
            self.assertNotIn(forbidden, res['afterSwitchCalls'])

    def test_tier4_08_dynamic_multi_month_dashboard_recap_and_mom_growth(self):
        """Scenario 8: Dynamic N-month Dashboard recap when new months are added (3 -> 4 months), MoM% bars, filter pills & Excel export."""
        for m, label, sa_aqua, sa_indomie in [
            (6, 'Juni 2026', 800000.0, 200000.0),
            (7, 'Juli 2026', 1000000.0, 250000.0),
            (8, 'Agustus 2026', 1200000.0, 300000.0),
            (9, 'September 2026', 1500000.0, 300000.0),
        ]:
            save_period_data({
                'period_label': label, 'store_name': 'OMI',
                'period_start': f'01-0{m}-2026', 'period_end': f'28-0{m}-2026', 'year': 2026, 'month_no': m,
            }, make_period_df([
                {'plu': '13002', 'name': 'AQUA 600ML', 'qty_sold': sa_aqua / 5000.0, 'unit_price': 5000.0, 'sales_amount': sa_aqua},
                {'plu': '15001', 'name': 'INDOMIE GORENG', 'qty_sold': sa_indomie / 2500.0, 'unit_price': 2500.0, 'sales_amount': sa_indomie},
            ]))

        api = JsApi()
        all_p = get_all_periods()
        self.assertEqual(len(all_p), 4)
        recap_4m = api.get_multi_period_recap(all_p[0]['id'], all_p[-1]['id'])
        self.assertTrue(recap_4m['success'])
        self.assertEqual(recap_4m['summary']['num_periods'], 4)
        self.assertAlmostEqual(recap_4m['summary']['total_sales'], 5550000.0, places=2)
        self.assertIsNone(recap_4m['periods'][0]['growth_pct'])
        self.assertAlmostEqual(recap_4m['periods'][1]['growth_pct'], 25.0, places=1)

        vm_res = run_node_vm("""
            allPeriods = __mockResponses.periods_list;
            currentPeriodId = allPeriods[allPeriods.length - 1].id;
            await loadDashboardOverview();
            const badgeAll = document.getElementById('dash-scope-badge').textContent;
            const totalSalesAll = document.getElementById('kpi-total-sales').textContent;
            const barsHtml = document.getElementById('dash-monthly-bars-container').innerHTML;
            await setDashboardScope('LAST_3');
            const badgeLast3 = document.getElementById('dash-scope-badge').textContent;
            setDashboardTableFilter('STABLE_A');
            const stableRows = document.getElementById('dashboard-top10-body').children.length;
            await exportDashboardRecapExcel();
            const expCall = __apiCalls.find(c => c.method === 'export_recap_excel');
            return { badgeAll, totalSalesAll, barsHtml, badgeLast3, stableRows, expArgs: expCall ? expCall.args : null };
        """, mock_responses={
            'periods_list': all_p,
            'get_multi_period_recap': recap_4m,
            'export_recap_excel': {'success': True},
        })
        self.assertIn('Rekapan 4 Bulan', vm_res['badgeAll'])
        self.assertIn('5.550.000', vm_res['totalSalesAll'])
        self.assertIn('+25.0%', vm_res['barsHtml'])
        self.assertIn('Rekapan 3 Bulan', vm_res['badgeLast3'])
        self.assertGreaterEqual(vm_res['stableRows'], 1)
        self.assertEqual(vm_res['expArgs'], [all_p[1]['id'], all_p[-1]['id']])

    def test_tier4_06_multi_period_pkm_inheritance_latest_month_wins(self):
        """Scenario 6: Juni (20) -> Juli (35) -> Agustus (55) => daily upload inherits 55 while keeping explicit PKM."""
        for m, label, pkm_val in [(6, 'Juni 2026', 20.0), (7, 'Juli 2026', 35.0), (8, 'Agustus 2026', 55.0)]:
            rows = [{'plu': '13002', 'name': 'AQUA 600ML', 'qty_sold': 100, 'unit_price': 3500, 'sales_amount': 350000, 'pkm': pkm_val}]
            if m == 8:
                rows.append({'plu': '15001', 'name': 'BERAS 5KG', 'qty_sold': 40, 'unit_price': 65000, 'sales_amount': 2600000, 'pkm': 40.0})
            save_period_data({
                'period_label': label, 'store_name': 'OMI',
                'period_start': f'01-0{m}-2026', 'period_end': f'28-0{m}-2026', 'year': 2026, 'month_no': m,
            }, make_period_df(rows))

        xlsx_path = os.path.join(self.temp_dir, 'daily_multi_pkm.xlsx')
        write_synthetic_excel(
            xlsx_path,
            [
                {'plu': '13002', 'name': 'AQUA 600ML', 'qty_sold': 20, 'unit_price': 3500, 'sales_amount': 70000, 'qty_stock': 12, 'pkm': 0},
                {'plu': '15001', 'name': 'BERAS 5KG', 'qty_sold': 10, 'unit_price': 65000, 'sales_amount': 650000, 'qty_stock': 5, 'pkm': 25},
            ],
            banner_rows=['LAPORAN POSISI PERSEDIAAN'],
        )
        api = JsApi(window=make_mock_window([xlsx_path]))
        self.assertTrue(api.upload_pb_session_dialog()['success'])
        pb_items = {x['plu']: x for x in api.get_pb_data(channel_tab='DC', use_session=True)['items']}
        self.assertEqual(pb_items['13002']['pkm'], 55.0)
        self.assertEqual(pb_items['13002']['status_sederhana'], 'Menipis')
        self.assertEqual(pb_items['15001']['pkm'], 25.0)

    def test_tier4_07_end_to_end_frontend_static_dom_and_css_integrity(self):
        """Scenario 7: Full static HTML/CSS/JS contract audit across all 4 views & modals."""
        _, parser = parse_index_html()
        self.assertEqual(len(parser.nav_buttons), 4)
        self.assertEqual(len(parser.mobile_nav_buttons), 4)
        self.assertEqual({k: v for k, v in parser.id_counts.items() if v > 1}, {})
        for req_id in (
            'periods-modal', 'quick-edit-category-modal', 'pareto-category-select',
            'btn-trend-metric-sales', 'btn-trend-metric-qty', 'pb-panel-indogrosir', 'pb-panel-ttn',
        ):
            self.assertIn(req_id, parser.elements_by_id)
        for dead_id in REMOVED_DOM_IDS:
            self.assertNotIn(dead_id, parser.elements_by_id)
        for rel in parser.script_srcs:
            proc = subprocess.run(['node', '--check', os.path.join(FRONTEND_DIR, rel)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, f'Syntax error in {rel}: {proc.stderr}')
        if os.path.exists(REAL_PARETO_AUG_XLS_PATH):
            api = JsApi(window=make_mock_window([REAL_PARETO_AUG_XLS_PATH]))
            res = api.upload_excel_dialog()
            self.assertTrue(res['success'])


if __name__ == '__main__':
    unittest.main()

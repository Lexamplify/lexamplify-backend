// Talks to the LexAmplify PDF (PdfCraft) WASM editor through its page command
// API (`window.pdfcraft`, craft-web-api), installed when the page is loaded with
// `?control`. The editor runs in a same-origin iframe, so the parent reaches
// `iframe.contentWindow.pdfcraft.*` directly.
//
// The control API is promise-based. The important one is `request(method, params)`
// — a GENERIC pass-through to the editor's control handler, so it can drive the
// FULL native automation surface, not just activate tools:
//   request('ui.state')                     document + per-page on-screen geometry
//   request('ui.inspect', {query})          the live widget tree (tools, buttons…)
//   request('ui.command', {id})             activate a tool / run a registry command
//   request('ui.click',  AT)                click (AT = a point, see below)
//   request('ui.move',   AT)                move the pointer (for drags)
//   request('ui.release',AT?)               release the pointer
//   request('ui.type',   {text})            type text into the focused field/canvas
//   request('ui.key',    {key})             press a key (Escape, Enter, …)
//   request('ui.wheel',  {x,y})             scroll
//   request('ui.screenshot')                a PNG data URL of the canvas
//
// AT (a point) is either a widget — {label} or {id} (optionally {fx,fy} = fraction
// of its rect) — or a coordinate: {x, y, coordinates: 'screen'|'document', page}.
// `coordinates:'document'` + `page` lets us aim at real page content. Every input
// method replies AfterInput, so a follow-up inspect/state sees the result.
//
// This file exposes thin primitives over those methods, plus a few reliable
// COMPOSITES (add_text, add_note, …) that encode an editor workflow as a short
// primitive sequence — tuned in ONE place as we learn what the editor needs.

const SETTLE_MS = 90; // let the editor process injected input before the next step

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export class PdfCraftBridge {
  constructor(iframe) { this.iframe = iframe; }

  get api() {
    try { return this.iframe?.contentWindow?.pdfcraft || null; } catch { return null; }
  }

  isReady() {
    const a = this.api;
    return !!(a && typeof a.request === 'function' && typeof a.execute === 'function');
  }

  whenReady(timeoutMs = 120000) {
    return new Promise((resolve, reject) => {
      const t0 = Date.now();
      const tick = async () => {
        if (this.isReady()) {
          try { await this.api.commands(); return resolve(); } catch { /* not answering yet */ }
        }
        if (Date.now() - t0 > timeoutMs) return reject(new Error('LexAmplify PDF did not become ready'));
        setTimeout(tick, 150);
        return undefined;
      };
      tick();
    });
  }

  // --- raw transport --------------------------------------------------------
  async request(method, params = {}) {
    const a = this.api;
    if (!a) return { ok: false, error: 'editor not ready' };
    try { return await a.request(method, params); } catch (e) { return { ok: false, error: String(e?.message || e) }; }
  }

  async execute(command, params = {}) {
    const a = this.api;
    if (!a) return null;
    try { return await a.execute(command, params); } catch (e) { console.warn('pdfcraft.execute', command, e); return null; }
  }

  async commands() { try { return await this.api?.commands(); } catch { return null; } }
  async docInspect() { try { return await this.api?.docInspect(); } catch { return null; } }
  async uiInspect(query) { return this.request('ui.inspect', query ? { query } : {}); }
  async screenshot() { try { return await this.api?.screenshot(); } catch { return null; } }

  // --- native input primitives ---------------------------------------------
  // `at` is a point object (widget or coordinate), as described in the header.
  async activateTool(id) { return this.request('ui.command', { id }); }
  async click(at, button) { return this.request('ui.click', button ? { ...at, button } : { ...at }); }
  async move(at) { return this.request('ui.move', { ...at }); }
  async release(at) { return this.request('ui.release', at ? { ...at } : {}); }
  async typeText(text) { return this.request('ui.type', { text: String(text ?? '') }); }
  async key(name) { return this.request('ui.key', { key: name }); }
  async wheel(x, y) { return this.request('ui.wheel', { x, y }); }

  // Drag from one page coordinate to another (used to draw a box / select a span).
  async dragDoc(page, x1, y1, x2, y2) {
    const a = (x, y) => ({ coordinates: 'document', page, x, y });
    await this.move(a(page, x1, y1)); await sleep(SETTLE_MS);
    await this.request('ui.click', { ...a(page, x1, y1), hold: true }); // press (hold where supported)
    await this.move(a(page, x2, y2)); await sleep(SETTLE_MS);
    await this.release(a(page, x2, y2));
    return { ok: true };
  }

  // --- the point an agent action aims at, for the host's "glow" overlay -----
  // Maps a document point on `page` to screen points using ui.state geometry, so
  // the parent app can place a glow marker over the iframe at the action site.
  async docPointToScreen(page, x, y) {
    const st = await this.request('ui.state');
    const pages = st?.pages || st?.result?.pages || [];
    const g = pages.find((p) => (p.page ?? p.index ?? p.number) === page) || pages[page - 1];
    if (!g || !g.rect) return null;
    // g.rect is the page's on-screen rectangle in points [x, y, w, h] or {x,y,w,h};
    // g.size (or page_size) is the page's document size. Scale doc -> screen.
    const r = Array.isArray(g.rect) ? { x: g.rect[0], y: g.rect[1], w: g.rect[2], h: g.rect[3] } : g.rect;
    const ds = g.size || g.page_size || g.doc_size;
    const dw = Array.isArray(ds) ? ds[0] : ds?.w;
    const dh = Array.isArray(ds) ? ds[1] : ds?.h;
    if (!dw || !dh) return { sx: r.x + r.w / 2, sy: r.y + r.h / 2 };
    return { sx: r.x + (x / dw) * r.w, sy: r.y + (y / dh) * r.h };
  }

  // --- canonical Editor Tool executor --------------------------------------
  // Runs one tool from editorTools.js and returns a compact observation.
  // `onAct({phase, page, x, y, label})` is an optional UI hook so the host can
  // render the "agent working" glow at the action site.
  async runTool(tool, params = {}, onAct) {
    const notify = (info) => { try { onAct?.(info); } catch { /* ignore */ } };
    try {
      switch (tool.name) {
        case 'inspect': {
          const st = await this.request('ui.state');
          return { ok: true, tool: tool.name, result: summariseState(st) };
        }
        case 'inspect_ui': {
          notify({ phase: 'reading' });
          const r = await this.uiInspect(params.query);
          return { ok: true, tool: tool.name, result: trimWidgets(r) };
        }
        case 'list_commands':
          return { ok: true, tool: tool.name, result: await this.commands() };
        case 'screenshot':
          return { ok: true, tool: tool.name, result: '[screenshot captured]' };
        case 'go_to_page': {
          const n = Number(params.page) || 1;
          notify({ phase: 'reading', page: n });
          await this.request('ui.set', { key: 'page', value: String(n) }).catch(() => {});
          return { ok: true, tool: tool.name, result: `moved to page ${n}` };
        }
        case 'activate_tool':
          await this.activateTool(params.id || params.label);
          return { ok: true, tool: tool.name, result: `activated ${params.id || params.label}` };
        case 'click_at': {
          const { page = 1, x, y } = params;
          notify({ phase: 'editing', page, x, y });
          await this.click({ coordinates: 'document', page, x, y });
          return { ok: true, tool: tool.name, result: `clicked (${x}, ${y}) on page ${page}` };
        }
        case 'type_text':
          notify({ phase: 'typing' });
          await this.typeText(params.text);
          return { ok: true, tool: tool.name, result: `typed ${JSON.stringify(String(params.text).slice(0, 40))}` };
        case 'press_key':
          await this.key(params.key);
          return { ok: true, tool: tool.name, result: `pressed ${params.key}` };

        // --- composites: a real editor workflow in a few primitive steps -----
        case 'add_text':
        case 'add_note': {
          const { page = 1, x, y, text } = params;
          notify({ phase: 'editing', page, x, y });
          const cmd = tool.name === 'add_note' ? 'comment.note' : 'comment.freetext';
          await this.activateTool(cmd); await sleep(SETTLE_MS);
          await this.click({ coordinates: 'document', page, x, y }); await sleep(SETTLE_MS);
          notify({ phase: 'typing', page, x, y });
          await this.typeText(text); await sleep(SETTLE_MS);
          await this.key('Escape');
          return { ok: true, tool: tool.name, result: `placed ${tool.name === 'add_note' ? 'note' : 'text'} on page ${page}` };
        }
        case 'highlight_box':
        case 'strike_box':
        case 'redact_box': {
          const { page = 1, x1, y1, x2, y2 } = params;
          notify({ phase: 'editing', page, x: x1, y: y1 });
          const cmd = tool.name === 'highlight_box' ? 'comment.highlight'
            : tool.name === 'strike_box' ? 'comment.strikeout' : 'redact.mark';
          await this.activateTool(cmd); await sleep(SETTLE_MS);
          await this.dragDoc(page, x1, y1, x2, y2);
          return { ok: true, tool: tool.name, result: `${tool.name} over page ${page}` };
        }
        case 'rotate_page':
        case 'delete_page':
        case 'insert_blank_page': {
          const cmdId = tool.name === 'rotate_page' ? 'page.rotate'
            : tool.name === 'delete_page' ? 'page.delete' : 'page.insert_blank';
          notify({ phase: 'editing', page: params.page });
          await this.activateTool(cmdId);
          return { ok: true, tool: tool.name, result: `${tool.name} applied` };
        }
        case 'export': {
          const fmt = (params.format || 'pdf').toLowerCase();
          const map = { pdf: 'file.save_as', docx: 'export.docx', text: 'export.text', html: 'export.html', image: 'export.image' };
          await this.activateTool(map[fmt] || map.pdf);
          return { ok: true, tool: tool.name, result: `export ${fmt} started` };
        }
        default:
          return { ok: false, tool: tool.name, error: `no executor for ${tool.name}` };
      }
    } catch (e) {
      return { ok: false, tool: tool.name, error: String(e?.message || e) };
    }
  }

  async openUrl(url) { return this.execute('file.open', { url }); }
}

// Keep observations small so the agent's context stays lean.
function summariseState(st) {
  const s = st?.result || st || {};
  return {
    pages: s.page_count ?? s.pages?.length ?? null,
    current_page: s.current_page ?? s.page ?? null,
    has_selection: !!s.selection,
    fields: Array.isArray(s.fields) ? s.fields.length : (s.fields ?? null),
    title: s.title ?? null,
  };
}
function trimWidgets(r) {
  const w = r?.widgets || r?.result?.widgets || [];
  return { count: r?.count ?? w.length, widgets: w.slice(0, 40).map((x) => ({ label: x.label || x.name, role: x.role, id: x.id, key: x.key })) };
}

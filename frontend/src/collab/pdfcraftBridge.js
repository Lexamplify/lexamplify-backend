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

  // --- page geometry + positioning (verified against the live control API) ---
  // ui.state reports visible pages at state.active.pages_on_screen[].rect, each an
  // on-screen [x, y, w, h] in points. We place by a named position / fraction of
  // that rect — robust and independent of the PDF's own point size (document-space
  // clicks are NOT supported by this build; screen clicks are).
  async pageRect(page = 1) {
    let st = await this.request('ui.state');
    let list = st?.active?.pages_on_screen || [];
    let g = list.find((p) => p.page === page);
    if (!g) {
      // Page not visible — scroll to it, then re-read.
      await this.request('ui.set', { key: 'page', value: String(page) }).catch(() => {});
      await sleep(250);
      st = await this.request('ui.state');
      list = st?.active?.pages_on_screen || [];
      g = list.find((p) => p.page === page) || list[0];
    }
    const r = g?.rect;
    // pages_on_screen rects are [x0, y0, x1, y1] CORNERS (not x,y,w,h). Convert
    // to a real width/height so fractional placement is accurate.
    return Array.isArray(r) ? { x: r[0], y: r[1], w: r[2] - r[0], h: r[3] - r[1], x1: r[2], y1: r[3] } : null;
  }

  // Some commands (page.delete) raise a modal confirm ("Delete page?" with
  // Cancel/Delete). Without answering it the command silently does nothing, so
  // detect the dialog — identified by a confirm button sitting next to a Cancel —
  // and click the confirm. Returns true if it answered one.
  // NOTE: deliberately conservative. Only a SIMPLE two-button destructive
  // confirm (Cancel + one of Delete/Remove/Yes) is auto-answered. An input
  // dialog — watermark, password, crop — shows more buttons (Previous/Next/OK)
  // and must NOT be blindly OK'd with empty fields; those are reported back so
  // the agent asks the user or fills them in deliberately.
  // Is a modal dialog on screen, and what are ITS buttons? Scoped by proximity
  // to the Cancel button, since role==='Button' matches the whole app chrome.
  async dialogInfo() {
    try {
      const ins = await this.uiInspect();
      const widgets = ins?.widgets || ins?.result?.widgets || [];
      const name = (w) => String(w.label || w.name || '').trim();
      const buttons = widgets.filter((w) => w.role === 'Button' && name(w) && Array.isArray(w.rect));
      const cancel = buttons.find((w) => /^cancel$/i.test(name(w)));
      if (!cancel) return { open: false, buttons: [], actions: [] };
      const cy = (cancel.rect[1] + cancel.rect[3]) / 2;
      const cx = (cancel.rect[0] + cancel.rect[2]) / 2;
      const actions = buttons.filter((w) => w !== cancel
        && Math.abs((w.rect[1] + w.rect[3]) / 2 - cy) < 30
        && Math.abs((w.rect[0] + w.rect[2]) / 2 - cx) < 320);
      return { open: true, buttons: [...actions.map(name), 'Cancel'], actions };
    } catch { return { open: false, buttons: [], actions: [] }; }
  }

  async confirmDialog(labels = ['Delete', 'Remove', 'Yes']) {
    try {
      const { open, actions } = await this.dialogInfo();
      if (!open || actions.length !== 1) return false; // none, or an input dialog
      const label = String(actions[0].label || actions[0].name || '').trim();
      if (!new RegExp(`^(${labels.join('|')})$`, 'i').test(label)) return false;
      await this.click({ id: String(actions[0].id) });
      await sleep(400);
      return true;
    } catch { return false; }
  }

  // A successful annotation (text box, highlight, strike, redaction mark) leaves
  // the new comment SELECTED. We clear the selection (Escape) before acting, so
  // a non-null selection afterwards is a reliable "it landed" signal — unlike
  // `dirty`, which stays true once the document has been edited at all.
  async selectedComment() {
    try { return (await this.request('ui.state'))?.active?.selected_comment ?? null; } catch { return null; }
  }

  // Is a document actually open?
  async hasDocument() {
    try { const st = await this.request('ui.state'); return !!(st?.documents || []).length && !st?.home; } catch { return false; }
  }

  // The editor window size in points (for image-fraction -> screen mapping).
  async windowDims() {
    const st = await this.request('ui.state');
    const w = st?.window;
    return w && w.width ? { width: w.width, height: w.height, ppp: w.pixels_per_point || 1 } : null;
  }

  // Capture the editor view as a PNG data URL (needs the tab visible). Returns
  // null if the editor can't answer (hidden tab / unsupported). Races a short
  // timeout so a hidden tab (whose ui.screenshot blocks ~30s) doesn't stall the
  // agent — we just fall back to blind placement.
  // Capture what the editor is showing.
  //
  // Two bugs made this return null every time, which is why the assistant kept
  // saying it could not see the document:
  //
  //  1. egui only paints when something asks it to. A screenshot needs at least
  //     one MORE frame after the request (eframe queues it with a frame delay),
  //     so on an idle editor no frame is ever presented and the capture sits
  //     there until it times out. Nudging the pointer while the capture is
  //     pending keeps frames coming; measured live, the capture then completes
  //     in ~0.5s instead of timing out at 8s.
  //  2. The reply is {base64, mime, width, height, pixels_per_point} - there is
  //     no data_url field - so even a successful capture was read as null.
  async screenshotDataUrl(timeoutMs = 12000) {
    let pumping = true;
    // Harmless pointer moves: they force repaints without clicking anything.
    const pump = (async () => {
      for (let i = 0; pumping && i < 400; i += 1) {
        try { await this.request('ui.move', { x: 400 + (i % 7), y: 300 + (i % 5), coordinates: 'screen' }); } catch { /* keep pumping */ }
        await sleep(60);
      }
    })();
    try {
      const s = await Promise.race([
        this.request('ui.screenshot'),
        new Promise((resolve) => setTimeout(() => resolve({ __timeout: true }), timeoutMs)),
      ]);
      if (s?.__timeout || !s) return null;
      let url = null;
      if (typeof s === 'string') url = s;
      else if (typeof s.base64 === 'string' && s.base64) url = `data:${s.mime || 'image/png'};base64,${s.base64}`;
      else url = s.data_url || s.dataUrl || s.url || s.png || s.result?.data_url || s.result;
      if (typeof url !== 'string' || !url.startsWith('data:')) return null;
      // The raw capture is a full-resolution PNG (~1-2MB as base64), which is
      // slow to upload and expensive in vision tokens. Downscale to a JPEG the
      // model can still read. Fractions are relative, so coordinates are
      // unaffected by the resize.
      return (await shrinkDataUrl(url, 1100, 0.72)) || url;
    } catch { return null; } finally {
      pumping = false;
      try { await pump; } catch { /* nothing to clean up */ }
    }
  }

  // Named positions -> a fraction (fx, fy) of the page rect. The *-margin spots
  // sit in the page's whitespace (very top / very bottom) so inserted text does
  // not land on top of existing body content.
  // The composer only opens where the page is currently VISIBLE in the viewport
  // (roughly the top ~60% of a tall A4 at fit zoom); clicks below the fold miss.
  // So the reliable "empty" default for a top-heavy document is the mid-page.
  static FRACTION = {
    'open-space': [0.16, 0.42], // reliable + usually empty on top-heavy docs
    'top-margin': [0.14, 0.05], 'top-left': [0.12, 0.09], 'top-center': [0.5, 0.09], 'top-right': [0.82, 0.09],
    left: [0.12, 0.42], center: [0.5, 0.42], right: [0.82, 0.42],
    'below-content': [0.14, 0.5],
  };

  // A tall page at high zoom extends below the fold; clicks there silently miss.
  async pointVisible(sx, sy) {
    const w = await this.windowDims();
    if (!w) return true;
    return sx >= 0 && sy >= 0 && sx <= w.width && sy <= w.height;
  }

  // `rect` is [x1, y1, x2, y2] as fractions of the page. The add_note/add_text
  // SCHEMA advertises rect, so a well-behaved model sends it - but this used to
  // read only position/fx/fy, so a correct rect was dropped and placement fell
  // through to the 'open-space' default of [0.16, 0.42]: 42% down the page,
  // straight into the body text. That is the "it placed it in the middle of the
  // text" fault. Honour rect first, then explicit fx/fy, then a named position.
  async posToScreen(page, position, fx, fy, rect) {
    const r = await this.pageRect(page);
    if (!r) return null;
    let a = typeof fx === 'number' ? fx : null;
    let b = typeof fy === 'number' ? fy : null;
    if (a === null && Array.isArray(rect) && rect.length >= 4 && rect.every((n) => typeof n === 'number')) {
      // Aim at the middle of the box the model asked for.
      a = (rect[0] + rect[2]) / 2;
      b = (rect[1] + rect[3]) / 2;
    }
    if (a === null) { const f = PdfCraftBridge.FRACTION[position] || PdfCraftBridge.FRACTION['open-space']; [a, b] = f; }
    // A fraction outside the page is a model slip, not a reason to place off-page.
    a = Math.min(0.97, Math.max(0.03, a));
    b = Math.min(0.97, Math.max(0.03, b));
    return { sx: r.x + a * r.w, sy: r.y + b * r.h, rect: r };
  }

  // --- canonical Editor Tool executor --------------------------------------
  // Runs one tool from editorTools.js and returns a compact observation.
  // `onAct({phase, page, x, y, label})` is an optional UI hook so the host can
  // render the "agent working" glow at the action site.
  // ui.inspect returns a FLAT list: { count, truncated, widgets: [{id, role, label,
  // rect, enabled, ...}] }. It is not a nested tree - walking `children` finds
  // nothing, which is how the first cut of replace_text failed on every run.
  async widgets() {
    const t = await this.request('ui.inspect', {});
    return Array.isArray(t?.widgets) ? t.widgets : [];
  }

  // Find one widget by label (and optionally role). Matching on the LABEL matters:
  // the Replace box is not the only text field on screen - the page-number box is
  // also a TextInput, so picking "the first two inputs" grabs the wrong one.
  static pick(list, labelRe, roleRe) {
    return list.find((x) => labelRe.test(String(x.label || '')) && (!roleRe || roleRe.test(String(x.role || '')))) || null;
  }

  // ONLY the outcome toast counts. The Find row carries its own live indicator
  // labelled plainly "No matches" while you type, and that is NOT the result of
  // a replace - reading it made a successful Replace All report "no occurrence
  // of X, so nothing changed" while the document had in fact been changed. The
  // toast always names the count or says "No matches to replace".
  static TOAST = /^(Replaced\s+\d+\s+on\s+\d+\s+pages?|No matches to replace)\.?$/i;

  // The editor's outcome toasts ("Replaced 2 on 1 page", "No matches to replace")
  // linger, and a second replace in the same session would read the FIRST one
  // back - reporting 200 replacements when it had made 50. Snapshot the ids on
  // screen before acting, then accept only a status that was not already there.
  async statusWidgets() {
    return (await this.widgets())
      .filter((x) => /^Status$/i.test(String(x.role || '')) || PdfCraftBridge.TOAST.test(String(x.label || '')))
      .map((x) => ({ id: String(x.id), label: String(x.label || '') }));
  }

  // Empty a text field. ctrl+a does NOT select inside the editor's fields - the
  // typed text simply APPENDS. That made replace_text work the first time and
  // silently search for "SpectrumLexAmplify" on the second call in a session.
  // Backspacing once per character is what actually clears it.
  async clearField(labelRe) {
    for (let round = 0; round < 6; round += 1) {
      const f = PdfCraftBridge.pick(await this.widgets(), labelRe, /TextInput/i);
      if (!f) return false;
      const v = String(f.value || '');
      if (!v) return true;
      await this.request('ui.click', { id: f.id });
      await sleep(120);
      await this.request('ui.key', { key: 'End' });
      await sleep(80);
      for (let i = 0; i < v.length; i += 1) await this.request('ui.key', { key: 'Backspace' });
      await sleep(220);
    }
    return false;
  }

  // The docked Advanced Search panel swallows edit.replace: while it is open the
  // Find/Replace row never appears and Escape will not dismiss it. Close it first.
  async closeSearchPanel() {
    const btn = PdfCraftBridge.pick(await this.widgets(), /^close search$/i, /Button/i);
    if (!btn) return false;
    await this.request('ui.click', { id: btn.id });
    await sleep(500);
    return true;
  }

  // There is no ui.focus method; clicking the widget by id is how a field is focused.
  async clickWidget(w) {
    if (!w?.id) return false;
    await this.request('ui.click', { id: w.id });
    return true;
  }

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

        // --- add_text / add_note: verified workflow --------------------------
        // activate tool -> click a screen point on the page -> type -> Post.
        case 'add_text':
        case 'add_note': {
          // Verified sequence: deselect (Escape) so no stray reply "Post" is on
          // screen -> activate tool -> hover+click to open the composer -> type
          // -> click the composer's "Post" (Escape would CANCEL). We confirm the
          // comment is actually selected afterwards and report `committed`
          // honestly - a stronger check than the document's dirty flag.
          const page = Number(params.page) || 1;
          const text = String(params.text ?? '');
          await this.key('Escape'); await sleep(150);
          const pt = await this.posToScreen(page, params.position, params.fx, params.fy, params.rect);
          if (!pt) return { ok: false, tool: tool.name, committed: false, error: (await this.hasDocument()) ? `page ${page} is not visible to place on` : 'no PDF is open — ask the user to open one first' };
          if (!(await this.pointVisible(pt.sx, pt.sy))) {
            return { ok: false, tool: tool.name, committed: false,
              error: 'that spot is off-screen at the current zoom — call set_zoom("fit_page") or scroll, then look again before placing' };
          }
          notify({ phase: 'editing', page, sx: pt.sx, sy: pt.sy });
          // Both add_text and add_note use the free-text composer — it's the one
          // verified-reliable flow (the sticky-note tool has a different,
          // inconsistent flow). Placed in the page margin, it does not cover text.
          const cmd = 'comment.freetext';
          await this.activateTool(cmd); await sleep(SETTLE_MS);
          await this.move({ x: pt.sx, y: pt.sy }); await sleep(80);
          await this.click({ x: pt.sx, y: pt.sy }); await sleep(250);
          const opened = !!(await this.request('ui.state'))?.active?.comment_composer_open;
          if (!opened) return { ok: false, tool: tool.name, error: 'the text composer did not open at that spot — try a different position', committed: false };
          notify({ phase: 'typing', page, sx: pt.sx, sy: pt.sy });
          await this.typeText(text); await sleep(SETTLE_MS);
          let postErr = null;
          try { await this.click({ label: 'Post' }); } catch (e) { postErr = String(e?.message || e); }
          await sleep(250);
          // Verify it landed on the page we were asked for, not merely that
          // something got selected.
          const mark = await this.selectedComment();
          const landed = mark !== null;
          const rightPage = landed && (mark.page == null || mark.page === page);
          const what = tool.name === 'add_note' ? 'note' : 'text';
          return {
            ok: landed && rightPage,
            tool: tool.name,
            committed: landed && rightPage,
            result: !landed ? `could not commit the ${what} (${postErr || 'Post not confirmed'})`
              : rightPage ? `placed ${what} "${text.slice(0, 40)}" on page ${page}`
                : `the ${what} landed on page ${mark.page}, not page ${page} — scroll to the right page first`,
          };
        }

        // --- VISION placement: the model points at the screenshot --------------
        // (fx, fy) is a fraction of the editor IMAGE the model saw; map it to a
        // screen point via the window size and run the verified text composite.
        case 'place_text':
        case 'place_note': {
          const text = String(params.text ?? '');
          const win = await this.windowDims();
          if (!win) return { ok: false, tool: tool.name, error: 'cannot read editor size' };
          const sx = clamp01(params.fx) * win.width, sy = clamp01(params.fy) * win.height;
          notify({ phase: 'editing', sx, sy });
          await this.key('Escape'); await sleep(150);
          await this.activateTool('comment.freetext'); await sleep(SETTLE_MS);
          await this.move({ x: sx, y: sy }); await sleep(80);
          await this.click({ x: sx, y: sy }); await sleep(250);
          const opened = !!(await this.request('ui.state'))?.active?.comment_composer_open;
          if (!opened) return { ok: false, tool: tool.name, committed: false, error: 'the text composer did not open there — point at a clear empty area of the page' };
          notify({ phase: 'typing', sx, sy });
          await this.typeText(text); await sleep(SETTLE_MS);
          let postErr = null; try { await this.click({ label: 'Post' }); } catch (e) { postErr = String(e?.message || e); }
          await sleep(250);
          const landed = (await this.selectedComment()) !== null;
          return { ok: landed, tool: tool.name, committed: landed, result: landed ? `placed "${text.slice(0, 40)}"` : `could not commit (${postErr || 'Post not confirmed'})` };
        }
        case 'highlight_area':
        case 'strike_area':
        case 'redact_area': {
          const win = await this.windowDims();
          if (!win) return { ok: false, tool: tool.name, error: 'cannot read editor size' };
          const from = { x: clamp01(params.fx1) * win.width, y: clamp01(params.fy1) * win.height };
          const to = { x: clamp01(params.fx2) * win.width, y: clamp01(params.fy2) * win.height };
          notify({ phase: 'editing', sx: from.x, sy: from.y });
          const cmd = tool.name === 'highlight_area' ? 'comment.highlight' : tool.name === 'strike_area' ? 'comment.strikeout' : 'redact.mark';
          await this.key('Escape'); await sleep(120);
          await this.activateTool(cmd); await sleep(SETTLE_MS);
          let err = null; try { await this.request('ui.drag', { from, to, steps: 24 }); } catch (e) { err = String(e?.message || e); }
          await sleep(450);
          const landed = (await this.selectedComment()) !== null;
          return { ok: landed, tool: tool.name, committed: landed, result: landed ? `${tool.name} applied` : `no text was selected there (${err || 'the box caught no words — point at the exact line'})` };
        }

        // --- highlight / strike / redact a region (verified via ui.drag) -----
        // Text selection needs the glyphs to be hittable, so bump to actual size
        // when zoomed out, then drag across a band on the page.
        case 'highlight_region':
        case 'strike_region':
        case 'redact_region': {
          const page = Number(params.page) || 1;
          let st = await this.request('ui.state');
          if ((st?.active?.zoom_percent || 0) < 60) { await this.activateTool('view.zoom.actual_size'); await sleep(500); }
          await this.request('ui.set', { key: 'page', value: String(page) }).catch(() => {});
          await sleep(200);
          const rect = await this.pageRect(page);
          if (!rect) return { ok: false, tool: tool.name, error: `page ${page} not visible` };
          const b = bandFor(params); // {fx1,fy1,fx2,fy2}
          const from = { x: rect.x + b.fx1 * rect.w, y: rect.y + b.fy1 * rect.h };
          const to = { x: rect.x + b.fx2 * rect.w, y: rect.y + b.fy2 * rect.h };
          notify({ phase: 'editing', page, sx: from.x, sy: from.y });
          const cmd = tool.name === 'highlight_region' ? 'comment.highlight'
            : tool.name === 'strike_region' ? 'comment.strikeout' : 'redact.mark';
          await this.key('Escape'); await sleep(120);
          await this.activateTool(cmd); await sleep(SETTLE_MS);
          let err = null; try { await this.request('ui.drag', { from, to, steps: 24 }); } catch (e) { err = String(e?.message || e); }
          await sleep(450);
          const ok = (await this.selectedComment()) !== null;
          return { ok, tool: tool.name, committed: ok, result: ok ? `${tool.name} applied on page ${page}` : `no text was selected (${err || 'the band caught no words — give an exact box instead'})` };
        }

        // --- page operations (act on the current page) -----------------------
        case 'rotate_page':
        case 'delete_page':
        case 'insert_blank_page': {
          if (params.page) await this.request('ui.set', { key: 'page', value: String(params.page) }).catch(() => {});
          notify({ phase: 'editing', page: params.page });
          const stBefore = await this.request('ui.state');
          const before = stBefore?.documents?.[0]?.pages ?? null;
          const cmdId = tool.name === 'rotate_page' ? 'page.rotate'
            : tool.name === 'delete_page' ? 'page.delete' : 'page.insert_blank';
          await this.activateTool(cmdId); await sleep(400);
          // page.delete raises "Delete page?" — answer it or nothing happens.
          const confirmed = await this.confirmDialog();
          await sleep(450);
          const after = (await this.request('ui.state'))?.documents?.[0]?.pages ?? null;
          let ok = true;
          if (tool.name === 'delete_page') ok = before != null && after != null && after < before;
          else if (tool.name === 'insert_blank_page') ok = before != null && after != null && after > before;
          return {
            ok, tool: tool.name, committed: ok, confirmed,
            result: ok ? `${tool.name} applied (pages ${before} → ${after})`
              : `${tool.name} did not take effect (pages ${before} → ${after})`,
          };
        }

        case 'save_document': {
          const before = await this.request('ui.state');
          if (!(before?.documents || []).length) return { ok: false, tool: tool.name, error: 'no PDF is open' };
          notify({ phase: 'editing' });
          await this.key('Escape'); await sleep(150);
          await this.activateTool('file.save'); await sleep(1200);
          const after = await this.request('ui.state');
          const stillDirty = !!after?.documents?.[0]?.dirty;
          return {
            ok: !stillDirty, tool: tool.name, committed: !stillDirty,
            result: stillDirty ? 'the document still has unsaved changes — the browser may be waiting for a save location'
              : 'saved — the browser downloads the updated PDF',
          };
        }
        case 'export': {
          const fmt = (params.format || 'pdf').toLowerCase();
          const map = { pdf: 'file.save_as', docx: 'export.docx', text: 'export.text', html: 'export.html', image: 'export.image' };
          await this.activateTool(map[fmt] || map.pdf);
          return { ok: true, tool: tool.name, result: `export ${fmt} started` };
        }

        // --- view control (zoom BEFORE marking text; scroll to reach content) -
        case 'set_zoom': {
          const level = String(params.level || 'actual').toLowerCase();
          const map = {
            actual: 'view.zoom.actual_size', '100': 'view.zoom.actual_size',
            fit_width: 'view.zoom.fit_width', width: 'view.zoom.fit_width',
            fit_page: 'view.zoom.page_level', page: 'view.zoom.page_level',
            in: 'view.zoom.in', out: 'view.zoom.out',
          };
          const id = map[level];
          if (!id) return { ok: false, tool: tool.name, error: `level must be one of: ${Object.keys(map).join(', ')}` };
          await this.activateTool(id); await sleep(650);
          const z = (await this.request('ui.state'))?.active?.zoom_percent;
          return { ok: true, tool: tool.name, result: `zoom is now ${Math.round(z || 0)}% — take a fresh look before pointing at anything` };
        }
        case 'scroll': {
          const dir = String(params.direction || 'down').toLowerCase();
          const amount = Math.max(1, Math.min(10, Number(params.amount) || 3));
          const win = await this.windowDims();
          const at = { x: (win?.width || 600) / 2, y: (win?.height || 700) / 2 };
          const dy = (dir === 'up' ? 1 : -1) * 120 * amount;
          const dx = dir === 'left' ? 120 * amount : dir === 'right' ? -120 * amount : 0;
          await this.request('ui.wheel', { ...at, x: dx || at.x, y: dir === 'up' || dir === 'down' ? dy : at.y });
          await sleep(400);
          const st = await this.request('ui.state');
          return { ok: true, tool: tool.name, result: `scrolled ${dir}; now on page ${st?.active?.page} — take a fresh look` };
        }

        // --- UNIVERSAL ACCESS: any of the editor's ~234 commands -------------
        // Replace text that is ALREADY in the PDF - rename a party, correct a
        // date, fix a typo. The editor has no parameterised replace command, so
        // this drives its own Find/Replace row, which needs no screenshot.
        //
        // Verified live against the real editor: open edit.replace, click the
        // "Find text" field, type, click "Replace with:", type, click
        // "Replace All", then confirm the document actually went dirty.
        case 'replace_text': {
          const find = String(params.find || '');
          const to = String(params.replace ?? '');
          if (!find) return { ok: false, tool: tool.name, error: 'give the exact text to replace' };
          if (!(await this.hasDocument())) {
            return { ok: false, tool: tool.name, error: 'no PDF is open - ask the user to open one first' };
          }
          notify({ phase: 'editing' });
          // A document already dirty from earlier edits cannot tell us whether
          // THIS replacement landed, so remember the starting point.
          const wasDirty = !!(await this.request('ui.state'))?.documents?.[0]?.dirty;
          await this.key('Escape'); await sleep(150);
          await this.closeSearchPanel();
          await this.request('ui.command', { id: 'edit.replace' });
          await sleep(700);

          let w = await this.widgets();
          let findField = PdfCraftBridge.pick(w, /^find text$/i, /TextInput/i);
          let replField = PdfCraftBridge.pick(w, /^replace with/i, /TextInput/i);
          if (!findField || !replField) {
            // Something else was holding the panel; close it and try once more.
            await this.closeSearchPanel();
            await this.request('ui.command', { id: 'edit.replace' });
            await sleep(800);
            w = await this.widgets();
            findField = PdfCraftBridge.pick(w, /^find text$/i, /TextInput/i);
            replField = PdfCraftBridge.pick(w, /^replace with/i, /TextInput/i);
          }
          if (!findField || !replField) {
            await this.key('Escape');
            return { ok: false, tool: tool.name, error:
              'the editor\'s Replace box did not open, so NOTHING was changed. Tell the user to use Edit > Replace in the toolbar.' };
          }
          // Both boxes keep what a previous replace left behind, and typing
          // appends, so clear them or the search term becomes nonsense.
          if (!(await this.clearField(/^find text$/i)) || !(await this.clearField(/^replace with/i))) {
            await this.key('Escape');
            return { ok: false, tool: tool.name, error:
              'could not clear the Replace box, so nothing was changed.' };
          }
          findField = PdfCraftBridge.pick(await this.widgets(), /^find text$/i, /TextInput/i);
          replField = PdfCraftBridge.pick(await this.widgets(), /^replace with/i, /TextInput/i);
          await this.clickWidget(findField); await sleep(180);
          await this.request('ui.type', { text: find }); await sleep(300);
          await this.clickWidget(replField); await sleep(180);
          await this.request('ui.type', { text: to }); await sleep(300);
          // Confirm the box really holds what we meant to search for.
          const typed = PdfCraftBridge.pick(await this.widgets(), /^find text$/i, /TextInput/i)?.value;
          if (typeof typed === 'string' && typed !== find) {
            await this.key('Escape');
            return { ok: false, tool: tool.name, error:
              `the Find box ended up holding "${typed}" instead of "${find}", so nothing was changed. Try once more.` };
          }

          w = await this.widgets();
          const btn = PdfCraftBridge.pick(w, /^replace all$/i, /Button/i);
          if (!btn || btn.enabled === false) {
            await this.key('Escape');
            return { ok: false, tool: tool.name, error: 'the Replace All button was not available, so nothing was changed.' };
          }
          // Remember which outcome toasts are already showing, so a leftover from
          // an earlier replace cannot be mistaken for this one's result.
          // id -> label, NOT a set of ids. The editor reuses one status widget and only
          // swaps its text, so an id that was already there is not evidence of a stale
          // toast - matching on the id alone threw the real verdict away and left the
          // model with 'confirm on the page', which sent it hunting for somewhere to
          // put a label. A toast counts when its TEXT is new for that widget.
          const priorStatus = new Map((await this.statusWidgets()).map((x) => [x.id, x.label]));
          await this.clickWidget(btn);
          // The editor announces the outcome itself in a Status widget -
          // "Replaced 2 on 1 page" or "No matches to replace". That is the
          // authoritative answer and it carries an exact count, so prefer it
          // over the document's dirty flag (which cannot tell this replacement
          // apart from edits the user already made). Read it while the toast
          // is still on screen.
          let verdict = null;
          // A 50-page replace takes a few seconds, so wait longer than a short doc needs.
          for (let i = 0; i < 40 && !verdict; i += 1) {
            await sleep(300);
            const fresh = (await this.statusWidgets())
              .filter((x) => PdfCraftBridge.TOAST.test(x.label) && priorStatus.get(x.id) !== x.label);
            if (fresh.length) verdict = fresh[0].label;
          }
          const nowDirty = !!(await this.request('ui.state'))?.documents?.[0]?.dirty;
          await this.key('Escape'); await sleep(120);

          if (verdict && /no match/i.test(verdict)) {
            return { ok: false, tool: tool.name, committed: false,
              error: `the editor found no occurrence of "${find}", so nothing changed. Check the exact spelling and letter case with the user.` };
          }
          const n = verdict && verdict.match(/replaced\s+(\d+)/i);
          if (n) {
            return { ok: true, tool: tool.name, committed: true, replacements: Number(n[1]),
              result: `${verdict} - "${find}" is now "${to}".` };
          }
          // No status seen (the toast may have passed). Fall back to the dirty
          // flag, and only claim success when it actually moved.
          if (!wasDirty && !nowDirty) {
            return { ok: false, tool: tool.name, committed: false,
              error: `no occurrence of "${find}" was found, so nothing changed. Check the exact spelling with the user.` };
          }
          return { ok: true, tool: tool.name, committed: !wasDirty && nowDirty,
            result: `ran Replace All for "${find}" -> "${to}". Confirm on the page that the wording changed.` };
        }
        case 'find_command': {
          const q = String(params.query || '').toLowerCase();
          const all = (await this.commands())?.commands || [];
          const hits = all
            .filter((c) => !q || `${c.id} ${c.label}`.toLowerCase().includes(q))
            .slice(0, 40)
            .map((c) => ({ id: c.id, label: c.label, enabled: c.enabled, menu: c.menu }));
          return { ok: true, tool: tool.name, result: { matches: hits.length, commands: hits } };
        }
        case 'run_command': {
          const id = String(params.id || '');
          if (!id) return { ok: false, tool: tool.name, error: 'give a command id (use find_command)' };
          notify({ phase: 'editing' });
          await this.key('Escape'); await sleep(120);
          const before = (await this.request('ui.state'))?.documents?.[0]?.pages ?? null;
          let runErr = null;
          try { await this.activateTool(id); } catch (e) { runErr = String(e?.message || e); }
          await sleep(450);
          // Many commands open a dialog. Auto-confirm a plain yes/no; otherwise
          // report that it needs the user rather than pretending it finished.
          let confirmed = false;
          if (params.confirm !== false) confirmed = await this.confirmDialog();
          await sleep(250);
          const dlg = await this.dialogInfo();
          const stillOpen = dlg.open;
          const buttons = dlg.buttons;
          const after = (await this.request('ui.state'))?.documents?.[0]?.pages ?? null;
          return {
            ok: !runErr,
            tool: tool.name,
            result: runErr ? `could not run ${id}: ${runErr}`
              : stillOpen ? `ran ${id}; a dialog is open and needs input (buttons: ${buttons.join(', ')})`
                : `ran ${id}${confirmed ? ' and confirmed its dialog' : ''}${before !== after ? ` (pages ${before} → ${after})` : ''}`,
            dialog_open: stillOpen, dialog_buttons: buttons, confirmed, pages_before: before, pages_after: after,
          };
        }
        // One tool for every markup type the editor offers.
        case 'annotate': {
          const kind = String(params.kind || '').toLowerCase();
          const cmd = ANNOTATE_KIND[kind];
          if (!cmd) {
            const why = MANUAL_KINDS[kind];
            return {
              ok: false, tool: tool.name, committed: false,
              error: why
                ? `"${kind}" cannot be placed automatically — ${why}. Tell the user to use the toolbar for that, or pick another kind.`
                : `unknown kind "${kind}". Use one of: ${Object.keys(ANNOTATE_KIND).join(', ')}`,
            };
          }
          const win = await this.windowDims();
          if (!win) return { ok: false, tool: tool.name, error: 'cannot read editor size' };
          await this.key('Escape'); await sleep(140);
          await this.activateTool(cmd); await sleep(SETTLE_MS);
          const isPoint = POINT_KINDS.has(kind);
          let err = null;
          if (isPoint) {
            const sx = clamp01(params.fx) * win.width, sy = clamp01(params.fy) * win.height;
            notify({ phase: 'editing', sx, sy });
            await this.move({ x: sx, y: sy }); await sleep(80);
            await this.click({ x: sx, y: sy }); await sleep(300);
            if (params.text) {
              const opened = !!(await this.request('ui.state'))?.active?.comment_composer_open;
              if (opened) {
                notify({ phase: 'typing', sx, sy });
                await this.typeText(params.text); await sleep(SETTLE_MS);
                try { await this.click({ label: 'Post' }); } catch (e) { err = String(e?.message || e); }
              }
            }
          } else {
            const from = { x: clamp01(params.fx1) * win.width, y: clamp01(params.fy1) * win.height };
            const to = { x: clamp01(params.fx2) * win.width, y: clamp01(params.fy2) * win.height };
            notify({ phase: 'editing', sx: from.x, sy: from.y });
            try { await this.request('ui.drag', { from, to, steps: 24 }); } catch (e) { err = String(e?.message || e); }
          }
          await sleep(450);
          const landed = (await this.selectedComment()) !== null;
          return { ok: landed, tool: tool.name, committed: landed, result: landed ? `${kind} annotation added` : `the ${kind} did not land (${err || 'nothing under that point/box'})` };
        }

        // --- low-level escape hatches ----------------------------------------
        case 'activate_tool':
          await this.activateTool(params.id || params.label);
          return { ok: true, tool: tool.name, result: `activated ${params.id || params.label}` };
        case 'click_pos': {
          const page = Number(params.page) || 1;
          const pt = await this.posToScreen(page, params.position, params.fx, params.fy, params.rect);
          if (!pt) return { ok: false, tool: tool.name, error: `page ${page} not visible` };
          notify({ phase: 'editing', page, sx: pt.sx, sy: pt.sy });
          await this.click({ x: pt.sx, y: pt.sy });
          return { ok: true, tool: tool.name, result: `clicked ${params.position || 'point'} on page ${page}` };
        }
        case 'click_widget':
          await this.click({ label: params.label });
          return { ok: true, tool: tool.name, result: `clicked ${params.label}` };
        case 'type_text':
          notify({ phase: 'typing' });
          await this.typeText(params.text);
          return { ok: true, tool: tool.name, result: `typed ${JSON.stringify(String(params.text).slice(0, 40))}` };
        case 'press_key':
          await this.key(params.key);
          return { ok: true, tool: tool.name, result: `pressed ${params.key}` };

        default:
          return { ok: false, tool: tool.name, error: `no executor for ${tool.name}` };
      }
    } catch (e) {
      return { ok: false, tool: tool.name, error: String(e?.message || e) };
    }
  }

  async openUrl(url) { return this.execute('file.open', { url }); }
}

// Keep observations small so the agent's context stays lean. The real control
// API shape: state.active.{page, pages_on_screen}, state.documents[0].{name,pages}.
function summariseState(st) {
  const a = st?.active || {};
  const docs = st?.documents || [];
  // Nothing open: the editor sits on its Home screen. Say so plainly so the
  // agent asks the user to open a PDF instead of trying to edit nothing.
  if (!docs.length || st?.home) {
    return {
      no_document_open: true,
      note: 'No PDF is open — the editor is on its Home screen. Ask the user to open a PDF with the "Open PDF" button above the editor. Do not attempt any edit until one is open.',
    };
  }
  const doc = docs.find((d) => d.active) || docs[0] || {};
  const visible = (a.pages_on_screen || []).map((p) => p.page);
  return {
    pages: doc.pages ?? null,
    current_page: a.page ?? null,
    visible_pages: visible,
    document: doc.name ?? null,
    dirty: !!doc.dirty,
    // Tell the agent it places by named position, not PDF coordinates.
    placement: 'Use add_text/add_note with position: top-left|top-center|top-right|center|bottom-left|bottom-center|bottom-right (or fx,fy 0..1).',
  };
}

// Downscale a data-URL image to at most `maxDim` on its long edge and re-encode
// as JPEG. Returns null if it cannot (then the caller keeps the original).
async function shrinkDataUrl(dataUrl, maxDim = 1100, quality = 0.72) {
  try {
    if (typeof document === 'undefined' || !dataUrl.startsWith('data:image')) return null;
    const img = await new Promise((resolve, reject) => {
      const i = new Image();
      i.onload = () => resolve(i);
      i.onerror = reject;
      i.src = dataUrl;
    });
    const w = img.naturalWidth || img.width, h = img.naturalHeight || img.height;
    if (!w || !h) return null;
    const scale = Math.min(1, maxDim / Math.max(w, h));
    if (scale >= 1 && dataUrl.length < 400000) return null; // already small enough
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(w * scale); canvas.height = Math.round(h * scale);
    const ctx = canvas.getContext('2d');
    if (!ctx) return null;
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL('image/jpeg', quality);
  } catch { return null; }
}

const clamp01 = (n) => Math.max(0, Math.min(1, Number(n) || 0));

// Markup kinds, VERIFIED against the live editor. Callout is drawn as a box
// (not clicked). cloud/polygon/polyline/ink/stamp need multi-point drawing or a
// picker, which this composite cannot drive — they are listed separately so the
// agent gets a useful message instead of a silent no-op.
const ANNOTATE_KIND = {
  // dragged across a box / text span
  highlight: 'comment.highlight', underline: 'comment.underline', strikeout: 'comment.strikeout',
  squiggly: 'comment.squiggly', freehand_highlight: 'comment.freehand_highlight',
  box: 'comment.square', rectangle: 'comment.square', circle: 'comment.circle', oval: 'comment.circle',
  arrow: 'comment.arrow', line: 'comment.line', callout: 'comment.callout',
  // placed with a single click
  note: 'comment.note', textbox: 'comment.freetext',
};
// Kinds placed with a single click (the rest are dragged).
const POINT_KINDS = new Set(['note', 'textbox']);
// Known but not drivable by a single click/drag.
const MANUAL_KINDS = {
  cloud: 'a cloud is drawn point-by-point', polygon: 'a polygon is drawn point-by-point',
  polyline: 'connected lines are drawn point-by-point', ink: 'freehand drawing needs a hand-drawn stroke',
  draw: 'freehand drawing needs a hand-drawn stroke', stamp: 'a stamp must be picked from the stamp palette first',
  caret: 'insert-text markup must be placed on a text caret by hand',
  text_replace: 'replace-text markup must be placed on selected text by hand',
};

// A horizontal band (fractions of the page) to drag a highlight/strike/redact
// across, from a named position or explicit fx1,fy1,fx2,fy2.
function bandFor(params) {
  if (['fx1', 'fy1', 'fx2', 'fy2'].every((k) => typeof params[k] === 'number')) {
    return { fx1: params.fx1, fy1: params.fy1, fx2: params.fx2, fy2: params.fy2 };
  }
  const POS = {
    heading: [0.10, 0.078, 0.62, 0.078], 'top-line': [0.10, 0.078, 0.9, 0.078],
    top: [0.10, 0.12, 0.9, 0.12], center: [0.10, 0.5, 0.9, 0.5], bottom: [0.10, 0.9, 0.9, 0.9],
  };
  const f = POS[params.position] || POS.heading;
  return { fx1: f[0], fy1: f[1], fx2: f[2], fy2: f[3] };
}
function trimWidgets(r) {
  const w = r?.widgets || r?.result?.widgets || [];
  return { count: r?.count ?? w.length, widgets: w.slice(0, 40).map((x) => ({ label: x.label || x.name, role: x.role, id: x.id, key: x.key })) };
}

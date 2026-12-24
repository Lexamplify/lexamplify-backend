// Talks to the LexAmplify PDF (PdfCraft) WASM editor through its page command
// API (`window.pdfcraft`, craft-web-api), which the build installs when the page
// is loaded with `?control`. The editor runs in a same-origin iframe, so the
// parent reaches `iframe.contentWindow.pdfcraft.*` directly.
//
// The control API is promise-based:
//   pdfcraft.request(method, params)   low-level: send a control method, await reply
//   pdfcraft.execute(command, params)  run a UI registry command (ui.command)
//   pdfcraft.commands()                list available commands (ui.commands)
//   pdfcraft.docInspect()              document state (ui.state)
//   pdfcraft.uiInspect()               accessibility/UI tree (ui.inspect)
//   pdfcraft.screenshot()              a PNG data URL of the canvas
//
// This mirrors WordCraftBridge's shape so the unified editor shell can treat the
// two editors through one interface.

export class PdfCraftBridge {
  constructor(iframe) { this.iframe = iframe; }

  get api() {
    try { return this.iframe?.contentWindow?.pdfcraft || null; } catch { return null; }
  }

  // Ready once the control API object is installed on the iframe window.
  isReady() {
    const a = this.api;
    return !!(a && typeof a.execute === 'function' && typeof a.request === 'function');
  }

  // Resolve once the control API is installed and answering. We additionally
  // probe commands() so we don't report ready before the app's control channel
  // is actually serving (the object can appear a frame before it responds).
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

  // Run a UI command by id (see commands() for the vocabulary). Returns the
  // control reply; swallows errors so a missing command never breaks the host.
  async execute(command, params = {}) {
    const a = this.api;
    if (!a) return null;
    try { return await a.execute(command, params); } catch (e) { console.warn('pdfcraft.execute', command, e); return null; }
  }

  async request(method, params = {}) {
    const a = this.api;
    if (!a) return null;
    try { return await a.request(method, params); } catch (e) { console.warn('pdfcraft.request', method, e); return null; }
  }

  async commands() { try { return await this.api?.commands(); } catch { return null; } }
  async docInspect() { try { return await this.api?.docInspect(); } catch { return null; } }
  async uiInspect() { try { return await this.api?.uiInspect(); } catch { return null; } }
  async screenshot() { try { return await this.api?.screenshot(); } catch { return null; } }

  // --- canonical Editor Tool Schema executor --------------------------------
  // Run a canonical tool (see src/agent/editorTools.js) and return a compact
  // observation { ok, tool, result|error }. Destructive-tool gating is the
  // caller's responsibility (the agent panel confirms with the user first).
  async runTool(tool, params = {}) {
    try {
      if (tool.name === 'inspect') return { ok: true, tool: tool.name, result: await this.docInspect() };
      if (tool.name === 'list_commands') return { ok: true, tool: tool.name, result: await this.commands() };
      // `export` maps the requested format to a concrete command id.
      let command = tool.command;
      let callParams = params;
      if (tool.name === 'export') {
        const fmt = (params.format || 'pdf').toLowerCase();
        command = tool.command[fmt] || tool.command.pdf;
        callParams = {};
      }
      const result = await this.execute(command, callParams);
      return { ok: true, tool: tool.name, command, result };
    } catch (e) {
      return { ok: false, tool: tool.name, error: String(e && e.message ? e.message : e) };
    }
  }

  // --- high-level document actions ------------------------------------------
  // Open a PDF already addressable by URL (same-origin or CORS-enabled). The
  // build's `?file=` param opens a document at load; once running, we ask the UI
  // to open by URL through its command channel.
  async openUrl(url) { return this.execute('file.open', { url }); }

  // Save/export the current document to bytes. The exact command id is taken
  // from commands() at runtime by the shell; this is a sensible default.
  async exportPdf() { return this.execute('file.export', { format: 'pdf' }); }
}

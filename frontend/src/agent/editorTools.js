// The LexAmplify Editor Tool Schema (v2) — the vocabulary the in-document agent
// uses to OPERATE the PDF editor through its native automation API (click, type,
// drag, activate tool), executed in the browser by PdfCraftBridge.runTool().
//
// v1 only *activated* tools (which placed nothing). v2 drives the editor the way
// a person does: activate a tool, click on the page at a document coordinate,
// type, press keys — and inspect/screenshot to see the result. Coordinates are in
// DOCUMENT space (PDF points, origin top-left) on a given 1-based `page`; the
// agent learns the page size from `inspect`.
//
// `destructive: true` tools change the document and are approval-gated in the UI.

export const EDITOR_TOOLS = [
  // ---- see -----------------------------------------------------------------
  {
    name: 'inspect',
    description: 'Read document state: page count, current page, page size (PDF points), selection, form fields. Call FIRST to orient and to learn page dimensions before clicking.',
    destructive: false,
    params: {},
  },
  {
    name: 'inspect_ui',
    description: 'List the editor\'s visible tools/buttons/panels (optionally filter with `query`). Use to discover a tool\'s exact name before activating it.',
    destructive: false,
    params: { query: 'string?' },
  },
  {
    name: 'screenshot',
    description: 'Capture the current editor view (to visually confirm a change landed).',
    destructive: false,
    params: {},
  },
  {
    name: 'go_to_page',
    description: 'Scroll the editor to a 1-based page number.',
    destructive: false,
    params: { page: 'number' },
  },

  // ---- real edits (verified: activate tool -> click -> type -> Post) -------
  {
    name: 'add_text',
    description: 'Add a VISIBLE text box on `page`. IMPORTANT: a text box covers whatever is under it, so place it in whitespace — prefer position "top-margin" (above the content) or "bottom-margin" (below it). Only use a body position (center, etc.) if the user explicitly wants it there. Positions: top-margin, top-margin-right, bottom-margin, bottom-margin-right, top-left, top-center, top-right, center, bottom-left, bottom-center, bottom-right; or fractions fx,fy (0..1).',
    destructive: true,
    params: { page: 'number', position: 'string (default top-margin)', text: 'string', fx: 'number?', fy: 'number?' },
  },
  {
    name: 'add_note',
    description: 'Add a sticky NOTE on `page` — a small pin/icon that does NOT cover the page text. PREFER THIS for marks, labels, author tags, review remarks and anything that should not obscure content. Same positions as add_text.',
    destructive: true,
    params: { page: 'number', position: 'string', text: 'string', fx: 'number?', fy: 'number?' },
  },
  {
    name: 'highlight_region',
    description: 'Highlight a band of text on `page`. Use position: heading (the top title), top-line, top, center, bottom — or precise fractions fx1,fy1,fx2,fy2 (0..1). Works for "highlight the heading/top line"; it selects whatever text sits under that band.',
    destructive: false,
    params: { page: 'number', position: 'string (heading|top-line|top|center|bottom)', fx1: 'number?', fy1: 'number?', fx2: 'number?', fy2: 'number?' },
  },
  {
    name: 'strike_region',
    description: 'Strike through a band of text on `page` (same positioning as highlight_region).',
    destructive: false,
    params: { page: 'number', position: 'string', fx1: 'number?', fy1: 'number?', fx2: 'number?', fy2: 'number?' },
  },
  {
    name: 'redact_region',
    description: 'Mark a band of text on `page` for redaction (same positioning as highlight_region). Does not burn in.',
    destructive: false,
    params: { page: 'number', position: 'string', fx1: 'number?', fy1: 'number?', fx2: 'number?', fy2: 'number?' },
  },
  {
    name: 'rotate_page',
    description: 'Rotate the current page 90 degrees clockwise.',
    destructive: true,
    params: {},
  },
  {
    name: 'delete_page',
    description: 'Delete the current page.',
    destructive: true,
    params: {},
  },
  {
    name: 'insert_blank_page',
    description: 'Insert a blank page after the current page.',
    destructive: true,
    params: {},
  },
  {
    name: 'export',
    description: 'Export/save the document. format one of: pdf, docx, text, html, image.',
    destructive: false,
    params: { format: 'string' },
  },

  // ---- low-level escape hatches (improvise when a composite doesn\'t fit) ---
  {
    name: 'activate_tool',
    description: 'Activate an editor tool/command by its id (from inspect_ui / list_commands), e.g. "comment.freetext", "page.rotate".',
    destructive: false,
    params: { id: 'string' },
  },
  {
    name: 'click_pos',
    description: 'Click on `page` at a named position or fractions fx,fy (0..1). Use after activate_tool to improvise.',
    destructive: false,
    params: { page: 'number', position: 'string?', fx: 'number?', fy: 'number?' },
  },
  {
    name: 'click_widget',
    description: 'Click an on-screen button/widget by its visible label, e.g. "Post", "Cancel".',
    destructive: false,
    params: { label: 'string' },
  },
  {
    name: 'type_text',
    description: 'Type text into the currently active field/annotation.',
    destructive: false,
    params: { text: 'string' },
  },
  {
    name: 'press_key',
    description: 'Press a key: Escape, Enter, Tab, Backspace, Delete, ArrowLeft/Right/Up/Down.',
    destructive: false,
    params: { key: 'string' },
  },
  {
    name: 'list_commands',
    description: 'List every command id the editor exposes (fallback discovery).',
    destructive: false,
    params: {},
  },
];

export const DESTRUCTIVE = new Set(EDITOR_TOOLS.filter((t) => t.destructive).map((t) => t.name));

export function toolByName(name) {
  return EDITOR_TOOLS.find((t) => t.name === name) || null;
}

export function toolDefs() {
  return EDITOR_TOOLS.map((t) => ({
    name: t.name,
    description: t.description + (t.destructive ? ' (Destructive: requires user approval.)' : ''),
    parameters: t.params,
  }));
}

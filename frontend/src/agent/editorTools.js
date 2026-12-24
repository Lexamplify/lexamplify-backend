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

  // ---- real edits (composites: activate tool -> act -> commit) -------------
  {
    name: 'add_text',
    description: 'Add a free-text box with `text` at document point (x, y) on `page`. x,y are PDF points from the page\'s top-left; read the page size from inspect first.',
    destructive: true,
    params: { page: 'number', x: 'number', y: 'number', text: 'string' },
  },
  {
    name: 'add_note',
    description: 'Add a sticky note containing `text` at document point (x, y) on `page`.',
    destructive: true,
    params: { page: 'number', x: 'number', y: 'number', text: 'string' },
  },
  {
    name: 'highlight_box',
    description: 'Highlight the rectangular region from (x1,y1) to (x2,y2) in document points on `page`.',
    destructive: false,
    params: { page: 'number', x1: 'number', y1: 'number', x2: 'number', y2: 'number' },
  },
  {
    name: 'strike_box',
    description: 'Strike through the rectangular region (x1,y1)-(x2,y2) in document points on `page`.',
    destructive: false,
    params: { page: 'number', x1: 'number', y1: 'number', x2: 'number', y2: 'number' },
  },
  {
    name: 'redact_box',
    description: 'Mark the rectangular region (x1,y1)-(x2,y2) on `page` for redaction (does not burn in yet).',
    destructive: false,
    params: { page: 'number', x1: 'number', y1: 'number', x2: 'number', y2: 'number' },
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
    name: 'click_at',
    description: 'Click at document point (x, y) on `page` (PDF points from top-left).',
    destructive: false,
    params: { page: 'number', x: 'number', y: 'number' },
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

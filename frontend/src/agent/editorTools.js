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
    description: 'Show page n. This is also how you READ a page you are not on: call it, then look at the next image you receive - it will be that page. Never use an annotation tool to read.',
    destructive: false,
    params: { page: 'number' },
  },

  // ---- VISION edits: you SEE the page, point at it by image fraction -------
  {
    name: 'place_text',
    description: 'Place a text label on the page. OMIT fx and fy: the app measures the page and puts the label in real blank space, which is more accurate than reading the image. Only pass fx,fy (fractions 0..1 of the image you were shown) when the user named a specific place, and the app will still move it if that place is on top of text.',
    destructive: true,
    params: { text: 'string', fx: 'number? (only if the user named a place)', fy: 'number? (only if the user named a place)' },
  },
  {
    name: 'place_note',
    description: 'Same as place_text, for a review note. Omit fx,fy and the app finds blank space itself.',
    destructive: true,
    params: { text: 'string', fx: 'number?', fy: 'number?' },
  },
  {
    name: 'highlight_area',
    description: 'Highlight the exact text you SEE: give its bounding box in image fractions (fx1,fy1)=top-left to (fx2,fy2)=bottom-right. Keep fy1≈fy2 (one line) and span the words left-to-right. Use for "highlight <words>" when you can see them.',
    destructive: false,
    params: { fx1: 'number', fy1: 'number', fx2: 'number', fy2: 'number' },
  },
  {
    name: 'strike_area',
    description: 'Strike through the text in the image box (fx1,fy1)-(fx2,fy2), fractions 0..1.',
    destructive: false,
    params: { fx1: 'number', fy1: 'number', fx2: 'number', fy2: 'number' },
  },
  {
    name: 'redact_area',
    description: 'Mark for redaction the text in the image box (fx1,fy1)-(fx2,fy2), fractions 0..1.',
    destructive: false,
    params: { fx1: 'number', fy1: 'number', fx2: 'number', fy2: 'number' },
  },

  {
    name: 'save_document',
    description: 'Save the document with the edits applied. The browser downloads the updated PDF. Use when the user says save / download / "I am done".',
    destructive: false,
    params: {},
  },

  // ---- view control --------------------------------------------------------
  {
    name: 'set_zoom',
    description: 'Change the zoom: actual (100%), fit_width, fit_page, in, out. IMPORTANT: marking text (highlight/underline/strikeout/squiggly) only works when the text is large enough — if the view is zoomed out, call set_zoom("actual") FIRST, then look at the NEW image before pointing at words. Your old coordinates are invalid after zooming.',
    destructive: false,
    params: { level: 'string (actual|fit_width|fit_page|in|out)' },
  },
  {
    name: 'scroll',
    description: 'Scroll the page view: direction up|down|left|right, amount 1-10. Use when zoomed in and the part you need is off-screen. Your old coordinates are invalid after scrolling — look again.',
    destructive: false,
    params: { direction: 'string', amount: 'number?' },
  },

  // ---- UNIVERSAL ACCESS to every editor capability -------------------------
  {
    name: 'find_command',
    description: 'Search ALL ~234 editor commands by keyword and get their ids, labels and whether they can run now. Use this FIRST for anything not covered by a dedicated tool — watermark, header/footer, bates numbering, crop, split, extract, duplicate, reverse, compress, optimize, protect/password, sanitize, remove hidden info, sign/certify, validate signatures, OCR, compare files, accessibility, bookmarks, links, attachments, measure, forms, print, page boxes, backgrounds, PDF/A, and more.',
    destructive: false,
    params: { query: 'string (e.g. "watermark", "password", "crop", "bates", "sign")' },
  },
  {
    name: 'run_command',
    description: 'Run ANY editor command by its id (from find_command). This gives you the editor\'s full capability set. If the command opens a dialog needing input, the result says so and lists its buttons — then tell the user what to fill in, or drive it with click_widget/type_text/press_key.',
    destructive: true,
    params: { id: 'string (command id, e.g. "edit.watermark", "page.crop", "protect.password")', confirm: 'boolean? (default true: auto-answer a simple yes/no confirm)' },
  },
  {
    name: 'annotate',
    description: 'Add a markup annotation. Dragged kinds (give a box fx1,fy1,fx2,fy2): highlight, underline, strikeout, squiggly, freehand_highlight, box, circle, arrow, line, callout. Clicked kinds (give a point fx,fy and optional text): note, textbox. Text-marking kinds need the text large enough — call set_zoom("actual") first and re-read the view. All coordinates are fractions of the image you were shown.',
    destructive: true,
    params: { kind: 'string', fx1: 'number?', fy1: 'number?', fx2: 'number?', fy2: 'number?', fx: 'number?', fy: 'number?', text: 'string?' },
  },

  // ---- fallback edits (when no image is available) -------------------------
  {
    name: 'add_text',
    description: 'Add a text label on `page`. Omit `position`, `fx`, `fy` and `rect`: the app measures the page and places the label in real blank space, clear of the body text. Pass a position only when the user named one (top-margin, below-content, top-left/center/right, left/center/right); the app still moves it if that place is occupied.',
    destructive: true,
    params: { page: 'number', text: 'string', position: 'string?', fx: 'number?', fy: 'number?', rect: 'number[]?' },
  },
  {
    name: 'add_note',
    description: 'Add a review note/label on `page` (same flow and automatic blank-space placement as add_text).',
    destructive: true,
    params: { page: 'number', text: 'string', position: 'string?', fx: 'number?', fy: 'number?', rect: 'number[]?' },
  },
  // ---- whole-document reading: the only way 100-200 page PDFs work ---------
  // Looking at a rendered page answers "what is on screen". It cannot answer a
  // question about a 200-page brief, and stepping through 200 screenshots costs
  // a fortune and still misses things. These read the document's own text.
  {
    name: 'search_document',
    description: 'Find wording ANYWHERE in the PDF, however long it is, and get the page numbers with a snippet of each hit. Use this before answering any question about a document you have not read, and to locate a clause, party, date or defined term. Works on all pages, not just the one on screen, and needs no screenshot.',
    destructive: false,
    params: { query: 'string (the exact wording to look for)' },
  },
  {
    name: 'read_pages',
    description: 'Read the actual text of pages `from` to `to` (up to 12 at a time). Use it to summarise, quote or check a section after search_document has told you which pages matter. Far more reliable than looking at the image, and it is the only way to read a long document.',
    destructive: false,
    params: { from: 'number (first page)', to: 'number? (last page, defaults to `from`)' },
  },
  {
    name: 'document_facts',
    description: 'How many pages the PDF has, and which pages are scans with no text layer. Call it first when the user asks anything about a document you have not seen.',
    destructive: false,
    params: {},
  },
  // ---- OCR: a scan has no text, so nothing else works until this runs -------
  {
    name: 'ocr_document',
    description: 'Run text recognition over the WHOLE PDF so a scanned document becomes searchable and editable. Offer this when document_facts or read_pages reports pages with no text layer - until it runs, search_document and replace_text cannot find anything on those pages. It can take a while on a long document.',
    destructive: true,
    params: {},
  },
  {
    name: 'ocr_page',
    description: 'Run text recognition on the page currently shown. Use it for a single scanned page; use ocr_document for a whole scanned file.',
    destructive: true,
    params: {},
  },
  {
    // The PDF surface had no way to change text that is ALREADY in the document,
    // so "change X to Y" could only ever be answered with a sticky label. This
    // drives the editor's own Find/Replace, needs no screenshot, and reaches
    // every page - not just the one on screen.
    name: 'replace_text',
    description: 'Change wording that is ALREADY in the PDF: rename a party, correct a date, fix a typo. Replaces every occurrence in the WHOLE document, not just the visible page, and needs no screenshot — use it for any "change X to Y" request instead of adding a label. Matches the text exactly, so give the spelling as it appears in the document.',
    destructive: true,
    params: { find: 'string', replace: 'string' },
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

// The model sometimes emits a shortened name ("highlight" for highlight_region).
// Rejecting that as "Unknown tool" wastes the user's turn over a synonym, so the
// obvious ones resolve to the tool they plainly mean.
const ALIASES = {
  highlight: 'highlight_region',
  strike: 'strike_region',
  strikethrough: 'strike_region',
  redact: 'redact_region',
  note: 'add_note',
  label: 'add_note',
  text: 'add_text',
  find_replace: 'replace_text',
  replace: 'replace_text',
  goto_page: 'go_to_page',
  page: 'go_to_page',
  zoom: 'set_zoom',
  save: 'save_document',
};

export function toolByName(name) {
  const n = String(name || '');
  return EDITOR_TOOLS.find((t) => t.name === n)
    || EDITOR_TOOLS.find((t) => t.name === ALIASES[n.toLowerCase()])
    || null;
}

export function toolDefs() {
  return EDITOR_TOOLS.map((t) => ({
    name: t.name,
    description: t.description + (t.destructive ? ' (Destructive: requires user approval.)' : ''),
    parameters: t.params,
  }));
}

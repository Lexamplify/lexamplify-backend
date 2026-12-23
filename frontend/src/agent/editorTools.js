// The LexAmplify Editor Tool Schema (v1) — the canonical vocabulary the AI uses
// to drive the PDF editor. One schema, two executors: this (interactive, in the
// browser, over window.pdfcraft) and the backend (autonomous, over pypdf/engine).
// See docs/EDITOR_AI_INTEGRATION.md.
//
// Each tool maps to one or more real pdfcraft command ids (verified against the
// fork's command registry). `destructive: true` tools change the document in a
// way that needs human approval before they run in the UI; read-only tools run
// freely. The agent panel sends this schema (as function/tool defs) to the brain
// and executes returned calls through PdfCraftBridge.runTool().

export const EDITOR_TOOLS = [
  {
    name: 'inspect',
    description: 'Read the current document state: page count, current page, selection, form fields, outline. Call this first to orient.',
    command: 'ui.state',
    destructive: false,
    params: {},
  },
  {
    name: 'list_commands',
    description: 'List every command the editor currently exposes, with ids and labels. Use to discover capabilities beyond this schema.',
    command: 'ui.commands',
    destructive: false,
    params: {},
  },
  {
    name: 'open',
    description: 'Open a PDF by URL or vault id in the editor.',
    command: 'file.open',
    destructive: false,
    params: { source: 'string (url or vault id)' },
  },
  {
    name: 'find_text',
    description: 'Search the document for text; returns matches with page and rectangle.',
    command: 'edit.find',
    destructive: false,
    params: { query: 'string' },
  },
  {
    name: 'highlight',
    description: 'Highlight text or a region (annotation, non-destructive to content).',
    command: 'comment.highlight',
    destructive: false,
    params: { page: 'number', text: 'string?', rect: '[x,y,w,h]?' },
  },
  {
    name: 'add_note',
    description: 'Add a sticky note / free-text comment at a location.',
    command: 'comment.freetext',
    destructive: false,
    params: { page: 'number', rect: '[x,y,w,h]', text: 'string' },
  },
  {
    name: 'underline',
    description: 'Underline text (annotation).',
    command: 'comment.underline',
    destructive: false,
    params: { page: 'number', text: 'string?', rect: '[x,y,w,h]?' },
  },
  {
    name: 'strikeout',
    description: 'Strike out text (annotation).',
    command: 'comment.strikeout',
    destructive: false,
    params: { page: 'number', text: 'string?', rect: '[x,y,w,h]?' },
  },
  {
    name: 'rotate_page',
    description: 'Rotate a page 90° clockwise.',
    command: 'page.rotate',
    destructive: true,
    params: { page: 'number' },
  },
  {
    name: 'delete_page',
    description: 'Delete a page. Destructive.',
    command: 'page.delete',
    destructive: true,
    params: { page: 'number' },
  },
  {
    name: 'insert_blank_page',
    description: 'Insert a blank page.',
    command: 'page.insert_blank',
    destructive: true,
    params: { at: 'number' },
  },
  {
    name: 'mark_redaction',
    description: 'Mark text/region for redaction (does not apply yet). Review before apply_redactions.',
    command: 'redact.mark',
    destructive: false,
    params: { page: 'number', text: 'string?', rect: '[x,y,w,h]?' },
  },
  {
    name: 'redact_words',
    description: 'Mark every occurrence of given words/patterns for redaction across the document.',
    command: 'redact.words',
    destructive: false,
    params: { words: 'string[]' },
  },
  {
    name: 'apply_redactions',
    description: 'Burn in all marked redactions. DESTRUCTIVE and irreversible on this copy — always approval-gated.',
    command: 'redact.apply',
    destructive: true,
    params: {},
  },
  {
    name: 'add_text_field',
    description: 'Add a fillable text form field.',
    command: 'form.add.text',
    destructive: true,
    params: { page: 'number', rect: '[x,y,w,h]', name: 'string' },
  },
  {
    name: 'add_signature_field',
    description: 'Add a signature form field.',
    command: 'form.add.signature',
    destructive: true,
    params: { page: 'number', rect: '[x,y,w,h]', name: 'string' },
  },
  {
    name: 'detect_fields',
    description: 'Auto-detect form fields in the document.',
    command: 'form.detect',
    destructive: true,
    params: {},
  },
  {
    name: 'ocr',
    description: 'Run text recognition so a scanned PDF becomes searchable/selectable.',
    command: 'ocr.recognize',
    destructive: true,
    params: { pages: 'number[]?' },
  },
  {
    name: 'export',
    description: 'Export the document. format one of: pdf, docx, text, html, image.',
    command: { pdf: 'file.save_as', docx: 'export.docx', text: 'export.text', html: 'export.html', image: 'export.image' },
    destructive: false,
    params: { format: 'string' },
  },
  {
    name: 'word_count',
    description: 'Report the document word count.',
    command: 'file.word_count',
    destructive: false,
    params: {},
  },
];

// Tools whose execution must be confirmed by a human in the interactive UI.
export const DESTRUCTIVE = new Set(EDITOR_TOOLS.filter((t) => t.destructive).map((t) => t.name));

export function toolByName(name) {
  return EDITOR_TOOLS.find((t) => t.name === name) || null;
}

// The schema as OpenAI/Anthropic-style tool/function definitions for the brain.
export function toolDefs() {
  return EDITOR_TOOLS.map((t) => ({
    name: t.name,
    description: t.description + (t.destructive ? ' (Destructive: requires user approval.)' : ''),
    parameters: t.params,
  }));
}

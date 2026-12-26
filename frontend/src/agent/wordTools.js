// Tool schema for the Word (WordCraft) assistant.
//
// The PDF assistant works from screenshots because a PDF is a picture of a page.
// A Word draft is not: the whole document is readable as text, so this surface is
// text-first. The agent reads the draft, finds the exact wording it wants to act
// on, and edits by matching that wording — no coordinates, no vision, no guessing
// where a paragraph sits on screen.
//
// Every mutating tool reports whether the document's revision actually moved, so
// a command that silently did nothing is reported as a failure instead of a lie.
export const WORD_TOOLS = [
  {
    type: 'function',
    function: {
      name: 'read_document',
      description:
        'Read the draft as plain text. ALWAYS call this first — never edit text you have not read. Returns the text (long drafts are returned in windows) plus its total length.',
      parameters: {
        type: 'object',
        properties: {
          offset: { type: 'integer', description: 'Character offset to read from. Default 0.' },
          limit: { type: 'integer', description: 'How many characters to return. Default 6000, max 12000.' },
        },
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'read_selection',
      description: "Read what the user currently has selected in the draft. Empty when nothing is selected. Use this when the user says 'this paragraph', 'the selected text', or similar.",
      parameters: { type: 'object', properties: {} },
    },
  },
  {
    type: 'function',
    function: {
      name: 'replace_text',
      description:
        'Replace every occurrence of an exact string with another. This is the main editing tool: to rewrite a sentence or clause, pass the existing wording as find and the new wording as replace. find must match the document EXACTLY as read_document returned it.',
      parameters: {
        type: 'object',
        properties: {
          find: { type: 'string', description: 'The exact existing text.' },
          replace: { type: 'string', description: 'What it becomes. Empty string deletes it.' },
        },
        required: ['find', 'replace'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'select_text',
      description: 'Put the cursor on an exact string and select it. Use before a formatting command so the format applies to that text.',
      parameters: {
        type: 'object',
        properties: {
          text: { type: 'string', description: 'The exact text to select.' },
          occurrence: { type: 'integer', description: '1-based occurrence when the text repeats. Default 1.' },
        },
        required: ['text'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'insert_text',
      description: 'Type text at the cursor. Call select_text first to control where it lands; otherwise it goes wherever the cursor is. To add a new clause at the end, prefer replace_text on the last sentence.',
      parameters: {
        type: 'object',
        properties: {
          text: { type: 'string' },
          new_paragraph: { type: 'boolean', description: 'Start a new paragraph before typing.' },
        },
        required: ['text'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'format_selection',
      description: 'Apply character formatting to the current selection. Select the text first.',
      parameters: {
        type: 'object',
        properties: {
          style: {
            type: 'string',
            enum: ['bold', 'italic', 'underline', 'strikethrough', 'superscript', 'subscript', 'uppercase', 'highlight', 'clear'],
          },
        },
        required: ['style'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'find_command',
      description:
        "Search the editor's full command vocabulary (641 commands: styles, headings, lists, tables, references, citations, review, layout, mail merge, …). Use this whenever the user asks for something the dedicated tools above do not cover, THEN call run_command with the id you found.",
      parameters: {
        type: 'object',
        properties: { query: { type: 'string', description: 'Words to search for, e.g. "heading 1", "bullet list", "table of contents", "track changes".' } },
        required: ['query'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'run_command',
      description: 'Run an editor command by id, with its parameters. Only use ids returned by find_command, with the parameter shape it reported.',
      parameters: {
        type: 'object',
        properties: {
          id: { type: 'string' },
          params: { type: 'object', description: 'Command parameters. Omit when the command takes none.' },
        },
        required: ['id'],
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'replace_document',
      description:
        'Replace the ENTIRE draft with new text. Destructive — only for a full rewrite the user explicitly asked for. Prefer replace_text for anything smaller.',
      parameters: { type: 'object', properties: { text: { type: 'string' } }, required: ['text'] },
    },
  },
  {
    type: 'function',
    function: {
      name: 'undo',
      description: 'Undo the last change.',
      parameters: { type: 'object', properties: {} },
    },
  },
];

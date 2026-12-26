// Drives the WordCraft editor for the AI assistant.
//
// Design note: wc_exec queues a command and returns nothing — no result, no error.
// So every mutating tool here confirms through the document's own revision counter
// (bridge.execAndSettle) and reports a real failure when nothing moved. The agent
// is told the truth rather than "done" after a no-op, which is what made the PDF
// assistant untrustworthy before the same rule was applied there.

const FORMAT_CMD = {
  bold: 'format.bold',
  italic: 'format.italic',
  underline: 'format.underline',
  strikethrough: 'format.strikethrough',
  superscript: 'format.superscript',
  subscript: 'format.subscript',
  highlight: 'format.highlight',
  clear: 'format.clear',
};

// Commands that change nothing by design, so a still revision counter is success
// rather than a failure: readers, panes, dialogs and navigation. Verified against
// the live editor — e.g. review.wordCount reports a count and leaves the document
// untouched, which must not be reported to the model as "it did not work".
const READ_ONLY_PREFIX = /^(document\.(text|inspect)|engine\.commands|ui\.|view\.|window\.|help\.|tools\.(search|options)|file\.(info|properties|print|versions|accessibility|compatibility|inspect)|review\.(wordCount|spelling|thesaurus|research|readAloud|translate)|navigate\.|select\.)/;

let catalogPromise = null;
async function catalog() {
  if (!catalogPromise) {
    catalogPromise = import('../agent/wordCommands.json').then((m) => m.default || m);
  }
  return catalogPromise;
}

function scoreEntry(e, terms) {
  const hay = `${e.id} ${e.label || ''} ${e.where || ''}`.toLowerCase();
  let score = 0;
  for (const t of terms) {
    if (!hay.includes(t)) return 0;
    score += 1;
    if ((e.label || '').toLowerCase().includes(t)) score += 2;
    if (e.id.toLowerCase().includes(t)) score += 1;
  }
  return score;
}

export async function findCommands(query, limit = 15) {
  const all = await catalog();
  const terms = String(query || '').toLowerCase().split(/\s+/).filter(Boolean);
  if (!terms.length) return [];
  return all
    .map((e) => ({ e, s: scoreEntry(e, terms) }))
    .filter((x) => x.s > 0)
    .sort((a, b) => b.s - a.s)
    .slice(0, limit)
    .map((x) => x.e);
}

function clip(s, n) {
  return s.length > n ? `${s.slice(0, n)}…` : s;
}

// Run one tool. Returns a plain object the agent sees as the tool result.
// onAct(label) lets the UI show the glow/activity while a change is applied.
export async function runWordTool(bridge, tool, args = {}, onAct) {
  if (!bridge?.isReady?.()) return { ok: false, error: 'The Word editor is not ready yet.' };
  const act = (label) => { try { onAct?.(label); } catch { /* UI only */ } };

  switch (tool) {
    case 'read_document': {
      // The editor mirrors the document out on its own frame loop, so a draft that
      // was opened a moment ago can still read as empty. Give it a beat before
      // telling the model the document is blank.
      let text = bridge.text();
      if (!text) {
        for (let i = 0; i < 12 && !text; i += 1) {
          await new Promise((r) => setTimeout(r, 150));
          text = bridge.text();
        }
      }
      if (!text) {
        return { ok: true, total_characters: 0, text: '', empty: true, note: 'The draft is empty. Ask the user what they would like drafted, or write the first version with insert_text.' };
      }
      const offset = Math.max(0, Number(args.offset) || 0);
      const limit = Math.min(12000, Math.max(200, Number(args.limit) || 6000));
      return {
        ok: true,
        total_characters: text.length,
        offset,
        text: text.slice(offset, offset + limit),
        more: offset + limit < text.length,
      };
    }

    case 'read_selection': {
      const sel = bridge.selection();
      return sel
        ? { ok: true, selection: sel }
        : { ok: true, selection: '', note: 'Nothing is selected. Work from read_document instead.' };
    }

    case 'replace_text': {
      const find = String(args.find ?? '');
      if (!find) return { ok: false, error: 'find must not be empty.' };
      const text = bridge.text();
      if (!text.includes(find)) {
        return {
          ok: false,
          error: `The draft does not contain that exact text. Re-read the document and copy the wording exactly, including punctuation. Looked for: ${clip(find, 120)}`,
        };
      }
      act('Rewriting the draft');
      const moved = await bridge.execAndSettle('edit.replaceAll', { text: find, with: String(args.replace ?? '') });
      if (!moved) return { ok: false, error: 'The editor did not apply the replacement.' };
      return { ok: true, replaced: find.length, note: 'Replaced in the draft.' };
    }

    case 'select_text': {
      const text = String(args.text ?? '');
      if (!text) return { ok: false, error: 'text must not be empty.' };
      if (!bridge.text().includes(text)) {
        return { ok: false, error: 'The draft does not contain that exact text; re-read it and copy the wording exactly.' };
      }
      const params = args.occurrence ? { text, occurrence: Number(args.occurrence) } : { text };
      bridge.exec('select.text', params);
      let sel = '';
      for (let i = 0; i < 8 && !sel; i += 1) {
        await new Promise((r) => setTimeout(r, 120));
        sel = bridge.selection();
      }
      // Selecting moves no revision, so confirm by reading the selection back.
      return sel
        ? { ok: true, selected: clip(sel, 160) }
        : { ok: false, error: 'The editor did not select that text.' };
    }

    case 'insert_text': {
      const text = String(args.text ?? '');
      if (!text) return { ok: false, error: 'text must not be empty.' };
      act('Typing into the draft');
      if (args.new_paragraph) await bridge.execAndSettle('text.newParagraph', {});
      const moved = await bridge.execAndSettle('text.insert', { text });
      if (!moved) return { ok: false, error: 'The editor did not insert the text.' };
      return { ok: true, inserted: clip(text, 160) };
    }

    case 'format_selection': {
      const id = FORMAT_CMD[String(args.style || '').toLowerCase()];
      if (!id) return { ok: false, error: `Unknown style. Use one of: ${Object.keys(FORMAT_CMD).join(', ')}.` };
      if (!bridge.selection()) {
        return { ok: false, error: 'Nothing is selected. Call select_text first so the format has something to apply to.' };
      }
      act('Formatting the draft');
      const params = id === 'format.highlight' ? { color: args.color || 'FFFF00' } : {};
      const moved = await bridge.execAndSettle(id, params);
      if (!moved) return { ok: false, error: 'The editor did not apply that formatting.' };
      return { ok: true, applied: args.style };
    }

    case 'find_command': {
      const hits = await findCommands(args.query);
      return hits.length
        ? { ok: true, commands: hits }
        : { ok: true, commands: [], note: 'No command matched. Try different words, or use the editing tools directly.' };
    }

    case 'run_command': {
      const id = String(args.id || '');
      if (!id) return { ok: false, error: 'id is required.' };
      const all = await catalog();
      if (!all.some((e) => e.id === id)) {
        return { ok: false, error: `Unknown command "${id}". Use find_command and pass an id it returned.` };
      }
      act('Running an editor command');
      const params = args.params && typeof args.params === 'object' ? args.params : {};
      const moved = await bridge.execAndSettle(id, params);
      if (!moved && !READ_ONLY_PREFIX.test(id)) {
        const spec = all.find((e) => e.id === id);
        return {
          ok: false,
          error: `"${id}" changed nothing. It may be disabled right now (it may need a selection, a table, or a document setting), or the parameters are wrong.`,
          ...(spec?.params ? { expected_params: spec.params, hint: 'Use exactly these parameter names.' } : {}),
        };
      }
      return moved ? { ok: true, ran: id } : { ok: true, ran: id, note: 'Ran without changing the document (this command reports or opens a pane rather than editing).' };
    }

    case 'replace_document': {
      const text = String(args.text ?? '');
      if (!text.trim()) return { ok: false, error: 'text must not be empty.' };
      act('Rewriting the whole draft');
      const moved = await bridge.execAndSettle('document.setText', { text }, 5000);
      if (!moved) return { ok: false, error: 'The editor did not replace the document.' };
      return { ok: true, characters: text.length };
    }

    case 'undo': {
      act('Undoing');
      const moved = await bridge.execAndSettle('edit.undo', { count: 1 });
      return moved ? { ok: true } : { ok: false, error: 'There was nothing to undo.' };
    }

    default:
      return { ok: false, error: `Unknown tool "${tool}".` };
  }
}

// LexAmplify — per-feature interactive walkthroughs.
//
// Each entry has:
//   guide : readable, numbered steps shown in the Guides hub ("Read guide")
//   run   : a self-driving autoplay ("Play walkthrough") using the demoEngine
//           driver `d`. Create flows FILL the form and then pauseForUser() on
//           the Save button — the engine never saves anything itself.
//
// Scripts are text/anchor resilient: every lookup is null-checked so a missing
// element is skipped, never a crash.

const SAMPLE = {
  matterTitle: 'Sharma v. Delhi Development Authority',
  court: 'Delhi High Court',
  caseNo: 'W.P.(C) 1234/2026',
  draftPrompt:
    'Draft a legal notice to a tenant for non-payment of three months rent, demanding payment within 15 days.',
  researchQ: 'Twin conditions for anticipatory bail under the BNSS',
};

export const WALKTHROUGHS = [
  /* ───────────────────────── Matter lifecycle ───────────────────────── */
  {
    id: 'matter',
    category: 'Matter lifecycle',
    icon: '📁',
    label: 'Create your first matter',
    blurb: 'A matter is a single case. Set its title, court and case number.',
    guide: [
      { t: 'Open Matters', b: 'Click "Matters" in the sidebar. This is where every case you handle lives — each one tracks its own hearings, documents and deadlines.' },
      { t: 'Start a new matter', b: 'Click the "New matter" button at the top right.' },
      { t: 'Name the case', b: 'Enter a matter title in the form "Party A v. Party B" — e.g. "Sharma v. Delhi Development Authority".' },
      { t: 'Add court & case number', b: 'Fill the court (e.g. Delhi High Court) and the case number (e.g. W.P.(C) 1234/2026). You can leave these blank and add them later.' },
      { t: 'Create it', b: 'Click "Create matter". Your new matter opens — ready for hearings, parties and files.' },
    ],
    run: async (d) => {
      await d.go('/matters', 1800);
      d.say('01 · Matters', 'Every case you handle lives here', "Let's create your first matter");
      await d.sleep(1600);
      const newBtn = (await d.waitFor('[data-tour="new-matter-btn"]', 8000)) || d.btnByText('New matter');
      if (newBtn) await d.click(newBtn);
      await d.sleep(900);
      d.say('02 · New matter', 'Fill the case details', "Watch — we'll type a sample for you");
      const title = (await d.waitFor('input[placeholder*="Mehta Industries" i]', 6000))
        || d.$('input[placeholder*="v." i]');
      if (title) await d.typeInto(title, SAMPLE.matterTitle);
      const court = d.$('input[placeholder*="Delhi High Court" i]');
      if (court) await d.typeInto(court, SAMPLE.court);
      const caseNo = d.$('input[placeholder*="W.P" i]');
      if (caseNo) await d.typeInto(caseNo, SAMPLE.caseNo);
      await d.sleep(500);
      const createBtn = d.btnByText('Create matter');
      await d.pauseForUser(createBtn, {
        step: 'Your turn',
        title: 'Click "Create matter" to save',
        sub: 'Nothing is saved until you click — this matter is yours to keep or cancel',
      });
      d.say('✓ Matter created', 'Open it to add hearings, parties and files', 'That is the first step of every case');
      await d.sleep(2600);
    },
  },
  {
    id: 'matter-detail',
    category: 'Matter lifecycle',
    icon: '⚖️',
    label: 'Open a matter & add a hearing',
    blurb: 'Inside a matter: track hearings, parties, deadlines and its history.',
    guide: [
      { t: 'Open a matter', b: 'From Matters, click any case to open its full detail view.' },
      { t: 'Explore the tabs', b: 'A matter holds its hearings, parties, documents, notes and a complete timeline — everything about the case in one place.' },
      { t: 'Add a hearing', b: 'Use "Add hearing" (or the + control) to record the next date. Hearings you add here show up automatically on your Legal Calendar.' },
      { t: 'Save it', b: 'Fill the date and bench, then click Save. The deadline reminder is set for you.' },
    ],
    run: async (d) => {
      await d.go('/matters', 1800);
      d.say('01 · Matters', 'Open any case to see its full file', 'Opening your most recent matter…');
      await d.sleep(1200);
      const row = d.$('[data-tour="new-matter-btn"]') && null; // placeholder — prefer a real matter link below
      const matterLink = (d.all('a[href*="#/matters/"], a[href*="/matters/"]').find(d.visible))
        || d.elByText(/v\.\s|vs\.?\s/i);
      if (matterLink) { await d.click(matterLink); await d.sleep(2200); }
      else {
        d.say('No matters yet', 'Create a matter first', 'Run the "Create your first matter" walkthrough, then come back');
        await d.sleep(3800);
        return;
      }
      void row;
      d.say('02 · Inside the matter', 'Hearings, parties, documents and history', 'Everything about the case, in one place');
      await d.sleep(2600);
      const addHearing = d.btnByText('Add hearing') || d.btnByText('Add date') || d.btnByText('New hearing');
      if (addHearing) {
        await d.click(addHearing);
        await d.sleep(900);
        d.say('03 · Add a hearing', 'Record the next date', 'It appears on your Legal Calendar automatically');
        const dateField = d.$('input[type="date"]');
        if (dateField) await d.typeInto(dateField, '2026-12-30');
        const save = d.btnByText('Save') || d.btnByText('Add');
        await d.pauseForUser(save, { step: 'Your turn', title: 'Click Save to record the hearing', sub: 'Your reminder is set once you save' });
      } else {
        d.say('03 · Hearings', 'Add hearings and deadlines here', 'They sync to your calendar and send email reminders');
        await d.sleep(3200);
      }
      d.say('✓ You know the matter file', 'Track the whole case life-cycle here', '');
      await d.sleep(2400);
    },
  },

  /* ───────────────────────────── Case Vault ─────────────────────────── */
  {
    id: 'vault',
    category: 'Case Vault',
    icon: '🗄️',
    label: 'Add files to a case',
    blurb: 'Upload documents into the secure, searchable Case Vault.',
    guide: [
      { t: 'Open the Case Vault', b: 'Go to Vault in the sidebar. Documents are stored securely and indexed so you can search them later by party, keyword or case ID.' },
      { t: 'Pick or create a folder', b: 'Organize files by case — e.g. "Mehta Industries — Contracts".' },
      { t: 'Upload a document', b: 'Click "Upload Document to Case Vault" and choose a PDF or Word file from your computer. (Only you can pick the file — we never touch your machine.)' },
      { t: 'Wait for indexing', b: 'The file is indexed into the vault so the AI can read and cite it in research, drafting and the assistant.' },
    ],
    run: async (d) => {
      await d.go('/vault', 2000);
      d.say('01 · Case Vault', 'Secure, searchable document storage', 'Organized by case — indexed for AI search');
      await d.sleep(2200);
      const uploadBtn = d.btnByText('Upload Document') || d.btnByText('Upload') || d.elByText(/Upload Document to Case Vault/i);
      if (uploadBtn) {
        d.say('02 · Add a file', 'Here is where files go in', 'Click Upload and choose a PDF or Word file');
        await d.pauseForUser(uploadBtn, {
          step: 'Your turn',
          title: 'Click Upload and choose a file',
          sub: 'Pick any PDF or Word document from your computer — only you can select it',
        });
        d.say('✓ That is how files get in', 'Uploaded files are indexed for AI search & citation', '');
      } else {
        d.say('02 · Uploading', 'Use the Upload control to add PDF/Word files', 'They are indexed for search and AI citation');
      }
      await d.sleep(2600);
    },
  },

  /* ─────────────────────────── AI documents ─────────────────────────── */
  {
    id: 'contracts',
    category: 'AI documents',
    icon: '📑',
    label: 'Analyze a contract',
    blurb: 'Upload a contract for clause-by-clause AI risk analysis.',
    guide: [
      { t: 'Open the Contract Analyzer', b: 'Go to the Contract Analyzer. It reads any contract (PDF or Word) clause by clause against your checklists.' },
      { t: 'Upload the contract', b: 'Choose the contract file from your computer.' },
      { t: 'Run the analysis', b: 'Click Analyze. The AI flags risky clauses, missing protections, off-market terms and key dates — with the reason for each.' },
      { t: 'Review the findings', b: 'You get a risk score and a clause-by-clause breakdown you can act on or export.' },
    ],
    run: async (d) => {
      await d.go('/contract-analyzer', 2200);
      d.say('01 · Contract Analyzer', 'Clause-by-clause AI review', 'Reads any contract against Indian law and your checklists');
      await d.sleep(2400);
      const uploadBtn = d.btnByText('Upload') || d.elByText(/drop|choose a file|select file/i);
      if (uploadBtn) {
        d.say('02 · Add a contract', 'Start by uploading the document', 'Choose a PDF or Word contract from your computer');
        await d.pauseForUser(uploadBtn, {
          step: 'Your turn',
          title: 'Upload a contract to analyze',
          sub: 'Pick a PDF or Word file — then click Analyze to see the risk breakdown',
        });
      } else {
        d.say('02 · Upload & analyze', 'Upload a contract, then click Analyze', 'Risk score, missing protections and off-market terms — with reasons');
      }
      d.say('✓ That is the analyzer', 'Every flagged clause comes with the reason', 'Customize the checklists in Settings');
      await d.sleep(2600);
    },
  },
  {
    id: 'autodraft',
    category: 'AI documents',
    icon: '✍️',
    label: 'Draft a document with AI',
    blurb: 'Describe what you need; the AI drafts it from your matter facts.',
    guide: [
      { t: 'Open Auto-Draft Studio', b: 'Go to Auto-Draft. Tell the AI what document you need in plain words.' },
      { t: 'Describe the document', b: 'E.g. "Draft a legal notice to a tenant for non-payment of three months rent, demanding payment within 15 days."' },
      { t: 'Generate', b: 'Click Generate. The AI drafts it using facts from your current workspace and asks about anything it is unsure of — it never guesses.' },
      { t: 'Refine & download', b: 'Edit in the built-in editor, then download as Word with your letterhead.' },
    ],
    run: async (d) => {
      await d.go('/auto-draft', 2400);
      d.say('01 · Auto-Draft Studio', 'Court-ready drafts from a plain-words prompt', 'Notices, replies, petitions, agreements');
      await d.sleep(2000);
      const box = (await d.waitFor('textarea[placeholder*="Synthesize" i]', 6000))
        || d.$('textarea[placeholder*="e.g." i]') || d.$('textarea');
      if (box) {
        d.say('02 · Describe it', 'Type what you need in plain words', 'Watch — we type a sample prompt');
        await d.typeInto(box, SAMPLE.draftPrompt, 20);
        await d.sleep(600);
      }
      const gen = d.btnByText('Generate') || d.btnByText('Draft') || d.btnByText('Create draft');
      await d.pauseForUser(gen, {
        step: 'Your turn',
        title: 'Click Generate to draft it',
        sub: 'The AI asks about anything unclear and never guesses — you keep the final word',
      });
      d.say('✓ That is Auto-Draft', 'Edit in the browser, download as Word with your letterhead', '');
      await d.sleep(2600);
    },
  },

  /* ────────────────────────── Research & calendar ───────────────────── */
  {
    id: 'research',
    category: 'Research & calendar',
    icon: '🔎',
    label: 'Run cited legal research',
    blurb: 'Ask a question of law; get an answer that cites real authority.',
    guide: [
      { t: 'Open Legal Research', b: 'Go to Research. Ask any question of law in plain English.' },
      { t: 'Ask your question', b: 'E.g. "Twin conditions for anticipatory bail under the BNSS".' },
      { t: 'Run it', b: 'Click Research. The AI searches Indian case law and statutes.' },
      { t: 'Trust the citations', b: 'Every answer labels what is verified from the database vs. general knowledge, so you always know what to rely on.' },
    ],
    run: async (d) => {
      await d.go('/research', 2400);
      d.say('01 · Legal Research', 'Answers grounded in real authority', 'Every citation is labelled — verified vs. general knowledge');
      await d.sleep(1800);
      const box = (await d.waitFor('input[placeholder*="question of law" i], textarea[placeholder*="question" i]', 8000))
        || d.$('input[placeholder*="cheque" i]');
      if (box) {
        d.say('02 · Ask', 'Type a question of law', 'Watch — we type a sample');
        await d.typeInto(box, SAMPLE.researchQ, 26);
        await d.sleep(500);
      }
      const run = d.btnByText('Research') || d.btnByText('Ask') || d.btnByText('Search');
      await d.pauseForUser(run, {
        step: 'Your turn',
        title: 'Click Research to run it',
        sub: 'You will get a cited synthesis — not a guess',
      });
      d.say('✓ That is Research', 'Answers cite their source, every time', '');
      await d.sleep(2400);
    },
  },
  {
    id: 'calendar',
    category: 'Research & calendar',
    icon: '📅',
    label: 'Your hearings & deadlines',
    blurb: 'All hearings and filing deadlines in one place, with reminders.',
    guide: [
      { t: 'Open the Legal Calendar', b: 'Go to Calendar. Every hearing you add to a matter shows up here automatically.' },
      { t: 'See what is due', b: 'Hearings, filing deadlines and appointments are laid out by date across all your clients.' },
      { t: 'Never miss a date', b: 'The system emails you reminders before each date, so limitation and hearing dates are never missed.' },
    ],
    run: async (d) => {
      await d.go('/calendar', 2400);
      d.say('01 · Legal Calendar', 'Hearings and deadlines, never missed', 'Synced live from every matter and client');
      await d.sleep(2600);
      await d.smoothScroll(360); await d.sleep(1600); await d.smoothScroll(-360);
      d.say('02 · Reminders', 'Email alerts before every date', 'Add hearings inside a matter — they appear here automatically');
      await d.sleep(3000);
      d.say('✓ That is your Calendar', 'One timeline for your whole practice', '');
      await d.sleep(2200);
    },
  },
];

// Hub grouping (preserves first-seen order of categories).
export const WALKTHROUGH_CATEGORIES = WALKTHROUGHS.reduce((acc, w) => {
  const g = acc.find((x) => x.category === w.category);
  if (g) g.items.push(w);
  else acc.push({ category: w.category, items: [w] });
  return acc;
}, []);

export default WALKTHROUGHS;

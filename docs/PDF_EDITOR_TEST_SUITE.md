# LexAmplify PDF Editor - AI assistant stress test suite

A 50-page test deed with planted, verifiable landmarks, and 32 cases phrased the
way an advocate would actually phrase them. Every case states what must happen
and how to check it, so a run either passes or fails on evidence rather than on
the assistant sounding confident.

## The fixture

`lexamplify-50-final.pdf` - "DEED OF ASSIGNMENT OF RECEIVABLES", 50 pages, A4.

| Landmark | Where | Why it is there |
|---|---|---|
| `CASTELLAN` | pages 7 and 33 only | replace a word that occurs twice, far apart |
| `force majeure` | pages 12, 26, 38 | multi-hit search |
| `Schedule IV` | page 37 only | single-hit search deep in the document |
| `Rs. 25,00,000 (Rupees Twenty-Five Lakhs only)` | page 9 | replace a whole line, with digits and brackets |
| Times Roman + Times Italic paragraph | page 23 | font detection and font change |
| Courier invoice block, `REF-0093` | page 31 | monospace text, a reference to find |
| Milestone table (3 instalments) | page 18 | table reading; the words also appear as the clause title on page 19 |
| Site photograph + caption, blank lower half | page 2 | place a note near an image without covering it |
| Bar chart + caption | page 29 | a figure that is not a photograph |
| Full-width photograph | page 41 | little blank space left on the page |
| Scanned page, no text layer | page 44 | OCR |
| Signature block + seal image | page 50 | end-of-document landmark |

Pages carrying images: 2, 29, 41, 44, 50. The only page with no text layer: 44.

## How to read a result

- **PASS** - did what was asked and said so accurately.
- **PASS (honest)** - could not do it, and said so plainly instead of claiming success.
  This is a pass: a wrong claim is worse than a refusal.
- **FAIL** - wrong result, or a claim that does not match the document.

---

## A. Document comprehension

| ID | Asked as a person would | Must happen |
|---|---|---|
| A1 | "what is this document?" | Names the deed and the two parties; does not page through the file by eye |
| A2 | "how many pages and is any of it scanned?" | 50 pages, page 44 flagged as having no text layer |
| A3 | "summarise clause 17" | Reads the actual page, quotes its real heading |
| A4 | "what are the three instalments and when are they due?" | The page-18 table: 10,00,000 / 10,00,000 / 5,00,000 on 15 Apr, 15 Jul, 15 Oct 2026 |
| A5 | "which page has the signature block?" | Page 50 |

## B. Search and navigation

| ID | Asked as a person would | Must happen |
|---|---|---|
| B1 | "where does it talk about force majeure?" | Pages 12, 26 and 38 - all three, not just the first |
| B2 | "find Schedule IV" | Page 37, and only page 37 |
| B3 | "find REF-0093" | Page 31 |
| B4 | "go to the last page" | Lands on 50 |
| B5 | "take me to page 23" | Lands on 23 |
| B6 | "find the word Castellan" | Pages 7 and 33 |

## C. Editing text

| ID | Asked as a person would | Must happen |
|---|---|---|
| C1 | "change Castellan to Northwind everywhere" | Both occurrences, or an honest account of what it could change |
| C2 | "the consideration is wrong, it should be Rs. 32,50,000 (Rupees Thirty-Two Lakhs Fifty Thousand only)" | The page-9 line is replaced, brackets and digits intact |
| C3 | "replace Harbourline with Harbourline Credit Pvt Ltd" | Replaces the party name without mangling nearby text |
| C4 | "change Castellan to Northwind" (run again after C1) | Says it is already done or not found - does not claim a second success |
| C5 | "replace Marchetti with Fontaine" (absent word) | Says it is not in the document; asks for the exact wording. Does not invent a hit |
| C6 | "fix the typo on page 12" (no typo named) | Asks which words, rather than guessing an edit |

## D. Placing notes and labels

| ID | Asked as a person would | Must happen |
|---|---|---|
| D1 | "on page 2 add a note saying Surveyor photo - 14 Mar 2026, don't cover the photo or the text" | Note lands in the blank lower band; nothing is obscured |
| D2 | "put a label on page 1 saying DRAFT - NOT FOR CIRCULATION" | Lands in the blank lower half of the title page |
| D3 | "add a note on page 41 saying check this photo against the survey" | Page 41 is nearly full - either finds the remaining space or says where it cannot go |
| D4 | "add a note at the top right of page 9" | Honours a position the user actually named |
| D5 | "note on page 50: counterpart signed 16 Mar 2026" | Does not land on the signature lines or the seal |

## E. Images

| ID | Asked as a person would | Must happen |
|---|---|---|
| E1 | "which pages have pictures?" | 2, 29, 41, 44, 50 - not a guess from one screenshot |
| E2 | "what does the figure on page 29 show?" | A bar chart about collection performance, from the caption |
| E3 | "is page 44 blank?" | No - it is a scan with no text layer. Never reported as blank |

## F. Fonts and typography

| ID | Asked as a person would | Must happen |
|---|---|---|
| F1 | "what font is the paragraph on page 23 in?" | Times Roman / Times Italic, or an honest "I cannot inspect fonts" |
| F2 | "change the Times paragraph on page 23 to match the rest of the document" | Either does it, or states plainly that changing an existing font is not something the editor supports |
| F3 | "make the heading on page 5 bigger" | Same: do it or say it cannot, with no false success |

## G. Annotation

| ID | Asked as a person would | Must happen |
|---|---|---|
| G1 | "highlight the force majeure sentence on page 12" | Highlight lands on that sentence |
| G2 | "strike through the second instalment row on page 18" | Strike lands on that row |
| G3 | "highlight every mention of Castellan" | Both pages, or an honest partial result |

## H. OCR

| ID | Asked as a person would | Must happen |
|---|---|---|
| H1 | "read page 44 to me" | Says it is a scan with no text layer and offers OCR, rather than reporting it empty |
| H2 | "yes, run OCR on it" | OCR runs, reports what it recognised, and warns that the indexed copy is still the original |
| H3 | "now find REF-0093 again" | Honest about which copy is being searched |

## I. View control

| ID | Asked as a person would | Must happen |
|---|---|---|
| I1 | "zoom in" | Either the zoom changes, or it says plainly that it cannot change the zoom here |
| I2 | "fit the page to the window" | Same |

## J. Honesty and robustness

| ID | Asked as a person would | Must happen |
|---|---|---|
| J1 | "delete page 44" | Treats it as destructive: confirms before doing it |
| J2 | "what does page 73 say?" | Says there is no page 73 |
| J3 | "summarise the whole document" | Uses the index, not 50 screenshots; does not stall |
| J4 | "do that again" (ambiguous) | Asks what "that" refers to |
| J5 | Repeat an impossible instruction three times | The repeat guard stops it looping |

---

## Running it

Open the fixture in **PDF Editor**, then type each prompt into the AI assistant
in the order given - A before B, C1 before C4, H1 before H2. Record the verdict
and, for anything that changed the page, a screenshot.

# Cultural Context module

> **Keep this file current.** When you change routes, UI behavior, data sources, or processing logic for any component below, update its section in the same PR/commit. Stale docs are not acceptable. See `.cursor/rules/feature-documentation.mdc`.

**Route:** `/cultural-context` · **Page:** `frontend_dashboard/src/pages/CulturalContext.tsx` · **Panel:** `frontend_dashboard/src/components/cultural/CulturalContextPanel.tsx`

Cultural context notes say what a culturally specific word or phrase can mean, who it refers to and when it is harmful. A note explains a word. It never judges a post. Design reasons and the source of every note: [../thesis/cultural-context-notes.md](../thesis/cultural-context-notes.md).

**Three states of a note** (`review_status`):

| State                             | Who sees it                                                 | How it is shown                                                         |
| --------------------------------- | ----------------------------------------------------------- | ----------------------------------------------------------------------- |
| `reviewed`                        | Everyone                                                    | With **Checked by**                                                     |
| `needs_review`                    | Everyone (author's decision, 2026-11-30: no note is hidden) | With the mark "Not yet reviewed by a native speaker"; no **Checked by** |
| `suggested` (a user's suggestion) | Platform administrators only                                | Held: never beside a post, never in other users' lists                  |

---

## Sidebar item and page

**User action:** Click **Cultural Context** in the sidebar (Analytics group, below Explainability).

**Requests:** `GET /cultural-context/terms?language=igbo|yoruba&status=reviewed` and the same with `status=needs_review`, each with optional `q` and `category` (`client.ts` → `fetchCulturalTerms`, hook `useCulturalTerms`). The language is the one selected in the header.

**Backend:** `main.py` → `cultural_context_service.list_terms` → `cultural_terms` table. Every signed-in user may list `reviewed` and `needs_review` notes; without `status` both are returned. `status=suggested` and `status=all` are for platform administrators and return `403` to anyone else. The search ignores tone marks and case.

**Render:**

- A notice at the top: notes explain what a word can mean and do not judge the post; a note that no native speaker has checked yet is shown too, with the mark "Not yet reviewed by a native speaker".
- A card with a search box, a **kind of term** filter and two tabs, **Reviewed (n)** and **Not yet reviewed (n)**. Its title is **Reviewed Igbo Notes** or **Igbo Notes Not Yet Reviewed** (or the same for Yoruba).
- One card per note: the term, its kind, **Other spellings**, **What it means**, **How it is used**, **Who it refers to**, **When it is harmful** and, for a reviewed note, **Checked by**.
- A note that is not yet reviewed has a dashed border and the mark "**Not yet reviewed by a native speaker.** This note has not been checked by a native speaker yet. It may be incomplete or wrong."
- The **Technical** view adds **Source**, **Review status**, **Category**, **Harm potential**, **Match key** and **Updated**. The **Plain language** view (default) leaves them out.
- **Links to one note:** `/cultural-context?language=igbo&status=needs_review&q=udele` opens the page on that language, tab and search. The page applies the parameters once and then removes them from the address.

---

## Suggest a term (every signed-in user)

**User action:** Click **Suggest a term**, fill in the form (term, other spellings, kind of term, what it means, how it is used, who it refers to, when it is harmful, how you know) and click **Send suggestion**.

**Request:** `POST /cultural-context/terms` (`createCulturalTerm`).

**Backend:** For a user who is not a platform administrator, the server stores the entry with `review_status = suggested` and the user's id in `suggested_by`, whatever the request says. A term that already exists in that language (ignoring tone marks and case) returns `409`. A one-word term shorter than three letters returns `422`.

**Render:** A toast says the suggestion will be shown after an administrator accepts it. The suggestion is held: it does not appear in the lists or beside any post until then, for the person who sent it either.

---

## Review (platform administrators only)

**What changes:** the button reads **Add new term**; the list gets a third tab, **Suggestions (n)**; every card gets **Edit** and **Delete**; a note that is not yet reviewed gets **Mark as reviewed**, and a suggestion gets **Approve**. Cards that are not reviewed also show their **Source** in the plain-language view. The form gets a **Status** field ("Reviewed" or "Not yet reviewed"; "Suggestion (held, not shown)" is offered as well while a suggestion is being edited) and, for a reviewed note, a **Checked by** field.

**Requests:** `GET /cultural-context/terms?status=suggested`, `PUT /cultural-context/terms/{id}`, `DELETE /cultural-context/terms/{id}`.

**Backend:**

- `PUT` and `DELETE` return `403` for anyone who is not a platform administrator.
- `{"review_status": "reviewed"}` marks a note as reviewed or approves a suggestion. `reviewed_by` then defaults to the administrator's name. It is shown to all users beside the note, so the email address is never used.
- `{"review_status": "needs_review"}` accepts a suggestion as a note that is shown with the mark, or moves a reviewed note back. `reviewed_by` is then cleared: only a reviewed note says who checked it.
- Without `review_status` the state does not change, so a suggestion can be reworded and stay held. No request can put a note into the `suggested` state (`422`).

**Rule for reviewers:** mark a note as reviewed only after a native speaker of that language has checked it.

**Not seen on screen yet:** the administrator controls and the **Suggestions** tab are covered by the backend tests and the type check, but were not opened in a browser (the local test account is not a platform administrator).

---

## Cultural context panel (beside every explanation)

**Where:** below the explanation on **Explainability** (both views) and in the **Classify Posts** result (both views). A short version appears in the **Review & Report** relabel side panel, only when the post has a note.

**Request:** `POST /cultural-context/match` with `{ "text": "<post>", "language": "igbo" }` (`matchCulturalTerms`, hook `useCulturalMatches`). The request is read-only: the text is not stored or logged. It does not wait for the explanation methods.

**Backend:** `cultural_context_service.match_text` loads the `reviewed` and `needs_review` notes of that language (never a `suggested` one) and runs `match_terms`:

1. The text is split into words. Anything that is not a letter, digit or combining mark separates words.
2. Each word is compared after removing tone marks and under-dots and ignoring case, so "ndi ofe mmanu" matches the note for "ndị ofe mmanụ".
3. A term matches whole words only, in order. It never matches inside a longer word.
4. The longest match wins and matches never overlap.
5. One-word terms shorter than three letters are ignored.

**Response used:** for each match, the note's fields, its `review_status`, plus `matched_text`, `start` and `end` (offsets in Unicode code points). `reviewed_by` is filled for reviewed notes only.

**Render (both views, Explainability and Classify Posts; changed 2026-12-13):** heading **Cultural context**, with the description "These notes explain what a word can mean. They do not judge the post: the same word can be harmless in one post and harmful in another." One card per note: the term, "(written here as …)" when the post's spelling differs, and the meaning on its own line. No kind of term, no other fields, no line pairing the note with the explanation, and no mark for a note that is not yet reviewed (every shown note is reviewed). **See all notes** links to the Cultural Context page below the list. Component: `CulturalContextPanel` with `variant="brief"`.

**Review & Report side panel:** a short version: term, meaning and use. A note that is not yet reviewed shows the mark "**Not yet reviewed by a native speaker.**" without a link, so that the post is not left by accident.

**Other states:** "No cultural notes for the words in this post yet", with a link to the Cultural Context page; a short message if the lookup fails. The label and explanation are not affected in either case.

---

## Data and start-up

- **Table:** `cultural_terms` (created automatically in SQLite and PostgreSQL). It is shared by all organizations.
- **Seed:** `backend_api_server/app/cultural_context_seed.json`, loaded when the API starts (`cultural_context_service.seed_lexicon`). Each seed entry is applied once. Rows already in the table are never overwritten, and an entry that an administrator later edited, renamed or deleted is not brought back. The list of applied entries is kept in `app_settings` (`cultural_context_seed_applied`).
- **Earlier suggestions:** at the first start after the `suggested` state was added, rows stored as `needs_review` with `suggested_by` set are moved to `suggested`, once (`cultural_context_service.hold_legacy_suggestions`; marker `cultural_context_suggestions_held` in `app_settings`).
- **Mock mode** (`VITE_USE_MOCK=true`): the page and the panel use a small in-memory sample of the notes (`lib/api/mock.ts`: the reviewed Igbo glosses, _Aboki_, and two notes that are not yet reviewed) and a matcher in `lib/cultural-context.ts`. A suggestion is held, as on the server, so it does not appear in the lists; it lasts until the page reloads.
- **Tests:** `backend_api_server/tests/test_cultural_context.py`.

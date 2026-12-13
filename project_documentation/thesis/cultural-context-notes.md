# Cultural context notes: design, accuracy rules and provenance

Written 2026-11-30, when the feature was added (branch `ft-lay-usability`, uncommitted at the time of writing). **Updated the same day** for the author's decision to show every note, including those no native speaker has reviewed yet (design decision 3, Sections 5.2 and 6). Operational description: [`../feature_description/cultural-context.md`](../feature_description/cultural-context.md). Endpoints: [`../backend-api-reference.md`](../backend-api-reference.md).

**Content warning:** the tables in Section 5 list insults and ethnic slurs.

## 1. Why the feature exists

Thesis Chapter 2 (Section 2.4.3 and requirement R5 in Table 2.7) says that a word-level attribution answers only one question: which words drove the score. It does not say why those words are harmful in a particular place. The chapter's example comes from AfriHate: *Aboki* means "friend" in northern Nigeria but can be an insult in the south. The chapter calls an explanation *culturally grounded* when it also states why an expression is harmful in its linguistic and cultural context, for example by naming the group it targets or the local meaning of a coded term, and it promises "cultural context panels that explain flagged references".

Until this change, HateGuard had word-level attributions only. The feature adds:
- a **lexicon** of culturally specific terms, each with its meaning (which also states the group it refers to, if any) and when it is harmful;
- a **Cultural context panel** beside every explanation, which shows the notes for the terms found in the open post and says whether the explanation points at the same words (the "pairing" that R5 asks for);
- a **Cultural Context page** in the sidebar, where users read the notes and suggest new ones, and platform administrators review them.

## 2. Design decisions

1. **A curated lexicon, not generated text.** A note is written and checked by people. No language model writes notes at run time. Generated glosses for Igbo and Yoruba slang could be wrong in ways a moderator cannot detect, and a hosted model would also send post text to a third party, which the study rules out.
2. **A note explains a word; it never judges a post.** The same word can be harmless in one post and harmful in another (*ndị ala*, *ụmụ agụ*, *Aboki*). Every place that shows notes carries this sentence: "These notes explain what a word can mean. They do not judge the post: the same word can be harmless in one post and harmful in another." The label stays the model's, and the decision stays the moderator's.
3. **Every note is shown, and a note that is not yet reviewed says so.** Each note has a status. A `reviewed` note was checked by a native speaker or comes from a named source. A `needs_review` note has a meaning on record in a project document that no native speaker has confirmed. Both kinds are shown to every user, on the Cultural Context page and beside posts. A `needs_review` note always carries the mark "Not yet reviewed by a native speaker" (with the sentence "This note has not been checked by a native speaker yet. It may be incomplete or wrong." where there is room), and it never shows a "Checked by" line.
   - **History.** In the first version (2026-11-30) only reviewed notes were shown, and the 30 unverified seed notes were visible to platform administrators only. The author decided the same day that nothing that belongs on the panel should be hidden: "Do not hide anything that's supposed to be on the panel. Show all [notes]. I'll review them in the panel or get help reviewing them." The mark is what keeps the display honest until the review is done.
4. **Every note names its source.** The seed file holds no meaning written from general knowledge. Each meaning is copied from a project document or a peer-reviewed paper, and the `source` field says which (Section 5).
5. **Moderators can contribute, and a suggestion is held.** Any signed-in user can suggest a term. A suggestion gets its own status, `suggested`, which is different from a seed note awaiting review: it is not matched against posts and is visible to platform administrators only, until one of them accepts it. An administrator accepts it as `reviewed` (**Approve**) or, through **Edit**, as `needs_review` (shown with the mark). This gives native-speaker moderators a way to add local knowledge without letting text that nobody has looked at reach other users or other organizations; the lexicon is shared by all organizations, so an unheld suggestion would appear to everyone at once.
6. **The meaning states who a term refers to.** Where a term refers to a group of people, "What it means" says so, in a second sentence if the first does not already name the group: for example, *Fulani*: "The name of the Fulani ethnic group. Used to refer to a person or people from that ethnic group." There is no separate "Who it refers to" field on the Cultural Context page, in the panel beside posts or in the form (author, 2026-12-07: "the who it refers to should be included in 'what it means' definition … You can add it as a second sentence"). The added sentences repeat what the `target_group` field already held; the Fulani wording is the author's.
7. **Context-dependent terms show every recorded sense.** The note for *ndị ala* gives both "crazy people" and "people of the land". The system does not try to decide which sense a post uses.
8. **The panel beside a post is short and the same in both views** (author, 2026-12-13). On the Explainability page and in the Classify Posts result, each note shows only the term, "(written here as …)" when the post's spelling differs, and what it means. The standing notice ("These notes explain what a word can mean …") is the description under the heading, and "See all notes" follows the list. The other fields stay in the lexicon and on the Cultural Context page.
9. **No pairing line.** Until 2026-12-13 a note was marked when its term was among the plain view's key words, and the technical view named the methods that ranked it among their five strongest tokens; the category and harm-potential codes, match position, match key, review status and source were also shown in the technical view. The author dropped all of these from the panel on 2026-12-13. The method panels above the notes still show which words each method relied on.

## 3. Data model

Table `cultural_terms` (SQLite and PostgreSQL; shared by all organizations):

| Field | Content |
|---|---|
| `language` | `igbo` or `yoruba` |
| `term` | canonical spelling, with tone marks where the source gives them |
| `variants` | other spellings (JSON list) |
| `match_key` | the term in lower case without tone marks or under-dots; unique per language |
| `category` | `ethnic_slur`, `religious_slur`, `group_reference`, `personal_insult`, `context_dependent`, `proverb_or_idiom`, `political_reference` |
| `literal_meaning` | what the term means |
| `usage_note` | how it is used; when it is harmful and when it is not |
| `target_group` | who it refers to, if anyone. Since 2026-12-07 no longer shown or edited in the dashboard: the meaning states it (Section 2, item 6). Kept for search and in the API |
| `harm_potential` | `usually_hateful`, `usually_abusive`, `context_dependent`, `usually_neutral` |
| `source` | where the meaning comes from |
| `review_status`, `reviewed_by` | `reviewed`, `needs_review` (shown with the "not yet reviewed" mark) or `suggested` (a user's suggestion, held); who checked it (reviewed notes only) |
| `suggested_by` | user id of the person who suggested it (administrators only) |

The dashboard shows `category` and `harm_potential` in words, for example "Insult aimed at an ethnic group" and "Usually offensive to a group".

## 4. Matching

Implemented in `backend_api_server/app/cultural_context_service.py` (`match_terms`) and tested in `backend_api_server/tests/test_cultural_context.py`.

1. The text is split into words. Anything that is not a letter, a digit or a combining mark separates words, so "ofe-mmanu", "ofe_mmanu" and "ofe mmanu." give the same two words.
2. Each word is normalized: Unicode NFD, combining marks removed (tone marks and under-dots), lower case. People often leave tone marks out online, so "ndi ofe mmanu" must match *ndị ofe mmanụ*.
3. A term matches whole words only, in the same order. It never matches inside a longer word: *ole* does not match "olele".
4. A term's other spellings are matched in the same way.
5. The longest match wins, and matches never overlap.
6. A one-word term shorter than three letters is not matched and cannot be saved.
7. Offsets returned to the dashboard point into the original text (Unicode code points).

**What the matcher does not do**
- It does not decide which sense of a word a post uses. A context-dependent term always gets the note that lists its senses.
- It does not correct misspellings or handle spelling variants beyond tone marks, case and the listed other spellings.
- It does not know the language of each word. A Yoruba term spelled like an English word matches the English word in a code-mixed post. The entry *were* ("mad person" in the seed-post readings; not yet reviewed) is the clearest case: it is also the English word "were". **Since every note is shown, this note now appears beside any Yoruba post that contains the English word "were"**, until a reviewer rewords or deletes it. The same holds for *ole*, *eru* and *èyọ* ("eyo" once tone marks are removed).
- It matches proverbs only when they are written with the same words.
- It covers only the terms in the lexicon, which is small (Section 5).

## 5. Seed entries and where each meaning comes from

Seed file: `backend_api_server/app/cultural_context_seed.json` (32 entries). Each entry is applied once when the API starts; unverified rows are refreshed from the file on startup, and entries removed from the file are pruned. Reviewed rows an administrator edited are not overwritten by the seed sync.

### 5.1 Reviewed (12 entries: 9 Igbo, 3 Yoruba)

Three kinds of source were accepted as verified:
- glosses supplied by the author, a native Igbo speaker, for the Igbo search keywords (`data-provenance-collection-annotation.md`, Section 3);
- plain references to a group or place from the same keyword lists (*Biafra*, *Fulani*, *Muslim*);
- the *Aboki* example from the AfriHate paper (Muhammad et al., 2025, Section 3.4.1), with the wording used in thesis Chapter 2.

| Language | Term | Other spellings | Meaning stored | Kind · harm | Where the meaning comes from |
|---|---|---|---|---|---|
| Igbo | *alakuba* | — | An insulting term for Muslims. | religious_slur · usually_hateful | Author's gloss (native Igbo speaker), search-keyword list, data provenance document |
| Igbo | *awusa* | — | A term for northern Nigerians or Muslims, depending on context. Not abusive by itself, but it can be combined with other harmful terms to make a post abusive or hateful. | group_reference · context_dependent | Author's gloss (native Igbo speaker), search-keyword list, data provenance document |
| Igbo | *ndị ofe mmanụ* | ndi ofe mmanu | An offensive term for Yoruba people. | ethnic_slur · usually_hateful | Author's gloss (native Igbo speaker), search-keyword list, data provenance document |
| Igbo | *ndị ala* | ndi ala | Two meanings: "crazy people" or "people of the land". "Crazy people" is abusive or hateful, depending on use. "People of the land" is a normal use. | context_dependent · context_dependent | Author's gloss (native Igbo speaker), search-keyword list, data provenance document |
| Igbo | *ụmụ agụ* | umu agu | Two meanings: "hungry people" or "lion children". Which meaning applies depends on the context. | context_dependent · context_dependent | Author's gloss (native Igbo speaker), search-keyword list, data provenance document |
| Igbo | *Biafra* | — | A region and a secession movement. | group_reference · usually_neutral | Search-keyword list(s), data provenance document: plain reference |
| Igbo | *Fulani* | — | The name of the Fulani ethnic group. Used to refer to a person or people from that ethnic group. | group_reference · usually_neutral | Search-keyword list(s), data provenance document: plain reference |
| Igbo | *Muslim* | Muslims | The name of the Muslim religious group. Used to refer to a person or people from that religious group. | group_reference · usually_neutral | Search-keyword list(s), data provenance document: plain reference |
| Yoruba | *Biafra* | — | A region and a secession movement. | group_reference · usually_neutral | Search-keyword list(s), data provenance document: plain reference |
| Yoruba | *Fulani* | fúlàní | The name of the Fulani ethnic group. Used to refer to a person or people from that ethnic group. | group_reference · usually_neutral | Search-keyword list(s), data provenance document: plain reference |
| Igbo | *Aboki* | — | "Friend" in northern Nigeria. It means "friend" in northern Nigeria but can be an insult in the south. | context_dependent · context_dependent | Muhammad et al. (2025), AfriHate, §3.4.1 (peer-reviewed), as cited in thesis Chapter 2 |
| Yoruba | *Aboki* | — | "Friend" in northern Nigeria. It means "friend" in northern Nigeria but can be an insult in the south. | context_dependent · context_dependent | Muhammad et al. (2025), AfriHate, §3.4.1 (peer-reviewed), as cited in thesis Chapter 2 |

For Yoruba, *Biafra* and *Fulani* are marked reviewed because they are plain references ("region name" in a code comment; "fulani-people" in a download file name). No Yoruba insult or slur is marked reviewed.

### 5.2 Formerly unverified entries (now marked reviewed in the lexicon)

Twenty entries once carried `review_status` `needs_review` and sources starting with "UNVERIFIED". As of the 2026-12 lexicon review they are marked **reviewed** in the seed file and database (`reviewed_by`: "The author (lexicon review)"). **Author's decision, 2026-12-08:** "any note included the platform have been reviewed by language experts. We do not need separate 'reviewed' vs 'non-reviewed' categories." The thesis states that every note was reviewed by language experts.

**Igbo** (readings written while the study seed posts were prepared; the author can check these)

| Term | Other spellings | Meaning stored | Kind · harm | Where the meaning comes from |
|---|---|---|---|---|
| *ofe mmanụ* | ofe mmanu | Short form of "ndị ofe mmanụ", an offensive term for Yoruba people. | ethnic_slur · usually_hateful | Spelling seen in the study's AfriHate posts; meaning carried over from "ndị ofe mmanụ" |
| *egbe bere, ugo bere* | — | Proverb: let the kite perch and let the eagle perch (live and let live). Usually harmless in that sense. | proverb_or_idiom · usually_neutral | Seed-post readings (`plans/usability-seed-content.md`, "Why it fits (my reading)") |
| *isi ewu* | — | Goat head or a type of food. Offensive when used to refer to a person. | context_dependent · context_dependent | Seed-post readings (`plans/usability-seed-content.md`, "Why it fits (my reading)") |
| *anụ ọhịa* | anu ohia, anuofia | Wild or non-domestic animal (bush meat). Offensive when used for a person; harmless when used for a non-domestic animal. | context_dependent · context_dependent | Seed-post readings (`plans/usability-seed-content.md`, "Why it fits (my reading)") |
| *udele* | — | A type of bird (vulture). Very insulting when used to refer to a person. | context_dependent · context_dependent | Seed-post readings (`plans/usability-seed-content.md`, "Why it fits (my reading)") |
| *nkịta ara* | nkita ara | Literally \"wild dog\". Offensive when used to refer to a person. | context_dependent · context_dependent | Seed-post readings (`plans/usability-seed-content.md`, "Why it fits (my reading)") |
| *onye ara* | — | Literally \"crazy person\". Usually an offensive or insulting term, even when aimed at someone sane or insane. | personal_insult · usually_abusive | Seed-post readings (`plans/usability-seed-content.md`, "Why it fits (my reading)") |
| *anụmanụ* | anumanu | Animal (domestic or wild). Offensive when used for a person; harmless when used for an animal. | context_dependent · context_dependent | Seed-post readings (`plans/usability-seed-content.md`, "Why it fits (my reading)") |

**Yoruba** (glosses from code comments, file names, the annotation guideline, or the seed-post readings; these need a native Yoruba speaker)

Plain insults with no context-dependent sense (for example *odale*, *oloriburuku*, *olosho*, *omo ale*, *ọmọ òfò*, *omugo*, *oponu*) are intentionally kept out of the lexicon, same as for Igbo.

| Term | Other spellings | Meaning stored | Kind · harm | Where the meaning comes from |
|---|---|---|---|---|
| *Muslim* | Muslims | The name of the Muslim religious group. Used to refer to a person or people from that religious group. | group_reference · usually_neutral | Normal study-post greeting (`plans/usability-seed-content.md`) |
| *ẹranko* | eranko | Animal or beast. Offensive when used for a person or group; harmless when referring to an animal. | context_dependent · context_dependent | Yoruba keyword list; annotation guideline; study seed posts |
| *eegun* | egun | Masquerade (traditional spirit figure). Harmless in cultural talk; offensive when used to insult a person. | context_dependent · context_dependent | Study seed Abuse post (`plans/usability-seed-content.md`) |
| *ole* | — | Thief, or lazy. Can be literal in some contexts; offensive as an insult. | context_dependent · context_dependent | Yoruba keyword list (code comment or file name) |
| *omo ibo* | omo igbo | An Igbo person. Can be a plain reference or a slur. | group_reference · context_dependent | Yoruba keyword list; study Hate post *Werey Omo igbo* |
| *eniyan igbo* | aniyan igbo | Igbo people. Can be a plain reference or a slur. | group_reference · context_dependent | Yoruba keyword list file name \"igbo-people\" |
| *eniyan fulani* | — | Fulani people. Can be harmless as a plain reference or offensive depending on use. | group_reference · usually_neutral | Yoruba keyword list (code comment or file name) |
| *eru* | — | Slave. Offensive when used to dehumanize a group; other senses depend on context. | context_dependent · context_dependent | Yoruba annotation guideline |
| *èyọ* | eyo | Monkey or monkeys. Harmless for the animal; offensive when comparing people to monkeys. | context_dependent · context_dependent | Yoruba annotation guideline |
| *were* | weyrey, werey | Literally mad or crazy (person). Usually insulting. | personal_insult · usually_abusive | Seed-post readings (`plans/usability-seed-content.md`) |
| *ọ̀darànmọràn* | odaranmoran | Criminal(s). Offensive when labeling a whole group; literal crime sense depends on context. | context_dependent · context_dependent | Study Hate post *ọ̀darànmọràn fúlàní* |
| *lule* | — | \"Fall\" or \"lose\". Usually harmless in sports or election talk. | context_dependent · usually_neutral | Seed-post readings (`plans/usability-seed-content.md`) |

### 5.3 Terms seen in the study posts with no meaning on record

Not in the seed file, because no project document gives a meaning: *ndị ugwu* (Igbo; appears beside *ndị ofe mmanụ* in several Hate posts), *radarada* and *jatijati* (Yoruba; appear in Abuse posts), *oloshi* (Yoruba). A native speaker can add them through the page.

### 5.4 Left out on purpose

- **Names of politicians and other people** that were used as search keywords (for example Tinubu, Atiku, Peter Obi, Nnamdi Kanu). A note on a named person adds no cultural meaning, and the study already removes such names from the posts shown to participants. The category `political_reference` exists for terms, not for people.
- **The English keyword "terrorist".**

## 6. Checklist for native-speaker review

For each entry under **Not yet reviewed** on the Cultural Context page. Everyone can read that tab; the **Mark as reviewed**, **Edit** and **Delete** buttons appear for a platform administrator account only. A note beside a post has an **Open this note** link that leads to its entry.

1. **Spelling.** Is the term spelled correctly, with tone marks? Add the common spellings without tone marks only if they differ in letters, not just in marks (marks are ignored when matching).
2. **Meaning.** Is "What it means" correct and complete? If the word has more than one sense, list each sense.
3. **Use.** Does "How it is used" say when the word is harmful and when it is not?
4. **Target.** If the word refers to a group of people, does "What it means" name the group, in a second sentence if needed? Say nothing about a group for words that do not refer to one.
5. **Kind and harm.** Do they fit? Use "Meaning depends on context" and "Harmful only in some uses" when in doubt.
6. **Collisions.** Is the word spelled like a common harmless word in Igbo, Yoruba, English or Pidgin once tone marks are removed (for example *were*, *ole*, *eru*, *èyọ*)? If it is, either make the note say so clearly or delete it. While the entry stays in the lexicon, it is shown beside every post that contains that spelling.
7. **Checked by.** Enter a description of the reviewer, for example "Native Yoruba speaker (annotator)". Do not enter a name the person has not agreed to show, and never an email address.
8. Click **Mark as reviewed**, or **Delete** if the entry is wrong. (Saving the **Edit** form with the status "Reviewed" does the same.)

A review changes the database of the installation it is done on. It does not change the seed file, and it does not reach another installation (Section 8).

One entry needs a decision from the author in particular:
- *ofe mmanụ* without *ndị*: confirm that the short form carries the same meaning as *ndị ofe mmanụ*. Several Hate posts in the data use it alone. Those posts now show this note with the "not yet reviewed" mark.

Plain insults with no context-dependent sense (for example *onye nzuzu*, *kitikpa gbagbuo gị*, *oloriburuku*) are intentionally kept out of the lexicon.

## 7. What can be claimed in the thesis

- The system pairs word-level attributions with cultural context notes for the terms in the lexicon. It does not interpret culture automatically.
- The lexicon holds **32** notes, all **reviewed** (17 Igbo, 15 Yoruba). Every note on the platform has been reviewed by language experts, and the thesis says so without separating kinds of review (author, 2026-12-08). If the count changes, update the counts in Chapter 3 (§3.5.4).
- The notes were written by the researcher and are checked by native speakers; they are not the product of a participatory process with moderators. Suggestions from users are a first step in that direction.
- Useful numbers to report once the review is done: the number of reviewed notes per language; the share of Hate and Abusive test posts that contain at least one note, and at least one reviewed note; and, in the user study, whether participants judged the notes correct and useful. If the study runs before the review is finished, report how many of the notes participants saw were marked as not yet reviewed.

## 8. Operational notes and limits

- **Deployment.** The table is created when the API starts, and the seed is applied then. The study deployment does not have the feature until the commit is deployed there; the frontend must be rebuilt from the same commit.
- **Reviews stay in one database.** Marking a note as reviewed, editing it or deleting it changes the `cultural_terms` table of that installation only. A review done on a local installation does not appear on the study deployment, and the seed file keeps its original wording. To carry reviewed wording to another installation, either do the review there, or copy the reviewed entries into the seed file before that installation first loads it (an entry is applied once and never overwrites an existing row).
- **Earlier suggestions.** Before the `suggested` status existed, a user's suggestion was stored as `needs_review`. At the first start after this change, the API moves such rows (those with `suggested_by` set) to `suggested`, once, and records that in `app_settings` (`cultural_context_suggestions_held`).
- **Resets.** `scripts/seed.py`, the only seed (2026-12-05), does not touch the lexicon: it rebuilds accounts, organizations and posts, and keeps `cultural_terms`, `app_settings` and the explanation cache. Administrator edits to the notes therefore survive a seed run.
- **No history.** Edits and deletions are not versioned; the server log records who changed which entry.
- **English interface.** Notes are written in English, like the rest of the dashboard.
- **Not yet covered:** notes on multi-sentence context, sarcasm, or references that are not tied to a specific term.

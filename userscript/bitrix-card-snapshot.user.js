// ==UserScript==
// @name         Bitrix Card Snapshot (Stage 1, read-only)
// @namespace    bitrix-card-fill
// @version      1.3.46
// @description  Snapshots the Bitrix admin product card form as JSON (read-only). Stage 2: can send the snapshot to the local echo bridge over WebSocket and log the reply. Stage 5: can request a fill_plan from the bridge, preview it as a per-field diff overlay with checkboxes, and apply checked values into the live form (DRY RUN: never clicks Save/Apply, saving stays owner-only). Modification Master pilot: parent-series → template → mod cards fill (local-only).
// @match        *://*/bitrix/admin/iblock_element_edit.php*
// @match        file:///*.htm*
// @match        file:///*.html*
// @grant        unsafeWindow
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_registerMenuCommand
// @run-at       document-idle
// ==/UserScript==
//
// Stage-1 test mode: the file:// @match lines above exist only so the script
// can be verified on a locally saved copy of a real card page
// (materials/card-edit-page-examples/AS-1050/*.htm opened via file://).
// On file:// pages the runtime allowlist check is bypassed with a
// "test mode (local file)" console note. No admin domain string may ever
// appear in this file (project Decision #4).

// v1.3.46 changelog (mod-master fill: target-row resolution + combined-column split, userscript-only):
// (1) The fill no longer depends solely on the owner-picked size select.
// The select still defaults to the «— выберите размер —» placeholder and
// an explicit pick always wins, but two assists close the «nothing
// changed» trap: (a) when the panel refreshes with no choice made, the
// target card's OWN row (PROP[104]/артикул-поле → NAME legs of the
// template anchor chain, exact-one-match only) is preselected as a
// suggestion — the owner still confirms by pressing fill; (b) pressing
// fill with the placeholder left runs the same resolution once and uses
// the row, syncing the select; no/ambiguous match keeps the explicit-
// choice error. (2) A picked row that EQUALS the stored template anchor
// while the target's article differs from the template card's is flagged
// honest amber on the description row (values would silently stay the
// template's — check the size choice). (3) Combined parent cells
// ('45 / 57', '120 / 200') become one virtual entry per slash-part, so
// the two template rows ('Минимальный…'/'Максимальный…',
// 'Рабочая…'/'Общая…') each claim their own half by value agreement
// (turning-tools L/l style); a part-count mismatch between the reference
// and target cells omits the entries (row stays unmapped, honest amber).
// (4) Label synonyms for the desc-table header match (desc path only):
// «минимальн*» counts as 'min', «максимальн*» as 'max' ('d1'/'d2' and
// 'конуса' were already inert noise). Turning-tools/slings mapping
// untouched (their labels carry neither stem, their cells hold no slash
// pairs).
// v1.3.45 changelog (mod-master template anchor: article-vs-any-column series-row match, userscript-only):
// The «Артикул» column of a series table holds EXACTLY the mod cards'
// article values (reamers: row cells carry 'ri.141.29' = the template
// mod's PROP[104], while the KEY column carries GOST designations like
// '2372-0172-1') — the anchor chain only matched the KEY column, so the
// article never matched and the v1.3.44 dims leg cannot reach this case
// either (the row's Z=9 is absent from the NAME, and the reverse-direction
// requirement fails). The anchor chain gains an article-any-column step
// right AFTER the PROP[104]-equals-key leg (its priority is unchanged)
// and BEFORE the NAME-substring leg: the mod's article value (PROP[104],
// else a live field labeled «Артикул» when PROP[104] is empty) meets ANY
// cell of a row by normalized equality (whitespace-stripped,
// case-insensitive). EXACTLY ONE matching row wins (provenance
// templateSizeD_source 'series_row_article_col'; panel/fill paths treat
// it as table-backed like 'series_row_numeric'/'series_row_dims'); zero
// or several matches fall through to the existing legs and picker
// (behavior unchanged). The anchor value stays the matched row's KEY
// (key-fallback size value, anchorIdx+anchorKey replay at fill time —
// per-mod fill needs no new code: the fill-time target row is
// owner-picked from the size select, so there is no separate fill-time
// auto-matcher to wire).
// v1.3.44 changelog (mod-master template anchor: dimension-sequence series-row match, userscript-only):
// GOST/designation-keyed series (reamers: keys '2372-0172-1' never occur
// in the mod NAME; the template mod's PROP[104] is an article like
// 'ri.141.29' matching no key, and the NAME carries DIMENSIONS
// ('Ø55 мм 45х57х120х200 мм') the v1.3.43 load-key numeric leg cannot
// reach) failed the anchor chain with the row-picker error even on a
// fresh series memory. The anchor chain gains a dimension-sequence step
// AFTER the v1.3.43 numeric leg (priorities unchanged) and BEFORE the
// picked-row picker: the NAME's numeric tokens in order (hyphenated
// code tokens skipped) must ALL occur among the row's cell numbers with
// first occurrences in the NAME's order, AND every row number must
// occur among the NAME's (so a NAME missing one dimension does not
// match a partial row); letter-bearing cell tokens are designation
// codes and never count as numbers. EXACTLY ONE matching row wins
// (provenance templateSizeD_source 'series_row_dims'; panel/fill paths
// treat it as table-backed like 'series_row_numeric'); zero or several
// matches fall through to the existing picker (behavior unchanged).
// The anchor value stays the matched row's KEY (key-fallback size
// value, anchorIdx+anchorKey replay at fill time — per-mod fill needs
// no new code: the fill-time target row is owner-picked from the size
// select, and the stored dims anchor replays via the existing chain).
// v1.3.43 changelog (mod-master template anchor: numeric series-row match, userscript-only):
// PROP[798]-less cards on pure-number series (sling load tables keyed
// '0,63'/'2,0' — NOT article-shaped: MODM_ARTICLE_RE rejects the comma)
// could still reach the row-picker error with a fresh series (dot-key
// vs comma-NAME, unit-suffixed keys). The anchor chain gains a numeric
// step AFTER the article/name-token match (their priority unchanged)
// and BEFORE the picked-row picker: the NAME's unit-aware load token
// (modmNameUnitNums, v1.3.41 — '0,63' from '0,63 т'; bare designation
// digits like 'УСК 1' ignored) meets the KEY column by normalized
// numeric equality (comma→dot, spaces/units stripped, float compare:
// '0,63' == '0,63 т' == '0.63'), plus a verbatim normalized-prefix
// accept as backstop ('0,63' vs key '0,63 т'; digit-continued prefixes
// like '20,0' for load '2' rejected). EXACTLY ONE row wins (provenance
// templateSizeD_source 'series_row_numeric'; panel/fill paths treat it
// as table-backed like 'series_row'); zero or several matches fall
// through to the existing picker (behavior unchanged). A digits-only
// NAME or a GOST-keyed pre-v1.3.39 series memory still needs the
// picker / a series re-remember.
// v1.3.42 changelog (mod-master desc table: plain cells, userscript-only):
// The template card may carry centered size-table cells (copied exemplar
// formatting); the owner wants PLAIN cells. After the in-place value
// replacement, modmBuildDesc now strips centering from that table's
// <td>/<th> cells: align="center" removed, text-align:center declarations
// dropped from the cell style (other style declarations stay; an emptied
// style attr is dropped). Table-scoped only — the centered
// drawing-placeholder <p> and <h2> styles stay untouched.
// v1.3.41 changelog (mod-master desc table: unit-aware NAME values +
// GOST-anchored same-titled columns, userscript-only):
// (1) The v1.3.40 NAME fallback read the NAME's first/second number IN
// ORDER — a designation digit («УСК 1») poisoned both slots
// («грузоподъемность» took «1», «рабочая длина» took «0,63»). Slots
// are now read BY UNIT: a number with «т»/«т.» is the load capacity,
// a number with «м» (never «мм», never after a diameter context) is
// the working length; bare designation numbers are ignored. A name
// with no unit tokens at all keeps the legacy positional rule.
// (2) A template row whose VALUE cites a standard number («8,1 (ГОСТ
// 7668-80)») now pins to the parent column carrying the SAME number
// in its combined header (leading-number agreement required) — never
// to a same-titled sub-column with a different number by position; a
// cited number no header carries falls back to normal scoring, and a
// number-less row against standard-distinguished sub-columns stays
// untouched (honest, no guessing).
// v1.3.40 changelog (mod-master desc table: NAME fallback for unmatched rows, userscript-only):
// of the 4 owner-spec sling rows, «Грузоподъемность» and «Рабочая длина»
// have no parent-column backing — their values ride the mod NAME itself.
// A template row with NO mapped parent column whose hard-canon label
// holds «грузоподъемн» now takes the live NAME's FIRST numeric token
// («СКП 1,0т 2м» -> «1,0»); one holding «длин» (but NOT «петл», so an
// unmatched «Длина петли» row is never filled with the working length)
// takes the SECOND («СКП 1,0т 2м» -> «2»). Comma and dot decimals both,
// appearance order (extends the v1.3.32 NхM token idea to plain
// sequential numbers). The template cell's own number span is replaced
// in place, so its unit/suffix survives («1,0 т» -> «0,63 т»,
// «1,0» -> «0,63»). No token for the wanted slot, or no number in the
// cell -> the row stays untouched (honest, never invented). Rows that DO
// map to a parent column keep the v1.3.28 column behavior untouched
// (диаметр троса/длина петли path unchanged), as does the v1.3.32
// mapped-cell NAME fallback (complement, not replacement). A filled row
// counts as matched — the value is this mod's own NAME data, not the
// reference's stale number.
// v1.3.39 changelog (merged-header parent tables, local mod-master):
// modmParseParentSizes now treats the consecutive leading all-<th> rows
// as the header block (was: first <tr> only): colspan repeats the header
// text across the spanned slots, rowspan carries the label down, and each
// data column label combines its stack top-down ('Грузоподъемность, т —
// Прямой подъем (1 т)'; rowspan-only columns keep the single label). Data
// rows = remaining <tr> rows holding <td> cells (data colspan repeats the
// cell text; mid-table all-<th> rows are skipped as structure). Without
// this the second header row counted as data: its ГОСТ cells are
// code-like, key detection picked that column, the article gate skipped
// all real rows → 'Таблица размеров не распознана: строк 1 (нужно ≥3)'
// on the sling parent. Single-header tables parse exactly as before.
// v1.3.38 changelog (plain composer, userscript-only):
// neutral («нейтральные товары», no series/modifications) cards get the
// same compose-quality path as parents: a second toggle
// «Составить описание» in the «Источники» bar (payload
// owner_compose_plain, storage bcf5ownercomposeplain:<cardId>), mutually
// exclusive with «Составить родителя». The owner-URL cap is dynamic:
// 12 while «Составить родителя» is ON (one link per future
// modification), else 5 (plain cards — compose or regular fill; the
// owner won't have more sources for such products). Poll ceiling 120
// (~20 min) applies while EITHER compose toggle is ON; the give-up
// overlay reads «План для родителя …» vs «План с описанием …»
// accordingly.

// v1.3.37 changelog (compose poll ceiling, userscript-only):
// parent-compose cards («Составить родителя» ON) now poll up to 120
// tries (~20 min, covers the ~650 s server-side compose + margin)
// instead of the normal 45 (~7.5 min); the give-up overlay on such
// cards reads «План для родителя … за ~20 минут». Normal cards keep
// 45 tries and the old wording. The ceiling is picked per card via
// the existing ownerComposeIsOn(cardId) accessor (checkbox first,
// bcf5ownercompose:<cardId> storage fallback).
// v1.3.36 changelog (bridge rich-text fallback + canonical routing +
// SEO INHERITED-twin fix, userscript-only):
// applying an IPROPERTY_TEMPLATES[…][TEMPLATE] value now ALSO ensures
// its [INHERITED] twin checkbox is CHECKED (override for this element,
// inheritance OFF — native click so the inline Bitrix onclick runs,
// setter+change fallback; best-effort, never fails the apply). Reason:
// with inheritance ON (twin unchecked) Bitrix drops the per-element
// template on save — the applied value silently vanished («через раз»:
// customized cards kept it, inheriting cards lost it). Spec-wording
// note: CHECKED is the keep-the-value state (hidden-Y + checkbox-N
// pair; saved owner pages show checked twins next to custom text) —
// unchecking would re-enable inheritance and lose the value.
// the composed-plan DETAIL_TEXT / «Особенности» / SEO flakiness
// («поле-редактор не найдено», visual-editor missing/unready in source
// mode): the bridge applyRichText path now mirrors the mod-master desc
// writer — editor first, then the shared textarea fallback
// (richTextareaFallback: bxed_<id> / exact-name / canonical-PROP
// textarea lookup, native setter + input/change with bubbles,
// editor-aware read-back verify). Only BOTH paths failing reports
// manual; a fallback write under an owned editor still reports
// needs_manual (never a fake ok — the save may prefer editor content).
// Same fallback now serves verbatim PROP_468__/PROP_506__ ids.
// Routing: canonical PROP[468]/PROP[506] (the agent sometimes emits
// them, the bridge validator tolerates them) join the rich-text path
// instead of dead-ending in the dropdown fallback; every other
// canonical id keeps today's behavior. SEO
// IPROPERTY_TEMPLATES[…][TEMPLATE] ids verified plain-text (no editor
// dependency) — unchanged. DETAIL_TEXT_TYPE untouched.
// modmApplyDescTextarea delegates write+verify to the shared core
// (its messages unchanged).
// v1.3.35 changelog (structural ids immune to label locks, userscript-only):
// root cause of DETAIL_TEXT silently stripped as "locked" since v1.3.21:
// the rowLabel fallback leaks admin-page chrome (a ~2597-char dump
// containing «Внешние сервисы») into DETAIL_TEXT's label, and that dump
// matches the v1.3.21 labelPattern /код товара|внешн/i — so DETAIL_TEXT
// arrived locked:true on every catalog card and the bridge stripped the
// composed description. isLocked now (a) skips ALL labelPattern rules
// for the fixed structural ids DETAIL_TEXT/_TYPE, PREVIEW_TEXT/_TYPE,
// DETAIL_PICTURE, PREVIEW_PICTURE (named STRUCTURAL_FIELD_IDS list;
// namePattern rules stay fully in force for every id) and (b)
// belt-and-braces, matches no labelPattern when the label is longer than
// MAX_LABEL_CHARS_FOR_LOCK (200 chars — a real row label is never that
// long). Prior bans (NAME, CODE, PROP[555/359], XML_ID/EXTERNAL_ID,
// CML2_BAR_CODE, CAT_BASE_QUANTITY, article/barcode/stock labels)
// unchanged; snapshot/apply gates re-check the same isLocked, so the fix
// takes effect on the next Send after the update.
// v1.3.34 changelog (parent composer owner bar, userscript-only):
// (a) the «Источники» input is now a multi-line textarea: 1 row tall by
// default (as compact as the old input), expands to 4 rows on focus or
// when it holds >1 link, collapses back on blur when <=1 link. Same
// storage key 'bcf5ownerref:<cardId>'; parsing unchanged (split on
// commas/whitespace/newlines, http(s) only) except the cap is now
// dynamic (v1.3.38): 12 while «Составить родителя» is ON (was 5,
// matches the bridge PIPELINE_MAX_OWNER_URLS default), else 5
// (bridge PIPELINE_MAX_PLAIN_URLS).
// (b) NEW checkbox «Составить родителя» in the same bar (tooltip:
// links = future modifications, the pipeline composes a parent
// description with a size table over all of them): persisted per card_id
// ('bcf5ownercompose:<cardId>', default off); when ON, snapshot() adds
// top-level owner_compose_parent:true (absent otherwise, so old
// snapshots are byte-identical). (b2, v1.3.38) second checkbox
// «Составить описание» for neutral products (no series): persisted per
// card_id ('bcf5ownercomposeplain:<cardId>', default off), mutually
// exclusive with the parent toggle; when ON (and the parent toggle is
// off), snapshot() adds top-level owner_compose_plain:true. (c) Below the textarea the parsed links
// render as numbered lines with a × delete each (removing rewrites the
// textarea + storage). The bar stays slim (max-width 280px) and keeps
// its bottom:104px anchor so it never overlaps the Модификации button.
// v1.3.33 changelog (mod-master real-data fixes, userscript-only):
// two fixes from the owner's live SVJCR snapshot. Fix 1 (generic variant
// inference, «Диаметр державки (мм)» 25 went manual): (a) the
// canon-substring branch of modmValueScore now needs a WHOLE
// alphanumeric token of the longer value ('25' no longer meets '125' or
// '250'; identical strings still agree); pure numbers still use numeric
// equality. (b) When the generic inference still ends ambiguous for a
// text/link/textarea entry, a small documented header->keyword table
// (MODM_SEMANTIC_COLRULES) disambiguates by the field label's meaning
// (диаметр+державка/хвостовик -> the 'ød' column, наименьший or
// диаметр+отверстие -> 'ødmin', длина -> L/l with a numeric tie-break,
// высота -> h, ширина/толщина -> s, угол/α -> α, пластина -> the plate
// column): exactly one semantic hit -> tier A, pre-checked, with a
// «(по смыслу названия поля)» note; still ambiguous -> manual as before.
// Fix 2 (dots -> commas in designation strings): modmConvertNotation now
// converts ONLY dimension-like values (at least one digit, no letters
// outside M/m/Х/х/x/X) — 'VC.. 1103..' passes through VERBATIM while
// '2.0 x 20', 'M8+M10', '11,0' convert as before.
// v1.3.32 changelog (mod-master variant characteristics, owner re-spec):
// two mapping rules. Rule 1 (designation, «Размер пластины»): an entry
// whose label hard-canon holds «размерпластины» maps to the KEY column
// REGARDLESS of field type (text AND select); the value is the LAST
// whitespace-separated token of the row key raw value ('S20R-DCLNL 12'
// -> '12'). Sanity: the reference row's last token vs the template value
// (selects try the picked option text too) — agree -> tier A, mismatch ->
// tier B with a note. A designation-mapped SELECT resolves the target
// token to a live option by hard-canon (text or value); no option ->
// tier B manual «в списке нет значения "<cell>"» (a non-option value is
// never written — applySelect refuses it honestly). Rule 2 (generic):
// a NON-select entry whose value matches EXACTLY ONE reference-row column
// -> tier A even with zero label overlap (v1.3.31 gave tier B there);
// several candidates keep the v1.3.31 rank (label-overlap, uniqueness,
// valueScore): a clear overlap lead -> tier A, else ambiguous (verbatim
// copy flagged manual). NAME fallback: a mapped entry whose TARGET cell
// is empty takes the number from the live mod NAME «NхM» («20х200»:
// «диаметр» -> first = 20, «длин» -> second = 200); no pattern ->
// tier B manual. The name never overrides a non-empty cell. Common
// fields (incl. all selects outside rule 1) still copy verbatim —
// no new code. Panel line keeps the mapping report with the rule name
// per entry («колонка …», «код обозначения (последний токен)»,
// «из названия»). Legacy anchorless templates whose only entries are
// designation ones resolve the reference row by the key's last token
// (no value rows to agree on).
// v1.3.31 changelog (mod-master copied fields: variant characteristics
// from the size-table columns): some card fields differ per modification
// and their values live in the parent's size-table columns. For each
// tpl.filled entry (text/link/textarea only — selects never map, they stay
// plain verbatim copies) candidate columns are those where
// modmValueScore(entry value, reference row cell) > 0 (numeric equality
// after normalization, else canon-substring either way). Candidates rank by
// label-overlap (modmHeaderScore of the entry label — strongest signal),
// then uniqueness (columns matched by fewer other entries first), then
// valueScore. One candidate -> MAPPED (overlap>0: tier A, pre-checked with
// a «значение из колонки» note; else tier B, unchecked with a «похоже… —
// проверь» note); several with a clear overlap lead (best>second, best>0)
// -> mapped tier A; several with no lead -> NOT mapped (today's verbatim
// copy, flagged manual with an ambiguity note — the reference value would
// be wrong for this mod). No candidate -> today's verbatim copy (common
// field). Mapped rows propose the TARGET row's raw cell verbatim through
// the existing canonical-code field resolution; mapped link rows carry no
// directory id, so they stay manual («id справочника подберите вручную»).
// The reference row is the stored anchor, else the series row best
// agreeing with the filled entries' own values
// (modmResolveTableRefRowByValues over entry label/value pairs). Mapped
// entries are listed in the preview status line («Характеристики из
// таблицы», first 5 + '…'). All hard rules untouched (PROP[104]/555/359/
// 798/802/266 bans, system labels, PROP[14] copy-when-empty, no-appends,
// name-based swap).
// v1.3.30 changelog (mod-master parent link copied when empty — v1.3.29
// ban reverted per owner: she fills the parent id on the template mod
// herself, fresh mod cards arrive with PROP[14] empty): PROP[14]
// «Родительский элемент» is COPIED from the template card into EMPTY mod
// fields again. MODM_TPL_BANNED_PIDS loses '14', so the entry is
// harvested into tpl.filled and rendered as a fill row; a filled PROP[14]
// is never overwritten (generic only-when-empty copied-rows rule), and
// the existing link-type apply path carries the id (linked/search
// display handling as for other link fields). Template remember still
// READS the live PROP[14] field directly for parent resolution.
// v1.3.29 changelog (mod-master parent link never proposed):
// PROP[14] «Родительский элемент» is a system link (each mod already
// points to its parent) and is NEVER proposed: MODM_TPL_BANNED_PIDS gains
// '14', so it is never stored in tpl.filled at harvest and never rendered
// as a fill row (defense in depth via modmIsTplEntryExcluded, shared by
// both paths). Template remember still READS the live PROP[14] field
// directly for parent resolution — read only, never written.
// v1.3.28 changelog (mod-master description: joint header+value table
// mapping — verbose template row labels map to terse parent columns):
// the strict-equality header match is gone (it compared the template
// row label to the parent header verbatim, so a verbose template table
// matched 1/9 columns and — with tableMatched=1 — the zero-match amber
// never fired: silent wrong values). A template row now maps to a
// parent column when the header AGREES (the column's distinctive hard
// tokens — lowercase, tags stripped, letters+digits only, filler like
// 'мм' excluded as shared by >= 3 columns — found in the row label,
// +1 when the column's full canon is a label substring) AND the value
// AGREES with the REFERENCE row's cell (both plain numbers: equal
// within 1e-9, so '9,0' == '9'; otherwise canon-substring either way,
// so '0602' meets 'CC.. 0602.. (ромб 80°)' even when one side parses
// as a number; empty: no match). Competing claims lose by lower valueScore, then lower
// headerScore; each row/column maps at most once ('L, мм' vs 'l, мм'
// share the hard canon 'lмм' — only the values 125 vs 22 tell them
// apart). The reference row is the stored anchor when it resolves,
// else the series row whose cells best agree with the template's own
// values (summed over rows). Mapped rows take the TARGET row's cells
// (key column included; notation conversion as before); unmapped
// template rows stay UNTOUCHED, parent columns without a row are
// skipped — rows are still never added. Zero pairs keeps the
// description with the v1.3.26 amber note (no-drop). Template row
// labels may now be any verbose phrases — no column-name unification
// needed. <p> swap strategies, copied fields and all hard exclusion
// rules untouched.
// v1.3.27 changelog (mod-master description: bold-proof table match):
// size-table column headers wrapped in <b> (visual-editor bold) broke
// the description-table update on a live run — zero header matches, the
// values stayed at the reference's numbers with the v1.3.26 amber note.
// Header/value reads now go through an explicit tag strip
// (modmStripTags: <...> removed, &nbsp;/&#160; to space) at every point:
// parent harvest cells, template row-header read, and both sides of the
// normalized comparison (so series memories whose stored headers still
// carry raw markup match too). modmNormKey delegates to the same strip,
// so every header comparison ({Header} NAME tokens, size/inch column
// lookup included) is tag-insensitive. In-place-only, no appends and
// the zero-match amber are unchanged; swap strategies and the template
// capture path needed no change (tag-aware <p> windowing verified).
// v1.3.26 changelog (mod-master description: table in-place only, no
// appends): the v1.3.16 generic-table rework appended parent columns with
// no template-table row as styled clones — on series whose template
// headers don't cover every parent column this glued extra rows onto the
// template table instead of just replacing values. The append path is
// removed entirely: per-column update replaces the VALUE cell of the
// matching template row only (notation conversion and the «Размер» '-'
// → size rule unchanged); unmatched parent columns are skipped,
// unmatched template rows stay untouched. Zero header matches with a
// table present keeps the description (no-drop) but marks
// needs_manual_review with an amber note («колонки таблицы описания не
// совпали с таблицей родителя — обновите таблицу вручную»). Hard rule:
// the description table is updated by value replacement only, rows are
// never added.
// v1.3.25 changelog (mod-master description: name-based size swap first,
// NAME only-when-empty): strategy 1 for the first-paragraph size swap is
// NEW and name-based — the reference card's NAME (tpl.refName, stored
// verbatim at remember time, ends trimmed, capped at 500 chars) supplies
// the old size span(s), the TARGET card's live NAME input supplies the new
// one. Spans are whole-token 1..3-number x-joins ('10х125 мм', latin
// x/X, × U+00D7 or cyrillic х/Х in any case, optional spaces around,
// optional trailing мм/mm), longest window wins, canon reuses the v1.3.24
// size canon; reference↔target spans pair by number-count in order of
// appearance and the paired target span is spliced verbatim (her exact
// name formatting, Cyrillic х kept) with the same tag-aware
// first-<p>-then-others windowing, edge-punct tolerance and canon verify
// as strategy 2. A bare single number in a name is too ambiguous, so
// singles run only when NO x-form exists in either name, must carry
// мм/mm, and swap only into suffixed desc spans (single-digit never).
// Empty/unresolvable target NAME falls through to strategy 2 (v1.3.24
// table composition, now second) then strategy 3 (v1.3.23 designation
// code, now last); total fail keeps the description with an amber note
// preferring the target name size («впишите размер … из названия этой
// модификации в описании вручную»). NAME row: emitted only when the
// target NAME input is empty — a filled NAME is never touched (the fill
// summary reports «имя уже заполнено»). Old templates (no refName key)
// stay valid and flow straight to strategies 2/3.
// v1.3.24 changelog (mod-master description: size-composition swap,
// visual-mode template remember): strategy 2 for the first-paragraph size
// swap — when the template description carries a SIZE composed of table
// columns ('10х125 мм' from O10/L125) instead of the designation code,
// the reference row's numeric cells (table column order, key column
// excluded) form candidate compositions (3-col, then 2-col, longest
// first); the template text (first <p> first, then the other <p>s —
// tables excluded, the per-column updater owns them) is scanned with the
// same whole-token 1..6 windowing as strategy 1, canon-compared
// (spaces/dashes stripped, x/variants unified, unit stripped); the match
// records the text's separator character, spacing and unit suffix, and
// the new row's SAME columns are joined in the SAME style ('12х150 мм').
// Single-column candidates run only when no multi-column candidate
// matched anywhere (suffixed spans preferred, bare spans first-only,
// single-digit bare never). A span whose parsed numbers do not re-join
// to the candidate canon never swaps (kills cross-token false joins like
// '12 5' = '125'). Strategy 1 (designation-code swap) is untouched and
// runs first. Total fail keeps the built description, needs_manual_review
// and an amber note («размер в описании замените вручную: было …, стало
// …»; nothing matched at all: «впишите размер <…> …»). The template
// remember reads DETAIL_TEXT editor-aware (visual mode kept returning an
// empty textarea) and stores the reference row identity (anchorKey/Idx)
// for strategy 2 (old templates re-resolve by size/key at fill time).
// v1.3.23 changelog (mod-master description: swap-fail no longer drops,
// text-mode write): first-paragraph size swap is whitespace/dash-
// insensitive (modmCanonCode compare — stored anchor 'S12M-SCLCR06' now
// matches the raw template 'S12M-SCLCR 06'; every hit in the first <p> is
// swapped to the new row's RAW text, table spacing kept; the verify step
// is canon-compared too). A failed swap NO LONGER drops the description:
// the built HTML stays in the preview with an amber note naming both
// values, unchecked (unchecked-for-manual convention — check it yourself
// after fixing the size by eye; the old apply block is gone). DETAIL_TEXT
// apply tries the editor path first, then writes straight into the field
// (native setter + input/change, bubbles) with editor-aware read-back —
// source mode needs no switching; only both paths failing reports fail.
// DETAIL_TEXT_TYPE untouched. All exclusion/hard rules untouched.
// v1.3.22 changelog (canonical copied-field resolution): prop field
// names embed the element id (PROP[32][268533:32] on the reference vs
// PROP[32][268536:32] on the mod), so the stored verbatim name never
// matches the target card — copied rows now resolve by CANONICAL prop
// code (modmCanonFieldName: PROP[32][…] → PROP[32], mangled
// PROP_32__… → PROP[32], plain names verbatim — a port of bridge
// snapshot_code), tie-breaking multiple matches by live label. Rows use
// the resolved element's real name/label for preview and apply; NAME and
// DETAIL_TEXT paths are unchanged (template-built, verbatim field ids).
// A field missing on this card is an honest unchecked manual row («поле
// не найдено на этой карточке»). All exclusion rules untouched.
// v1.3.21 changelog (1C/system code fields never touched, owner hard
// rule): LOCKED_FIELDS gains PROP[555] «Код товара для поиска» and
// PROP[359] «Штрих код» (bracket + mangled PROP_555__/PROP_359__ forms),
// XML_ID/EXTERNAL_ID «Внешний код», and label /код товара|внешн/i —
// these arrive locked:true in every snapshot, so the bridge locked-strip
// never proposes them anywhere. Master copy path: hard-banned pids
// {555, 359}, MODM_TPL_BANNED_NAME_RE (XML_ID/EXTERNAL_ID + both prop
// forms), label denylist additions «код товара», «внешн», plus a broad
// rule — any label containing «код» is excluded (documented: 1C/system
// codes; «Символьный код» stays covered too). PROP[104] rule unchanged.
// v1.3.20 changelog (copy-from-reference fill): «Запомнить шаблон
// описания» additionally harvests tpl.filled — every non-empty live field
// of the reference card except locked/articul (PROP[104], NAME, CODE,
// barcode, stock), NAME/DETAIL_TEXT(/_TYPE)/PREVIEW_TEXT, system/price/
// stock/link-list fields (label denylist + CML2_|CAT_|OFFER_ names) and the
// hard-banned 798/802/266 (owner rule) — capped at 60 entries. Fill no
// longer renders series.common rows (harvest still stores them,
// deprecated); instead each tpl.filled entry becomes a row only when the
// same field on the mod is empty (pre-checked, live card label, existing
// text/select/link writers). Old templates without tpl.filled show an
// honest re-harvest hint. PROP[104] is never written in the master path.
// v1.3.19 changelog (master-fill scope cut, owner hard rule): «Заполнить
// как модификацию» no longer writes PROP[104] (articul — ALWAYS manual,
// the v1.3.16 re-add is reversed), PROP[798] (clamp size legacy),
// PROP[802] (legacy service flag) or PROP[266] (clamp type legacy). Per-mod
// fill is now NAME (template) + DETAIL_TEXT (template + row) + common rows
// ONLY for the remaining {32, 33, 47} entries where the parent/series
// carries a value AND the mod's current value is empty; an already-filled
// mod prop produces no row at all (no «уже заполнен» rows). Common-row
// labels come from the LIVE card field (rowLabel of the resolved
// input/select; the hardcoded def.label is only a fallback when the field
// is absent). Template remember still READS PROP[104]/PROP[798] as size
// anchors (v1.3.17 logic untouched) — reads only, never writes. PROP[104]
// is never written in the master fill path (hard owner rule).
// v1.3.18 changelog (empty common props never block): «Запомнить данные
// серии» no longer errors on empty parent-common props — all 4 keys are
// stored (empty ones as value:null) and the series saves whenever the
// table part is valid; the success message lists skipped fields in one
// line («Общие поля: … ✓, … — не заполнено у родителя (пропущено)»,
// short labels derived from MODM_COMMON_PROPS). Fill side unchanged:
// null commons already render as amber/manual, unchecked, never blocking.
// v1.3.17 changelog (template without PROP[798]): «Запомнить шаблон
// описания» no longer hard-requires PROP[798] — when it is empty the size
// anchor comes from this card's series table row: PROP[104]-equals-key,
// else NAME-contains-key (whitespace- and dash-tolerant, longest key
// wins), else the fill-mode size select acts as a row picker (pick the
// row + click «Запомнить шаблон описания» again to complete). No stored
// series for the parent → clear order-guiding error (series first, then
// template). The store gains templateSizeD_source ('prop798' |
// 'series_row' | 'picked'); all consumers only read templateSizeD
// (semantics unchanged).
// v1.3.16 changelog (column-agnostic series): the parent size table is no
// longer recognized by column names — the LARGEST table in DETAIL_TEXT
// wins (needs >= MODM_TABLE_MIN_ROWS = 3 data rows); the key column is
// detected automatically (code-like column wins, else the first >=50%
// non-empty column, else column 0 — a port of bridge/series_fill.py
// detect_key_column). Rows are stored generic ({key, cells, keyLike}
// + keyHeader) instead of named fields; legacy named-field memories are
// migrated on load via modmNormalizeRow. The article regex gates only
// code-like keys; other tables use a >25% skipped gate (code-like keeps
// >10%). Fill: PROP[104] is offered again (key value, code-like keys
// only), PROP[798] comes from the «размер» column or falls back to the
// key, NAME supports any {Column header} token, the vertical «Размеры»
// table is rewritten per-column (all columns incl. key). Picker values
// are row indexes (duplicate-key safe).
// v1.3.15 changelog (rich-editor read fix): snapshot() no longer trusts a
// stale/empty textarea at face value — when the value is empty, it asks the
// live BXHtmlEditor instance (same Get-lookup the writer helpers use) for
// the real content and uses that instead (try/catch, textarea fallback).
// Fixes empty DETAIL_TEXT on cards open in visual mode. Nothing else changes.
// v1.3.14 changelog (compact owner-sources bar): visible label is now
// just «Источники» (input tooltip kept); the bar is a slim one-row flex
// strip (max-width 280px, 11px font, ~20px input) instead of the large
// 400px block. Parse/persistence/payload key untouched.
// v1.3.13 changelog (owner reference URLs): fixed bar «Источник от
// хозяйки (необязательно)» — one-line input accepting several manufacturer
// product-page URLs (comma/space/newline separated); stored per card_id in
// window.localStorage ('bcf5ownerref:<cardId>', same bcf5-family convention
// as the mod-master store) so a reload keeps it; empty is fine and changes
// nothing. snapshot() always carries top-level owner_source_urls (http(s)
// only, garbage tokens dropped, max 5, each max 500 chars). Overlay,
// writers and mod-master logic untouched.
// v1.3.12 changelog (article internal whitespace + longer vendor codes):
// article cells are normalized FIRST (all whitespace — spaces/nbsp/tabs —
// stripped, e.g. '512 12' → '51212'), THEN validated against
// MODM_ARTICLE_RE, now widened to 4-24 chars (was 4-12) so long vendor
// codes like 'TR200-220M12HDR41' (17 chars) no longer trip the >10% gate;
// the normalized string is the stored row.article key, the raw cell text
// stays in row.articleRaw (only when it differs) for honest display and
// log lines. Column mapping stays header-driven (article column only) —
// a numeric sizeD-range-looking cell never reaches this pattern.
// v1.3.11 changelog (alphanumeric articles + honest gate diagnostics):
// MODM_ARTICLE_RE widened from /^\d{4,7}$/ to letters+digits (Latin and
// Cyrillic, optional internal hyphens), 4-12 chars with at least 2 digits
// — letter-prefixed codes like 'NA002027' no longer kill the series;
// the >10% bad-row gate now lists up to 8 skipped rows (was 5) and, on
// reject, reports recognized/total counts plus a note to tell the
// developer what the articles look like (cyrillic/latin/other).
// v1.3.10 changelog (plain <li> in generated descriptions, owner rule):
// modmBuildDesc post-processes the built HTML: strips
// style="text-align: justify;" from <li> opening tags ONLY (<p>/<h2>/<ul>
// keep their justify) — quote/spacing/case variants tolerated, style in any
// position within the tag; no match → html unchanged (honest).
// v1.3.9 changelog (inch token from the series row in NAME):
// series header match for the inch column widened from exact 'размер' to
// contains-'размер'-and-not-'диаметр' (the real header is 'Размер(inch)',
// which the exact match never caught — row.inch was always ''); template
// harvest finds the template card's own row in the stored parent series
// (normalized PROP[798] match) and replaces its inch token in the NAME
// template with '{INCH}' (canonical-quote compare, 1:1 splice; dash/empty
// inch, no row match, or token absent from NAME → no {INCH} key — NAME
// stays {SIZE}-only); modmBuildName swaps '{INCH}' for the chosen row's
// inch (canonical '"') or drops it with one adjacent space when the row
// inch is empty/'-'/absent; legacy templates (no {INCH}) keep the
// template's literal inch (unchanged, honest).
// v1.3.8 changelog (fill-time sizeD normalization, legacy memories safe):
// modmBuildRows normalizes row.sizeD via modmNormSizeD at the point of use
// (PROP[798] item.value + modmBuildName arg) — pre-1.3.7 series records
// ('25 - 32' style) flow raw from localStorage, so harvest-time parsing
// alone was not enough; stored records are NOT rewritten, re-harvest
// is not required.
// v1.3.7 changelog (correct articul + dash-normalized size in NAME):
// series sizeD normalized at parse (modmNormSizeD: en/em dashes → '-',
// whitespace around dashes removed — '25 - 32' → '25-32'; ONLY the sizeD
// column, inch tokens like '1 - 1/4"' untouched); template PROP[798]
// normalized the same way at harvest + flexible dash-tolerant match for
// NAME templating and first-paragraph swap (pre-1.3.7 memory still
// matches); NAME articul: template card's own PROP[104] stored as
// tpl.cardArticle at harvest, replaced by the chosen row's article via an
// exact \b-bounded token replace (longer digit runs untouched); missing
// tpl.cardArticle or row article → NAME left as-is + honest note.
// v1.3.6 changelog (NAME auto-fill from template): harvest builds
// tpl.nameTemplate by replacing the PROP[798] size token in NAME with
// '{SIZE}' (bare-token replace, suffix kept; M8/M10 untouched; stored even
// when the token is missing — amber warn, no nameTemplate key); the fill
// plan adds a NAME row (lockExempt, pre-checked only when the current NAME
// differs, «уже правильное» otherwise) via the applyText path; missing
// nameTemplate (pre-1.3.6 memory) adds no row, honest re-harvest note.
// v1.3.5 changelog (articul manual per owner): PROP[104] row removed from
// the mod-master fill plan (owner fills it by hand); the series parser
// still keeps article→size mapping (size picker + overlay headers use it).
// lockExempt parameter kept (no current callers; pipeline semantics
// unchanged).
// v1.3.4 changelog (parent-common fields 32/266/33/47): harvest captures
// the 4 "common" series props from the parent card into series.common
// ({pid: {value, text}}; empty parent prop → value:null + amber per-prop
// line, harvest still succeeds); the fill plan ALWAYS offers all four rows
// (pre-checked only when the mod's current value is empty, «уже заполнен»
// note otherwise; element-links via the existing shared layout-(b) path,
// selects via applySelect); MODM_FIELDS extended with named constants.
// v1.3.3 changelog (template-without-series crash + empty-sizeD rule + honest unchecked verdicts): modmRefreshInfo shows template-without-series as a normal state (series line falls back to 'Серия: не записана'), refresh calls guarded with honest red status; parser drops empty-sizeD rows into skippedDetails («нет диаметра», counted in the 10% gate), validator no longer separately rejects them; applyCheckable generic branch reports needs_manual when the value fits no box and nothing is checked; first-paragraph swap verification requires the NEW size in the first <p> (no-op is failure); dead fromP14 dropped.
// v1.3.2 changelog (review fixes F1-F6 + nits): mod-master PROP[104] rows
// carry lockExempt (pipeline lock semantics unchanged); template harvest no
// longer gated on NAME size token (sizeMissing flag + amber warn); dead
// name/bolt store fields dropped; series chooser + explicit size pick +
// panel series line; first-paragraph size-swap verification + checkbox
// read-back; 4-7-digit articles with per-row diagnostics and 10% bad-row
// gate; vertical-table «Размер» '-' → size + ' мм'; MODM_FIELDS constant.
// v1.3.1 changelog (scope trimmed per owner: name/linking manual):
// removed the parent-side PROP[256] list action (+ its id:size parsing
// helpers) and the NAME + PROP[14] plan rows; auto-fill is now articul +
// size + checkbox + description only, with a one-line overlay note that
// name/linking stay manual. (v1.3.2 dropped the nameTemplate/bolt store
// fields entirely.)
// v1.3.0 changelog (modification-master pilot, additive): self-contained
// "mod-master" section (localStorage series+template store, parent/mod
// panel actions, mod fill overlay reusing the Stage-5 writers, parent-side
// PROP[256] list append). Existing snapshot/apply/report flow untouched.
// v1.2.6 changelog (manual-vs-fail styling): manual/needs-manual rows
// get their own amber styling (row border + status text), never the red
// fail styling — amber = fill in by hand, red = true error only.
// v1.2.5 changelog (label hygiene): rowLabel strips script/style/
// noscript/template nodes from a clone of the label cell before reading
// textContent — live card pages embed inline BX.adminMenu scripts there.
// v1.2.4 changelog (wait-for-plan polling): a not_found reply no longer
// ends the request — the script polls fill_plan_request every 10 s (max 45
// tries / ~7.5 min) with an informational progress status, then renders the
// plan through the normal path on first success. Manual retry cancels any
// running poll first, so polls never stack.
// v1.2.3 changelog (auto apply_result report incl. rejected; rich-editor read-back verdict; unsaved flag reset on save): element-link/reference widgets (e.g. Brand) route to a
// dedicated applyElementLink writer — never the plain-text path; text-only
// proposals for such widgets go to manual review instead of saving as "0".
// v1.2.2 changelog: real E-link layout is a named TEXT input holding the
// numeric id + a sibling <span id="sp_..."> with the display name (no
// hidden carrier — see saved AS-1050 DOM). Snapshot captures the span text
// as display_value (brand dictionary harvest); the writer also covers this
// layout (id into the text input, span update best-effort).

(function () {
  'use strict';

  var MARKER = '[bitrix-card-fill]';
  var ALLOWLIST_KEY = 'adminDomains';
  // Stage 2 echo-test settings (per-install GM storage, never committed).
  var BRIDGE_URL_KEY = 'bridgeWsUrl';
  var BRIDGE_TOKEN_KEY = 'bridgeToken';
  var BRIDGE_DEFAULT_URL = 'ws://127.0.0.1:8765/';
  var BRIDGE_TIMEOUT_MS = 10000;

  // Config: which fields are "locked" (flagged, never auto-filled later).
  // Extend by adding { namePattern } and/or { labelPattern } entries.
  // ARTICLE and BARCODE have no fixed input names on this site (they are
  // props with Russian labels), so they are matched by label text.
  var LOCKED_FIELDS = [
    { namePattern: /^NAME$/ },
    { namePattern: /^CODE$/ },
    // v1.3.21: 1C/system code fields — NEVER touched (owner hard rule).
    // PROP[555] «Код товара для поиска», PROP[359] «Штрих код» (bracket
    // and mangled PROP_555__/PROP_359__ snapshot field_id forms),
    // XML_ID/EXTERNAL_ID «Внешний код».
    { namePattern: /^PROP\[(555|359)\]/ },
    { namePattern: /^PROP_(555|359)(?:_|$)/ },
    { namePattern: /^(XML_ID|EXTERNAL_ID)$/ },
    { labelPattern: /код товара|внешн/i },
    { labelPattern: /артикул/i },
    { labelPattern: /штрих[-\s]?код|штрихкод|barcode/i },
    { namePattern: /^CML2_BAR_CODE$/ },
    { namePattern: /^CAT_BASE_QUANTITY$/ },
    { labelPattern: /^\s*(остаток|количество)/i }
  ];

  // Fixed structural field ids (v1.3.35): the full-description blocks and
  // their companions. Their snapshot row labels are unreliable (the
  // rowLabel fallback leaks admin-page chrome — e.g. «Внешние сервисы» —
  // into a ~2.5 KB dump), so labelPattern rules must NEVER lock these ids;
  // a namePattern hit still locks them (none matches today, kept for
  // explicit future bans).
  var STRUCTURAL_FIELD_IDS = {
    DETAIL_TEXT: true,
    DETAIL_TEXT_TYPE: true,
    PREVIEW_TEXT: true,
    PREVIEW_TEXT_TYPE: true,
    DETAIL_PICTURE: true,
    PREVIEW_PICTURE: true
  };

  // A real row label is never this long; anything longer is a label-cell
  // dump (scripts/menu chrome), never an identifier — labelPatterns must
  // not match it (belt-and-braces alongside STRUCTURAL_FIELD_IDS).
  var MAX_LABEL_CHARS_FOR_LOCK = 200;

  // Hidden inputs that ARE real snapshot fields (everything else hidden
  // is skipped: sessid, N-twins of checkboxes, BX internals, ...).
  var HIDDEN_FIELD_NAMES = ['PREVIEW_TEXT', 'DETAIL_PICTURE', 'PREVIEW_PICTURE'];

  function log() {
    var args = [MARKER].concat(Array.prototype.slice.call(arguments));
    console.log.apply(console, args);
  }

  function warn() {
    var args = [MARKER].concat(Array.prototype.slice.call(arguments));
    console.warn.apply(console, args);
  }

  function getStored(key, def) {
    try {
      if (typeof GM_getValue === 'function') { return GM_getValue(key, def); }
    } catch (e) { /* Tampermonkey API unavailable (e.g. plain page context) */ }
    try {
      var raw = window.localStorage.getItem('bitrix-card-fill:' + key);
      return raw === null ? def : JSON.parse(raw);
    } catch (e) { return def; }
  }

  function setStored(key, value) {
    try {
      if (typeof GM_setValue === 'function') { GM_setValue(key, value); return; }
    } catch (e) { /* fall through to localStorage */ }
    try { window.localStorage.setItem('bitrix-card-fill:' + key, JSON.stringify(value)); } catch (e) {}
  }

  function isInAllowlist(host, list) {
    if (!Array.isArray(list)) { return false; }
    var h = String(host || '').toLowerCase();
    return list.some(function (d) { return String(d || '').toLowerCase() === h; });
  }

  function registerMenuCommand() {
    try {
      if (typeof GM_registerMenuCommand !== 'function') { return; }
      GM_registerMenuCommand('Add current domain to allowlist', function () {
        var host = window.location.hostname;
        if (!host || window.location.protocol === 'file:') {
          log('test mode: no domain to add (local file).');
          return;
        }
        var list = getStored(ALLOWLIST_KEY, []);
        if (!Array.isArray(list)) { list = []; }
        if (!isInAllowlist(host, list)) {
          list.push(host);
          setStored(ALLOWLIST_KEY, list);
        }
        log('domain added to allowlist:', host, 'Reload the page to run the snapshot.');
      });
      GM_registerMenuCommand('Set bridge URL and token (echo test)', function () {
        var curUrl = getStored(BRIDGE_URL_KEY, BRIDGE_DEFAULT_URL);
        var url = prompt('Bridge WebSocket URL:', curUrl || BRIDGE_DEFAULT_URL);
        if (url === null) { return; } // cancelled
        var curToken = getStored(BRIDGE_TOKEN_KEY, '');
        var token = prompt('Bridge token (from the .env file, BRIDGE_TOKEN):', curToken || '');
        if (token === null) { return; } // cancelled
        setStored(BRIDGE_URL_KEY, String(url).trim() || BRIDGE_DEFAULT_URL);
        setStored(BRIDGE_TOKEN_KEY, String(token));
        log('bridge settings saved (per-install storage, never committed).');
      });
      GM_registerMenuCommand('Send snapshot to bridge (echo test)', function () {
        sendSnapshotToBridge();
      });
      GM_registerMenuCommand('Get fill plan (diff preview)', function () {
        requestFillPlan();
      });
    } catch (e) { /* menu command is nice-to-have only */ }
  }

  function isTestMode() {
    return window.location.protocol === 'file:';
  }

  function checkAccess() {
    // Returns { ok: boolean, mode: 'admin'|'test' }.
    if (isTestMode()) { return { ok: true, mode: 'test' }; }
    var list = getStored(ALLOWLIST_KEY, []);
    if (isInAllowlist(window.location.hostname, list)) { return { ok: true, mode: 'admin' }; }
    warn(
      'domain "' + window.location.hostname + '" is not in the allowlist, snapshot skipped. ' +
      'To enable: open the Tampermonkey dashboard for this script, find script storage, ' +
      'and set key "' + ALLOWLIST_KEY + '" (GM_setValue) to a JSON array of admin domains, e.g. ["admin.example.com"]. ' +
      'Or run the menu command "Add current domain to allowlist".'
    );
    return { ok: false, mode: 'admin' };
  }

  function queryParam(name) {
    try {
      var v = new URLSearchParams(window.location.search).get(name);
      return v === null || v === '' ? null : v;
    } catch (e) { return null; }
  }

  function hiddenValue(name) {
    var el = document.querySelector('input[type="hidden"][name="' + name + '"]');
    return el ? (el.value === '' ? null : el.value) : null;
  }

  function cssEscape(s) {
    if (typeof CSS !== 'undefined' && typeof CSS.escape === 'function') { return CSS.escape(s); }
    return String(s).replace(/["\\]/g, '\\$&');
  }

  // Selector built on name/id attributes ONLY — never cosmetic classes.
  function buildSelector(el) {
    var name = el.getAttribute('name');
    if (name) {
      var tag = (el.tagName || 'input').toLowerCase();
      return tag + '[name="' + cssEscape(name) + '"]';
    }
    if (el.id) { return '#' + cssEscape(el.id); }
    return (el.tagName || '?').toLowerCase();
  }

  function isTemplateNode(el) {
    var name = el.getAttribute('name') || '';
    if (name.indexOf('--NAME--') !== -1 || name.indexOf('#IND#') !== -1) { return true; }
    var node = el;
    while (node && node !== document.body) {
      if (node.id && node.id.indexOf('grain_table_row_template_') === 0) { return true; }
      node = node.parentElement;
    }
    return false;
  }

  // Innermost TR that looks like a Bitrix field row (>= 2 cells):
  // prop inputs often sit in inner single-cell tables nested inside the
  // real row, so the innermost TR alone is not the label row; scanning
  // outward stops at the field row without overshooting into page layout.
  function fieldRow(el) {
    var fallback = null;
    var node = el;
    while (node && node !== document.body) {
      if (node.tagName === 'TR') {
        if (!fallback) { fallback = node; }
        var cells = node.querySelectorAll(':scope > td');
        if (cells.length >= 2) { return node; }
      }
      node = node.parentElement;
    }
    return fallback;
  }

  function rowLabel(el) {
    var row = fieldRow(el);
    if (row) {
      var cells = row.querySelectorAll(':scope > td');
      if (cells.length < 2) { cells = row.querySelectorAll('td'); }
      if (cells.length >= 2) {
        // First cell of the row is the label cell on Bitrix admin forms.
        // Live card pages embed inline <script> blocks (BX.adminMenu
        // calls) inside that cell: clone first, strip non-content nodes
        // from the clone (never mutate the live DOM), then read text.
        var clone = cells[0].cloneNode(true);
        var junk = clone.querySelectorAll('script, style, noscript, template');
        for (var j = 0; j < junk.length; j++) {
          try { junk[j].remove(); } catch (e) {}
        }
        var t = (clone.textContent || '').replace(/\s+/g, ' ').trim();
        if (t) { return t; }
      }
    }
    if (el.id) {
      var lab = document.querySelector('label[for="' + cssEscape(el.id) + '"]');
      if (lab && lab.textContent.trim()) { return lab.textContent.replace(/\s+/g, ' ').trim(); }
    }
    return '';
  }

  function hasSearchPopup(el) {
    var row = fieldRow(el);
    var scope = row || (el.parentElement || document);
    var btns = scope.querySelectorAll('input[type="button"]');
    for (var i = 0; i < btns.length; i++) {
      if (btns[i].value === '...') { return true; }
    }
    return false;
  }

  function tabNameFor(el) {
    var node = el;
    while (node && node !== document.body) {
      if (node.id && /^(edit\d+|cedit\d+|seo_adv_seo_adv)$/.test(node.id)) {
        var tabBtn = document.querySelector('#tab_cont_' + node.id);
        if (tabBtn && tabBtn.textContent.trim()) {
          return tabBtn.textContent.replace(/\s+/g, ' ').trim();
        }
        return node.id;
      }
      node = node.parentElement;
    }
    return null;
  }

  function isLocked(name, label, lockExempt) {
    // Retained third parameter: the mod-master NAME row passes lockExempt
    // (the PROP[104] row used to; removed in v1.3.5). The pipeline path
    // never passes it, so locked semantics are unchanged.
    // v1.3.35: structural ids are immune to labelPatterns (their labels
    // are unreliable fallback dumps); over-long labels match no
    // labelPattern either. namePatterns stay fully in force for all ids.
    if (lockExempt) { return false; }
    var structural = !!STRUCTURAL_FIELD_IDS[name];
    var labelText = String(label || '');
    var labelUsable = !structural &&
        labelText.length <= MAX_LABEL_CHARS_FOR_LOCK;
    for (var i = 0; i < LOCKED_FIELDS.length; i++) {
      var rule = LOCKED_FIELDS[i];
      if (rule.namePattern && rule.namePattern.test(name || '')) { return true; }
      if (labelUsable && rule.labelPattern &&
          rule.labelPattern.test(labelText)) { return true; }
    }
    return false;
  }

  function selectInfo(sel) {
    var options = [];
    var selected = [];
    var opts = sel.querySelectorAll('option');
    for (var i = 0; i < opts.length; i++) {
      options.push({ value: opts[i].value, text: (opts[i].textContent || '').trim() });
      if (opts[i].selected) { selected.push(opts[i].value); }
    }
    return { options: options, selected: selected };
  }

  function snapshotTextareaValue(el, name) {
    // Rich-editor read (v1.3.15): in visual mode the real textarea is
    // hidden and stale/empty — the live content sits in the BXHtmlEditor
    // instance (same Get-lookup the writer helpers use). Empty textarea
    // + editor content -> editor text; anything else -> textarea value.
    var current = '';
    try { current = el.value || ''; } catch (e) { current = ''; }
    if (current && String(current).trim()) { return current; }
    try {
      var ed = null;
      if (window.BXHtmlEditor &&
          typeof window.BXHtmlEditor.Get === 'function') {
        ed = window.BXHtmlEditor.Get(name) || null;
      }
      if (ed && typeof ed.GetContent === 'function') {
        var html = ed.GetContent();
        if (html && String(html).trim()) { return String(html); }
      }
    } catch (e2) { /* fall through to the textarea value */ }
    return current;
  }

  function snapshot() {
    var form = document.querySelector('form[name^="form_element_"]') || document;

    var cardId = queryParam('ID') || hiddenValue('ID');
    if (!cardId) {
      var idInput = document.querySelector('input[name="ID"]');
      cardId = (idInput && idInput.value) || null;
    }
    var iblockId = queryParam('IBLOCK_ID') || hiddenValue('IBLOCK_ID');
    if (!iblockId) {
      var m = (form.getAttribute && form.getAttribute('name')) || '';
      var mm = m.match(/form_element_(\d+)_form/);
      if (mm) { iblockId = mm[1]; }
    }

    // Category hint: breadcrumb chain + selected sections.
    var crumbs = [];
    var crumbEls = document.querySelectorAll('.adm-navchain-item-text, .adm-navchain-item');
    for (var c = 0; c < crumbEls.length; c++) {
      var t = (crumbEls[c].textContent || '').replace(/\s+/g, ' ').trim();
      if (t && crumbs.indexOf(t) === -1) { crumbs.push(t); }
    }
    var sections = [];
    var sectionSel = document.querySelector('select[name="IBLOCK_SECTION[]"]');
    if (sectionSel) {
      var sopts = sectionSel.querySelectorAll('option');
      for (var s = 0; s < sopts.length; s++) {
        if (sopts[s].selected && sopts[s].value !== '0') {
          sections.push({ value: sopts[s].value, text: (sopts[s].textContent || '').trim() });
        }
      }
    }

    var fields = [];
    var seenCheckbox = {};

    var els = form.querySelectorAll('input, select, textarea');
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      var name = el.getAttribute('name') || '';
      var tag = el.tagName.toLowerCase();
      if (!name) { continue; }
      if (isTemplateNode(el)) { continue; }
      if (name === 'bxu_files[]') { continue; } // upload control, not the value carrier
      if (tag === 'input' && (el.type === 'button' || el.type === 'submit' || el.type === 'reset' || el.type === 'image')) { continue; }

      // Bitrix checkbox pairs: hidden "N" twin + checkbox "Y" with the same
      // name. Emit ONE logical entry per name, value = checked boolean.
      if (tag === 'input' && el.type === 'hidden' && HIDDEN_FIELD_NAMES.indexOf(name) === -1) {
        var twin = form.querySelector('input[type="checkbox"][name="' + cssEscape(name) + '"]');
        if (twin) { continue; }
        continue; // any other hidden input is not a snapshot field
      }
      if (tag === 'input' && el.type === 'checkbox') {
        if (seenCheckbox[name]) { continue; }
        seenCheckbox[name] = true;
        var boxes = form.querySelectorAll('input[type="checkbox"][name="' + cssEscape(name) + '"]');
        var checkedValues = [];
        for (var b = 0; b < boxes.length; b++) {
          if (boxes[b].checked) { checkedValues.push(boxes[b].value); }
        }
        var label = rowLabel(el);
        fields.push({
          label: label,
          field_id: name,
          selector: buildSelector(el),
          type: boxes.length > 1 ? 'checkbox-group' : 'checkbox',
          options: null,
          value: boxes.length > 1 ? checkedValues : (boxes[0] ? boxes[0].checked : false),
          locked: isLocked(name, label),
          tab: tabNameFor(el)
        });
        continue;
      }

      var label2 = rowLabel(el);
      var entry = {
        label: label2,
        field_id: name,
        selector: buildSelector(el),
        type: null,
        options: null,
        value: null,
        locked: isLocked(name, label2),
        tab: tabNameFor(el)
      };

      if (tag === 'select') {
        var info = selectInfo(el);
        entry.type = el.multiple ? 'select-multiple' : 'select';
        entry.options = info.options;
        entry.value = el.multiple ? info.selected : el.value;
      } else if (tag === 'textarea') {
        entry.type = 'textarea';
        entry.value = snapshotTextareaValue(el, name);
      } else if (el.type === 'hidden') {
        // One of HIDDEN_FIELD_NAMES (checked above): PREVIEW_TEXT is a
        // hidden-only input; DETAIL_PICTURE/PREVIEW_PICTURE value carriers.
        entry.type = (name === 'DETAIL_PICTURE' || name === 'PREVIEW_PICTURE') ? 'file' : 'hidden';
        entry.value = el.value;
      } else if (el.type === 'file') {
        entry.type = 'file';
        entry.value = el.value;
      } else if (el.type === 'radio') {
        entry.type = 'radio';
        entry.value = el.checked ? el.value : null;
      } else {
        entry.type = 'text';
        entry.value = el.value;
        if (hasSearchPopup(el)) {
          entry.note = 'linked/search (popup "..." button sibling)';
          // The input holds ONLY the linked element id; the human-readable
          // name lives in the sibling <span id="sp_..."> — harvest it
          // alongside so the bridge can learn name -> id pairs.
          var linkName = elementLinkDisplayText(el);
          if (linkName) { entry.display_value = linkName; }
        }
      }
      fields.push(entry);
    }

    // PROTOCOL FIX fallback: DETAIL_PICTURE / PREVIEW_PICTURE value carriers
    // are rendered client-side by BX.UI.FileInput, so on a saved (static)
    // page copy they may be absent from the DOM. If the picture rows exist
    // but no carrier was captured, still emit the field entries (empty).
    ['DETAIL_PICTURE', 'PREVIEW_PICTURE'].forEach(function (picName) {
      var already = fields.some(function (f) { return f.field_id === picName; });
      if (already) { return; }
      var row = document.getElementById('tr_' + picName);
      if (!row) { return; }
      var labelCell = row.querySelector('td');
      fields.push({
        label: labelCell ? (labelCell.textContent || '').replace(/\s+/g, ' ').trim() : picName,
        field_id: picName,
        selector: 'input[name="' + picName + '"]',
        type: 'file',
        options: null,
        value: '',
        locked: false,
        tab: tabNameFor(row),
        note: 'widget not rendered in DOM (saved copy); live page carries the value in a hidden input'
      });
    });

    var snap = {
      card_id: cardId,
      iblock_id: iblockId,
      category_hint: {
        breadcrumb: crumbs,
        sections: sections
      },
      // v1.3.13: owner reference URLs (trusted manufacturer pages).
      // Always present (empty array when unused); parsed from the bar
      // input when visible, else from per-card localStorage.
      owner_source_urls: ownerRefUrlsFor(cardId),
      fields: fields
    };
    // v1.3.34 parent-composer target flag + v1.3.38 plain-composer
    // flag — each present ONLY when its toggle is ON (mutually
    // exclusive in the bar, parent wins here), so older snapshots
    // without the keys behave (and serialize) exactly as before.
    if (ownerComposeIsOn(cardId)) { snap.owner_compose_parent = true; }
    else if (ownerPlainComposeIsOn(cardId)) { snap.owner_compose_plain = true; }
    return snap;
  }

  // ---- Owner reference URLs (v1.3.13, additive) ----
  // Optional per-card manufacturer product page(s): the trusted primary
  // reference for drafting. Persisted per card_id in window.localStorage
  // under the bcf5-family prefix (same convention as the mod-master
  // store); empty is fine and changes nothing downstream. The ONLY
  // consumers are ownerRefUrlsFor (payload) and the bar below — overlay,
  // writers and snapshot field logic are untouched.
  var OWNER_REF_PREFIX = 'bcf5ownerref:';
  var OWNER_REF_MAX_URLS = 12;
  var OWNER_REF_MAX_URLS_PARENT = 12;
  var OWNER_REF_MAX_URLS_PLAIN = 5;
  var OWNER_REF_MAX_LEN = 500;
  // Parent-composer toggle (v1.3.34): links = future modifications.
  var OWNER_COMPOSE_PREFIX = 'bcf5ownercompose:';
  var OWNER_REF_EXPANDED_ROWS = 4;

  function ownerRefKey(cardId) {
    return OWNER_REF_PREFIX + String(cardId || 'noid');
  }

  function ownerRefParse(raw, cap) {
    if (cap === undefined || cap === null) { cap = OWNER_REF_MAX_URLS; }
    var out = [];
    var tokens = String(raw === null || raw === undefined ? '' : raw)
      .split(/[\s,]+/);
    for (var i = 0; i < tokens.length; i++) {
      var url = tokens[i];
      if (!url) { continue; }
      if (!/^https?:\/\//i.test(url)) { continue; }
      if (url.length > OWNER_REF_MAX_LEN) {
        url = url.slice(0, OWNER_REF_MAX_LEN);
      }
      if (out.indexOf(url) === -1) { out.push(url); }
      if (out.length >= cap) { break; }
    }
    return out;
  }

  function ownerRefLoad(cardId) {
    try {
      var raw = window.localStorage.getItem(ownerRefKey(cardId));
      return raw === null || raw === undefined ? '' : String(raw);
    } catch (e) { return ''; }
  }

  function ownerRefSave(cardId, raw) {
    try {
      window.localStorage.setItem(ownerRefKey(cardId), String(raw));
    } catch (e) { /* storage may be unavailable — bar keeps working */ }
  }

  function ownerComposeKey(cardId) {
    return OWNER_COMPOSE_PREFIX + String(cardId || 'noid');
  }

  function ownerComposeLoad(cardId) {
    try {
      return window.localStorage.getItem(ownerComposeKey(cardId)) === '1';
    } catch (e) { return false; }
  }

  function ownerComposeSave(cardId, on) {
    try {
      if (on) { window.localStorage.setItem(ownerComposeKey(cardId), '1'); }
      else { window.localStorage.removeItem(ownerComposeKey(cardId)); }
    } catch (e) { /* storage may be unavailable — checkbox keeps working */ }
  }

  function ownerComposeIsOn(cardId) {
    try {
      var box = document.getElementById('bcf5compose-check');
      if (box) { return !!box.checked; }
    } catch (e) { /* fall through to storage */ }
    return ownerComposeLoad(cardId);
  }

  // Plain-composer toggle (v1.3.38): neutral product, no series.
  var OWNER_PLAIN_COMPOSE_PREFIX = 'bcf5ownercomposeplain:';

  function ownerPlainComposeKey(cardId) {
    return OWNER_PLAIN_COMPOSE_PREFIX + String(cardId || 'noid');
  }

  function ownerPlainComposeLoad(cardId) {
    try {
      return window.localStorage.getItem(ownerPlainComposeKey(cardId)) === '1';
    } catch (e) { return false; }
  }

  function ownerPlainComposeSave(cardId, on) {
    try {
      if (on) { window.localStorage.setItem(ownerPlainComposeKey(cardId), '1'); }
      else { window.localStorage.removeItem(ownerPlainComposeKey(cardId)); }
    } catch (e) { /* storage may be unavailable — checkbox keeps working */ }
  }

  function ownerPlainComposeIsOn(cardId) {
    try {
      var box = document.getElementById('bcf5plaincompose-check');
      if (box) { return !!box.checked; }
    } catch (e) { /* fall through to storage */ }
    return ownerPlainComposeLoad(cardId);
  }

  // Effective owner-URL cap: 12 while «Составить родителя» is ON (one
  // link per future modification), else 5 (plain cards — compose or
  // regular fill; the owner won't have more sources for them).
  function ownerRefCap(cardId) {
    try {
      if (ownerComposeIsOn(cardId)) { return OWNER_REF_MAX_URLS_PARENT; }
    } catch (e) { /* storage/DOM unavailable — plain cap */ }
    return OWNER_REF_MAX_URLS_PLAIN;
  }

  function ownerRefUrlsFor(cardId) {
    var cap = ownerRefCap(cardId);
    try {
      var input = document.getElementById('bcf5ref-input');
      if (input && typeof input.value === 'string') {
        return ownerRefParse(input.value, cap);
      }
    } catch (e) { /* fall through to storage */ }
    return ownerRefParse(ownerRefLoad(cardId), cap);
  }

  function ensureOwnerRefBar() {
    try {
      if (document.getElementById('bcf5ref-bar')) { return; }
      var cardId = null;
      try { cardId = queryParam('ID'); } catch (e) {}
      var bar = document.createElement('div');
      bar.id = 'bcf5ref-bar';
      // Same bottom:104px anchor as before — the Модификации button sits
      // below this bar, so the anchor (not the height) keeps them apart.
      bar.style.cssText = 'position:fixed;left:16px;bottom:104px;z-index:2147483645;' +
        'width:auto;max-width:280px;background:#fff;border:2px solid #1a73e8;' +
        'border-radius:8px;box-shadow:0 2px 10px rgba(0,0,0,.3);' +
        'padding:4px 8px;font:11px Tahoma,sans-serif;color:#1a1a1a;' +
        'display:flex;flex-direction:column;gap:4px;';
      // Top row: label + textarea (compact: 1 row tall by default).
      var row = document.createElement('div');
      row.style.cssText = 'display:flex;align-items:center;gap:6px;';
      var label = document.createElement('div');
      label.style.cssText = 'font-weight:bold;white-space:nowrap;flex:0 0 auto;';
      label.textContent = 'Источники';
      label.title = 'Ссылки на товар у производителя — робот возьмёт данные оттуда в первую очередь. Обычный товар: до 5 ссылок; родитель: до 12 (включите «Составить родителя»). Можно оставить пустым.';
      var input = document.createElement('textarea');
      input.id = 'bcf5ref-input';
      input.rows = 1;
      input.placeholder = 'Ссылка на товар у производителя (можно несколько через запятую)';
      input.title = 'Страница товара на сайте производителя — робот возьмёт данные оттуда в первую очередь. Можно несколько через запятую, пробел или с новой строки. Можно оставить пустым.';
      input.style.cssText = 'flex:1 1 auto;min-width:0;box-sizing:border-box;resize:vertical;' +
        'height:20px;padding:1px 4px;font:11px Tahoma,sans-serif;';
      input.value = ownerRefLoad(cardId);
      // Numbered link list: parsed URLs with a per-link delete button.
      var list = document.createElement('div');
      list.id = 'bcf5ref-list';
      list.style.cssText = 'display:none;flex-direction:column;gap:2px;' +
        'max-height:96px;overflow-y:auto;';
      function paintRefList() {
        var urls;
        var id = null;
        try { id = queryParam('ID'); } catch (e0) {}
        try { urls = ownerRefParse(input.value, ownerRefCap(id)); }
        catch (e2) { urls = []; }
        // Slim when idle: the list shows only with >=1 link; the
        // textarea grows only with >1 link (or while focused).
        list.style.display = urls.length ? 'flex' : 'none';
        if (document.activeElement !== input && urls.length <= 1) {
          input.rows = 1;
          input.style.height = '20px';
        } else {
          input.rows = OWNER_REF_EXPANDED_ROWS;
          input.style.height = 'auto';
        }
        while (list.firstChild) { list.removeChild(list.firstChild); }
        for (var i = 0; i < urls.length; i++) {
          (function (url, idx) {
            var line = document.createElement('div');
            line.style.cssText = 'display:flex;align-items:flex-start;gap:4px;' +
              'font-size:10px;line-height:1.3;';
            var num = document.createElement('span');
            num.style.cssText = 'flex:0 0 auto;color:#555;';
            num.textContent = String(idx + 1) + '.';
            var link = document.createElement('span');
            link.style.cssText = 'flex:1 1 auto;min-width:0;overflow-wrap:anywhere;color:#1a1a1a;';
            link.textContent = url;
            link.title = url;
            var del = document.createElement('button');
            del.type = 'button';
            del.textContent = '×';
            del.title = 'Убрать ссылку';
            del.style.cssText = 'flex:0 0 auto;cursor:pointer;border:1px solid #aeb6bd;' +
              'background:#eef1f3;border-radius:3px;font-size:10px;line-height:1;' +
              'padding:0 4px 1px 4px;color:#555;';
            del.addEventListener('click', function () {
              var id = null;
              try { id = queryParam('ID'); } catch (e3) {}
              var rest = ownerRefParse(input.value, ownerRefCap(id));
              rest.splice(idx, 1);
              input.value = rest.join('\n');
              ownerRefSave(id, input.value);
              paintRefList();
            });
            line.appendChild(num);
            line.appendChild(link);
            line.appendChild(del);
            list.appendChild(line);
          })(urls[i], i);
        }
      }
      input.addEventListener('input', function () {
        var id = null;
        try { id = queryParam('ID'); } catch (e2) {}
        ownerRefSave(id, input.value);
        paintRefList();
      });
      input.addEventListener('focus', function () {
        input.rows = OWNER_REF_EXPANDED_ROWS;
        input.style.height = 'auto';
      });
      input.addEventListener('blur', function () {
        // Collapse when idle: 1 row unless several links need the room.
        var id = null;
        try { id = queryParam('ID'); } catch (e2) {}
        if (ownerRefParse(input.value, ownerRefCap(id)).length <= 1) {
          input.rows = 1;
          input.style.height = '20px';
        }
      });
      row.appendChild(label);
      row.appendChild(input);
      bar.appendChild(row);
      // Parent-composer toggle: links = future modifications of this card.
      var composeRow = document.createElement('label');
      composeRow.style.cssText = 'display:flex;align-items:center;gap:4px;' +
        'font-size:11px;cursor:pointer;white-space:nowrap;';
      var composeBox = document.createElement('input');
      composeBox.type = 'checkbox';
      composeBox.id = 'bcf5compose-check';
      composeBox.checked = ownerComposeLoad(cardId);
      composeBox.title = 'ссылки = будущие модификации; конвейер составит описание с таблицей на все модификации (до 12 ссылок)';
      composeBox.addEventListener('change', function () {
        var id = null;
        try { id = queryParam('ID'); } catch (e2) {}
        ownerComposeSave(id, composeBox.checked);
        if (composeBox.checked) {
          // Mutually exclusive: a card is either a parent or a plain
          // product, never both.
          ownerPlainComposeSave(id, false);
          try {
            var plainBox = document.getElementById('bcf5plaincompose-check');
            if (plainBox) { plainBox.checked = false; }
          } catch (e3) {}
        }
        paintRefList();
      });
      var composeText = document.createElement('span');
      composeText.textContent = 'Составить родителя';
      composeText.title = composeBox.title;
      composeRow.appendChild(composeBox);
      composeRow.appendChild(composeText);
      bar.appendChild(composeRow);
      // Plain-composer toggle (v1.3.38): neutral product, no series —
      // same compose-quality path, no modification table (cap 5).
      var plainRow = document.createElement('label');
      plainRow.style.cssText = 'display:flex;align-items:center;gap:4px;' +
        'font-size:11px;cursor:pointer;white-space:nowrap;';
      var plainBox = document.createElement('input');
      plainBox.type = 'checkbox';
      plainBox.id = 'bcf5plaincompose-check';
      plainBox.checked = ownerPlainComposeLoad(cardId);
      plainBox.title = 'ссылки = источники данных; конвейер составит описание товара без таблицы модификаций (до 5 ссылок)';
      plainBox.addEventListener('change', function () {
        var id = null;
        try { id = queryParam('ID'); } catch (e2) {}
        ownerPlainComposeSave(id, plainBox.checked);
        if (plainBox.checked) {
          ownerComposeSave(id, false);
          try {
            var parentBox = document.getElementById('bcf5compose-check');
            if (parentBox) { parentBox.checked = false; }
          } catch (e3) {}
        }
        paintRefList();
      });
      var plainText = document.createElement('span');
      plainText.textContent = 'Составить описание';
      plainText.title = plainBox.title;
      plainRow.appendChild(plainBox);
      plainRow.appendChild(plainText);
      bar.appendChild(plainRow);
      bar.appendChild(list);
      document.body.appendChild(bar);
      paintRefList();
    } catch (e) { /* bar is nice-to-have; snapshot still works */ }
  }

  // ---- Stage 2 echo test (additive: snapshot logic above is untouched) ----
  // Read-only roundtrip: sends the snapshot JSON to the local bridge and
  // logs the echo reply. Writes nothing to page fields; the toast below is
  // a transient overlay only (auto-removed, no Save, no field edits).

  function toast(text, isError) {
    try {
      var box = document.createElement('div');
      box.textContent = MARKER + ' ' + text;
      box.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:2147483647;' +
        'max-width:420px;padding:10px 14px;font:13px sans-serif;color:#fff;' +
        'background:' + (isError === 'warn' ? '#b26a00' : (isError ? '#a4262c' : '#2e7d32')) + ';border-radius:8px;' +
        'box-shadow:0 2px 10px rgba(0,0,0,.4);opacity:.96;';
      document.body.appendChild(box);
      setTimeout(function () { try { box.remove(); } catch (e) {} }, 6000);
    } catch (e) { /* overlay is nice-to-have; console always has the truth */ }
  }

  function sendSnapshotToBridge() {
    var access = checkAccess();
    if (!access.ok) {
      toast('domain not in allowlist, snapshot not sent.', true);
      return;
    }
    var url = getStored(BRIDGE_URL_KEY, null);
    var token = getStored(BRIDGE_TOKEN_KEY, null);
    if (!url || !token) {
      try {
        var u = prompt('Bridge WebSocket URL:', url || BRIDGE_DEFAULT_URL);
        if (u === null) { return; }
        var t = prompt('Bridge token (from the .env file, BRIDGE_TOKEN):', token || '');
        if (t === null) { return; }
        url = String(u).trim() || BRIDGE_DEFAULT_URL;
        token = String(t);
        setStored(BRIDGE_URL_KEY, url);
        setStored(BRIDGE_TOKEN_KEY, token);
      } catch (e) {
        warn('cannot prompt for bridge settings:', e);
        return;
      }
    }
    var snap;
    try {
      snap = snapshot();
    } catch (e) {
      warn('snapshot failed, nothing sent:', e);
      toast('snapshot failed, nothing sent.', true);
      return;
    }
    var ws;
    try {
      ws = new WebSocket(url);
    } catch (e) {
      warn('bridge connection failed (' + url + '):', e);
      toast('bridge connection failed: ' + e, true);
      return;
    }
    var done = false;
    var timer = setTimeout(function () {
      if (done) { return; }
      done = true;
      try { ws.close(); } catch (e) {}
      warn('bridge timeout after ' + BRIDGE_TIMEOUT_MS + ' ms (' + url + '). ' +
        'Is `docker compose up -d` running in WSL?');
      toast('bridge timeout: is the bridge running (docker compose up -d)?', true);
    }, BRIDGE_TIMEOUT_MS);
    ws.onopen = function () {
      try {
        ws.send(JSON.stringify({ type: 'snapshot', token: token, payload: snap }));
      } catch (e) {
        clearTimeout(timer);
        done = true;
        warn('bridge send failed:', e);
        toast('bridge send failed: ' + e, true);
      }
    };
    ws.onmessage = function (ev) {
      if (done) { return; }
      done = true;
      clearTimeout(timer);
      var reply;
      try {
        reply = JSON.parse(ev.data);
      } catch (e) {
        warn('bridge echo: non-JSON reply:', ev.data);
        toast('bridge echo: non-JSON reply (see console).', true);
        try { ws.close(); } catch (e2) {}
        return;
      }
      if (reply && reply.type === 'echo') {
        var n = (reply.payload && reply.payload.fields) ? reply.payload.fields.length : '?';
        log('bridge echo OK: ' + n + ' fields echoed, received_at=' + reply.received_at);
        try {
          console.table([{ card_id: reply.payload.card_id,
            iblock_id: reply.payload.iblock_id, fields: n,
            received_at: reply.received_at }]);
        } catch (e) {}
        toast('bridge echo OK: ' + n + ' fields echoed.', false);
      } else if (reply && reply.type === 'error') {
        warn('bridge rejected the snapshot: code=' + reply.code + ' message=' + reply.message);
        toast('bridge rejected: ' + reply.code + ' (see console).', true);
      } else {
        warn('bridge echo: unexpected reply:', reply);
        toast('bridge echo: unexpected reply (see console).', true);
      }
      try { ws.close(); } catch (e) {}
    };
    ws.onerror = function () {
      if (done) { return; }
      done = true;
      clearTimeout(timer);
      warn('bridge connection refused or unreachable (' + url + '). ' +
        'Check `docker compose ps` / `docker logs` in WSL.');
      toast('bridge unreachable: connection refused (see console).', true);
    };
  }

  // ---- Stage 5 diff-preview + apply (additive) ----
  // DRY RUN by default: checked values are written visibly into the live
  // form, but this script NEVER clicks Save/Apply — saving stays
  // owner-only. Locked fields are filtered twice: once when the plan
  // arrives (never rendered as writable rows) and once before apply.
  // Selectors below build on field name/id attributes only, never on
  // cosmetic CSS classes (project rule).

  var FILL_CONFIDENCE_THRESHOLD = 0.7;
  var FILL_EDITOR_WAIT_MS = 8000;
  var FILL_DROPDOWN_WAIT_MS = 700;

  // Rich-text field ids on this site that Bitrix renders through
  // BXHtmlEditor (visual editor hides the real textarea, id bxed_<name>).
  // These need the editor SetContent path, NOT the native value setter.
  var RICH_TEXT_IDS = ['DETAIL_TEXT', 'PROP_468__', 'PROP_506__'];

  var unsavedApplied = false; // set on first successful apply

  function isRichTextId(fieldId) {
    if (fieldId === 'DETAIL_TEXT') { return true; }
    for (var i = 0; i < RICH_TEXT_IDS.length; i++) {
      if (fieldId.indexOf(RICH_TEXT_IDS[i]) === 0) { return true; }
    }
    return false;
  }

  function escHtml(s) {
    return String(s === null || s === undefined ? '' : s).replace(
      /[&<>"']/g,
      function (c) {
        return { '&': '&amp;', '<': '&lt;', '>': '&gt;',
                 '"': '&quot;', "'": '&#39;' }[c];
      });
  }

  function fmtVal(v) {
    if (v === null || v === undefined || v === '') { return '(пусто)'; }
    if (v === true) { return 'да'; }
    if (v === false) { return 'нет'; }
    if (Object.prototype.toString.call(v) === '[object Array]') {
      return v.length ? v.join(', ') : '(пусто)';
    }
    return String(v);
  }

  function shortVal(v, maxLen) {
    var s = fmtVal(v);
    if (s.length > maxLen) { return s.slice(0, maxLen) + '…'; }
    return s;
  }

  function coerceConfidence(v) {
    var n = parseFloat(v);
    if (isNaN(n)) { return 0; }
    if (n < 0) { return 0; }
    if (n > 1) { return 1; }
    return n;
  }

  function asArray(v) {
    if (v === null || v === undefined) { return []; }
    if (Object.prototype.toString.call(v) === '[object Array]') { return v; }
    return [v];
  }

  function optionTextFor(snapField, value) {
    // Resolve an option VALUE code to its visible text for the preview.
    if (!snapField || !snapField.options) { return null; }
    var w = String(value);
    for (var i = 0; i < snapField.options.length; i++) {
      var o = snapField.options[i];
      if (o && String(o.value) === w && (o.text || '').trim() !== '') {
        return o.text + ' (код ' + w + ')';
      }
    }
    return null;
  }

  function fmtProposed(item, snapField) {
    var vals = asArray(item.value);
    var parts = [];
    for (var i = 0; i < vals.length; i++) {
      var t = optionTextFor(snapField, vals[i]);
      parts.push(t !== null ? t : fmtVal(vals[i]));
    }
    return parts.length ? parts.join(', ') : '(пусто)';
  }

  // One-shot bridge request: connect, send, take the first reply, close.
  function bridgeRequest(message, cb) {
    var url = getStored(BRIDGE_URL_KEY, null);
    var token = getStored(BRIDGE_TOKEN_KEY, null);
    if (!url || !token) {
      cb(new Error('bridge URL/token not configured (menu: Set bridge URL and token).'));
      return;
    }
    var ws = null;
    var done = false;
    var timer = null;
    function finish(err, reply) {
      if (done) { return; }
      done = true;
      if (timer) { clearTimeout(timer); }
      try { if (ws) { ws.close(); } } catch (e) {}
      cb(err, reply);
    }
    try {
      ws = new WebSocket(url);
    } catch (e) {
      cb(e);
      return;
    }
    timer = setTimeout(function () {
      finish(new Error('bridge timeout after ' + BRIDGE_TIMEOUT_MS + ' ms. ' +
        'Is `docker compose up -d` running in WSL?'));
    }, BRIDGE_TIMEOUT_MS);
    ws.onopen = function () {
      try {
        ws.send(JSON.stringify(message));
      } catch (e) {
        finish(e);
      }
    };
    ws.onmessage = function (ev) {
      var reply;
      try {
        reply = JSON.parse(ev.data);
      } catch (e) {
        finish(new Error('non-JSON bridge reply'));
        return;
      }
      finish(null, reply);
    };
    ws.onerror = function () {
      finish(new Error('bridge unreachable: connection refused. ' +
        'Check `docker compose ps` / `docker logs` in WSL.'));
    };
  }

  function bridgeToken() {
    return getStored(BRIDGE_TOKEN_KEY, null);
  }

  // Wait-for-plan polling: after a not_found reply the bridge simply has
  // no plan for this card yet (pipeline still working). Poll the same
  // fill_plan_request every 10 s, max FILL_PLAN_POLL_MAX tries (~7.5 min).
  // Single outstanding poll only: any new request cancels the previous one.
  var FILL_PLAN_POLL_INTERVAL_MS = 10000;
  var FILL_PLAN_POLL_MAX = 45;
  // Parent-compose runs take ~10x longer server-side (~650 s observed),
  // so compose cards get a ~20 min ceiling (matches the 1200 s executor
  // compose timeout + margin). Normal cards keep 45 (~7.5 min).
  var FILL_PLAN_POLL_MAX_COMPOSE = 120;

  // Compose cards (either toggle ON at send time) wait longer for
  // their plan. ownerComposeIsOn / ownerPlainComposeIsOn are defined
  // above (checkbox first, per-card storage fallback) — same accessors
  // the snapshot payload was built with.
  function fillPlanPollMaxFor(cardId) {
    try {
      if (ownerComposeIsOn(cardId)) { return FILL_PLAN_POLL_MAX_COMPOSE; }
      if (ownerPlainComposeIsOn(cardId)) { return FILL_PLAN_POLL_MAX_COMPOSE; }
    } catch (e) { /* storage/DOM unavailable — normal ceiling */ }
    return FILL_PLAN_POLL_MAX;
  }

  var fillPlanPollTimer = null;
  var fillPlanPollCardId = null;

  function stopFillPlanPoll() {
    fillPlanPollCardId = null;
    if (fillPlanPollTimer) {
      try { clearTimeout(fillPlanPollTimer); } catch (e) {}
      fillPlanPollTimer = null;
    }
  }

  function storeFillPlanReply(reply) {
    try { window.__bitrixFillPlan = reply; } catch (e) {}
    try {
      if (typeof unsafeWindow !== 'undefined' && unsafeWindow) {
        unsafeWindow.__bitrixFillPlan = reply;
      }
    } catch (e) {}
    try {
      window.localStorage.setItem('bitrix-card-fill:last-fill-plan',
        JSON.stringify(reply));
    } catch (e) {}
  }

  // Shared reply handling for the initial request and every poll tick.
  // Returns 'ok' | 'not_found' | 'error'. Never starts polling itself.
  function handleFillPlanReply(snap, cardId, reply) {
    if (!reply) {
      overlayStatus('Пустой ответ моста.', true);
      return 'error';
    }
    if (reply.type === 'error') {
      warn('bridge refused fill_plan:', reply.code, reply.message);
      if (reply.code === 'not_found') {
        return 'not_found';
      }
      overlayStatus('Мост отказал: ' + reply.code + ' — ' + reply.message, true);
      return 'error';
    }
    if (reply.type !== 'fill_plan' ||
        !reply.fill_plan ||
        Object.prototype.toString.call(reply.fill_plan.items) !== '[object Array]') {
      overlayStatus('Неожиданный ответ моста (см. консоль).', true);
      warn('fill_plan: unexpected reply:', reply);
      return 'error';
    }
    storeFillPlanReply(reply);
    renderPlanRows(snap, reply);
    return 'ok';
  }

  function currentCardId() {
    try { return queryParam('ID'); } catch (e) { return null; }
  }

  function pollForFillPlan(cardId, snap, attempt) {
    var pollMax = fillPlanPollMaxFor(cardId);
    if (attempt > pollMax) {
      if (fillPlanPollCardId !== String(cardId)) { return; }
      stopFillPlanPoll();
      if (pollMax > FILL_PLAN_POLL_MAX) {
        var plainGiveUp = false;
        try { plainGiveUp = ownerPlainComposeIsOn(cardId); }
        catch (e) { plainGiveUp = false; }
        if (plainGiveUp) {
          overlayStatus('План с описанием так и не появился за ~20 минут — ' +
            'проверьте, что мост и executor работают, и нажмите „Заново".', true);
        } else {
          overlayStatus('План для родителя так и не появился за ~20 минут — ' +
            'проверьте, что мост и executor работают, и нажмите „Заново".', true);
        }
      } else {
        overlayStatus('План так и не появился за ~7 минут — проверьте, ' +
          'что мост и executor работают, и нажмите „Заново".', true);
      }
      return;
    }
    // Context changed (another card opened in this tab): stop quietly.
    var nowId = currentCardId();
    if (nowId && String(nowId) !== String(cardId)) { stopFillPlanPoll(); return; }
    fillPlanPollCardId = String(cardId);
    overlayStatus('Жду, пока мост подготовит план для карточки ' + cardId +
      ' (проверка ' + attempt + ' из ' + pollMax +
      ', каждые 10 сек)…', false);
    if (fillPlanPollTimer) {
      try { clearTimeout(fillPlanPollTimer); } catch (e) {}
      fillPlanPollTimer = null;
    }
    fillPlanPollTimer = setTimeout(function () {
      fillPlanPollTimer = null;
      if (fillPlanPollCardId !== String(cardId)) { return; }
      var liveId = currentCardId();
      if (liveId && String(liveId) !== String(cardId)) {
        stopFillPlanPoll();
        return;
      }
      bridgeRequest({ type: 'fill_plan_request', token: bridgeToken(),
                      card_id: String(cardId) },
        function (err, reply) {
          if (fillPlanPollCardId !== String(cardId)) { return; }
          if (err) {
            warn('fill_plan poll failed:', err);
            stopFillPlanPoll();
            overlayStatus('Ошибка запроса: ' + err.message, true);
            return;
          }
          var res = handleFillPlanReply(snap, cardId, reply);
          if (res === 'not_found') {
            pollForFillPlan(cardId, snap, attempt + 1);
            return;
          }
          // Success or terminal error: polling ends here.
          stopFillPlanPoll();
          if (res === 'ok') {
            toast('План готов — заполняю', false);
          }
        });
    }, FILL_PLAN_POLL_INTERVAL_MS);
  }

  function requestFillPlan() {
    // A manual retry (or a second click) while a poll is running must not
    // stack two polls: cancel anything outstanding before starting anew.
    stopFillPlanPoll();
    var access = checkAccess();
    if (!access.ok) {
      toast('domain not in allowlist, plan not requested.', true);
      return;
    }
    if (!bridgeToken()) {
      toast('bridge token not configured (menu: Set bridge URL and token).', true);
      return;
    }
    var snap;
    try {
      snap = snapshot();
    } catch (e) {
      warn('snapshot failed, plan not requested:', e);
      toast('snapshot failed, plan not requested.', true);
      return;
    }
    var cardId = snap.card_id || queryParam('ID');
    if (!cardId) {
      toast('card_id not found on this page, plan not requested.', true);
      return;
    }
    openOverlayShell(String(cardId));
    overlayStatus('Запрос плана у моста…');
    bridgeRequest({ type: 'fill_plan_request', token: bridgeToken(),
                    card_id: String(cardId) },
      function (err, reply) {
        if (err) {
          warn('fill_plan request failed:', err);
          overlayStatus('Ошибка запроса: ' + err.message, true);
          return;
        }
        var res = handleFillPlanReply(snap, cardId, reply);
        if (res === 'not_found') {
          pollForFillPlan(cardId, snap, 1);
        }
      });
  }

  // ---- Overlay (admin-mock styling, portable inline CSS) ----

  var OVERLAY_CSS =
    '#bcf5-overlay{position:fixed;top:0;left:0;right:0;bottom:0;z-index:2147483646;' +
    'background:rgba(40,45,50,.45);overflow:auto;padding:24px 12px;}' +
    '#bcf5-panel{max-width:940px;margin:0 auto;background:#f5f7f8;border:1px solid #b8c0c7;' +
    'border-radius:6px;font:13px Tahoma,Verdana,Arial,sans-serif;color:#1a1a1a;}' +
    '#bcf5-head{background:#dde2e6;border-bottom:1px solid #c6ccd1;padding:10px 14px;' +
    'font-weight:bold;font-size:14px;}' +
    '#bcf5-head small{font-weight:normal;color:#555;}' +
    '#bcf5-close{float:right;cursor:pointer;border:1px solid #aeb6bd;background:#eef1f3;' +
    'border-radius:4px;padding:2px 10px;font-size:13px;}' +
    '#bcf5-status{padding:8px 14px;background:#fffbe6;border-bottom:1px solid #d9c66a;}' +
    '#bcf5-status.err{background:#fdecea;border-bottom-color:#c00;}' +
    '#bcf5-rows{padding:4px 0;background:#fff;border-bottom:1px solid #aeb6bd;}' +
    '.bcf5-row{border-bottom:1px solid #e3e6e8;padding:8px 14px;}' +
    '.bcf5-row.applied-ok{border-left:5px solid #4caf50;background:#f2faf2;}' +
    '.bcf5-row.applied-fail{border-left:5px solid #c00;background:#fdf3f3;}' +
    '.bcf5-row.applied-manual{border-left:5px solid #e69500;background:#fff8e8;}' +
    '.bcf5-row.needs-manual{border-left:5px solid #e69500;background:#fff8e8;}' +
    '.bcf5-lab{font-weight:bold;}' +
    '.bcf5-fid{font:11px monospace;color:#777;margin-left:8px;}' +
    '.bcf5-badge{display:inline-block;border-radius:3px;padding:1px 7px;font-size:11px;' +
    'font-weight:bold;background:#1a73e8;color:#fff;margin-left:6px;}' +
    '.bcf5-review{background:#fff3cd;border:1px solid #d9c66a;color:#7a5b00;font-weight:normal;}' +
    '.bcf5-lock{background:#e0e2e4;border:1px solid #b9bcbe;color:#555;font-weight:normal;}' +
    '.bcf5-conf{font-weight:bold;margin-left:6px;}' +
    '.bcf5-cur{color:#333;margin-top:4px;} .bcf5-prop{color:#0b5d1e;margin-top:2px;}' +
    '.bcf5-cap{font-size:11px;color:#777;}' +
    '.bcf5-src{font-size:12px;margin-top:3px;} .bcf5-src a{margin-right:6px;}' +
    '.bcf5-note{font-size:11px;color:#555;font-style:italic;margin-top:3px;}' +
    '.bcf5-apply{margin-top:6px;} .bcf5-stat{margin-left:10px;font-weight:bold;}' +
    '.bcf5-stat.ok{color:#2e7d32;} .bcf5-stat.fail{color:#c00;} .bcf5-stat.manual{color:#b26a00;}' +
    '.bcf5-locknote{font-size:11px;color:#777;font-style:italic;margin-top:3px;}' +
    '#bcf5-btns{padding:10px 14px;background:#eef1f3;}' +
    '#bcf5-btns input{margin-right:8px;padding:4px 16px;font-size:13px;}' +
    '#bcf5-report{padding:10px 14px;background:#fff;display:none;border-top:1px solid #aeb6bd;}' +
    '.bcf5-rep-row{border-bottom:1px solid #eee;padding:6px 0;}' +
    '.bcf5-rep-row input[type=text]{width:60%;margin-left:8px;}' +
    '#bcf5-foot{padding:8px 14px;font-size:11px;color:#666;font-style:italic;' +
    'border-top:1px solid #c6ccd1;background:#f5f7f8;}';

  function ensureOverlayCss() {
    try {
      if (document.getElementById('bcf5-css')) { return; }
      var st = document.createElement('style');
      st.id = 'bcf5-css';
      st.type = 'text/css';
      st.appendChild(document.createTextNode(OVERLAY_CSS));
      (document.head || document.documentElement).appendChild(st);
    } catch (e) { /* overlay still works, unstyled */ }
  }

  function overlayEl() {
    return document.getElementById('bcf5-overlay');
  }

  function openOverlayShell(cardId) {
    ensureOverlayCss();
    closeOverlay(true);
    var ov = document.createElement('div');
    ov.id = 'bcf5-overlay';
    var panel = '' +
      '<div id="bcf5-panel">' +
      '<div id="bcf5-head">План заполнения <small>карточка ' + escHtml(cardId) + '</small>' +
      '<span id="bcf5-close" title="Закрыть">✕</span></div>' +
      '<div id="bcf5-status">…</div>' +
      '<div id="bcf5-rows"></div>' +
      '<div id="bcf5-btns">' +
      '<input type="button" id="bcf5-apply" value="Применить отмеченные" disabled> ' +
      '<input type="button" id="bcf5-retry" value="Заново"> ' +
      '<input type="button" id="bcf5-x" value="Закрыть">' +
      '</div>' +
      '<div id="bcf5-report"></div>' +
      '<div id="bcf5-foot">Черновой прогон (dry run): значения вносятся в форму, ' +
      'но скрипт никогда не нажимает «Сохранить»/«Применить» — сохранение всегда за вами. ' +
      'Поля с замком &#128274; роботу не менять: они не выводятся как изменяемые.</div>' +
      '</div>';
    ov.innerHTML = panel;
    document.body.appendChild(ov);
    function byId(id) { return document.getElementById(id); }
    byId('bcf5-close').onclick = function () { closeOverlay(); };
    byId('bcf5-x').onclick = function () { closeOverlay(); };
    byId('bcf5-retry').onclick = function () { requestFillPlan(); };
    byId('bcf5-apply').onclick = function () { applyChecked(); };
  }

  function closeOverlay(silent) {
    stopFillPlanPoll();
    try {
      var ov = overlayEl();
      if (ov) { ov.remove(); }
    } catch (e) {}
    if (!silent) { log('diff overlay closed.'); }
  }

  function overlayStatus(text, isError) {
    var el = document.getElementById('bcf5-status');
    if (!el) {
      if (isError) { toast(text, true); }
      return;
    }
    el.textContent = text;
    el.className = isError ? 'err' : '';
  }

  function renderPlanRows(snap, reply) {
    var byId = {};
    for (var i = 0; i < snap.fields.length; i++) {
      byId[snap.fields[i].field_id] = snap.fields[i];
    }
    var items = reply.fill_plan.items;
    var rows = [];
    var lockedSkipped = [];
    var unchecked = 0;
    for (var k = 0; k < items.length; k++) {
      var item = items[k];
      if (!item || typeof item.field_id !== 'string') { continue; }
      var sf = byId[item.field_id] || null;
      var label = (sf && sf.label) || item.label || item.field_id;
      if ((sf && sf.locked) || isLocked(item.field_id, label)) {
        // Belt and suspenders: bridge already strips locked items, but a
        // locked field must NEVER get a writable row even if it slips in.
        lockedSkipped.push(item.field_id);
        continue;
      }
      var conf = coerceConfidence(item.confidence);
      var checked = !item.needs_manual_review && conf >= FILL_CONFIDENCE_THRESHOLD;
      if (!checked) { unchecked++; }
      rows.push({ item: item, snapField: sf, label: label, conf: conf,
                  checked: checked });
    }
    var box = document.getElementById('bcf5-rows');
    if (!box) { return; }
    if (!rows.length) {
      box.innerHTML = '<div class="bcf5-row">В плане нет изменяемых полей. ' +
        (lockedSkipped.length ? 'Заблокированные пропущены: ' + escHtml(lockedSkipped.join(', ')) + '.' : '') +
        '</div>';
      overlayStatus('План получен, изменять нечего.', false);
      return;
    }
    var html = '';
    for (var r = 0; r < rows.length; r++) {
      var row = rows[r];
      var it = row.item;
      var curRaw = row.snapField ? row.snapField.value : '(нет в снимке)';
      var review = it.needs_manual_review
        ? '<span class="bcf5-badge bcf5-review">ручная проверка</span>' : '';
      var srcs = '';
      var urls = Object.prototype.toString.call(it.source_url) === '[object Array]'
        ? it.source_url : [];
      for (var u = 0; u < urls.length; u++) {
        var href = String(urls[u]);
        if (/^https?:\/\//i.test(href)) {
          srcs += '<a href="' + escHtml(href) + '" target="_blank" rel="noopener" ' +
            'title="' + escHtml(href) + '">[' + (u + 1) + ']</a>';
        }
      }
      html += '<div class="bcf5-row' +
        (it.needs_manual_review ? ' needs-manual' : '') +
        '" data-fid="' + escHtml(it.field_id) + '">' +
        '<label><input type="checkbox" class="bcf5-check"' +
        (row.checked ? ' checked' : '') + '> ' +
        '<span class="bcf5-lab">' + escHtml(row.label) + '</span></label>' +
        '<span class="bcf5-fid">' + escHtml(it.field_id) + '</span>' +
        '<span class="bcf5-badge">AI</span>' +
        '<span class="bcf5-conf" title="уверенность предложения">' +
        escHtml(String(row.conf)) + '</span>' + review +
        '<div class="bcf5-cur"><span class="bcf5-cap">Текущее значение → </span>' +
        '<span title="' + escHtml(fmtVal(curRaw)) + '">' +
        escHtml(shortVal(curRaw, 220)) + '</span></div>' +
        '<div class="bcf5-prop"><span class="bcf5-cap">Предложенное → </span>' +
        '<span title="' + escHtml(fmtProposed(it, row.snapField)) + '">' +
        escHtml(shortVal(fmtProposed(it, row.snapField), 400)) + '</span></div>' +
        (srcs ? '<div class="bcf5-src">Источники: ' + srcs + '</div>' : '') +
        (it.note ? '<div class="bcf5-note">' + escHtml(it.note) + '</div>' : '') +
        '<div class="bcf5-apply"><span class="bcf5-stat"></span></div>' +
        '</div>';
    }
    if (lockedSkipped.length) {
      html += '<div class="bcf5-row"><span class="bcf5-badge bcf5-lock">замок &#128274;</span>' +
        '<span class="bcf5-locknote">Пропущены как заблокированные (роботу не менять): ' +
        escHtml(lockedSkipped.join(', ')) + '.</span></div>';
    }
    // Stash row context for the apply step (no globals on window).
    box.innerHTML = html;
    box.__bcf5rows = rows;
    box.__bcf5card = reply.card_id;
    box.__bcf5cat = reply.category || '';
    var btn = document.getElementById('bcf5-apply');
    if (btn) { btn.disabled = false; }
    var extra = reply.stripped_locked && reply.stripped_locked.length
      ? ' Мост дополнительно отбросил заблокированные: ' +
        reply.stripped_locked.join(', ') + '.' : '';
    overlayStatus('План: ' + rows.length + ' полей' +
      (unchecked ? ' (' + unchecked + ' без галочки — низкая уверенность/ручная проверка)' : '') +
      '.' + extra + ' Отметьте нужные и нажмите «Применить отмеченные».', false);
    log('fill_plan rendered: ' + rows.length + ' writable rows, ' +
      lockedSkipped.length + ' locked skipped, card_id=' + reply.card_id);
  }

  // ---- Per-type write routines ----

  function fireDomEvent(el, name) {
    try {
      el.dispatchEvent(new Event(name, { bubbles: true }));
      return;
    } catch (e) { /* old engine fallback below */ }
    try {
      var ev = document.createEvent('Event');
      ev.initEvent(name, true, true);
      el.dispatchEvent(ev);
    } catch (e2) { /* last resort: no event */ }
  }

  function setNativeValue(el, value) {
    // Native value setter so Bitrix D7 widgets react, then input+change.
    var proto = null;
    try {
      if (el.tagName === 'TEXTAREA' &&
          window.HTMLTextAreaElement && HTMLTextAreaElement.prototype) {
        proto = HTMLTextAreaElement.prototype;
      } else if (window.HTMLInputElement && HTMLInputElement.prototype) {
        proto = HTMLInputElement.prototype;
      }
      if (proto) {
        var desc = Object.getOwnPropertyDescriptor(proto, 'value');
        if (desc && typeof desc.set === 'function') {
          desc.set.call(el, value);
        } else {
          el.value = value;
        }
      } else {
        el.value = value;
      }
    } catch (e) {
      el.value = value;
    }
    fireDomEvent(el, 'input');
    fireDomEvent(el, 'change');
  }

  function findFieldElements(fieldId) {
    var out = [];
    var list = null;
    try {
      list = document.querySelectorAll('[name="' + cssEscape(fieldId) + '"]');
    } catch (e) {
      return out;
    }
    for (var i = 0; i < list.length; i++) {
      if (!isTemplateNode(list[i])) { out.push(list[i]); }
    }
    return out;
  }

  function pickControl(els) {
    // Prefer a real editable control over hidden twins.
    for (var i = 0; i < els.length; i++) {
      var t = (els[i].tagName || '').toLowerCase();
      if (t === 'select' || t === 'textarea') { return els[i]; }
      if (t === 'input' && els[i].type !== 'hidden') { return els[i]; }
    }
    return els.length ? els[0] : null;
  }

  function matchOption(sel, wanted) {
    // Match by option VALUE first, then by visible TEXT (trimmed,
    // case-insensitive): the plan carries value codes, the page shows text.
    var w = String(wanted);
    var opts = sel.options;
    var i;
    for (i = 0; i < opts.length; i++) {
      if (opts[i].value === w) { return opts[i]; }
    }
    var wl = w.trim().toLowerCase();
    for (i = 0; i < opts.length; i++) {
      if ((opts[i].text || '').trim().toLowerCase() === wl) { return opts[i]; }
    }
    return null;
  }

  function applySelect(el, value) {
    var vals = asArray(value);
    if (el.multiple) {
      var wanted = [];
      for (var i = 0; i < vals.length; i++) {
        var opt = matchOption(el, vals[i]);
        if (!opt) {
          return { status: 'fail',
                   message: 'значение «' + vals[i] + '» нет в списке опций' };
        }
        wanted.push(opt);
      }
      for (var j = 0; j < el.options.length; j++) {
        el.options[j].selected = wanted.indexOf(el.options[j]) !== -1;
      }
    } else {
      if (!vals.length) {
        return { status: 'fail', message: 'пустое значение для списка' };
      }
      var single = matchOption(el, vals[0]);
      if (!single) {
        return { status: 'fail',
                 message: 'значение «' + vals[0] + '» нет в списке опций' };
      }
      el.value = single.value;
      // Some Bitrix builds need the selected flag spelled out.
      try { single.selected = true; } catch (e) {}
    }
    fireDomEvent(el, 'input');
    fireDomEvent(el, 'change');
    return { status: 'ok', message: 'применено ✓' };
  }

  function applyCheckable(els, value) {
    var vals = asArray(value).map(function (v) { return String(v); });
    var boxes = [];
    for (var i = 0; i < els.length; i++) {
      if ((els[i].tagName || '').toLowerCase() === 'input' &&
          (els[i].type === 'checkbox' || els[i].type === 'radio')) {
        boxes.push(els[i]);
      }
    }
    if (!boxes.length) {
      return { status: 'fail', message: 'флажок не найден' };
    }
    if (boxes.length === 1 && boxes[0].type === 'checkbox' && !vals.length) {
      return { status: 'fail', message: 'пустое значение для флажка' };
    }
    for (var b = 0; b < boxes.length; b++) {
      var box = boxes[b];
      var want;
      if (box.type === 'radio') {
        want = vals.indexOf(box.value) !== -1;
        if (want && !box.checked) {
          try { box.click(); } catch (e) { box.checked = true; }
        }
      } else if (boxes.length === 1 && vals.length === 1 &&
                 (vals[0] === 'true' || vals[0] === 'false' ||
                  vals[0] === 'Y' || vals[0] === 'N' ||
                  vals[0] === '1' || vals[0] === '0')) {
        want = (vals[0] === 'true' || vals[0] === 'Y' || vals[0] === '1');
        if (box.checked !== want) {
          try { box.click(); } catch (e) { box.checked = want; }
        }
      } else {
        want = vals.indexOf(box.value) !== -1;
        if (box.checked !== want) {
          try { box.click(); } catch (e) { box.checked = want; }
        }
      }
    }
    // F5 read-back: native confirm like the other writers. A checkbox that
    // did not take the value is honest needs_manual, never a fake ok.
    for (var v = 0; v < boxes.length; v++) {
      var chk = boxes[v];
      var expected;
      if (chk.type === 'radio') {
        expected = vals.indexOf(chk.value) !== -1;
      } else if (boxes.length === 1 && vals.length === 1 &&
                 (vals[0] === 'true' || vals[0] === 'false' ||
                  vals[0] === 'Y' || vals[0] === 'N' ||
                  vals[0] === '1' || vals[0] === '0')) {
        expected = (vals[0] === 'true' || vals[0] === 'Y' || vals[0] === '1');
      } else {
        expected = vals.indexOf(chk.value) !== -1;
      }
      if (!!chk.checked !== expected) {
        return { status: 'needs_manual',
                 message: 'флажок не подтвердился чтением — проверьте вручную' };
      }
    }
    // v1.3.3 (R3b): generic value-match branch only — if the plan's values
    // contain none of the DOM box values and nothing ends up checked, the
    // value did not fit the flag (mirrors applySelect's missing-option
    // behavior). The normal single-flag true/Y/1 path stays as-is (boolean
    // intent, not a value match); radios are excluded as well.
    var singleBoolPath = (boxes.length === 1 && vals.length === 1 &&
      (vals[0] === 'true' || vals[0] === 'false' ||
       vals[0] === 'Y' || vals[0] === 'N' ||
       vals[0] === '1' || vals[0] === '0'));
    if (!singleBoolPath) {
      var hasRadio = false;
      for (var g = 0; g < boxes.length; g++) {
        if (boxes[g].type === 'radio') { hasRadio = true; break; }
      }
      if (!hasRadio) {
        var matchedAny = false;
        for (var m = 0; m < boxes.length; m++) {
          if (vals.indexOf(boxes[m].value) !== -1) { matchedAny = true; break; }
        }
        if (!matchedAny) {
          var anyChecked = false;
          for (var u = 0; u < boxes.length; u++) {
            if (boxes[u].checked) { anyChecked = true; break; }
          }
          if (!anyChecked) {
            return { status: 'needs_manual',
                     message: 'значение не подошло к флажку — проверьте вручную' };
          }
        }
      }
    }
    return { status: 'ok', message: 'применено ✓' };
  }

  function applyTextControl(el, value) {
    if (Object.prototype.toString.call(value) === '[object Array]') {
      if (!value.length) {
        return { status: 'fail', message: 'пустое значение' };
      }
      value = value[0];
    }
    var wanted = String(value === null || value === undefined ? '' : value);
    if (!wanted) {
      return { status: 'fail', message: 'пустое значение' };
    }
    setNativeValue(el, wanted);
    if (el.value !== wanted) {
      return { status: 'fail',
               message: 'поле не приняло значение (виджет проигнорировал запись)' };
    }
    return { status: 'ok', message: 'применено ✓' };
  }

  // ---- Element-link / reference widgets (e.g. Бренд, PROP[32]) ----
  // Two layouts exist. (a) Hidden id-carrier + visible display input
  // sharing the SAME PROP name: Bitrix reads ONLY the hidden input on
  // save. (b) The real E-link layout (see saved AS-1050 DOM): a visible
  // TEXT input named PROP[n][...] holding the numeric element id, a "..."
  // picker button, and a sibling <span id="sp_..."> showing the display
  // name — no hidden carrier at all. On both layouts writing the brand
  // TEXT into the id input looks applied but saves back as "0" — so such
  // widgets must NEVER go through applyTextControl. Detection runs BEFORE
  // the text fallback in applyOneField. The writer re-detects the parts
  // live in the DOM; the snapshot marks these fields with the
  // 'linked/search' note (plus display_value since v1.2.2).
  var ELEMENT_LINK_PROP_RE = /^PROP\[\d+\]/;
  var NUMERIC_ID_RE = /^\d+$/;
  var LINKED_SEARCH_NOTE = 'linked/search';

  function elementLinkNameSpan(fieldId, anchor) {
    // Sibling <span id="sp_..."> showing the linked element's display
    // name. Prefer the span paired with this input (id suffix matches the
    // input key: PROP[32][267582:32] <-> sp_<table>_267582:32), else the
    // first sp_ span in the nearest scope. Scopes go nearest-first (same
    // table cell, then the whole field row), so multi-value widgets don't
    // cross-match.
    var key = '';
    var m = /\[([^\]]*)\]\s*$/.exec(String(fieldId || ''));
    if (m) { key = m[1]; }
    var scopes = [];
    try {
      if (anchor && anchor.parentElement) { scopes.push(anchor.parentElement); }
      if (anchor) {
        var row = fieldRow(anchor);
        if (row) { scopes.push(row); }
      }
    } catch (e) { /* scopes stays as-is */ }
    var fallback = null;
    for (var s = 0; s < scopes.length; s++) {
      var spans = null;
      try { spans = scopes[s].querySelectorAll('span[id^="sp_"]'); }
      catch (e2) { continue; }
      for (var i = 0; i < spans.length; i++) {
        if (isTemplateNode(spans[i])) { continue; }
        if (key && spans[i].id &&
            spans[i].id.slice(-(key.length + 1)) === '_' + key) {
          return spans[i];
        }
        if (!fallback) { fallback = spans[i]; }
      }
      if (fallback) { break; } // nearest scope wins
    }
    return fallback;
  }

  function elementLinkDisplayText(el) {
    var span = elementLinkNameSpan(el.getAttribute('name') || '', el);
    if (!span) { return ''; }
    try {
      return (span.textContent || '').replace(/\s+/g, ' ').trim();
    } catch (e) { return ''; }
  }

  function findElementLinkParts(fieldId, els) {
    var hidden = null;
    var display = null;
    var i;
    for (i = 0; i < els.length; i++) {
      var el = els[i];
      if ((el.tagName || '').toLowerCase() !== 'input') { continue; }
      var type = String(el.type || 'text').toLowerCase();
      if (type === 'hidden') {
        if (!hidden && el.getAttribute('name') === fieldId) { hidden = el; }
      } else if (type === 'checkbox' || type === 'radio' || type === 'file' ||
                 type === 'button' || type === 'submit' || type === 'reset' ||
                 type === 'image') {
        continue; // owned by the checkable/file paths, never a display
      } else if (!display) {
        display = el;
      }
    }
    if (!hidden) {
      // Hidden carrier under the exact plan name (same-name pair).
      try {
        var h = document.querySelector(
          'input[type="hidden"][name="' + cssEscape(fieldId) + '"]');
        if (h && !isTemplateNode(h)) { hidden = h; }
      } catch (e) { /* no hidden carrier */ }
    }
    if (hidden && !display) {
      // Display may carry no usable name: look next to the carrier, in the
      // same field row. Prefer a locked/readonly text input, then any text.
      try {
        var scope = fieldRow(hidden);
        if (scope) {
          var cands = scope.querySelectorAll(
            'input[type="text"], input[type="search"], input:not([type])');
          for (i = 0; i < cands.length; i++) {
            if (isTemplateNode(cands[i])) { continue; }
            if (cands[i].readOnly || cands[i].disabled) {
              display = cands[i];
              break;
            }
          }
          if (!display) {
            for (i = 0; i < cands.length; i++) {
              if (!isTemplateNode(cands[i])) { display = cands[i]; break; }
            }
          }
        }
      } catch (e2) { /* display stays null */ }
    }
    var parts = { hidden: hidden, display: display, span: null };
    // Layout (b): no hidden carrier — the display NAME lives in the
    // sibling <span id="sp_...">; resolve it for snapshot + apply.
    if (!hidden) {
      try {
        parts.span = elementLinkNameSpan(fieldId, display || hidden);
      } catch (e3) { /* span stays null */ }
    }
    return parts;
  }

  function isElementLinkWidget(fieldId, els, parts, snapField) {
    if (!ELEMENT_LINK_PROP_RE.test(String(fieldId || ''))) { return false; }
    if (parts && parts.hidden && parts.display &&
        parts.hidden !== parts.display) {
      return true; // layout (a): hidden id-carrier + display input
    }
    // Layout (b): named text input holds the numeric id, sibling span the
    // name. Gate on the snapshot's linked/search marker so plain PROP
    // text fields never route here. Checkbox/radio N-twins sharing the
    // name belong to applyCheckable, never here.
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      if ((el.tagName || '').toLowerCase() === 'input' &&
          (el.type === 'checkbox' || el.type === 'radio')) { return false; }
    }
    if (snapField && typeof snapField.note === 'string' &&
        snapField.note.indexOf(LINKED_SEARCH_NOTE) !== -1) {
      for (var j = 0; j < els.length; j++) {
        var tag = ((els[j].tagName || '').toLowerCase());
        if (tag !== 'input') { continue; }
        var t = String(els[j].type || 'text').toLowerCase();
        if (t === 'text' || t === 'search' || t === '') { return true; }
      }
    }
    return false;
  }

  function elementLinkCarrier(parts) {
    // The input Bitrix reads on save: the hidden carrier on layout (a),
    // the named text input itself on layout (b).
    if (parts && parts.hidden) { return parts.hidden; }
    var d = parts ? parts.display : null;
    if (d && (d.tagName || '').toLowerCase() === 'input') {
      var t = String(d.type || 'text').toLowerCase();
      if (t === 'text' || t === 'search' || t === '') { return d; }
    }
    return null;
  }

  function elementLinkIdFor(item, snapField) {
    // Resolve the linked element id from the plan item. Sources, in order:
    // explicit id keys (value_id / valueId / element_id), a purely numeric
    // item.value (the select mechanism: value carries the option code), or
    // an options entry whose value is numeric and whose code/text matches
    // the proposed value (plan-item options first, snapshot options next).
    function asId(raw) {
      var s = String(raw === null || raw === undefined ? '' : raw).trim();
      if (NUMERIC_ID_RE.test(s) && s !== '0') { return s; }
      return null;
    }
    var i, id;
    if (item) {
      var keys = ['value_id', 'valueId', 'element_id', 'elementId'];
      for (i = 0; i < keys.length; i++) {
        if (item[keys[i]] !== undefined && item[keys[i]] !== null) {
          id = asId(item[keys[i]]);
          if (id) { return id; }
        }
      }
    }
    var vals = asArray(item ? item.value : null).map(function (v) {
      return String(v === null || v === undefined ? '' : v);
    });
    for (i = 0; i < vals.length; i++) {
      id = asId(vals[i]);
      if (id) { return id; }
    }
    var optLists = [];
    if (item && item.options) { optLists.push(item.options); }
    if (snapField && snapField.options) { optLists.push(snapField.options); }
    for (i = 0; i < vals.length; i++) {
      var want = vals[i].trim().toLowerCase();
      if (!want) { continue; }
      for (var l = 0; l < optLists.length; l++) {
        var list = optLists[l];
        if (Object.prototype.toString.call(list) !== '[object Array]') {
          continue;
        }
        for (var o = 0; o < list.length; o++) {
          var entry = list[o];
          if (!entry) { continue; }
          var code = entry.value !== undefined
            ? String(entry.value).trim() : '';
          if (!NUMERIC_ID_RE.test(code) || code === '0') { continue; }
          var text = (entry.text !== undefined ? String(entry.text) : '')
            .trim().toLowerCase();
          if (code === want || (text && text === want)) { return code; }
        }
      }
    }
    return null;
  }

  function nativeInputValue(el) {
    // Read back through the native getter (the attribute may lie on widgets).
    try {
      if (window.HTMLInputElement && HTMLInputElement.prototype) {
        var desc = Object.getOwnPropertyDescriptor(
          HTMLInputElement.prototype, 'value');
        if (desc && typeof desc.get === 'function') {
          return desc.get.call(el);
        }
      }
    } catch (e) { /* fall through to the plain read */ }
    return el.value;
  }

  function applyElementLink(fieldId, parts, item, snapField) {
    var vals = asArray(item ? item.value : null);
    var wantedText = vals.length ? String(vals[0]) : '';
    var id = elementLinkIdFor(item, snapField);
    if (!id) {
      // Text-only proposal (e.g. brand "RUKO" with no element id):
      // write NOTHING, manual review.
      return { status: 'manual',
               message: 'справочник — заполните вручную (значение: ' +
                 fmtVal(wantedText) + ')' };
    }
    if (!parts.hidden) {
      // No hidden carrier: layout (b) writes the id into the named text
      // input itself (see elementLinkCarrier); without any carrier there
      // is nothing safe to write.
      if (!elementLinkCarrier(parts)) {
        return { status: 'manual',
                 message: 'справочник — заполните вручную' };
      }
    }
    var carrier = elementLinkCarrier(parts);
    setNativeValue(carrier, id);
    // Display text: best effort only, never affects the verdict.
    var label = wantedText;
    var opts = (item && item.options) || (snapField && snapField.options);
    if (Object.prototype.toString.call(opts) === '[object Array]') {
      for (var o = 0; o < opts.length; o++) {
        if (opts[o] && String(opts[o].value) === String(id) &&
            opts[o].text) {
          label = String(opts[o].text);
          break;
        }
      }
    }
    try {
      // Layout (a): label goes into the display input. Never touch the
      // carrier itself here — on layout (b) display IS the carrier and
      // already holds the id.
      if (parts.display && parts.display !== carrier && label) {
        parts.display.value = label;
        fireDomEvent(parts.display, 'input');
        fireDomEvent(parts.display, 'change');
      }
      // Layout (b): the name shows in the sibling span, not an input.
      if (parts.span && label) {
        parts.span.textContent = label;
      }
    } catch (e) { /* display update is non-fatal */ }
    var got = null;
    try { got = nativeInputValue(carrier); } catch (e2) { got = null; }
    if (String(got) === String(id)) {
      return { status: 'ok', message: 'применено ✓' };
    }
    return { status: 'manual',
             message: 'справочник — заполните вручную' };
  }

  // ---- BXHtmlEditor path (DETAIL_TEXT and friends) ----

  function editorFor(fieldId) {
    try {
      if (window.BXHtmlEditor &&
          typeof window.BXHtmlEditor.Get === 'function') {
        return window.BXHtmlEditor.Get(fieldId) || null;
      }
    } catch (e) { /* no editor API */ }
    return null;
  }

  function isEditorOwned(fieldId) {
    // The editor owns the field only while it hides the real textarea
    // (visual mode). In plain-text mode the textarea is visible and the
    // native setter is the correct path.
    var ta = null;
    try { ta = document.getElementById('bxed_' + fieldId); } catch (e) {}
    if (!ta || !editorFor(fieldId)) { return false; }
    try {
      if (ta.style && ta.style.display === 'none') { return true; }
    } catch (e) {}
    try {
      var box = document.getElementById('bx-html-editor-' + fieldId);
      if (box && box.style.display !== 'none' && box.offsetParent !== null) {
        return true;
      }
    } catch (e2) {}
    return false;
  }

  function stripTags(html) {
    try {
      var d = document.createElement('div');
      d.innerHTML = String(html);
      return (d.textContent || '').replace(/\s+/g, ' ').trim();
    } catch (e) {
      return String(html).replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
    }
  }

  // Shared textarea fallback for editor-backed fields (DETAIL_TEXT,
  // PROP_468__... / PROP_506__... verbatim, PROP[468] / PROP[506]
  // canonical — the agent emits either form and the bridge validator
  // tolerates both). Lookup order: the bxed_<id> editor textarea, then
  // any exact-name textarea, then the first live textarea whose name
  // canonicalizes to the same id (modmCanonFieldName semantics, cf.
  // bridge snapshot_code). Template-row clones never match.
  function findRichTextarea(fieldId) {
    var ta = null;
    try { ta = document.getElementById('bxed_' + fieldId); } catch (e) {}
    if (ta && (ta.tagName || '').toLowerCase() === 'textarea') { return ta; }
    var els = null;
    try { els = findFieldElements(fieldId); } catch (e2) { els = null; }
    if (els) {
      for (var i = 0; i < els.length; i++) {
        if ((els[i].tagName || '').toLowerCase() === 'textarea') {
          return els[i];
        }
      }
    }
    var want = null;
    try { want = modmCanonFieldName(fieldId); } catch (e3) { want = null; }
    if (want && /^(PROP\[\d+\]|DETAIL_TEXT)$/.test(want)) {
      var all = null;
      try { all = document.querySelectorAll('textarea[name]'); } catch (e4) {}
      if (all) {
        for (var j = 0; j < all.length; j++) {
          if (isTemplateNode(all[j])) { continue; }
          var nm = '';
          try { nm = all[j].getAttribute('name') || ''; } catch (e5) { continue; }
          var canon = '';
          try { canon = modmCanonFieldName(nm); } catch (e6) { continue; }
          if (canon === want) { return all[j]; }
        }
      }
    }
    return null;
  }

  // Direct write into the rich field's textarea (native setter +
  // input/change, bubbles) with editor-aware read-back. Shared by the
  // bridge rich-text path (source mode + every editor-failure fallback)
  // and the mod-master desc writer. Reports ok ONLY on read-back
  // match; otherwise needs_manual — never a fake ok.
  function richTextareaFallback(fieldId, html, done) {
    var text = String(html === null || html === undefined ? '' : html);
    if (!text.trim()) {
      done({ status: 'fail', message: 'пустое значение' });
      return;
    }
    var ta = null;
    try { ta = findRichTextarea(fieldId); } catch (e) {}
    if (!ta) {
      done({ status: 'needs_manual',
             message: 'поле-редактор не найдено — заполните вручную' });
      return;
    }
    var res = null;
    try { res = applyTextControl(ta, text); }
    catch (e2) {
      res = { status: 'fail', message: 'запись не удалась (' + e2 + ')' };
    }
    if (!res || res.status !== 'ok') {
      done({ status: 'needs_manual',
             message: 'поле не приняло значение — заполните вручную' });
      return;
    }
    // Editor-aware verify: in visual mode the live content may sit in
    // the BXHtmlEditor instance, in source mode in the textarea itself.
    var back = '';
    try { back = snapshotTextareaValue(ta, fieldId) || ''; }
    catch (e3) {}
    var chunk = '';
    try { chunk = stripTags(text).slice(0, 60); } catch (e4) {}
    if (back && chunk && stripTags(back).indexOf(chunk.slice(0, 40)) !== -1) {
      done({ status: 'ok',
             message: 'применено ✓ (напрямую в поле, проверено чтением)' });
      return;
    }
    done({ status: 'needs_manual',
           message: 'записано в поле, но чтение не подтвердило — проверьте вручную' });
  }

  // Editor-owned field whose editor would not take the value: last
  // resort is the shared textarea fallback. A verified direct write
  // still reports needs_manual, not ok — the save may prefer the
  // editor content, so the owner must eyeball it before saving.
  function richFallbackAsManual(fieldId, html, done, why) {
    richTextareaFallback(fieldId, html, function (res2) {
      if (res2 && res2.status === 'ok') {
        done({ status: 'needs_manual',
               message: why + ', записано напрямую в поле — ' +
                        'проверьте визуально перед сохранением' });
        return;
      }
      done(res2);
    });
  }

  function applyRichText(fieldId, value, done) {
    var html = String(value === null || value === undefined ? '' : value);
    if (!html.trim()) {
      done({ status: 'fail', message: 'пустое значение' });
      return;
    }
    if (!isEditorOwned(fieldId)) {
      // Plain-text mode (or editor absent): straight to the field.
      richTextareaFallback(fieldId, html, done);
      return;
    }
    // Visual mode: editor-first. The hidden textarea is NOT written
    // directly here — a half-write there would be lost on save. Every
    // editor failure below falls back to the shared textarea writer
    // (which still reports needs_manual under an owned editor).
    var ed = editorFor(fieldId);
    if (!ed) {
      richFallbackAsManual(fieldId, html, done, 'редактор недоступен');
      return;
    }
    function verify() {
      var chunk = stripTags(html).slice(0, 60);
      try {
        if (ed.GetContent && chunk) {
          var got = stripTags(ed.GetContent());
          if (got.indexOf(chunk.slice(0, 40)) !== -1) {
            return { status: 'ok', message: 'применено ✓ (проверено чтением)' };
          }
        }
      } catch (e) { /* readback best-effort */ }
      // Read-back unavailable or mismatch: do NOT claim ok — the write is
      // unverified, the owner must check the editor visually.
      return { status: 'needs_manual',
               message: 'редактор не подтвердил сохранение — проверьте вручную' };
    }
    function setNow() {
      try {
        ed.SetContent(html, true);
      } catch (e) {
        richFallbackAsManual(fieldId, html, done, 'редактор отклонил запись');
        return;
      }
      var v = verify();
      if (v && v.status === 'ok') {
        done(v);
        return;
      }
      richFallbackAsManual(fieldId, html, done,
                           'редактор не подтвердил сохранение');
    }
    var inited = false;
    try { inited = !!(ed.sandbox && ed.sandbox.inited); } catch (e) {}
    if (inited) {
      setNow();
      return;
    }
    // Editor frame not ready yet: wait for its init event, bounded.
    var finished = false;
    var timer = setTimeout(function () {
      if (!finished) {
        finished = true;
        richFallbackAsManual(fieldId, html, done,
                             'редактор не инициализировался');
      }
    }, FILL_EDITOR_WAIT_MS);
    function onReady() {
      if (finished) { return; }
      finished = true;
      clearTimeout(timer);
      setNow();
    }
    try {
      if (window.BX && typeof window.BX.addCustomEvent === 'function') {
        window.BX.addCustomEvent(ed, 'OnCreateIframeAfter', onReady);
        try {
          if (ed.sandbox && ed.sandbox.inited) { onReady(); }
        } catch (e) {}
      } else {
        clearTimeout(timer);
        finished = true;
        richFallbackAsManual(fieldId, html, done, 'нет шины событий BX');
      }
    } catch (e) {
      clearTimeout(timer);
      finished = true;
      richFallbackAsManual(fieldId, html, done, 'редактор недоступен');
    }
  }

  // Custom-dropdown fallback: class-agnostic, row-scoped, never touches
  // save-like controls. Fires only when no [name=] control exists at all
  // (on this site selects are native <select>, so this is a safety net).
  var SAVE_LIKE_RE = /сохран|примен|удалить|delete|save|apply/i;

  function visibleNewTexts(beforeSet) {
    var found = [];
    var els = document.querySelectorAll('a, li, div, span, button');
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      try {
        if (!el.offsetParent) { continue; }
        var t = (el.textContent || '').trim();
        if (!t || t.length > 120 || beforeSet[t]) { continue; }
        // Leaf-ish nodes only: skip containers duplicating child text.
        if (el.children.length > 2) { continue; }
        found.push({ el: el, text: t });
      } catch (e) { /* skip exotic nodes */ }
    }
    return found;
  }

  function tryCustomDropdown(fieldId, snapField, value, done) {
    var wanted = asArray(value).map(function (v) { return String(v); });
    if (!wanted.length) {
      done({ status: 'fail', message: 'пустое значение' });
      return;
    }
    // Resolve value codes to visible option text via the snapshot.
    var texts = [];
    for (var i = 0; i < wanted.length; i++) {
      var t = optionTextFor(snapField, wanted[i]);
      texts.push(t !== null ? t.replace(/\s*\(код .*\)$/, '') : wanted[i]);
    }
    var scope = document;
    try {
      if (snapField && snapField.selector) {
        var anchor = document.querySelector(snapField.selector);
        if (anchor) { scope = fieldRow(anchor) || document; }
      }
    } catch (e) { /* stay document-scoped */ }
    var openers = scope.querySelectorAll(
      'input[type="button"], button, a, [role="button"], [tabindex]');
    var before = {};
    var all = visibleNewTexts({});
    for (var a = 0; a < all.length; a++) { before[all[a].text] = true; }
    var opened = false;
    for (var o = 0; o < openers.length; o++) {
      var op = openers[o];
      try {
        if (!op.offsetParent) { continue; }
        var cap = ((op.value || '') + ' ' + (op.textContent || '')).trim();
        if (SAVE_LIKE_RE.test(cap)) { continue; } // never touch save-like
        op.click();
        opened = true;
        break;
      } catch (e) { /* try next opener */ }
    }
    if (!opened) {
      done({ status: 'needs_manual',
             message: 'элемент не найден в форме — заполните вручную' });
      return;
    }
    setTimeout(function () {
      var cands = visibleNewTexts(before);
      for (var c = 0; c < cands.length; c++) {
        if (texts.indexOf(cands[c].text) !== -1) {
          try {
            cands[c].el.click();
            done({ status: 'ok',
                   message: 'применено кликом (проверьте визуально)' });
          } catch (e) {
            done({ status: 'needs_manual',
                   message: 'клик не удался — заполните вручную' });
          }
          return;
        }
      }
      done({ status: 'needs_manual',
             message: 'вариант «' + texts[0] + '» не найден в списке — заполните вручную' });
    }, FILL_DROPDOWN_WAIT_MS);
  }

  // SEO template twin: every IPROPERTY_TEMPLATES[…][TEMPLATE]
  // textarea has an [INHERITED] twin checkbox («Изменить для этого
  // элемента») on the same card. While inheritance is ON (twin
  // unchecked) Bitrix drops the per-element template on save, so an
  // applied value silently vanishes. Before writing a TEMPLATE value
  // the twin is therefore ensured CHECKED (override for this element =
  // inheritance OFF): native click first so the inline Bitrix onclick
  // (updateInheritedPropertiesTemplates) runs, native checked setter +
  // change event + direct Bitrix refresh as fallback. Best-effort: a
  // missing twin never fails the apply.
  // NOTE on naming: CHECKED is the keep-the-value state (hidden Y +
  // checkbox value-N pair: checked submits N = do-not-inherit; the
  // saved owner pages show checked twins next to custom template
  // text). An unchecked twin would re-enable inheritance and lose the
  // value on save.
  var SEO_TEMPLATE_RE = /^IPROPERTY_TEMPLATES\[.+\]\[TEMPLATE\]$/;
  function ensureSeoTwinChecked(fieldId) {
    // Returns 'flipped' (was off, now on), 'already' (was already on),
    // or '' (not applicable / no twin / could not set).
    var twinName = '';
    try {
      if (!SEO_TEMPLATE_RE.test(String(fieldId))) { return ''; }
      twinName = String(fieldId).replace(/\[TEMPLATE\]$/, '[INHERITED]');
    } catch (e) { return ''; }
    var twin = null;
    try {
      var list = document.querySelectorAll(
        '[name="' + cssEscape(twinName) + '"]');
      for (var i = 0; i < list.length; i++) {
        if (isTemplateNode(list[i])) { continue; }
        if ((list[i].tagName || '').toLowerCase() === 'input' &&
            (list[i].type === 'checkbox' || list[i].type === 'radio')) {
          twin = list[i];
          break;
        }
      }
    } catch (e2) { return ''; }
    if (!twin) { return ''; }
    try {
      if (twin.checked) { return 'already'; }
    } catch (e3) { return ''; }
    try { twin.click(); } catch (e4) { /* setter fallback below */ }
    var on = false;
    try { on = !!twin.checked; } catch (e5) {}
    if (!on) {
      try {
        var proto = window.HTMLInputElement &&
          HTMLInputElement.prototype;
        var desc = proto &&
          Object.getOwnPropertyDescriptor(proto, 'checked');
        if (desc && typeof desc.set === 'function') {
          desc.set.call(twin, true);
        } else {
          twin.checked = true;
        }
      } catch (e6) {
        try { twin.checked = true; } catch (e7) { return ''; }
      }
      fireDomEvent(twin, 'input');
      fireDomEvent(twin, 'change');
      try {
        if (window.InheritedPropertiesTemplates &&
            typeof window.InheritedPropertiesTemplates
              .updateInheritedPropertiesTemplates === 'function') {
          window.InheritedPropertiesTemplates
            .updateInheritedPropertiesTemplates();
        }
      } catch (e8) { /* nice-to-have */ }
      try { on = !!twin.checked; } catch (e9) {}
    }
    return on ? 'flipped' : '';
  }

  function applyOneField(row, done) {
    var item = row.item;
    var fieldId = item.field_id;
    // Final lock gate: never write a locked field, whatever the plan says.
    // (The mod-master NAME row threads row.lockExempt through here — the
    // historical PROP[104] caller was removed in v1.3.5; the pipeline path
    // never sets it, so its behavior is unchanged.)
    if (isLocked(fieldId, row.label, row.lockExempt)) {
      done({ status: 'needs_manual',
             message: 'заблокировано (роботу не менять) — пропущено' });
      return;
    }
    if (row.snapField && row.snapField.type === 'file') {
      done({ status: 'needs_manual',
             message: 'поле-файл: загрузка из плана не поддерживается' });
      return;
    }
    if (isRichTextId(fieldId) ||
        fieldId === 'PROP[468]' || fieldId === 'PROP[506]') {
      // Canonical PROP ids the agent sometimes emits (the bridge
      // validator tolerates them): the two editor-backed props join the
      // rich-text path so they reach the editor + shared textarea
      // fallback; every other canonical id keeps today's behavior.
      applyRichText(fieldId, item.value, done);
      return;
    }
    var els = findFieldElements(fieldId);
    if (!els.length) {
      tryCustomDropdown(fieldId, row.snapField, item.value, done);
      return;
    }
    var linkParts = findElementLinkParts(fieldId, els);
    if (isElementLinkWidget(fieldId, els, linkParts, row.snapField)) {
      // Reference widget (hidden id-carrier + display input, or named
      // text id-input + sibling name span): never the plain-text path
      // (it saves back as "0").
      done(applyElementLink(fieldId, linkParts, item, row.snapField));
      return;
    }
    var el = pickControl(els);
    var tag = (el.tagName || '').toLowerCase();
    if (tag === 'select') {
      done(applySelect(el, item.value));
      return;
    }
    if (tag === 'input' && (el.type === 'checkbox' || el.type === 'radio')) {
      done(applyCheckable(els, item.value));
      return;
    }
    if (tag === 'input' && el.type === 'file') {
      done({ status: 'needs_manual',
             message: 'поле-файл: загрузка из плана не поддерживается' });
      return;
    }
    // SEO templates: inheritance ON (twin unchecked) drops the
    // per-element value on save — ensure the [INHERITED] twin is
    // checked (override) before writing the text.
    var twinNote = '';
    if (SEO_TEMPLATE_RE.test(String(fieldId))) {
      try {
        if (ensureSeoTwinChecked(fieldId) === 'flipped') {
          twinNote = ' (наследование выкл. ✓)';
        }
      } catch (e) { /* best-effort: never blocks the write */ }
    }
    var textRes = applyTextControl(el, item.value);
    if (twinNote && textRes && textRes.status === 'ok') {
      textRes.message += twinNote;
    }
    done(textRes);
  }

  function markLiveField(fieldId, status) {
    // Live-form outline mirrors the overlay verdict colors: green = ok,
    // amber = manual (fill in by hand), red = true failure only.
    // Accepts 'ok' | 'manual' | 'fail' (plain true/false kept working).
    var color = '#c00';
    if (status === true || status === 'ok') { color = '#4caf50'; }
    else if (status === 'manual') { color = '#e69500'; }
    try {
      var els = findFieldElements(fieldId);
      for (var i = 0; i < els.length; i++) {
        if (!els[i].offsetParent) { continue; }
        els[i].style.outline = '2px solid ' + color;
        els[i].style.outlineOffset = '1px';
      }
    } catch (e) { /* marker is nice-to-have */ }
  }

  function applyChecked() {
    var box = document.getElementById('bcf5-rows');
    if (!box || !box.__bcf5rows) { return; }
    var rows = box.__bcf5rows;
    var checks = box.querySelectorAll('.bcf5-check');
    var queue = [];
    for (var i = 0; i < rows.length && i < checks.length; i++) {
      if (checks[i].checked && !rows[i].done) { queue.push(i); }
    }
    if (!queue.length) {
      overlayStatus('Ничего не отмечено (или всё уже применено).', true);
      // Still capture the confirmation for the learning loop when fresh
      // (never-applied) proposals remain: all of them count as rejected.
      // Pure re-clicks after everything was applied send nothing new.
      var fresh = rows.some(function (r) { return !r.done; });
      if (fresh) { autoSendApplyResult(); }
      return;
    }
    var btn = document.getElementById('bcf5-apply');
    if (btn) { btn.disabled = true; }
    overlayStatus('Применение: 0/' + queue.length + '…', false);
    var pos = 0;
    function next() {
      if (pos >= queue.length) {
        if (btn) { btn.disabled = false; }
        overlayStatus('Готово: применено ' + pos + ' полей. ' +
          'Проверьте значения в форме, затем либо уйдите БЕЗ сохранения ' +
          '(черновой прогон), либо сохраните сами.', false);
        showReportSection();
        autoSendApplyResult();
        return;
      }
      var idx = queue[pos];
      var row = rows[idx];
      applyOneField(row, function (res) {
        row.done = true;
        row.result = res;
        var rowEl = box.querySelector('[data-fid="' + cssEscape(row.item.field_id) + '"]');
        if (rowEl) {
          var stat = rowEl.querySelector('.bcf5-stat');
          if (stat) {
            stat.textContent = res.message;
            stat.className = 'bcf5-stat ' +
              (res.status === 'ok' ? 'ok'
                : (res.status === 'needs_manual' || res.status === 'manual')
                  ? 'manual' : 'fail');
          }
          rowEl.className += res.status === 'ok' ? ' applied-ok'
            : (res.status === 'needs_manual' || res.status === 'manual')
              ? ' applied-manual' : ' applied-fail';
          var chk = rowEl.querySelector('.bcf5-check');
          if (chk) { chk.disabled = true; }
        }
        if (res.status === 'ok') {
          unsavedApplied = true;
          markLiveField(row.item.field_id, 'ok');
        } else if (res.status === 'needs_manual' || res.status === 'manual') {
          markLiveField(row.item.field_id, 'manual');
        } else {
          markLiveField(row.item.field_id, 'fail');
        }
        pos++;
        overlayStatus('Применение: ' + pos + '/' + queue.length + '…', false);
        log('apply ' + row.item.field_id + ': ' + res.status + ' — ' + res.message);
        next();
      });
    }
    next();
  }

  // ---- Correction loop (apply_result) ----

  function autoSendApplyResult() {
    // Learning loop: after every apply confirmation, capture ONE apply_result
    // covering EVERY proposal shown in the preview — no manual step needed:
    // unchecked → rejected; applied ok → approved; fail/manual/needs_manual
    // → rejected (reason goes to the console log; the wire contract carries
    // field_id strings only). Best-effort: failures warn() only and never
    // block the already-finished apply flow. The manual «Отчёт о
    // корректировках» below stays as an additional step for hand corrections.
    var box = document.getElementById('bcf5-rows');
    if (!box || !box.__bcf5rows || !box.__bcf5rows.length) { return; }
    var cardId = box.__bcf5card || queryParam('ID') || '';
    var category = box.__bcf5cat || '';
    var approved = [];
    var rejected = [];
    for (var i = 0; i < box.__bcf5rows.length; i++) {
      var r = box.__bcf5rows[i];
      var fid = r.item.field_id;
      if (r.done && r.result && r.result.status === 'ok') {
        approved.push(fid);
      } else {
        rejected.push(fid);
        if (r.done && r.result) {
          log('auto apply_result: rejected ' + fid + ' (' + r.result.status +
              ' — ' + r.result.message + ')');
        } else {
          log('auto apply_result: rejected ' + fid + ' (unchecked)');
        }
      }
    }
    bridgeRequest({ type: 'apply_result', token: bridgeToken(),
                    payload: { card_id: String(cardId),
                               category: String(category),
                               approved: approved, rejected: rejected,
                               user_corrections: [] } },
      function (err, reply) {
        if (err) {
          warn('auto apply_result failed (best-effort, the apply itself is unaffected):', err);
          return;
        }
        if (reply && reply.type === 'apply_result_ack') {
          log('auto apply_result ack: written=' + reply.written +
              ' path=' + reply.path +
              ' (approved=' + approved.length +
              ' rejected=' + rejected.length + ')');
          var stat = document.getElementById('bcf5-rep-stat');
          if (stat) {
            stat.textContent = 'Автоматически записано: ' + reply.written +
              ' (' + reply.path + '). Ниже можно добавить правки вручную.';
          }
        } else {
          warn('auto apply_result: unexpected reply (best-effort):', reply);
        }
      });
  }

  function showReportSection() {
    var box = document.getElementById('bcf5-rows');
    var rep = document.getElementById('bcf5-report');
    if (!box || !box.__bcf5rows || !rep) { return; }
    // Every applied row is reportable — including manual/fail ones, so the
    // owner can reject or correct them by hand on top of the auto-capture.
    var rows = box.__bcf5rows.filter(function (r) {
      return r.done && r.result;
    });
    if (!rows.length) {
      rep.style.display = '';
      rep.innerHTML = '<b>Отчёт о корректировках:</b> нет применённых полей — отправлять нечего.';
      return;
    }
    var html = '<b>Отчёт о корректировках</b> <span style="color:#555">(необязательно; ' +
      'помогает роботу учиться на правках)</span>';
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      html += '<div class="bcf5-rep-row" data-fid="' + escHtml(r.item.field_id) + '">' +
        '<span title="' + escHtml(r.item.field_id) + '">' + escHtml(r.label) + '</span>: ' +
        '<span style="color:#0b5d1e">' + escHtml(shortVal(fmtProposed(r.item, r.snapField), 120)) + '</span><br>' +
        '<label><input type="checkbox" class="bcf5-reject"> отклонить</label>' +
        '<input type="text" class="bcf5-fix" placeholder="исправленное значение (если правили вручную)">' +
        '</div>';
    }
    html += '<div style="margin-top:8px"><input type="button" id="bcf5-send-rep" ' +
      'value="Отправить отчёт о корректировках"> <span id="bcf5-rep-stat"></span></div>';
    rep.style.display = '';
    rep.innerHTML = html;
    document.getElementById('bcf5-send-rep').onclick = function () {
      sendApplyReport();
    };
  }

  function sendApplyReport() {
    var box = document.getElementById('bcf5-rows');
    var rep = document.getElementById('bcf5-report');
    if (!box || !rep) { return; }
    var cardId = box.__bcf5card || queryParam('ID') || '';
    var category = box.__bcf5cat || '';
    var approved = [];
    var rejected = [];
    var corrections = [];
    var repRows = rep.querySelectorAll('.bcf5-rep-row');
    // Map field_id -> proposed value for the corrections payload.
    var proposedById = {};
    for (var i = 0; i < box.__bcf5rows.length; i++) {
      var rr = box.__bcf5rows[i];
      proposedById[rr.item.field_id] = rr.item.value;
    }
    for (var k = 0; k < repRows.length; k++) {
      var fid = repRows[k].getAttribute('data-fid');
      var rej = repRows[k].querySelector('.bcf5-reject');
      var fix = repRows[k].querySelector('.bcf5-fix');
      var final = fix ? fix.value.trim() : '';
      if (final) {
        corrections.push({ field_id: fid,
                           proposed: proposedById[fid] === undefined
                             ? null : proposedById[fid],
                           final: final });
      } else if (rej && rej.checked) {
        rejected.push(fid);
      } else {
        approved.push(fid);
      }
    }
    var stat = document.getElementById('bcf5-rep-stat');
    function say(t) { if (stat) { stat.textContent = t; } }
    say('Отправка…');
    bridgeRequest({ type: 'apply_result', token: bridgeToken(),
                    payload: { card_id: String(cardId), category: String(category),
                               approved: approved, rejected: rejected,
                               user_corrections: corrections } },
      function (err, reply) {
        if (err) {
          warn('apply_result failed:', err);
          say('Ошибка: ' + err.message);
          toast('apply_result failed: ' + err.message, true);
          return;
        }
        if (reply && reply.type === 'apply_result_ack') {
          say('Записано событий: ' + reply.written + ' (' + reply.path + '). Спасибо!');
          log('apply_result ack: written=' + reply.written + ' path=' + reply.path);
          toast('Отчёт отправлен: ' + reply.written + ' событий.', false);
        } else if (reply && reply.type === 'error') {
          say('Мост отказал: ' + reply.code);
          toast('apply_result rejected: ' + reply.code, true);
        } else {
          say('Неожиданный ответ (см. консоль).');
          warn('apply_result: unexpected reply:', reply);
        }
      });
  }

  // Partial-apply / unsaved-changes warning: if the tab dies mid-apply or
  // the owner navigates away with applied-but-unsaved values, the browser
  // asks for confirmation. (The dry-run checklist tells the owner to
  // expect this prompt and confirm leaving without saving.)
  try {
    window.addEventListener('beforeunload', function (e) {
      if (!unsavedApplied) { return; }
      e.preventDefault();
      e.returnValue = 'В форму внесены применённые значения, но карточка не сохранена. Уйти без сохранения?';
    });
    // Once the owner legitimately saves, the warning must stop nagging.
    var saveForm = document.querySelector('form[name^="form_element_"]');
    if (saveForm) {
      saveForm.addEventListener('submit', function () { unsavedApplied = false; });
    }
  } catch (e) { /* warning is nice-to-have */ }

  function ensureLauncher() {
    try {
      if (document.getElementById('bcf5-launch')) { return; }
      var b = document.createElement('input');
      b.id = 'bcf5-launch';
      b.type = 'button';
      b.value = 'Заполнить по плану';
      b.title = 'Запросить fill_plan у моста и показать дифф-превью (Stage 5)';
      b.style.cssText = 'position:fixed;left:16px;bottom:16px;z-index:2147483645;' +
        'padding:8px 16px;font:13px Tahoma,sans-serif;cursor:pointer;' +
        'background:#fff;border:2px solid #1a73e8;border-radius:6px;color:#1a73e8;' +
        'box-shadow:0 2px 10px rgba(0,0,0,.3);';
      b.onclick = function () { requestFillPlan(); };
      document.body.appendChild(b);
    } catch (e) { /* launcher is nice-to-have; menu command remains */ }
  }

  // ==== Modification Master pilot (v1.3.1, additive) ====
  // Fills "modification" cards (one per size) from a stored parent series
  // table + a stored ready-mod description template. Local only: series and
  // template live in this browser's localStorage, nothing is sent anywhere.
  // Reuses the Stage-5 overlay styling, verdict mapping and per-type writers
  // (applyOneField incl. the BXHtmlEditor path).
  // Automation scope (owner decision): NAME (from the ready-mod template,
  // size substitution, pre-checked only when it differs) plus DETAIL_TEXT
  // plus every filled field of the reference (template) card, copied into
  // the mod's EMPTY fields only (v1.3.20 copy-from-reference; the old
  // parent-common PROP[32]/[33]/[47] fill rows are gone).
  // NEVER written in the master fill path (hard owner rule): PROP[104]
  // (articul — always by hand), PROP[798], PROP[802], PROP[266].
  // PROP[14] («Родительский элемент») IS copied from the template card
  // into EMPTY mod fields only (v1.3.30: v1.3.29 ban reverted — the owner
  // fills the parent id on the template herself); a filled PROP[14] is
  // never overwritten (generic only-when-empty copied-rows rule).
  // The remaining linking (PROP[256]) stays manual.
  // No apply_result is sent to the bridge (pilot stays local-only).
  // NEVER touched here: PROP[256], PROP[28]/[644].

  var MODM_PREFIX = 'bcf5modmaster:';
  // (d) Configurable-by-nature prop ids live here, not baked in below.
  var MODM_FIELDS = { ARTICLE: '104', SIZE: '798',
                      BRAND: '32', UNIT: '33',
                      MATERIAL: '47' };
  // NOTE (v1.3.19, hard owner rule): ARTICLE/SIZE are READ-only anchors —
  // PROP[104] is never written in the master fill path, PROP[798] is only
  // read as a template size anchor (v1.3.17); series rows still carry .key
  // (size picker + overlay headers use it). PROP[802]/PROP[266] have no
  // keys here at all: never offered, never written.
  // v1.3.4 parent-common series fields: element-links (id-carrier input +
  // sibling name span) and plain selects, harvested from the parent card at
  // harvest time into series.common = { "<pid>": { value, text } }.
  // v1.3.20: DEPRECATED as a fill source — fill no longer renders these
  // rows (copy-from-reference via tpl.filled replaced them). The harvest
  // itself is kept so old series records stay valid; do not extend.
  var MODM_COMMON_PROPS = [
    { pid: MODM_FIELDS.BRAND, kind: 'link',
      label: 'Бренд (PROP[32])' },
    { pid: MODM_FIELDS.UNIT, kind: 'select',
      label: 'Ед. измерения (PROP[33])' },
    { pid: MODM_FIELDS.MATERIAL, kind: 'link',
      label: 'Материал (PROP[47])' }
  ];
  // v1.3.20 copy-from-reference: which live fields of the reference card
  // may be copied into empty mod fields. Hard-excluded prop ids — never
  // copied even when filled on the reference (owner rule: articul is
  // always by hand; 798/802/266 are clamp legacy; v1.3.21: 555 «Код
  // товара для поиска» and 359 «Штрих код» are 1C/system codes — NEVER
  // touched, like «Внешний код»; v1.3.30: 14 «Родительский элемент» is
  // copied again — the owner sets the parent id on the template, empty
  // mod fields take it, filled ones are never overwritten).
  var MODM_TPL_BANNED_PIDS = { '104': true, '798': true,
                              '802': true, '266': true,
                              '555': true, '359': true };
  // v1.3.31: ambiguous column-mapping note (user-visible, Russian) — the
  // entry value matches several table columns with no overlap lead, so the
  // verbatim copy keeps the reference mod's value and must be checked.
  var MODM_AMBIGUOUS_NOTE = 'значение совпадает с несколькими колонками ' +
    'таблицы — проверь, чьё это значение';
  // v1.3.32: mapping rule names for the panel info line (user-visible,
  // Russian) — one per mapped entry.
  var MODM_DESIG_RULE_TEXT = 'код обозначения (последний токен)';
  var MODM_NAME_RULE_TEXT = 'из названия';
  // v1.3.33: SEMANTIC disambiguation table — column header -> entry-label
  // keywords (hard-canon substrings of the ENTRY label; documented and
  // extensible — add a row per new tool family, never per column index).
  // Each rule: col = hard-canon fragment the COLUMN header must hold
  // (notCol = fragment it must NOT hold), or tok = single header TOKEN
  // it must hold (single letters use token equality — a bare 'contains'
  // would misfire on any Latin letter inside a longer word); when =
  // label alternatives, the rule fires when EVERY keyword of ANY
  // alternative occurs in the entry label. Columns are NEVER hand-mapped
  // by index — the header content decides, so the table generalizes
  // across series.
  var MODM_SEMANTIC_COLRULES = [
    // Smallest bore: «наименьший …» or «диаметр … отверстия».
    { col: 'ødmin', when: [['наименьш'], ['диаметр', 'отверст']] },
    // Shank diameter: «диаметр … державки/хвостовика» (NOT the ødmin
    // column — canon-contains 'ød' alone would also hit 'ødmin').
    { col: 'ød', notCol: 'ødmin',
      when: [['диаметр', 'державк'], ['диаметр', 'хвостовик']] },
    // Length: both the L and l columns qualify by header; the numeric
    // tie-break in modmSemanticColHit picks the one whose reference
    // value numerically equals the entry value (both/neither -> manual).
    { tok: 'l', numTie: true, when: [['длин']] },
    // Height / width(thickness) / angle / plate columns.
    { tok: 'h', when: [['высот']] },
    { tok: 's', when: [['ширин'], ['толщин']] },
    { tok: 'α', when: [['угол'], ['α']] },
    { col: 'пластин', when: [['пластин']] }
  ];
  // v1.3.33: tail of the tier-A note for a semantic hit (user-visible,
  // Russian): 'колонка «…» (по смыслу названия поля)'.
  var MODM_SEMANTIC_NOTE_TAIL = '(по смыслу названия поля)';
  // Exact field names owned by the template builders, never copied.
  var MODM_TPL_BANNED_NAMES = { 'NAME': true, 'DETAIL_TEXT': true,
    'DETAIL_TEXT_TYPE': true, 'PREVIEW_TEXT': true };
  // v1.3.21: 1C/system code field names — never copied (both the bracket
  // PROP[555]/PROP[359] and the mangled PROP_555__/PROP_359__ forms,
  // plus the XML_ID/EXTERNAL_ID «Внешний код» element field).
  var MODM_TPL_BANNED_NAME_RE = /^(XML_ID|EXTERNAL_ID)$|^(PROP\[(555|359)\]|PROP_(555|359)(?:_|$))/;
  // CATALOG-level field name prefixes (the CATALOG «Единица измерения»
  // field lives here — excluded; the PROP[33] «Ед. измерения» product
  // property has a PROP[33][…] name and stays allowed).
  var MODM_TPL_CATALOG_NAME_RE = /^(CML2_|CAT_|OFFER_)/;
  // System-field label denylist (normalized: lowercase, single spaces;
  // substring match). Price/stock/warehouse/SEO/link-list/service fields.
  // v1.3.21: 1C/system code fields are NEVER copied — «Код товара для
  // поиска», «Штрих код», «Внешний код», and (broad rule) any label
  // containing «код» (system codes; «Символьный код» stays covered too).
  var MODM_TPL_DENY_LABELS = [
    'цен', 'валют', 'ндс', 'закупочн', 'старая цена', 'базовая цена',
    'остаток', 'количеств', 'в наличии', 'наличие', 'штрих', 'статус',
    'склад', 'размещ', 'сортировк', 'код товара', 'внешн', 'код',
    'символ. код',
    'вес (грамм)', 'коэффициент', 'единица измерения',
    'аналоги', 'сопутств', 'видео', 'набор', 'фасовка', 'кратность'
  ];
  // v1.3.20 harvest caps: entries per template, value chars, label chars.
  var MODM_TPL_MAX_FIELDS = 60;
  var MODM_TPL_MAX_VALUE_LEN = 500;
  var MODM_TPL_MAX_LABEL_LEN = 200;

  function modmNormLabel(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim().toLowerCase();
  }

  function modmTplPropPid(name) {
    var s = String(name || '');
    var m = /^PROP\[(\d+)\]/.exec(s);
    if (m) { return m[1]; }
    // Mangled snapshot field_id form (brackets flattened to underscores).
    var m2 = /^PROP_(\d+)(?:_|$)/.exec(s);
    return m2 ? m2[1] : null;
  }

  // Single exclusion predicate shared by harvest and fill rendering —
  // a field excluded here never appears in a fill plan.
  function modmIsTplEntryExcluded(name, label) {
    var nm = String(name || '');
    if (!nm || MODM_TPL_BANNED_NAMES[nm]) { return true; }
    var pid = modmTplPropPid(nm);
    if (pid && MODM_TPL_BANNED_PIDS[pid]) { return true; }
    if (MODM_TPL_BANNED_NAME_RE.test(nm)) { return true; }
    if (MODM_TPL_CATALOG_NAME_RE.test(nm)) { return true; }
    if (isLocked(nm, label || '')) { return true; }
    var norm = modmNormLabel(label || '');
    if (!norm) { return false; }
    for (var i = 0; i < MODM_TPL_DENY_LABELS.length; i++) {
      if (norm.indexOf(MODM_TPL_DENY_LABELS[i]) !== -1) { return true; }
    }
    return false;
  }

  function modmCapStr(s, maxLen) {
    var t = String(s === null || s === undefined ? '' : s);
    return t.length > maxLen ? t.slice(0, maxLen) : t;
  }

  // v1.3.20: harvest the reference card's filled live fields into
  // tpl.filled — one entry per non-empty field that passes
  // modmIsTplEntryExcluded. Reuses the snapshot() field patterns (name
  // scan, isTemplateNode, rowLabel, hasSearchPopup, elementLinkDisplayText,
  // snapshotTextareaValue). Shapes mirror what the fill builders need:
  // text {name,label,type,value}, select {+options}, link {+display},
  // textarea {name,label,type,value}.
  function modmHarvestFilled() {
    var out = [];
    var seen = {};
    var form = null;
    try {
      form = document.querySelector('form[name^="form_element_"]') || document;
    } catch (e) { form = document; }
    var els = null;
    try { els = form.querySelectorAll('input, select, textarea'); }
    catch (e2) { return out; }
    for (var i = 0; i < els.length; i++) {
      if (out.length >= MODM_TPL_MAX_FIELDS) { break; }
      var el = els[i];
      var name = el.getAttribute('name') || '';
      if (!name || seen[name]) { continue; }
      if (isTemplateNode(el)) { continue; }
      if (name === 'bxu_files[]') { continue; }
      var tag = (el.tagName || '').toLowerCase();
      if (tag === 'input') {
        var itype = String(el.type || 'text').toLowerCase();
        if (itype === 'button' || itype === 'submit' || itype === 'reset' ||
            itype === 'image' || itype === 'hidden' || itype === 'checkbox' ||
            itype === 'radio' || itype === 'file') { continue; }
      }
      if (modmIsTplEntryExcluded(name, rowLabel(el))) { continue; }
      var label = modmCapStr(rowLabel(el), MODM_TPL_MAX_LABEL_LEN);
      if (tag === 'select') {
        var opts = [];
        var picked = [];
        try {
          var rawOpts = el.querySelectorAll('option');
          for (var o = 0; o < rawOpts.length; o++) {
            opts.push({ value: rawOpts[o].value,
                        text: (rawOpts[o].textContent || '').trim() });
            if (rawOpts[o].selected &&
                String(rawOpts[o].value || '') !== '') {
              picked.push(String(rawOpts[o].value));
            }
          }
        } catch (e3) { /* opts/picked stay as-is */ }
        if (!picked.length) { continue; }
        seen[name] = true;
        out.push({ name: name, label: label, type: 'select',
                   value: el.multiple ? picked : picked[0],
                   options: opts });
      } else if (tag === 'textarea') {
        var tv = modmCapStr(snapshotTextareaValue(el, name),
                            MODM_TPL_MAX_VALUE_LEN);
        if (!tv.trim()) { continue; }
        seen[name] = true;
        out.push({ name: name, label: label, type: 'textarea', value: tv });
      } else {
        var raw = modmCapStr(el.value, MODM_TPL_MAX_VALUE_LEN);
        if (!raw.trim()) { continue; }
        seen[name] = true;
        if (hasSearchPopup(el)) {
          out.push({ name: name, label: label, type: 'link', value: raw.trim(),
                     display: modmCapStr(elementLinkDisplayText(el),
                                        MODM_TPL_MAX_LABEL_LEN) });
        } else {
          out.push({ name: name, label: label, type: 'text',
                     value: raw.trim() });
        }
      }
    }
    return out;
  }
  // Article-cell rule (article COLUMN only — header-mapped, no other column
  // is validated against this). The raw cell text is normalized FIRST —
  // modmNormArticle strips ALL whitespace (spaces/nbsp/tabs), so '512 12'
  // is the value '51212' — and only the normalized form is validated and
  // stored (row.article; row.articleRaw keeps the raw text when it
  // differs, for honest display/messages). Accepts plain-numeric (legacy)
  // and alphanumeric codes: Latin/Cyrillic letters, digits, internal
  // hyphens; 4-24 chars AFTER whitespace removal with at least 2 digits
  // (guards against junk like '-', 'x', 'NA', zero-digit strings; long
  // vendor codes like 'TR200-220M12HDR41' fit). Explicit invalid:
  // pure-letter cells ('АБВГД', 'TR'), fewer than 2 digits, '-', '—',
  // '×', 'x8' (too short), empty/nbsp-only.
  var MODM_ARTICLE_RE = /^(?=(?:[^0-9]*[0-9]){2})[A-Za-z\u0400-\u04FF0-9-]{4,24}$/;
  var MODM_NUMERIC_RE = /^\d+$/;
  // v1.3.16: column-agnostic series. Any parent table works: the largest
  // table with at least this many data rows wins (no header-keyword check).
  var MODM_TABLE_MIN_ROWS = 3;
  // v1.3.16: skipped-row gate for NON-code-like keys (code-like tables keep
  // the historical >10% gate). Reject when skipped/total exceeds this.
  var MODM_GENERIC_MAX_SKIP = 0.25;
  // v1.3.16: picker label second-column preview length.
  var MODM_PICKER_PREVIEW_LEN = 24;
  // v1.3.16: series-list column preview length (remember-series report).
  var MODM_COLUMN_PREVIEW_COUNT = 5;

  // v1.3.16: port of bridge normalize_code/is_code_like semantics — strip
  // ALL whitespace, then test the article pattern.
  function modmIsCodeLike(s) {
    return MODM_ARTICLE_RE.test(modmNormArticle(s));
  }

  // v1.3.16: port of bridge detect_key_column — the column with the most
  // code-like cells wins; tie/none falls back to the first column where
  // >= 50% of rows are non-empty; final fallback is 0. headers is the
  // header array (defines the width), dataRows are padded cell arrays.
  // Returns { col, codeLike } where codeLike tells whether the winning
  // column actually carries codes (code hits > 0).
  function modmDetectKeyColumn(headers, dataRows) {
    var width = headers ? headers.length : 0;
    if (!width || !dataRows || !dataRows.length) {
      return { col: 0, codeLike: false };
    }
    var codeHits = [];
    var nonempty = [];
    var c, r;
    for (c = 0; c < width; c++) { codeHits.push(0); nonempty.push(0); }
    for (r = 0; r < dataRows.length; r++) {
      var rowArr = dataRows[r] || [];
      for (c = 0; c < width; c++) {
        var cell = c < rowArr.length ? String(rowArr[c] || '') : '';
        if (cell.replace(/\s+/g, '').length) {
          nonempty[c]++;
          if (modmIsCodeLike(cell)) { codeHits[c]++; }
        }
      }
    }
    var best = 0;
    for (c = 1; c < width; c++) {
      if (codeHits[c] > codeHits[best]) { best = c; }
    }
    if (codeHits[best] > 0) { return { col: best, codeLike: true }; }
    var total = dataRows.length;
    for (c = 0; c < width; c++) {
      if (nonempty[c] * 2 >= total) { return { col: c, codeLike: false }; }
    }
    return { col: 0, codeLike: false };
  }

  // v1.3.16: legacy named-field -> generic cell headers (migrator only;
  // fresh parses keep the table's own header texts). 'Размер'/'Размер(inch)'
  // are deliberate: the size/inch lookups match on those substrings.
  var MODM_LEGACY_CELL_HEADERS = {
    article: 'Артикул', type: 'Тип', inch: 'Размер(inch)',
    sizeD: 'Размер', sxbRaw: 's x b', nutRaw: 'Гайка',
    threadRaw: 'Резьба', widthB: 'Ширина', heightH: 'Высота h',
    zRaw: 'Высота z', loadRaw: 'Нагрузка'
  };

  // v1.3.16: accept BOTH stored shapes. New generic rows pass through
  // ({key, cells, keyLike[, keyRaw, keyHeader]}); legacy named-field rows
  // ({article, sizeD, sxbRaw, ...}) become generic with key=article and
  // cells built from the legacy map (non-empty values only). Returns the
  // normalized {key, cells, keyLike, keyRaw, keyHeader} or null.
  function modmNormalizeRow(r) {
    if (!r || typeof r !== 'object') { return null; }
    if (r.cells && typeof r.cells === 'object') {
      var gk = ('key' in r) ? String(r.key || '') : '';
      return {
        key: gk,
        cells: r.cells,
        keyLike: (typeof r.keyLike === 'boolean')
          ? r.keyLike : modmIsCodeLike(gk),
        keyRaw: r.keyRaw ? String(r.keyRaw) : null,
        keyHeader: r.keyHeader ? String(r.keyHeader) : ''
      };
    }
    if (r.article !== undefined && r.article !== null) {
      var cells = {};
      for (var f in MODM_LEGACY_CELL_HEADERS) {
        if (!Object.prototype.hasOwnProperty.call(MODM_LEGACY_CELL_HEADERS, f)) { continue; }
        var v = r[f];
        if (v !== undefined && v !== null && String(v).trim() !== '') {
          cells[MODM_LEGACY_CELL_HEADERS[f]] = String(v);
        }
      }
      return {
        key: String(r.article || ''),
        cells: cells,
        keyLike: true,
        keyRaw: r.articleRaw ? String(r.articleRaw) : null,
        keyHeader: MODM_LEGACY_CELL_HEADERS.article
      };
    }
    return null;
  }

  // v1.3.16: display form of a normalized row's key (raw text when
  // whitespace normalization changed it, otherwise the stored key).
  function modmRowKeyDisplay(nr) {
    if (!nr) { return ''; }
    if (nr.keyRaw) { return String(nr.keyRaw); }
    return String(nr.key || '');
  }

  // v1.3.16: size value for NAME/{SIZE} + DETAIL_TEXT: the cell of the column
  // whose normalized header contains 'размер' (but not 'inch', so a
  // 'Размер(inch)' column never wins), else the key itself. Returns
  // { value, from } where from is the winning header (null = key fallback).
  function modmRowSizeValue(nr) {
    var cells = (nr && nr.cells) || {};
    for (var h in cells) {
      if (!Object.prototype.hasOwnProperty.call(cells, h)) { continue; }
      var nh = modmNormKey(h);
      if (nh.indexOf('размер') !== -1 && nh.indexOf('inch') === -1) {
        return { value: String(cells[h] || ''), from: h };
      }
    }
    return { value: nr ? String(nr.key || '') : '', from: null };
  }

  // v1.3.16: legacy inch column (header contains 'inch'), '' when absent.
  function modmRowInchValue(nr) {
    var cells = (nr && nr.cells) || {};
    for (var h in cells) {
      if (!Object.prototype.hasOwnProperty.call(cells, h)) { continue; }
      if (modmNormKey(h).indexOf('inch') !== -1) {
        return String(cells[h] || '');
      }
    }
    return '';
  }

  // v1.3.16: first non-empty non-key column value (picker preview).
  // Returns '' when there is no second column.
  function modmRowSecondCol(nr) {
    var cells = (nr && nr.cells) || {};
    for (var h in cells) {
      if (!Object.prototype.hasOwnProperty.call(cells, h)) { continue; }
      if (nr.keyHeader && h === nr.keyHeader) { continue; }
      var v = String(cells[h] || '').replace(/\s+/g, ' ').trim();
      if (v) { return v; }
    }
    return '';
  }

  // v1.3.17: canonical form for template-row matching — lowercase, all
  // whitespace and dash variants stripped ('S12M-SCLCR 06', 'S12M SCLCR 06'
  // and 's12m-sclcr06' are the same token). Dash tolerance is deliberate:
  // real mod NAMEs often drop the dash ('S10K SCLCR 06' vs the series key
  // 'S10K-SCLCR 06'). Dots/commas/slashes stay significant and are kept.
  function modmCanonCode(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/[\s\u00a0]+/g, '')
      .replace(/[-\u2013\u2014\u2212]/g, '')
      .toLowerCase();
  }

  // v1.3.43: table-backed anchor sources (stored series row — auto or
  // picked). 'series_row_numeric' (numeric load-token match),
  // 'series_row_dims' (v1.3.44 dimension-sequence match) and
  // 'series_row_article_col' (v1.3.45 article-vs-any-column match) count
  // as table-backed everywhere 'series_row' does.
  function modmIsTableSource(src) {
    return src === 'series_row' || src === 'picked' ||
      src === 'series_row_numeric' || src === 'series_row_dims' ||
      src === 'series_row_article_col';
  }

  // v1.3.43: normalized numeric-prefix form — entities/nbsp to space,
  // collapse, trim, lowercase, decimal comma to dot. '0,63 т' -> '0.63 т'.
  function modmNormNumPrefix(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&nbsp;|&#160;/gi, ' ').replace(/\u00a0/g, ' ')
      .replace(/\s+/g, ' ').trim().toLowerCase().replace(/,/g, '.');
  }

  // v1.3.43: float value of a number token with unit text — spaces and
  // unit letters stripped ('0.63 т' -> 0.63, '2 м' -> 2), null when the
  // rest is not a plain number ('7668-80' and 'S12M-SCLCR 06' keep their
  // dash/letters and fail the strict shape -> null; '' -> null). The
  // hyphen is deliberately NOT stripped, so article-like keys never
  // collapse into a fake number.
  function modmNumericTokenValue(s) {
    var t = modmNormNumPrefix(s).replace(/\s+/g, '')
      .replace(/[a-z\u0430-\u044f\u0451"'“”„°%′″×xх]+/g, '');
    if (!/^[+-]?\d+(?:\.\d+)?$/.test(t)) { return null; }
    var n = parseFloat(t);
    return isNaN(n) ? null : n;
  }

  // v1.3.43: verbatim-prefix boundary — the key may continue with unit
  // text ('0.63 т'), never with more digits ('20.0' is not load '2').
  function modmNumPrefixBoundaryOk(keyNorm, wantNorm) {
    if (!wantNorm || keyNorm.length < wantNorm.length) { return false; }
    var rest = keyNorm.slice(wantNorm.length);
    return rest === '' || /[^0-9.]/.test(rest.charAt(0));
  }

  // v1.3.43: numeric anchor for keyLike=false (pure-number) series —
  // sling load tables whose keys ('0,63', '2,0') are NOT article-shaped
  // (MODM_ARTICLE_RE rejects the comma) and whose separator may differ
  // from the NAME's. Runs strictly AFTER the article/name-token match
  // (their priority is unchanged): the NAME's unit-aware load token
  // (modmNameUnitNums, v1.3.41 — '0,63' from '0,63 т'; bare designation
  // digits like 'УСК 1' are ignored, so a digits-only NAME never
  // matches) is compared against the KEY column values by NORMALIZED
  // NUMERIC equality (comma→dot, spaces/units stripped, float compare —
  // '0,63' == '0,63 т' == '0.63'), plus a verbatim normalized-prefix
  // accept as a backstop ('0,63' vs key '0,63 т'). EXACTLY ONE matching
  // row wins (via 'numeric'); zero or several matches -> null (the
  // caller falls through to the picked-row picker, behavior unchanged).
  function modmMatchTemplateRowNumeric(series, modName) {
    if (!series || !series.sizes || !series.sizes.length) { return null; }
    var loadTok = null;
    try {
      var units = modmNameUnitNums(modName);
      loadTok = units ? units.load : null;
    } catch (e) { loadTok = null; }
    if (loadTok === null || loadTok === undefined ||
        String(loadTok).replace(/\s+/g, '') === '') { return null; }
    var want = modmNumericTokenValue(loadTok);
    var wantNorm = modmNormNumPrefix(loadTok);
    if (want === null && !wantNorm) { return null; }
    var hits = [];
    for (var i = 0; i < series.sizes.length; i++) {
      var nr = modmNormalizeRow(series.sizes[i]);
      if (!nr) { continue; }
      var keyVal = String(nr.key || '');
      if (!keyVal.replace(/\s+/g, '')) { continue; }
      var matched = false;
      if (want !== null) {
        var kn = modmNumericTokenValue(keyVal);
        matched = (kn !== null && Math.abs(want - kn) < 1e-9);
      }
      if (!matched && wantNorm) {
        var keyNorm = modmNormNumPrefix(keyVal);
        matched = keyNorm.indexOf(wantNorm) === 0 &&
          modmNumPrefixBoundaryOk(keyNorm, wantNorm);
      }
      if (matched) { hits.push(series.sizes[i]); }
    }
    if (hits.length === 1) { return { row: hits[0], via: 'numeric' }; }
    return null;
  }

  // v1.3.44: ordered numeric tokens of a free-text string for the
  // dimension-sequence match. Whitespace-separated tokens containing a
  // hyphen/dash are code-like designations ('2372-0172-1', '11179-71')
  // and contribute nothing; every other token contributes its
  // \d+(?:[.,]\d+)? runs in appearance order ('Ø55' -> 55,
  // '45х57х120х200' -> 45/57/120/200, 'Z=9' -> 9). Values normalize via
  // modmNumValue (comma decimals, °-stripped); unparseable runs drop.
  function modmSeqNums(s) {
    var out = [];
    var parts = String(s === null || s === undefined ? '' : s)
      .split(/[\s\u00a0]+/);
    for (var i = 0; i < parts.length; i++) {
      var tok = parts[i];
      if (!tok || /[-\u2013\u2014\u2212]/.test(tok)) { continue; }
      var found = tok.match(/\d+(?:[.,]\d+)?/g) || [];
      for (var j = 0; j < found.length; j++) {
        var n = null;
        try { n = modmNumValue(found[j]); } catch (e) { n = null; }
        if (n !== null) { out.push(n); }
      }
    }
    return out;
  }

  // v1.3.44: row-side numbers for the dimension-sequence match — the
  // row's cells in column order, code-like tokens excluded. Besides the
  // shared hyphen rule, tokens carrying ANY letter are designation
  // codes, not dimensions ('ri.141.29'), and contribute nothing; bare
  // dimension cells ('55', '45 / 57', '120 / 200', '9') contribute their
  // numbers. Row-side letter tokens are codes (matched by the
  // article/name legs, never by value); NAME-side letter-adjacent
  // numbers are kept instead ('Z=9' legitimately carries the row's Z
  // value). The asymmetry lets a NAME missing one dimension
  // disqualify the row (its extra number is absent from the NAME)
  // instead of silently matching a partial NAME.
  function modmRowSeqNums(nr) {
    var out = [];
    var cells = (nr && nr.cells) || {};
    for (var h in cells) {
      if (!Object.prototype.hasOwnProperty.call(cells, h)) { continue; }
      var toks = String(cells[h] === null || cells[h] === undefined
        ? '' : cells[h]).split(/[\s\u00a0]+/);
      for (var i = 0; i < toks.length; i++) {
        var tok = toks[i];
        if (!tok || /[-\u2013\u2014\u2212]/.test(tok)) { continue; }
        if (/[A-Za-z\u0400-\u04FF]/.test(tok)) { continue; }
        var found = tok.match(/\d+(?:[.,]\d+)?/g) || [];
        for (var j = 0; j < found.length; j++) {
          var n = null;
          try { n = modmNumValue(found[j]); } catch (e) { n = null; }
          if (n !== null) { out.push(n); }
        }
      }
    }
    return out;
  }

  // v1.3.44: dimension-sequence anchor for designation-keyed series
  // (reamers: keys '2372-0172-1' never occur in the mod NAME; the NAME
  // carries dimensions 'Ø55 мм 45х57х120х200 мм'). A row matches when
  // EVERY NAME number occurs among the row's numbers with first
  // occurrences in the NAME's order, AND every row number occurs among
  // the NAME's (so a NAME missing one dimension does NOT match — the
  // row's extra number disqualifies it). EXACTLY ONE matching row wins
  // (via 'dims'); zero or several -> null (the caller falls through to
  // the picked-row picker, behavior unchanged).
  function modmMatchTemplateRowDims(series, modName) {
    if (!series || !series.sizes || !series.sizes.length) { return null; }
    var want = modmSeqNums(modName);
    if (!want.length) { return null; }
    var hits = [];
    for (var i = 0; i < series.sizes.length; i++) {
      var nr = modmNormalizeRow(series.sizes[i]);
      if (!nr) { continue; }
      var have = modmRowSeqNums(nr);
      if (!have.length) { continue; }
      var ok = true;
      var prev = -1;
      for (var w = 0; w < want.length; w++) {
        var at = -1;
        for (var q = 0; q < have.length; q++) {
          if (Math.abs(have[q] - want[w]) < 1e-9) { at = q; break; }
        }
        if (at === -1 || at < prev) { ok = false; break; }
        prev = at;
      }
      if (!ok) { continue; }
      for (var r2 = 0; r2 < have.length; r2++) {
        var back = false;
        for (var w2 = 0; w2 < want.length; w2++) {
          if (Math.abs(have[r2] - want[w2]) < 1e-9) { back = true; break; }
        }
        if (!back) { ok = false; break; }
      }
      if (ok) { hits.push(series.sizes[i]); }
    }
    if (hits.length === 1) { return { row: hits[0], via: 'dims' }; }
    return null;
  }

  // v1.3.45: article-cell normalization for the article-any-column
  // match — entities/nbsp to space, ALL whitespace stripped (same
  // tolerance as modmNormArticle), trimmed, lowercased. Dots, dashes and
  // slashes stay significant and are kept ('ri.141.29' keeps its dots;
  // only whitespace + case are forgiven).
  function modmNormArticleCell(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&nbsp;|&#160;/gi, ' ').replace(/\u00a0/g, ' ')
      .replace(/\s+/g, '').trim().toLowerCase();
  }

  // v1.3.45: article-any-column anchor for article-column series
  // (reamers: the KEY column carries GOST designations like
  // '2372-0172-1' while a separate «Артикул» column carries EXACTLY the
  // mod cards' PROP[104] values like 'ri.141.29'). A row matches when ANY
  // of its cells (key, keyRaw, every column cell — the cells map includes
  // the key column) equals the mod article by modmNormArticleCell
  // equality. Runs strictly AFTER the PROP[104]-equals-key leg (its
  // priority is unchanged) and BEFORE the NAME-substring leg. EXACTLY
  // ONE matching row wins (via 'article_col'); zero or several matches
  // -> null (the caller falls through to the next leg, behavior
  // unchanged).
  function modmMatchTemplateRowArticleCol(series, articleRaw) {
    if (!series || !series.sizes || !series.sizes.length) { return null; }
    var want = modmNormArticleCell(articleRaw || '');
    if (!want) { return null; }
    var hits = [];
    for (var i = 0; i < series.sizes.length; i++) {
      var nr = modmNormalizeRow(series.sizes[i]);
      if (!nr) { continue; }
      var matched = false;
      if (nr.key && modmNormArticleCell(nr.key) === want) { matched = true; }
      if (!matched && nr.keyRaw &&
          modmNormArticleCell(nr.keyRaw) === want) { matched = true; }
      if (!matched) {
        var cells = (nr && nr.cells) || {};
        for (var h in cells) {
          if (!Object.prototype.hasOwnProperty.call(cells, h)) { continue; }
          if (modmNormArticleCell(cells[h]) === want) {
            matched = true;
            break;
          }
        }
      }
      if (matched) { hits.push(series.sizes[i]); }
    }
    if (hits.length === 1) { return { row: hits[0], via: 'article_col' }; }
    return null;
  }

  // v1.3.45: live-field fallback for the mod article when PROP[104] is
  // empty — scans tr[id^="tr_PROPERTY_"] rows for a first-cell label
  // containing «артикул» (case-insensitive) and returns that row's
  // text/search input value. '' when nothing is found (try/catch —
  // never throws on odd card layouts).
  function modmFindArticleByLabel() {
    try {
      var rows = document.querySelectorAll('tr[id^="tr_PROPERTY_"]');
      for (var i = 0; i < rows.length; i++) {
        var tds = rows[i].querySelectorAll(':scope > td');
        if (!tds || tds.length < 2) { continue; }
        var lab = '';
        try {
          var clone = tds[0].cloneNode(true);
          var junk = clone.querySelectorAll('script, style, noscript, template');
          for (var j = 0; j < junk.length; j++) {
            try { junk[j].remove(); } catch (e0) {}
          }
          lab = (clone.textContent || '').replace(/\s+/g, ' ').trim();
        } catch (e1) { lab = ''; }
        if (!lab || lab.toLowerCase().indexOf('артикул') === -1) { continue; }
        var inputs = rows[i].querySelectorAll('input');
        for (var k = 0; k < inputs.length; k++) {
          var el = inputs[k];
          try {
            if (typeof isTemplateNode === 'function' && isTemplateNode(el)) { continue; }
          } catch (e2) {}
          var type = String(el.type || 'text').toLowerCase();
          if (type === 'text' || type === 'search' || type === '') {
            var v = String(el.value || '').trim();
            if (v) { return v; }
          }
        }
      }
    } catch (e) { /* fallback stays empty */ }
    return '';
  }

  // v1.3.17: match THIS mod card to a series row for the template size
  // anchor. Article path: normalized PROP[104] equals a row key (or its
  // raw form). v1.3.45: article-any-column path (the mod article equals
  // ANY cell of exactly one row — e.g. a separate «Артикул» column while
  // the key column carries GOST designations). NAME path: the card NAME
  // contains a row key (whitespace-
  // and dash-tolerant substring; the longest matching key wins so a short
  // key never shadows a longer one; keys shorter than 3 chars never match
  // by substring). v1.3.43: numeric fallthrough AFTER both (the NAME's
  // unit-aware load token vs the KEY column, exact-one-wins). v1.3.44:
  // dimension-sequence fallthrough AFTER the numeric leg (the NAME's
  // dimension numbers vs the row's CELLS across columns,
  // exact-one-wins) — designation-keyed series (GOST codes) the earlier
  // legs cannot honestly reach. Returns
  // { row, via } ('article' | 'article_col' | 'name' | 'numeric' |
  // 'dims') or null.
  function modmMatchTemplateRow(series, articleRaw, modName) {
    if (!series || !series.sizes || !series.sizes.length) { return null; }
    var i, nr;
    var art = modmCanonCode(modmNormArticle(articleRaw || ''));
    if (art) {
      for (i = 0; i < series.sizes.length; i++) {
        nr = modmNormalizeRow(series.sizes[i]);
        if (!nr) { continue; }
        if (modmCanonCode(modmNormArticle(nr.key || '')) === art ||
            (nr.keyRaw &&
              modmCanonCode(modmNormArticle(nr.keyRaw)) === art)) {
          return { row: series.sizes[i], via: 'article' };
        }
      }
    }
    // v1.3.45: article-any-column fallthrough (article-column series
    // whose KEY column never carries the mod article). Exact-one-wins;
    // zero or several matches fall through to the NAME leg.
    var colHit = null;
    try { colHit = modmMatchTemplateRowArticleCol(series, articleRaw); }
    catch (eCol) { colHit = null; }
    if (colHit) { return colHit; }
    var nameCanon = modmCanonCode(modName || '');
    if (nameCanon) {
      var best = null;
      var bestLen = 0;
      for (i = 0; i < series.sizes.length; i++) {
        nr = modmNormalizeRow(series.sizes[i]);
        if (!nr) { continue; }
        var cands = [nr.key];
        if (nr.keyRaw) { cands.push(nr.keyRaw); }
        for (var k = 0; k < cands.length; k++) {
          var ck = modmCanonCode(cands[k] || '');
          if (ck && ck.length >= 3 && nameCanon.indexOf(ck) !== -1 &&
              ck.length > bestLen) {
            best = series.sizes[i];
            bestLen = ck.length;
          }
        }
      }
      if (best) { return { row: best, via: 'name' }; }
    }
    // v1.3.43: numeric fallthrough (pure-number series keys the
    // article/name-token legs cannot honestly reach).
    var numHit = modmMatchTemplateRowNumeric(series, modName);
    if (numHit) { return numHit; }
    // v1.3.44: dimension-sequence fallthrough (GOST/designation-keyed
    // series whose keys never occur in the mod NAME).
    var dimsHit = modmMatchTemplateRowDims(series, modName);
    if (dimsHit) { return dimsHit; }
    return null;
  }

  // v1.3.46: slash-part split of a combined parent cell ('45 / 57' ->
  // ['45', '57']). String-safe, nbsp-tolerant; fewer than 2 non-empty
  // parts -> null (single-value cell, legacy whole-cell path).
  function modmSplitCellParts(cell) {
    var parts = String(cell === null || cell === undefined ? '' : cell)
      .split('/');
    var out = [];
    for (var i = 0; i < parts.length; i++) {
      var p = String(parts[i]).replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ').replace(/^\s+|\s+$/g, '');
      if (p) { out.push(p); }
    }
    return out.length >= 2 ? out : null;
  }

  // v1.3.46: desc-table label canon with min/max synonyms (desc path
  // only — modmHeaderScore itself is shared and untouched): a label
  // holding «минимальн*» also carries 'min', one holding «максимальн*»
  // also 'max' (Latin tokens the combined parent headers spell out).
  // Labels without those stems come back identical to modmHardCanon.
  function modmLabelHardSyn(label) {
    var h = modmHardCanon(label);
    if (h.indexOf('минимальн') !== -1 && h.indexOf('min') === -1) { h += 'min'; }
    if (h.indexOf('максимальн') !== -1 && h.indexOf('max') === -1) { h += 'max'; }
    return h;
  }

  // v1.3.46: resolve THIS (target) card's own series row by re-running the
  // template anchor chain with the target's data: PROP[104], else a live
  // field labeled «Артикул», else '' + the live NAME. Exact-one-match only
  // (modmMatchTemplateRow semantics); the stored template anchor is NOT
  // consulted here. Returns { idx, via } or null (no/ambiguous match —
  // the caller keeps the explicit-choice error).
  function modmResolveTargetRow(series) {
    if (!series || !series.sizes || !series.sizes.length) { return null; }
    var article = '';
    var name = '';
    try {
      var p104 = modmPropInput(MODM_FIELDS.ARTICLE, 'text');
      article = p104 ? String(p104.value || '').trim() : '';
    } catch (e) { article = ''; }
    if (!article) {
      try { article = modmFindArticleByLabel() || ''; }
      catch (eArt) { article = ''; }
    }
    try { name = modmCurrentName() || ''; } catch (eName) { name = ''; }
    if (!article && !name) { return null; }
    var hit = null;
    try { hit = modmMatchTemplateRow(series, article, name); }
    catch (e) { hit = null; }
    if (!hit || !hit.row) { return null; }
    for (var i = 0; i < series.sizes.length; i++) {
      if (series.sizes[i] === hit.row) { return { idx: i, via: hit.via }; }
    }
    try {
      var want = modmNormalizeRow(hit.row);
      for (var j = 0; j < series.sizes.length; j++) {
        var cand = modmNormalizeRow(series.sizes[j]);
        if (cand && want && cand.keyHeader && want.keyHeader &&
            cand.keyHeader === want.keyHeader && modmCanonCode(cand.key || '') &&
            modmCanonCode(cand.key || '') === modmCanonCode(want.key || '')) {
          return { idx: j, via: hit.via };
        }
      }
    } catch (e2) { /* identity missed and key fallback failed — null below */ }
    return null;
  }

  // v1.3.17: read the picked row from the existing fill-mode size select
  // (#bcf5mm-size, populated by modmRefreshInfo). Generic series carry
  // row-index values (duplicate-key safe); legacy named-field series carry
  // article values — same split as modmFillAsMod. Returns the raw stored
  // row or null (nothing picked / stale panel value).
  function modmPickedSeriesRow(series) {
    var sel = null;
    try { sel = document.getElementById('bcf5mm-size'); } catch (e) { sel = null; }
    if (!sel || String(sel.value || '') === '') { return null; }
    var raw = String(sel.value);
    var generic = !!(series.keyHeader ||
      (series.sizes[0] && series.sizes[0].cells));
    var i;
    if (generic) {
      var idx = parseInt(raw, 10);
      if (!isNaN(idx) && series.sizes[idx]) { return series.sizes[idx]; }
      return null;
    }
    for (i = 0; i < series.sizes.length; i++) {
      if (String(series.sizes[i].article) === raw) { return series.sizes[i]; }
    }
    return null;
  }

  // v1.3.12: article-cell normalization — strip ALL whitespace
  // (spaces/nbsp/tabs) BEFORE validation. cellText already collapsed runs
  // to single spaces, so this is the second step: '155 170 6 12' →
  // '155170612'. Applied ONLY to the article column — never to sizeD/inch.
  function modmNormArticle(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/[\s\u00a0]+/g, '');
  }

  // v1.3.12: user-facing article text — the raw cell text when
  // normalization changed it, otherwise the stored key. Keys and
  // comparisons always use row.article (normalized).
  // v1.3.16: also accepts generic rows ({key, keyRaw}).
  function modmArticleDisplay(r) {
    if (r && r.articleRaw) { return String(r.articleRaw); }
    if (r && r.article !== undefined && r.article !== null &&
        String(r.article) !== '') { return String(r.article); }
    if (r && r.keyRaw) { return String(r.keyRaw); }
    if (r && r.key !== undefined && r.key !== null) { return String(r.key); }
    return '';
  }

  // v1.3.7: dash-normalized size form. Collapses '25 - 32' → '25-32',
  // maps en-dash/em-dash/minus (U+2013/U+2014/U+2212) to hyphen-minus and
  // strips whitespace around dashes ONLY — other internal content
  // (spaces, slashes, quotes) is preserved. Applied ONLY to the sizeD
  // (D-range) column token and to the template PROP[798] value — never to
  // the inch column (so '1 - 1/4"' stays verbatim).
  function modmNormSizeD(s) {
    var t = String(s === null || s === undefined ? '' : s)
      .replace(/\u00a0/g, ' ').trim();
    if (!t) { return ''; }
    t = t.replace(/[\u2013\u2014\u2212]/g, '-');
    t = t.replace(/\s*-\s*/g, '-');
    t = t.replace(/\s+/g, ' ').trim();
    return t;
  }

  // v1.3.9: canonical quote form for inch tokens. The series
  // «Размер (inch)» column may carry ASCII " (U+0022), the double prime
  // ″ (U+2033) or curly quotes; the template NAME usually carries ASCII ".
  // Comparison and NAME output both use the canonical ASCII form. Strictly
  // 1:1 char mapping — string indices are preserved for placeholder
  // splicing. The inch column is otherwise untouched (trim only at the
  // call sites; v1.3.7 inch protection holds — '1 - 1/4"' keeps spaces).
  function modmCanonQuote(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/[\u201C\u201D\u201E\u2033\u02DD]/g, '"');
  }

  function modmEscapeRegExp(s) {
    return String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  }

  // v1.3.7: regex matching a normalized sizeD with tolerant dash spacing
  // ('25-32' also matches '25 - 32', '25 – 32', '25—32' in stored text).
  function modmSizeFlexRe(normSize) {
    var parts = String(normSize).split('-').map(modmEscapeRegExp);
    return new RegExp(parts.join('\\s*[\\-\\u2013\\u2014\\u2212]\\s*'), 'g');
  }

  function modmGet(key) {
    try {
      var raw = window.localStorage.getItem(MODM_PREFIX + key);
      if (raw === null || raw === undefined) { return null; }
      return JSON.parse(raw);
    } catch (e) {
      warn('mod-master: storage read failed for ' + key + ', starting fresh:', e);
      return null;
    }
  }

  function modmSet(key, value) {
    try {
      window.localStorage.setItem(MODM_PREFIX + key, JSON.stringify(value));
      return true;
    } catch (e) {
      warn('mod-master: storage write failed for ' + key + ':', e);
      return false;
    }
  }

  function modmDelPrefix() {
    // Full reset of the pilot memory (with confirm at the call site).
    try {
      var drop = [];
      for (var i = 0; i < window.localStorage.length; i++) {
        var k = window.localStorage.key(i);
        if (k && k.indexOf(MODM_PREFIX) === 0) { drop.push(k); }
      }
      for (var j = 0; j < drop.length; j++) {
        window.localStorage.removeItem(drop[j]);
      }
      return drop.length;
    } catch (e) {
      warn('mod-master: reset failed:', e);
      return -1;
    }
  }

  function modmSeriesKey(parentId) { return 'series:' + parentId; }
  function modmTemplateKey(parentId) { return 'template:' + parentId; }

  function modmValidSeries(s) {
    if (!s || !MODM_NUMERIC_RE.test(String(s.parentId || ''))) { return false; }
    if (Object.prototype.toString.call(s.sizes) !== '[object Array]' ||
        !s.sizes.length) { return false; }
    for (var i = 0; i < s.sizes.length; i++) {
      // v1.3.16: both shapes — generic rows ({key, cells, keyLike}) and
      // legacy named-field rows (migrated via modmNormalizeRow). Every key
      // must be non-empty; the article regex applies only when the key
      // column is code-like (legacy rows are always code-like).
      var nr = modmNormalizeRow(s.sizes[i]);
      if (!nr || !String(nr.key || '').trim()) { return false; }
      if (nr.keyLike && !MODM_ARTICLE_RE.test(modmNormArticle(nr.key))) {
        return false;
      }
    }
    return true;
  }

  function modmValidTemplate(t) {
    // F3: NAME-gating dropped — only the description template, its size
    // anchor (PROP[798]), and the parent link are required.
    if (!t || !MODM_NUMERIC_RE.test(String(t.parentId || ''))) { return false; }
    if (!t.descTemplate || String(t.descTemplate).indexOf('<') === -1) { return false; }
    if (!String(t.templateSizeD || '').trim()) { return false; }
    return true;
  }

  function modmDecodeEntities(s) {
    // The DETAIL_TEXT textarea normally hands us decoded HTML already, but
    // tolerate entity-encoded content just in case.
    if (String(s).indexOf('&lt;') === -1 && String(s).indexOf('&amp;') === -1) {
      return String(s);
    }
    try {
      var ta = document.createElement('textarea');
      ta.innerHTML = String(s);
      return ta.value;
    } catch (e) {
      return String(s);
    }
  }

  // v1.3.27: explicit tag strip for header/value reads. DOM reads
  // (textContent) never carry tags, and modmNormKey strips them as a
  // backstop — but series/template memories harvested long ago may hold
  // raw markup in stored header strings ('<b>Ød, мм</b>'). Strip at READ
  // time (the stored record itself is never rewritten), so old polluted
  // memories still match. Tags become a space (never glued words),
  // nbsp entities collapse like the nbsp char.
  function modmStripTags(s) {
    return String(s || '').replace(/<[^>]*>/g, ' ')
      .replace(/&nbsp;|&#160;/gi, ' ');
  }

  function modmNormKey(s) {
    return modmStripTags(s).replace(/\s+/g, ' ')
      .replace(/\u00a0/g, ' ').trim().toLowerCase();
  }

  // v1.3.28: hard canon for header<->label matching — modmNormKey, then
  // EVERYTHING except letters and digits dies (unicode classes, so 'ø',
  // 'α' and Cyrillic survive; spaces, commas, '°', parentheses die).
  // 'L, мм' and 'l, мм' both canon to 'lмм' — the collision is real and
  // intended: VALUES disambiguate those columns, not names.
  function modmHardCanon(s) {
    return modmNormKey(s).replace(/[^\p{L}\p{N}]/gu, '');
  }

  // v1.3.28: parent column header -> whole hard tokens. modmNormKey
  // whitespace-split, each token hard-canoned, empties dropped.
  // 'Ød, мм' -> ['ød', 'мм']; 'α°' -> ['α'];
  // 'Применяемая пластина (СМП)' -> ['применяемая', 'пластина', 'смп'].
  function modmHeaderTokens(header) {
    var parts = modmNormKey(header).split(/\s+/);
    var out = [];
    for (var i = 0; i < parts.length; i++) {
      var t = parts[i].replace(/[^\p{L}\p{N}]/gu, '');
      if (t) { out.push(t); }
    }
    return out;
  }

  // v1.3.28: column token model for one header set: per-column whole
  // hard tokens + full hard canon, plus the distinctiveness test — a
  // token is DISTINCTIVE when fewer than 3 columns hold it. Filler like
  // 'мм' (7 columns on the SCLCR series) never votes; the letters that
  // tell columns apart ('ød', 'l', 'min', 'α', …) do.
  function modmDescColModel(headers) {
    var toks = [];
    var hard = [];
    var counts = {};
    var i, j;
    for (i = 0; i < headers.length; i++) {
      toks.push(modmHeaderTokens(headers[i]));
      hard.push(modmHardCanon(headers[i]));
    }
    for (i = 0; i < toks.length; i++) {
      var seen = {};
      for (j = 0; j < toks[i].length; j++) {
        if (!seen[toks[i][j]]) {
          seen[toks[i][j]] = true;
          counts[toks[i][j]] = (counts[toks[i][j]] || 0) + 1;
        }
      }
    }
    return { toks: toks, hard: hard,
             isDist: function (t) { return (counts[t] || 0) < 3; } };
  }

  // v1.3.28: parent column <-> template row-label agreement. Counts the
  // column's DISTINCTIVE tokens present in the label's hard canon, +1
  // when the column's full hard canon is a label substring. Whole
  // parent tokens as substrings (not token-set membership): the label
  // 'Диаметр хвостовика Ø d, мм' keeps 'ø' and 'd' apart, its canon
  // '…каødмм' still holds the token 'ød'.
  function modmHeaderScore(colToks, colHard, labelHard, isDist) {
    var s = 0;
    for (var i = 0; i < colToks.length; i++) {
      if (!isDist(colToks[i])) { continue; }
      if (colToks[i] && labelHard.indexOf(colToks[i]) !== -1) { s++; }
    }
    if (colHard && labelHard.indexOf(colHard) !== -1) { s++; }
    return s;
  }

  // v1.3.28: numeric reading of a cell: nbsp/entities to space, '°'
  // dropped, inner spaces dropped, decimal comma to dot. A number or
  // null when the cell is not a plain number ('CC.. 0602..' is not,
  // 'S10K-SCLCR 06' is not).
  function modmNumValue(v) {
    var t = String(v === null || v === undefined ? '' : v)
      .replace(/&nbsp;|&#160;/gi, ' ').replace(/\u00a0/g, ' ')
      .replace(/\u00b0/g, '').replace(/\s+/g, '');
    if (!/^[+-]?\d+(?:[.,]\d+)?$/.test(t)) { return null; }
    var n = parseFloat(t.replace(',', '.'));
    return isNaN(n) ? null : n;
  }

  // v1.3.28: template-cell <-> reference-cell agreement. 2 = both plain
  // numbers and equal within 1e-9 ('9,0' == '9', '12°' == '12°'); 1 =
  // the canons are EQUAL ('S25R-SVJCR 16' meets itself), or the shorter
  // canon matches a WHOLE alphanumeric token of the longer value
  // ('0602' inside 'CC.. 0602.. (ромб 80°)', '16' as the last token of
  // 'S20R-DCLNL 12'; v1.3.33: a bare substring no longer votes, so '25'
  // never meets '125'/'250' — tokens come from the longer ORIGINAL
  // string split on non-letter/digit runs, lowercased). Mixed
  // numeric/non-numeric still tries the token match (the real plate row
  // is non-numeric as a whole while the reference cell '0602' parses as
  // a number — the digits sit inside the canon either way); pure
  // numbers that merely differ never match. The shorter side needs >=
  // 2 chars (a lone digit or letter matches everywhere and must not
  // vote). Empty either side is 0.
  function modmValueScore(tplVal, refCell) {
    var a = String(tplVal === null || tplVal === undefined ? '' : tplVal);
    var b = String(refCell === null || refCell === undefined ? '' : refCell);
    if (!a.trim() || !b.trim()) { return 0; }
    var na = modmNumValue(a);
    var nb = modmNumValue(b);
    if (na !== null && nb !== null) {
      return Math.abs(na - nb) < 1e-9 ? 2 : 0;
    }
    var ca = modmCanonCode(a);
    var cb = modmCanonCode(b);
    if (!ca || !cb) { return 0; }
    if (ca === cb) { return 1; }
    var short = ca.length < cb.length ? ca : cb;
    var longRaw = ca.length < cb.length ? b : a;
    if (short.length < 2) { return 0; }
    var toks = String(longRaw).toLowerCase().split(/[^\p{L}\p{N}]+/gu);
    for (var ti = 0; ti < toks.length; ti++) {
      if (toks[ti] && toks[ti] === short) { return 1; }
    }
    return 0;
  }

  // Parent notation (Latin M/x, dot decimals, plus) -> mod notation
  // (Cyrillic \u041C/\u0445, comma decimals, slash): "2.0 x 20" -> "2,0\u044520",
  // "M6 x 20" -> "\u041C6\u044520", "M8+M10" -> "\u041C8/\u041C10".
  // Plain numbers ("160", "1,0") pass through unchanged.
  // v1.3.33 gate (owner live data: 'VC.. 1103..' became 'VC,, 1103,,'):
  // convert ONLY dimension-like values — at least one digit AND no
  // letters outside M/m/\u0425/\u0445/x/X (checked on the trimmed
  // original). Designation/plate strings with other letters and
  // placeholder dots ('VC.. 1103..', 'CC.. 0602..') pass through
  // VERBATIM; pure dimension cells convert exactly as before.
  function modmConvertNotation(raw) {
    var s = String(raw === null || raw === undefined ? '' : raw).trim();
    if (!s) { return ''; }
    if (!/[0-9]/.test(s)) { return s; }
    var letters = s.replace(/[^A-Za-z\u0400-\u04FF]/g, '');
    if (/[^Mm\u0425\u0445xX]/.test(letters)) { return s; }
    s = s.replace(/\./g, ',');
    s = s.replace(/M/g, '\u041C'); // Latin M -> Cyrillic \u041C
    s = s.replace(/\s*[xX\u0445\u0425]\s*/g, '\u0445'); // any x -> Cyrillic \u0445
    s = s.replace(/\s*\+\s*/g, '/');
    s = s.replace(/\s*\/\s*/g, '/');
    return s;
  }

  // v1.3.33: semantic disambiguation for an AMBIGUOUS generic entry —
  // the entry label's meaning picks among the value-matching candidate
  // columns via MODM_SEMANTIC_COLRULES. candidates = the generic
  // [{ col, ... }] list (column indexes into headers), refCells = the
  // reference row's cells. Returns the winning column index, or -1 when
  // no rule fires, several rules fire (two meanings = ambiguous), no
  // firing rule meets a candidate column, or the hit stays ambiguous
  // (the 'l' numeric tie-break included).
  function modmSemanticColHit(labelHard, entryVal, headers, candidates,
      refCells) {
    var fired = [];
    var r, w, k;
    for (r = 0; r < MODM_SEMANTIC_COLRULES.length; r++) {
      var rule = MODM_SEMANTIC_COLRULES[r];
      for (w = 0; w < rule.when.length; w++) {
        var alt = rule.when[w];
        var ok = true;
        for (k = 0; k < alt.length; k++) {
          if (labelHard.indexOf(alt[k]) === -1) { ok = false; break; }
        }
        if (ok) { fired.push(rule); break; }
      }
    }
    if (fired.length !== 1) { return -1; }
    var fr = fired[0];
    var hits = [];
    for (var c = 0; c < candidates.length; c++) {
      var ci = candidates[c].col;
      if (fr.tok) {
        var toks = modmHeaderTokens(headers[ci]);
        for (var t = 0; t < toks.length; t++) {
          if (toks[t] === fr.tok) { hits.push(ci); break; }
        }
      } else {
        var hc = modmHardCanon(headers[ci]);
        if (hc.indexOf(fr.col) === -1) { continue; }
        if (fr.notCol && hc.indexOf(fr.notCol) !== -1) { continue; }
        hits.push(ci);
      }
    }
    if (hits.length === 1) { return hits[0]; }
    if (!hits.length || !fr.numTie) { return -1; }
    var want = modmNumValue(entryVal);
    var single = -1;
    var n = 0;
    for (var m = 0; m < hits.length; m++) {
      var cell = Object.prototype.hasOwnProperty.call(refCells,
        headers[hits[m]]) ? String(refCells[headers[hits[m]]]) : '';
      var cv = modmNumValue(cell);
      if (want !== null && cv !== null &&
          Math.abs(want - cv) < 1e-9) { single = hits[m]; n++; }
    }
    return n === 1 ? single : -1;
  }

  // v1.3.16: column-agnostic parse of the parent DETAIL_TEXT size table.
  // The LARGEST outermost table with >= MODM_TABLE_MIN_ROWS data rows wins
  // (no header-keyword check — any columns work). v1.3.39: the header
  // block = the consecutive leading all-<th> rows (merged two-level
  // headers with colspan/rowspan); colspan repeats the header text across
  // the spanned slots, rowspan carries the label down for the spanned
  // rows, and each data column label combines its stack top-down with
  // ' — ' (rowspan-only columns keep the single label). When the first
  // row holds <td> the legacy single-first-row header stays. Data rows =
  // the remaining <tr> rows holding <td> cells (data colspan repeats the
  // cell text; rowspan in data rows is ignored); mid-table all-<th> rows
  // are structure (sub-headers) and skipped silently. Header texts are
  // kept verbatim for display/tokens and stored as cells keys; the key
  // column comes from modmDetectKeyColumn (bridge series_fill.py parity).
  // Each row = { key, cells, keyLike } (+ keyRaw when whitespace
  // normalization changed the key, + keyHeader). Skip rules: empty key ->
  // skipped («пустой ключ»); the article regex gates ONLY code-like keys.
  // Returns { rows, skipped, skippedDetails, reason, headers, keyCol,
  // keyHeader, keyLike } — reason is 'no_table' when no table qualifies.
  // F6: skipped rows carry per-row diagnostics (sheet row number + reason).
  function modmParseParentSizes(detailHtml) {
    function emptyResult() {
      return { rows: [], skipped: 0, skippedDetails: [], reason: 'no_table',
               headers: [], keyCol: 0, keyHeader: '', keyLike: false };
    }
    var holder = null;
    try {
      holder = document.createElement('div');
      holder.innerHTML = modmDecodeEntities(detailHtml);
    } catch (e) {
      return emptyResult();
    }
    var all = null;
    try { all = holder.querySelectorAll('table'); } catch (e2) { all = []; }
    // Outermost tables only (bridge parse_html_tables parity: nested-table
    // text still lands in the cell, never as structure).
    var tables = [];
    var t;
    for (t = 0; t < all.length; t++) {
      var nested = false;
      try {
        var pe = all[t].parentElement;
        while (pe) {
          if ((pe.tagName || '').toLowerCase() === 'table') {
            nested = true;
            break;
          }
          pe = pe.parentElement;
        }
      } catch (e3) { nested = false; }
      if (!nested) { tables.push(all[t]); }
    }
    function ownTrs(table) {
      // Rows physically belonging to this table (nested-table rows excluded).
      var found = [];
      var list = null;
      try { list = table.querySelectorAll('tr'); } catch (e) { list = []; }
      for (var i = 0; i < list.length; i++) {
        try {
          if (list[i].closest && list[i].closest('table') !== table) { continue; }
        } catch (e2) {}
        found.push(list[i]);
      }
      return found;
    }
    function ownCells(table, tr) {
      var found = [];
      var list = null;
      try { list = tr.querySelectorAll('td, th'); } catch (e) { list = []; }
      for (var i = 0; i < list.length; i++) {
        try {
          if (list[i].closest && list[i].closest('table') !== table) { continue; }
        } catch (e2) {}
        found.push(list[i]);
      }
      return found;
    }
    function cellStr(td) {
      // v1.3.27: explicit tag strip (bold <b> headers from the visual
      // editor) — textContent is tag-free by definition, this covers
      // entity-encoded markup surviving modmDecodeEntities.
      return modmStripTags(td.textContent || '').replace(/\s+/g, ' ').trim();
    }
    function cellTag(el) {
      try { return String(el.tagName || '').toLowerCase(); }
      catch (e) { return ''; }
    }
    function spanNum(el, attr) {
      // v1.3.39: colspan/rowspan read (merged header cells). Non-numeric,
      // missing or <1 -> 1; capped so a hostile value cannot blow up the
      // grid.
      var n = 0;
      try { n = parseInt(el.getAttribute(attr), 10); } catch (e) { n = 0; }
      if (isNaN(n) || n < 1) { return 1; }
      return n > 50 ? 50 : n;
    }
    function headerBlockLen(table, own) {
      // v1.3.39: consecutive leading all-<th> rows (at least one cell).
      // A first row holding <td> (or an empty row) ends the block at 0 —
      // the caller then keeps the legacy single-first-row header.
      var n = 0;
      for (var i = 0; i < own.length; i++) {
        var cells = ownCells(table, own[i]);
        if (!cells.length) { break; }
        var allTh = true;
        for (var j = 0; j < cells.length; j++) {
          if (cellTag(cells[j]) !== 'th') { allTh = false; break; }
        }
        if (!allTh) { break; }
        n++;
      }
      return n;
    }
    function modmCombineHeaderStacks(descs) {
      // v1.3.39: descs[r] = [{text, colspan, rowspan}] per header-block
      // row -> one combined label per data column. colspan repeats the
      // text across the spanned slots; rowspan carries the label down
      // (tracked in pending[] as remaining future rows); each column's
      // stack combines top-down with ' — ' (empties and adjacent
      // duplicates dropped, so rowspan-only columns keep one label).
      // Malformed overlaps (a span landing on a carried slot) resolve in
      // favour of the new cell — editor tables never do this.
      var stacks = [];
      var pending = [];
      var r, i, c, k;
      for (r = 0; r < descs.length; r++) {
        var occupied = [];
        for (c = 0; c < pending.length; c++) {
          occupied.push(pending[c] > 0);
          if (pending[c] > 0) { pending[c]--; }
        }
        c = 0;
        var rowCells = descs[r];
        for (i = 0; i < rowCells.length; i++) {
          while (c < occupied.length && occupied[c]) { c++; }
          var cs = rowCells[i].colspan > 1 ? rowCells[i].colspan : 1;
          var rs = rowCells[i].rowspan > 1 ? rowCells[i].rowspan : 1;
          var tx = rowCells[i].text || '';
          for (k = 0; k < cs; k++) {
            var cc = c + k;
            while (stacks.length <= cc) { stacks.push([]); }
            while (pending.length <= cc) { pending.push(0); }
            while (occupied.length <= cc) { occupied.push(false); }
            if (tx) { stacks[cc].push(tx); }
            if (rs > 1) { pending[cc] = rs - 1; }
          }
          c += cs;
        }
      }
      var out = [];
      for (c = 0; c < stacks.length; c++) {
        var parts = [];
        for (i = 0; i < stacks[c].length; i++) {
          var p = stacks[c][i];
          if (p && (parts.length === 0 ||
              parts[parts.length - 1] !== p)) {
            parts.push(p);
          }
        }
        out.push(parts.join(' — '));
      }
      return out;
    }
    // Largest table by data-row count. v1.3.39: the header block (leading
    // all-<th> rows) never counts as data.
    var best = null;
    var bestOwn = null;
    var bestHeadLen = 0;
    var bestCount = -1;
    for (t = 0; t < tables.length; t++) {
      var own = ownTrs(tables[t]);
      var headLen = own.length > 0 ? headerBlockLen(tables[t], own) : 0;
      var dataCount = own.length - (headLen > 0 ? headLen : 1);
      if (dataCount < 0) { dataCount = 0; }
      if (dataCount >= MODM_TABLE_MIN_ROWS && dataCount > bestCount) {
        best = tables[t];
        bestOwn = own;
        bestHeadLen = headLen;
        bestCount = dataCount;
      }
    }
    if (!best || !bestOwn) { return emptyResult(); }
    var firstDataIdx = bestHeadLen > 0 ? bestHeadLen : 1;
    var headDescs = [];
    var hr, hi;
    for (hr = 0; hr < firstDataIdx && hr < bestOwn.length; hr++) {
      var hCells = ownCells(best, bestOwn[hr]);
      var oneRow = [];
      for (hi = 0; hi < hCells.length; hi++) {
        oneRow.push({ text: cellStr(hCells[hi]),
                      colspan: spanNum(hCells[hi], 'colspan'),
                      rowspan: spanNum(hCells[hi], 'rowspan') });
      }
      headDescs.push(oneRow);
    }
    var headers = modmCombineHeaderStacks(headDescs);
    if (!headers.length) { return emptyResult(); }
    for (hi = 0; hi < headers.length; hi++) {
      if (!headers[hi]) { headers[hi] = 'Колонка ' + (hi + 1); }
    }
    // De-duplicate verbatim headers so the cells map stays lossless.
    var seenHeaders = {};
    for (hi = 0; hi < headers.length; hi++) {
      var hn = headers[hi];
      if (seenHeaders[hn]) {
        seenHeaders[hn]++;
        headers[hi] = hn + ' (' + seenHeaders[hn] + ')';
      } else {
        seenHeaders[hn] = 1;
      }
    }
    var width = headers.length;
    var data = [];
    var dr;
    for (dr = firstDataIdx; dr < bestOwn.length; dr++) {
      var tds = ownCells(best, bestOwn[dr]);
      // v1.3.39: mid-table all-<th> rows are structure (sub-headers), not
      // data — skipped silently (never counted, never gated). A data row
      // led by a row-header <th> still counts: it holds <td> cells.
      var hasTd = false;
      var hasAny = false;
      for (var qi = 0; qi < tds.length; qi++) {
        hasAny = true;
        if (cellTag(tds[qi]) === 'td') { hasTd = true; break; }
      }
      if (hasAny && !hasTd) { continue; }
      var rowArr = [];
      for (var ci = 0; ci < tds.length; ci++) {
        // v1.3.39: data colspan repeats the cell text so columns stay
        // aligned under an expanded header (rowspan in data rows is
        // ignored — vanishingly rare, never silently carried).
        var dcs = spanNum(tds[ci], 'colspan');
        var dtx = cellStr(tds[ci]);
        for (var di = 0; di < dcs; di++) { rowArr.push(dtx); }
      }
      while (rowArr.length < width) { rowArr.push(''); }
      data.push(rowArr);
    }
    var keyInfo = modmDetectKeyColumn(headers, data);
    var keyCol = keyInfo.col;
    var keyLike = keyInfo.codeLike;
    var out = [];
    var skipped = 0;
    var skippedDetails = [];
    for (var r = 0; r < data.length; r++) {
      var keyRaw = data[r][keyCol] || '';
      if (!keyRaw) {
        skipped++;
        // v1.3.39: sheet row = header block + 1-based data index.
        skippedDetails.push({ row: firstDataIdx + r + 1, reason: 'пустой ключ', article: '' });
        continue;
      }
      var key = keyRaw;
      var keyRawKeep = null;
      if (keyLike) {
        // v1.3.12 semantics: whitespace INSIDE the key is part of the
        // value — normalize (strip all whitespace) FIRST, then validate
        // the normalized form. The normalized string is the stored key.
        var keyNorm = modmNormArticle(keyRaw);
        if (!MODM_ARTICLE_RE.test(keyNorm)) {
          skipped++;
          skippedDetails.push({ row: firstDataIdx + r + 1, reason: 'артикул не код (4–24 знаков после удаления пробелов, минимум 2 цифры)', article: keyRaw });
          continue;
        }
        key = keyNorm;
        if (keyRaw !== keyNorm) { keyRawKeep = keyRaw; }
      }
      var cells = {};
      for (var c = 0; c < width; c++) {
        cells[headers[c]] = data[r][c] || '';
      }
      var newRow = { key: key, cells: cells, keyLike: keyLike,
                     keyHeader: headers[keyCol] };
      if (keyRawKeep !== null) { newRow.keyRaw = keyRawKeep; }
      out.push(newRow);
    }
    return { rows: out, skipped: skipped, skippedDetails: skippedDetails,
             reason: 'ok', headers: headers, keyCol: keyCol,
             keyHeader: headers[keyCol], keyLike: keyLike };
  }

  // Resolve the live input inside tr#tr_PROPERTY_<pid>: walks the row (never
  // the cosmetic layout), skips template clones. kind 'text'|'checkbox'.
  function modmPropInput(pid, kind) {
    var row = null;
    try { row = document.getElementById('tr_PROPERTY_' + pid); } catch (e) {}
    if (!row) { return null; }
    var inputs = row.querySelectorAll('input');
    for (var i = 0; i < inputs.length; i++) {
      var el = inputs[i];
      if (isTemplateNode(el)) { continue; }
      var type = String(el.type || 'text').toLowerCase();
      if (kind === 'checkbox') {
        if (type === 'checkbox') { return el; }
        continue;
      }
      if (type === 'text' || type === 'search' || type === '') { return el; }
    }
    return null;
  }

  // v1.3.4: live <select> inside tr#tr_PROPERTY_<pid> (modmPropInput
  // covers text/checkbox inputs only; selects live outside its reach).
  function modmPropSelect(pid) {
    var row = null;
    try { row = document.getElementById('tr_PROPERTY_' + pid); } catch (e) {}
    if (!row) { return null; }
    var sels = row.querySelectorAll('select');
    for (var i = 0; i < sels.length; i++) {
      if (!isTemplateNode(sels[i])) { return sels[i]; }
    }
    return null;
  }

  // v1.3.4: current non-empty selected option values of a live select
  // ('' is the "(не установлено)" placeholder — counts as empty).
  function modmSelectValues(sel) {
    var vals = [];
    try {
      var opts = sel.options;
      for (var o = 0; o < opts.length; o++) {
        if (opts[o].selected && String(opts[o].value || '') !== '') {
          vals.push(String(opts[o].value));
        }
      }
    } catch (e) { /* vals stays as-is */ }
    return vals;
  }

  // v1.3.4: harvest the parent-common fields from the LIVE parent card.
  // v1.3.20: DEPRECATED as a fill source (fill renders tpl.filled now,
  // not series.common) — kept only so the series record shape stays
  // valid for old memories; do not extend. Element-links (32/47):
  // id-carrier input via modmPropInput + sibling name span via
  // elementLinkDisplayText. Selects (33): selected option value(s) + text
  // via modmPropSelect. An empty parent prop stores value:null.
  function modmHarvestCommon() {
    var common = {};
    var missing = [];
    for (var i = 0; i < MODM_COMMON_PROPS.length; i++) {
      var def = MODM_COMMON_PROPS[i];
      var value = null;
      var text = '';
      if (def.kind === 'link') {
        var inp = modmPropInput(def.pid, 'text');
        if (inp) {
          var raw = String(inp.value || '').trim();
          if (NUMERIC_ID_RE.test(raw) && raw !== '0') {
            value = raw;
            text = elementLinkDisplayText(inp);
          }
        }
      } else {
        var sel = modmPropSelect(def.pid);
        if (sel) {
          var picked = [];
          try {
            var opts = sel.options;
            for (var o = 0; o < opts.length; o++) {
              if (opts[o].selected && String(opts[o].value || '') !== '') {
                picked.push({
                  value: String(opts[o].value),
                  text: ((opts[o].textContent || '')
                    .replace(/\s+/g, ' ').trim())
                });
              }
            }
          } catch (e) { /* picked stays as-is */ }
          if (picked.length === 1) {
            value = picked[0].value;
            text = picked[0].text;
          } else if (picked.length > 1) {
            value = picked.map(function (p) { return p.value; });
            text = picked.map(function (p) { return p.text; });
          }
        }
      }
      common[def.pid] = { value: value, text: text };
      if (value === null) { missing.push(def); }
    }
    return { common: common, missing: missing };
  }

  function modmDetailTextarea() {
    var ta = null;
    try { ta = document.getElementById('bxed_DETAIL_TEXT'); } catch (e) {}
    if (ta && (ta.tagName || '').toLowerCase() === 'textarea') { return ta; }
    var els = findFieldElements('DETAIL_TEXT');
    for (var i = 0; i < els.length; i++) {
      if ((els[i].tagName || '').toLowerCase() === 'textarea') { return els[i]; }
    }
    return null;
  }

  function modmCurrentName() {
    try {
      var el = document.querySelector('input[name="NAME"]');
      if (el && !isTemplateNode(el)) { return el.value || ''; }
    } catch (e) {}
    return '';
  }

  // ---- Panel UI ----

  function modmPanel() { return document.getElementById('bcf5mm-panel'); }
  function modmStatusEl() { return document.getElementById('bcf5mm-status'); }

  function modmStatus(text, isError) {
    var el = modmStatusEl();
    if (!el) { toast(text, !!isError && isError !== 'warn'); return; }
    el.textContent = text;
    // F3: 'warn' renders amber (non-blocking warning, e.g. sizeMissing).
    var style = 'background:#f2faf2;color:#0b5d1e;border:1px solid #4caf50;';
    if (isError === 'warn') {
      style = 'background:#fff8e1;color:#8a5a00;border:1px solid #e69500;';
    } else if (isError) {
      style = 'background:#fdecea;color:#a4262c;border:1px solid #c00;';
    }
    el.style.cssText = 'margin-top:6px;padding:6px 8px;font:12px Tahoma,sans-serif;' +
      'border-radius:4px;' + style;
  }

  function modmLastParentId() {
    var ptr = modmGet('last');
    if (ptr && MODM_NUMERIC_RE.test(String(ptr.parentId || ''))) {
      return String(ptr.parentId);
    }
    return null;
  }

  function modmListStoredSeries() {
    // All valid series currently in memory (for the >1-series chooser).
    var found = [];
    try {
      for (var i = 0; i < window.localStorage.length; i++) {
        var k = window.localStorage.key(i);
        if (!k || k.indexOf(MODM_PREFIX + 'series:') !== 0) { continue; }
        var s = modmGet(k.slice(MODM_PREFIX.length));
        if (modmValidSeries(s)) {
          found.push({ parentId: String(s.parentId),
                       parentName: String(s.parentName || ''),
                       count: s.sizes.length });
        }
      }
    } catch (e) { /* best-effort list */ }
    return found;
  }

  function modmRefreshInfo() {
    var info = document.getElementById('bcf5mm-info');
    var sel = document.getElementById('bcf5mm-size');
    if (!info) { return; }
    var pid = modmLastParentId();
    var series = pid ? modmGet(modmSeriesKey(pid)) : null;
    var tpl = pid ? modmGet(modmTemplateKey(pid)) : null;
    // v1.3.3 (R1): template-without-series is a normal displayable state —
    // the empty-memory branch requires BOTH stores to be missing/invalid.
    if (!pid || (!modmValidSeries(series) && !modmValidTemplate(tpl))) {
      info.textContent = 'Память пуста: сначала откройте карточку родителя ' +
        'и нажмите «Запомнить данные серии», затем готовую модификацию — ' +
        '«Запомнить шаблон описания».';
      if (sel) { sel.innerHTML = ''; }
      return;
    }
    // F4: the picker always shows WHICH parent series is active, plus the
    // wrong-series guard. v1.3.3 (R1): template-without-series is a normal
    // displayable state — never dereference a null series here.
    var seriesLine = modmValidSeries(series)
      ? 'Серия: ' + (series.parentName || '(без названия)') +
        ' (ID ' + pid + ')'
      : 'Серия: не записана (ID ' + pid + ')';
    var parts = [];
    if (modmValidSeries(series)) {
      parts.push('размеров: ' + series.sizes.length);
      // v1.3.16: generic series report the detected key column + columns.
      var keyH = series.keyHeader ||
        (modmNormalizeRow(series.sizes[0]) || {}).keyHeader || '';
      if (keyH) { parts.push('ключ — «' + keyH + '»'); }
      var colNames = series.headers && series.headers.length
        ? series.headers
        : Object.keys((modmNormalizeRow(series.sizes[0]) || {}).cells || {});
      if (colNames.length) {
        var shown = colNames.slice(0, MODM_COLUMN_PREVIEW_COUNT).join(', ');
        if (colNames.length > MODM_COLUMN_PREVIEW_COUNT) { shown += ', …'; }
        parts.push('колонки: ' + shown);
      }
    }
    else { parts.push('серия НЕ записана'); }
    if (modmValidTemplate(tpl)) {
      // v1.3.17: series-row anchors are marked (old templates carry no key).
      // v1.3.43: numeric anchors count as table-backed too
      // (v1.3.44: dimension-sequence anchors likewise).
      var tplSrc = modmIsTableSource(tpl.templateSizeD_source) ? ' (из таблицы)' : '';
      parts.push('шаблон: размер ' + tpl.templateSizeD + tplSrc);
      if (tpl.sizeMissing) { parts.push('NAME без размера'); }
    } else { parts.push('шаблон НЕ записан'); }
    info.innerHTML = escHtml(seriesLine) + '<br>' +
      escHtml(parts.join(' · ')) + '<br>' +
      '<span style="color:#8a5a00;">Не ваша карточка? Нажмите ' +
      '«Сбросить память серии».</span>';
    if (sel) {
      sel.innerHTML = '';
      // F4: explicit choice — placeholder first, no silent default.
      // v1.3.46: ... unless the target card's own row resolves exactly —
      // then it is preselected as a suggestion (an existing choice is
      // never overridden; the owner still confirms by pressing fill).
      var ph = document.createElement('option');
      ph.value = '';
      ph.textContent = '— выберите размер —';
      sel.appendChild(ph);
      if (modmValidSeries(series)) {
        // v1.3.16: option label = key + first non-key column preview;
        // value = row index (duplicate-key safe). Legacy named-field
        // series keep the old article value + sizeD label.
        var isGeneric = !!(series.keyHeader ||
          (series.sizes[0] && series.sizes[0].cells));
        for (var i = 0; i < series.sizes.length; i++) {
          var r = series.sizes[i];
          var opt = document.createElement('option');
          if (isGeneric) {
            var nr = modmNormalizeRow(r) || { key: '', cells: {} };
            opt.value = String(i);
            var preview = modmRowSecondCol(nr);
            if (preview.length > MODM_PICKER_PREVIEW_LEN) {
              preview = preview.slice(0, MODM_PICKER_PREVIEW_LEN) + '…';
            }
            opt.textContent = modmRowKeyDisplay(nr) +
              (preview ? ' — ' + preview : '');
          } else {
            opt.value = r.article;
            opt.textContent = r.sizeD + ' — артикул ' +
              modmArticleDisplay(r);
          }
          sel.appendChild(opt);
        }
        // v1.3.46: suggestion preselect — the target card's own row when
        // it resolves exactly (never overrides an existing choice).
        if (String(sel.value || '') === '') {
          try {
            var autoPre46 = modmResolveTargetRow(series);
            if (autoPre46 && series.sizes[autoPre46.idx]) {
              sel.value = String(autoPre46.idx);
            }
          } catch (ePre) { /* placeholder stays — explicit choice as before */ }
        }
      }
    }
  }

  function ensureModMasterUI() {
    try {
      if (document.getElementById('bcf5mm-launch')) { return; }
      var b = document.createElement('input');
      b.id = 'bcf5mm-launch';
      b.type = 'button';
      b.value = 'Модификации';
      b.title = 'Modification Master (пилот): серия родителя → шаблон → карточки модификаций';
      b.style.cssText = 'position:fixed;left:16px;bottom:60px;z-index:2147483645;' +
        'padding:8px 16px;font:13px Tahoma,sans-serif;cursor:pointer;' +
        'background:#fff;border:2px solid #6a1b9a;border-radius:6px;color:#6a1b9a;' +
        'box-shadow:0 2px 10px rgba(0,0,0,.3);';
      b.onclick = function () {
        var p = modmPanel();
        if (!p) { modmBuildPanel(); p = modmPanel(); }
        if (!p) { return; }
        p.style.display = (p.style.display === 'none' || !p.style.display)
          ? '' : 'none';
        if (p.style.display !== 'none') {
          try { modmRefreshInfo(); }
          catch (e) {
            modmStatus('Не удалось обновить панель (см. консоль).', true);
            warn('mod-master: modmRefreshInfo failed:', e);
          }
        }
      };
      document.body.appendChild(b);
    } catch (e) { /* panel is nice-to-have; core flow remains */ }
  }

  function modmBuildPanel() {
    try {
      var p = document.createElement('div');
      p.id = 'bcf5mm-panel';
      p.style.cssText = 'position:fixed;left:16px;bottom:110px;z-index:2147483645;' +
        'width:400px;max-width:92vw;max-height:70vh;overflow:auto;' +
        'background:#fff;border:2px solid #6a1b9a;border-radius:8px;' +
        'box-shadow:0 2px 14px rgba(0,0,0,.35);padding:10px 12px;' +
        'font:13px Tahoma,Verdana,Arial,sans-serif;color:#1a1a1a;display:none;';
      p.innerHTML =
        '<div style="font-weight:bold;margin-bottom:4px;">Модификации (пилот) ' +
        '<span id="bcf5mm-close" title="Закрыть" style="float:right;cursor:pointer;' +
        'border:1px solid #aeb6bd;background:#eef1f3;border-radius:4px;' +
        'padding:0 8px;">✕</span></div>' +
        '<div id="bcf5mm-info" style="font-size:12px;color:#555;margin-bottom:6px;"></div>' +
        '<div style="margin-bottom:6px;">' +
        '<input type="button" id="bcf5mm-remember-series" value="Запомнить данные серии" ' +
        'title="На карточке РОДИТЕЛЯ: читает ID, NAME и таблицу размеров из DETAIL_TEXT"> ' +
        '<input type="button" id="bcf5mm-remember-tpl" value="Запомнить шаблон описания" ' +
        'title="На ГОТОВОЙ модификации: читает DETAIL_TEXT, NAME и заполненные поля образца (PROP[14] и PROP[798] — только привязка размера)"> ' +
        '</div>' +
        '<div style="margin-bottom:6px;"><label>Размер для заполнения: ' +
        '<select id="bcf5mm-size" style="max-width:230px;"></select></label><br>' +
        '<input type="button" id="bcf5mm-fill" value="Заполнить как модификацию" ' +
        'title="На карточке модификации: превью + применение" style="margin-top:4px;"></div>' +
        '<div><input type="button" id="bcf5mm-reset" value="Сбросить память серии"></div>' +
        '<div id="bcf5mm-status" style="margin-top:6px;font-size:12px;"></div>';
      document.body.appendChild(p);
      document.getElementById('bcf5mm-close').onclick = function () {
        p.style.display = 'none';
      };
      document.getElementById('bcf5mm-remember-series').onclick = function () {
        modmRememberSeries();
      };
      document.getElementById('bcf5mm-remember-tpl').onclick = function () {
        modmRememberTemplate();
      };
      document.getElementById('bcf5mm-fill').onclick = function () {
        modmFillAsMod();
      };
      document.getElementById('bcf5mm-reset').onclick = function () {
        try {
          if (!confirm('Сбросить всю память серии (размеры + шаблон)?')) { return; }
        } catch (e) { return; }
        var n = modmDelPrefix();
        modmRefreshInfo();
        modmStatus(n >= 0 ? 'Память серии сброшена (ключей: ' + n + ').'
                          : 'Сброс не удался (см. консоль).', n < 0);
      };
    } catch (e) { /* panel stays unavailable */ }
  }

  // ---- Action 1: parent series snapshot ----

  function modmRememberSeries() {
    var access = checkAccess();
    if (!access.ok) { modmStatus('Домен не в allowlist — действие запрещено.', true); return; }
    var parentId = null;
    try { parentId = queryParam('ID'); } catch (e) {}
    if (!parentId || !MODM_NUMERIC_RE.test(String(parentId))) {
      modmStatus('Не найден ID карточки в URL (?ID=...). Откройте карточку родителя.', true);
      return;
    }
    var parentName = modmCurrentName();
    if (!parentName) {
      modmStatus('NAME пуст — на родителе должно быть общее название серии.', true);
      return;
    }
    var ta = modmDetailTextarea();
    if (!ta || !ta.value) {
      modmStatus('DETAIL_TEXT пуст — у родителя должна быть таблица размеров.', true);
      return;
    }
    var parsed = modmParseParentSizes(ta.value);
    if (parsed.rows.length < MODM_TABLE_MIN_ROWS) {
      modmStatus('Таблица размеров не распознана: строк ' + parsed.rows.length +
        ' (нужно ≥' + MODM_TABLE_MIN_ROWS + '). В описании родителя ' +
        'не найдено таблицы с данными.', true);
      warn('mod-master: parent parse got ' + parsed.rows.length + ' rows, skipped ' +
        parsed.skipped + ', reason ' + parsed.reason);
      return;
    }
    // F6: one bad row must not kill the series. v1.3.16: the >10% gate
    // applies ONLY to code-like keys; generic keys use the >25% gate.
    var totalRows = parsed.rows.length + parsed.skipped;
    var skipLimit = parsed.keyLike ? 0.10 : MODM_GENERIC_MAX_SKIP;
    var skipPct = parsed.keyLike ? '10%' : '25%';
    if (totalRows > 0 && parsed.skipped / totalRows > skipLimit) {
      var badList = parsed.skippedDetails.slice(0, 8).map(function (d) {
        return 'строка ' + d.row + ' (' + (d.article || d.reason) + ')';
      }).join('; ');
      var badMsg = 'Слишком много плохих строк: ' + parsed.skipped + ' из ' +
        totalRows + ' (>' + skipPct + '): ' + badList +
        (parsed.skipped > 8 ? '…' : '') + '. Проверьте таблицу родителя. ' +
        'Распознано ' + parsed.rows.length + ' из ' + totalRows + ' строк';
      if (parsed.keyLike) {
        badMsg += ' — если значения в таблице корректны, напишите ' +
          'разработчику (что за артикулы, кириллица/латиница/прочее).';
      } else {
        badMsg += '.';
      }
      modmStatus(badMsg, true);
      warn('mod-master: series rejected, bad-row ratio ' +
        parsed.skipped + '/' + totalRows);
      return;
    }
    // F3: boltTail was write-only memory — dropped from the store.
    // v1.3.4: parent-common series fields (value+text at harvest time).
    // v1.3.16: generic table shape (headers + key column) stored alongside.
    var commonRes = modmHarvestCommon();
    var series = { parentId: String(parentId), parentName: parentName,
                   sizes: parsed.rows,
                   headers: parsed.headers,
                   keyCol: parsed.keyCol,
                   keyHeader: parsed.keyHeader,
                   keyLike: parsed.keyLike,
                   common: commonRes.common,
                   savedAt: new Date().toISOString() };
    if (!modmSet(modmSeriesKey(parentId), series)) {
      modmStatus('Не удалось записать в localStorage (см. консоль).', true);
      return;
    }
    modmSet('last', { parentId: String(parentId) });
    modmRefreshInfo();
    // v1.3.16: the success message reports what was captured — row count,
    // key header and column list (up to ~5 names).
    var capturedCols = (parsed.headers || []).slice(0, MODM_COLUMN_PREVIEW_COUNT)
      .join(', ');
    if ((parsed.headers || []).length > MODM_COLUMN_PREVIEW_COUNT) {
      capturedCols += ', …';
    }
    var msg = 'Серия записана: ' + parsed.rows.length + ' размеров, ' +
      'ключ — «' + (parsed.keyHeader || 'колонка 1') + '»' +
      (capturedCols ? ' (колонки: ' + capturedCols + ').' : '.');
    if (parsed.skipped) {
      var warnList = parsed.skippedDetails.slice(0, 8).map(function (d) {
        return 'строка ' + d.row + ' (' + (d.article || d.reason) + ')';
      }).join('; ');
      msg += ' Пропущено строк: ' + parsed.skipped + ': ' + warnList +
        (parsed.skipped > 8 ? '…' : '');
      warn('mod-master: series stored with skipped rows: ' +
        JSON.stringify(parsed.skippedDetails));
    }
    // v1.3.20: series.common is still harvested above (deprecated, kept
    // for old-memory shape) but no longer reported — the table/key report
    // is the success message.
    var hasWarn = !!parsed.skipped;
    modmStatus(msg, hasWarn ? 'warn' : false);
    toast(msg, hasWarn ? 'warn' : false);
    log('mod-master: series stored for parent ' + parentId + ': ' +
      parsed.rows.length + ' rows.');
  }

  // ---- Action 2: ready-mod description template ----

  function modmRememberTemplate() {
    var access = checkAccess();
    if (!access.ok) { modmStatus('Домен не в allowlist — действие запрещено.', true); return; }
    var ta = modmDetailTextarea();
    // v1.3.24: editor-aware read — the reference card's editor is in
    // «визуальный редактор» (visual) mode, where the textarea is hidden
    // and stale/empty; the live content sits in the BXHtmlEditor instance
    // (snapshotTextareaValue falls back to GetContent). A raw .value read
    // captured EMPTY here and the template was refused as «DETAIL_TEXT
    // пуст». (The inch/name lookups below read plain inputs and the
    // stored series rows, never the description — no same-issue reads.)
    var descHtml = ta ? String(snapshotTextareaValue(ta, 'DETAIL_TEXT') || '') : '';
    if (!descHtml || descHtml.indexOf('<') === -1) {
      modmStatus('DETAIL_TEXT пуст — откройте готовую (заполненную) модификацию.', true);
      return;
    }
    var modName = modmCurrentName();
    var p14 = modmPropInput(14, 'text');
    var parentId = p14 ? String(p14.value || '').trim() : '';
    if (!MODM_NUMERIC_RE.test(parentId) || parentId === '0') {
      modmStatus('PROP[14] («Родительский элемент») пуст — укажите родителя и сохраните.', true);
      return;
    }
    var p798 = modmPropInput(MODM_FIELDS.SIZE, 'text');
    var templateSizeD = modmNormSizeD(p798 ? String(p798.value || '') : '');
    // v1.3.17: size-anchor provenance. PROP[798] cards keep the legacy
    // anchor; PROP[798]-less cards (e.g. резцы) anchor to their series
    // table row instead of failing: auto-match by PROP[104]/NAME,
    // v1.3.43 numeric load-token fallthrough, v1.3.44 dimension-sequence
    // fallthrough, v1.3.45 article-any-column leg, else the
    // picked row from the size select (second click completes).
    var templateSource = 'prop798';
    var anchorRow = null;
    var anchorFrom = '';
    var anchorVia = '';
    if (!templateSizeD) {
      var seriesForAnchor = modmGet(modmSeriesKey(parentId));
      if (!modmValidSeries(seriesForAnchor)) {
        modmStatus('Сначала нажмите «Запомнить данные серии» на карточке родителя — шаблону нужна строка таблицы (серия родителя ' + parentId + ' не записана).', true);
        return;
      }
      var p104anchor = modmPropInput(MODM_FIELDS.ARTICLE, 'text');
      var anchorArticle = p104anchor ? String(p104anchor.value || '').trim() : '';
      // v1.3.45: PROP[104]-empty fallback — a live field labeled
      // «Артикул» when the article lives outside PROP[104].
      if (!anchorArticle) {
        try { anchorArticle = modmFindArticleByLabel() || ''; }
        catch (eArt) { anchorArticle = ''; }
      }
      var anchorMatch = modmMatchTemplateRow(seriesForAnchor,
        anchorArticle, modName);
      if (anchorMatch) {
        anchorRow = modmNormalizeRow(anchorMatch.row);
        anchorVia = anchorMatch.via;
        // v1.3.43: numeric load-token anchors are table-backed too, with
        // their own provenance value (v1.3.44: same for dimension-sequence
        // anchors; v1.3.45: same for article-any-column anchors).
        templateSource = anchorMatch.via === 'numeric' ?
          'series_row_numeric' : (anchorMatch.via === 'dims' ?
          'series_row_dims' : (anchorMatch.via === 'article_col' ?
          'series_row_article_col' : 'series_row'));
      } else {
        // No auto match — the fill-mode size select doubles as the row
        // picker: point it at THIS parent's series, ask, and let a second
        // click (with a picked row) complete the action.
        var pickedAnchorRow = modmPickedSeriesRow(seriesForAnchor);
        if (pickedAnchorRow) {
          anchorRow = modmNormalizeRow(pickedAnchorRow);
          anchorVia = 'picked';
          templateSource = 'picked';
        } else {
          modmSet('last', { parentId: parentId });
          try { modmRefreshInfo(); } catch (e) {}
          modmStatus('Размер не заполнен, строка таблицы по артикулу/названию не опознана — выберите строку таблицы для этой модификации в списке «Размер для заполнения» и нажмите «Запомнить шаблон описания» ещё раз.', true);
          warn('mod-master: template needs a row pick (parent ' + parentId + ').');
          return;
        }
      }
      if (anchorRow) {
        var anchorSize = modmRowSizeValue(anchorRow);
        templateSizeD = modmNormSizeD(anchorSize.value || '');
        anchorFrom = anchorSize.from || '';
      }
      if (!templateSizeD) {
        modmStatus('Строка таблицы не дала размер-привязку — выберите другую строку и нажмите «Запомнить шаблон описания» ещё раз.', true);
        return;
      }
    }
    // v1.3.7: the template card's own articul (PROP[104]) is stored for the
    // NAME articul substitution at fill time (template token → row article).
    var p104tpl = modmPropInput(MODM_FIELDS.ARTICLE, 'text');
    var cardArticleRaw = p104tpl ? String(p104tpl.value || '').trim() : '';
    // v1.3.12: same whitespace-strip as the series parser, so a spaced
    // template articul matches the normalized row key at fill time.
    // v1.3.6: NAME pattern — replace the bare PROP[798] size token wherever
    // it appears in NAME with '{SIZE}' (the ' мм'/nbsp suffix stays in the
    // template; only the numeric part is the placeholder). The M8/M10 bolt
    // token is the same across the series and is never templated. Stored
    // even when the token is missing (no nameTemplate key then) with an
    // honest amber warning; the F3 sizeMissing flag is kept for the panel.
    // v1.3.7: dash-tolerant match — normalized templateSizeD ('25-32')
    // matches a NAME carrying '25 - 32' / en-em-dash variants.
    var sizeMissing = true;
    var nameTemplate = null;
    if (modName && templateSizeD) {
      try {
        var flexRe = modmSizeFlexRe(templateSizeD);
        var replaced = String(modName).replace(flexRe, '{SIZE}');
        if (replaced !== String(modName)) {
          sizeMissing = false;
          nameTemplate = replaced.replace(/^\s+|\s+$/g, '');
        }
      } catch (e) {
        sizeMissing = String(modName).indexOf(templateSizeD) === -1;
        if (!sizeMissing) {
          nameTemplate = String(modName).split(templateSizeD).join('{SIZE}')
            .replace(/^\s+|\s+$/g, '');
        }
      }
    }
    var tpl = { parentId: parentId,
                templateSizeD: templateSizeD,
                templateSizeD_source: templateSource,
                sizeMissing: sizeMissing,
                descTemplate: descHtml,
                savedAt: new Date().toISOString() };
    if (cardArticleRaw && MODM_ARTICLE_RE.test(modmNormArticle(cardArticleRaw))) {
      tpl.cardArticle = modmNormArticle(cardArticleRaw);
    }
    // v1.3.9: inch placeholder — find the template card's own row in the
    // stored parent series (normalized PROP[798] match; legacy rows flow
    // raw, hence the normalize-at-compare) and replace its inch token in
    // the NAME template with '{INCH}'. Compare + splice use the canonical
    // quote form (strictly 1:1 char mapping, indices stay aligned); the
    // output keeps the canonical ASCII double-quote. Dash/empty inch, no
    // series row match, or token absent from NAME → no '{INCH}' key (NAME
    // stays {SIZE}-only; pre-1.3.9 behavior, honest).
    var inchTokenRaw = '';
    if (nameTemplate) {
      try {
        var seriesForTpl = modmGet(modmSeriesKey(parentId));
        if (modmValidSeries(seriesForTpl)) {
          for (var si = 0; si < seriesForTpl.sizes.length; si++) {
            // v1.3.16: normalized row — size match via the size column
            // (legacy: sizeD; generic: size column or key), inch via the
            // legacy inch column when present.
            var snr = modmNormalizeRow(seriesForTpl.sizes[si]);
            if (!snr) { continue; }
            if (modmNormSizeD(modmRowSizeValue(snr).value || '') === templateSizeD) {
              inchTokenRaw = String(modmRowInchValue(snr) || '')
                .replace(/\u00a0/g, ' ').trim();
              break;
            }
          }
        }
      } catch (e) { inchTokenRaw = ''; }
      var inchCanon = modmCanonQuote(inchTokenRaw).trim();
      if (inchCanon && inchCanon !== '-') {
        var canonTplName = modmCanonQuote(nameTemplate);
        var inchAt = canonTplName.indexOf(inchCanon);
        if (inchAt !== -1) {
          nameTemplate = nameTemplate.slice(0, inchAt) + '{INCH}' +
            nameTemplate.slice(inchAt + inchCanon.length);
        } else {
          warn('mod-master: template inch "' + inchCanon +
            '" not found in NAME, no {INCH} key (NAME stays {SIZE}-only).');
        }
      }
    }
    if (nameTemplate) { tpl.nameTemplate = nameTemplate; }
    if (inchTokenRaw) { tpl.inchToken = inchTokenRaw; }
    // v1.3.25: reference NAME for the name-based size swap (strategy 1 at
    // fill time pairs tpl.refName spans with the target card's live NAME).
    // Plain input read, ends trimmed, capped (NAMEs are short; old
    // templates without the key stay valid and skip strategy 1).
    if (modName && String(modName).trim()) {
      tpl.refName = String(modName).replace(/^\s+|\s+$/g, '').slice(0, 500);
    }
    // v1.3.24: reference-row identity for the fill-time size-composition
    // swap (strategy 2 needs the REFERENCE row's numeric cells to know
    // which columns the template size was composed of). prop798 cards
    // store nothing (fill re-resolves by size/key match, same as the inch
    // lookup above); series_row/picked cards store key + row index (index
    // replay is exact for the same stored series; key match, then
    // size-value match, stay as fallbacks for old templates and
    // re-harvested series).
    if (anchorRow && modmIsTableSource(templateSource)) {
      tpl.anchorKey = String(anchorRow.key || '');
      try {
        if (modmValidSeries(seriesForAnchor)) {
          for (var ai = 0; ai < seriesForAnchor.sizes.length; ai++) {
            var anr = modmNormalizeRow(seriesForAnchor.sizes[ai]);
            if (anr && modmCanonCode(anr.key || '') === modmCanonCode(anchorRow.key || '') &&
                (!anchorRow.keyRaw || !anr.keyRaw || anr.keyRaw === anchorRow.keyRaw)) {
              tpl.anchorIdx = ai;
              break;
            }
          }
        }
      } catch (e) { /* anchorIdx stays unset — key/size fallbacks cover */ }
    }
    // v1.3.20: copy-from-reference — harvest this (reference) card's
    // filled live fields now, while they are visible. [] when nothing
    // qualifies (fill then copies only NAME + description, honestly).
    tpl.filled = modmHarvestFilled();
    if (!modmSet(modmTemplateKey(parentId), tpl)) {
      modmStatus('Не удалось записать в localStorage (см. консоль).', true);
      return;
    }
    modmSet('last', { parentId: parentId });
    try { modmRefreshInfo(); }
    catch (e) {
      modmStatus('Шаблон записан, но панель не обновилась (см. консоль).', true);
      warn('mod-master: modmRefreshInfo failed after template store:', e);
    }
    var msg = 'Шаблон записан: родитель ' + parentId + ', размер ' +
      templateSizeD;
    // v1.3.17: anchor provenance — which row/header supplied templateSizeD.
    if (templateSource !== 'prop798' && anchorRow) {
      msg += ' (строка таблицы «' + modmRowKeyDisplay(anchorRow) + '»' +
        (anchorVia === 'picked' ? ', выбрана вручную'
          : (anchorVia === 'name' ? ', опознана по названию'
            : (anchorVia === 'numeric' ? ', опознана по числу в названии'
              : (anchorVia === 'dims' ? ', опознана по размерам в названии'
                : (anchorVia === 'article_col' ? ', опознана по артикулу в таблице'
                  : ', опознана по артикулу'))))) +
        (anchorFrom ? ', колонка «' + anchorFrom + '»'
          : ', колонки «размер» нет — взят ключ') + ')';
      log('mod-master: template anchor from series row "' +
        modmRowKeyDisplay(anchorRow) + '" via ' + anchorVia +
        (anchorFrom ? ' (column "' + anchorFrom + '")' : ' (key fallback)') +
        ' for parent ' + parentId + '.');
    }
    msg += '.';
    msg += ' Полей с образца: ' + tpl.filled.length + '.';
    if (!tpl.filled.length) {
      msg += ' Заполненных полей на карточке нет — копироваться будут только название и описание.';
    }
    if (sizeMissing) {
      msg += ' размер не найден в названии — шаблон названия не записан.';
      warn('mod-master: template stored with sizeMissing (NAME lacks "' +
        templateSizeD + '"), no nameTemplate key.');
    }
    modmStatus(msg, sizeMissing ? 'warn' : false);
    toast(msg, false);
    log('mod-master: template stored for parent ' + parentId + ' (size ' +
      templateSizeD + (sizeMissing ? ', sizeMissing' : '') +
      ', filled ' + tpl.filled.length + ').');
  }

  // ---- Action 3: fill current card as a modification ----

  function modmResolveStore() {
    // Which parent series/template applies here: prefer the live PROP[14]
    // value (read-only; never written), fall back to the last remembered
    // parent. F4: with an empty PROP[14] and >1 stored series, never guess
    // silently — return a chooser instead.
    var pid = null;
    try {
      var p14 = modmPropInput(14, 'text');
      var v = p14 ? String(p14.value || '').trim() : '';
      if (MODM_NUMERIC_RE.test(v) && v !== '0') { pid = v; }
    } catch (e) {}
    if (!pid) {
      var all = modmListStoredSeries();
      if (all.length > 1) { return { chooseSeries: all }; }
      pid = modmLastParentId();
    }
    if (!pid) { return { error: 'Нет запомненной серии. Сначала на карточке родителя нажмите «Запомнить данные серии», на готовой модификации — «Запомнить шаблон описания».' }; }
    var series = modmGet(modmSeriesKey(pid));
    var tpl = modmGet(modmTemplateKey(pid));
    if (!modmValidSeries(series)) {
      return { error: 'Серия родителя ' + pid + ' не записана или повреждена. Откройте карточку родителя и нажмите «Запомнить данные серии».' };
    }
    if (!modmValidTemplate(tpl)) {
      return { error: 'Шаблон описания для родителя ' + pid + ' не записан. Откройте готовую модификацию и нажмите «Запомнить шаблон описания».' };
    }
    return { parentId: pid, series: series, tpl: tpl };
  }

  // v1.3.16: generic description builder. nr is a NORMALIZED row
  // (modmNormalizeRow); series is the stored parent series (may be null —
  // then strategy 2 is skipped). (i) First-paragraph size swap, three
  // strategies in order (v1.3.25): 1) name-based — old spans from
  // tpl.refName (reference NAME), new spans from the live target NAME
  // (paired by number-count, target span verbatim); 2) v1.3.24
  // size-composition inference from the reference row's numeric columns
  // (same columns + same style); 3) v1.3.23 designation-code swap
  // (oldSize = templateSizeD, newSize = size-column value or key;
  // whitespace/dash-insensitive span match, normalized verify — a no-op
  // is failure but the description is kept). (ii) Vertical table,
  // JOINT header+value mapping (v1.3.28 — strict-equality header match
  // is gone), IN-PLACE ONLY (v1.3.26 hard rule — rows are never added):
  // the reference row is the stored anchor when it resolves, else the
  // series row agreeing with the template's own values; a template row
  // maps to a column when the header agrees (distinctive hard tokens in
  // the label) AND the value agrees with the reference cell (numeric
  // within 1e-9, else canon-substring); best valueScore, then best
  // headerScore wins, each row/column maps at most once. Mapped rows
  // get the new value (ALL columns incl. key); notation conversion
  // applies to every non-key, non-size column (size and key values stay
  // verbatim); parent columns with no template row are SKIPPED (the
  // v1.3.16 clone-append is removed); template rows with no parent
  // column stay untouched; a bare «Размер» '-'/'—'/empty cell becomes
  // newSize + ' мм'. Returns tableRows (template rows with >= 2 cells)
  // and tableMatched (mapped header+value pairs) so the caller can flag
  // a fully-unmatched table.
  // v1.3.23: replace every whole-token span in a tag-free text segment
  // whose canon form equals oldCanon with newRaw. Tokens are maximal
  // non-space runs; a span is 1..6 adjacent tokens (covers split codes
  // like 'S12M-SCLCR 06'). Whole-token spans keep natural boundaries, so
  // a longer code containing the anchor ('XS12M-SCLCR 06') never matches.
  // Sentence punctuation at the span edges ('06.', '(S12M-SCLCR 06)')
  // is trimmed for matching AND for splicing (the period/quote stays).
  // '&nbsp;' entities count as spaces for matching only (splice uses the
  // original indices, markup untouched). Returns { text, found, first }
  // (first = first raw span swapped, for the было/стало note).
  function modmSwapSizeSpan(text, oldCanon, newRaw) {
    var out = { text: String(text), found: false, first: '' };
    if (!oldCanon || !newRaw) { return out; }
    // Edge punctuation trimmed for match + splice (interior kept).
    var EDGE_PUNCT_RE = /^([.,;:!?()"'«»„“”'']*)([\s\S]*?)([.,;:!?()"'«»„“”'']*)$/;
    function canonTok(t) {
      var core = String(t).replace(/&nbsp;|&#160;/gi, ' ');
      var m = EDGE_PUNCT_RE.exec(core);
      if (m) { core = m[2]; }
      return modmCanonCode(core);
    }
    function edgeTrim(t) {
      var lead = 0;
      var trail = 0;
      var m = EDGE_PUNCT_RE.exec(String(t));
      if (m) { lead = m[1].length; trail = m[3].length; }
      return { lead: lead, trail: trail };
    }
    var parts = [];
    var re = /\S+/g;
    var m;
    while ((m = re.exec(out.text)) !== null) {
      parts.push({ tok: m[0], i: m.index });
    }
    if (!parts.length) { return out; }
    var canonToks = [];
    for (var t = 0; t < parts.length; t++) {
      canonToks.push(canonTok(parts[t].tok));
    }
    var MAXW = 6;
    var spans = [];
    var i = 0;
    while (i < parts.length) {
      var hitLen = 0;
      var maxL = Math.min(MAXW, parts.length - i);
      for (var L = maxL; L >= 1; L--) {
        var joined = '';
        for (var k = 0; k < L; k++) { joined += canonToks[i + k]; }
        if (joined === oldCanon) { hitLen = L; break; }
      }
      if (hitLen > 0) {
        var firstTrim = edgeTrim(parts[i].tok);
        var last = parts[i + hitLen - 1];
        var lastTrim = edgeTrim(last.tok);
        spans.push({ start: parts[i].i + firstTrim.lead,
                     end: last.i + last.tok.length - lastTrim.trail });
        i += hitLen;
      } else {
        i++;
      }
    }
    if (!spans.length) { return out; }
    var res = '';
    var pos = 0;
    for (var s = 0; s < spans.length; s++) {
      res += out.text.slice(pos, spans[s].start);
      if (!out.found) {
        out.first = out.text.slice(spans[s].start, spans[s].end);
      }
      out.found = true;
      res += newRaw;
      pos = spans[s].end;
    }
    res += out.text.slice(pos);
    out.text = res;
    return out;
  }

  // v1.3.24: canonical form for size COMPOSITIONS ('10х125 мм',
  // '10 x 125', '10×125мм' all -> '10x125'): lowercase, entities/nbsp to
  // space, ALL whitespace + dash variants stripped, x-variants (latin
  // x/X, × U+00D7, cyrillic х/Х) unified to 'x', one trailing 'мм'/'mm'
  // unit stripped. Decimal commas/dots stay significant ('5,5' intact).
  function modmCanonSizeComp(s) {
    var t = String(s === null || s === undefined ? '' : s)
      .replace(/&nbsp;|&#160;/gi, ' ');
    t = t.toLowerCase().replace(/[\s\u00a0]+/g, '')
      .replace(/[-\u2013\u2014\u2212]/g, '')
      .replace(/[\u0445\u00d7]/g, 'x')
      .replace(/(мм|mm\.?)$/, '');
    return t;
  }

  // v1.3.24: numeric table cell test for composition columns — digits with
  // an optional decimal comma/dot; surrounding spaces/nbsp tolerated,
  // interior spaces stripped for the test ('1 250' counts). The VERBATIM
  // text is kept for the rebuild (style comes from the template text).
  function modmIsNumericCell(s) {
    var t = String(s === null || s === undefined ? '' : s)
      .replace(/&nbsp;|&#160;/gi, ' ').replace(/[\s\u00a0]+/g, '');
    return /^\d+(?:[.,]\d+)?$/.test(t);
  }

  // v1.3.24: numeric columns of a normalized row in TABLE column order
  // (cells insertion order = harvest header order), key column excluded
  // (an article number is never part of a size). Empty cells skipped.
  // Returns [{ header, raw }] with raw verbatim.
  function modmNumericCols(nr) {
    var cols = [];
    var cells = (nr && nr.cells) || {};
    for (var h in cells) {
      if (!Object.prototype.hasOwnProperty.call(cells, h)) { continue; }
      if (nr.keyHeader && h === nr.keyHeader) { continue; }
      var v = String(cells[h] === null || cells[h] === undefined ? '' : cells[h]);
      if (!v.trim()) { continue; }
      if (modmIsNumericCell(v)) { cols.push({ header: h, raw: v }); }
    }
    return cols;
  }

  // v1.3.24: ordered candidate compositions over numeric columns —
  // longest first (all 3-subsets, then all 2-subsets, column order kept
  // inside each), singles last (tried only when no multi matched
  // anywhere). Canon = numbers joined with 'x'. Duplicate canons keep
  // the first (column-order) occurrence only.
  function modmCompCandidates(numCols) {
    var out = [];
    var seen = {};
    function canonFor(idxs) {
      var parts = [];
      for (var i = 0; i < idxs.length; i++) {
        parts.push(String(numCols[idxs[i]].raw)
          .replace(/&nbsp;|&#160;/gi, ' ').replace(/[\s\u00a0]+/g, '').toLowerCase());
      }
      return parts.join('x');
    }
    function push(idxs, single) {
      var c = canonFor(idxs);
      if (!c || seen[c]) { return; }
      seen[c] = true;
      out.push({ idx: idxs, canon: c, single: single });
    }
    var n = numCols.length;
    var a, b, c;
    if (n >= 3) {
      for (a = 0; a < n - 2; a++) {
        for (b = a + 1; b < n - 1; b++) {
          for (c = b + 1; c < n; c++) { push([a, b, c], false); }
        }
      }
    }
    if (n >= 2) {
      for (a = 0; a < n - 1; a++) {
        for (b = a + 1; b < n; b++) { push([a, b], false); }
      }
    }
    for (a = 0; a < n; a++) { push([a], true); }
    return out;
  }

  // v1.3.24: parse a matched core span ('10х125 мм', '10 x 125', '10 мм',
  // '10') into numbers + exact separator gaps + suffix. The middle group
  // is optional so single numbers parse too. Returns null on an
  // unexpected shape (then the candidate is match-without-build, never a
  // blind splice). Separator set: latin x/X, cyrillic х/Х, × U+00D7.
  function modmParseCompSpan(core) {
    var m = /^(\d+(?:[.,]\d+)?)((?:\s*[xX\u0445\u0425\u00d7]\s*\d+(?:[.,]\d+)?)*)(\s*(?:\u043c\u043c|mm\.?)?)$/
      .exec(String(core));
    if (!m) { return null; }
    var nums = [m[1]];
    var seps = [];
    var mid = m[2] || '';
    if (mid) {
      var re = /(\s*)([xX\u0445\u0425\u00d7])(\s*)(\d+(?:[.,]\d+)?)/g;
      var sm;
      var guard = 0;
      while ((sm = re.exec(mid)) !== null && guard < 6) {
        guard++;
        seps.push({ pre: sm[1], ch: sm[2], post: sm[3] });
        nums.push(sm[4]);
      }
      if (!seps.length || nums.length !== seps.length + 1) { return null; }
    }
    return { nums: nums, seps: seps, suffix: m[3] || '' };
  }

  // v1.3.24: rebuild the composition from the NEW row's same-column
  // values, replaying the template span's exact separator characters,
  // spacing and unit suffix. '' when the column count mismatches or a
  // new value is missing/non-numeric (caller tries the next candidate).
  function modmBuildCompNew(parsed, newVals) {
    if (!parsed || !newVals || newVals.length !== parsed.nums.length) { return ''; }
    for (var i = 0; i < newVals.length; i++) {
      if (!String(newVals[i] || '').trim() || !modmIsNumericCell(newVals[i])) { return ''; }
    }
    var out = String(newVals[0]);
    for (var s = 0; s < parsed.seps.length; s++) {
      out += parsed.seps[s].pre + parsed.seps[s].ch + parsed.seps[s].post +
        String(newVals[s + 1]);
    }
    out += parsed.suffix;
    return out;
  }

  // v1.3.24: whole-token spans of a tag-free segment whose size-canon
  // equals targetCanon. Same windowing contract as modmSwapSizeSpan
  // (1..6 adjacent non-space tokens, edge punctuation trimmed for match +
  // splice, &nbsp; as space for matching only). Returns
  // [{ start, end, raw }] with core (punct-trimmed) bounds.
  function modmFindSizeSpans(text, targetCanon) {
    var out = [];
    if (!targetCanon) { return out; }
    var EDGE_PUNCT_RE = /^([.,;:!?()"'«»„“”'']*)([\s\S]*?)([.,;:!?()"'«»„“”'']*)$/;
    function canonTok(t) {
      var core = String(t).replace(/&nbsp;|&#160;/gi, ' ');
      var m = EDGE_PUNCT_RE.exec(core);
      if (m) { core = m[2]; }
      return modmCanonSizeComp(core);
    }
    text = String(text);
    var parts = [];
    var re = /\S+/g;
    var m;
    while ((m = re.exec(text)) !== null) {
      parts.push({ tok: m[0], i: m.index });
    }
    if (!parts.length) { return out; }
    var canonToks = [];
    for (var t = 0; t < parts.length; t++) {
      canonToks.push(canonTok(parts[t].tok));
    }
    var MAXW = 6;
    var i = 0;
    while (i < parts.length) {
      var hitLen = 0;
      var maxL = Math.min(MAXW, parts.length - i);
      for (var L = maxL; L >= 1; L--) {
        var joined = '';
        for (var k = 0; k < L; k++) { joined += canonToks[i + k]; }
        if (joined === targetCanon) { hitLen = L; break; }
      }
      if (hitLen > 0) {
        var fm = EDGE_PUNCT_RE.exec(parts[i].tok);
        var lm = EDGE_PUNCT_RE.exec(parts[i + hitLen - 1].tok);
        var lead = fm ? fm[1].length : 0;
        var trail = lm ? lm[3].length : 0;
        var st = parts[i].i + lead;
        var en = parts[i + hitLen - 1].i +
          parts[i + hitLen - 1].tok.length - trail;
        out.push({ start: st, end: en, raw: text.slice(st, en) });
        i += hitLen;
      } else {
        i++;
      }
    }
    return out;
  }

  // v1.3.24: splice newRaw over spans (core bounds, markup untouched).
  function modmSpliceSpans(text, spans, newRaw) {
    var res = '';
    var pos = 0;
    for (var s = 0; s < spans.length; s++) {
      res += text.slice(pos, spans[s].start);
      res += newRaw;
      pos = spans[s].end;
    }
    res += text.slice(pos);
    return res;
  }

  // v1.3.28: anchor replay shared by the <p> strategies
  // (modmResolveReferenceRow below) and the table path: the stored
  // anchorIdx (exact for the same stored series) first, then anchorKey.
  // Null when the template carries no anchor or the series changed
  // underneath. Returns a NORMALIZED row or null.
  function modmResolveAnchorRow(series, tpl) {
    if (!series || !series.sizes || !series.sizes.length || !tpl) { return null; }
    var i, nr;
    if (tpl.anchorIdx !== undefined && tpl.anchorIdx !== null) {
      var idx = parseInt(tpl.anchorIdx, 10);
      if (!isNaN(idx) && series.sizes[idx]) {
        nr = modmNormalizeRow(series.sizes[idx]);
        if (nr && (!tpl.anchorKey ||
            modmCanonCode(nr.key || '') === modmCanonCode(tpl.anchorKey))) {
          return nr;
        }
      }
    }
    if (tpl.anchorKey) {
      var ak = modmCanonCode(tpl.anchorKey);
      if (ak) {
        for (i = 0; i < series.sizes.length; i++) {
          nr = modmNormalizeRow(series.sizes[i]);
          if (!nr) { continue; }
          if ((nr.key && modmCanonCode(nr.key) === ak) ||
              (nr.keyRaw && modmCanonCode(nr.keyRaw) === ak)) { return nr; }
        }
      }
    }
    return null;
  }

  // v1.3.28: reference (template) row by VALUES — for the table path.
  // Anchors stay first (modmResolveAnchorRow); otherwise every series
  // row is scored against the template's OWN table: per template row
  // the best column pair with headerScore > 0 AND valueScore > 0
  // contributes valueScore * 10 + headerScore, summed over rows. Best
  // total wins (lowest index on ties); total 0 or no rows -> null (the
  // caller then maps nothing and the zero-match amber fires, no-drop).
  // tplRows = [{ labelHard, value }] read off the template table.
  function modmResolveTableRefRowByValues(series, tplRows) {
    if (!series || !series.sizes || !series.sizes.length) { return null; }
    if (!tplRows || !tplRows.length) { return null; }
    var first = modmNormalizeRow(series.sizes[0]);
    if (!first) { return null; }
    var headers = [];
    for (var h in first.cells) {
      if (Object.prototype.hasOwnProperty.call(first.cells, h)) { headers.push(h); }
    }
    if (!headers.length) { return null; }
    var model = modmDescColModel(headers);
    var best = null;
    var bestTotal = 0;
    for (var i = 0; i < series.sizes.length; i++) {
      var nr = modmNormalizeRow(series.sizes[i]);
      if (!nr) { continue; }
      var total = 0;
      for (var r = 0; r < tplRows.length; r++) {
        var rowBest = 0;
        for (var c = 0; c < headers.length; c++) {
          var hs = modmHeaderScore(model.toks[c], model.hard[c],
                                   tplRows[r].labelHard, model.isDist);
          if (!hs) { continue; }
          var cell = Object.prototype.hasOwnProperty.call(nr.cells, headers[c])
            ? String(nr.cells[headers[c]]) : '';
          var vs = modmValueScore(tplRows[r].value, cell);
          if (!vs) { continue; }
          var q = vs * 10 + hs;
          if (q > rowBest) { rowBest = q; }
        }
        total += rowBest;
      }
      if (total > bestTotal) { bestTotal = total; best = nr; }
    }
    return best;
  }

  // v1.3.24: the series row behind the TEMPLATE (reference) card, for the
  // <p> size strategies. Anchor first (modmResolveAnchorRow — exact for
  // the same stored series), then key match, then size-value match (the
  // v1.3.17 anchor chain replayed: templateSizeD came from the size
  // column or the key). Covers old templates without stored anchors.
  // The TABLE path does not use this fallback chain — it resolves
  // anchors, else values (modmResolveTableRefRowByValues). Returns a
  // NORMALIZED row or null.
  function modmResolveReferenceRow(series, tpl) {
    var ar = modmResolveAnchorRow(series, tpl);
    if (ar) { return ar; }
    if (!series || !series.sizes || !series.sizes.length || !tpl) { return null; }
    var i, nr;
    var sizeD = modmNormSizeD(tpl.templateSizeD || '');
    if (sizeD) {
      for (i = 0; i < series.sizes.length; i++) {
        nr = modmNormalizeRow(series.sizes[i]);
        if (!nr) { continue; }
        if (modmNormSizeD(modmRowSizeValue(nr).value || '') === sizeD) { return nr; }
      }
      // Key-fallback anchors (no size column): templateSizeD IS the key.
      var kc = modmCanonCode(sizeD);
      if (kc) {
        for (i = 0; i < series.sizes.length; i++) {
          nr = modmNormalizeRow(series.sizes[i]);
          if (!nr) { continue; }
          if ((nr.key && modmCanonCode(nr.key) === kc) ||
              (nr.keyRaw && modmCanonCode(nr.keyRaw) === kc)) { return nr; }
        }
      }
    }
    return null;
  }

  // v1.3.24: strategy-2 driver — size-composition swap. refNr = reference
  // (template) row, newNr = the row being filled. Scopes: firstP first,
  // then the remaining <p>s in order (tables excluded — the per-column
  // updater owns them; a bare desc without <p> is out of scope for both
  // strategies). Phase 1: multi-column candidates longest-first; phase 2
  // (singles) runs only when no multi matched ANYWHERE. Multi swaps every
  // hit in the winning scope; singles prefer suffixed spans (all swapped)
  // and cap bare spans at the first hit, single-digit bare never (damage
  // control — a lone '8' occurs everywhere). A span whose parsed numbers
  // do not re-join to the candidate canon is match-without-build, never a
  // splice (kills cross-token false joins like '12 5' read as '125').
  // Verify is canon-numeric (modmCanonSizeComp) on the swapped scope.
  // Returns { swapped, matched, oldRaw, newRaw }: matched = a span was
  // FOUND even when the new value could not be built (honest было).
  function modmSwapSizeComp(holder, firstP, refNr, newNr) {
    var res = { swapped: false, matched: false, oldRaw: '', newRaw: '' };
    var numCols = modmNumericCols(refNr);
    if (!numCols.length || !newNr) { return res; }
    var cands = modmCompCandidates(numCols);
    var multi = [];
    var singles = [];
    for (var ci = 0; ci < cands.length; ci++) {
      if (cands[ci].single) { singles.push(cands[ci]); } else { multi.push(cands[ci]); }
    }
    var scopes = [];
    if (firstP) { scopes.push(firstP); }
    try {
      var allP = holder.querySelectorAll('p');
      for (var pi = 0; pi < allP.length; pi++) {
        if (allP[pi] !== firstP) { scopes.push(allP[pi]); }
      }
    } catch (e) { /* scopes stays firstP-only */ }
    if (!scopes.length) { return res; }
    function newValsFor(cand) {
      var vals = [];
      var cells = (newNr && newNr.cells) || {};
      for (var i = 0; i < cand.idx.length; i++) {
        var h = numCols[cand.idx[i]].header;
        vals.push(Object.prototype.hasOwnProperty.call(cells, h) ? String(cells[h]) : '');
      }
      return vals;
    }
    function canonNums(nums) {
      var parts = [];
      for (var i = 0; i < nums.length; i++) {
        parts.push(String(nums[i]).replace(/[\s\u00a0]+/g, '').toLowerCase());
      }
      return parts.join('x');
    }
    // null = no hit in this scope; { built, oldRaw } otherwise (built may
    // be '' on match-without-build). Splices on build and writes back.
    function attempt(scopeEl, cand) {
      var segs = String(scopeEl.innerHTML).split(/(<[^<>]*>)/g);
      var hits = [];
      for (var sg = 0; sg < segs.length; sg++) {
        if (sg % 2 === 1) { continue; } // tags pass through untouched
        if (segs[sg].indexOf('<') !== -1) { continue; } // malformed
        var spans = modmFindSizeSpans(segs[sg], cand.canon);
        for (var s = 0; s < spans.length; s++) { hits.push({ sg: sg, span: spans[s] }); }
      }
      if (!hits.length) { return null; }
      var ordered = hits;
      if (cand.single) {
        var suf = [];
        var bare = [];
        for (var h = 0; h < hits.length; h++) {
          var p0 = modmParseCompSpan(hits[h].span.raw);
          if (p0 && p0.suffix) { suf.push(hits[h]); } else { bare.push(hits[h]); }
        }
        if (suf.length) { ordered = suf; }
        else {
          if (cand.canon.length < 2) {
            return { built: '', oldRaw: hits[0].span.raw };
          }
          ordered = bare.slice(0, 1);
        }
      }
      var firstParsed = modmParseCompSpan(ordered[0].span.raw);
      if (!firstParsed || firstParsed.nums.length !== cand.idx.length ||
          canonNums(firstParsed.nums) !== cand.canon) {
        return { built: '', oldRaw: ordered[0].span.raw };
      }
      var built = modmBuildCompNew(firstParsed, newValsFor(cand));
      if (!built) { return { built: '', oldRaw: ordered[0].span.raw }; }
      var bySeg = {};
      for (var q = 0; q < ordered.length; q++) {
        var key = String(ordered[q].sg);
        if (!bySeg[key]) { bySeg[key] = []; }
        bySeg[key].push(ordered[q].span);
      }
      for (var sgk in bySeg) {
        if (!Object.prototype.hasOwnProperty.call(bySeg, sgk)) { continue; }
        segs[Number(sgk)] = modmSpliceSpans(segs[Number(sgk)], bySeg[sgk], built);
      }
      try { scopeEl.innerHTML = segs.join(''); }
      catch (e) { return { built: built, oldRaw: ordered[0].span.raw }; }
      return { built: built, oldRaw: ordered[0].span.raw, scope: scopeEl };
    }
    function noteMatch(r) {
      res.matched = true;
      if (r && r.oldRaw && !res.oldRaw) { res.oldRaw = r.oldRaw; }
      if (r && r.built && !res.newRaw) { res.newRaw = r.built; }
    }
    function verify(scopeEl, built) {
      var txt = '';
      try { txt = scopeEl.textContent || ''; }
      catch (e) { txt = ''; }
      return !!(txt && built &&
        modmCanonSizeComp(txt).indexOf(modmCanonSizeComp(built)) !== -1);
    }
    var si, k, r;
    // First buildable match wins (candidates are longest-first, scopes
    // firstP-first); a spliced scope is never re-scanned by a later
    // candidate. Match-without-build (or a splice the setter refused)
    // keeps looking — a shorter candidate may still build.
    for (si = 0; si < scopes.length; si++) {
      for (k = 0; k < multi.length; k++) {
        r = attempt(scopes[si], multi[k]);
        if (!r) { continue; }
        noteMatch(r);
        if (r.built && r.scope) {
          if (verify(r.scope, r.built)) { res.swapped = true; }
          return res;
        }
      }
    }
    if (res.matched) { return res; } // singles only when no multi matched
    for (si = 0; si < scopes.length; si++) {
      for (k = 0; k < singles.length; k++) {
        r = attempt(scopes[si], singles[k]);
        if (!r) { continue; }
        noteMatch(r);
        if (r.built && r.scope) {
          if (verify(r.scope, r.built)) { res.swapped = true; }
          return res;
        }
      }
    }
    return res;
  }

  // v1.3.24: fallback «новое значение» for the fail note when nothing
  // matched: ALL numeric columns of the NEW row (max 3, table order)
  // joined with cyrillic х + ' мм'. Hint-only, never applied. '' when the
  // new row has no numeric column at all (caller falls back to the code).
  function modmFallbackCompNew(newNr) {
    var numCols = modmNumericCols(newNr);
    if (!numCols.length) { return ''; }
    var vals = [];
    for (var i = 0; i < numCols.length && i < 3; i++) {
      vals.push(String(numCols[i].raw));
    }
    return vals.join('х') + ' мм';
  }

  // v1.3.25: size spans in a plain NAME string, in order of appearance.
  // Whole-token scan: the name is split on whitespace, windows of 1..4
  // adjacent tokens (joined with ' ') must FULLY match the size shape —
  // 1..3 whole numbers joined by x-variants (latin x/X, × U+00D7,
  // cyrillic х/Х, any case, optional spaces around), optional trailing
  // мм/mm. Longest window wins at each start (so '10х125 мм' beats
  // '10х125'); sentence punctuation at the window edges is trimmed for
  // the test only (the raw span stays verbatim). Returns
  // [{ raw, canon, count, single }] where canon reuses the v1.3.24 size
  // canon (modmCanonSizeComp) and count is the number of numeric
  // components. single = bare number+unit with no x-join (kept only as a
  // last resort — see modmSwapNameSize: a lone number in a name is too
  // ambiguous, so singles run only when NO x-form exists in EITHER name,
  // must carry мм/mm, and swap only into suffixed desc spans;
  // single-digit never).
  function modmExtractNameSizes(name) {
    var out = [];
    var src = String(name === null || name === undefined ? '' : name);
    if (!src.trim()) { return out; }
    var XNUM = '\\d+(?:[.,]\\d+)?';
    var XSEP = '\\s*[xX\\u0445\\u0425\\u00d7]\\s*';
    var XRE = new RegExp('^' + XNUM + '(?:' + XSEP + XNUM + '){1,2}' +
      '(?:\\s*(?:\\u043c\\u043c|mm\\.?))?$', 'i');
    var SRE = new RegExp('^' + XNUM +
      '\\s*(?:\\u043c\\u043c|mm\\.?)' + '$', 'i');
    var EDGE_TRIM_RE = /^[.,;:!?()"'«»„“”'']+|[.,;:!?()"'«»„“”'']+$/g;
    var toks = [];
    var re = /\S+/g;
    var m;
    while ((m = re.exec(src)) !== null) {
      toks.push({ tok: m[0], i: m.index });
    }
    var i = 0;
    while (i < toks.length) {
      var hit = null;
      var maxL = Math.min(4, toks.length - i);
      var L, k, joined, test;
      for (L = maxL; L >= 1 && !hit; L--) {
        joined = '';
        for (k = 0; k < L; k++) { joined += (k ? ' ' : '') + toks[i + k].tok; }
        test = joined.replace(EDGE_TRIM_RE, '');
        if (XRE.test(test)) {
          var seps = test.match(/[xX\u0445\u0425\u00d7]/g) || [];
          hit = { raw: src.slice(toks[i].i,
                   toks[i + L - 1].i + toks[i + L - 1].tok.length),
                  canon: modmCanonSizeComp(test),
                  count: seps.length + 1, single: false, len: L };
        }
      }
      if (!hit) {
        var maxS = Math.min(2, toks.length - i);
        for (L = maxS; L >= 1 && !hit; L--) {
          joined = '';
          for (k = 0; k < L; k++) { joined += (k ? ' ' : '') + toks[i + k].tok; }
          test = joined.replace(EDGE_TRIM_RE, '');
          if (SRE.test(test)) {
            hit = { raw: src.slice(toks[i].i,
                     toks[i + L - 1].i + toks[i + L - 1].tok.length),
                    canon: modmCanonSizeComp(test),
                    count: 1, single: true, len: L };
          }
        }
      }
      if (hit) { out.push(hit); i += hit.len; } else { i++; }
    }
    return out;
  }

  // v1.3.25: pair reference↔target name spans by composition shape (same
  // number-count, singles only with singles) in order of appearance.
  // Returns [{ ref, tgt }] ref-ordered; the replacement is always the
  // paired TARGET span verbatim (her exact name formatting).
  function modmPairNameSpans(refSpans, tgtSpans) {
    var pairs = [];
    var used = [];
    var r, t;
    for (r = 0; r < refSpans.length; r++) {
      for (t = 0; t < tgtSpans.length; t++) {
        if (used.indexOf(t) !== -1) { continue; }
        if (!!tgtSpans[t].single !== !!refSpans[r].single) { continue; }
        if (tgtSpans[t].count !== refSpans[r].count) { continue; }
        used.push(t);
        pairs.push({ ref: refSpans[r], tgt: tgtSpans[t] });
        break;
      }
    }
    return pairs;
  }

  // v1.3.25: name-based size swap driver. Pairs run in reference order;
  // scopes are firstP first, then the remaining <p>s (tables excluded —
  // the per-column updater owns them; a bare desc without <p> is out of
  // scope, same as strategy 2). Each pair reuses the v1.3.24 tag-aware
  // token windowing (modmFindSizeSpans) and canon verify; the splice
  // writes the TARGET span verbatim. Single-number pairs (the ambiguous
  // fallback) swap only into SUFFIXED desc spans (мм/mm present),
  // single-digit never. A span whose parsed numbers do not re-join to the
  // candidate canon is match-without-build, never a splice. Returns
  // { swapped, matched, oldRaw, newRaw }.
  function modmSwapNameSize(holder, firstP, pairs) {
    var res = { swapped: false, matched: false, oldRaw: '', newRaw: '' };
    if (!holder || !firstP || !pairs || !pairs.length) { return res; }
    var scopes = [firstP];
    try {
      var allP = holder.querySelectorAll('p');
      for (var pi = 0; pi < allP.length; pi++) {
        if (allP[pi] !== firstP) { scopes.push(allP[pi]); }
      }
    } catch (e) { /* scopes stays firstP-only */ }
    function canonNums(nums) {
      var parts = [];
      for (var i = 0; i < nums.length; i++) {
        parts.push(String(nums[i]).replace(/[\s\u00a0]+/g, '').toLowerCase());
      }
      return parts.join('x');
    }
    for (var q = 0; q < pairs.length; q++) {
      var ref = pairs[q].ref;
      var tgtRaw = String(pairs[q].tgt.raw || '');
      if (!ref.canon || !tgtRaw) { continue; }
      for (var si = 0; si < scopes.length; si++) {
        var segs = String(scopes[si].innerHTML).split(/(<[^<>]*>)/g);
        var hits = [];
        for (var sg = 0; sg < segs.length; sg++) {
          if (sg % 2 === 1) { continue; } // tags pass through untouched
          if (segs[sg].indexOf('<') !== -1) { continue; } // malformed
          var spans = modmFindSizeSpans(segs[sg], ref.canon);
          for (var s = 0; s < spans.length; s++) {
            hits.push({ sg: sg, span: spans[s] });
          }
        }
        if (!hits.length) { continue; }
        var ordered = hits;
        if (ref.single) {
          var suf = [];
          for (var h = 0; h < hits.length; h++) {
            var ph = modmParseCompSpan(hits[h].span.raw);
            if (ph && ph.suffix) { suf.push(hits[h]); }
          }
          if (!suf.length) { continue; } // bare numbers in text: too ambiguous
          if (ref.canon.length < 2) {
            res.matched = true; // single-digit: seen, never swapped
            if (!res.oldRaw) { res.oldRaw = hits[0].span.raw; }
            continue;
          }
          ordered = suf;
        }
        var parsed = modmParseCompSpan(ordered[0].span.raw);
        if (!parsed || parsed.nums.length !== ref.count ||
            canonNums(parsed.nums) !== ref.canon) {
          res.matched = true;
          if (!res.oldRaw) { res.oldRaw = ordered[0].span.raw; }
          continue;
        }
        var bySeg = {};
        for (var b = 0; b < ordered.length; b++) {
          var key = String(ordered[b].sg);
          if (!bySeg[key]) { bySeg[key] = []; }
          bySeg[key].push(ordered[b].span);
        }
        for (var sgk in bySeg) {
          if (!Object.prototype.hasOwnProperty.call(bySeg, sgk)) { continue; }
          segs[Number(sgk)] = modmSpliceSpans(segs[Number(sgk)], bySeg[sgk], tgtRaw);
        }
        try { scopes[si].innerHTML = segs.join(''); }
        catch (e2) {
          res.matched = true;
          if (!res.oldRaw) { res.oldRaw = ordered[0].span.raw; }
          if (!res.newRaw) { res.newRaw = tgtRaw; }
          continue;
        }
        var txt = '';
        try { txt = scopes[si].textContent || ''; } catch (e3) { txt = ''; }
        res.matched = true;
        if (!res.oldRaw) { res.oldRaw = ordered[0].span.raw; }
        if (!res.newRaw) { res.newRaw = tgtRaw; }
        if (txt && tgtRaw &&
            modmCanonSizeComp(txt).indexOf(modmCanonSizeComp(tgtRaw)) !== -1) {
          res.swapped = true;
          return res;
        }
        // Spliced but verify failed — keep looking with the next pair/scope.
      }
    }
    return res;
  }

  function modmBuildDesc(tpl, nr, series) {
    var holder = null;
    try {
      holder = document.createElement('div');
      holder.innerHTML = tpl.descTemplate;
    } catch (e) {
      return { html: null, sizeSwapped: false, sizeOldRaw: '', sizeNewRaw: '',
               sizeMatched: false, sizeStrategy: null };
    }
    var sizeInfo = modmRowSizeValue(nr);
    var oldSize = modmNormSizeD(tpl.templateSizeD || '');
    var newSize = modmNormSizeD(sizeInfo.value || '');
    // v1.3.23: raw (owner-spaced) form of the new size — a size-column
    // cell is stored verbatim, so it already carries the table spacing;
    // the key fallback prefers keyRaw (raw cell text) over the stripped
    // key. The template anchor is stored NORMALIZED, so the raw old text
    // is whatever the matcher finds in the first <p> (first hit).
    var newRaw = sizeInfo.from ? String(sizeInfo.value || '')
      : modmRowKeyDisplay(nr);
    if (!newRaw) { newRaw = newSize; }
    var oldRawFound = '';
    var firstP = holder.querySelector('p');
    var sizeSwapped = false;
    var sizeStrategy = null;
    var compOld = '';
    var compNew = '';
    var compMatched = false;
    var nameOld = '';
    var nameNew = '';
    var nameMatched = false;
    var nameTgtHint = '';
    // v1.3.25 strategy 1 (name-based size swap, runs FIRST): the old size
    // comes from tpl.refName (the reference card's NAME at remember
    // time), the new size from the TARGET card's live NAME input (the
    // fill runs on the target page — plain input read, no editor
    // involved). Old templates carry no refName and skip straight to
    // strategy 2. An empty/unresolvable target NAME falls through the
    // same way.
    try {
      var refSpans25 = modmExtractNameSizes(tpl ? tpl.refName : '');
      var tgtName25 = '';
      try { tgtName25 = modmCurrentName(); } catch (e0) { tgtName25 = ''; }
      var tgtSpans25 = modmExtractNameSizes(tgtName25);
      for (var t25 = 0; t25 < tgtSpans25.length && !nameTgtHint; t25++) {
        if (!tgtSpans25[t25].single) {
          nameTgtHint = String(tgtSpans25[t25].raw || '');
        }
      }
      if (!nameTgtHint && tgtSpans25.length) {
        nameTgtHint = String(tgtSpans25[0].raw || '');
      }
      var pairs25 = modmPairNameSpans(refSpans25, tgtSpans25);
      if (pairs25.length && firstP) {
        var nsw = modmSwapNameSize(holder, firstP, pairs25);
        if (nsw) {
          nameMatched = !!nsw.matched;
          if (nsw.oldRaw) { nameOld = nsw.oldRaw; }
          if (nsw.newRaw) { nameNew = nsw.newRaw; }
          if (nsw.swapped) {
            sizeSwapped = true;
            sizeStrategy = 'name';
            if (nsw.oldRaw && !oldRawFound) { oldRawFound = nsw.oldRaw; }
          }
        }
      }
    } catch (e) { /* strategy 1 stays failed -> fall through below */ }
    // v1.3.24 strategy 2 (size-composition swap): runs when strategy 1
    // swapped nothing. The template may carry a SIZE composed of table
    // columns ('10х125 мм') instead of the designation code — the
    // reference row's numeric cells say which columns, the text says the
    // style; the new row's same columns are spliced in that style.
    if (!sizeSwapped) {
      try {
        var refNr = modmResolveReferenceRow(series || null, tpl);
        if (refNr) {
          var comp = modmSwapSizeComp(holder, firstP, refNr, nr);
          if (comp) {
            compMatched = !!comp.matched;
            if (comp.oldRaw) { compOld = comp.oldRaw; }
            if (comp.newRaw) { compNew = comp.newRaw; }
            if (comp.swapped) {
              sizeSwapped = true;
              sizeStrategy = 'comp';
              if (comp.oldRaw && !oldRawFound) { oldRawFound = comp.oldRaw; }
            }
          }
        }
      } catch (e) { /* strategy 2 stays failed -> honest manual below */ }
    }
    // v1.3.23 strategy 3 (designation-code swap, legacy FRSR templates
    // whose desc carries the code): runs LAST, inside the first paragraph
    // only. Whitespace/dash-insensitive match — the anchor is stored
    // normalized ('S12M-SCLCR06') while the template <p> may carry the raw
    // spaced form ('S12M-SCLCR 06'). Compare by modmCanonCode (all
    // whitespace + dashes stripped, case-insensitive): scan the first
    // <p>'s text segments (tags skipped) and swap every span whose canon
    // form equals the anchor's. Replaces the v1.3.7 dash-tolerant regex,
    // which could not cross the internal space.
    if (!sizeSwapped && firstP && oldSize && newSize && newRaw) {
      try {
        var oldCanon = modmCanonCode(oldSize);
        if (oldCanon) {
          var segs = String(firstP.innerHTML).split(/(<[^<>]*>)/g);
          for (var sg = 0; sg < segs.length; sg++) {
            if (sg % 2 === 1) { continue; } // tags pass through untouched
            if (segs[sg].indexOf('<') !== -1) { continue; } // malformed
            var swapped = modmSwapSizeSpan(segs[sg], oldCanon, newRaw);
            if (swapped.found && !oldRawFound) { oldRawFound = swapped.first; }
            segs[sg] = swapped.text;
          }
          try { firstP.innerHTML = segs.join(''); } catch (e) {}
        }
      } catch (e) {
        /* swap stays failed -> honest manual below, description kept */
      }
    }
    // F5: verify the replacement actually happened. v1.3.23: normalized
    // verify — the written form keeps the table spacing ('S16Q-SCLCR 09'),
    // so canon-compare instead of the literal normalized key (a spaced new
    // size false-failed here). A no-op is still failure when the new size
    // is genuinely absent; the description itself is NOT dropped (the row
    // below carries it with an amber было/стало note).
    try {
      if (!sizeSwapped && firstP && newRaw) {
        var pText = '';
        try { pText = firstP.textContent || ''; }
        catch (e) { pText = firstP.innerHTML || ''; }
        if (pText && modmCanonCode(pText).indexOf(modmCanonCode(newRaw)) !== -1) {
          sizeSwapped = true;
          sizeStrategy = 'code';
        }
      }
    } catch (e) { /* sizeSwapped stays false -> honest manual */ }
    // (ii) Vertical table, generic: joint header+value mapping.
    // v1.3.28 (replaces the v1.3.27 strict-equality header match): a
    // template row maps to a parent column when the header AGREES
    // (distinctive column tokens in the row label) AND the value AGREES
    // with the REFERENCE row's cell (numeric-equal or canon-substring).
    // Best valueScore wins, then best headerScore; each row/column maps
    // at most once. v1.3.26 hard rule — IN-PLACE ONLY, rows are never
    // added: a parent column with no mapped template row is skipped (the
    // v1.3.16 clone-append stays removed); a template row with no mapped
    // parent column stays untouched.
    var tplTableRows = [];
    try {
      var allTrs28 = holder.querySelectorAll('tr');
      for (var tqi28 = 0; tqi28 < allTrs28.length; tqi28++) {
        var tcells28 = allTrs28[tqi28].querySelectorAll('td, th');
        if (tcells28.length < 2) { continue; }
        var tlab28 = '';
        var tval28 = '';
        try { tlab28 = tcells28[0].textContent || ''; } catch (e0) { tlab28 = ''; }
        try { tval28 = tcells28[1].textContent || ''; } catch (e1) { tval28 = ''; }
        tplTableRows.push({ tr: allTrs28[tqi28],
                            labelHard: modmLabelHardSyn(tlab28),
                            value: String(tval28 || '') });
      }
    } catch (e) { tplTableRows = []; }
    // Reference row for VALUE agreement: the stored anchor when it
    // resolves, else the series row best agreeing with the template's
    // own values (no size/key chain here — the <p> strategies keep
    // their own resolver). Null -> no pair can claim anything.
    var refNr28 = modmResolveAnchorRow(series || null, tpl) ||
      modmResolveTableRefRowByValues(series || null, tplTableRows);
    var cells = (nr && nr.cells) || {};
    var colList = [];
    // v1.3.46: header -> column-model index (virtual part entries share
    // their column's model slot, so the distinctiveness counts stay
    // exactly as before the split).
    var colHeaders28 = [];
    var colModelMap46 = {};
    for (var h in cells) {
      if (!Object.prototype.hasOwnProperty.call(cells, h)) { continue; }
      var rawV = String(cells[h] === null || cells[h] === undefined ? '' : cells[h]);
      var isKeyCol = !!(nr.keyHeader && h === nr.keyHeader);
      var isSizeCol = !!(sizeInfo.from && h === sizeInfo.from);
      // v1.3.27: both sides tag-stripped before normalize (defense in
      // depth — a stored series whose headers still carry raw '<b>…</b>'
      // markup from an old harvest matches a clean template row and
      // vice versa; modmNormKey strips again as backstop).
      var colNorm46 = modmNormKey(modmStripTags(h));
      // ('k:' prefix — a header literally named '__proto__' must never
      // touch the map's prototype.)
      var mi46 = Object.prototype.hasOwnProperty.call(colModelMap46, 'k:' + h)
        ? colModelMap46['k:' + h] : undefined;
      if (mi46 === undefined) {
        mi46 = colHeaders28.length;
        colModelMap46['k:' + h] = mi46;
        colHeaders28.push(h);
      }
      var refWhole46 = '';
      try {
        refWhole46 = (refNr28 && refNr28.cells &&
          Object.prototype.hasOwnProperty.call(refNr28.cells, h))
          ? String(refNr28.cells[h]) : '';
      } catch (e46a) { refWhole46 = ''; }
      // v1.3.46: combined-column split — a non-key reference cell holding
      // a slash pair ('45 / 57') becomes one virtual entry per part, so
      // two template rows can each claim their own half by value
      // agreement (turning-tools L/l style). A part-count mismatch
      // between the reference and target cells omits the entries (the
      // template row stays unmapped — honest, never a combined write).
      var refParts46 = (!isKeyCol && refNr28) ? modmSplitCellParts(refWhole46) : null;
      if (refParts46) {
        var tgtParts46 = modmSplitCellParts(rawV);
        if (tgtParts46 && tgtParts46.length === refParts46.length) {
          for (var pi46 = 0; pi46 < refParts46.length; pi46++) {
            colList.push({ header: h, norm: colNorm46, mi: mi46,
                           value: isSizeCol ? tgtParts46[pi46]
                             : modmConvertNotation(tgtParts46[pi46]),
                           refPart: refParts46[pi46], partIdx: pi46 });
          }
          continue;
        }
        continue;
      }
      colList.push({ header: h, norm: colNorm46, mi: mi46,
                     value: (!isKeyCol && !isSizeCol) ? modmConvertNotation(rawV) : rawV,
                     refPart: refWhole46, partIdx: -1 });
    }
    var model28 = modmDescColModel(colHeaders28);
    var tableRows = tplTableRows.length;
    var tableMatched = 0;
    var pairs28 = [];
    if (refNr28) {
      var ri28, ci28;
      for (ri28 = 0; ri28 < tplTableRows.length; ri28++) {
        // v1.3.41: standard-anchored row. The value cell cites a
        // standard number («ГОСТ 7668-80») that at least one parent
        // header carries -> ONLY the same-numbered column(s) may take
        // this row (a same-titled sub-column with a different number
        // never wins by position); the shared number itself is the
        // header agreement, the leading number must still agree with
        // the reference cell (no agreement -> untouched). A cited
        // number no header carries falls through to the normal scoring
        // (incidental digits, e.g. phone fragments, never pin a row).
        var tok41 = modmStdRefToken(tplTableRows[ri28].value);
        var tokCols41 = [];
        if (tok41) {
          for (var tc41 = 0; tc41 < colList.length; tc41++) {
            if (String(colList[tc41].header).indexOf(tok41) !== -1) {
              tokCols41.push(tc41);
            }
          }
        }
        var anchored41 = !!(tok41 && tokCols41.length);
        if (!tok41) {
          // v1.3.41: number-less row against standard-distinguished
          // sub-columns — the header fits several same-titled columns
          // that differ by standard number («ГОСТ 2688-80» vs
          // «ГОСТ 7668-80») and the value cites none -> leave the row
          // untouched (honest, no guessing by position).
          var stdSeen41 = {};
          var stdCount41 = 0;
          var amb41 = false;
          for (var sc41 = 0; sc41 < colList.length && !amb41; sc41++) {
            if (!modmHeaderScore(model28.toks[colList[sc41].mi], model28.hard[colList[sc41].mi],
                                 tplTableRows[ri28].labelHard,
                                 model28.isDist)) { continue; }
            var st41 = modmStdRefToken(colList[sc41].header);
            if (st41 && !stdSeen41[st41]) {
              stdSeen41[st41] = true;
              stdCount41++;
              if (stdCount41 > 1) { amb41 = true; }
            }
          }
          if (amb41) { continue; }
        }
        for (ci28 = 0; ci28 < colList.length; ci28++) {
          if (anchored41 && tokCols41.indexOf(ci28) === -1) { continue; }
          var hs28 = modmHeaderScore(model28.toks[colList[ci28].mi], model28.hard[colList[ci28].mi],
                                     tplTableRows[ri28].labelHard,
                                     model28.isDist);
          var rc28 = String(colList[ci28].refPart === null ||
            colList[ci28].refPart === undefined ? '' : colList[ci28].refPart);
          if (anchored41) {
            if (!modmLeadNumAgree(tplTableRows[ri28].value, rc28)) {
              continue;
            }
            pairs28.push({ ri: ri28, ci: ci28, v: 2, h: 2 });
            continue;
          }
          if (!hs28) { continue; }
          var vs28 = modmValueScore(tplTableRows[ri28].value, rc28);
          if (!vs28) { continue; }
          pairs28.push({ ri: ri28, ci: ci28, v: vs28, h: hs28 });
        }
      }
    }
    // Best valueScore first, then best headerScore; column/row index
    // break remaining ties so the result is deterministic.
    pairs28.sort(function (a, b) {
      if (b.v !== a.v) { return b.v - a.v; }
      if (b.h !== a.h) { return b.h - a.h; }
      if (a.ci !== b.ci) { return a.ci - b.ci; }
      return a.ri - b.ri;
    });
    var usedRow28 = {};
    var usedCol28 = {};
    for (var pi28 = 0; pi28 < pairs28.length; pi28++) {
      var p28 = pairs28[pi28];
      if (usedRow28[p28.ri] || usedCol28[p28.ci]) { continue; }
      usedRow28[p28.ri] = true;
      usedCol28[p28.ci] = true;
      tableMatched++;
      var col = colList[p28.ci];
      var tds = null;
      try { tds = tplTableRows[p28.ri].tr.querySelectorAll('td, th'); }
      catch (e4) { tds = null; }
      if (!tds || tds.length < 2) { continue; }
        // Ex-(nit b): the vertical table's own «Размер» row carries a '-' —
        // replace it with the size + ' мм'. A non-empty column value wins
        // over the placeholder rule.
        if ((col.norm === 'размер' || col.norm === 'размер,') && newSize &&
            (col.value === '' || col.value === '-' || col.value === '\u2014')) {
          var cur = '';
          try { cur = modmNormKey(modmStripTags(tds[1].textContent)); }
          catch (e2) {}
          if (cur === '-' || cur === '' || cur === '\u2014') {
            try { tds[1].textContent = newSize + ' мм'; } catch (e3) {}
            continue;
          }
        }
        if (col.value !== '') {
          try { tds[1].textContent = col.value; } catch (e4) {}
        }
    }
    // v1.3.41: NAME fallback for UNMATCHED template rows (unit-aware).
    // Two owner-spec values ride the mod NAME itself, never a parent
    // column — read BY UNIT, not by position: a row with no mapped
    // column whose hard-canon label holds «грузоподъемн» takes the
    // NAME's «т» number (load), one holding «длин» (but NOT «петл», so
    // an unmatched «Длина петли» row never takes the working length)
    // takes the NAME's «м» number. Bare designation digits («УСК 1»)
    // are ignored for both slots. A NAME with no unit tokens at all
    // falls back to the legacy positional first/second rule. Label
    // spelling variants collapse (ё->е, ъ/ь dropped) before the keyword
    // check. The cell's own first number span is replaced in place, so
    // its unit/suffix survives ('1,0 т' -> '0,63 т'). No wanted token,
    // or no number in the cell -> the row stays untouched (honest). A
    // filled row counts as matched (its value is this mod's own NAME
    // data, not the stale reference).
    try {
      var tgtName40 = '';
      try { tgtName40 = modmCurrentName(); } catch (e40a) { tgtName40 = ''; }
      var nameUnits41 = modmNameUnitNums(tgtName40);
      var nameNums40 = modmNameSeqNums(tgtName40);
      if (nameUnits41.any || nameNums40.length) {
        for (var ri40 = 0; ri40 < tplTableRows.length; ri40++) {
          if (usedRow28[ri40]) { continue; }
          var lab40 = String(tplTableRows[ri40].labelHard || '')
            .replace(/\u0451/g, 'е').replace(/[ъь]/g, '');
          var want40 = -1;
          if (lab40.indexOf('грузоподемн') !== -1) { want40 = 0; }
          else if (lab40.indexOf('длин') !== -1 &&
                   lab40.indexOf('петл') === -1) { want40 = 1; }
          if (want40 < 0) { continue; }
          var tok41b = want40 === 0 ? nameUnits41.load : nameUnits41.len;
          if (tok41b === null && !nameUnits41.any) {
            tok41b = want40 < nameNums40.length ? nameNums40[want40] : null;
          }
          if (tok41b === null) { continue; }
          var tds40 = null;
          try { tds40 = tplTableRows[ri40].tr.querySelectorAll('td, th'); }
          catch (e40b) { tds40 = null; }
          if (!tds40 || tds40.length < 2) { continue; }
          var cur40 = '';
          try { cur40 = String(tds40[1].textContent || ''); }
          catch (e40c) { cur40 = ''; }
          if (!/\d+(?:[.,]\d+)?/.test(cur40)) { continue; }
          try {
            tds40[1].textContent =
              cur40.replace(/(\d+(?:[.,]\d+)?)/, tok41b);
          } catch (e40d) { continue; }
          usedRow28[ri40] = true;
          tableMatched++;
        }
      }
    } catch (e40) { /* NAME fallback stays failed -> rows stay untouched */ }
    // v1.3.42: plain table cells — strip centering from this desc
    // table's <td>/<th> cells (the template card may carry centered
    // cells; the owner wants plain cells). Removes align="center" and
    // any text-align:center declaration from the cell style (other style
    // declarations stay; an emptied style attr is dropped). Table-scoped
    // only — the centered drawing-placeholder <p> and <h2> styles stay.
    try {
      var stripTables42 = holder.querySelectorAll('table');
      for (var ti42 = 0; ti42 < stripTables42.length; ti42++) {
        var stripCells42 = null;
        try { stripCells42 = stripTables42[ti42].querySelectorAll('td, th'); }
        catch (e42a) { stripCells42 = null; }
        if (!stripCells42) { continue; }
        for (var ci42 = 0; ci42 < stripCells42.length; ci42++) {
          var scell42 = stripCells42[ci42];
          try {
            var alg42 = scell42.getAttribute('align');
            if (alg42 !== null && String(alg42).toLowerCase() === 'center') {
              scell42.removeAttribute('align');
            }
          } catch (e42b) {}
          var st42 = null;
          try { st42 = scell42.getAttribute('style'); } catch (e42c) {}
          if (st42 !== null && /text-align\s*:\s*center/i.test(String(st42))) {
            var kept42 = [];
            var decls42 = String(st42).split(';');
            for (var di42 = 0; di42 < decls42.length; di42++) {
              if (/^\s*text-align\s*:\s*center\s*$/i.test(decls42[di42])) { continue; }
              if (/^\s*$/.test(decls42[di42])) { continue; }
              kept42.push(decls42[di42].replace(/^\s+|\s+$/g, ''));
            }
            try {
              if (kept42.length) { scell42.setAttribute('style', kept42.join(';')); }
              else { scell42.removeAttribute('style'); }
            } catch (e42d) {}
          }
        }
      }
    } catch (e42) { /* centering strip stays failed -> values already set */ }
    // v1.3.10: owner rule — plain <li> in generated descriptions: strip
    // style="text-align: justify;" from <li> opening tags ONLY (<p>/<h2>/
    // <ul> keep their justify). Quote/spacing/case variants tolerated,
    // style in any position within the tag; no match → html unchanged.
    var rawHtml = holder.innerHTML;
    var cleanHtml = rawHtml.replace(
      /<li([^<>]*?)\sstyle\s*=\s*(['"])text-align\s*:\s*justify\s*;?\s*\2([^<>]*?)>/gi,
      '<li$1$3>');
    if (cleanHtml !== rawHtml) {
      cleanHtml = cleanHtml.replace(/<li\s+>/gi, '<li>');
    }
    // v1.3.24 стало hint for the fail note below: a matched composition
    // reports its built replacement; with no match anywhere the note says
    // what to write in — the composed new size for table-anchored
    // templates (series_row/picked: the owner writes sizes, not codes),
    // the legacy code/size for prop798-anchored and pre-1.3.17 templates
    // without a source key (v1.3.23 behavior — those anchors always came
    // from PROP[798]); the code is the last resort when the new row has
    // no numeric column at all.
    // v1.3.25 стало hint for the fail note below: a matched name swap
    // reports the paired target span; then a matched composition reports
    // its built replacement; with no match anywhere the note says what to
    // write in — the composed new size for table-anchored templates
    // (series_row/picked: the owner writes sizes, not codes), the legacy
    // code/size for prop798-anchored and pre-1.3.17 templates without a
    // source key (v1.3.23 behavior — those anchors always came from
    // PROP[798]); the code is the last resort when the new row has no
    // numeric column at all.
    var hintNew = newRaw;
    try {
      var fbComp = modmFallbackCompNew(nr);
      var srcIsTable = !!tpl && modmIsTableSource(tpl.templateSizeD_source);
      if (nameMatched) {
        hintNew = nameNew || nameTgtHint || fbComp || newRaw;
      } else if (compMatched) {
        hintNew = compNew || fbComp || newRaw;
      } else if (srcIsTable) {
        hintNew = fbComp || newRaw;
      }
    } catch (e) { /* hintNew stays the code form */ }
    return { html: cleanHtml, sizeSwapped: sizeSwapped,
             sizeOldRaw: oldRawFound || nameOld || compOld || oldSize,
             sizeNewRaw: hintNew,
             sizeMatched: !!oldRawFound || nameMatched || compMatched,
             sizeStrategy: sizeStrategy, nameHint: nameTgtHint,
             tableRows: tableRows, tableMatched: tableMatched };
  }

  function modmRenderSeriesChooser(list) {
    // F4: explicit series choice — one button per stored series; the pick
    // becomes 'last' and the fill retries. No silent default.
    var el = modmStatusEl();
    if (!el) {
      toast('В памяти несколько серий — откройте панель «Модификации» для выбора.', true);
      return;
    }
    el.innerHTML = '';
    var hint = document.createElement('div');
    hint.style.cssText = 'margin-bottom:4px;font-weight:bold;';
    hint.textContent = 'В памяти несколько серий, PROP[14] пуст — выберите серию:';
    el.appendChild(hint);
    el.style.cssText = 'margin-top:6px;padding:6px 8px;font:12px Tahoma,sans-serif;' +
      'border-radius:4px;background:#fff8e1;color:#8a5a00;border:1px solid #e69500;';
    for (var i = 0; i < list.length; i++) {
      (function (entry) {
        var b = document.createElement('input');
        b.type = 'button';
        b.value = (entry.parentName || '(без названия)') + ' (ID ' +
          entry.parentId + ', ' + entry.count + ')';
        b.style.cssText = 'margin:2px 4px 2px 0;';
        b.onclick = function () {
          modmSet('last', { parentId: entry.parentId });
          modmRefreshInfo();
          modmFillAsMod();
        };
        el.appendChild(b);
      })(list[i]);
    }
    log('mod-master: choose-series dialog shown (' + list.length + ' series).');
  }

  function modmFillAsMod() {
    var access = checkAccess();
    if (!access.ok) { modmStatus('Домен не в allowlist — действие запрещено.', true); return; }
    // F4: the fill runs only on a real mod card — its URL must carry an ID.
    var pageId = null;
    try { pageId = queryParam('ID'); } catch (e) {}
    if (!pageId || !MODM_NUMERIC_RE.test(String(pageId))) {
      modmStatus('Откройте карточку модификации (в URL должен быть ?ID=...).', true);
      return;
    }
    var st = modmResolveStore();
    if (st.chooseSeries) {
      modmRenderSeriesChooser(st.chooseSeries);
      return;
    }
    if (st.error) {
      modmStatus(st.error, true);
      toast(st.error, true);
      return;
    }
    var sel = document.getElementById('bcf5mm-size');
    // F4: explicit choice only — no silent default, no single-size auto-pick.
    // v1.3.46: ... but a placeholder left on "fill this card" means the
    // card's own row — resolve it once via the anchor chain (exact-one
    // match) instead of erroring; an explicit pick always wins, and a
    // failed/ambiguous resolution keeps the error below.
    // v1.3.16: generic series resolve by row index (duplicate-key safe);
    // legacy named-field series keep the article match.
    var selVal = sel && sel.value !== '' ? String(sel.value) : null;
    var autoVia46 = '';
    if (selVal === null) {
      try {
        var autoHit46 = modmResolveTargetRow(st.series);
        if (autoHit46 && st.series.sizes[autoHit46.idx]) {
          selVal = String(autoHit46.idx);
          autoVia46 = autoHit46.via || '';
          try { sel.value = selVal; } catch (eSel46) {}
        }
      } catch (e46) { /* selVal stays null — explicit-choice error below */ }
    }
    var row = null;
    var selGeneric = !!(st.series.keyHeader ||
      (st.series.sizes[0] && st.series.sizes[0].cells));
    if (selVal !== null) {
      if (selGeneric) {
        var selIdx = parseInt(selVal, 10);
        if (!isNaN(selIdx) && st.series.sizes[selIdx]) {
          row = st.series.sizes[selIdx];
        }
      } else {
        for (var i = 0; i < st.series.sizes.length; i++) {
          if (String(st.series.sizes[i].article) === selVal) {
            row = st.series.sizes[i];
            break;
          }
        }
      }
    }
    if (!row) {
      modmStatus('Выберите размер в списке (панель «Модификации»).', true);
      return;
    }
    var headNr = modmNormalizeRow(row) || { key: '', cells: {} };
    var headSize = String(modmRowSizeValue(headNr).value || '');
    var headKeyWord = headNr.keyLike ? 'артикул' : 'ключ';
    openOverlayShell(String(pageId));
    // Retitle the shared shell: this is a mod-master preview, not a bridge plan.
    try {
      var head = document.getElementById('bcf5-head');
      if (head) {
        head.innerHTML = 'Модификация ' + escHtml(headSize) +
          ' <small>' + headKeyWord + ' ' + escHtml(modmArticleDisplay(row)) +
          ' · родитель ' + escHtml(st.parentId) + '</small>' +
          '<span id="bcf5-close" title="Закрыть">✕</span>';
        document.getElementById('bcf5-close').onclick = function () {
          closeOverlay();
        };
      }
    } catch (e) {}
    var rows = modmBuildRows(st, row, autoVia46);
    modmRenderRows(rows, String(pageId), row);
    try {
      var retry = document.getElementById('bcf5-retry');
      if (retry) {
        retry.onclick = function () { modmFillAsMod(); };
      }
    } catch (e) {}
  }

  // v1.3.20 copy-from-reference rows: for EACH tpl.filled entry, find the
  // SAME field on the current card (v1.3.22: by CANONICAL prop code — the
  // stored verbatim name embeds the reference element id and never matches
  // this card) — a non-empty current
  // value skips the row entirely (already filled); an empty one emits a
  // pre-checked row in the existing per-type apply shapes (text / select
  // with options / element-link via the shared layout-(b) path with the
  // 'linked/search' snap note). Labels come from the LIVE card field; the
  // stored reference label is only a fallback. Excluded/locked fields
  // never produce rows (defense in depth — harvest already filters them).
  // Old templates without tpl.filled yield no rows and set
  // rows.tplFilledMissing (honest re-harvest hint); tpl.filled: [] sets
  // rows.tplFilledEmpty instead.
  // v1.3.22: canonical field-name resolution (port of bridge
  // snapshot_code semantics): PROP[32][268533:32] → PROP[32],
  // PROP_468__… → PROP[468], plain names (NAME, XML_ID,
  // DETAIL_TEXT_TYPE…) pass through verbatim.
  function modmCanonFieldName(name) {
    var s = String(name || '');
    var m = /^PROP\[(\d+)\]/.exec(s);
    if (m) { return 'PROP[' + m[1] + ']'; }
    var m2 = /^PROP_(\d+)__/.exec(s);
    if (m2) { return 'PROP[' + m2[1] + ']'; }
    return s;
  }

  // Live (non-template) form elements on THIS card whose canonical name
  // equals canon. Ambiguous matches (multi-value props) tie-break by the
  // reference live label; otherwise document order (first visible wins).
  function modmCollectCanonElements(canon, refLabel) {
    var form = null;
    try {
      form = document.querySelector('form[name^="form_element_"]') || document;
    } catch (e) { form = document; }
    var list = null;
    try { list = form.querySelectorAll('input, select, textarea'); }
    catch (e2) { return []; }
    var refNorm = modmNormLabel(refLabel || '');
    var all = [];
    var sameLabel = [];
    for (var i = 0; i < list.length; i++) {
      var el = list[i];
      if (isTemplateNode(el)) { continue; }
      var nm = '';
      try { nm = el.getAttribute('name') || ''; } catch (e3) { continue; }
      if (!nm || modmCanonFieldName(nm) !== canon) { continue; }
      all.push(el);
      if (refNorm && modmNormLabel(rowLabel(el)) === refNorm) {
        sameLabel.push(el);
      }
    }
    return sameLabel.length ? sameLabel : all;
  }

  // v1.3.31: match value of a tpl.filled entry for column inference —
  // the display text for element-link entries (their value is a directory
  // id, never a table value), the raw value otherwise. Array values (multi
  // selects) collapse to the first element; selects never reach the
  // inference, this is only defensive.
  function modmFilledMatchValue(e) {
    if (!e || typeof e !== 'object') { return ''; }
    var v = (String(e.type || '') === 'link' && e.display) ? e.display : e.value;
    if (Object.prototype.toString.call(v) === '[object Array]') {
      v = v.length ? v[0] : '';
    }
    return String(v === null || v === undefined ? '' : v);
  }

  // Raw target-row cell for a mapped column header (verbatim, never
  // converted). null when the header is absent from the target row (stale
  // memory shape), '' when the cell itself is empty.
  function modmMappedCellText(targetNr, header) {
    var tc = (targetNr && targetNr.cells) || {};
    if (!Object.prototype.hasOwnProperty.call(tc, header)) { return null; }
    var c = tc[header];
    return String(c === null || c === undefined ? '' : c);
  }

  // v1.3.32: last whitespace-separated token of a normalized row's key
  // RAW value (keyRaw keeps the stored spacing: 'S20R-DCLNL 12' ->
  // '12'); falls back to the normalized key when no raw form exists.
  function modmDesigLastToken(nr) {
    if (!nr) { return ''; }
    var raw = nr.keyRaw ? String(nr.keyRaw) : String(nr.key || '');
    var parts = raw.split(/\s+/);
    for (var i = parts.length - 1; i >= 0; i--) {
      if (parts[i]) { return parts[i]; }
    }
    return '';
  }

  // v1.3.32: visible text of the template's picked option (the select
  // harvest stores the option VALUE; the designation sanity check tries
  // the text too, so id-valued options still match by eye).
  function modmTplSelectPickedText(e) {
    if (!e || e.type !== 'select' || !e.options) { return ''; }
    var opts = e.options;
    if (Object.prototype.toString.call(opts) !== '[object Array]') { return ''; }
    var v = e.value;
    if (Object.prototype.toString.call(v) === '[object Array]') {
      v = v.length ? v[0] : '';
    }
    v = String(v === null || v === undefined ? '' : v);
    for (var i = 0; i < opts.length; i++) {
      if (opts[i] && String(opts[i].value) === v) {
        return String(opts[i].text || '');
      }
    }
    return '';
  }

  // v1.3.32: resolve a mapped target cell to a live select option —
  // hard-canon match of the cell against each option's text AND value
  // (both sides canonized, so '12' meets '12' whatever the shape).
  // Returns the option or null (the caller flags tier B manual then).
  function modmResolveSelectOption(opts, cell) {
    if (!opts || cell === null || cell === undefined) { return null; }
    var want = modmHardCanon(cell);
    if (!want) { return null; }
    for (var i = 0; i < opts.length; i++) {
      var o = opts[i] || {};
      if (modmHardCanon(o.text || '') === want ||
          modmHardCanon(o.value || '') === want) { return o; }
    }
    return null;
  }

  // v1.3.32: NAME fallback (items 1/7) — only when the mapped TARGET cell
  // is empty. The live mod NAME carries «NхM» («20х200»): the FIRST number
  // is the shank diameter, the SECOND the length. Returns the wanted
  // number as a string, or '' when the label wants neither («длин» ->
  // second, «диаметр» -> first) or the name holds no NхM pattern.
  function modmNameFallbackNums(label, nameVal) {
    var lab = modmNormLabel(label || '');
    var want = -1;
    if (lab.indexOf('диаметр') !== -1) { want = 0; }
    else if (lab.indexOf('длин') !== -1) { want = 1; }
    if (want < 0) { return ''; }
    var m = /(\d+(?:[.,]\d+)?)\s*[хxXХ×]\s*(\d+(?:[.,]\d+)?)/
      .exec(String(nameVal || ''));
    if (!m) { return ''; }
    return want === 0 ? m[1] : m[2];
  }

  // v1.3.40: plain sequential numbers of a value in appearance order
  // (comma and dot decimals both) — generalizes the v1.3.32 NхM idea to
  // names like 'СКП 1,0т 2м' (no multiplication sign): the FIRST number
  // is the load capacity, the SECOND the working length. Tokens come back
  // verbatim (own separators kept); no numbers -> []. Used ONLY for
  // UNMATCHED desc-table rows (mapped rows keep the column behavior),
  // and since v1.3.41 only as the legacy fallback when the NAME carries
  // no unit tokens at all (see modmNameUnitNums).
  function modmNameSeqNums(nameVal) {
    var m = String(nameVal === null || nameVal === undefined ? '' : nameVal)
      .match(/\d+(?:[.,]\d+)?/g);
    return m ? m : [];
  }

  // v1.3.41: unit-aware NAME reading (replaces the blind first/second
  // rule whenever the NAME carries units). Scans number tokens with the
  // unit glued or following: a number with «т» («0,63 т», «1,0т», «2т»,
  // «т.» with punctuation tolerated; Cyrillic or Latin) is the LOAD
  // capacity; a number with «м» («2 м», «2м»; Cyrillic or Latin) is the
  // working LENGTH — «мм» never counts as meters, and a length token
  // preceded by a diameter context («диаметр», «дк»/«dk», «ø»/«⌀», «ф»)
  // is skipped. Bare numbers without units (designation digits like
  // «УСК 1») are IGNORED for both slots. Returns { load, len, any }
  // (number strings verbatim, or null; any = at least one unit token
  // found). First unit hit wins per slot.
  function modmNameUnitNums(nameVal) {
    var out = { load: null, len: null, any: false };
    var s = String(nameVal === null || nameVal === undefined ? '' : nameVal);
    var re = /(\d+(?:[.,]\d+)?)\s*([A-Za-z\u0400-\u0451]*\.?)/g;
    var m;
    while ((m = re.exec(s))) {
      var num = m[1];
      var unit = String(m[2] || '').toLowerCase().replace(/\.+$/, '');
      if (!unit) { continue; } // bare designation digit, ignored
      if (unit === '\u0442' || unit === 't') { // т / T
        if (out.load === null) { out.load = num; out.any = true; }
      } else if (unit === '\u043c' || unit === 'm') { // м / M, never мм
        if (out.len !== null) { continue; }
        var pre = s.slice(Math.max(0, m.index - 14), m.index);
        if (/(\u0434\u0438\u0430\u043c\u0435\u0442\u0440|\u0434\u0438\u0430\u043c|ø|⌀)/i
            .test(pre)) { continue; }
        if (/(^|[^A-Za-z\u0400-\u0451])(\u0434\u043a|dk|\u0444)([^A-Za-z\u0400-\u0451]|$)/i
            .test(pre)) { continue; }
        out.len = num; out.any = true;
      }
      // any other unit (мм, см, шт, …) — not a load/length slot
    }
    return out;
  }

  // v1.3.41: standard-reference token of a template value cell
  // («8,1 (ГОСТ 7668-80)» -> «7668-80»): the FIRST \d{3,4}-\d{2}
  // occurrence, '' when the value cites none. Pins a template row to
  // the same-numbered parent sub-column (sling dk columns).
  function modmStdRefToken(cellVal) {
    var m = /(\d{3,4}-\d{2})/
      .exec(String(cellVal === null || cellVal === undefined ? '' : cellVal));
    return m ? m[1] : '';
  }

  // v1.3.41: leading-number agreement — the template value's FIRST
  // number vs the reference cell as plain numbers (modmNumValue both
  // sides, so '8,1 (ГОСТ 7668-80)' meets '8,1'). Backstop for
  // GOST-anchored rows whose full-cell valueScore stays 0.
  function modmLeadNumAgree(tplVal, refCell) {
    var m = /[+-]?\d+(?:[.,]\d+)?/
      .exec(String(tplVal === null || tplVal === undefined ? '' : tplVal));
    if (!m) { return false; }
    var na = modmNumValue(m[0]);
    var nb = modmNumValue(refCell);
    return na !== null && nb !== null && Math.abs(na - nb) < 1e-9;
  }

  // Tier note for a mapped row (user-visible, Russian).
  // v1.3.33: semantic hits carry the «по смыслу названия поля» tail.
  function modmTierNote(hit) {
    if (hit.rule === 'sem') {
      return 'колонка «' + hit.header + '» ' + MODM_SEMANTIC_NOTE_TAIL;
    }
    return hit.tier === 'A'
      ? 'значение из колонки «' + hit.header + '»'
      : 'похоже, значение из колонки «' + hit.header + '» — проверь';
  }

  // Force-manual flag with the ambiguity note (verbatim copy kept — the
  // reference value may be wrong for this mod, the owner picks by eye).
  function modmFlagAmbiguous(row) {
    if (!row || !row.item) { return; }
    row.item.needs_manual_review = true;
    row.item.confidence = 0;
    row.item.note = row.item.note
      ? (row.item.note + ' ' + MODM_AMBIGUOUS_NOTE)
      : MODM_AMBIGUOUS_NOTE;
  }

  // v1.3.32: variant characteristic fields — two mapping rules over
  // tpl.filled. Rule 1 (designation): an entry whose label hard-canon
  // holds «размерпластины» maps to the KEY column REGARDLESS of field
  // type (text AND select); the value is the last token of the row key
  // (modmDesigLastToken). Sanity: the reference row's last token vs the
  // template value (selects try the picked option text too) — agree ->
  // tier A, mismatch -> tier B. Rule 2 (generic, text/link/textarea only
  // — selects never map here): candidate columns are those where
  // modmValueScore(entry value, reference row cell) > 0 across ALL
  // columns; ONE candidate -> tier A even with zero label overlap
  // (v1.3.31 promotion — covers Длина/Диаметр with unique values);
  // several rank by label-overlap (modmHeaderScore of the entry label,
  // strongest signal), then uniqueness, then valueScore: a clear overlap
  // lead (best>second, best>0) -> tier A, else v1.3.33 semantic
  // disambiguation (modmSemanticColHit over MODM_SEMANTIC_COLRULES):
  // exactly one meaning-hit -> tier A with the semantic note, else
  // ambiguous (verbatim copy flagged manual by the caller). No candidate
  // -> unmapped (common
  // field, verbatim copy). The reference row is the stored anchor, else
  // the series row best agreeing with the generic entries' own values
  // (modmResolveTableRefRowByValues). Returns { byIdx, ambiguous, lines }
  // keyed by tpl.filled index; lines feeds the preview status line (one
  // per mapped entry, in fill order, with the rule name).
  function modmInferColumnMap(tpl, series) {
    var res = { byIdx: {}, ambiguous: {}, lines: [] };
    var filled = tpl ? tpl.filled : null;
    if (Object.prototype.toString.call(filled) !== '[object Array]' ||
        !filled.length) { return res; }
    if (!series || !series.sizes || !series.sizes.length) { return res; }
    var first = modmNormalizeRow(series.sizes[0]);
    if (!first) { return res; }
    var headers = [];
    for (var h in first.cells) {
      if (Object.prototype.hasOwnProperty.call(first.cells, h)) {
        headers.push(h);
      }
    }
    if (!headers.length) { return res; }
    var keyH = String(first.keyHeader || series.keyHeader || '');
    if (keyH && headers.indexOf(keyH) === -1) { keyH = ''; }
    var gen = [];
    var des = [];
    var i;
    for (i = 0; i < filled.length; i++) {
      var e = filled[i];
      if (!e || typeof e !== 'object' || !e.name) { continue; }
      if (modmIsTplEntryExcluded(e.name, e.label)) { continue; }
      var t = String(e.type || 'text');
      var labHard = modmHardCanon(e.label || '');
      // v1.3.32 rule 1: designation entries map by label alone, selects
      // included (generic inference below never sees them).
      if (labHard.indexOf('размерпластины') !== -1) {
        if (!keyH) { continue; }
        var dv = modmFilledMatchValue(e);
        var dt = (t === 'select') ? modmTplSelectPickedText(e) : '';
        if (!String(dv).trim() && !String(dt).trim()) { continue; }
        des.push({ idx: i, label: String(e.label || e.name),
                   labelHard: labHard, val: dv, valText: dt });
        continue;
      }
      if (t !== 'text' && t !== 'link' && t !== 'textarea') { continue; }
      var v = modmFilledMatchValue(e);
      if (!v.trim()) { continue; }
      gen.push({ idx: i, label: String(e.label || e.name),
                 labelHard: labHard, val: v });
    }
    if (!gen.length && !des.length) { return res; }
    var tplRows = [];
    for (i = 0; i < gen.length; i++) {
      tplRows.push({ labelHard: gen[i].labelHard, value: gen[i].val });
    }
    var refNr = modmResolveAnchorRow(series, tpl) ||
      modmResolveTableRefRowByValues(series, tplRows);
    if (!refNr && des.length) {
      // v1.3.32: legacy anchorless templates whose ONLY entries are
      // designation ones carry no value rows — resolve by the key's
      // last token instead (first series row whose token matches a
      // designation value). Generic inference is untouched.
      for (var di = 0; di < series.sizes.length && !refNr; di++) {
        var dnr = modmNormalizeRow(series.sizes[di]);
        if (!dnr) { continue; }
        var dtok = modmDesigLastToken(dnr);
        if (!dtok) { continue; }
        for (var dj = 0; dj < des.length; dj++) {
          if (modmValueScore(dtok, des[dj].val) > 0 ||
              (!!des[dj].valText &&
                modmValueScore(dtok, des[dj].valText) > 0)) {
            refNr = dnr;
            break;
          }
        }
      }
    }
    if (!refNr) { return res; }
    var refCells = (refNr && refNr.cells) || {};
    // v1.3.32 rule 1 first: designation entries take the KEY column.
    var refTok = modmDesigLastToken(refNr);
    for (i = 0; i < des.length; i++) {
      var d = des[i];
      var agree = !!refTok && (modmValueScore(refTok, d.val) > 0 ||
        (!!d.valText && modmValueScore(refTok, d.valText) > 0));
      var dtier = agree ? 'A' : 'B';
      res.byIdx[d.idx] = { header: keyH, tier: dtier, rule: 'desig' };
      res.lines.push(d.label + ' ← ' + MODM_DESIG_RULE_TEXT +
        ' (tier ' + dtier + ')');
    }
    if (!gen.length) { return res; }
    var model = modmDescColModel(headers);
    var cands = [];
    var ci, k;
    for (i = 0; i < gen.length; i++) {
      var list = [];
      for (ci = 0; ci < headers.length; ci++) {
        var rc = Object.prototype.hasOwnProperty.call(refCells, headers[ci])
          ? String(refCells[headers[ci]]) : '';
        var vs = modmValueScore(gen[i].val, rc);
        if (!vs) { continue; }
        var hs = modmHeaderScore(model.toks[ci], model.hard[ci],
                                 gen[i].labelHard, model.isDist);
        list.push({ col: ci, vs: vs, hs: hs, shared: 0 });
      }
      cands.push(list);
    }
    // Uniqueness: per candidate column, how many OTHER entries match it.
    for (i = 0; i < gen.length; i++) {
      for (k = 0; k < cands[i].length; k++) {
        var col = cands[i][k].col;
        var n = 0;
        for (var j = 0; j < gen.length; j++) {
          if (j === i) { continue; }
          for (var q = 0; q < cands[j].length; q++) {
            if (cands[j][q].col === col) { n++; break; }
          }
        }
        cands[i][k].shared = n;
      }
      cands[i].sort(function (a, b) {
        if (b.hs !== a.hs) { return b.hs - a.hs; }
        if (a.shared !== b.shared) { return a.shared - b.shared; }
        if (b.vs !== a.vs) { return b.vs - a.vs; }
        return a.col - b.col;
      });
    }
    for (i = 0; i < gen.length; i++) {
      var L = cands[i];
      if (!L.length) { continue; }
      if (L.length === 1) {
        // v1.3.32 promotion: globally unique in the reference row ->
        // tier A even with zero label overlap.
        res.byIdx[gen[i].idx] = { header: headers[L[0].col], tier: 'A',
                                  rule: 'col' };
        res.lines.push(gen[i].label + ' ← колонка «' + headers[L[0].col] +
          '» (tier A)');
      } else if (L[0].hs > 0 && L[0].hs > L[1].hs) {
        res.byIdx[gen[i].idx] = { header: headers[L[0].col], tier: 'A',
                                  rule: 'col' };
        res.lines.push(gen[i].label + ' ← колонка «' + headers[L[0].col] +
          '» (tier A)');
      } else {
        // v1.3.33: semantic disambiguation — the label's meaning picks
        // among the value-matching columns (exactly one hit -> tier A
        // with the semantic note; otherwise manual as before).
        var semCol = modmSemanticColHit(gen[i].labelHard, gen[i].val,
          headers, L, refCells);
        if (semCol >= 0) {
          res.byIdx[gen[i].idx] = { header: headers[semCol], tier: 'A',
                                    rule: 'sem' };
          res.lines.push(gen[i].label + ' ← колонка «' + headers[semCol] +
            '» ' + MODM_SEMANTIC_NOTE_TAIL + ' (tier A)');
        } else {
          res.ambiguous[gen[i].idx] = true;
        }
      }
    }
    return res;
  }

  // v1.3.32: variant characteristic fields — colMap = modmInferColumnMap
  // over tpl.filled (computed once per fill by modmBuildRows); targetNr is
  // the NORMALIZED target series row. A mapped text/textarea row proposes
  // the target row's raw cell verbatim (tier A pre-checked, tier B
  // manual); a designation hit proposes the target key's last token
  // instead of a column cell. A mapped link row proposes the target cell
  // as display text with no directory id (always manual — the id must be
  // picked by hand). A designation-mapped SELECT resolves the target
  // token to a live option by hard-canon (tier from the sanity check);
  // no option -> tier B manual «в списке нет значения». A mapped entry
  // whose target cell is EMPTY takes the number from the live mod NAME
  // «NхM» (tier A, «из названия»); no NхM pattern -> verbatim copy
  // flagged manual. An ambiguous entry keeps today's verbatim copy but is
  // flagged manual; other selects never map. The panel mapping report is
  // rebuilt here with the rule name per entry (the fallback source is
  // only known at build time) and overwrites colMap.lines.
  function modmBuildCopiedRows(tpl, targetNr, colMap) {
    var rows = [];
    var filled = tpl ? tpl.filled : null;
    if (Object.prototype.toString.call(filled) !== '[object Array]') {
      rows.tplFilledMissing = true;
      return rows; // pre-v1.3.20 template: nothing to copy
    }
    if (!filled.length) {
      rows.tplFilledEmpty = true;
      return rows;
    }
    // v1.3.32: panel mapping report rebuilt with the rule name per entry
    // (overwrites colMap.lines when non-empty — see the loop tail).
    var colMapLines31 = [];
    for (var i = 0; i < filled.length; i++) {
      var e = filled[i];
      if (!e || typeof e !== 'object' || !e.name) { continue; }
      if (modmIsTplEntryExcluded(e.name, e.label)) { continue; }
      // v1.3.32: mapping state for this entry. hit = { header, tier,
      // rule } ('col' for text/link/textarea, 'desig' for any type incl.
      // selects); amb = generic value matches several columns with no
      // overlap lead. A designation hit takes the last token of the
      // target row's key, not a column cell.
      var hit31 = (colMap && colMap.byIdx) ? colMap.byIdx[i] : null;
      var amb31 = !!((colMap && colMap.ambiguous) && colMap.ambiguous[i]);
      var cell31 = null;
      var cellEmpty31 = false;
      if (hit31) {
        if (!targetNr) { hit31 = null; }
        else if (hit31.rule === 'desig') {
          cell31 = modmDesigLastToken(targetNr);
          if (!cell31) { cellEmpty31 = true; }
        } else {
          cell31 = modmMappedCellText(targetNr, hit31.header);
          if (cell31 === null) { hit31 = null; }
          else if (!cell31) { cellEmpty31 = true; }
        }
      }
      var emptyNote31 = (hit31 && cellEmpty31)
        ? 'в строке размера колонка «' + hit31.header +
          '» пуста — подставлено значение образца, проверь' : '';
      // v1.3.32 NAME fallback (items 1/7): a mapped entry whose target
      // cell is empty takes the number from the live mod NAME «NхM»
      // (never overrides a non-empty cell — this branch only runs on
      // empty). No NхM pattern -> the empty note gains a name hint.
      var fbName31 = '';
      if (hit31 && cellEmpty31) {
        var liveName31 = '';
        try { liveName31 = modmCurrentName(); } catch (enm) {}
        fbName31 = modmNameFallbackNums(String(e.label || e.name),
                                        liveName31);
        if (!fbName31) {
          var labNorm31 = modmNormLabel(String(e.label || e.name));
          if (labNorm31.indexOf('диаметр') !== -1 ||
              labNorm31.indexOf('длин') !== -1) {
            emptyNote31 += ' (в названии размера «NхM» тоже нет)';
          }
        }
      }
      var fbUsed31 = !!fbName31;
      var tierNote31 = '';
      if (hit31) {
        if (hit31.rule === 'desig' && !cellEmpty31) {
          tierNote31 = hit31.tier === 'A'
            ? 'значение из кода обозначения (последний токен «' +
              cell31 + '»)'
            : 'код обозначения не сошёлся с образцом (образец «' +
              modmFilledMatchValue(e) + '», в строке «' + cell31 +
              '») — проверь';
        } else if (hit31.rule === 'desig') {
          tierNote31 = emptyNote31;
        } else if (fbUsed31) {
          tierNote31 = 'значение из названия';
        } else {
          tierNote31 = modmTierNote(hit31);
        }
      }
      // v1.3.32: panel mapping report with the rule name per entry
      // («колонка …», «код обозначения (последний токен)»,
      // «из названия»). The fallback source is only known here, so the
      // inference-time lines are replaced (in fill order, same order).
      if (hit31) {
        var ruleTxt31 = hit31.rule === 'desig' ? MODM_DESIG_RULE_TEXT
          : (fbUsed31 ? MODM_NAME_RULE_TEXT
            : (hit31.rule === 'sem'
              ? 'колонка «' + hit31.header + '» ' + MODM_SEMANTIC_NOTE_TAIL
              : 'колонка «' + hit31.header + '»'));
        colMapLines31.push(String(e.label || e.name) + ' ← ' + ruleTxt31 +
          ' (tier ' + (fbUsed31 ? 'A' : hit31.tier) + ')');
      }
      // v1.3.22: resolve by CANONICAL prop code — the stored name embeds
      // the reference element id and never matches this card verbatim.
      var canon = modmCanonFieldName(e.name);
      var els = modmCollectCanonElements(canon, e.label);
      var sel = null;
      var ta = null;
      var inp = null;
      for (var k = 0; k < els.length; k++) {
        var cand = els[k];
        var ctag = (cand.tagName || '').toLowerCase();
        if (ctag === 'select') { if (!sel) { sel = cand; } }
        else if (ctag === 'textarea') { if (!ta) { ta = cand; } }
        else if (ctag === 'input') {
          var ct = String(cand.type || 'text').toLowerCase();
          if (ct === 'hidden' || ct === 'checkbox' || ct === 'radio' ||
              ct === 'file' || ct === 'button' || ct === 'submit' ||
              ct === 'reset' || ct === 'image') { continue; }
          if (!inp) { inp = cand; }
        }
      }
      if (sel) {
        var curVals = modmSelectValues(sel);
        if (curVals.length > 0) { continue; } // already filled
        var liveLabel = rowLabel(sel) || String(e.label || e.name);
        var selName = sel.getAttribute('name') || e.name;
        var liveOpts = null;
        try { liveOpts = selectInfo(sel).options; } catch (ex) {}
        var itemOpts = (e.options &&
          Object.prototype.toString.call(e.options) === '[object Array]' &&
          e.options.length) ? e.options : (liveOpts || []);
        // v1.3.32: a designation-mapped select resolves the target token
        // to a live option by hard-canon (never writes a non-option
        // value — a miss stays manual and applySelect refuses honestly).
        var selHit32 = (hit31 && hit31.rule === 'desig' && !cellEmpty31)
          ? hit31 : null;
        if (selHit32) {
          var searchOpts32 = (liveOpts && liveOpts.length ? liveOpts : [])
            .concat(itemOpts || []);
          var foundOpt32 = modmResolveSelectOption(searchOpts32, cell31);
          if (foundOpt32) {
            var sval32 = String(foundOpt32.value);
            rows.push({
              missingEl: false,
              item: { field_id: selName, label: liveLabel,
                      value: (sel.multiple ? [sval32] : sval32),
                      options: itemOpts,
                      confidence: selHit32.tier === 'A' ? 1 : 0,
                      needs_manual_review: selHit32.tier !== 'A',
                      note: tierNote31 },
              snapField: { field_id: selName, label: liveLabel,
                           type: 'select',
                           value: (sel.multiple ? curVals : ''),
                           options: itemOpts }
            });
          } else {
            rows.push({
              missingEl: false,
              item: { field_id: selName, label: liveLabel,
                      value: (sel.multiple ? [String(cell31)]
                              : String(cell31)),
                      options: itemOpts,
                      confidence: 0, needs_manual_review: true,
                      note: 'в списке нет значения «' + cell31 +
                        '» — подберите вручную' },
              snapField: { field_id: selName, label: liveLabel,
                           type: 'select',
                           value: (sel.multiple ? curVals : ''),
                           options: itemOpts }
            });
          }
        } else {
          rows.push({
            missingEl: false,
            item: { field_id: selName, label: liveLabel,
                    value: e.value, options: itemOpts,
                    confidence: 1, needs_manual_review: false, note: '' },
            snapField: { field_id: selName, label: liveLabel, type: 'select',
                         value: (sel.multiple ? curVals : ''),
                         options: itemOpts }
          });
          // v1.3.31: selects never map generically — a verbatim copy
          // stays verbatim. (amb31 is only set for text/link/textarea
          // entries whose live element happens to be a select; flag
          // honestly, value unchanged.)
          if (amb31) { modmFlagAmbiguous(rows[rows.length - 1]); }
        }
      } else if (ta) {
        var curText = '';
        var taName = ta.getAttribute('name') || e.name;
        try { curText = snapshotTextareaValue(ta, taName) || ''; }
        catch (ex2) { curText = ta.value || ''; }
        if (String(curText).trim() !== '') { continue; } // already filled
        var taLabel = rowLabel(ta) || String(e.label || e.name);
        // v1.3.31: mapped textarea proposes the target row's cell verbatim
        // (tier A pre-checked, tier B manual); empty target cell falls back
        // to the verbatim copy, flagged manual.
        var taVal = String(e.value === null || e.value === undefined
          ? '' : e.value);
        var taConf = 1;
        var taManual = false;
        var taNote = '';
        if (hit31 && !cellEmpty31) {
          taVal = cell31;
          taConf = hit31.tier === 'A' ? 1 : 0;
          taManual = hit31.tier !== 'A';
          taNote = tierNote31;
        } else if (hit31 && cellEmpty31 && fbUsed31) {
          taVal = fbName31;
          taConf = 1;
          taManual = false;
          taNote = tierNote31;
        } else if (hit31 && cellEmpty31) {
          taConf = 0;
          taManual = true;
          taNote = emptyNote31;
        }
        rows.push({
          missingEl: false,
          item: { field_id: taName, label: taLabel,
                  value: taVal,
                  confidence: taConf, needs_manual_review: taManual,
                  note: taNote },
          snapField: { field_id: taName, label: taLabel, type: 'textarea',
                       value: '' }
        });
        if (amb31) { modmFlagAmbiguous(rows[rows.length - 1]); }
      } else if (inp) {
        var inpLabel = rowLabel(inp) || String(e.label || e.name);
        var inpName = inp.getAttribute('name') || e.name;
        var curRaw = String(inp.value || '').trim();
        if (String(e.type || 'text') === 'link') {
          // Link reference: filled = any id present ('0'/empty = empty).
          if (curRaw !== '' && curRaw !== '0') { continue; }
          var dispText = String(e.display || e.value || '');
          var linkId = (NUMERIC_ID_RE.test(String(e.value || '')) &&
            String(e.value) !== '0') ? String(e.value) : null;
          var linkOpts = [{ value: linkId || String(e.value || ''),
                            text: dispText }];
          // v1.3.31: a mapped link proposes the target cell as display
          // text with NO directory id — always manual (the id must be
          // picked by hand); empty target cell keeps the verbatim copy,
          // flagged manual.
          var linkConf = linkId ? 1 : 0;
          var linkManual = !linkId;
          var linkNote = linkId ? ''
            : 'нет id справочника — заполните вручную (значение: ' +
              dispText + ')';
          if (hit31 && !cellEmpty31) {
            dispText = cell31;
            linkId = null;
            linkOpts = [{ value: '', text: cell31 }];
            linkConf = 0;
            linkManual = true;
            linkNote = tierNote31 + ' — id справочника подберите вручную';
          } else if (hit31 && cellEmpty31 && fbUsed31) {
            dispText = fbName31;
            linkId = null;
            linkOpts = [{ value: '', text: fbName31 }];
            linkConf = 0;
            linkManual = true;
            linkNote = tierNote31 + ' — id справочника подберите вручную';
          } else if (hit31 && cellEmpty31) {
            linkConf = 0;
            linkManual = true;
            linkNote = linkNote ? (linkNote + ' ' + emptyNote31) : emptyNote31;
          }
          rows.push({
            missingEl: false,
            item: { field_id: inpName, label: inpLabel, value: [dispText],
                    value_id: linkId, valueIds: linkId ? [linkId] : [],
                    options: linkOpts,
                    confidence: linkConf,
                    needs_manual_review: linkManual,
                    note: linkNote },
            snapField: { field_id: inpName, label: inpLabel, type: 'text',
                         value: curRaw,
                         note: 'linked/search (popup "..." button sibling)',
                         display_value: elementLinkDisplayText(inp),
                         options: linkOpts }
          });
          if (amb31) { modmFlagAmbiguous(rows[rows.length - 1]); }
        } else {
          if (curRaw !== '') { continue; } // already filled
          // v1.3.31: mapped text proposes the target row's cell verbatim
          // (tier A pre-checked, tier B manual); empty target cell falls
          // back to the verbatim copy, flagged manual.
          var inpVal = String(e.value === null || e.value === undefined
            ? '' : e.value);
          var inpConf = 1;
          var inpManual = false;
          var inpNote = '';
          if (hit31 && !cellEmpty31) {
            inpVal = cell31;
            inpConf = hit31.tier === 'A' ? 1 : 0;
            inpManual = hit31.tier !== 'A';
            inpNote = tierNote31;
          } else if (hit31 && cellEmpty31 && fbUsed31) {
            inpVal = fbName31;
            inpConf = 1;
            inpManual = false;
            inpNote = tierNote31;
          } else if (hit31 && cellEmpty31) {
            inpConf = 0;
            inpManual = true;
            inpNote = emptyNote31;
          }
          rows.push({
            missingEl: false,
            item: { field_id: inpName, label: inpLabel,
                    value: inpVal,
                    confidence: inpConf, needs_manual_review: inpManual,
                    note: inpNote },
            snapField: { field_id: inpName, label: inpLabel, type: 'text',
                         value: curRaw }
          });
          if (amb31) { modmFlagAmbiguous(rows[rows.length - 1]); }
        }
      } else {
        // v1.3.22: canonical code matched nowhere on this card —
        // honest manual row, never blocking.
        var missLabel = String(e.label || e.name);
        var missVal = Object.prototype.toString.call(e.value) === '[object Array]'
          ? e.value.join(', ') : String(e.value === null ||
            e.value === undefined ? '' : e.value);
        // v1.3.31: a mapped entry proposes the target cell even when the
        // field is missing (the value is honest, the row stays manual).
        var missNote = 'поле не найдено на этой карточке';
        if (hit31 && !cellEmpty31) {
          missVal = cell31;
          missNote += ' (' + tierNote31 + ')';
        } else if (hit31 && cellEmpty31 && fbUsed31) {
          missVal = fbName31;
          missNote += ' (' + tierNote31 + ')';
        } else if (hit31 && cellEmpty31) {
          missNote += ' (' + emptyNote31 + ')';
        }
        rows.push({
          missingEl: true,
          item: { field_id: e.name, label: missLabel, value: missVal,
                  confidence: 0, needs_manual_review: true,
                  note: missNote },
          snapField: { field_id: e.name, label: missLabel,
                       type: String(e.type || 'text'), value: '',
                       options: e.options || null }
        });
        if (amb31) { modmFlagAmbiguous(rows[rows.length - 1]); }
      }
    }
    // v1.3.32: replace the inference-time mapping report with the
    // build-time one (rule names; the fallback source is only known
    // here). Empty only when no entry mapped (target row missing etc.) —
    // then the inference lines stay.
    if (colMapLines31.length && colMap) { colMap.lines = colMapLines31; }
    return rows;
  }

  // v1.3.9: '{INCH}' is swapped for the chosen row's inch (canonical
  // ASCII double-quote); a dash/empty/absent row inch drops the token with
  // one adjacent space, so no double/stray space remains (the collapse
  // below handles the rest). '{SIZE}' logic unchanged. Templates stored
  // pre-1.3.9 carry no '{INCH}' — their literal inch passes through
  // untouched (unchanged behavior, honest). The template keeps the
  // original size suffix verbatim; NBSP chars stay verbatim,
  // only ASCII double spaces and '&nbsp;' repeats collapse at the seam.
  // v1.3.16: generic {…} tokens — any token whose … matches
  // (normalized) one of the row's header texts resolves to that column's
  // value. Unresolvable tokens stay literal and land in .unresolved (no
  // silent garbage). Returns { text, unresolved }.
  function modmBuildName(nameTemplate, sizeD, inchRaw, optRow) {
    var out = String(nameTemplate).split('{SIZE}')
      .join(String(sizeD === null || sizeD === undefined ? '' : sizeD));
    if (out.indexOf('{INCH}') !== -1) {
      var inchCanon = modmCanonQuote(inchRaw).trim();
      if (inchCanon && inchCanon !== '-') {
        out = out.split('{INCH}').join(inchCanon);
      } else {
        out = out.split(' {INCH}').join('');
        out = out.split('{INCH} ').join('');
        out = out.split('{INCH}').join('');
      }
    }
    var unresolved = [];
    if (optRow && optRow.cells && typeof optRow.cells === 'object') {
      out = out.replace(/\{([^{}]+)\}/g, function (m, tok) {
        var nt = modmNormKey(tok);
        if (!nt) { return m; }
        for (var h in optRow.cells) {
          if (!Object.prototype.hasOwnProperty.call(optRow.cells, h)) { continue; }
          if (modmNormKey(h) === nt) {
            var v = optRow.cells[h];
            return String(v === null || v === undefined ? '' : v);
          }
        }
        if (unresolved.indexOf(tok) === -1) { unresolved.push(tok); }
        return m;
      });
    } else {
      var left = out.match(/\{([^{}]+)\}/g) || [];
      for (var li = 0; li < left.length; li++) {
        var tok2 = left[li].slice(1, -1);
        if (unresolved.indexOf(tok2) === -1) { unresolved.push(tok2); }
      }
    }
    out = out.replace(/ {2,}/g, ' ');
    out = out.replace(/(&nbsp;){2,}/g, '&nbsp;');
    return { text: out.replace(/^\s+|\s+$/g, ''), unresolved: unresolved };
  }

  function modmBuildRows(st, row, autoVia) {
    var rows = [];
    // v1.3.16: normalized row — legacy named-field memories flow through
    // modmNormalizeRow, so every consumer below is column-agnostic.
    var nr = modmNormalizeRow(row) ||
      { key: '', cells: {}, keyLike: false, keyRaw: null, keyHeader: '' };
    // v1.3.46: anchor-equality guard — the picked row IS the stored
    // template anchor while this card's article differs from the template
    // card's: the table would silently keep the template's values.
    var anchorStuck46 = false;
    try {
      var anchorNr46 = modmResolveAnchorRow(st.series, st.tpl);
      if (anchorNr46 && modmCanonCode(anchorNr46.key || '') &&
          modmCanonCode(anchorNr46.key || '') === modmCanonCode(nr.key || '')) {
        var tgtArt46 = '';
        try {
          var p104t46 = modmPropInput(MODM_FIELDS.ARTICLE, 'text');
          tgtArt46 = p104t46 ? String(p104t46.value || '').trim() : '';
        } catch (eA46) { tgtArt46 = ''; }
        if (!tgtArt46) {
          try { tgtArt46 = modmFindArticleByLabel() || ''; }
          catch (eB46) { tgtArt46 = ''; }
        }
        var tplArt46 = st.tpl && st.tpl.cardArticle ? String(st.tpl.cardArticle) : '';
        if (tgtArt46 && tplArt46 &&
            modmNormArticle(tgtArt46) !== modmNormArticle(tplArt46)) {
          anchorStuck46 = true;
        }
      }
    } catch (e46) { anchorStuck46 = false; }
    var sizeInfo = modmRowSizeValue(nr);
    var sizeRaw = String(sizeInfo.value || '');
    var built = modmBuildDesc(st.tpl, nr, st.series);
    var newDesc = built && built.html ? built.html : null;
    var sizeSwapFailed = !built || !built.sizeSwapped;
    // v1.3.8: fill-time sizeD normalization — pre-1.3.7 series records
    // ('25 - 32' style) flow raw from localStorage; normalize at the point
    // of use so legacy memories stay safe without re-harvest. The stored
    // record itself is NOT rewritten here.
    var sizeD = modmNormSizeD(sizeRaw);
    // v1.3.19: PROP[104]/PROP[798]/PROP[802] are never offered here
    // (104: hard owner rule — always by hand; 798/802: legacy). No
    // articul/size/flag rows; NAME is next. sizeNote still feeds the
    // DETAIL_TEXT row note below.
    var sizeNote = sizeInfo.from
      ? ('из колонки «' + sizeInfo.from + '»')
      : 'колонки «размер» нет — взят ключ';
    // v1.3.6: NAME from the harvested template (size substitution). The row
    // carries lockExempt — NAME is LOCKED for the pipeline path, but the
    // mod-master fill is an explicit owner-scope action, so the lock gate is
    // skipped for this row only (threaded through modmApplyOneField ->
    // applyOneField); the write itself rides the existing applyText path
    // (applyTextControl: setNativeValue + read-back). Pre-checked only when
    // the current NAME differs from the generated one («уже правильное»
    // otherwise, via the alreadyFilled rule below). Pre-1.3.6 memory has no
    // nameTemplate key: no row, honest flag for the renderer instead.
    var nameTpl = st && st.tpl ? st.tpl.nameTemplate : null;
    // v1.3.16: a template with any {…} token (not just {SIZE}) fills —
    // column tokens like {Обозначение по каталогу} count.
    var hasNameTpl = (typeof nameTpl === 'string') &&
      (nameTpl.indexOf('{SIZE}') !== -1 || /\{[^{}]+\}/.test(nameTpl));
    // v1.3.25: the owner writes mod NAMES herself — a non-empty live NAME
    // is never touched: no NAME row at all (rows.nameFilledSkipped feeds
    // the «имя уже заполнено» summary line in modmRenderRows). Empty →
    // the template-name row as before.
    var liveNameNow = '';
    try { liveNameNow = modmCurrentName(); } catch (eName) { liveNameNow = ''; }
    if (String(liveNameNow || '').trim() !== '') {
      rows.nameFilledSkipped = true;
    } else if (hasNameTpl) {
      // v1.3.16: {SIZE} = size-column value (or key fallback); {INCH} =
      // legacy inch column; any other {Header} resolves against the row's
      // own columns. Unresolvable tokens stay literal + flag attention.
      var builtName = modmBuildName(nameTpl, sizeD, modmRowInchValue(nr), nr);
      var genName = builtName.text;
      var tokenNote = '';
      if (builtName.unresolved.length) {
        tokenNote = 'в шаблоне есть подстановки без колонки: ' +
          builtName.unresolved.map(function (x) { return '{' + x + '}'; }).join(', ') +
          ' — проверьте вручную';
      }
      // v1.3.7: articul substitution — the template NAME carries the
      // TEMPLATE card's own articul (tpl.cardArticle, read from PROP[104]
      // at harvest); the generated NAME must carry the CHOSEN row's
      // key instead (code-like keys only). Exact \b-bounded token replace
      // only (longer digit runs untouched). Absent tpl.cardArticle or row
      // key → NAME left as-is + honest note (no silent wrong number).
      var tplArticle = st && st.tpl && st.tpl.cardArticle
        ? String(st.tpl.cardArticle) : '';
      var rowArticle = (nr.keyLike && nr.key) ? String(nr.key) : '';
      var articulNote = '';
      if (tplArticle && MODM_ARTICLE_RE.test(tplArticle) &&
          rowArticle && MODM_ARTICLE_RE.test(rowArticle)) {
        try {
          var artRe = new RegExp('\\b' + modmEscapeRegExp(tplArticle) + '\\b', 'g');
          genName = genName.replace(artRe, rowArticle);
        } catch (e) { /* NAME stays as built */ }
      } else if (!tplArticle) {
        articulNote = 'артикул шаблона не записан (поле артикула было пусто) — ' +
          'артикул в названии проверьте вручную';
      } else {
        articulNote = 'у выбранного размера нет артикула — ' +
          'артикул в названии проверьте вручную';
      }
      var curName = modmCurrentName();
      var nameEl = null;
      try {
        nameEl = document.querySelector('input[name="NAME"]');
        if (nameEl && isTemplateNode(nameEl)) { nameEl = null; }
      } catch (e) { nameEl = null; }
      var nameOk = !!nameEl && (curName === genName);
      var nameNote = !nameEl ? 'строка NAME не найдена в форме'
        : (nameOk ? 'уже правильное' : '');
      if (articulNote) {
        nameNote = nameNote ? (nameNote + ' ' + articulNote) : articulNote;
      }
      if (tokenNote) {
        nameNote = nameNote ? (nameNote + ' ' + tokenNote) : tokenNote;
      }
      var nameNeedsManual = !nameEl || !!builtName.unresolved.length;
      rows.push({
        lockExempt: true,
        alreadyFilled: nameOk,
        missingEl: !nameEl,
        item: { field_id: 'NAME',
                label: 'Название (NAME)', value: genName,
                confidence: nameNeedsManual ? 0 : 1,
                needs_manual_review: nameNeedsManual,
                note: nameNote },
        snapField: { field_id: 'NAME',
                     label: 'Название (NAME)', type: 'text',
                     value: curName }
      });
    } else {
      rows.nameMissing = true;
    }
    // DETAIL_TEXT via the desc writer (editor path first, field fallback).
    var curDescLen = 0;
    try {
      var curTa = modmDetailTextarea();
      // v1.3.23: editor-aware read — in visual mode the textarea is
      // hidden/stale, the live content sits in the BXHtmlEditor instance.
      curDescLen = curTa
        ? String(snapshotTextareaValue(curTa, 'DETAIL_TEXT') || '').length : 0;
    } catch (e) {}
    // v1.3.23: an unverified first-paragraph size swap no longer drops the
    // description — the built HTML (per-column table update already works)
    // stays in the preview with an amber note. The row stays
    // UNCHECKED (existing unchecked-for-manual convention): the value is
    // visible in the preview, the owner checks it herself after fixing the
    // size by eye. v1.3.24: the note names the found span when one matched
    // («размер в описании замените вручную: было …, стало …»), otherwise
    // it says plainly what to write in («впишите размер <…> …»).
    // v1.3.26: the description table updates in place only — when the
    // template carries a table but ZERO of its rows matched a parent
    // column, the values would silently stay at the reference's numbers,
    // so the row goes to manual review with an amber note (no-drop: the
    // description itself is still proposed). No table at all
    // (tableRows === 0) is not a failure — there is nothing to update.
    var tableRows = built && built.tableRows ? built.tableRows : 0;
    var tableColsMatched = built && built.tableMatched ? built.tableMatched : 0;
    var tableNoMatch = !!newDesc && tableRows > 0 && tableColsMatched === 0;
    var descNeedsManual = !newDesc || sizeSwapFailed || tableNoMatch;
    // v1.3.46: anchor-equality guard — the picked row is the template's
    // own row but this card carries another article: force manual review
    // (the values would silently stay the template's). Auto-resolution
    // provenance rides the note when the fill ran on the resolved row.
    var autoNote46 = '';
    if (autoVia) {
      var autoHow46 = autoVia === 'article' ? 'по артикулу'
        : autoVia === 'article_col' ? 'по артикулу в таблице'
        : autoVia === 'name' ? 'по названию'
        : autoVia === 'numeric' ? 'по числу в названии'
        : autoVia === 'dims' ? 'по размерам в названии' : 'автоматически';
      autoNote46 = 'строка подставлена автоматически (' + autoHow46 + ') — проверьте размер; ';
    }
    if (anchorStuck46) {
      descNeedsManual = true;
    }
    var swapOld = built && built.sizeOldRaw ? String(built.sizeOldRaw) : '';
    var swapNew = built && built.sizeNewRaw ? String(built.sizeNewRaw) : '';
    var swapFound = !!(built && built.sizeMatched);
    // v1.3.25: total fail prefers the name-based hint — she already wrote
    // the size into this mod's NAME, so the note points there.
    var swapNameHint = built && built.nameHint ? String(built.nameHint) : '';
    var swapNote = !newDesc ? 'не удалось построить описание'
      : sizeSwapFailed
        ? (swapFound
            ? 'размер в описании замените вручную: было ' +
              (swapOld || '—') + ', стало ' + (swapNew || '—')
            : (swapNameHint
                ? 'впишите размер ' + swapNameHint + ' из названия этой модификации в описании вручную'
                : (swapNew
                    ? 'впишите размер ' + swapNew + ' в описании вручную'
                    : 'размер в описании замените вручную: было —, стало —')))
        : 'описание по шаблону, размер ' + sizeRaw + ' ' + sizeNote;
    // v1.3.26: fully-unmatched table keeps the description but forces
    // manual review — the values are still the reference's numbers.
    if (tableNoMatch) {
      swapNote += (swapNote ? ' ' : '') +
        'колонки таблицы описания не совпали с таблицей родителя — обновите таблицу вручную';
    }
    if (autoNote46) { swapNote = autoNote46 + swapNote; }
    if (anchorStuck46) {
      swapNote += (swapNote ? ' ' : '') +
        'выбранная строка совпадает со строкой шаблона, а артикул этой карточки другой — ' +
        'значения таблицы остались от шаблона; проверьте выбор размера';
    }
    rows.push({
      sizeSwapFailed: sizeSwapFailed,
      missingEl: !newDesc,
      item: { field_id: 'DETAIL_TEXT', label: 'Описание (DETAIL_TEXT)',
              value: newDesc || '', confidence: newDesc && !descNeedsManual ? 1 : 0,
              needs_manual_review: descNeedsManual,
              note: swapNote },
      snapField: { field_id: 'DETAIL_TEXT', label: 'Описание (DETAIL_TEXT)',
                   type: 'textarea',
                   value: curDescLen ? '(заполнено, ' + curDescLen + ' симв.)' : '' }
    });
    // v1.3.20: copied-from-reference rows join the plan — one per
    // tpl.filled entry whose field is empty on this card (pre-checked);
    // filled mod fields, excluded/locked fields produce no row at all.
    // Old templates (no tpl.filled) flag rows.tplFilledMissing instead.
    // v1.3.31: column inference runs ONCE per fill (not per entry) —
    // variant characteristic fields take the target row's cell.
    var colMap31 = modmInferColumnMap(st.tpl, st.series);
    var copiedRows = modmBuildCopiedRows(st.tpl, nr, colMap31);
    if (colMap31.lines.length) {
      rows.tableMappedLines = colMap31.lines;
    }
    for (var c = 0; c < copiedRows.length; c++) {
      rows.push(copiedRows[c]);
    }
    if (copiedRows.tplFilledMissing) { rows.tplFilledMissing = true; }
    if (copiedRows.tplFilledEmpty) { rows.tplFilledEmpty = true; }
    // Checkbox defaults: checked unless manual review is required.
    for (var k = 0; k < rows.length; k++) {
      rows[k].checked = !rows[k].item.needs_manual_review &&
        coerceConfidence(rows[k].item.confidence) >= FILL_CONFIDENCE_THRESHOLD;
      if (rows[k].alreadyFilled) { rows[k].checked = false; }
      rows[k].label = rows[k].item.label;
      rows[k].conf = coerceConfidence(rows[k].item.confidence);
    }
    return rows;
  }

  function modmRenderRows(rows, cardId, row) {
    var box = document.getElementById('bcf5-rows');
    if (!box) { return; }
    // v1.3.6 guard: pre-1.3.6 memory carries no nameTemplate — no NAME fill
    // row was built (see modmBuildRows); say so honestly instead.
    var NAME_MISSING_NOTE = 'название: в шаблоне нет настроенного названия — ' +
      'перезапишите „Запомнить шаблон“.';
    // v1.3.25: NAME already filled — not an error, just an honest line.
    var NAME_FILLED_NOTE = 'имя уже заполнено — название не переписывается.';
    // v1.3.20 guard: pre-1.3.20 templates carry no tpl.filled — no
    // copied-from-reference rows were built; say so honestly instead.
    var TPL_NOFILLED_NOTE = 'в шаблоне нет запомненных полей образца — ' +
      'перезапомните шаблон на готовой модификации.';
    var TPL_EMPTY_NOTE = 'на образце не было других заполненных полей — ' +
      'копируются только название и описание.';
    var html = '';
    for (var r = 0; r < rows.length; r++) {
      var it = rows[r].item;
      var curRaw = rows[r].snapField ? rows[r].snapField.value : '(нет в снимке)';
      var review = it.needs_manual_review
        ? '<span class="bcf5-badge bcf5-review">ручная проверка</span>' : '';
      // v1.3.16: normalized display size (size column or key).
      var dispNr = modmNormalizeRow(row) || { key: '', cells: {} };
      var dispSize = String(modmRowSizeValue(dispNr).value || '');
      var proposed = (it.field_id === 'DETAIL_TEXT')
        ? '(HTML по шаблону, размер ' + dispSize + ', ' +
          String(it.value || '').length + ' симв.)'
        : fmtProposed(it, rows[r].snapField);
      html += '<div class="bcf5-row' +
        (it.needs_manual_review ? ' needs-manual' : '') +
        '" data-fid="' + escHtml(it.field_id) + '">' +
        '<label><input type="checkbox" class="bcf5-check"' +
        (rows[r].checked ? ' checked' : '') + '> ' +
        '<span class="bcf5-lab">' + escHtml(rows[r].label) + '</span></label>' +
        '<span class="bcf5-fid">' + escHtml(it.field_id) + '</span>' +
        '<span class="bcf5-badge">ММ</span>' +
        '<span class="bcf5-conf" title="уверенность предложения">' +
        escHtml(String(rows[r].conf)) + '</span>' + review +
        '<div class="bcf5-cur"><span class="bcf5-cap">Текущее значение → </span>' +
        '<span title="' + escHtml(fmtVal(curRaw)) + '">' +
        escHtml(shortVal(curRaw, 220)) + '</span></div>' +
        '<div class="bcf5-prop"><span class="bcf5-cap">Предложенное → </span>' +
        '<span title="' + escHtml(proposed) + '">' +
        escHtml(shortVal(proposed, 400)) + '</span></div>' +
        (it.note ? '<div class="bcf5-note">' + escHtml(it.note) + '</div>' : '') +
        '<div class="bcf5-apply"><span class="bcf5-stat"></span></div>' +
        '</div>';
    }
    if (rows.nameMissing) {
      html += '<div class="bcf5-row needs-manual">' +
        '<span class="bcf5-badge bcf5-review">ручная проверка</span> ' +
        '<span class="bcf5-note">' + escHtml(NAME_MISSING_NOTE) + '</span></div>';
    }
    if (rows.nameFilledSkipped) {
      html += '<div class="bcf5-row">' +
        '<span class="bcf5-note">' + escHtml(NAME_FILLED_NOTE) + '</span></div>';
    }
    if (rows.tplFilledMissing) {
      html += '<div class="bcf5-row needs-manual">' +
        '<span class="bcf5-badge bcf5-review">ручная проверка</span> ' +
        '<span class="bcf5-note">' + escHtml(TPL_NOFILLED_NOTE) + '</span></div>';
    }
    if (rows.tplFilledEmpty) {
      html += '<div class="bcf5-row needs-manual">' +
        '<span class="bcf5-note">' + escHtml(TPL_EMPTY_NOTE) + '</span></div>';
    }
    box.innerHTML = html;
    box.__bcf5rows = rows;
    box.__bcf5card = cardId;
    box.__bcf5cat = 'mod-master';
    var btn = document.getElementById('bcf5-apply');
    if (btn) {
      btn.disabled = false;
      btn.onclick = function () { modmApplyChecked(); };
    }
    // v1.3.6: NAME left the manual list (it is auto-filled when the template
    // carries it); the re-harvest note joins the status when it does not.
    // v1.3.19: articul is always manual (never in the fill plan); key
    // wording follows the row (артикул/ключ) for the head line only.
    var statNr = modmNormalizeRow(row) || { key: '', cells: {} };
    var statSize = String(modmRowSizeValue(statNr).value || '');
    var statKeyWord = statNr.keyLike ? 'артикул' : 'ключ';
    var statusText = 'Модификация ' + statSize + ' (' + statKeyWord + ' ' +
      modmArticleDisplay(row) + '): отметьте нужные и нажмите «Применить отмеченные». ' +
      'Артикул и остальные привязки (родитель и др.) — вручную. ' +
      'Поля с образца подставляются только в пустые поля. ' +
      'Скрипт никогда не нажимает «Сохранить».';
    // v1.3.31: mapped variant characteristics in the panel info line —
    // one per mapped entry (fill order), first 5 + '…'.
    if (rows.tableMappedLines && rows.tableMappedLines.length) {
      var shownMap = rows.tableMappedLines.slice(0, 5).join('; ');
      if (rows.tableMappedLines.length > 5) { shownMap += '; …'; }
      statusText += ' Характеристики из таблицы: ' + shownMap + '.';
    }
    if (rows.nameMissing) {
      statusText += ' ' + NAME_MISSING_NOTE;
    }
    if (rows.nameFilledSkipped) {
      statusText += ' ' + NAME_FILLED_NOTE;
    }
    if (rows.tplFilledMissing) {
      statusText += ' ' + TPL_NOFILLED_NOTE;
    }
    if (rows.tplFilledEmpty) {
      statusText += ' ' + TPL_EMPTY_NOTE;
    }
    overlayStatus(statusText, false);
    log('mod-master: preview rendered for key ' + modmArticleDisplay(row) +
      ' (keyLike ' + (!!statNr.keyLike) + ')');
  }

  // v1.3.23: DETAIL_TEXT writer with a text-mode fallback. The shared
  // applyRichText already covers source mode (editor not owning the field
  // -> native textarea write), but a broken/never-inited editor in VISUAL
  // mode used to end in needs_manual without ever trying the field
  // itself. First attempt rides the existing editor-aware path; only when
  // it does NOT report ok do we write the built HTML straight into the
  // DETAIL_TEXT textarea (native setter + input/change, bubbles) and
  // verify by reading it back editor-aware. Only BOTH paths failing
  // reports fail/manual. The DETAIL_TEXT_TYPE radio is never touched
  // (content type stays whatever the card has). v1.3.36: the direct
  // write + verify live in the shared richTextareaFallback core above
  // (bridge and mod-master paths funnel through it); behavior and
  // messages here are unchanged.
  function modmApplyDescTextarea(html, done) {
    var ta = null;
    try { ta = modmDetailTextarea(); } catch (e) {}
    if (!ta) {
      done({ status: 'fail',
             message: 'поле DETAIL_TEXT не найдено в форме — заполните вручную' });
      return;
    }
    // Write + editor-aware verify live in the shared richTextareaFallback
    // core (same messages); only the not-found case above keeps the
    // mod-master wording.
    richTextareaFallback('DETAIL_TEXT', html, done);
  }

  function modmApplyDesc(row, done) {
    var html = String(row.item && row.item.value || '');
    if (!html.trim()) {
      done({ status: 'fail', message: 'пустое значение' });
      return;
    }
    var owned = false;
    try { owned = isEditorOwned('DETAIL_TEXT'); } catch (e) {}
    if (!owned) {
      // Source mode (or no editor at all): straight to the field.
      modmApplyDescTextarea(html, done);
      return;
    }
    applyRichText('DETAIL_TEXT', html, function (res) {
      if (res && res.status === 'ok') { done(res); return; }
      // Visual mode but the editor would not take it - last resort is the
      // field itself; the save may still prefer the editor content, so a
      // verified direct write reports needs_manual, not ok.
      modmApplyDescTextarea(html, function (res2) {
        if (res2 && res2.status === 'ok') {
          done({ status: 'needs_manual',
                 message: 'редактор недоступен, записано напрямую в поле — проверьте визуально перед сохранением' });
          return;
        }
        done(res2 || res);
      });
    });
  }

  function modmApplyOneField(row, done) {
    if (row.missingEl) {
      done({ status: 'manual',
             message: 'строка не найдена в форме — заполните вручную' });
      return;
    }
    // v1.3.23: no size-swap block here anymore — a swap-failed description
    // is still built (amber было/стало note, unchecked by default); when the owner
    // checks it, it applies through the desc writer below.
    if (row.item && row.item.field_id === 'DETAIL_TEXT') {
      modmApplyDesc(row, done);
      return;
    }
    // Shared writers (text / checkbox / rich-text) with their read-back
    // verdicts. row.lockExempt currently has one producer (the NAME row);
    // the pipeline path never sets it.
    applyOneField(row, done);
  }

  function modmApplyChecked() {
    var box = document.getElementById('bcf5-rows');
    if (!box || !box.__bcf5rows) { return; }
    var rows = box.__bcf5rows;
    var checks = box.querySelectorAll('.bcf5-check');
    var queue = [];
    for (var i = 0; i < rows.length && i < checks.length; i++) {
      if (checks[i].checked && !rows[i].done) { queue.push(i); }
    }
    if (!queue.length) {
      overlayStatus('Ничего не отмечено (или всё уже применено).', true);
      return;
    }
    var btn = document.getElementById('bcf5-apply');
    if (btn) { btn.disabled = true; }
    overlayStatus('Применение: 0/' + queue.length + '…', false);
    var pos = 0;
    function next() {
      if (pos >= queue.length) {
        if (btn) { btn.disabled = false; }
        overlayStatus('Готово: применено ' + pos + ' полей. ' +
          'Проверьте значения в форме, затем либо уйдите БЕЗ сохранения ' +
          '(черновой прогон), либо сохраните сами.', false);
        return;
      }
      var idx = queue[pos];
      var row = rows[idx];
      modmApplyOneField(row, function (res) {
        row.done = true;
        row.result = res;
        var rowEl = box.querySelector(
          '[data-fid="' + cssEscape(row.item.field_id) + '"]');
        if (rowEl) {
          var stat = rowEl.querySelector('.bcf5-stat');
          if (stat) {
            stat.textContent = res.message;
            stat.className = 'bcf5-stat ' +
              (res.status === 'ok' ? 'ok'
                : (res.status === 'needs_manual' || res.status === 'manual')
                  ? 'manual' : 'fail');
          }
          rowEl.className += res.status === 'ok' ? ' applied-ok'
            : (res.status === 'needs_manual' || res.status === 'manual')
              ? ' applied-manual' : ' applied-fail';
          var chk = rowEl.querySelector('.bcf5-check');
          if (chk) { chk.disabled = true; }
        }
        if (res.status === 'ok') {
          unsavedApplied = true;
          markLiveField(row.item.field_id, 'ok');
        } else if (res.status === 'needs_manual' || res.status === 'manual') {
          markLiveField(row.item.field_id, 'manual');
        } else {
          markLiveField(row.item.field_id, 'fail');
        }
        pos++;
        overlayStatus('Применение: ' + pos + '/' + queue.length + '…', false);
        log('mod-master apply ' + row.item.field_id + ': ' + res.status +
          ' — ' + res.message);
        next();
      });
    }
    next();
  }

  function main() {
    registerMenuCommand();
    ensureModMasterUI();
    ensureOwnerRefBar();
    var access = checkAccess();
    if (!access.ok) { return; }
    ensureLauncher();
    if (access.mode === 'test') {
      log('test mode (local file): allowlist check bypassed.');
    }
    var snap = snapshot();
    // Exposed for test-mode verification (read-only handle, no DOM impact).
    // Tampermonkey runs in a sandboxed context, so plain window.* is not
    // visible from the page console: publish via unsafeWindow and keep a
    // durable copy in localStorage (browser storage only, the card is untouched).
    try { window.__bitrixCardSnapshot = snap; } catch (e) {}
    try {
      if (typeof unsafeWindow !== 'undefined' && unsafeWindow) {
        unsafeWindow.__bitrixCardSnapshot = snap;
      }
    } catch (e) {}
    try {
      window.localStorage.setItem('bitrix-card-fill:last-snapshot', JSON.stringify(snap));
    } catch (e) { /* storage may be unavailable in some contexts — stay silent */ }
    log('card_snapshot ' + JSON.stringify(snap, null, 2));
    log('snapshot done: ' + snap.fields.length + ' fields, card_id=' + snap.card_id + ', iblock_id=' + snap.iblock_id);
  }

  main();
})();

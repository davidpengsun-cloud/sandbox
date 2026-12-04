import { classificationLabel, placeholderRule, qualityRules, useCaseEntries } from "./catalogue-record.js";

// Text is lowercased first, so a timestamp's T and Z match as t and z;
// a date or timestamp, with its offset, is one token.
const numbers = (text) => text.toLowerCase().match(/\d{4}-\d{2}-\d{2}(?:t[\d:.]+(?:z|[+-]\d{2}:?\d{2})?)?|[-+]?\d+(?:[.,]\d+)*(?:%|[eE][-+]?\d+)?|\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion|trillion)\b/g) || [];
export const hasUncataloguedNumber = (text, catalogueText) => {
  const known = new Set(numbers(catalogueText));
  return numbers(text).some((number) => !known.has(number));
};

// The agent's prompt holds at most this many assets and this many characters of
// their context: the best-matching first, an asset that would overrun skipped.
export const agentBudget = { assets: 8, characters: 60000 };

const notRecorded = "not recorded";
const recorded = (value) => typeof value === "number" && Number.isFinite(value) ? String(value) : typeof value === "string" && value.trim() ? value.trim() : notRecorded;
const listed = (values) => values.length ? values.join(", ") : "none recorded";
function ruleText(rule) {
  const parts = [`Quality rule: ${recorded(rule.rule)}`];
  if (typeof rule.description === "string" && rule.description.trim()) parts.push(`Description: ${rule.description.trim()}`);
  if (typeof rule.rule_type === "string" && rule.rule_type.trim()) parts.push(`Type: ${rule.rule_type.trim()}`);
  if (typeof rule.dimension === "string" && rule.dimension.trim()) parts.push(`Dimension: ${rule.dimension.trim()}`);
  if (rule.fail_percent !== null && rule.fail_percent !== undefined && rule.fail_percent !== "" && Number.isFinite(Number(rule.fail_percent))) parts.push(`Failing: ${Number(rule.fail_percent)}%`);
  return `${parts.join("; ")}.`;
}
function fieldContext(field) {
  const rules = qualityRules(field.quality).filter((rule) => rule && typeof rule === "object" && !placeholderRule(rule));
  return {
    name: field.name, business_name: field.business_name,
    text: [field.name, field.business_name, field.description, ...(field.terms || []),
      `Data type: ${recorded(field.data_type)}`, `PII: ${field.pii === true ? "yes" : "no"}`, `Classification: ${classificationLabel(field.classification) || notRecorded}`,
      ...(rules.length ? rules.map(ruleText) : ["Quality rules: no quality rule is recorded."])].filter(Boolean).join("\n"),
  };
}
const useCaseValue = (value) => typeof value === "string" ? value.replace(/\s+/g, " ").trim() : "";
// The asset's use cases, resolved from its ids (#599), one whole line each: its
// title, then its objective (as its description) and URL where given, the URL last and
// unpunctuated so it is quoted as it is. Whitespace runs, line breaks
// included, read as one space, so a use case cannot add a line of its own.
export const useCases = (product) => useCaseEntries(product.use_cases)
  .map((entry) => ({ title: useCaseValue(entry.title), objective: useCaseValue(entry.objective), url: useCaseValue(entry.url) })).filter((entry) => entry.title);
const useCaseLine = ({ title, objective, url }) => `${[`Use case: ${title}`, ...(objective ? [`Description: ${objective}`] : [])].join("; ").replace(/([^.!?])$/, "$1.")}${url ? ` URL: ${url}` : ""}`;
// One asset's context: its catalogue metadata as whole lines the model reads and may quote.
// Lineage names only the assets in `lineageIds`, the readable ones in scope.
export function retrievedProduct(product, lineageIds = new Set()) {
  const lineage = (ids) => listed((Array.isArray(ids) ? ids : []).filter((id) => lineageIds.has(id)));
  return {
    product_id: product.id, name: product.name,
    text: [product.name, product.description, `Domain: ${product.domain || ""}`, `Data domain owner: ${product.business_owner || notRecorded}; Data steward: ${product.product_owner || notRecorded}.`,
      `ID: ${product.id}`, `Table: ${recorded(product.table)}`, `Object type: ${recorded(product.product_type)}`, `Path: ${recorded(product.path)}`, `Data format: ${recorded(product.data_format)}`,
      `Badges: ${listed(Array.isArray(product.badges) ? product.badges : [])}`, `Classification: ${classificationLabel(product.classification) || notRecorded}`,
      `Last refreshed: ${recorded(product.last_refresh)}`, `Refresh cadence: ${recorded(product.refresh_cadence)}`, `Last data quality run: ${recorded(product.last_dq_run)}`,
      `Upstream: ${lineage(product.lineage?.upstream)}`, `Downstream: ${lineage(product.lineage?.downstream)}`,
      `Fields: ${product.fields.map((field) => `${field.business_name} (${field.name})`).join(", ")}.`, ...useCases(product).map(useCaseLine)].filter(Boolean).join("\n"),
    fields: product.fields.map(fieldContext),
  };
}

export const catalogueSelection = (products, body, scope) => scope.scoped ? scope.selected : body.domain && body.domain !== "All data assets" ? products.filter((p) => p.domain === body.domain) : products;

// An asset's short context: its name, ID and use cases, sent for an asset serving a named use case when its whole
// context would overrun the character budget (#756).
export function compactProduct(product) {
  return { product_id: product.id, name: product.name, text: [product.name, `ID: ${product.id}`, ...useCases(product).map(useCaseLine)].join("\n"), fields: [] };
}
// The ranked candidates cut to the budget, each with its context, in their ranked order. `required` is the assets
// serving a use case the question names (#756): each is kept, beyond the asset cap if need be, in its short context
// where its whole one would overrun the character budget; the rest fill what the cap and the budget leave.
export function budgeted(candidates, lineageIds, budget = agentBudget, required = new Set()) {
  const contexts = new Map();
  const length = (context) => JSON.stringify(context).length;
  let size = 0;
  const wanted = candidates.filter((product) => required.has(product));
  let reserve = wanted.reduce((sum, product) => sum + length(compactProduct(product)), 0);
  for (const product of wanted) {
    const compact = compactProduct(product);
    const full = retrievedProduct(product, lineageIds);
    reserve -= length(compact);
    const context = size + length(full) + reserve <= budget.characters ? full : size + length(compact) <= budget.characters ? compact : null;
    if (!context) continue;
    contexts.set(product, context);
    size += length(context);
  }
  for (const product of candidates) {
    if (contexts.size >= budget.assets) break;
    if (contexts.has(product)) continue;
    const context = retrievedProduct(product, lineageIds);
    if (size + length(context) > budget.characters) continue;
    contexts.set(product, context);
    size += length(context);
  }
  return candidates.filter((product) => contexts.has(product)).map((product) => ({ product, context: contexts.get(product) }));
}

// #756: grounding. A catalogue answer may summarise in its own words, but every name it gives must be in the
// readable catalogue it was given: an identifier or a capitalised name is found there whole, a name in a naming phrase
// ("owned by ...", "the ... use case") is found there whatever its case, no name of another known asset appears, and
// every number is in a cited asset's context or is a count of what its statement lists.
const countWords = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty"];
const numberValue = (token) => countWords.includes(token) ? countWords.indexOf(token) : /^\d+$/.test(token) ? Number(token) : NaN;
const boundary = /[\p{L}\p{N}_]/u;
export const inText = (text, phrase) => inLowered(text.toLowerCase(), phrase);
// inText on a text already in lowercase, so a long catalogue text is lowercased once per check, not once per name.
function inLowered(haystack, phrase) {
  const needle = phrase.trim().toLowerCase();
  if (!needle) return false;
  for (let at = haystack.indexOf(needle); at !== -1; at = haystack.indexOf(needle, at + 1)) {
    if (!boundary.test(haystack[at - 1] || " ") && !boundary.test(haystack[at + needle.length] || " ")) return true;
  }
  return false;
}
const plainWords = new Set(("a about according across additionally actually all also an and any are as ask asset assets at based be both but by can catalogue cited context currently data definition definitions describe described discover do does each either every field fields finally first for from given has have here however i if in is it its many most neither no none nor not note of on one only or other others overall readable recorded related same second see several single so some that the their them then there these they third this those to together underlying use used uses using we what when where which while who yes you " + countWords.join(" ")).split(" "));
const productWords = new Set(["ask", "context", "discover", "i"]);
// Words a sentence may open with that name nothing; any other single capitalised word opening a sentence is a name.
const openers = new Set("after although among because before below between beyond despite during how instead just like likewise meanwhile otherwise our please similarly since sorry such than therefore thus unfortunately unlike until upon whereas whether why with within without yet your".split(" "));
// Generic nouns a capitalised name may be followed by ("the Retail Ledger Asset").
const genericNouns = new Set(["asset", "assets", "case", "cases", "column", "columns", "dataset", "field", "fields", "table", "tables", "term", "terms", "use", "view", "views"]);
const abbreviations = /\b(?:e\.g|i\.e|etc|vs)\.?/gi;
const wordsOf = (text) => text.toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
// An abbreviation in capitals stands for consecutive words of the given text that it is the initials of ("ABC" for
// "Alpha Beta Charlie").
export function isInitials(word, text, all = wordsOf(text)) {
  if (!/^\p{Lu}{2,6}$/u.test(word)) return false;
  const target = word.toLowerCase();
  for (let at = 0; at + target.length <= all.length; at += 1) if (all.slice(at, at + target.length).every((w, n) => w[0] === target[n])) return true;
  return false;
}
// Names in naming phrases, whatever their case: who owns or stewards an asset, a use case, a field, a business term,
// what an asset serves, holds or carries, and who or what a sentence opens with as owner, steward or source.
const namingPhrases = [
  /(?<=^|[.!?;:\n]\s*)([^.;:,\n]+?) (?:is|are) the (?:data domain )?(?:owner|steward)s?\b/giu,
  /(?<=^|[.!?;:\n]\s*)([^.;:,\n]+?) (?:owns|stewards|maintains|manages|feeds)\b/giu,
  /\b(?:owned|stewarded|maintained|managed|held) by ([^.;:()\n]+)/giu,
  /\bbelongs? to ([^.;:()\n]+)/giu,
  /\b(?:owner|steward|owners|stewards) (?:is|are) ([^.;:()\n]+)/giu,
  /\bthe ((?:[\p{L}\p{N}'’-]+ ){1,6}?)use cases?\b/giu,
  /\buse cases? (?:called|named) ([^.;:()\n]+)/giu,
  /\b(?:business )?terms? (?:called|named) ([^.;:()\n]+)/giu,
  /\bthe (?:business )?terms? ([^.;:()\n]+)/giu,
  /\b(?:serves?|holds?|carr(?:y|ies)) (?:the )?(?:business )?(?:terms? )?([^.;:()\n]+)/giu,
  /\b(?:the|a|an|its) ((?:[\p{L}\p{N}_'’-]+ ){1,4}?)(?:field|column|table|view|asset|dataset)\b/giu,
];
const splitNames = (phrase) => phrase.split(/,|\band\b|\bor\b/i).map((name) => name.replace(/^\s*(?:the|a|an)\s+/i, "").replace(/['’]s?\b/g, "").trim()).filter(Boolean);
// The names an answer gives that the given catalogue does not hold.
export function namesOutside(text, givenText) {
  const given = givenText.toLowerCase();
  let givenWords;
  const plain = text.replace(abbreviations, " ").replace(/(\p{L})['’](?:s\b)?/gu, "$1 ·");
  for (const id of new Set(plain.match(/[\p{L}\p{N}]+(?:[._][\p{L}\p{N}]+)+|\b(?=[\p{L}_]*\d)(?=[\p{N}_]*\p{L})[\p{L}\p{N}_]+|\b\p{Ll}+\p{Lu}[\p{L}\p{N}]*|\b[\p{L}\p{N}]+(?:-[\p{L}\p{N}]+){2,}/gu) || [])) if (!inLowered(given, id)) return true;
  for (const pattern of namingPhrases) for (const match of plain.matchAll(pattern)) {
    for (const name of splitNames(match[1])) {
      const words = wordsOf(name).filter((word) => !plainWords.has(word) && !genericNouns.has(word));
      if (words.length && !inLowered(given, name) && !words.every((word) => inLowered(given, word))) return true;
    }
  }
  for (const sentence of plain.split(/(?<=[.!?;:])\s+|\n+/)) {
    const tokens = [...sentence.matchAll(/[\p{L}\p{N}][\p{L}\p{N}_&-]*(?:\.[\p{L}\p{N}_]+)*/gu)];
    let run = [];
    const settle = () => {
      let words = run[0]?.first && (plainWords.has(run[0].word.toLowerCase()) || openers.has(run[0].word.toLowerCase())) ? run.slice(1) : run;
      run = [];
      while (words.length && genericNouns.has(words.at(-1).word.toLowerCase())) words = words.slice(0, -1);
      if (!words.length || words.every((w) => productWords.has(w.word.toLowerCase()))) return false;
      const phrase = words.map((w) => w.word).join(" ");
      if (inLowered(given, phrase) || words.length !== 1 || !/^\p{Lu}{2,6}$/u.test(phrase)) return !inLowered(given, phrase);
      givenWords ??= wordsOf(given);
      return !isInitials(phrase, given, givenWords);
    };
    for (const [index, token] of tokens.entries()) {
      const word = token[0];
      const gap = index ? sentence.slice(tokens[index - 1].index + tokens[index - 1][0].length, token.index) : "";
      if (run.length && !/^ +$/.test(gap) && settle()) return true;
      if (/^\p{Lu}/u.test(word) && !/[._\d]/.test(word)) run.push({ word, first: index === 0 });
      else if (run.length && settle()) return true;
    }
    if (run.length && settle()) return true;
  }
  return false;
}
// The names other known assets are known by: their names, IDs, tables and owners always; their fields, business terms
// and use cases where several words or shaped as an identifier, so an ordinary word that is also a field's name is
// not one.
const shaped = (name) => /\s|[._\d]/.test(name.trim());
export function namesOf(products) {
  return products.flatMap((p) => [p.name, p.id, p.unit_id && p.table ? `${p.unit_id}.${p.table}` : "", p.table, p.business_owner, p.product_owner,
    ...[...useCases(p).map((u) => u.title), ...(p.fields || []).flatMap((f) => [f.name, f.business_name, ...(f.terms || [])])].filter((name) => typeof name === "string" && shaped(name))])
    .filter((name) => typeof name === "string" && name.trim().length >= 3);
}
// Whether a text names another known asset that the given catalogue does not also hold. The text is short, so each
// name is looked for in it first and only a name found there is looked for in the given catalogue.
export function namesOther(text, names, givenText) {
  const lowered = text.toLowerCase();
  let given;
  return names.some((name) => inLowered(lowered, name) && !inLowered(given ??= givenText.toLowerCase(), name));
}
export const contextText = (context) => [context.text, ...context.fields.map((f) => f.text)].join("\n");
// A number naming how many assets, use cases, fields or terms there are must be that statement's count of them.
const counted = /(?:^|[^\p{L}\p{N}_.,])(\d+|[a-z]+)\s+(?:[\p{L}-]+\s+){0,2}?(assets?|use cases?|fields?|columns?|terms?|business terms?)\b/giu;
function miscounted(text, counts) {
  for (const match of text.toLowerCase().matchAll(counted)) {
    const value = numberValue(match[1]);
    if (Number.isNaN(value)) continue;
    const noun = match[2].startsWith("asset") ? "assets" : match[2].startsWith("use") ? "useCases" : match[2].includes("term") ? "terms" : "fields";
    if (value !== counts[noun]) return true;
  }
  return false;
}
function uncounted(replyText, citedText, counts) {
  const known = new Set(numbers(citedText));
  return numbers(replyText).some((token) => !known.has(token) && !counts.has(numberValue(token)));
}

// `retrieved` is the budgeted candidates: only they reach the model, and a statement may cite only them. `history` is
// the chat's earlier answers, each with its question where that names only what the turn cites (#756), already cut to what the person may read here; it helps the model
// see what a follow-up refers to, and is sent only when there is one. `others` is every other asset the portal knows
// for this person, readable or not: an answer naming one is refused. The answer's `cited` is the IDs of the assets it
// cites, for the next turn's history; the caller takes it off the answer.
export async function catalogueAgent(model, retrieved, body, scope, signal, direction = "", req, history = [], others = []) {
  const catalogue = retrieved.map((item) => item.context);
  const reply = await model.complete({ question: body.question, ...(history.length ? { history } : {}), catalogue, ...(direction ? { direction } : {}) }, { signal, req });
  if (!reply || !Array.isArray(reply.statements) || !reply.statements.length) return null;
  const givenText = catalogue.map(contextText).join("\n");
  const otherNames = [...new Set(namesOf(others.filter((p) => !retrieved.some((item) => item.product.id === p.id))))];
  const citations = [];
  const statements = [];
  const citedItems = new Set();
  const citedTexts = [];
  const counts = new Set();
  for (const statement of reply.statements) {
    if (!statement || typeof statement !== "object" || typeof statement.text !== "string") return null;
    const ids = Array.isArray(statement.product_ids) ? statement.product_ids : statement.product_id !== undefined ? [statement.product_id] : [];
    if (!ids.length || ids.length > 100 || ids.some((id) => typeof id !== "string")) return null;
    const items = [...new Set(ids)].map((id) => retrieved.find((entry) => entry.context.product_id === id));
    if (items.some((item) => !item)) return null;
    if (statement.field !== undefined && (items.length !== 1 || typeof statement.field !== "string")) return null;
    const field = statement.field === undefined ? undefined : items[0].context.fields.find((f) => f.name === statement.field);
    if (statement.field !== undefined && !field) return null;
    const text = statement.text.replace(/\s+/g, " ").trim();
    if (!text || text.length > 2000 || namesOutside(text, givenText) || namesOther(text, otherNames, givenText)) return null;
    const sameName = (entry) => items.some((item) => String(item.context.name).trim().toLowerCase() === String(entry.context.name).trim().toLowerCase());
    const named = retrieved.filter((entry) => !items.includes(entry) && (inText(text, entry.context.product_id) || (!sameName(entry) && typeof entry.context.name === "string" && entry.context.name.trim().length >= 3 && inText(text, entry.context.name))));
    const all = [...items, ...named];
    const own = {
      assets: all.filter((item) => inText(text, item.context.name) || inText(text, item.context.product_id)).length || all.length,
      useCases: new Set(all.flatMap((item) => useCases(item.product).map((u) => u.title)).filter((title) => inText(text, title))).size,
      fields: new Set(all.flatMap((item) => item.context.fields).filter((f) => inText(text, f.name) || inText(text, f.business_name || "")).map((f) => f.name)).size,
      terms: new Set(all.flatMap((item) => item.product.fields || []).flatMap((f) => f.terms || []).filter((term) => inText(text, term))).size,
    };
    const statementTexts = all.flatMap((item) => [item.context.product_id, item.context.text, ...item.context.fields.filter((f) => (field && item === items[0] && f === field) || inText(text, f.name) || inText(text, f.business_name || "")).map((f) => f.text)]);
    if (miscounted(text, own) || uncounted(text, statementTexts.join("\n"), new Set(Object.values(own)))) return null;
    for (const value of Object.values(own)) counts.add(value);
    for (const item of all) citedItems.add(item);
    citedTexts.push(...statementTexts);
    const one = all.length === 1 ? all[0].context : undefined;
    statements.push(one && !inText(text, one.name) ? `${one.name}${field ? ` · ${field.business_name} (${field.name})` : ""}: ${text}` : text);
    for (const item of all) {
      const product = item.context;
      const ownField = field && item === items[0] ? field : undefined;
      const id = ownField ? `${product.product_id}.${ownField.name}` : product.product_id;
      citations.push({ n: citations.length + 1, id, title: ownField ? `${product.name}: ${ownField.business_name}` : product.name, unit: item.product.unit_id, product: { id: product.product_id, name: product.name }, ...(ownField ? { field: ownField.name } : {}) });
    }
  }
  counts.add(citedItems.size);
  if (uncounted(JSON.stringify(reply), citedTexts.join("\n"), counts)) return null;
  return { answer_text: statements.join("\n\n"), behaviour: "catalogue", figures: [], citations, phrased_by: "portal", ...scope.metadata, cited: [...citedItems].map((item) => item.product.id) };
}

// Whether an answer kept in a chat's history is still grounded in the assets it cites, as the person may read them now
// (#756): it is no longer than MAX_TURN_ANSWER, it names nothing those assets do not hold, and a number is one of
// theirs or a count no larger than their list.
export const MAX_TURN_ANSWER = 4000;
export function groundedTurn(answer, given) {
  if (answer.length > MAX_TURN_ANSWER) return false;
  const givenText = given.map(contextText).join("\n");
  if (namesOutside(answer, givenText)) return false;
  const largest = Math.max(given.length, ...given.map((c) => Math.max(c.fields.length, c.text.split("\n").filter((line) => line.startsWith("Use case: ")).length)));
  return !uncounted(answer, givenText, new Set(Array.from({ length: largest + 1 }, (_v, n) => n)));
}

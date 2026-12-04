import { budgeted, catalogueAgent, catalogueSelection, contextText, groundedTurn, inText, isInitials, namesOutside, retrievedProduct, useCases } from "./catalogue-agent.js";
import { useCaseEntries } from "./catalogue-record.js";

// One deadline covers the whole Ask chain, kge -> portal -> none, from the
// request's arrival: under the 300 s ceiling the portal's own KGE Ask budget
// (PORTAL_ASK_TIMEOUT, at most 299 s) is held to. The portal's model gets what
// is left less a reserve for the rules layer, at most its own 30 s, and is
// skipped when too little is left. KGE leaves that reserve and the model's
// minimum time available for fallback, including a margin for KGE to abort.
export const askChain = { chainMs: 295000, reserveMs: 2000, minModelMs: 1000, maxModelMs: 30000, abortMarginMs: 250 };
async function withinBudget(ms, run) {
  const controller = new AbortController();
  let timer;
  const expired = new Promise((_resolve, reject) => {
    timer = setTimeout(() => { controller.abort(); reject(new Error("Portal model ran out of time.")); }, ms);
  });
  try { return await Promise.race([run(controller.signal), expired]); }
  finally { clearTimeout(timer); }
}
export const fallbackNotice = "Live data is unavailable. Using the portal catalogue; data answers and figures are unavailable.";
export const unreachable = (error) => !error.status || error.status >= 500 || error.status === 408;
const kinds = new Set(["product", "term", "metric", "column", "document"]);
const invalid = (detail) => Object.assign(new Error(detail), { status: 400 });
export function searchInput(body = {}) {
  if (!body || typeof body !== "object" || Array.isArray(body)) throw invalid("Search needs an object body.");
  const query = body.query ?? body.searchParam ?? "";
  const limit = body.limit ?? 20;
  if (typeof query !== "string" || query.length > 2000 || !Number.isInteger(limit) || limit < 1 || limit > 100 || (body.kinds != null && (!Array.isArray(body.kinds) || body.kinds.some((kind) => !kinds.has(kind))))) throw invalid("Invalid search query, kinds or limit.");
  return { query: query.trim(), limit, ...(body.kinds ? { kinds: body.kinds } : {}) };
}
const words = (text) => text.toLowerCase().match(/[a-z0-9_]+/g) || [];
function score(query, text) {
  const tokens = words(query);
  if (!tokens.length) return 1;
  const value = text.toLowerCase();
  return tokens.filter((token) => value.includes(token)).length / tokens.length;
}
export function catalogueSearch(products, input) {
  const hits = [];
  const add = (kind, product, id, title, text) => {
    const rank = score(input.query, text);
    if (rank && (!input.kinds || input.kinds.includes(kind))) hits.push({ kind, unit: product.unit_id, id, title, score: rank, why: { kind: "description", text } });
  };
  for (const p of products) {
    if (p.portal_only) continue;
    add("product", p, p.id, p.name, [p.name, p.description, p.product_owner, p.business_owner, p.domain, p.community, p.application, p.APM_ID].join(" · "));
    if (input.query || input.kinds?.includes("column")) for (const f of p.fields) add("column", p, `${p.id}.${f.name}`, `${p.name}: ${f.business_name}`, [f.name, f.business_name, f.description || "", ...(f.terms || [])].join(" · "));
  }
  hits.sort((a, b) => b.score - a.score || a.id.localeCompare(b.id));
  return { hits: hits.slice(0, input.limit) };
}
export function catalogueDiscovery(products, input, partial = true) {
  const tokens = input.query.toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
  if ((input.query && !tokens.length) || (input.kinds && !input.kinds.includes("product"))) return [];
  const candidates = products.filter((p) => !p.portal_only).flatMap((p) => {
    const fields = [p.name, p.description, p.domain, p.community, p.application, p.APM_ID,
      ...useCases(p).flatMap((useCase) => [useCase.title, useCase.objective]),
      ...p.fields.flatMap((f) => [f.name, f.business_name, f.description, ...(f.terms || [])])].filter(Boolean);
    const weights = tokens.map((token) => Math.max(0, ...fields.map((field) => field.toLowerCase().includes(token) ? field === p.name ? 1 : field === p.description ? .9 : .8 : 0)));
    if (tokens.length && !weights.some(Boolean)) return [];
    const full = weights.every(Boolean);
    const rank = full ? .8 : (.6 * weights.filter(Boolean).length + .1 * weights.reduce((sum, weight) => sum + weight, 0)) / tokens.length;
    return [{ kind: "product", unit: p.unit_id, id: p.id, title: p.name, score: rank, why: { kind: "description", text: fields.filter((field) => tokens.some((token) => field.toLowerCase().includes(token))).join(" · ") } }];
  });
  const full = candidates.filter((hit) => hit.score === .8);
  return full.length ? full : partial && tokens.length > 1 ? candidates.sort((a, b) => b.score - a.score || a.id.localeCompare(b.id)) : [];
}
// The portal catalogue as search provider (KGE down, absent or not chosen) and
// the search box's suggestions: a query equal to a readable product's
// `<unit>.<table>` or table name returns those products alone, in the
// catalogue's order; otherwise a product named exactly the query leads, and
// every other match keeps catalogueDiscovery's results and order. Only
// products within the page's filters (inScope) take the shortcut or lead.
export function portalDiscovery(products, input, inScope = () => true) {
  const query = input.query.toLowerCase();
  const listed = query && (!input.kinds || input.kinds.includes("product")) ? products.filter((p) => !p.portal_only && inScope(p)) : [];
  const exact = listed.filter((p) => p.unit_id && p.table && [canonicalProductId(p), p.table].some((id) => id.toLowerCase() === query));
  if (exact.length) return exact.map((p) => ({ kind: "product", unit: p.unit_id, id: p.id, title: p.name, score: 1, why: { kind: "name", text: canonicalProductId(p) } }));
  const named = new Set(listed.filter((p) => typeof p.name === "string" && p.name.trim().toLowerCase() === query).map((p) => p.id));
  const hits = catalogueDiscovery(products, input);
  return named.size ? [...hits.filter((hit) => named.has(hit.id)).map((hit) => ({ ...hit, score: 1 })), ...hits.filter((hit) => !named.has(hit.id))] : hits;
}
export const hitMatchesProduct = (hit, p) => hit.unit === p.unit_id &&
  [p.id, p.table, canonicalProductId(p)].filter(Boolean).some((id) => hit.id === id || (hit.kind !== "document" && hit.id.startsWith(`${id}.`)));
export const canonicalProductId = (p) => p.unit_id && p.table ? `${p.unit_id}.${p.table}` : p.id;
export const matchReadableProduct = (products, rawId) => products.find((p) => p.id === String(rawId || "").trim() || canonicalProductId(p) === String(rawId || "").trim()) || null;
export function productScope(products, body) {
  const groups = [];
  if (body.productId !== undefined) groups.push([body.productId]);
  for (const key of ["productIds", "products"]) if (body[key] !== undefined) {
    if (!Array.isArray(body[key])) throw invalid(`${key} must be an array.`);
    groups.push(body[key]);
  }
  if (!groups.length) return { scoped: false, metadata: body.domain ? { domain: String(body.domain) } : {} };
  const resolved = groups.map((ids) => ids.map((id) => {
    const product = typeof id === "string" && matchReadableProduct(products, id);
    if (!product) throw Object.assign(new Error("Product not found."), { status: 404 });
    return product;
  }));
  const selected = [...new Set(resolved[0])].filter((p) => resolved.every((group) => group.some((other) => other.id === p.id)));
  const ids = [...new Set(selected.map(canonicalProductId))];
  const metadata = { products: ids, ...(body.productId !== undefined ? { productId: resolved[0][0].id } : {}), ...(body.domain ? { domain: String(body.domain) } : {}) };
  return { scoped: true, selected, metadata, name: ids.length ? `${body.domain ? `${body.domain}: ` : ""}${ids.join(", ")}` : "an empty product view" };
}
// Words a catalogue question is phrased in rather than about; left out of the
// agent's retrieval so they rank no asset.
const questionWords = new Set(("a about all an and any are as asset assets at be by can catalogue connector connectors data do does document documents field fields find for from governed has have how i in is it its last me my of on or owns owner owned quality refresh refreshed rule rules show table tables tell that the there this to view views was what when where which who whom why with").split(" "));
const mentions = (question, name) => {
  const value = typeof name === "string" ? name.trim().toLowerCase() : "";
  if (value.length < 3) return false;
  for (let at = question.indexOf(value); at !== -1; at = question.indexOf(value, at + 1)) {
    const before = question[at - 1] || " ", after = question[at + value.length] || " ";
    if (!/[\p{L}\p{N}_]/u.test(before) && !/[\p{L}\p{N}_]/u.test(after)) return true;
  }
  return false;
};
// #756: catalogue Ask's own follow-up history, separate from KGE's. Each turn the portal returns is marked
// `source: "catalogue"` and holds the question, the scope it was asked in, the answer shown and the IDs of the assets
// it cites. The portal reads only its own turns, never sends them to KGE, and returns at most MAX_CATALOGUE_TURNS,
// the bound Context's follow-ups keep; the page stops sending a history that has reached it, so the chat starts afresh.
export const MAX_CATALOGUE_TURNS = 8;
export const catalogueTurn = (turn) => Boolean(turn) && typeof turn === "object" && !Array.isArray(turn) && turn.source === "catalogue";
const scopeKey = (metadata) => JSON.stringify([metadata.productId ?? null, metadata.products ?? null, metadata.domain ?? null]);
// The earlier turns a follow-up may use, oldest first: the chat's own catalogue turns asked in this scope, at most the
// last MAX_CATALOGUE_TURNS - 1, each kept only when every asset it cites is one the person may read here. A turn
// about an asset the person can no longer read is dropped whole, its question included. Of those, the model reads
// only the turns whose answer is still grounded in the assets they cite (`grounded`), and a turn's question only where it
// names nothing those assets do not hold (`asked`), an unknown name and an unreadable one alike. Which turns come back
// depends on the IDs alone, so a turn's text cannot be used to learn whether an unreadable asset exists.
export function earlierTurns(readable, body, scope) {
  if (!Array.isArray(body.history) || !body.history.length) return [];
  const key = scopeKey(scope.metadata);
  const sent = body.history.filter(catalogueTurn).filter((turn) => turn.scope === key && typeof turn.question === "string" && turn.question.trim() && turn.question.length <= 2000
    && typeof turn.answer === "string" && turn.answer.trim() && turn.answer.length <= 20000 && Array.isArray(turn.products) && turn.products.length && turn.products.length <= 100
    && turn.products.every((id) => typeof id === "string")).slice(-(MAX_CATALOGUE_TURNS - 1));
  if (!sent.length) return [];
  const selection = catalogueSelection(readable, body, scope);
  const byId = new Map(selection.map((p) => [p.id, p]));
  const lineageIds = new Set(selection.flatMap((p) => [p.id, canonicalProductId(p)]));
  const contexts = new Map();
  const contextOf = (product) => {
    if (!contexts.has(product)) contexts.set(product, retrievedProduct(product, lineageIds));
    return contexts.get(product);
  };
  const kept = [];
  for (const turn of sent) {
    const cited = [...new Set(turn.products)].map((id) => byId.get(id));
    if (cited.some((product) => !product)) continue;
    const answer = turn.answer.trim();
    const question = turn.question.trim();
    const grounded = groundedTurn(answer, cited.map(contextOf));
    kept.push({ question, answer, cited: cited.map((product) => ({ product })), grounded, asked: grounded && !namesOutside(question, cited.map(contextOf).map(contextText).join("\n")) });
  }
  return kept;
}
// The history returned with an answer: Context's turns the request sent, unchanged and first, so a Context outage does
// not lose Context's thread (req. 5); then the earlier catalogue turns kept, then this one with the answer shown and the
// assets it cites, the catalogue turns cut to what Context's leave of MAX_CATALOGUE_TURNS. A question the catalogue
// declined adds no turn, so a declined question, which may name an asset the person cannot read, is never returned.
function withHistory(answer, earlier, body, scope, cited) {
  const stored = (question, text, ids) => ({ source: "catalogue", scope: scopeKey(scope.metadata), question, answer: text, products: ids });
  const earlierStored = earlier.map((turn) => stored(turn.question, turn.answer, turn.cited.map((entry) => entry.product.id)));
  const own = [...earlierStored, ...(answer.behaviour === "catalogue" && cited.length ? [stored(body.question.trim(), answer.answer_text, cited)] : [])];
  const context = Array.isArray(body.history) ? body.history.filter((turn) => !catalogueTurn(turn)).slice(-MAX_CATALOGUE_TURNS) : [];
  const room = MAX_CATALOGUE_TURNS - context.length;
  return { ...answer, history: [...context, ...(room > 0 ? own.slice(-room) : [])] };
}
// What the catalogue model reads of the earlier turns: each answer shown, after its question where the question may be sent.
const modelHistory = (earlier) => earlier.filter((turn) => turn.grounded).map((turn) => turn.asked ? { question: turn.question, answer: turn.answer } : { answer: turn.answer });
// Words that say a question is about a use case or a term rather than what it is about.
const askingWords = new Set("business carried carries carry case cases list name related relate relates serve served serves support supported supports term terms use used uses".split(" "));
// A question word matches a text as a whole word, or as the initials of consecutive words there ("ABC" for "alpha
// beta charlie").
const matchesWord = (token, text) => inText(text, token) || (/^[a-z]+$/.test(token) && isInitials(token.toUpperCase(), text));
const contentWords = (question) => words(question.toLowerCase()).filter((word) => !questionWords.has(word) && !askingWords.has(word));
const useCaseTexts = (product) => useCaseEntries(product.use_cases).filter((u) => u.title)
  .map((u) => ({ title: u.title, text: [u.title, u.objective, u.kpi?.name, u.kpi?.definition].filter((v) => typeof v === "string").join(" \n ") }));
// #756: the use cases the question names, each with the assets serving it, in catalogue order: by its title, or, when
// the question asks about a use case, by every content word of the question matching its title, objective or KPI.
export function namedUseCases(selection, question) {
  const tokens = contentWords(question);
  const asks = /\buse cases?\b/i.test(question);
  const found = new Map();
  for (const p of selection) for (const u of useCaseTexts(p)) {
    if (!mentions(question.toLowerCase(), u.title) && !(asks && tokens.length > 0 && tokens.every((token) => matchesWord(token, u.text)))) continue;
    if (!found.has(u.title)) found.set(u.title, []);
    if (!found.get(u.title).includes(p)) found.get(u.title).push(p);
  }
  return found;
}
export const servingAssets = (selection, question) => [...new Set([...namedUseCases(selection, question).values()].flat())];
// #756: the assets whose fields carry a business term the question names: by the term or its field's business name,
// by every content word of the question, or by a question word that is their initials ("ABC" for "Alpha beta charlie").
export function termAssets(selection, question) {
  const tokens = contentWords(question);
  if (!tokens.length) return [];
  return selection.filter((p) => (p.fields || []).some((f) => [...(f.terms || []), f.business_name].filter((v) => typeof v === "string" && v.trim())
    .some((term) => mentions(question.toLowerCase(), term) || tokens.every((token) => matchesWord(token, term)) || tokens.some((token) => /^[a-z]{2,6}$/.test(token) && isInitials(token.toUpperCase(), term)))));
}
// The catalogue agent's candidates, best first, from the page's scope alone: an asset whose full ID the question
// names, then one whose table it names, then one it names by name, then the assets the chat's earlier answers cited
// (the latest first), then those carrying a business term it names (#756), then the portal search's ranking of the
// question's content words, then the assets serving a use case it names that the ranking missed (#756), then the
// ranking of the earlier questions' words; with no match at all, the scope in catalogue order. `required` is the assets serving
// a use case the question names: the caller sends them all, within the character budget.
export function agentCandidates(readable, body, scope, earlier = []) {
  const selection = catalogueSelection(readable, body, scope);
  const question = body.question.toLowerCase();
  const byId = selection.filter((p) => [p.id, canonicalProductId(p)].some((id) => mentions(question, id)));
  const byTable = selection.filter((p) => mentions(question, p.table));
  const byName = selection.filter((p) => mentions(question, p.name));
  const served = servingAssets(selection, body.question);
  const rankedFor = (text) => {
    const query = words(text.toLowerCase()).filter((word) => !questionWords.has(word)).join(" ");
    return query ? portalDiscovery(selection, { query }).map((hit) => selection.find((p) => p.id === hit.id)).filter(Boolean) : [];
  };
  const latestFirst = earlier.filter((turn) => turn.grounded).reverse();
  const earlierCited = latestFirst.flatMap((turn) => turn.cited.map((item) => item.product)).filter((p) => selection.includes(p));
  const earlierRanked = latestFirst.length ? rankedFor(latestFirst.map((turn) => turn.question).join(" ")) : [];
  const matched = [...byId, ...byTable, ...byName, ...earlierCited, ...termAssets(selection, body.question), ...rankedFor(question), ...served, ...earlierRanked];
  const inCatalogueOrder = scope.scoped ? readable.filter((p) => selection.includes(p)) : selection;
  return { selection, candidates: [...new Set(matched.length ? matched : inCatalogueOrder)], required: new Set(served) };
}
// #756: the message when the catalogue cannot answer says what Ask is doing and what needs Context; it is not an error.
export const catalogueAloneMessage = "Ask is answering from the readable catalogue, without Context (the graph), and the catalogue cannot answer this question. From the catalogue, Ask can describe assets, name their owners and fields, and list the assets that serve a use case or carry a business term. Data, figures and a business term's full list of declared meanings need Context.";
// #756: the rules' lists, so a use-case or business-term question is answered without a model too: the readable
// assets serving the one use case the question names, or carrying the one business term it names, every one of them,
// with their count; or an asset's use cases. `names` is what the list names, and `unnamed` the readable use cases an
// asset's list leaves out.
const listOf = (names) => names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names[0];
const assetCount = (n) => `${n} asset${n === 1 ? "" : "s"}`;
export function catalogueListing(available, question) {
  const asked = question.trim().replace(/[?.!]$/, "").trim();
  const usesOf = /^(?:what|which) use cases? (?:does|do) (.+) (?:serve|support|have)$/i.exec(asked);
  if (usesOf) {
    const subject = usesOf[1].trim().toLowerCase().replace(/^the /, "");
    const product = available.find((p) => [p.name, p.id, canonicalProductId(p)].some((name) => typeof name === "string" && name.toLowerCase() === subject));
    if (!product) return null;
    const titles = useCases(product).map((u) => u.title);
    const unnamed = [...new Set(available.flatMap((p) => useCases(p).map((u) => u.title)))].filter((title) => !titles.includes(title));
    return titles.length ? { text: `${product.name} serves ${titles.length === 1 ? "one use case" : `${titles.length} use cases`}: ${listOf(titles)}.`, assets: [product], names: titles, unnamed } : null;
  }
  if (!/\b(?:which|what|list)\b/i.test(asked) || !/\b(?:assets?|data|tables?|views?)\b/i.test(asked)) return null;
  const useCasesNamed = /\buse cases?\b/i.test(asked) ? namedUseCases(available, asked) : new Map();
  if (useCasesNamed.size === 1) {
    const [[title, assets]] = [...useCasesNamed];
    return { text: `${assetCount(assets.length)} ${assets.length === 1 ? "serves" : "serve"} the ${title} use case: ${listOf(assets.map((p) => p.name))}.`, assets, names: assets.map((p) => p.name), unnamed: [] };
  }
  const terms = [...new Set(available.flatMap((p) => (p.fields || []).flatMap((f) => f.terms || [])).filter((term) => typeof term === "string" && term.trim().length >= 3 && mentions(asked.toLowerCase(), term)).map((term) => term.trim()))];
  if (useCasesNamed.size || terms.length !== 1) return null;
  const carrying = available.filter((p) => (p.fields || []).some((f) => (f.terms || []).some((term) => typeof term === "string" && term.trim().toLowerCase() === terms[0].toLowerCase())));
  return { text: `${assetCount(carrying.length)} ${carrying.length === 1 ? "carries" : "carry"} the business term ${terms[0]}: ${listOf(carrying.map((p) => p.name))}.`, assets: carrying, names: carrying.map((p) => p.name), unnamed: [] };
}
// #756, req. 6 and 7: a model's answer to a question the rules list is shown only where it is that list, complete and
// with nothing else: it cites exactly the listed assets, names every name the list names, and none it leaves out.
export function listsAsTheRules(listed, answerText, cited) {
  const ids = new Set(listed.assets.map((p) => p.id));
  return new Set(cited).size === ids.size && cited.every((id) => ids.has(id))
    && listed.names.every((name) => inText(answerText, name)) && !listed.unnamed.some((name) => inText(answerText, name));
}
export function catalogueAsk(products, body, earlier) {
  if (!body || typeof body.question !== "string" || !body.question.trim() || body.question.length > 2000) throw invalid("A question is required (up to 2000 characters).");
  const scope = productScope(products, body);
  const used = earlier ?? earlierTurns(products, body, scope);
  const question = body.question.trim().replace(/[?.!]$/, "").trim();
  const owner = /^who owns (.+)$/i.exec(question);
  const fields = /^(?:(?:what|which) (?:fields|columns) (?:are in (.+)|does (.+) (?:have|hold|contain))|what does (.+) contain)$/i.exec(question);
  const subject = (owner?.[1] ?? fields?.slice(1).find(Boolean))?.toLowerCase();
  const nameWords = (text) => words(text).map((word) => word.replace(/ies$/, "y").replace(/s$/, "")).filter((word) => word !== "the");
  const subjectWords = subject ? nameWords(subject) : [];
  const available = catalogueSelection(products, body, scope);
  const names = (p) => [p.name, p.id, canonicalProductId(p)];
  const exact = available.filter((p) => names(p).some((name) => name.toLowerCase() === subject));
  const candidates = exact.length ? exact : available.filter((p) => names(p).some((name) =>
    (subjectWords.length >= 2 || (subjectWords.length === 1 && nameWords(name).length === 1)) && subjectWords.every((word) => nameWords(name).includes(word))));
  let answer = catalogueAloneMessage;
  let behaviour = scope.scoped ? "abstain" : "abstain_catalogue_only";
  const shown = candidates.slice(0, 10);
  const ownerLine = (p) => `Data domain owner: ${p.business_owner || "not recorded"}; Data steward: ${p.product_owner || "not recorded"}.`;
  const fieldList = (p) => p.fields.map((f) => `${f.business_name} (${f.name})`).join(", ");
  if (shown.length) {
    answer = shown.map((p) => owner ? `${p.name}: ${ownerLine(p)}` : `${p.name} contains these fields: ${fieldList(p)}.`).join("\n\n");
    behaviour = "catalogue";
  }
  const listed = shown.length ? null : catalogueListing(available, body.question);
  if (listed) [answer, behaviour] = [listed.text, "catalogue"];
  return withHistory({ answer_text: answer, behaviour, figures: [], citations: [], phrased_by: "catalogue", ...scope.metadata }, used, body, scope, listed ? listed.assets.map((p) => p.id) : shown.map((p) => p.id));
}
export function localKnowledge(repository, model, chain = {}) {
  const { now = Date.now, reserveMs, minModelMs, maxModelMs } = { ...askChain, ...chain };
  const hiddenIds = async (rows) => new Set((rows.length ? await (repository.publication ? repository.publication(rows.map((p) => p.id)) : Promise.all(rows.map(async (p) => ({ product_id: p.id, published: await repository.published(p.id) })))) : [])
    .filter((row) => row.published === 0 || row.published === false).map((row) => row.product_id));
  const loadRows = async (req) => {
    let hiddenPromise;
    const startHidden = (ids) => {
      hiddenPromise = hiddenIds(ids.map((id) => ({ id })));
      hiddenPromise.catch(() => {});
    };
    try {
      if (!req.portalIdentity.products) {
        req.portalIdentity.products = req.portalIdentity.loadProducts
          ? await req.portalIdentity.loadProducts(startHidden)
          : await repository.listProducts(req.portalIdentity.units, "", startHidden);
      }
      const rows = req.portalIdentity.products;
      const hidden = await (hiddenPromise || hiddenIds(rows));
      return { rows, hidden };
    } finally {
      await hiddenPromise?.catch(() => {});
    }
  };
  const products = async (req) => {
    const { rows, hidden } = await loadRows(req);
    return rows.filter((p) => !hidden.has(p.id));
  };
  return {
    async visibleHits(req, hits, input) {
      const { rows, hidden: ids } = await loadRows(req);
      const readable = rows.filter((p) => req.portalIdentity.units.includes(p.unit_id) && !ids.has(p.id));
      const visible = hits.filter((hit) => readable.some((p) => hitMatchesProduct(hit, p)));
      const extra = catalogueDiscovery(readable, input);
      const partial = (hit) => hit.kind === "product" && hit.score < .8 && hit.why.kind === "description" && !hit.why.via?.length;
      const candidates = [...visible, ...extra];
      const full = candidates.some((hit) => hit.kind === "product" && !partial(hit));
      const merged = new Map();
      for (const hit of candidates.filter((hit) => !full || !partial(hit))) {
        const product = hit.kind === "product" && readable.find((p) => hitMatchesProduct(hit, p));
        const key = JSON.stringify([hit.kind, hit.unit, product ? product.id : hit.id]);
        if (!merged.has(key) || merged.get(key).score < hit.score) merged.set(key, hit);
      }
      return [...merged.values()]
        .sort((a, b) => b.score - a.score || a.kind.localeCompare(b.kind) || a.unit.localeCompare(b.unit) || a.id.localeCompare(b.id)).slice(0, input.limit);
    },
    async suggest(req, body) {
      const { rows, hidden } = await loadRows(req);
      return portalDiscovery(rows.filter((p) => !hidden.has(p.id)), searchInput(body));
    },
    async search(req, body, inScope) {
      const input = searchInput(body);
      return { hits: portalDiscovery(await products(req), input, inScope).slice(0, input.limit) };
    },
    async ask(req, body) {
      const { rows, hidden } = await loadRows(req);
      const readable = rows.filter((p) => !hidden.has(p.id) && req.portalIdentity.units.includes(p.unit_id));
      const scope = productScope(readable, body);
      const earlier = earlierTurns(readable, body, scope);
      const rules = catalogueAsk(readable, body, earlier);
      if (model) {
        const left = Math.min(maxModelMs, (req.askDeadline ?? Infinity) - now() - reserveMs);
        if (left < minModelMs) return rules;
        try {
          const answer = await withinBudget(left, async (signal) => {
            const direction = await repository.promptDirection();
            signal.throwIfAborted();
            const { selection, candidates, required } = agentCandidates(readable, body, scope, earlier);
            const lineageIds = new Set(selection.flatMap((p) => [p.id, canonicalProductId(p)]));
            return catalogueAgent(model, budgeted(candidates, lineageIds, undefined, required), body, scope, signal, direction.text, req, modelHistory(earlier), rows);
          });
          if (answer?.behaviour !== "catalogue") return rules;
          const { cited, ...agentAnswer } = answer;
          const listed = catalogueListing(catalogueSelection(readable, body, scope), body.question);
          if (listed && !listsAsTheRules(listed, agentAnswer.answer_text, cited)) return rules;
          return withHistory(agentAnswer, earlier, body, scope, cited);
        }
        catch (error) {
          if (error?.failure === "model_quota" || error?.status === 401 || error?.status === 403) throw error;
          return rules;
        }
      }
      return rules;
    },
  };
}
// What /assist is sent: the question without the portal's own scope keys, and only KGE's own history (#613), never
// the portal catalogue's turns (#756); a history left with none of KGE's is not sent.
function assistBody(input) {
  const sent = Object.fromEntries(Object.entries(input).filter(([key]) => !["productId", "productIds", "domain"].includes(key)));
  if (!Array.isArray(sent.history) || !sent.history.some(catalogueTurn)) return sent;
  const history = sent.history.filter((turn) => !catalogueTurn(turn));
  return history.length ? { ...sent, history } : Object.fromEntries(Object.entries(sent).filter(([key]) => key !== "history"));
}
export function knowledgeProvider(kind, local, kge, chain = {}) {
  const { now = Date.now, chainMs, reserveMs, minModelMs, abortMarginMs } = { ...askChain, ...chain };
  return {
    enabled: true,
    suggest: (req, body) => local.suggest(req, body),
    async run(req, body, inScope) {
      const input = kind === "search" ? searchInput(body) : body;
      if (kind === "ask") req.askDeadline ??= (req.receivedAt ?? now()) + chainMs;
      if (kge && (kind === "ask" || !req.portalIdentity.fallback) && !(kind === "search" && !input.query)) {
        let value;
        try {
          const response = await kge.request(req, kind === "ask" ? "/assist" : `/${kind}`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(kind === "ask" ? assistBody(input) : input), ...(kind === "ask" ? { deadline: req.askDeadline - reserveMs - minModelMs - abortMarginMs, now } : {}) });
          if (!response.ok) {
            const body = await response.json().catch(() => ({}));
            throw Object.assign(new Error(typeof body.detail === "string" ? body.detail : `Context returned ${response.status}`), { status: response.status, retryAfter: response.headers.get("retry-after") });
          }
          value = await response.json();
          if (kind === "search" && (!Array.isArray(value.hits) || value.hits.some((h) => !h || !kinds.has(h.kind) || typeof h.unit !== "string" || typeof h.id !== "string" || typeof h.title !== "string" || !Number.isFinite(h.score) || h.score < 0 || h.score > 1 || !h.why || !["term", "synonym", "passage", "name", "description"].includes(h.why.kind) || typeof h.why.text !== "string"))) throw new Error("Invalid Context search response");
          if (kind === "ask") {
            if (typeof value.answer_text !== "string" || (value.figures != null && !Array.isArray(value.figures)) || (value.citations != null && !Array.isArray(value.citations))) throw new Error("Invalid Context Ask response");
            value.figures ??= [];
            value.citations ??= [];
          }
        } catch (error) {
          if (!unreachable(error)) throw error;
          return { ...await local[kind](req, input, inScope), provider: "portal", fallback: true, notice: fallbackNotice };
        }
        if (kind === "ask" && value.behaviour === "search") {
          const catalogueAnswer = await local.ask(req, input, inScope);
          if (catalogueAnswer?.behaviour === "catalogue") return { ...Object.fromEntries(Object.entries(catalogueAnswer).filter(([key]) => key !== "history")), provider: "portal", fallback: false, notice: "" };
        }
        if (kind === "search") {
          value.hits = value.hits.filter((h) => req.portalIdentity.units.includes(h.unit));
          if (local.visibleHits) value.hits = await local.visibleHits(req, value.hits, input);
        }
        if (kind === "ask") {
          if (input.products !== undefined) value.products ??= input.products;
          if (input.productId !== undefined) value.productId = input.productId;
          if (input.domain !== undefined) value.domain = input.domain;
        }
        return { ...value, provider: "kge", notice: typeof value.notice === "string" ? value.notice : "", fallback: false };
      }
      const fallback = Boolean(kge && req.portalIdentity.fallback);
      return { ...await local[kind](req, input, inScope), provider: "portal", fallback, notice: fallback ? fallbackNotice : "" };
    },
    async route(req, res, _path, body) {
      const value = await this.run(req, body);
      res.set("X-Portal-Notice", value.notice).json(value);
    },
  };
}

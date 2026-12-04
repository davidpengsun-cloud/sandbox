import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { openFileCatalogueSource } from "../src/catalogue-source/file.js";
import { openProviders } from "../src/providers.js";
import { agentCandidates, catalogueAloneMessage, catalogueAsk, catalogueListing, productScope } from "../src/knowledge.js";
import { agentBudget, budgeted, catalogueAgent, compactProduct } from "../src/catalogue-agent.js";
import { mockAskModel } from "../src/ask-model/mock.js";

// #756, requirements 6 to 8: catalogue-only Ask finds assets by the use cases and business terms they carry, and may
// answer in short summary sentences, provided everything an answer names is in the readable catalogue it was given.
// Offline, on a synthetic catalogue, with the mock model playing a careful catalogue model.
const book = { id: "uc-adviser-book-review", title: "Adviser book review", objective: "Advisers see month-end assets under management for the households they serve." };
const liquidity = { id: "uc-liquidity-reporting", title: "Liquidity reporting", objective: "Treasury reads daily cash positions." };
const privateBook = { id: "uc-private-book-audit", title: "Private book audit", objective: "Auditors review private client books." };
const asset = (id, name, extra = {}) => ({ id, unit_id: "wealth", table: id.split(".")[1], name, description: `${name} records.`, domain: "Wealth Management", business_owner: "wealth_office", product_owner: "Ines Hale",
  lineage: { upstream: [], downstream: [] }, fields: [{ name: "household_id", business_name: "Household identifier", description: "Household identifier", terms: ["Household identifier"], data_type: "INTEGER" }], ...extra });
const servingNames = ["Household Valuations", "Adviser Roster", "Book Snapshots", "Fee Schedules", "Portfolio Marks", "Client Segments", "Mandate Register", "Review Calendar", "Holding Positions"];
const serving = servingNames.map((name, n) => asset(`wealth.SERVE_${n}`, name, { use_cases: n === 0 ? [book, liquidity] : [book] }));
const decoys = Array.from({ length: 10 }, (_v, n) => asset(`wealth.NOTE_${n}`, `Planning Note ${n}`, { description: "Related use case notes for planning." }));
const survey = asset("wealth.SURVEY", "Survey Results", { fields: [{ name: "score", business_name: "Survey score", description: "Score given by the client.", terms: ["Net Promoter Score"], data_type: "INTEGER" }] });
const hiddenServing = asset("wealth.DRAFT", "Draft Valuations", { use_cases: [book], business_owner: "draft_office" });
const otherUnit = { ...asset("private.LEDGER", "Private Ledger", { use_cases: [book, privateBook] }), unit_id: "private" };
const products = [...decoys, ...serving, survey, hiddenServing, otherUnit];
const units = ["wealth"];

const countWord = (n) => ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve"][n];
const listOf = (names) => names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names[0];
// The careful model: a use-case question lists every supplied asset carrying that use case; a question about an
// asset's use cases lists them; a business-term question lists the assets whose fields carry the term.
function careful(input) {
  const question = input.question.toLowerCase();
  const titles = [...new Set(input.catalogue.flatMap((item) => item.text.split("\n").filter((line) => line.startsWith("Use case: ")).map((line) => line.slice(10).split(/[;.]/)[0])))];
  const named = input.catalogue.find((item) => question.includes(item.name.toLowerCase()));
  if (named && /use cases does/.test(question)) {
    const own = titles.filter((title) => named.text.includes(`Use case: ${title}`));
    return { statements: [{ product_ids: [named.product_id], text: `${named.name} serves ${countWord(own.length).toLowerCase()} use cases: ${listOf(own)}.` }] };
  }
  const title = titles.find((t) => question.includes(t.toLowerCase())) || (/\baum\b/.test(question) ? titles.find((t) => input.catalogue.some((item) => item.text.includes(`Use case: ${t}; Description: Advisers see month-end assets under management`))) : undefined);
  if (title) {
    const items = input.catalogue.filter((item) => item.text.includes(`Use case: ${title}`));
    return { statements: [{ product_ids: items.map((item) => item.product_id), text: `${countWord(items.length)} asset${items.length === 1 ? " serves" : "s serve"} the ${title} use case: ${listOf(items.map((item) => item.name))}.` }] };
  }
  if (/nps|net promoter score/.test(question)) {
    const items = input.catalogue.filter((item) => item.fields.some((field) => field.text.includes("Net Promoter Score")));
    if (items.length) return { statements: [{ product_ids: items.map((item) => item.product_id), text: `${listOf(items.map((item) => item.name))} carries the business term Net Promoter Score.` }] };
  }
  return { statements: [] };
}

function portal(reply = careful, catalogue = products) {
  const seen = [];
  const repository = { listProducts: async () => catalogue, publication: async (ids) => ids.map((id) => ({ product_id: id, published: id !== hiddenServing.id })), promptDirection: async () => ({ text: "" }) };
  const ask = openProviders({ PORTAL_ASK_PROVIDER: "portal", PORTAL_ASK_MODEL: "gemini-2.5-flash", PORTAL_ASK_MODEL_PROVIDER: "mock" }, undefined, "portal", repository, { reply: (input) => { seen.push(input); return reply(input); } }).ask;
  return { seen, ask: (question, body = { domain: "All data assets" }) => ask.run({ portalIdentity: { units } }, { ...body, question }) };
}
const unreadable = new RegExp([hiddenServing.name, otherUnit.name, "draft_office", privateBook.title].join("|"));

test("a use-case question lists every readable asset serving it, beyond the usual asset cap, and none other (req. 6)", async () => {
  const p = portal();
  const answer = await p.ask("What data assets are related to the AUM use case?");
  assert.equal(answer.behaviour, "catalogue");
  assert.equal(answer.phrased_by, "portal");
  assert.deepEqual(answer.figures, []);
  assert.match(answer.answer_text, /^Nine assets serve the Adviser book review use case: /);
  for (const name of servingNames) assert.ok(answer.answer_text.includes(name), name);
  assert.deepEqual(answer.citations.map((c) => c.product.id).sort(), serving.map((p) => p.id).sort());
  const sent = p.seen[0].catalogue.map((item) => item.product_id);
  assert.ok(sent.length > agentBudget.assets, "every serving asset is sent although they outnumber the cap");
  for (const id of serving.map((p) => p.id)) assert.ok(sent.includes(id), id);
  assert.doesNotMatch(JSON.stringify(p.seen), unreadable, "an unreadable asset is not sent");
  assert.doesNotMatch(JSON.stringify(answer), unreadable, "an unreadable asset is neither listed nor counted");
  const byTitle = await p.ask("Which assets serve the Adviser book review use case?");
  assert.deepEqual(byTitle.citations.map((c) => c.product.id).sort(), serving.map((p) => p.id).sort());
});

test("without the use-case rule the serving assets would be cut by the asset cap", () => {
  const body = { question: "What data assets are related to the AUM use case?", domain: "All data assets" };
  const readable = products.filter((p) => p.unit_id === "wealth" && p.id !== hiddenServing.id);
  const { candidates, required } = agentCandidates(readable, body, productScope(readable, body));
  assert.deepEqual([...required].map((p) => p.id), serving.map((p) => p.id));
  assert.ok(budgeted(candidates, new Set()).filter((item) => required.has(item.product)).length < serving.length);
  assert.equal(budgeted(candidates, new Set(), agentBudget, required).filter((item) => required.has(item.product)).length, serving.length);
  assert.equal(budgeted(candidates, new Set(), { assets: 8, characters: 3000 }, required).every((item) => required.has(item.product)), true, "the character budget still holds");
});

test("the Meridian AUM question lists the asset serving the adviser book use case (req. 6)", async () => {
  const meridianFile = fileURLToPath(new URL("../../../examples/meridian-portal/catalogue.yaml", import.meta.url));
  const meridian = (await openFileCatalogueSource(meridianFile, { onInvalidBadge: () => {} }).load()).products;
  const seen = [];
  const repository = { listProducts: async () => meridian, publication: async () => [], promptDirection: async () => ({ text: "" }) };
  const ask = openProviders({ PORTAL_ASK_PROVIDER: "portal", PORTAL_ASK_MODEL: "gemini-2.5-flash", PORTAL_ASK_MODEL_PROVIDER: "mock" }, undefined, "portal", repository, { reply: (input) => { seen.push(input); return careful(input); } }).ask;
  const answer = await ask.run({ portalIdentity: { units: [...new Set(meridian.map((p) => p.unit_id))] } }, { domain: "All data assets", question: "What data assets are related to the AUM use case?" });
  assert.equal(answer.behaviour, "catalogue");
  assert.equal(answer.answer_text, "One asset serves the Adviser book review use case: Aum Month End.");
  assert.deepEqual(answer.citations.map((c) => c.product.id), ["wealth.AUM_MNTH_END_FACT_1"]);
});

test("a question about an asset's use cases lists them (req. 6)", async () => {
  const answer = await portal().ask("What use cases does Household Valuations serve?");
  assert.equal(answer.answer_text, "Household Valuations serves two use cases: Adviser book review and Liquidity reporting.");
  assert.deepEqual(answer.citations.map((c) => c.product.id), [serving[0].id]);
});

test("a use case or term with no readable asset gets the catalogue-alone message, and a scoped chat lists only its scope (req. 6, 7)", async () => {
  const p = portal();
  for (const question of ["What data assets are related to the Treasury stress use case?", "What data assets are related to the Private book audit use case?", "What use cases does Draft Valuations serve?", "Which assets carry the business term Churn Propensity?"]) {
    const answer = await p.ask(question);
    assert.equal(answer.answer_text, catalogueAloneMessage, question);
    assert.doesNotMatch(JSON.stringify(p.seen.at(-1).catalogue), unreadable, question);
  }
  const scoped = await p.ask("What data assets are related to the AUM use case?", { productIds: [serving[1].id, serving[2].id, decoys[0].id] });
  assert.equal(scoped.answer_text, `Two assets serve the Adviser book review use case: ${serving[1].name} and ${serving[2].name}.`);
});

test("a business term or its initials finds the assets carrying it although their names lack the words (req. 7)", async () => {
  const readable = products.filter((p) => p.unit_id === "wealth" && p.id !== hiddenServing.id);
  for (const question of ["Which assets carry the Net Promoter Score?", "Which assets hold NPS?"]) {
    const body = { question, domain: "All data assets" };
    assert.ok(agentCandidates(readable, body, productScope(readable, body)).candidates.includes(survey), question);
    const answer = await portal().ask(question);
    assert.equal(answer.answer_text, "Survey Results carries the business term Net Promoter Score.", question);
    assert.deepEqual(answer.citations.map((c) => c.product.id), [survey.id]);
  }
  const aum = { question: "What data assets are related to the AUM use case?", domain: "All data assets" };
  assert.ok(agentCandidates(readable, aum, productScope(readable, aum)).candidates.includes(serving[0]), "AUM finds the use case by the initials of its objective");
});

// Requirement 8 directly on the agent: the three readable serving assets and the survey are given; the hidden draft
// asset is known to the portal but not given.
const given = budgeted([serving[0], serving[1], serving[2], survey], new Set());
const plainFields = asset("wealth.PLAIN", "Plain Register", { fields: ["term", "Division", "status", "name"].map((name) => ({ name, business_name: name, description: name, terms: [name] })) });
const others = [hiddenServing, plainFields, ...decoys];
const summary = (text, ids = [serving[0].id, serving[1].id, serving[2].id], extra = {}) => ({ statements: [{ product_ids: ids, text, ...extra }] });
const agent = (reply) => catalogueAgent(mockAskModel(reply), given, { question: "Which assets serve the adviser book review?" }, { metadata: {} }, undefined, "", undefined, [], others);
for (const [name, reply, passes] of [
  ["a summary naming only given facts, with its count, is shown", summary("Three assets serve the Adviser book review use case: Household Valuations, Adviser Roster and Book Snapshots."), true],
  ["a summary naming a given field, owner and term is shown", summary("Survey Results is owned by wealth_office and Ines Hale; its Survey score field (score) carries Net Promoter Score.", [survey.id]), true],
  ["a given asset named in the text is cited too", summary("Household Valuations and Adviser Roster serve the Adviser book review use case.", [serving[0].id]), true],
  ["a wrong count is refused", summary("Two assets serve the Adviser book review use case: Household Valuations, Adviser Roster and Book Snapshots."), false],
  ["an asset the catalogue does not hold is refused", summary("Household Valuations and Hidden Holdings serve it."), false],
  ["an asset known but not given (unpublished) is refused", summary("Draft Valuations also serves the Adviser book review use case."), false],
  ["an asset known but not given (readable, not retrieved) is refused", summary("Planning Note 3 also serves it."), false],
  ["an owner of an asset not given is refused", summary("The use case is owned by draft_office."), false],
  ["an owner the catalogue does not hold is refused", summary("Household Valuations is owned by Jane Roe."), false],
  ["a field the catalogue does not hold is refused", summary("Household Valuations holds aum_total_amt."), false],
  ["a use case the catalogue does not hold is refused", summary("Household Valuations serves the Liquidity Stress use case."), false],
  ["a business term the catalogue does not hold is refused", summary("Survey Results carries Customer Effort Score.", [survey.id]), false],
  ["a figure is refused", summary("The three assets hold 4.2 billion in assets under management."), false],
  ["a cited asset that was not given is refused", summary("Draft Valuations serves it.", [hiddenServing.id]), false],
  ["a field that is not the cited asset's is refused", summary("Household identifier.", [serving[0].id], { field: "score" }), false],
  ["an owner the catalogue does not hold, in lowercase, is refused", summary("household valuations is owned by jane roe."), false],
  ["a use case the catalogue does not hold, in lowercase, is refused", summary("Household Valuations serves the liquidity stress testing use case."), false],
  ["a field the catalogue does not hold, in lowercase, is refused", summary("Household Valuations holds a total balance field."), false],
  ["a camelCase field the catalogue does not hold is refused", summary("Household Valuations holds aumTotalAmt."), false],
  ["a hyphenated field the catalogue does not hold is refused", summary("Household Valuations holds aum-total-amt."), false],
  ["an owner the catalogue does not hold, after belongs to, is refused", summary("Household Valuations belongs to jane roe.", [serving[0].id]), false],
  ["an owner the catalogue does not hold, after held by, is refused", summary("Household Valuations is held by jane roe.", [serving[0].id]), false],
  ["a term the catalogue does not hold, after the term, is refused", summary("Household Valuations carries the term churn propensity.", [serving[0].id]), false],
  ["a term the catalogue does not hold, carried, is refused", summary("Household Valuations carries churn propensity.", [serving[0].id]), false],
  ["a term the catalogue does not hold, after carries the business terms, is refused", summary("Household Valuations carries the business terms churn propensity and household identifier.", [serving[0].id]), false],
  ["a use case the catalogue does not hold, served, is refused", summary("Household Valuations serves treasury stress.", [serving[0].id]), false],
  ["fields the catalogue does not hold, held, are refused", summary("Household Valuations holds revenue, balance and margin.", [serving[0].id]), false],
  ["a given term, carried in lowercase, passes", summary("Survey Results carries the term net promoter score.", [survey.id]), true],
  ["a given use case, served in lowercase, passes", summary("Household Valuations serves adviser book review and liquidity reporting.", [serving[0].id]), true],
  ["a given field, held in lowercase, passes", summary("Household Valuations holds the household identifier.", [serving[0].id]), true],
  ["a count that does not match the names listed is refused", summary("Three assets serve the Adviser book review use case: Household Valuations and Adviser Roster."), false],
  ["a wrong count in a later statement is refused", { statements: [summary("Three assets serve the Adviser book review use case: Household Valuations, Adviser Roster and Book Snapshots.").statements[0], { product_ids: [serving[0].id], text: "Three assets serve the Liquidity reporting use case, including Household Valuations." }] }, false],
  ["a count of assets that counts something else is refused", summary("Two assets serve it: Household Valuations (Adviser book review, Liquidity reporting).", [serving[0].id]), false],
  ["a right count of use cases passes", summary("Household Valuations serves two use cases: Adviser book review and Liquidity reporting.", [serving[0].id]), true],
  ["ordinary words that are another asset's one-word fields pass", summary("Survey Results carries the business term Net Promoter Score; its status, name and division are not recorded.", [survey.id]), true],
  ["possessives pass", summary("Household Valuations' use cases are Adviser book review and Liquidity reporting; Survey Results's Survey score field carries Net Promoter Score.", [serving[0].id, survey.id]), true],
  ["ordinary sentence openers pass", summary("Based on the catalogue, Household Valuations serves Adviser book review. Several assets do, e.g. Adviser Roster. Currently, Book Snapshots does too.", [serving[0].id, serving[1].id, serving[2].id]), true],
  ["a title-cased generic noun after a name passes", summary("The Household Valuations Asset serves the Adviser Book Review Use Case.", [serving[0].id]), true],
  ["a steward the catalogue does not hold, opening a sentence, is refused", summary("Mallory is the steward of Household Valuations.", [serving[0].id]), false],
  ["a source the catalogue does not hold, opening a sentence, is refused", summary("Bloomberg feeds Household Valuations.", [serving[0].id]), false],
  ["a steward the catalogue does not hold, opening a sentence in lowercase, is refused", summary("Household Valuations is listed. mallory is the data domain owner.", [serving[0].id]), false],
  ["a given steward and owner, opening sentences, pass", summary("Ines Hale is the steward of Household Valuations. wealth_office owns it.", [serving[0].id]), true],
  ["an ordinary opener before a name passes", summary("With Household Valuations, advisers see month-end assets under management.", [serving[0].id]), true],
  ["a table the catalogue does not hold, in lowercase, is refused", summary("Household Valuations feeds the shadow ledger table.", [serving[0].id]), false],
  ["a view the catalogue does not hold, in lowercase, is refused", summary("Household Valuations reads the shadow ledger view.", [serving[0].id]), false],
]) test(`requirement 8: ${name}`, async () => {
  const answer = await agent(reply);
  if (!passes) return assert.equal(answer, null);
  assert.equal(answer.behaviour, "catalogue");
  assert.deepEqual(answer.figures, []);
  for (const citation of answer.citations) assert.ok(given.some((item) => item.product.id === citation.product.id));
  if (name.startsWith("a given asset named")) assert.deepEqual(answer.citations.map((c) => c.product.id), [serving[0].id, serving[1].id]);
});

// Review m2: each statement's numbers are checked against that statement's own assets, not the whole reply's.
test("review m2: a statement borrowing a number from another statement's asset is refused", async () => {
  const fast = asset("wealth.FAST", "Fast Ledger", { refresh_cadence: "Every 6 hours" });
  const slow = asset("wealth.SLOW", "Slow Ledger", { refresh_cadence: "Daily" });
  const ask = (statements) => catalogueAgent(mockAskModel(() => ({ statements })), budgeted([fast, slow], new Set()), { question: "How often do the ledgers refresh?" }, { metadata: {} });
  const own = { product_ids: [fast.id], text: "Fast Ledger refreshes every 6 hours." };
  assert.equal((await ask([own])).answer_text, "Fast Ledger refreshes every 6 hours.");
  assert.equal(await ask([own, { product_ids: [slow.id], text: "Slow Ledger refreshes every 6 hours." }]), null);
});

test("a refused summary is not shown: an owners question gets the owners answer, any other the catalogue-alone message (req. 8, 5)", async () => {
  const invented = () => summary("Household Valuations is owned by Jane Roe.", [serving[0].id]);
  const p = portal(invented);
  const owners = await p.ask("Who owns Household Valuations?");
  assert.equal(owners.answer_text, catalogueAsk(products.filter((x) => x.unit_id === "wealth" && x.id !== hiddenServing.id), { domain: "All data assets", question: "Who owns Household Valuations?" }).answer_text);
  assert.equal(owners.answer_text, "Household Valuations: Data domain owner: wealth_office; Data steward: Ines Hale.");
  assert.doesNotMatch(JSON.stringify(owners), /Jane Roe/);
  const other = await p.ask("Which assets serve the adviser book review?");
  assert.equal(other.answer_text, catalogueAloneMessage);
});

test("review M3: every asset serving a named use case is sent, in a short context where the whole one would overrun", () => {
  const big = serving.map((p) => ({ ...p, fields: Array.from({ length: 60 }, (_v, n) => ({ name: `col_${n}`, business_name: `Column ${n}`, description: "A long description of a column. ".repeat(4), terms: [] })) }));
  const kept = budgeted([...decoys, ...big], new Set(), { assets: 8, characters: 20000 }, new Set(big));
  assert.deepEqual(kept.filter((item) => big.includes(item.product)).map((item) => item.product.id), big.map((p) => p.id));
  assert.ok(kept.some((item) => item.context.fields.length === 0 && item.context.text === compactProduct(item.product).text), "an overrunning asset is sent short");
  assert.ok(kept.reduce((sum, item) => sum + JSON.stringify(item.context).length, 0) <= 20000);
  assert.ok(compactProduct(big[0]).text.includes("Use case: Adviser book review"));
});

test("review M7: without a model, the rules list the assets serving a use case or carrying a term, and an asset's use cases", async () => {
  const readable = products.filter((p) => p.unit_id === "wealth" && p.id !== hiddenServing.id);
  const listed = catalogueListing(readable, "What data assets are related to the AUM use case?");
  assert.equal(listed.text, `9 assets serve the Adviser book review use case: ${listOf(servingNames)}.`);
  assert.equal(catalogueListing(readable, "Which assets carry the business term Net Promoter Score?").text, "1 asset carries the business term Net Promoter Score: Survey Results.");
  assert.equal(catalogueListing(readable, "What use cases does Household Valuations serve?").text, "Household Valuations serves 2 use cases: Adviser book review and Liquidity reporting.");
  assert.equal(catalogueListing(readable, "What use cases does Draft Valuations serve?"), null);
  assert.equal(catalogueListing(readable, "What is AUM?"), null, "an objective matches only a question about a use case");
  const ask = (question) => openProviders({ PORTAL_ASK_PROVIDER: "portal" }, undefined, "portal", { listProducts: async () => products, publication: async (ids) => ids.map((id) => ({ product_id: id, published: id !== hiddenServing.id })), promptDirection: async () => ({ text: "" }) }).ask.run({ portalIdentity: { units } }, { domain: "All data assets", question });
  const answer = await ask("What data assets are related to the AUM use case?");
  assert.equal(answer.behaviour, "catalogue");
  assert.equal(answer.answer_text, listed.text);
  assert.doesNotMatch(JSON.stringify(answer), unreadable);
  assert.deepEqual(answer.history.at(-1).products, serving.map((p) => p.id));
  assert.equal((await ask("What data assets are related to the Private book audit use case?")).answer_text, catalogueAloneMessage);
  const refused = portal(() => summary("Household Valuations is owned by Jane Roe.", [serving[0].id]));
  assert.equal((await refused.ask("Which assets serve the Adviser book review use case?")).answer_text, `9 assets serve the Adviser book review use case: ${listOf(servingNames)}.`);
});

// Review M1 (req. 6, 7): a model's list for a question the rules list is shown only where it is the rules' list. Each
// refused list below passes grounding alone: everything it names is in the catalogue the model was given.
const ledgerClose = asset("wealth.CLOSE", "Close Ledger", { use_cases: [{ id: "uc-ledger-close", title: "Ledger close", objective: "Finance closes the month." }] });
test("review M1: a correct but incomplete use-case list is refused, and the complete list is shown", async () => {
  const subset = await portal(() => summary("Three assets serve the Adviser book review use case: Household Valuations, Adviser Roster and Book Snapshots.")).ask("What data assets are related to the AUM use case?");
  assert.equal(subset.answer_text, `9 assets serve the Adviser book review use case: ${listOf(servingNames)}.`);
  assert.equal(subset.phrased_by, "catalogue");
});
test("review M1: an asset's incomplete use-case list is refused", async () => {
  const uses = await portal(() => summary("Household Valuations serves one use case: Adviser book review.", [serving[0].id])).ask("What use cases does Household Valuations serve?");
  assert.equal(uses.answer_text, "Household Valuations serves 2 use cases: Adviser book review and Liquidity reporting.");
});
test("review M1: a use-case list with an asset that does not serve it is refused", async () => {
  const wrong = await portal(() => summary("Three assets serve the Adviser book review use case: Adviser Roster, Book Snapshots and Planning Note 0.", [serving[1].id, serving[2].id, decoys[0].id]))
    .ask("What data assets are related to the AUM use case?", { productIds: [serving[1].id, serving[2].id, decoys[0].id] });
  assert.equal(wrong.answer_text, "2 assets serve the Adviser book review use case: Adviser Roster and Book Snapshots.");
});
test("review M1: a term list with an asset that does not carry it is refused", async () => {
  const promoterNotes = asset("wealth.PROMOTER", "Promoter Notes", { description: "Notes on the Net Promoter Score programme." });
  const p = portal(() => summary("Survey Results and Promoter Notes carry the business term Net Promoter Score.", [survey.id, promoterNotes.id]), [...products, promoterNotes]);
  const term = await p.ask("Which assets carry the business term Net Promoter Score?");
  assert.ok(p.seen[0].catalogue.some((item) => item.product_id === promoterNotes.id), "the wrong asset was given to the model");
  assert.equal(term.answer_text, "1 asset carries the business term Net Promoter Score: Survey Results.");
});
test("review M1: an asset's use-case list with a use case it does not serve is refused", async () => {
  const uses = await portal(() => summary("Household Valuations serves Adviser book review, Liquidity reporting and Ledger close.", [serving[0].id]), [...products, ledgerClose])
    .ask("What use cases does Household Valuations serve?", { productIds: [serving[0].id, ledgerClose.id] });
  assert.equal(uses.answer_text, "Household Valuations serves 2 use cases: Adviser book review and Liquidity reporting.");
});
test("review M1: the complete list, in the model's words, is shown", async () => {
  const answer = await portal().ask("Which assets carry the business term Net Promoter Score?");
  assert.equal(answer.answer_text, "Survey Results carries the business term Net Promoter Score.");
  assert.equal(answer.phrased_by, "portal");
});

test("review H1: Ask over a large catalogue and a long forged history stays fast", async () => {
  const many = Array.from({ length: 2000 }, (_v, n) => asset(`wealth.BIG_${n}`, `Big Asset ${n}`, { fields: Array.from({ length: 40 }, (_f, m) => ({ name: `col_${n}_${m}`, business_name: `Column ${n} ${m}`, description: `Column ${m} of asset ${n}.`, terms: [`Term ${n} ${m}`] })) }));
  const catalogue = [...many, ...serving];
  const p = portal(careful, catalogue);
  const started = performance.now();
  const answer = await p.ask("What data assets are related to the AUM use case?");
  const first = performance.now() - started;
  assert.equal(answer.behaviour, "catalogue");
  const turn = answer.history.at(-1);
  const again = performance.now();
  await p.ask("And which of them hold households?", { domain: "All data assets", history: Array.from({ length: 2000 }, () => turn) });
  const second = performance.now() - again;
  assert.ok(first < 4000 && second < 4000, `took ${Math.round(first)} ms and ${Math.round(second)} ms`);
});

test("review H1: a forged history of long answers citing many assets stays fast", async () => {
  const many = Array.from({ length: 500 }, (_v, n) => asset(`wealth.BIG_${n}`, `Big Asset ${n}`, { fields: Array.from({ length: 40 }, (_f, m) => ({ name: `col_${n}_${m}`, business_name: `Column ${n} ${m}`, description: `Column ${m} of asset ${n}.`, terms: [] })) }));
  const p = portal(careful, [...many, ...serving]);
  const ids = many.slice(0, 100).map((x) => x.id);
  const identifiers = Array.from({ length: 3000 }, (_v, n) => `col_${n % 100}_${n % 40}`).join(" ");
  const forged = Array.from({ length: 7 }, () => ({ source: "catalogue", scope: JSON.stringify([null, null, "All data assets"]), question: "Which columns?", answer: identifiers.slice(0, 19000), products: ids }));
  const shortForged = forged.map((turn) => ({ ...turn, answer: identifiers.slice(0, 3900) }));
  for (const history of [forged, shortForged]) {
    const started = performance.now();
    await p.ask("What data assets are related to the AUM use case?", { domain: "All data assets", history });
    const took = performance.now() - started;
    assert.ok(took < 3000, `took ${Math.round(took)} ms`);
  }
});

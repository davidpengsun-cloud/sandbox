import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { openFileCatalogueSource } from "../src/catalogue-source/file.js";
import { openProviders } from "../src/providers.js";
import { MAX_CATALOGUE_TURNS, catalogueAloneMessage, fallbackNotice } from "../src/knowledge.js";

// #756: Discover's Ask answering from the catalogue (Context unused or unreachable) answers a follow-up with the
// chat's earlier turns as context, only what the person may read, and says plainly when the catalogue cannot answer.
const meridianFile = fileURLToPath(new URL("../../../examples/meridian-portal/catalogue.yaml", import.meta.url));
const meridian = (await openFileCatalogueSource(meridianFile, { onInvalidBadge: () => {} }).load()).products;
const units = [...new Set(meridian.map((p) => p.unit_id))];
const NNA = "wealth.F_NNA_FIN";
const modelEnv = { PORTAL_ASK_MODEL: "gemini-2.5-flash", PORTAL_ASK_MODEL_PROVIDER: "mock" };

// The mock model plays a careful catalogue model: "What is NNA?" is answered from the NNA view; the follow-up "Is that
// the only one definition?" names no subject, so it is answered only when the chat's history says it is about NNA and
// the NNA view was retrieved for it. Its answers summarise in its own words.
function model(seen) {
  return (input) => {
    seen.push(input);
    const hasNna = input.catalogue.some((item) => item.product_id === NNA);
    if (/^What is NNA/.test(input.question) && hasNna) return { statements: [{ product_ids: [NNA], field: "NNA_AM", text: "NNA is Net New Assets; the view holds the Net new assets amount." }] };
    if (/only one definition/.test(input.question) && hasNna && input.history?.some((turn) => /NNA/.test(turn.question))) return { statements: [{ product_ids: [NNA], field: "NNA_AM", text: "The catalogue records one NNA definition here: Net new assets amount." }] };
    return { statements: [] };
  };
}

function portal({ hidden = [], kge } = {}) {
  const seen = [];
  const repository = { listProducts: async () => meridian, publication: async (ids) => ids.map((id) => ({ product_id: id, published: !hidden.includes(id) })), promptDirection: async () => ({ text: "" }) };
  const env = kge ? { PORTAL_ASK_PROVIDER: "kge", ...modelEnv } : { PORTAL_ASK_PROVIDER: "portal", ...modelEnv };
  const ask = openProviders(env, kge, kge ? "kge" : "portal", repository, { reply: model(seen) }).ask;
  return { seen, ask: (body, identity = { units }) => ask.run({ portalIdentity: { ...identity } }, body) };
}

const first = async (p, body = { domain: "All data assets" }) => p.ask({ ...body, question: "What is NNA?" });
const followUp = "Is that the only one definition?";

test("a follow-up after a catalogue answer is answered with the earlier question and answer as its context (req. 1)", async () => {
  const p = portal();
  const answer = await first(p);
  assert.equal(answer.behaviour, "catalogue");
  assert.equal(answer.provider, "portal");
  assert.equal(answer.answer_text, "NNA is Net New Assets; the view holds the Net new assets amount.");
  assert.deepEqual(answer.history, [{ source: "catalogue", scope: JSON.stringify([null, null, "All data assets"]), question: "What is NNA?", answer: answer.answer_text, products: [NNA] }]);
  const follow = await p.ask({ domain: "All data assets", question: followUp, history: answer.history });
  assert.equal(follow.behaviour, "catalogue");
  assert.match(follow.answer_text, /one NNA definition/);
  assert.deepEqual(follow.citations.map((c) => c.product.id), [NNA]);
  const input = p.seen.at(-1);
  assert.deepEqual(input.history, [{ question: "What is NNA?", answer: answer.answer_text }]);
  assert.equal(input.catalogue[0].product_id, NNA);
  assert.deepEqual(follow.history.map((turn) => turn.question), ["What is NNA?", followUp]);
  const alone = await p.ask({ domain: "All data assets", question: followUp });
  assert.equal(alone.answer_text, catalogueAloneMessage);
});

test("a new chat starts with no history, another scope's turns are not used, and the turns are bounded (req. 2)", async () => {
  const p = portal();
  const answer = await first(p);
  await p.ask({ domain: "All data assets", question: followUp });
  assert.equal(Object.hasOwn(p.seen.at(-1), "history"), false);
  const scoped = await p.ask({ productId: NNA, question: followUp, history: answer.history });
  assert.equal(Object.hasOwn(p.seen.at(-1), "history"), false);
  assert.equal(scoped.answer_text, catalogueAloneMessage);
  assert.deepEqual(scoped.history, []);
  const kgeTurn = { turn_id: "t1", question: "What is NNA?", plan: { measure: "nna" } };
  await p.ask({ domain: "All data assets", question: followUp, history: [kgeTurn] });
  assert.equal(Object.hasOwn(p.seen.at(-1), "history"), false);
  const long = Array.from({ length: MAX_CATALOGUE_TURNS + 2 }, (_, n) => ({ ...answer.history[0], question: `What is NNA? (${n})` }));
  const bounded = await p.ask({ domain: "All data assets", question: followUp, history: long });
  assert.equal(MAX_CATALOGUE_TURNS, 8);
  assert.deepEqual(p.seen.at(-1).history.map((turn) => turn.question), long.slice(-(MAX_CATALOGUE_TURNS - 1)).map((turn) => turn.question));
  assert.equal(bounded.history.length, MAX_CATALOGUE_TURNS);
});

test("a follow-up never brings an asset the person may not read into its context or answer (req. 3)", async () => {
  const p = portal();
  const answer = await first(p);
  const withoutWealth = { units: units.filter((unit) => unit !== "wealth") };
  for (const [label, run] of [
    ["unit no longer readable", () => p.ask({ domain: "All data assets", question: followUp, history: answer.history }, withoutWealth)],
    ["asset unpublished", () => portal({ hidden: [NNA] }).ask({ domain: "All data assets", question: followUp, history: answer.history })],
  ]) {
    const seenBefore = p.seen.length;
    const follow = await run();
    assert.equal(follow.answer_text, catalogueAloneMessage, label);
    assert.doesNotMatch(JSON.stringify(follow), /NNA|Net new assets/i, label);
    for (const input of p.seen.slice(seenBefore)) assert.doesNotMatch(JSON.stringify(input), /NNA|Net new assets/i, label);
  }
  const exclusions = meridian.find((product) => product.id === "wealth.NNA_EXCL_1");
  const hiding = portal({ hidden: [exclusions.id] });
  for (const [label, turn, returned] of [
    ["an answer naming what the catalogue does not hold", { ...answer.history[0], answer: "Hidden Holdings defines NNA." }, true],
    ["an answer naming an asset no longer readable", { ...answer.history[0], answer: `NNA is defined in ${exclusions.name} too.` }, true],
    ["a turn citing an asset no longer readable", { ...answer.history[0], products: [NNA, exclusions.id] }, false],
    ["a turn citing an asset that does not exist", { ...answer.history[0], products: [NNA, "wealth.NO_SUCH_ASSET"] }, false],
    ["a turn citing nothing", { ...answer.history[0], products: [] }, false],
  ]) {
    const follow = await hiding.ask({ domain: "All data assets", question: followUp, history: [turn] });
    assert.equal(Object.hasOwn(hiding.seen.at(-1), "history"), false, label);
    assert.doesNotMatch(JSON.stringify(hiding.seen.at(-1)), new RegExp(`Hidden Holdings|${exclusions.name}`), label);
    assert.equal(follow.history.length, returned ? 1 : 0, label);
  }
  // Which turns come back depends on the cited IDs alone: a turn naming an unreadable asset and one naming an unknown
  // one come back alike, so the history cannot tell the person whether an asset they may not read exists.
  const named = async (text) => (await hiding.ask({ domain: "All data assets", question: followUp, history: [{ ...answer.history[0], answer: text }] })).history;
  assert.deepEqual((await named(`See ${exclusions.name}.`)).map((turn) => turn.products), (await named("See Unknown Ledger.")).map((turn) => turn.products));
  assert.deepEqual((await named(`See ${exclusions.fields[0].name}.`)).length, (await named("See col_9_9.")).length);
  const declined = await p.ask({ domain: "All data assets", question: "Who owns Hidden Holdings?", history: answer.history }, withoutWealth);
  assert.doesNotMatch(JSON.stringify(declined), /Hidden Holdings|NNA/);
});

// Review m1 (req. 3): an earlier turn's question reaches the model only where it names nothing outside the assets the
// turn cites, as the person may read them now; a name unknown and a name unreadable are treated alike.
test("an earlier question naming what the cited assets do not hold is not sent to the model; its answer is (req. 3)", async () => {
  const p = portal();
  const answer = await first(p);
  const exclusions = meridian.find((product) => product.id === "wealth.NNA_EXCL_1");
  const hiding = portal({ hidden: [exclusions.id] });
  for (const question of [`Is NNA defined in ${exclusions.name}, stewarded by ${exclusions.product_owner}?`, "Is NNA defined in Secret Ledger, stewarded by vault_team?"]) {
    await hiding.ask({ domain: "All data assets", question: followUp, history: [{ ...answer.history[0], question }] });
    assert.deepEqual(hiding.seen.at(-1).history, [{ answer: answer.answer_text }], question);
    assert.doesNotMatch(JSON.stringify(hiding.seen.at(-1)), new RegExp(`${exclusions.name}|Secret Ledger|vault_team`), question);
  }
  await hiding.ask({ domain: "All data assets", question: followUp, history: answer.history });
  assert.deepEqual(hiding.seen.at(-1).history, [{ question: "What is NNA?", answer: answer.answer_text }]);
});

test("where the catalogue cannot answer, the message says what Ask is doing and what needs Context (req. 4)", async () => {
  const answer = await portal().ask({ question: "What was total net new assets last month?" });
  assert.equal(answer.behaviour, "abstain_catalogue_only");
  assert.equal(answer.answer_text, "Ask is answering from the readable catalogue, without Context (the graph), and the catalogue cannot answer this question. From the catalogue, Ask can describe assets, name their owners and fields, and list the assets that serve a use case or carry a business term. Data, figures and a business term's full list of declared meanings need Context.");
  assert.doesNotMatch(answer.answer_text, /Catalogue only|error/i);
  assert.deepEqual(answer.figures, []);
});

test("Ask through Context is unchanged: KGE gets only its own history, and the outage notice still shows (req. 5)", async () => {
  const sent = [];
  const kgeHistory = [{ turn_id: "t1", question: "Total NNA?", plan: { measure: "nna" } }];
  const kge = { request: async (_req, path, options) => {
    sent.push({ path, body: JSON.parse(options.body) });
    return Response.json({ answer_text: "From Context", behaviour: "figure", history: [...kgeHistory, { turn_id: "t2" }] });
  } };
  const p = portal({ kge });
  const catalogueHistory = (await portal().ask({ domain: "All data assets", question: "What is NNA?" })).history;
  const mixed = await p.ask({ domain: "All data assets", question: "And by month?", history: [...kgeHistory, ...catalogueHistory] });
  assert.deepEqual(sent.at(-1), { path: "/assist", body: { question: "And by month?", history: kgeHistory } });
  assert.equal(mixed.provider, "kge");
  assert.deepEqual(mixed.history, [...kgeHistory, { turn_id: "t2" }]);
  await p.ask({ domain: "All data assets", question: "And by month?", history: catalogueHistory });
  assert.deepEqual(sent.at(-1).body, { question: "And by month?" });
  await p.ask({ domain: "All data assets", question: "And by month?", history: kgeHistory });
  assert.deepEqual(sent.at(-1).body, { question: "And by month?", history: kgeHistory });

  const searching = portal({ kge: { request: async () => Response.json({ answer_text: "", behaviour: "search", history: kgeHistory }) } });
  const handed = await searching.ask({ domain: "All data assets", question: "What is NNA?" });
  assert.equal(handed.behaviour, "catalogue");
  assert.equal(Object.hasOwn(handed, "history"), false);

  const down = portal({ kge: { request: async () => { throw new TypeError("KGE stopped"); } } });
  const outage = await down.ask({ domain: "All data assets", question: "What is NNA?" }, { units, fallback: true });
  assert.equal(outage.notice, fallbackNotice);
  assert.equal(outage.fallback, true);
  assert.equal(outage.behaviour, "catalogue");
});

// Review M2 (req. 5): an answer from the catalogue during a Context outage keeps Context's history, unchanged and first,
// whether the catalogue answers or declines, so the Context thread resumes when Context is back.
test("Context's history survives a fallback turn, answered and declined, within the turn bound (req. 5)", async () => {
  const sent = [];
  let up = false;
  const kge = { request: async (_req, path, options) => {
    if (!up) throw new TypeError("KGE stopped");
    sent.push(JSON.parse(options.body));
    return Response.json({ answer_text: "From Context", behaviour: "figure", history: [] });
  } };
  const p = portal({ kge });
  const kgeHistory = [{ turn_id: "t1", question: "Total NNA?", plan: { measure: "nna" } }, { turn_id: "t2", question: "And by month?", plan: { measure: "nna" } }];
  const down = { units, fallback: true };
  const answered = await p.ask({ domain: "All data assets", question: "What is NNA?", history: kgeHistory }, down);
  assert.equal(answered.fallback, true);
  assert.equal(answered.behaviour, "catalogue");
  assert.deepEqual(answered.history.slice(0, 2), kgeHistory);
  assert.deepEqual(answered.history.slice(2).map((turn) => [turn.source, turn.question]), [["catalogue", "What is NNA?"]]);
  const declined = await p.ask({ domain: "All data assets", question: "What was total net new assets last month?", history: answered.history }, down);
  assert.equal(declined.answer_text, catalogueAloneMessage);
  assert.deepEqual(declined.history, answered.history);
  const empty = await p.ask({ domain: "All data assets", question: "What was total net new assets last month?", history: kgeHistory }, down);
  assert.deepEqual(empty.history, kgeHistory);
  up = true;
  await p.ask({ domain: "All data assets", question: "And by unit?", history: declined.history });
  assert.deepEqual(sent.at(-1), { question: "And by unit?", history: kgeHistory });
  up = false;
  const long = Array.from({ length: MAX_CATALOGUE_TURNS - 1 }, (_v, n) => ({ turn_id: `t${n}`, question: "Total NNA?" }));
  const bounded = await p.ask({ domain: "All data assets", question: "What is NNA?", history: [...long, ...answered.history.slice(2)] }, down);
  assert.equal(bounded.history.length, MAX_CATALOGUE_TURNS);
  assert.deepEqual(bounded.history.slice(0, MAX_CATALOGUE_TURNS - 1), long);
  assert.equal(bounded.history.at(-1).question, "What is NNA?");
});

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { NOT_OFFERED, cerebroAgent } from "../src/cerebro/agent.js";
import { beforeAsk } from "../src/cerebro/beforeAsk.js";
import { memoryStore, openConversations } from "../src/conversations/index.js";
import { onlyUnderOf, optionsOf } from "../src/cerebro/meaning.js";
import { QUESTIONS, acceptPicks, completedQuestion, questionsCard, visibleGroups } from "../src/cerebro/questions.js";
import { kgeStub, standIn, stepReads } from "./fixtures/cerebro-stand-in.js";

// #709 requirement 14: the card's option filter, which #707 built on sample data (questions.js: an option's `when`), is
// wired to the dependency KGE states (beforeAsk.js conditioned). The readings are KGE's own, recorded from its test pack
// with a dependency declared (tests/term_family_pack.py with_dependencies, an insurance pack with none of the demo
// client's names) by tests/integration/test_term_families_served.py, which fails if KGE no longer gives them: the two
// sides hold one contract. Nothing here, or in the code it tests, names a term, a dimension or a pack.
const RECORDED = JSON.parse(readFileSync(new URL("./fixtures/option-dependency-readings.json", import.meta.url), "utf8")).readings;
const readingOf = (question) => structuredClone(RECORDED.find((reading) => reading.question === question));
const ZONED = "What was TIV by zone for June 2025?";
const TWO_FAMILIES = "What was premium and TIV for June 2025?";
const POLICY_ZONE = "Line of business: PROP, GL, AUTO or WC";
const INSURED_ZONE = "Two-letter code of the state the risk is written in";

const stepOf = (question, { reading = readingOf(question), ...options } = {}) => beforeAsk(question, {
  call: { reading: async () => ({ value: reading }), meanings: async () => ({ value: {} }), filters: async () => ({ value: { hits: [] } }) }, ...options });
const group = (step, kind, at = 0) => step.groups.filter((each) => each.kind === kind)[at];
const offered = (card, picks, id) => visibleGroups(card, picks).groups.find((each) => each.id === id)?.options.map((option) => option.label);

test("#709 acceptance 14: with a dependency declared in a test pack, KGE states it, and the card hides an option until a pick it depends on is made", async () => {
  const stated = readingOf(ZONED).open_items.find((item) => item.item === "grouping").options;
  assert.deepEqual(stated.map((option) => option.only_under), [{ family: "insured-value", options: ["opening-tiv", "ceded-tiv"] }, undefined], "KGE states it, on the option it limits");
  const step = await stepOf(ZONED);
  assert.equal(step.kind, "open");
  const meaning = group(step, "meaning");
  const grouping = group(step, "grouping");
  assert.deepEqual([meaning.id, meaning.family, meaning.options.map((option) => option.id)], ["meaning", "insured-value", ["audited-tiv", "opening-tiv", "ceded-tiv"]]);
  assert.deepEqual(grouping.options.map(({ label, when }) => [label, when]), [
    [POLICY_ZONE, { group: "meaning", options: ["opening-tiv", "ceded-tiv"] }], [INSURED_ZONE, undefined]], "the card's own filter, from KGE's statement");
  const card = questionsCard(step.groups, ZONED);
  assert.ok(card, "one card holds the groups");
  assert.deepEqual(offered(card, {}, "grouping"), [INSURED_ZONE], "hidden before any pick");
  assert.deepEqual(offered(card, { meaning: "audited-tiv" }, "grouping"), [INSURED_ZONE], "hidden under a pick it is not valid for");
  for (const pick of ["opening-tiv", "ceded-tiv"]) assert.deepEqual(offered(card, { meaning: pick }, "grouping"), [POLICY_ZONE, INSURED_ZONE], `shown once ${pick} is picked`);
  const others = Object.fromEntries(visibleGroups(card, {}).groups.filter((each) => !["meaning", "grouping"].includes(each.id)).map((each) => [each.id, each.options[0].id]));
  assert.equal(acceptPicks(card, { ...others, meaning: "audited-tiv", grouping: "dimension-1" }), undefined, "a pick of the hidden option is refused by the server");
  const accepted = acceptPicks(card, { ...others, meaning: "opening-tiv", grouping: "dimension-1" });
  assert.ok(accepted, "and accepted once the pick it depends on is made");
  assert.match(completedQuestion(ZONED, accepted), /^What was Opening TIV by policy zone for /, "the picks' words go in the question's places");
});

test("#709 requirement 14: a meaning that depends on another family's pick is hidden until that pick, and the family it depends on is asked first", async () => {
  const step = await stepOf(TWO_FAMILIES);
  assert.deepEqual(step.groups.filter((each) => each.kind === "meaning").map((each) => [each.id, each.family]), [["meaning", "premium"], ["meaning-2", "insured-value"]]);
  const value = group(step, "meaning", 1);
  assert.deepEqual(value.options.map(({ id, when }) => [id, when]), [["audited-tiv", undefined], ["opening-tiv", undefined],
    ["ceded-tiv", { group: "meaning", options: ["reinstatement-premium"] }]]);
  const card = questionsCard(step.groups, TWO_FAMILIES);
  assert.ok(card);
  const ids = (picks) => visibleGroups(card, picks).groups.find((each) => each.id === "meaning-2").options.map((option) => option.id);
  assert.deepEqual(ids({}), ["audited-tiv", "opening-tiv"]);
  assert.deepEqual(ids({ meaning: "booked-premium" }), ["audited-tiv", "opening-tiv"]);
  assert.deepEqual(ids({ meaning: "reinstatement-premium" }), ["audited-tiv", "opening-tiv", "ceded-tiv"]);

  const turned = "What was TIV and premium for June 2025?";
  const reading = readingOf(TWO_FAMILIES);
  const place = (entry) => {
    const start = turned.indexOf(entry.text);
    return entry.text && start >= 0 ? { ...entry, start, end: start + entry.text.length } : entry;
  };
  const swapped = { bindings: reading.bindings.map(place).sort((a, b) => a.start - b.start), open_items: reading.open_items.map(place).sort((a, b) => a.start - b.start) };
  assert.deepEqual(swapped.open_items.map((item) => item.family.id), ["insured-value", "premium"], "the dependent family is named first in the question");
  const other = await stepOf(turned, { reading: swapped });
  assert.deepEqual(other.groups.filter((each) => each.kind === "meaning").map((each) => [each.id, each.family]), [["meaning", "premium"], ["meaning-2", "insured-value"]],
    "the card still asks the pick the option depends on first");
  assert.deepEqual(other.mentions.map((mention) => mention.family.id), ["premium", "insured-value"], "and its mentions keep the groups' order");
  assert.ok(questionsCard(other.groups, turned), "so the card holds");
});

test("#709 requirements 7 and 14: where the conversation already holds the pick, a dependent option is offered only where it is valid under it", async () => {
  const twoMore = () => {
    const reading = readingOf(ZONED);
    const grouping = reading.open_items.find((item) => item.item === "grouping");
    grouping.options.push({ label: "Underwriting region", phrases: ["by underwriting zone"] });
    return reading;
  };
  const under = async (id) => stepOf(ZONED, { reading: twoMore(), held: new Map([["insured-value", { id }]]) });
  const valid = await under("opening-tiv");
  assert.equal(group(valid, "meaning"), undefined, "the held pick asks no meaning");
  assert.deepEqual(group(valid, "grouping").options.map(({ label, when }) => [label, when]), [[POLICY_ZONE, undefined], [INSURED_ZONE, undefined], ["Underwriting region", undefined]]);
  const invalid = await under("audited-tiv");
  assert.deepEqual(group(invalid, "grouping").options.map((option) => option.label), [INSURED_ZONE, "Underwriting region"], "never offered under a pick it is not valid for");
  assert.deepEqual(invalid.held.map((each) => [each.family, each.id]), [["insured-value", "audited-tiv"]]);
});

test("#709 requirement 14: an option valid under none of the card's options is never offered, and a reading with no dependency gives the card it gave", async () => {
  const none = readingOf(ZONED);
  none.open_items.find((item) => item.item === "grouping").options[0].only_under.options = ["withdrawn-tiv"];
  none.open_items.find((item) => item.item === "grouping").options.push({ label: "Underwriting region", phrases: ["by underwriting zone"] });
  const dropped = await stepOf(ZONED, { reading: none });
  assert.deepEqual(group(dropped, "grouping").options.map(({ label, when }) => [label, when]), [[INSURED_ZONE, undefined], ["Underwriting region", undefined]]);

  const plain = readingOf(ZONED);
  for (const item of plain.open_items) for (const option of item.options) delete option.only_under;
  const [without, stated] = [await stepOf(ZONED, { reading: plain }), await stepOf(ZONED)];
  assert.ok(without.groups.every((each) => each.options.every((option) => !("when" in option) && !("only_under" in option))), "nothing is filtered where KGE states nothing");
  const unfiltered = stated.groups.map((each) => ({ ...each, options: each.options.map(({ when, ...option }) => option) }));
  assert.deepEqual(without.groups, unfiltered, "and the card is otherwise the same one");
  assert.deepEqual(stated.groups.flatMap((each) => each.options).filter((option) => "only_under" in option), [], "KGE's field never reaches the card");
});

test("#709 requirement 14: a Meaning group none of whose options could be offered is asked whole, and a stated dependency the portal cannot read is ignored", async () => {
  const reading = readingOf(TWO_FAMILIES);
  const value = reading.open_items.find((item) => item.family.id === "insured-value");
  for (const option of value.options) option.only_under = { family: "premium", options: ["withdrawn-premium"] };
  const step = await stepOf(TWO_FAMILIES, { reading });
  assert.deepEqual(group(step, "meaning", 1).options.map(({ id, when }) => [id, when]), [["audited-tiv", undefined], ["opening-tiv", undefined], ["ceded-tiv", undefined]]);
  assert.ok(questionsCard(step.groups, TWO_FAMILIES));

  assert.deepEqual(onlyUnderOf({ family: "premium", options: ["a", "a", 7, "not an id", "b"] }), { family: "premium", options: ["a", "b"] });
  for (const unread of [undefined, null, "premium", {}, { family: "premium" }, { family: "not an id", options: ["a"] }, { family: 7, options: ["a"] }, { options: ["a"] }]) {
    assert.equal(onlyUnderOf(unread), undefined);
  }
  assert.deepEqual(optionsOf([{ label: "Zone", only_under: { family: "premium" } }]), [{ label: "Zone" }]);
  assert.deepEqual(optionsOf([{ label: "Zone", only_under: { family: "premium", options: [] } }]), [{ only_under: { family: "premium", options: [] }, label: "Zone" }],
    "valid under nothing the person may pick");
});

test("#709 acceptance 14, through Cerebro's agent: the card the person is shown carries the filter, a pick of a hidden option is refused, and the valid picks reach ask", async () => {
  const conversations = openConversations({ store: memoryStore() });
  const kge = kgeStub((name) => (name === "ask" ? { value: { behaviour: "figure", answer_mode: "certified", answer_text: "Certified: it was USD 12.", sql: "SELECT 1", sql_certified: true } } : { value: {} }),
    { step: stepReads((question) => RECORDED.find((reading) => reading.question === question)) });
  const model = standIn((messages) => (messages.some((m) => m._getType() === "tool" && m.name === "ask") ? { say: "Done." } : { call: ["ask", { question: messages.findLast((m) => m._getType() === "human").content }] }));
  const run = cerebroAgent({ model, kge, conversations, retryAfterMs: 0 });
  const turn = async (thread, sent) => {
    const events = [];
    for await (const event of run({ thread, ...sent, roles: ["business"], signal: new AbortController().signal, req: { portalIdentity: { principal: "person-1" } } })) events.push(event);
    return events.filter(([e]) => e === "values").at(-1)?.[1];
  };
  const asked = () => kge.calls.filter((call) => call.name === "ask").map((call) => call.args.question);
  const shown = async (thread) => (await turn(thread, { messages: [{ type: "human", content: ZONED }] })).__interrupt__[0].value;
  const [one, two] = [globalThis.crypto.randomUUID(), globalThis.crypto.randomUUID()];
  const card = await shown(one);
  assert.equal(card.source, QUESTIONS);
  const zone = card.groups.find((each) => each.kind === "grouping");
  assert.deepEqual(zone.options.map(({ label, when }) => [label, when]), [[POLICY_ZONE, { group: "meaning", options: ["opening-tiv", "ceded-tiv"] }], [INSURED_ZONE, undefined]],
    "the page is sent the filter with the card (HitlCard.js hides the option until the pick)");
  const others = Object.fromEntries(card.groups.filter((each) => !["meaning", zone.id].includes(each.id)).map((each) => [each.id, each.options[0].id]));
  const refused = await turn(one, { resume: { picks: { ...others, meaning: "audited-tiv", [zone.id]: "dimension-1" } } });
  assert.deepEqual(asked(), [], "a pick of the hidden option never reaches ask");
  assert.deepEqual(JSON.parse(refused.messages.at(-1).content), { error: NOT_OFFERED }, "and is refused as any pick the card does not offer");
  await shown(two);
  await turn(two, { resume: { picks: { ...others, meaning: "opening-tiv", [zone.id]: "dimension-1" } } });
  assert.equal(asked().length, 1);
  assert.match(asked()[0], /^What was Opening TIV by policy zone for /);
});

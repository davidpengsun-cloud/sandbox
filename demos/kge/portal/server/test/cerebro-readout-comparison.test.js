import { test } from "node:test";
import assert from "node:assert/strict";
import { Command, MemorySaver } from "@langchain/langgraph";
import { HumanMessage } from "@langchain/core/messages";
import { buildGraph, replayInput, turnInput } from "../src/cerebro/agent.js";
import { readoutOf, readoutMessage } from "../src/cerebro/status.js";
import { groupingsOf } from "../src/cerebro/intent.js";
import { readingOf } from "../src/cerebro/meaning.js";
import { kgeReading, standIn } from "./fixtures/cerebro-stand-in.js";

// #707 requirement 8 (the working block's readout, #693): whether a question is a comparison is KGE's own reading
// (get_context's bindings, as the step before ask holds them), never a word of the question. A comparison may carry
// one context for several measures or bases, so its readout names no measure and no basis; with no reading held the
// readout cannot tell, and is as neutral. Invented names (FUM, "Advisory"), so nothing here holds for one pack only.
const CONTEXT = { event: "context", context: { label: "Pooled FUM", time_mode: "certified" } };
const PERIOD = [{ event: "node_added", node: { id: "Words:period", type: "Words", name: "Q1 2026" } }, { event: "edge_added", edge: { from: "Words:period", to: "Calendar:calendar", type: "matches" } }];
const SOURCE = { event: "node_added", node: { id: "Unit:advisory", type: "Unit", label: "Advisory", used: true } };
const PROGRESS = [CONTEXT, ...PERIOD, SOURCE];
const told = (comparison) => ({ comparison, groupings: { said: [], named: [] } });
const last = (reading, events = PROGRESS) => {
  const readout = readoutOf(reading);
  return events.map((event) => readout.take(event)).filter(Boolean).at(-1);
};
const SINGLE = "This reads Pooled FUM. It covers Q1 2026 on a certified basis. The source is Advisory.";
const NEUTRAL = "It covers Q1 2026. The source is Advisory.";

test("a comparison KGE bound does not describe its single context as the whole result; the readout takes no question", () => {
  assert.equal(readoutOf.length, 1, "the readout is told KGE's reading alone, never the question's words");
  const readout = readoutOf(told(true));
  assert.equal(readout.take(CONTEXT), undefined, "the context alone is no readout");
  const final = last(told(true));
  assert.deepEqual([final.measure, final.mode, final.period, final.source], [undefined, undefined, "Q1 2026", "Advisory"]);
  assert.equal(readoutMessage(final), NEUTRAL);
});

test("where KGE bound no comparison the readout names its measure and basis", () => {
  assert.deepEqual(readoutOf(told(false)).take(CONTEXT), { filters: [], grouping: [], measure: "Pooled FUM", mode: "Certified" });
  assert.equal(readoutMessage(last(told(false))), SINGLE);
});

test("with no reading held the readout is neutral: no measure and no basis", () => {
  for (const unknown of [undefined, null, told(undefined), told(null), told("true"), told(1), { groupings: { said: ["desk"], named: [] } }]) {
    const final = last(unknown);
    assert.deepEqual([final.measure, final.mode], [undefined, undefined], JSON.stringify(unknown));
    assert.equal(readoutMessage(final), NEUTRAL, JSON.stringify(unknown));
  }
});

// #707 requirement 8 and decision 10: no "by" list. Words the path matched to a node that is neither a measure nor
// the calendar are a grouping where KGE read them as one (its grouping bindings and open grouping items), else a
// filter; with no reading held the readout cannot tell a grouping from a filter and names neither.
const DESK = [
  { event: "node_added", node: { id: "Words:desk", type: "Words", name: "desk" } }, { event: "node_added", node: { id: "Entity:desk", type: "Entity", label: "desk" } },
  { event: "edge_added", edge: { from: "Words:desk", to: "Entity:desk", type: "matches" } },
  { event: "node_added", node: { id: "Words:gold", type: "Words", name: "gold tier" } }, { event: "node_added", node: { id: "Value:gold", type: "Value", label: "Gold" } },
  { event: "edge_added", edge: { from: "Words:gold", to: "Value:gold", type: "matches" } },
  { event: "node_added", node: { id: "RowSelector:active", type: "RowSelector", label: "Active holders only", used: true } },
];
test("a grouping is the words KGE read as a grouping, never the word \"by\"; with no reading held the question's words are neither", () => {
  const shaped = (reading) => { const r = last(reading, [...PROGRESS, ...DESK]); return [r.grouping, r.filters]; };
  const said = (words, named = []) => ({ comparison: false, groupings: { said: words, named } });
  for (const [groupings, why] of [[said(["desk"]), "said"], [said(["Desk"]), "case aside"], [said(["each desk"]), "words that hold it"], [said(["the  desk"]), "spacing aside"],
    [said(["desk", "region"]), "one of two"], [said([], ["Desk"]), "an offered dimension's label"], [said([], ["by desk"]), "an offered phrase, after its leading word"]]) {
    assert.deepEqual(shaped(groupings), [["desk"], ["gold tier", "Active holders only"]], why);
  }
  for (const [groupings, why] of [[said([]), "none"], [said(["desks"]), "another word"], [said(["region"]), "another grouping"], [said([""]), "empty"], [said(["   "]), "blank"],
    [said([], ["desk type"]), "a label that holds the word"], [said([], ["by desk type"]), "a phrase that holds the word"], [said([], ["region"]), "another dimension"], [{ comparison: false }, "no groupings"]]) {
    assert.deepEqual(shaped(groupings), [[], ["desk", "gold tier", "Active holders only"]], `${why}: a filter, though a question may say "by desk"`);
  }
  // Review of this change, M1: a grouping word never takes a filter that holds it ("Fees by tier for gold tier").
  const TIER = [{ event: "node_added", node: { id: "Words:tier", type: "Words", name: "tier" } }, { event: "node_added", node: { id: "Entity:tier", type: "Entity", label: "tier" } },
    { event: "edge_added", edge: { from: "Words:tier", to: "Entity:tier", type: "matches" } }];
  const tiered = last(said(["tier"], ["Client tier", "Product tier", "by tier"]), [...PROGRESS, ...DESK, ...TIER]);
  assert.deepEqual([tiered.grouping, tiered.filters], [["tier"], ["desk", "gold tier", "Active holders only"]]);
  for (const unknown of [undefined, null]) {
    assert.deepEqual(shaped(unknown), [[], ["Active holders only"]], "neutral: the rules the path used, and no word of the question");
  }
});

// Through Cerebro's graph: KGE as a call function that answers the step's reading and streams ask's progress.
const FIGURE = { behaviour: "figure", answer_mode: "certified", answer_text: "Certified: it was 42.", figure: 42 };
const BINDS = { comparison: [["against", "comparison"]], term: [["FUM", "term", { term: "Pooled FUM", by: "explicit" }]] };
const AGAINST = "What was live FUM against pooled FUM for Q1 2026?";
const PLAIN = "What was the pooled FUM difference fee for Q1 2026?";
function kge(readings, progress = PROGRESS) {
  const reads = [];
  const asks = [];
  const call = async (name, args, extras) => {
    if (name === "get_context" && args.open_items === true) {
      reads.push(args.question);
      const reading = readings(args.question);
      if (reading instanceof Error) throw reading;
      return reading;
    }
    if (name !== "ask") return { error: "Nothing declared." };
    asks.push(args.question);
    for (const event of progress) extras?.progress?.(event);
    return { value: FIGURE };
  };
  return { call, reads, asks };
}
const reading = (question, bindings) => ({ value: kgeReading(question, bindings) });
const asker = () => standIn((messages) => (messages.slice(messages.findLastIndex((m) => m._getType() === "human")).some((m) => m._getType() === "tool")
  ? { say: "Done." } : { call: ["ask", { question: messages.findLast((m) => m._getType() === "human").content }] }));
const ALLOWED = new Set(["ask", "get_context", "map_term", "search"]);
async function stream(graph, input, thread = "t") {
  const events = [];
  for await (const [, chunk] of await graph.stream(input, { configurable: { thread_id: thread }, streamMode: ["custom"] })) events.push(chunk);
  return events.filter((event) => event?.kind === "readout").map((event) => event.message);
}
const asking = (question, id = "h") => ({ messages: [new HumanMessage({ id, content: question })], turnStart: 1 });
const quietly = async (work) => {
  const original = console.error;
  console.error = () => {};
  try { return await work(); } finally { console.error = original; }
};

test("#707 requirement 8: the turn's readout is told from the reading the step before ask holds, with no further KGE read", async () => {
  for (const [question, bindings, message] of [[AGAINST, BINDS.comparison, NEUTRAL], [PLAIN, BINDS.term, SINGLE]]) {
    const stub = kge((asked) => reading(asked, bindings));
    const readouts = await stream(buildGraph(asker(), { call: stub.call, allowed: ALLOWED }), asking(question));
    assert.equal(readouts.at(-1), message, question);
    assert.ok(readouts.every((each) => message === SINGLE || !each.includes("Pooled FUM")), `${question}: no earlier readout names the measure`);
    assert.deepEqual([stub.reads, stub.asks], [[question], [question]], `${question}: the step's one read, and one ask`);
  }
});

test("#707 requirement 8: where KGE's reading is not available the readout is neutral, and the answer is unchanged", async () => {
  const unavailable = [
    ["a failed call", () => ({ error: "503: The knowledge graph is unavailable." }), ALLOWED],
    ["a call that throws", () => new Error("no reply"), ALLOWED],
    ["a KGE image that reports no bindings", () => ({ value: { terms: [] } }), ALLOWED],
    ["a person with no get_context", (asked) => reading(asked, BINDS.term), new Set(["ask"])],
  ];
  for (const question of [PLAIN, AGAINST]) {
    for (const [why, readings, allowed] of unavailable) {
      const stub = kge(readings);
      const readouts = await quietly(() => stream(buildGraph(asker(), { call: stub.call, allowed }), asking(question)));
      assert.equal(readouts.at(-1), NEUTRAL, `${why}: ${question}`);
      assert.ok(readouts.every((each) => !each.includes("Pooled FUM") && !/basis/.test(each)), `${why}: ${question}`);
      assert.deepEqual(stub.asks, [question], `${why}: asked as it would be with no step`);
      assert.ok(stub.reads.length <= 1, `${why}: no read is made again for the readout`);
    }
  }
});

test("#707 requirement 8: a golden question has no step and no read, so its readout is neutral; a later turn never reads an earlier turn's reading", async () => {
  const stub = kge((asked) => reading(asked, BINDS.term));
  const graph = buildGraph(asker(), { call: stub.call, allowed: ALLOWED, checkpointer: new MemorySaver(), goldenQuestions: [AGAINST] });
  assert.equal((await stream(graph, asking(PLAIN, "h-1"))).at(-1), SINGLE, "the first turn's reading bound no comparison");
  const second = await stream(graph, { messages: [new HumanMessage({ id: "h-2", content: AGAINST })], turnStart: 4 });
  assert.equal(second.at(-1), NEUTRAL, "the golden question's readout is not told from the first turn's reading");
  assert.deepEqual([stub.reads, stub.asks], [[PLAIN], [PLAIN, AGAINST]], "the golden question is asked as written, with no read");
});

test("#707 requirement 8: a card's pick is told from the reading its card was made from; a \"Something else\" answer from its own", async () => {
  const SHOWN = "Show me live FUM against pooled FUM";
  const SHOW = "Show me pooled FUM";
  const readings = (asked) => reading(asked, asked === SHOW ? BINDS.term : BINDS.comparison);
  for (const [question, resume, message, asks] of [
    [SHOWN, { pick: "figures" }, NEUTRAL, 1],
    [SHOW, { pick: "figures" }, SINGLE, 1],
    [SHOW, { other: AGAINST }, NEUTRAL, 1],
  ]) {
    const stub = kge(readings);
    const graph = buildGraph(asker(), { call: stub.call, allowed: ALLOWED, checkpointer: new MemorySaver() });
    assert.deepEqual(await stream(graph, asking(question)), [], `${question}: the card comes before any ask`);
    assert.deepEqual(stub.asks, [], question);
    const readouts = await stream(graph, new Command({ resume }));
    assert.equal(stub.asks.length, asks, `${question} / ${JSON.stringify(resume)}`);
    assert.equal(readouts.at(-1), message, `${question} / ${JSON.stringify(resume)}`);
    assert.deepEqual(stub.reads, resume.other ? [question, resume.other] : [question], "the readout adds no read of its own");
  }
});

// Review of this change, finding M1: the model may send ask a question of its own wording. A reading describes the
// question KGE read and no other, so the readout of any other question is neutral, never the first question's.
test("#707 requirement 8: an ask whose question is not the one KGE read is told nothing from that reading", async () => {
  const sends = (sent) => standIn((messages) => (messages.slice(messages.findLastIndex((m) => m._getType() === "human")).some((m) => m._getType() === "tool")
    ? { say: "Done." } : { call: ["ask", { question: sent }] }));
  for (const [question, bindings, sent, message] of [
    [PLAIN, BINDS.term, "Compare live Q1 2026 FUM versus pooled FUM", NEUTRAL],
    [PLAIN, BINDS.term, AGAINST, NEUTRAL],
    [AGAINST, BINDS.comparison, PLAIN, NEUTRAL],
    [PLAIN, BINDS.term, `  ${PLAIN.toUpperCase().replace(/ /g, "  ")} `, SINGLE],
    [AGAINST, BINDS.comparison, AGAINST.toLowerCase(), NEUTRAL],
  ]) {
    const stub = kge((asked) => reading(asked, bindings));
    const readouts = await stream(buildGraph(sends(sent), { call: stub.call, allowed: ALLOWED }), asking(question));
    assert.equal(readouts.at(-1), message, `${question} -> ${sent}`);
    assert.ok(message === SINGLE || readouts.every((each) => !each.includes("Pooled FUM") && !/basis/.test(each)), `${question} -> ${sent}`);
    assert.deepEqual([stub.reads, stub.asks], [[question], [sent]], "the step's one read; the model's question is sent as it wrote it");
  }
});

// #707 requirement 8 and decision 10, through the graph: the grouping is KGE's grouping binding in the reading the step
// before ask holds, kept with its question, never the word "by" in it; and no KGE call is added for it.
test("#707 requirement 8: the readout's grouping is KGE's grouping binding, never the word \"by\"; with no reading held, neither grouping nor filter", async () => {
  const BY = "Pooled FUM for Q1 2026 by desk for gold tier";
  const PER = "Pooled FUM for Q1 2026 per desk for gold tier";
  const GROUPED = "This reads Pooled FUM. It covers Q1 2026 on a certified basis. It is grouped by desk and filtered to gold tier and Active holders only. The source is Advisory.";
  const FILTERED = "This reads Pooled FUM. It covers Q1 2026 on a certified basis. It is filtered to desk, gold tier and Active holders only. The source is Advisory.";
  const term = ["FUM", "term", { term: "Pooled FUM", by: "explicit" }];
  for (const [question, bindings, items, message] of [
    [BY, [term, ["desk", "grouping"]], [], GROUPED],
    [PER, [term, ["desk", "grouping"]], [], GROUPED],
    [BY, [term], [], FILTERED],
    [BY, [term, ["gold", "filter"]], [], FILTERED],
    [PER, [term], [["grouping", "default", { text: "desk" }]], GROUPED],
  ]) {
    const stub = kge((asked) => ({ value: kgeReading(asked, bindings, items) }), [...PROGRESS, ...DESK]);
    const readouts = await stream(buildGraph(asker(), { call: stub.call, allowed: ALLOWED }), asking(question));
    assert.equal(readouts.at(-1), message, `${question} ${JSON.stringify(bindings)} ${JSON.stringify(items)}`);
    assert.deepEqual([stub.reads, stub.asks], [[question], [question]], "the step's one read, and one ask: no call for the grouping");
  }
  const stub = kge((asked) => ({ value: kgeReading(asked, [term, ["desk", "grouping"]]) }), [...PROGRESS, ...DESK]);
  const golden = await stream(buildGraph(asker(), { call: stub.call, allowed: ALLOWED, goldenQuestions: [BY] }), asking(BY));
  assert.equal(golden.at(-1), "It covers Q1 2026. It is filtered to Active holders only. The source is Advisory.", "a golden question holds no reading: neutral");
  assert.deepEqual([stub.reads, stub.asks], [[], [BY]]);
});

// Follow-up 6 of this change: a new turn's input and an offer's replay hold no reading, so a reading never outlives
// the turn whose question KGE read.
test("#707 requirement 8: a new turn's input and an offer's replay reset the held reading", () => {
  const held = { question: "Pooled FUM for Q1 2026", comparison: false, groupings: { said: ["desk"], named: [] } };
  const input = turnInput({ messages: [new HumanMessage({ id: "h-1", content: held.question })], read: held, trimmed: 0 }, new HumanMessage({ id: "h-2", content: "And for Q2?" }));
  assert.ok(Object.hasOwn(input, "read"), "the input names the reading, so the saved one is replaced");
  assert.equal(input.read, null);
  const replay = replayInput(3);
  assert.deepEqual(replay, { replay: true, turnStart: 3, then: null, failure: null, netted: false, read: null });
});

// Review of this change, L1: what the readout is told of a grouping is KGE's grouping bindings, its open grouping
// items' words, and the dimensions those items offer, apart.
test("#707 requirement 8: groupingsOf keeps the question's grouping words apart from the dimensions offered", () => {
  const question = "Pooled FUM by desk per tier";
  const value = kgeReading(question, [["FUM", "term"], ["desk", "grouping"]], [["grouping", "clarify", { text: "tier", options: [{ label: "Client tier", phrases: ["by client tier"] }, { label: "Product tier" }, { label: " " }] }]]);
  assert.deepEqual(groupingsOf(readingOf(value, question)), { said: ["desk", "tier"], named: ["Client tier", "by client tier", "Product tier"] });
  for (const none of [undefined, null, { bindings: [], items: [] }]) assert.deepEqual(groupingsOf(none), { said: [], named: [] });
});

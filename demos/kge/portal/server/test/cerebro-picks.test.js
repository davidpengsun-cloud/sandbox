import assert from "node:assert/strict";
import { test } from "node:test";
import { AIMessage, HumanMessage, ToolMessage } from "@langchain/core/messages";
import { InMemorySpanExporter } from "@opentelemetry/sdk-trace";
import { cerebroAgent } from "../src/cerebro/agent.js";
import { cardEvents, familiesShown, familyPicks, heldPicks } from "../src/cerebro/picks.js";
import { QUESTIONS, heldOf, apart, pickedOf, acceptPicks, oneGroup, questionsCard, completedQuestion } from "../src/cerebro/questions.js";
import { memoryStore, openConversations } from "../src/conversations/index.js";
import { CARD_SPAN, setupTracing, traceCard, traceRequest } from "../src/tracing.js";
import { kgeReading, kgeStub, standIn, stepReads } from "./fixtures/cerebro-stand-in.js";

// #709 requirements 7 and 9: the conversation's pick for a declared term family, and the card's telemetry. The
// vocabulary is invented (TIV, an insured-value family whose default is "Audited TIV"), so nothing here holds for one
// pack only; Meridian's own wordings are cerebro-before-ask.test.js's and the evaluation suite's.
const TIV = [
  { id: "opening-tiv", label: "Opening TIV", definition: "Insured value at the period's start.", kind: "term", default_alias: true },
  { id: "audited-tiv", label: "Audited TIV", definition: "Insured value after the year-end audit.", kind: "term", default_alias: false },
  { id: "ceded-tiv", label: "Ceded TIV", definition: "Insured value passed to reinsurers.", kind: "term", default_alias: false },
];
const FAMILY = { id: "insured-value", head_phrases: ["tiv"], default: "audited-tiv" };
const ai = (calls) => new AIMessage({ content: "", tool_calls: calls });
const result = (id, name, value) => new ToolMessage({ tool_call_id: id, name, content: JSON.stringify(value) });
/** A card's call id as the portal issues it (agent.js chooseCall): "c1" is the card hitl-…0001. */
const own = (id) => `hitl-00000000-0000-4000-8000-${id.replace(/\D/g, "").padStart(12, "0")}`;
const meaningCall = (id, extra = {}) => ({ id: own(id), name: "choose", args: { source: "meaning", question: "Which meaning of TIV do you intend?", options: TIV.map(({ id: option, label }) => ({ id: option, label })), family: "insured-value", suggested: "audited-tiv", ...extra } });
const bound = (...meanings) => ({ behaviour: "figure", answer_text: "It was 12.", bound_meanings: meanings.map((meaning) => ({ family: "insured-value", meaning, term: meaning, scope: [], text: meaning })) });

test("a card's choose call names the families it asks about, and its answer the member picked and whether it is the declared default", () => {
  assert.deepEqual(familiesShown(meaningCall("c1").args), ["insured-value"]);
  assert.deepEqual(familiesShown({ ...meaningCall("c1").args, family: undefined }), [], "a meaning with no declared family");
  assert.deepEqual(familiesShown({ source: "meaning", family: "not an id" }), []);
  assert.deepEqual(familiesShown({ source: "agent", family: "insured-value" }), [], "a model's own card is no family's");
  const groups = [{ id: "meaning", kind: "meaning", family: "insured-value", options: [{ id: "audited-tiv", suggested: true }, { id: "opening-tiv" }] }, { id: "meaning-2", kind: "meaning", options: [{ id: "x" }] },
    { id: "show", kind: "show", family: "insured-value", options: [{ id: "figures" }] }];
  assert.deepEqual(familiesShown({ source: QUESTIONS, groups }), ["insured-value"], "the meaning groups that carry a family, each once");
  assert.deepEqual(familyPicks(meaningCall("c1").args, { picked: { id: "audited-tiv", label: "Audited TIV (default)" } }), [{ family: "insured-value", member: "audited-tiv", isDefault: true }]);
  assert.deepEqual(familyPicks(meaningCall("c1").args, { picked: { id: "ceded-tiv" } }), [{ family: "insured-value", member: "ceded-tiv", isDefault: false }]);
  assert.deepEqual(familyPicks(meaningCall("c1").args, { other: "ceded", named: "ceded-tiv" }), [{ family: "insured-value", member: "ceded-tiv", isDefault: false }], "words that named one option");
  assert.deepEqual(familyPicks(meaningCall("c1", { suggested: undefined }).args, { picked: { id: "audited-tiv" } }), [{ family: "insured-value", member: "audited-tiv", isDefault: false }], "no default was marked: no pick is the default's");
  for (const none of [{ other: "something else" }, { cancelled: true }, { error: "That is not one of the options." }, { picked: { id: "made-up" } }, undefined, "text"]) assert.deepEqual(familyPicks(meaningCall("c1").args, none), [], JSON.stringify(none));
  assert.deepEqual(familyPicks({ source: QUESTIONS, groups }, { picks: [{ group: "meaning", id: "audited-tiv" }, { group: "meaning-2", id: "x" }, { group: "show", id: "figures" }, { group: "meaning", id: "made-up" }] }),
    [{ family: "insured-value", member: "audited-tiv", isDefault: true }], "a multiple-question card: its family groups' picks alone, each an option the card offered");
  assert.deepEqual(familyPicks(undefined, { picked: { id: "audited-tiv" } }), []);
});

test("#709 requirement 7: the held picks are read from the conversation's own messages: a card's pick sets one, a named member replaces it, a rewound turn's pick is gone", () => {
  const first = [new HumanMessage("What was TIV for June 2025?"), ai([meaningCall("c1")]), result(own("c1"), "choose", { picked: { id: "ceded-tiv", label: "Ceded TIV" } }),
    ai([{ id: "a1", name: "ask", args: { question: "What was Ceded TIV for June 2025?" } }]), result("a1", "ask", bound("Ceded TIV"))];
  assert.deepEqual([...heldPicks(first.slice(0, 3))], [["insured-value", { id: "ceded-tiv" }]], "the pick on the card, by the option's id");
  assert.deepEqual([...heldPicks(first)], [["insured-value", { label: "Ceded TIV" }]], "and once ask has answered with it, by the name ask says it bound: the same member");
  assert.deepEqual([...heldPicks(first.slice(0, 2))], [], "a card shown and not yet answered holds nothing");
  assert.deepEqual([...heldPicks([])], []);
  assert.deepEqual([...heldPicks(undefined)], []);
  const bare = [...first, new HumanMessage("And TIV for May 2025?"), ai([{ id: "a2", name: "ask", args: { question: "And TIV for May 2025?" } }]), result("a2", "ask", bound("Audited TIV"))];
  assert.deepEqual([...heldPicks(bare)], [["insured-value", { label: "Ceded TIV" }]], "an answer to a bare mention, which ask settled by its own default, names no member: the pick stands");
  const named = [...first, new HumanMessage("What was opening TIV for May?"), ai([{ id: "a3", name: "ask", args: { question: "What was opening TIV for May?" } }]), result("a3", "ask", bound("Opening TIV"))];
  assert.deepEqual([...heldPicks(named)], [["insured-value", { label: "Opening TIV" }]], "naming a different meaning replaces it");
  assert.deepEqual([...heldPicks(named.slice(0, first.length))], [["insured-value", { label: "Ceded TIV" }]], "rewound to before that question, the earlier pick is the conversation's again");
  const apartWords = [...first, ai([{ id: "a4", name: "ask", args: { question: "What was the opening Q2 2025 TIV?" } }]), result("a4", "ask", bound("Opening TIV"))];
  assert.deepEqual([...heldPicks(apartWords)], [["insured-value", { label: "Opening TIV" }]], "the member's name, its words apart in the question");
  const two = [...first, ai([{ id: "a5", name: "ask", args: { question: "Opening TIV versus audited TIV" } }]), result("a5", "ask", bound("Opening TIV", "Audited TIV"))];
  assert.deepEqual([...heldPicks(two)], [["insured-value", { label: "Ceded TIV" }]], "a question that names two members replaces nothing");
  const reworded = [...first, ai([{ id: "a6", name: "ask", args: { question: "TIV for May" } }]), result("a6", "ask", { ...bound("Opening TIV"), question: "What was opening TIV for May?" })];
  assert.deepEqual([...heldPicks(reworded)], [["insured-value", { label: "Opening TIV" }]], "the question the reply says it answered is the one read");
  const before = [new HumanMessage("What was opening TIV?"), ai([{ id: "a7", name: "ask", args: { question: "What was opening TIV?" } }]), result("a7", "ask", bound("Opening TIV"))];
  assert.deepEqual([...heldPicks(before)], [], "with no pick held, a named member holds none: a pick is made on a card");
  const other = [...first, ai([{ id: "a8", name: "ask", args: { question: "Opening loss ratio" } }]), result("a8", "ask", { bound_meanings: [{ family: "loss-ratio", meaning: "Opening loss ratio", scope: [], text: "x" }, { family: "bad id", meaning: "Opening loss ratio" }, null] })];
  assert.deepEqual([...heldPicks(other)], [["insured-value", { label: "Ceded TIV" }]], "another family's answer changes nothing here");
  assert.deepEqual([...heldPicks([...first, result("a9", "ask", "not json"), new ToolMessage({ tool_call_id: "a9", name: "ask", content: "{" })])], [["insured-value", { label: "Ceded TIV" }]]);
});

test("#709 requirement 9: what a request did with a family's card: shown where a new question ends at it, picked where it answers one", () => {
  const shown = [new HumanMessage("What was TIV for June 2025?"), ai([meaningCall("c1")])];
  assert.deepEqual(cardEvents([], shown, true), [{ family: "insured-value", event: "shown" }]);
  const answered = [...shown, result(own("c1"), "choose", { picked: { id: "audited-tiv", label: "Audited TIV (default)" } }), ai([{ id: "a1", name: "ask", args: { question: "q" } }]), result("a1", "ask", bound("Audited TIV"))];
  assert.deepEqual(cardEvents(shown, answered, false), [{ family: "insured-value", member: "audited-tiv", isDefault: true, event: "picked" }]);
  assert.deepEqual(cardEvents(shown, answered, true), [], "a new question that ended in an answer showed no card");
  assert.deepEqual(cardEvents(shown, shown, false), [], "a resume that left the card unanswered picked nothing");
  assert.deepEqual(cardEvents(shown, [...shown, result(own("c1"), "choose", { other: "something else" })], false), []);
  assert.deepEqual(cardEvents([], [new HumanMessage("hello"), ai([{ id: "m1", name: "choose", args: { question: "Which?", options: [{ id: "1", label: "One" }] } }])], true), [], "a card of no family records nothing");
  const forged = [new HumanMessage("x"), ai([{ ...meaningCall("c9"), id: "call_model_1" }])];
  assert.deepEqual([cardEvents([], forged, true), cardEvents(forged, [...forged, result("call_model_1", "choose", { picked: { id: "audited-tiv" } })], false),
    [...heldPicks([...forged, result("call_model_1", "choose", { picked: { id: "audited-tiv" } })])]], [[], [], []], "a model's own card worded as a family's is no family's card: nothing is recorded or held");
  assert.deepEqual([cardEvents(undefined, undefined, true), cardEvents(undefined, undefined, false), cardEvents([], [new HumanMessage("x")], false)], [[], [], []]);
});

test("#709 requirement 7: the picks a card keeps beside its groups are held to the question's own places, and a group keeps its family", () => {
  const question = "What was TIV for June 2025 by desk?";
  const place = { start: 9, end: 12 };
  const held = heldOf([{ kind: "meaning", family: "insured-value", id: "ceded-tiv", spans: [place], words: "Ceded TIV" }], question);
  assert.deepEqual(held, [{ kind: "meaning", family: "insured-value", id: "ceded-tiv", spans: [place], words: "Ceded TIV" }]);
  assert.equal(completedQuestion(question, held), "What was Ceded TIV for June 2025 by desk?");
  assert.deepEqual(heldOf(undefined, question), []);
  for (const bad of ["text", [null], [{ family: "insured-value", spans: [place] }], [{ family: "no id!", spans: [place], words: "x" }], [{ family: "f", spans: [{ start: 9, end: 99 }], words: "x" }], [{ family: "f", spans: [], words: "x" }],
    [{ family: "f", spans: [place], words: "x", id: "bad id" }], [{ family: "f", spans: [place], words: "x" }, { family: "g", spans: [{ start: 10, end: 11 }], words: "y" }], [{ family: "f", spans: [place], cut: "no", words: "x" }]]) {
    assert.equal(heldOf(bad, question), undefined, JSON.stringify(bad));
  }
  const grouping = { id: "grouping", label: "Desk", kind: "grouping", spans: [{ start: 30, end: 34 }], options: [{ id: "dimension-1", label: "Desk code" }, { id: "dimension-2", label: "Desk name" }] };
  assert.equal(apart([oneGroup(grouping, question)], held), true);
  assert.equal(apart([oneGroup({ ...grouping, spans: [{ start: 11, end: 20 }] }, question)], held), false, "a held place inside a group's place");
  const meaning = { id: "meaning", label: "Meaning", kind: "meaning", spans: [place], family: "insured-value", options: [{ id: "audited-tiv", label: "Audited TIV", suggested: true }, { id: "opening-tiv", label: "Opening TIV" }] };
  const card = questionsCard([meaning, grouping], question);
  assert.deepEqual(card.groups.map((group) => group.family), ["insured-value", undefined]);
  assert.equal(oneGroup({ ...meaning, family: "not an id" }, question).family, undefined);
  assert.equal(oneGroup({ ...grouping, family: "insured-value" }, question).family, undefined, "a family is a meaning's alone");
  const accepted = acceptPicks(card, { meaning: "audited-tiv", grouping: "dimension-1" });
  assert.deepEqual(pickedOf(accepted), { picks: [{ group: "meaning", label: "Meaning", id: "audited-tiv", option: "Audited TIV (default)", family: "insured-value" }, { group: "grouping", label: "Desk", id: "dimension-1", option: "Desk code" }] },
    "the saved pick keeps its family");
  assert.deepEqual(familyPicks({ source: QUESTIONS, groups: card.groups }, pickedOf(accepted)), [{ family: "insured-value", member: "audited-tiv", isDefault: true }]);
});

// The card's telemetry through Cerebro's agent, against an in-memory exporter: one span for the card shown, in the
// question's trace, and one for the pick, in the same trace (the resumed question's), with ids alone.
const QUESTION = "What was TIV for June 2025?";
const reading = () => kgeReading(QUESTION, [["TIV", "term", { term: "Opening TIV", by: "default_alias" }], ["June 2025", "period"]], [["term", "default", { text: "TIV", options: TIV, family: FAMILY }]]);
function traced(context) {
  const memory = new InMemorySpanExporter();
  const provider = setupTracing({ TRACING: "console" }, { exporter: memory, isLocal: true });
  context.after(() => provider.shutdown().catch(() => {}));
  const request = () => {
    const req = { headers: {}, portalIdentity: { principal: "person-1" } };
    const res = { statusCode: 200, end() {}, once() {} };
    traceRequest(provider, req, res, "POST", "/api/cerebro/stream");
    return { req, res };
  };
  return { request, spans: async () => { await provider.forceFlush(); return memory.getFinishedSpans(); } };
}
const everything = (span) => JSON.stringify({ name: span.name, attributes: span.attributes, events: span.events, links: span.links, status: span.status });

test("#709 acceptance 9: after a card is shown and answered, the telemetry holds the card shown, the member picked and whether it was the default, per family, in the question's own trace", async (context) => {
  const { request, spans } = traced(context);
  const conversations = openConversations({ store: memoryStore() });
  const kge = kgeStub((name) => (name === "ask" ? { value: { behaviour: "figure", answer_mode: "certified", answer_text: "Certified: it was USD 12.", sql: "SELECT 1", sql_certified: true } } : { value: {} }),
    { step: stepReads((question) => (question === QUESTION ? reading() : undefined)) });
  const run = cerebroAgent({ model: standIn(() => ({ say: "Done." })), kge, conversations, retryAfterMs: 0 });
  const thread = globalThis.crypto.randomUUID();
  const turn = async (sent) => {
    const { req, res } = request();
    let card;
    for await (const [mode, data] of run({ thread, ...sent, roles: ["business"], signal: new AbortController().signal, req })) if (mode === "values") card = data?.__interrupt__?.[0]?.value;
    res.end();
    return card;
  };
  const card = await turn({ messages: [{ type: "human", content: QUESTION }] });
  assert.equal(card.options[0].label.startsWith("Audited TIV (default)"), true);
  const first = (await spans()).filter((span) => span.name === CARD_SPAN);
  assert.deepEqual(first.map((span) => span.attributes), [{ "kge.agent": "cerebro", "gen_ai.conversation.id": thread, "kge.card.family": "insured-value", "kge.card.event": "shown", "kge.telemetry.origin": "portal" }]);
  const root = (await spans()).find((span) => span.name === "POST /api/cerebro/stream");
  assert.deepEqual([first[0].spanContext().traceId, first[0].parentSpanContext.spanId], [root.spanContext().traceId, root.spanContext().spanId], "a span of the question's own trace, under its request");
  await turn({ resume: { pick: "audited-tiv" } });
  const picked = (await spans()).filter((span) => span.name === CARD_SPAN && span.attributes["kge.card.event"] === "picked");
  assert.deepEqual(picked.map((span) => span.attributes), [{ "kge.agent": "cerebro", "gen_ai.conversation.id": thread, "kge.card.family": "insured-value", "kge.card.event": "picked", "kge.card.member": "audited-tiv",
    "kge.card.default": true, "kge.telemetry.origin": "portal" }]);
  assert.equal(picked[0].spanContext().traceId, root.spanContext().traceId, "the pick resumes the question that showed the card: one trace");
  // A later bare mention is answered from the held pick: no card, so no card span; a second conversation's pick of
  // another member is not the default.
  const all = await spans();
  assert.equal(all.filter((span) => span.name === CARD_SPAN).length, 2);
  for (const span of all) assert.doesNotMatch(everything(span), /Audited TIV|Opening TIV|Ceded TIV|June|Insured value|person-1|What was/i, "ids alone: no label, definition, question or person");
});

test("#709 requirement 9: a card span holds only a family's event; anything else is dropped, and nothing is recorded with tracing off or for a request that is no traced question", async (context) => {
  const { request, spans } = traced(context);
  const { req } = request();
  const session = globalThis.crypto.randomUUID();
  traceCard(req, session, { family: "insured-value", event: "picked", member: "ceded-tiv", isDefault: false });
  for (const bad of [{ family: "What was TIV?", event: "shown" }, { family: "insured-value", event: "asked" }, { family: "insured-value", event: "picked" }, { family: "insured-value", event: "picked", member: "Ceded TIV for person@example.com", isDefault: true },
    { event: "shown" }, undefined, null]) traceCard(req, session, bad);
  traceCard(req, "person@example.com", { family: "insured-value", event: "shown" });
  traceCard({ headers: {} }, session, { family: "insured-value", event: "shown" });
  traceCard(undefined, session, { family: "insured-value", event: "shown" });
  const cards = (await spans()).filter((span) => span.name === CARD_SPAN);
  assert.deepEqual(cards.map((span) => span.attributes), [{ "kge.agent": "cerebro", "gen_ai.conversation.id": session, "kge.card.family": "insured-value", "kge.card.event": "picked", "kge.card.member": "ceded-tiv", "kge.card.default": false,
    "kge.telemetry.origin": "portal" }]);
  // A span that borrows the card's name without a family's event keeps no name, and a planted attribute never passes.
  const tracer = req.traceTracer;
  tracer.startSpan(CARD_SPAN, { attributes: { "kge.card.family": "insured-value", question: "What was TIV?" } }, req.traceContext).end();
  const forged = tracer.startSpan(CARD_SPAN, { attributes: { "kge.card.family": "insured-value", "kge.card.event": "shown", "kge.card.member": "a member name with spaces", question: "What was TIV?" } }, req.traceContext);
  forged.addEvent("What was TIV?");
  forged.end();
  const after = await spans();
  assert.deepEqual(after.filter((span) => span.attributes.question !== undefined || span.events.length), []);
  assert.deepEqual(after.filter((span) => span.name === "span").map((span) => Object.keys(span.attributes).sort()), [["kge.card.family", "kge.telemetry.origin"]]);
  assert.deepEqual(after.filter((span) => span.name === CARD_SPAN).at(-1).attributes, { "kge.card.family": "insured-value", "kge.card.event": "shown", "kge.telemetry.origin": "portal" });
  assert.equal(setupTracing({ TRACING: "off" }), null);
});

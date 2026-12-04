import { CHOOSE } from "./tools.js";
import { QUESTIONS } from "./questions.js";

// #709 requirements 7 and 9: the person's pick for a declared term family, read from the saved conversation. The
// step before ask (beforeAsk.js) shows a card for a family's bare mention; the card's choose call keeps the family's
// id as KGE reported it, and its result keeps the pick. Nothing here is kept apart from the conversation's own
// messages (#625), so an Edit or a Try again that rewinds the conversation rewinds its picks, and a trimmed turn's
// pick goes with it. Nothing here names a pack, a term or a family: every id is KGE's, read back from the card.

const ID = /^[\w.:-]{1,64}$/;
/** The id of a card the portal issued itself (agent.js chooseCall): a model's own choose call never carries one, so a
 *  card a model words as a meaning's is no family's card, whatever its arguments say. */
const OWN_CARD = /^hitl-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const typeOf = (message) => message?._getType?.() ?? message?.type;
const wordsOf = (value) => String(value ?? "").toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? [];
const listed = (value) => (Array.isArray(value) ? value : []).filter((each) => each && typeof each === "object");
function resultOf(message) {
  try {
    const value = JSON.parse(typeof message.content === "string" ? message.content : "");
    return value && typeof value === "object" ? value : undefined;
  } catch {
    return undefined;
  }
}

/** The declared families a card asks about, from its choose call's arguments: the multiple-question card's meaning
 *  groups, or the one-question meaning card's own. */
export function familiesShown(args) {
  if (args?.source === QUESTIONS) return [...new Set(listed(args.groups).filter((group) => group.kind === "meaning" && ID.test(group.family ?? "")).map((group) => group.family))];
  return args?.source === "meaning" && ID.test(args.family ?? "") ? [args.family] : [];
}

/**
 * The family picks a card's answer made: [{ family, member, isDefault }], member the id of the picked option and
 * isDefault whether it is the option the card marked as the family's declared default. A pick counts only where it is
 * one of the options the card's own call offered; an answer in the person's own words that named one option counts
 * as that pick (named). An answer that picks nothing (cancelled, not offered, any other words) gives none.
 */
export function familyPicks(args, result) {
  if (!args || !result || result.error) return [];
  if (args.source === QUESTIONS) {
    const groups = listed(args.groups).filter((group) => group.kind === "meaning" && ID.test(group.family ?? ""));
    return listed(result.picks).flatMap((pick) => {
      const group = groups.find((each) => each.id === pick.group);
      const option = listed(group?.options).find((each) => each.id === pick.id);
      return option ? [{ family: group.family, member: option.id, isDefault: option.suggested === true }] : [];
    });
  }
  if (args.source !== "meaning" || !ID.test(args.family ?? "")) return [];
  const id = result.picked?.id ?? result.named;
  const option = listed(args.options).find((each) => each.id === id);
  return option ? [{ family: args.family, member: option.id, isDefault: args.suggested === option.id }] : [];
}

/** The one member of each family an ask reply says it bound (bound_meanings) and the question it answered names in
 *  full: [[family, the member's name]]. A reply that binds two members of a family names neither. */
function namedIn(reply, question) {
  const said = new Set(wordsOf(typeof reply?.question === "string" ? reply.question : question));
  const bound = new Map();
  for (const each of listed(reply?.bound_meanings)) {
    if (!ID.test(each.family ?? "") || typeof each.meaning !== "string" || !wordsOf(each.meaning).length) continue;
    bound.set(each.family, new Set([...(bound.get(each.family) ?? []), each.meaning]));
  }
  return [...bound].filter(([, meanings]) => meanings.size === 1).map(([family, meanings]) => [family, [...meanings][0]])
    .filter(([, meaning]) => wordsOf(meaning).every((word) => said.has(word)));
}

/**
 * The picks the conversation holds (#709 requirement 7): a Map from a declared family's id to its pick, { id } (the
 * member picked on a card) or { label } (the member a later question named). Read in the conversation's order:
 * - a pick on one of the step's cards sets its family's pick;
 * - where a pick is held, a later answer replaces it once ask says it bound one other member of that family and the
 *   question it answered holds that member's name ("naming a different meaning replaces it"). An answer to a bare
 *   mention, which ask settles by its own default, names no member and replaces nothing.
 */
export function heldPicks(messages) {
  const held = new Map();
  const cards = new Map();
  const asked = new Map();
  for (const message of Array.isArray(messages) ? messages : []) {
    if (typeOf(message) === "ai") {
      for (const call of message.tool_calls ?? []) {
        if (call.name === CHOOSE && OWN_CARD.test(call.id ?? "")) cards.set(call.id, call.args);
        else if (call.name === "ask") asked.set(call.id, call.args?.question);
      }
    }
    if (typeOf(message) !== "tool") continue;
    const result = resultOf(message);
    if (message.name === CHOOSE) for (const pick of familyPicks(cards.get(message.tool_call_id), result)) held.set(pick.family, { id: pick.member });
    if (message.name === "ask" && held.size) for (const [family, label] of namedIn(result, asked.get(message.tool_call_id))) if (held.has(family)) held.set(family, { label });
  }
  return held;
}

/** The last assistant message's choose call of the portal's own that has no result yet, or undefined. */
function openCard(messages) {
  const at = messages.findLastIndex((message) => typeOf(message) === "ai");
  if (at < 0) return undefined;
  const answered = new Set(messages.slice(at + 1).map((message) => message.tool_call_id));
  return messages[at].tool_calls?.find((call) => call.name === CHOOSE && OWN_CARD.test(call.id ?? "") && !answered.has(call.id));
}

/**
 * What one request did with a family's card, for the question telemetry (#709 requirement 9): [{ family, event:
 * "shown" }] for each family of a card a new question ended at, and [{ family, event: "picked", member, isDefault }]
 * for each family pick of the card this request answered. before is the conversation as the request found it, after
 * as it left it, fresh whether the request sent a new question. Ids alone: no label, no question and no person.
 */
export function cardEvents(before, after, fresh) {
  const was = Array.isArray(before) ? before : [];
  const now = Array.isArray(after) ? after : [];
  if (fresh) return familiesShown(openCard(now)?.args).map((family) => ({ family, event: "shown" }));
  const card = openCard(was);
  const answer = card && now.find((message) => typeOf(message) === "tool" && message.name === CHOOSE && message.tool_call_id === card.id);
  return answer ? familyPicks(card.args, resultOf(answer)).map((pick) => ({ ...pick, event: "picked" })) : [];
}

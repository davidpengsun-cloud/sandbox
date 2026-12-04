import React from "react";
import { act, render, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import ShapesPanel from "./ShapesPanel";

const mirror = {
  id: "s.alpha", label: "Alpha", born: false, replaces: "builder.one", stage: "shadow", release_event: "event-2",
  tests: { passed: 11, total: 12, agreed: 8, compared: 9, examples_replayed: 1, examples_total: 2 },
  wrong_figures: 0, live: { enough: true, questions: 1000, agreed: 989, agreement: 0.989 },
  disagreements: { open: 0, reviewed: 4 }, declines: { graph: 3, coded: 5 }, releases_held: 2,
};
const group = { group: "alpha-group", stage: "shadow", mixed_stages: true, ready_for: "graph_first", blocked_by: null, shapes: [mirror] };
const view = (...groups) => ({ groups, release_event: "event-3", evidence_floor: 100 });

test("uses each group's verdict and each shape's folded evidence, retaining zeroes and separate denominators", async () => {
  const born = { ...mirror, id: "s.beta", label: "Beta", replaces: null, born: true, release_event: "event-3",
    tests: { ...mirror.tests, agreed: null, compared: null }, live: { enough: false, questions: 37, agreed: 36, agreement: null } };
  const specify = { id: "s.gamma", label: null, stage: "specify", replaces: null, born: true, release_event: null,
    tests: null, wrong_figures: null, live: null, disagreements: null, declines: null, releases_held: 0 };
  render(<ShapesPanel api={async () => view({ ...group, shapes: [mirror, born] },
    { group: "gamma-group", stage: "specify", shapes: [specify], blocked_by: { shape: "s.gamma", metric: "M5" } })} />);
  const table = await screen.findByRole("table", { name: "Question shapes by coupled group" });
  expect(table.tBodies).toHaveLength(2);
  expect(table.tBodies[0]).toHaveTextContent("Shadow (mixed stages) Ready for Graph first");
  expect(table.tBodies[1]).toHaveTextContent("Held: s.gamma · live volume (M5)");
  const row = within(table).getByRole("row", { name: /s.alpha Alpha/ });
  for (const value of ["mirrors builder.one", "Release event-2", "11 of 12 passed", "8 of 9 tests agree",
    "0 wrong figures", "1 of 2 examples replayed", "1,000 questions · 98.9% agree", "0 open · 4 reviewed", "graph 3 · coded 5"]) {
    expect(row).toHaveTextContent(value);
  }
  expect(row.lastElementChild).toHaveTextContent(/^2$/);
  const bornRow = within(table).getByRole("row", { name: /s.beta Beta/ });
  expect(bornRow).toHaveTextContent("born in the graph");
  expect(bornRow).toHaveTextContent("37 questions · not enough evidence");
  expect(bornRow).not.toHaveTextContent(/tests agree|%/);
  const unavailable = within(table).getByRole("row", { name: /s.gamma born/ });
  expect([...unavailable.cells].slice(2).map(cell => cell.textContent)).toEqual(["—", "—", "—", "—", "0"]);
});

test.each([
  [false, { enough: true, agreed: 9999, questions: 10000, agreement: 0.9999 }, "10,000 questions · 99.9% agree"],
  [false, { enough: true, agreed: 100, questions: 100, agreement: 1 }, "100 questions · 100% agree"],
  [false, { enough: true, agreed: 0, questions: 100, agreement: 0 }, "100 questions · 0.0% agree"],
  [false, { enough: false, agreed: 0, questions: 0, agreement: null }, "0 questions · not enough evidence"],
  [true, { enough: true, agreed: 100, questions: 100, agreement: 1 }, "100 questions"],
])("reports live evidence from the API for born=%s", async (born, live, display) => {
  render(<ShapesPanel api={async () => view({ ...group, shapes: [{ ...mirror, born, replaces: born ? null : mirror.replaces, live }] })} />);
  const row = await screen.findByRole("row", { name: /s.alpha Alpha/ });
  expect(row.cells[3].textContent).toBe(display);
});

test("renders labels, ids, release events and future stage and metric names as literal text", async () => {
  const label = '<img src=x onerror="alert(1)">', id = "<script>x</script>", event = '<a href="javascript:x">x</a>';
  const body = { ...view({ ...group, group: "<b>group</b>", stage: "later", ready_for: null, blocked_by: { shape: id, metric: "<i>metric</i>" },
    shapes: [{ ...mirror, label, id, release_event: event }] }), release_event: event };
  render(<ShapesPanel api={async () => body} />);
  const region = screen.getByRole("region", { name: "Question shapes" });
  await within(region).findByRole("table");
  for (const value of [label, id, event, "<b>group</b>", "later", "<i>metric</i>"]) expect(region).toHaveTextContent(value);
  expect(region.querySelector("img,script,b,i,a")).toBeNull();
});

test("renders loading then empty, and errors as alerts", async () => {
  let finish;
  const api = vi.fn(() => new Promise(resolve => { finish = resolve; }));
  const { rerender } = render(<ShapesPanel api={api} />);
  expect(screen.getByRole("status")).toHaveTextContent("Loading question shapes…");
  await act(async () => { finish(view()); });
  expect(screen.getByText("No question shapes are declared in this release.")).toBeVisible();
  rerender(<ShapesPanel api={async () => ({ error: "Not permitted: <script>x</script>" })} />);
  expect(await screen.findByRole("alert")).toHaveTextContent("Not permitted: <script>x</script>");
  expect(screen.queryByRole("table")).toBeNull();
});

test("refreshes once only after observing completion of the same relevant job", async () => {
  const api = vi.fn(async () => view());
  const { rerender } = render(<ShapesPanel api={api} job={{ id: "initial", step: "checks", state: "done" }} />);
  await screen.findByText("No question shapes are declared in this release.");
  const job = async (id, step, state) => {
    await act(async () => { rerender(<ShapesPanel api={api} job={{ id, step, state }} />); });
  };
  for (const step of ["checks", "release", "rollback"]) {
    await job(step, step, "running");
    await job(step, step, "done");
    await job(step, step, "done");
  }
  await job("new", "checks", "done");
  await job("improve", "improve", "running");
  await job("improve", "improve", "done");
  await job("failed", "release", "running");
  await job("failed", "release", "failed");
  expect(api.mock.calls).toEqual(Array.from({ length: 4 }, () => ["/shapes"]));
});

test("retains a legacy example replay verdict when the underlying counts are unavailable", async () => {
  const legacy = { ...mirror, examples_replayed: false,
    tests: { ...mirror.tests, examples_replayed: null, examples_total: null } };
  render(<ShapesPanel api={async () => view({ ...group, shapes: [legacy] })} />);
  const row = await screen.findByRole("row", { name: /s.alpha Alpha/ });
  expect(row).toHaveTextContent("Examples not replayed");
  expect(row).not.toHaveTextContent("0 of 0 examples");
});

test("invalid field values never appear as markup or JavaScript object text", async () => {
  const invalid = { ...mirror, label: { title: "Alpha" }, wrong_figures: Number.NaN,
    tests: { passed: "12", total: -1 }, live: { enough: true, agreed: Infinity, questions: "100", agreement: 1 } };
  render(<ShapesPanel api={async () => view(3, { ...group, shapes: [null, invalid] }, { ...group, shapes: "bad" })} />);
  const row = await screen.findByRole("row", { name: /s.alpha/ });
  expect(row).toHaveTextContent("— of — passed");
  expect(row).not.toHaveTextContent(/NaN|Infinity|undefined|null|\[object Object\]/);
});

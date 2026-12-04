import React, { useEffect, useRef } from "react";
import { Panel } from "../../components/shared/Controls";
import { useResource } from "./contextState";

const stages = { specify: "Specify", shadow: "Shadow", graph_first: "Graph first", retired: "Retired" };
const metrics = { M1: "test agreement", M2: "wrong figures", M3: "live agreement", M4: "disagreements reviewed",
  M5: "live volume", M6: "graph declines", M7: "releases held", M8: "owner sign-off", Q2: "early release reviews",
  Q15: "takeover reviews", tests: "approved tests", V06: "worked examples", V07: "coupled group" };
const columns = ["Shape", "Stage", "Tests", "Live", "Disagreements", "Declines", "Releases held"];
const text = value => typeof value === "string" && value.length ? value : "—";
const count = value => Number.isInteger(value) && value >= 0 ? value.toLocaleString("en-US") : "—";
const stage = value => Object.hasOwn(stages, text(value)) ? stages[value] : text(value);
const records = list => Array.isArray(list) ? list.filter(row => row && typeof row === "object" && !Array.isArray(row)) : [];

function Verdict({ group }) {
  if (typeof group.ready_for === "string") return <span className="badge ok">Ready for {stage(group.ready_for)}</span>;
  if (group.blocked_by) {
    const metric = text(group.blocked_by.metric);
    return <span className="badge warn">Held: {text(group.blocked_by.shape)} · {Object.hasOwn(metrics, metric) ? `${metrics[metric]} (${metric})` : metric}</span>;
  }
  return null;
}

function Live({ shape }) {
  const live = shape.live;
  if (!live) return "—";
  let agreement = "";
  if (live.enough !== true) agreement = " · not enough evidence";
  else if (!shape.born && typeof shape.replaces === "string") {
    const measured = Number.isFinite(live.agreement) && Number.isInteger(live.questions) && live.questions > 0 &&
      Number.isInteger(live.agreed) && live.agreed >= 0 && live.agreed <= live.questions;
    if (measured) {
      const percent = Math.floor(live.agreed * 1000 / live.questions) / 10;
      agreement = ` · ${percent === 100 ? "100" : percent.toFixed(1)}% agree`;
    }
  }
  return <>{count(live.questions)} questions{agreement}</>;
}

function Scores({ shape }) {
  const tests = shape.tests;
  if (!tests) return "—";
  return <>{count(tests.passed)} of {count(tests.total)} passed · {count(shape.wrong_figures)} wrong figures
    {tests.agreed != null && <><br />{count(tests.agreed)} of {count(tests.compared)} tests agree</>}
    <br />{tests.examples_total != null
      ? `${count(tests.examples_replayed)} of ${count(tests.examples_total)} examples replayed`
      : typeof shape.examples_replayed === "boolean"
        ? shape.examples_replayed ? "Examples replayed" : "Examples not replayed"
        : "Examples —"}
  </>;
}

function ShapeGroup({ group }) {
  return <tbody><tr><th scope="rowgroup" colSpan={columns.length}>
    Group <code>{text(group.group)}</code> · {stage(group.stage)}{group.mixed_stages === true && " (mixed stages)"}{" "}<Verdict group={group} />
  </th></tr>
    {records(group.shapes).map((s, index) => <tr key={`${text(s.id)}-${index}`}>
      <th scope="row"><code>{text(s.id)}</code>{s.label != null && <> {text(s.label)}</>}
        <br /><span className="muted">{s.born === true ? "born in the graph" : `mirrors ${text(s.replaces)}`}</span>
        {s.release_event != null && <><br /><span className="muted">Release {text(s.release_event)}</span></>}
      </th>
      <td>{stage(s.stage)}</td><td><Scores shape={s} /></td><td><Live shape={s} /></td>
      <td>{s.disagreements ? `${count(s.disagreements.open)} open · ${count(s.disagreements.reviewed)} reviewed` : "—"}</td>
      <td>{s.declines ? `graph ${count(s.declines.graph)} · coded ${count(s.declines.coded)}` : "—"}</td>
      <td>{count(s.releases_held)}</td>
    </tr>)}
  </tbody>;
}

export default function ShapesPanel({ api, job }) {
  const { data, refresh } = useResource(api, "/shapes");
  const previous = useRef(null);
  const id = job?.id, state = job?.state, step = job?.step;
  useEffect(() => {
    if (id && previous.current?.id === id && previous.current.state === "running" && state === "done" &&
        ["checks", "release", "rollback"].includes(step)) refresh();
    previous.current = { id, state };
  }, [id, state, step, refresh]);

  const groups = records(data?.groups);
  return <Panel id="shapes" aria-labelledby="shapes-title"><h2 id="shapes-title">Question shapes</h2>
    {data === null ? <p role="status">Loading question shapes…</p>
      : data.error ? <p role="alert">{text(data.error)}</p>
      : !groups.length ? <p id="shapes-empty">No question shapes are declared in this release.</p>
      : <>{data.release_event != null && <p>Latest folded release event <code>{text(data.release_event)}</code>.</p>}
        <div className="scroll"><table aria-label="Question shapes by coupled group">
          <thead><tr>{columns.map(column => <th key={column} scope="col">{column}</th>)}</tr></thead>
          {groups.map((group, index) => <ShapeGroup key={`${text(group.group)}-${index}`} group={group} />)}
        </table></div></>}
  </Panel>;
}

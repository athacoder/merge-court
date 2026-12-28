import { type CSSProperties, useEffect, useState } from "react";

type Check = "by_table" | "by_cell" | "by_answers";
type Step = { sql: string; answer: unknown[][] | null };
type Change = { sql: string; then: unknown[][] | null; now: unknown[][] | null };
type Value = string | number | null;
type Story = {
  title: string;
  tasks: [string, string];
  logs: [Step[], Step[]];
  cells: { row: string; column: string; was: Value; merged: Value; serial: Value }[];
  ours: string;
  changed: Change[];
};
type Pair = {
  jobs: [string, string];
  n: number;
  count: Record<string, number>;
  how: Record<string, number>;
  example: { first: string; second: string; changed: Change[] } | null;
};
type Study = {
  jobs: string[];
  pairs: Pair[];
  total: {
    cases: number;
    collide: number;
    fine: number;
    wrong: Record<Check, number>;
    stopped: Record<Check, number>;
    solved: number;
    pairs: number;
    pairs_wrong: number;
    wrong_same_job: number;
  };
  stories: Story[];
  model: {
    name: string;
    cases: number;
    kept: number;
    collide: number;
    fine: number;
    wrong: Record<Check, number>;
    stopped: Record<Check, number>;
    solved: number;
    did_the_task: number;
    nobody_left: number;
  };
};

const pct = (a: number, b: number) => (b ? `${((100 * a) / b).toFixed(a && a / b < 0.1 ? 1 : 0)}%` : "none");
const show = (v: Value) => (v === null ? "empty" : String(v));

function answer(rows: unknown[][] | null): string {
  if (rows === null) return "";
  if (!rows.length) return "nothing";
  const text = rows.map((r) => r.join(", ")).join("; ");
  return text.length > 90 ? `${text.slice(0, 90)} ...` : text;
}

function Agent({ who, task, log, changed }: { who: "a" | "b"; task: string; log: Step[]; changed: Change[] }) {
  return (
    <article className={`agent ${who}`}>
      <h3>{who === "a" ? "First agent" : "Second agent"}</h3>
      <p>{task}</p>
      <ol>
        {log.map((s, i) => {
          const stale = who === "b" && changed.find((c) => c.sql === s.sql);
          return (
            <li key={i}>
              <code>{s.sql}</code>
              {s.answer && (
                <span className="answer">
                  {answer(s.answer)}
                  {stale && (
                    <em>
                      {" "}
                      After the first agent: <b>{answer(stale.now)}</b>
                    </em>
                  )}
                </span>
              )}
            </li>
          );
        })}
      </ol>
    </article>
  );
}

function Stories({ stories }: { stories: Story[] }) {
  const [at, setAt] = useState(0);
  const s = stories[at]!;
  const cells = s.cells.filter((c) => c.merged !== c.serial);
  const sent = s.ours === "an answer changed";
  return (
    <section className="case" aria-label="Three merges that go wrong">
      <div className="tabs" role="group" aria-label="Pick a case">
        {stories.map((x, i) => (
          <button key={x.title} type="button" aria-pressed={i === at} onClick={() => setAt(i)}>
            {x.title}
          </button>
        ))}
      </div>
      <div className="sides">
        <Agent who="a" task={s.tasks[0]} log={s.logs[0]} changed={s.changed} />
        <Agent who="b" task={s.tasks[1]} log={s.logs[1]} changed={s.changed} />
      </div>
      <svg className="join" viewBox="0 0 400 70" preserveAspectRatio="none" aria-hidden="true">
        <path className="a" d="M100 0C100 45 194 20 194 70" />
        <path className="b" d="M300 0C300 45 206 20 206 70" />
      </svg>
      <div className="result">
        <table>
          <caption>No cell was set to two different values, so a merge of cells goes through.</caption>
          <thead>
            <tr>
              <th scope="col">Cell</th>
              <th scope="col">Before</th>
              <th scope="col">Cells merged</th>
              <th scope="col">One after the other</th>
            </tr>
          </thead>
          <tbody>
            {cells.map((c) => (
              <tr key={c.row + c.column}>
                <th scope="row">
                  {c.row}, {c.column.replace("_", " ")}
                </th>
                <td>{show(c.was)}</td>
                <td className="bad">{show(c.merged)}</td>
                <td>{show(c.serial)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p>
          {sent ? (
            <>
              <b>Merge Court sends it back.</b> The second agent asked a question whose answer is no
              longer true.
            </>
          ) : (
            <>
              <b>Merge Court merges it correctly.</b> No answer changed, so it runs the second
              agent's statements again on the new data.
            </>
          )}
        </p>
      </div>
    </section>
  );
}

function wrongShare(p: Pair): number {
  return (p.count["collide by_cell wrong"] ?? 0) / p.n;
}

function Matrix({ study }: { study: Study }) {
  const [pick, setPick] = useState<Pair>(
    () => study.pairs.reduce((a, b) => (wrongShare(b) > wrongShare(a) ? b : a)),
  );
  const find = (a: string, b: string) =>
    study.pairs.find((p) => (p.jobs[0] === a && p.jobs[1] === b) || (p.jobs[0] === b && p.jobs[1] === a))!;
  const n = study.jobs.length;
  const collide = Object.entries(pick.count)
    .filter(([k]) => k.startsWith("collide by_cell"))
    .reduce((s, [, v]) => s + v, 0);
  const wrong = pick.count["collide by_cell wrong"] ?? 0;
  return (
    <div className="matrix">
      <div className="scroll" tabIndex={0} role="region" aria-label="Wrong merges for every pair of jobs">
        <div className="grid" style={{ "--n": n } as CSSProperties}>
          {study.jobs.map((a, i) => (
            <div className="row" key={a}>
              <span className="name">{a}</span>
              {study.jobs.slice(0, i + 1).map((b) => {
                const p = find(a, b);
                const share = wrongShare(p);
                return (
                  <button
                    key={b}
                    type="button"
                    aria-pressed={p === pick}
                    aria-label={`${a} and ${b}: ${pct(share, 1)} wrong merges`}
                    style={{ "--share": share } as CSSProperties}
                    className={share > 0.45 ? "deep" : ""}
                    onClick={() => setPick(p)}
                  >
                    {share ? Math.round(share * 100) : ""}
                  </button>
                );
              })}
            </div>
          ))}
          <div className="row feet" aria-hidden="true">
            <span className="name" />
            {study.jobs.map((a) => (
              <span key={a}>{a}</span>
            ))}
          </div>
        </div>
      </div>
      <aside aria-live="polite">
        <h3>
          {pick.jobs[0]} and {pick.jobs[1]}
        </h3>
        <p>
          In {pick.n} random shops these two collided {collide} times. The cell check let {wrong} of
          those through with a wrong result. Merge Court let through none.
        </p>
        {pick.example ? (
          <>
            <p className="quote a">{pick.example.first}</p>
            <p className="quote b">{pick.example.second}</p>
            <p>
              The second agent had seen <b>{answer(pick.example.changed[0]!.then)}</b>. After the first
              one it was <b>{answer(pick.example.changed[0]!.now)}</b>.
            </p>
          </>
        ) : (
          <p>{wrong ? "No answer had changed, so replaying the statements gave the right result." : ""}</p>
        )}
      </aside>
    </div>
  );
}

function Scores({
  wrong,
  stopped,
  collide,
  fine,
}: {
  wrong: Record<Check, number>;
  stopped: Record<Check, number>;
  collide: number;
  fine: number;
}) {
  return (
    <div className="scroll" tabIndex={0} role="region" aria-label="The three checks">
      <table className="scores">
        <thead>
          <tr>
            <th scope="col">Refuse a merge unless</th>
            <th scope="col">Wrong merges let through</th>
            <th scope="col">Good merges stopped</th>
          </tr>
        </thead>
        <tbody>
          {(["by_table", "by_cell", "by_answers"] as Check[]).map((c) => (
            <tr key={c} className={c}>
              <th scope="row">
                {c === "by_table" ? "No table changed twice" : c === "by_cell" ? "No cell changed twice" : "Every answer still holds"}
                <small>
                  {c === "by_table" ? "The strict way" : c === "by_cell" ? "The rule Dolt uses" : "Merge Court"}
                </small>
              </th>
              <td>
                <b>{pct(wrong[c], collide)}</b>
                <i style={{ width: `${(100 * wrong[c]) / Math.max(collide, 1)}%` }} />
                <small>
                  {wrong[c]} of {collide}
                </small>
              </td>
              <td>
                <b>{pct(stopped[c], fine)}</b>
                <i style={{ width: `${(100 * stopped[c]) / Math.max(fine, 1)}%` }} />
                <small>
                  {stopped[c]} of {fine}
                </small>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function App() {
  const [study, setStudy] = useState<Study>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    fetch("./study.json")
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(setStudy, () => setFailed(true));
  }, []);
  if (failed) return <p className="wait">The results could not be loaded. Reload the page to try again.</p>;
  if (!study) return <p className="wait">Loading the results</p>;
  const { total, model } = study;

  return (
    <>
      <header>
        <p className="brand">Merge Court</p>
        <h1>
          Two <span className="a">good</span> <span className="b">changes</span> can make one bad merge
        </h1>
        <p className="lead">
          Agents now work on their own branch of a data lake, and a tool merges the branches. The tool
          compares what each agent wrote. The mistake is usually in what an agent read.
        </p>
      </header>
      <main>
        <Stories stories={study.stories} />

        <section>
          <h2>Ask the agent's questions again</h2>
          <p>
            Merge Court keeps a log of every question an agent asked and the answer it got. To merge, it
            runs the log again on the newest data. If every answer is the same, the agent would have
            done the same, so the new result is right. If an answer changed, it tries the other order.
            If that fails too, the agent gets its branch back with the question and both answers.
          </p>
          <Scores wrong={total.wrong} stopped={total.stopped} collide={total.collide} fine={total.fine} />
          <p>
            These are {total.cases.toLocaleString("en")} merges of two jobs in a small shop, on random
            data. A merge counts as right if it equals doing one job after the other, in either order.
            That was checked by doing both. In {total.collide} of them the plain merge fails. Merge
            Court still merged {total.solved} of those correctly without asking anyone.
          </p>
        </section>

        <section>
          <h2>Which jobs do not mix</h2>
          <p>
            The number is how often, out of 100 merges, the cell check lets a wrong result through. It
            happens in {total.pairs_wrong} of {total.pairs} pairs. {total.wrong_same_job} of the{" "}
            {total.wrong.by_cell} wrong merges come from two agents doing the same kind of job, so the
            share in real use depends on how often that happens. These jobs also pick from only a few
            products and customers. Pick a square to see a case.
          </p>
          <Matrix study={study} />
        </section>

        {model.kept > 0 && (
          <section>
            <h2>With a real model</h2>
            <p>
              Here {model.name} did the same jobs on this laptop, writing its own SQL. To find the truth,
              it did the second job again after the first one, and the other way round. The pairs were
              chosen so that half of them collide when done by code.
            </p>
            <Scores wrong={model.wrong} stopped={model.stopped} collide={model.collide} fine={model.fine} />
            <p>
              {model.kept} of {model.cases} pairs finished. That is few, so read the shares as rough. The
              model did its task correctly in {model.did_the_task} of {model.kept * 2} first runs.
              Merge Court does not judge that. It only checks that a merge gives what the same model
              would have done on its own.
            </p>
            {model.nobody_left > 0 && (
              <p>
                {model.nobody_left} of the {model.stopped.by_answers} good merges it stopped were off-duty
                requests. This model takes the last person off duty even after seeing that nobody else
                is on, so by the rule above an empty rota counts as right. Stopping those was still
                the better call.
              </p>
            )}
          </section>
        )}

        <section className="limits">
          <h2>What it does not do</h2>
          <ul>
            <li>
              It only knows questions that went through it. If an agent learned something elsewhere, for
              example by email or from an earlier session, a change there goes unseen.
            </li>
            <li>It assumes that the same answers lead to the same changes. A model that is not repeatable breaks that.</li>
            <li>
              Statements that depend on the clock or on chance give a new answer each time, so they
              always look changed.
            </li>
            <li>It sends back more than it must when an agent looks at far more than it needs.</li>
            <li>The other two checks are my own versions of the rule. Dolt itself was not run.</li>
            <li>
              Every merge runs the agent's statements again. On large tables that costs as much as they
              cost the first time.
            </li>
          </ul>
        </section>
      </main>
      <footer>
        <p>
          The idea is old: databases call it serializable isolation.{" "}
          <a href="https://arxiv.org/abs/2606.15376">CoAgent</a> brings it to agents on live systems, and
          leaves branches aside. <a href="https://arxiv.org/abs/2607.08319">GitLake</a> describes branches
          and merges for agents on a data lake.
        </p>
      </footer>
    </>
  );
}

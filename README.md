# Merge Court

Two AI agents work on two branches of the same data lake. Each change is fine alone. Can the branches be merged?

Tools that merge data branches compare what each side wrote. The mistake is usually in what one side read: two people each go off duty because the other was still on duty. Merge Court keeps the questions each agent asked, asks them again on the newest data, and merges only if the answers still hold.

## Results

4,680 merges of two jobs in a small made-up shop, on random data. In 303 of them, putting the changed cells together is impossible or gives a wrong result.

| Refuse a merge unless | Wrong merges let through | Good merges stopped |
|---|---|---|
| No table changed twice | 0 of 303 | 563 of 4,377 |
| No cell changed twice, as in Dolt | 138 of 303 | 0 of 4,377 |
| **Every answer still holds (Merge Court)** | 0 of 303 | 38 of 4,377 |

- Merge Court merged 129 of the 303 correctly without asking anyone. It sent back the rest.
- **The share depends on the jobs.** 129 of the 138 wrong merges come from two agents doing the same kind of job, and only 8 of 78 pairs of jobs ever produce one.

### With a real model

qwen2.5-coder:7b did 40 pairs of the same jobs and wrote its own SQL. 40 finished. The truth is what the same model does when it works after the other one. Half the pairs were picked because they collide when done by code.

| Refuse a merge unless | Wrong merges let through | Good merges stopped |
|---|---|---|
| No table changed twice | 0 of 15 | 25 of 25 |
| No cell changed twice, as in Dolt | 4 of 15 | 0 of 25 |
| **Every answer still holds (Merge Court)** | 0 of 15 | 5 of 25 |

This is a small sample, so read it as a check that the idea survives a real model. All 5 good merges it stopped are off-duty requests: this model takes the last person off duty even after seeing that nobody else is on, so by the strict rule an empty rota counts as right.

"Right" means equal to doing one job after the other, in either order. That is not reasoned out. Both jobs really run again, in both orders, for every case.

## How it decides

1. Replay the branch's log, questions and changes, on the newest main.
2. Every answer the same: the agent would have done the same. Publish the replayed state. This is right even where merging cells is not, such as two 10% price rises that must add up to 21%.
3. An answer changed: put the branch before the others instead. If none of their answers change, that order is right too.
4. Otherwise the branch goes back, with each question, the old answer and the new one.

## Try it

```
pip install -e ".[dev]"
merge-court demo                 # two agents on a real Iceberg lakehouse
merge-court coded                # all pairs of jobs
merge-court models               # the same with a local model, needs Ollama
merge-court study
cd web && npm install && npm run build && cd .. && merge-court serve
```

In your own code:

```python
start = lake.head()
branch = Branch(lake.read(start))
branch.ask("SELECT count(*) FROM staff WHERE on_duty = 1")
branch.change("UPDATE staff SET on_duty = 0 WHERE id = 1")
verdict = settle(lake, start, branch, "agent A")
if not verdict.passed:
    print(explain(verdict))      # hand this back to the agent
```

## The lakehouse

Tables are Apache Iceberg, through PyIceberg. A commit names one snapshot of every table and carries its author's log. Moving `main` is one row in one database, so readers see all tables change together or none, and a publish onto an old `main` fails and is judged again. SQL runs in DuckDB, without access to files or the network, because a model writes it.

## Limits

- It knows only the questions that went through it. A fact from an email or an earlier session is invisible. The same goes for data pasted into a prompt.
- It assumes that the same answers lead to the same changes.
- Statements that use the clock or chance always look changed.
- An agent that looks at far more than it needs is sent back more often than necessary.
- The two other checks are my own versions of the rule. Dolt itself was not run.
- Every merge runs the log again. Tables are copied into memory and rewritten whole, so this version is for small tables.
- The shop is made up, and its jobs pick from few products so that they meet. The share of bad merges in real use is probably lower. The comparison between the checks is the result.

## Earlier work

This is serializable isolation, checked by value. [CoAgent](https://arxiv.org/abs/2606.15376) brings it to agents on live systems and leaves branches aside. [GitLake](https://arxiv.org/abs/2607.08319) describes branches and merges for agents on Iceberg. [Dolt](https://docs.dolthub.com/concepts/dolt/git/conflicts) finds conflicts by cell, which is the "cell" check here.

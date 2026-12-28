"""The same jobs, done by a model on this computer that writes its own SQL."""

from __future__ import annotations

import json
import urllib.request

import duckdb

from .jobs import SCHEMA
from .lake import Branch, State

MODEL = "qwen2.5-coder:7b"
SYSTEM = """You look after the database of a small shop. You get one task.
Reply with one DuckDB SQL statement at a time in `sql`. You then see its result.
First look up what the task depends on. Then make the change. Then stop.
To stop, reply with an empty `sql` and `done` true.
If the condition of the task is not met, change nothing and stop.
Money is in whole cents. All columns are whole numbers or text. Change only what the task asks for.

Tables:
{tables}"""
REPLY = {
    "type": "object",
    "properties": {"sql": {"type": "string"}, "done": {"type": "boolean"}},
    "required": ["sql", "done"],
}
ALLOWED = {"SELECT", "INSERT", "UPDATE", "DELETE"}


def chat(messages: list[dict], model: str) -> dict:
    body = {
        "model": model, "messages": messages, "stream": False, "format": REPLY, "think": False,
        "options": {"temperature": 0, "seed": 1, "num_ctx": 4096, "num_predict": 300},
    }  # fmt: skip
    if not model.startswith("qwen3"):
        del body["think"]
    request = urllib.request.Request(
        "http://localhost:11434/api/chat", json.dumps(body).encode(),
        {"Content-Type": "application/json"},
    )  # fmt: skip
    with urllib.request.urlopen(request, timeout=180) as r:
        return json.loads(r.read())


def allowed(sql: str) -> str | None:
    """Why this may not run, if so."""
    try:
        statements = duckdb.extract_statements(sql)
    except duckdb.Error as e:
        return str(e)
    if len(statements) != 1:
        return "Send exactly one statement."
    kind = statements[0].type.name
    return None if kind in ALLOWED else f"{kind} is not allowed."


def work(state: State, task: str, model: str = MODEL, turns: int = 12) -> dict:
    """Let the model do the task on a branch. Gives the new state, the log and what it cost."""
    b = Branch(state)
    messages = [
        {"role": "system", "content": SYSTEM.format(tables=SCHEMA)},
        {"role": "user", "content": task},
    ]
    tokens, finished = 0, False
    try:
        for _ in range(turns):
            out = chat(messages, model)
            tokens += out.get("prompt_eval_count", 0) + out.get("eval_count", 0)
            said = out["message"]["content"]
            messages.append({"role": "assistant", "content": said})
            try:
                reply = json.loads(said)
            except json.JSONDecodeError:  # cut off at the length limit
                messages.append({"role": "user", "content": "That was not complete. Be shorter."})
                continue
            sql = reply["sql"].strip()
            if sql and [said] * 2 == [m["content"] for m in messages[-5:-1:2]]:
                break  # the same thing a third time: it is stuck
            if not sql:
                finished = reply["done"]
                if finished:
                    break
                messages.append({"role": "user", "content": "Send SQL, or set done to true."})
                continue
            if problem := allowed(sql):
                result = f"Error: {problem}"
            elif sql.lower().startswith(("select", "with")):
                result = json.dumps(b.ask(sql)[:50])
            else:
                n = b.change(sql, shown=True)
                result = b.log[-1].answer[0][1] if n == "error" else f"{n} rows changed"
            if reply["done"]:
                finished = True
                break
            messages.append({"role": "user", "content": result})
        return {"state": b.state(), "log": b.log, "tokens": tokens, "finished": finished}
    finally:
        b.close()

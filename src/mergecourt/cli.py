"""Command line."""

from __future__ import annotations

import json
import random
import tempfile
from pathlib import Path

import typer

from . import agent, court
from . import study as s
from .jobs import go_off_duty, shop
from .lake import Branch, Lake

app = typer.Typer(no_args_is_help=True, add_completion=False)
RESULTS = Path("results")


@app.command()
def demo() -> None:
    """Two agents take someone off duty at the same time, on a real Iceberg lakehouse."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        lake = Lake.create(Path(folder) / "lake", shop())
        start = lake.head()
        jobs = {}
        for seed in range(20):  # one job for Asha, one for Ben
            job = go_off_duty(random.Random(seed))
            jobs.setdefault(job.text, job)
        branches = []
        for name, job in zip("AB", jobs.values(), strict=True):
            branch = Branch(lake.read(start))
            job.run(branch)
            branches.append((f"agent {name}", branch))
            typer.echo(f"agent {name}: {job.text}")
        for name, branch in branches:
            v = court.settle(lake, start, branch, name)
            typer.echo(f"\n{name}: {'merged' if v.passed else court.explain(v)}")


@app.command()
def coded(n: int = 60, workers: int = 8) -> None:
    """All pairs of jobs, written as code."""
    typer.echo(s.total(s.coded(RESULTS / "coded.json", n, workers)))


@app.command()
def models(n: int = 40, model: str = agent.MODEL) -> None:
    """Pairs of jobs done by a local model through Ollama. Goes on where it stopped."""
    s.modelled(RESULTS / "models.jsonl", n, model)


@app.command()
def study(out: Path = Path("web/public/study.json")) -> None:
    """Write what the site shows."""
    out.write_text(json.dumps(s.study(RESULTS), allow_nan=False), encoding="utf-8")
    typer.echo(f"wrote {out}")


@app.command()
def serve(port: int = 8808) -> None:
    """Show the site."""
    import functools
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    site = Path(__file__).parents[2] / "web" / "dist"
    typer.echo(f"http://localhost:{port}")
    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(site))
    ThreadingHTTPServer(("127.0.0.1", port), handler).serve_forever()


if __name__ == "__main__":
    app()

"""Load and score WorkBuddy tasks with plain Harbor and a fake judge model.

Each task runs as one ``harbor run`` trial with the model-free ``nop`` agent, and
Harbor loads
``workbuddy_bench.judge:CompositeVerifier`` through ``--verifier``. Verifier-side
LLM/VLM judges reach a local fake OpenAI-compatible endpoint through
``WORKBUDDY_VERIFIER_LLM_*``. No run.sh, no local_proxy, no model quota.

Usage (Docker required)::

    uv run python scripts/smoke/harbor_verifier_smoke.py \\
        datasets/wb-bench-code-v1.0/tasks/<task> \\
        datasets/wb-bench-web-v1.0/tasks/<task>

Exits non-zero when any trial has no verifier rewards or a judge error.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from workbuddy_bench.runner.prepare_tasks import (
    COMPOSITE_VERIFIER_IMPORT_PATH,
    prepare_tasks,
)

FAKE_JUDGE_ANSWER = "PASS: fake judge for the Harbor smoke run."
JUDGE_REQUESTS: list[str] = []


class FakeJudge(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        model = json.loads(body or b"{}").get("model", "")
        JUDGE_REQUESTS.append(self.path)
        payload = json.dumps(
            {
                "id": "fake",
                "object": "chat.completion",
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": FAKE_JUDGE_ANSWER},
                    }
                ],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args: object) -> None:
        pass


def stage_task(task_dir: Path, root: Path) -> Path:
    dataset_dir = task_dir.parent.parent
    staged_dataset = root / dataset_dir.name
    if not staged_dataset.exists():
        staged_dataset.mkdir(parents=True)
        shutil.copy2(dataset_dir / "dataset.toml", staged_dataset / "dataset.toml")
        if (dataset_dir / "shared").is_dir():
            shutil.copytree(dataset_dir / "shared", staged_dataset / "shared")
    staged_task = staged_dataset / "tasks" / task_dir.name
    shutil.copytree(task_dir, staged_task)
    prepare_tasks(staged_task)
    return staged_task


def run_trial(task_dir: Path, *, jobs_dir: Path, judge_url: str) -> dict:
    job_name = f"smoke-{task_dir.name}-{uuid.uuid4().hex[:8]}"
    command = [
        str(Path(sys.executable).parent / "harbor"),
        "run",
        "--path", str(task_dir),
        "--agent", "nop",
        "--verifier", COMPOSITE_VERIFIER_IMPORT_PATH,
        "--jobs-dir", str(jobs_dir),
        "--job-name", job_name,
        "--n-concurrent", "1",
        "--yes",
        "--quiet",
        "--ve", f"WORKBUDDY_VERIFIER_LLM_BASE_URL={judge_url}",
        "--ve", "WORKBUDDY_VERIFIER_LLM_API_KEY=fake",
        "--ve", "WORKBUDDY_VERIFIER_LLM_MODEL=fake-judge",
    ]
    print(f"[smoke] {task_dir.name}: harbor run", flush=True)
    completed = subprocess.run(command, check=False)
    if completed.returncode != 0:
        return {"ok": False, "error": f"harbor run exited {completed.returncode}"}
    results = sorted((jobs_dir / job_name).glob("*/result.json"))
    if not results:
        return {"ok": False, "error": "no trial result.json"}
    result = json.loads(results[0].read_text())
    score_path = results[0].parent / "verifier" / "score.json"
    score = json.loads(score_path.read_text()) if score_path.is_file() else {}
    outcome = {
        "rewards": (result.get("verifier_result") or {}).get("rewards"),
        "test_status": score.get("test_status"),
        "exception": (result.get("exception_info") or {}).get("exception_message"),
    }
    outcome["ok"] = bool(outcome["rewards"]) and outcome["test_status"] != "judge_error"
    return outcome


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("tasks", nargs="+", type=Path, help="Task directories inside a downloaded dataset.")
    parser.add_argument("--jobs-dir", type=Path, default=None, help="Keep Harbor job output here (default: temp dir).")
    args = parser.parse_args()

    server = ThreadingHTTPServer(("0.0.0.0", 0), FakeJudge)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    judge_url = f"http://host.docker.internal:{server.server_address[1]}/v1"

    with tempfile.TemporaryDirectory(prefix="wb-smoke-") as tmp:
        root = Path(tmp)
        jobs_dir = (args.jobs_dir or root / "jobs").resolve()
        outcomes = {
            task.name: run_trial(
                stage_task(task.resolve(), root / "datasets"),
                jobs_dir=jobs_dir,
                judge_url=judge_url,
            )
            for task in args.tasks
        }
    server.shutdown()

    print(json.dumps({"fake_judge_requests": len(JUDGE_REQUESTS), "tasks": outcomes}, indent=2))
    return 0 if all(outcome["ok"] for outcome in outcomes.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())

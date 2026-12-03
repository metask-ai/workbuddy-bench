# Running WorkBuddy Bench tasks with plain Harbor

`scripts/run.sh` is one way to run the bench. The datasets and the
`workbuddy_bench` judge also work with an ordinary Harbor 0.26 install, with any
Harbor agent and without `run.sh`, `local_proxy`, or the job manifest. This page
lists what such a caller has to provide.

## Install

Install the package into the same environment as Harbor:

```bash
uv tool install harbor==0.26.0 --with <path-to-this-checkout>
```

`pyproject.toml` pins `harbor==0.26.0`, so the two resolve together.

## Datasets

Download the subsets as described in [`datasets/README.md`](../datasets/README.md).
The layout is unchanged: `datasets/wb-bench-<subset>-v1.0/tasks/<task-id>/`. Point
Harbor at a task directory or at the `tasks/` directory (`harbor run --path ...`).

## Verifier

| Subset | Verifier |
|---|---|
| code, web, office | `workbuddy_bench.judge:CompositeVerifier` |
| sec | Harbor's built-in verifier (do not set a verifier import path) |

Harbor only reads the verifier import path from the **job** config, not from
`task.toml`. Pass it with `harbor run --verifier workbuddy_bench.judge:CompositeVerifier`
or as `verifier.import_path` in the job config. `CompositeVerifier` takes no
kwargs; dataset behaviour comes from `dataset.toml` and `shared/verifier/plugin.py`.

## Judge model

The web visual/LLM judge (and the office rubric judge when enabled) call an
OpenAI-compatible Chat Completions endpoint from inside the task container. Pass
the endpoint as verifier environment variables (`harbor run --ve KEY=VALUE` or
`verifier.env` in the job config):

| Variable | Value |
|---|---|
| `WORKBUDDY_VERIFIER_LLM_BASE_URL` | Base URL ending in `/v1`; `/chat/completions` is appended |
| `WORKBUDDY_VERIFIER_LLM_API_KEY` | Bearer token |
| `WORKBUDDY_VERIFIER_LLM_MODEL` | Model name sent in the request |
| `WORKBUDDY_VERIFIER_LLM_MAX_OUTPUT_TOKENS` | Optional output token cap (default 32768) |

Web tasks with model-judged items fail with "verifier LLM route is not configured"
when any of the first three is missing. To match the `run.sh` web defaults, also pass
`WEB_BENCH_LLM_JUDGE_MODE=full` and `WEB_BENCH_LLM_TIMEOUT_SEC=1200`. The URL must
be reachable from the container: a service on the Docker host is reachable as
`host.docker.internal`, which every task's `environment/docker-compose.yaml`
already maps to the host gateway.

## Task rewrites

`run.sh` rewrites task files before a run. The rewrites are one function,
`workbuddy_bench.runner.prepare_tasks.prepare_tasks(tasks_path, agent_user=None,
verifier_user=None)`, also available as
`python -m workbuddy_bench.runner.prepare_tasks <tasks_path> [--agent-user U] [--verifier-user U]`.
It edits files in place, so run it on a copy of the dataset. It is idempotent and
does three things:

- adds the `host.docker.internal:host-gateway` mapping to the task compose file
  (on the egress sidecar for tasks with a restricted network);
- writes `[verifier].import_path` into `task.toml` (informational; see above);
- with `agent_user` / `verifier_user`, writes `[agent].user` / `[verifier].user`.

The published archives already contain the host-gateway mapping, so a plain run
needs no rewrite. Leave the users unset unless the agent creates that user in the
container: Harbor then runs both phases as the image default (root).

## Host-side judge

None of the four subsets enable the host-side white-box judge by default. When
needed it runs over finished Harbor job directories without a manifest or
`run.sh`:

```bash
python -m workbuddy_bench.runner.run_post_judge \
    --job-config configs/jobs/<job>.yaml --jobs <harbor-job-dir>
```

## Smoke check

`scripts/smoke/harbor_verifier_smoke.py` runs given tasks through `harbor run`
with the `nop` agent and a fake local judge model, and fails when a trial has no
rewards or a judge error. It needs Docker and spends no model quota:

```bash
uv run python scripts/smoke/harbor_verifier_smoke.py \
    datasets/wb-bench-code-v1.0/tasks/api_contract-hard-markup_errors \
    datasets/wb-bench-web-v1.0/tasks/animated-explainer-L3-028
```

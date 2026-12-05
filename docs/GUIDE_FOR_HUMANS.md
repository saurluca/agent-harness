# The harness in plain words

Read top to bottom. Each level adds detail. Stop whenever you have enough.

## Level 1: The goal (30 seconds)

AI agents are good at sounding right. They are not always right.
They may pick the wrong definition. They may follow a trick hidden in the data.
They may leak personal data. And later nobody can say how an answer came about.

The **harness** sits between you and the agents. It makes them safe to use.

- You ask in plain language.
- Several agents do the work, each with its own limited rights.
- A separate agent checks the answer.
- You decide whenever the sources disagree.
- Every step is written to a log that cannot be edited in secret.

## Level 2: Four principles

1. **One core, many use cases.** A new use case is one YAML file. No new code.
2. **Trust is checked, not claimed.** A separate Checker redoes the numbers. Confidence is computed from checks. The model does not grade itself.
3. **Humans decide the hard calls.** If two sources disagree, the harness asks. It never picks silently.
4. **Everything is visible.** Each tool call, block and decision is logged. The log is hash-chained, so edits are detectable.

## Level 3: What happens when you ask a question

```
You ask
  -> Clarifier   understands the question, finds contradicting definitions, asks you
  -> Planner     writes a short plan
  -> Executor    runs the plan on the data
  -> Checker     recalculates the numbers on its own
  -> You         review only if something looks risky
  -> Actor       does an action (e.g. send an email) only after you approve
```

Some details:

- The Checker does not see how the Executor reasoned. It only gets the claims and the queries.
- The answer shows its sources, its assumptions and open points.
- Your decisions can be saved as your own knowledge. You can promote them to your department later.

## Level 4: The safety layer

Agents never touch data directly. Every call goes through one gate, the **proxy**. The proxy:

- checks that the role may use the tool,
- allows only read-only SQL,
- hides personal data before the model sees it,
- scans text from outsiders for hidden instructions and treats it as data only,
- keeps the run inside its **hard scope** (only the tables that fit the question),
- logs every call.

If an agent needs a table outside the scope, you are asked: "Allow once" or "Deny".

If you are outside the topic (for example an IT user asking a sales question), hard judgement calls can go to a named **domain expert** instead of you. The expert's answer becomes shared department knowledge.

## Level 5: Adding a use case

1. Put your CSV files in `data/`.
2. Copy a file in `usecases/` and edit it. Say which tables, which knowledge, which actions, which rules.
3. Restart. The use case appears in the UI.

The three demo use cases (sales KPIs, service reports, customer emails) work this way.

## Level 6: Running it

```bash
uv sync
export OPENROUTER_API_KEY=...        # optional
uv run python -m harness.api         # UI on http://localhost:8000
```

Without a key, the harness runs in an **offline test mode**. The steps run, but no real answer is calculated.
Models are listed in `models.yaml`. You can pick one per run in the UI.

## Honest limits

- **Prototype, not production.** Built for a hackathon.
- **Offline mode is a demo only.** It does not answer questions.
- **Actions are simulated.** "Send email" writes a line to `runs/outbox/`. Nothing is sent.
- **The Python sandbox is basic.** It runs in a separate process with no network and a stripped environment. It is not a hardened container.
- **Injection and PII detection use patterns.** They catch known shapes. A clever new trick may get through.
- **Checks depend on the model too.** The Checker is a model. Its recalculation is independent, not infallible.
- **Local storage.** Runs and knowledge are files on disk. No user login. Users are just names.
- **Scores on the benchmark are only as good as its gold answers.** One gold answer is approximate (top-5 defects).

## Where to go next

- Pitch and demo script: [PITCH.md](PITCH.md)
- Precise module reference: [GUIDE_FOR_AGENTS.md](GUIDE_FOR_AGENTS.md)
- Using Claude Code or Codex through the harness: [EXTERNAL_AGENTS.md](EXTERNAL_AGENTS.md)

# Brief-to-Board

A small internal-tool prototype that turns a messy client brief into a structured, reviewable project plan, with a human approval step before anything happens.

Someone types `/brief <client brief>` in Slack. An LLM agent analyzes it, returns validated JSON (status, risks, flags, deliverables, open questions, tasks), and posts the result back to Slack. For clear briefs, a person clicks **Approve** or **Reject**. Unclear, contradictory or suspicious briefs are flagged instead of planned.

> **Status: working prototype, not a production system.** It was built as a learning project to practice tool use, structured output, evals, guardrails and integrations. See [Current status](#current-status) for what is and isn't implemented.

## Why this exists

Turning a client brief into organized work is slow and inconsistent, and a model that confidently invents scope for a vague brief is worse than no model. The point of this project is the engineering around the model: validating its output, measuring changes with evals, handling bad input, and keeping a human in control of any action.

## Architecture

```mermaid
flowchart LR
    Slack["Slack<br/>/brief command and<br/>Approve / Reject buttons"] <--> Handler

    subgraph Service["Python service"]
        Handler["slack_app.py<br/>command and button handlers"] --> Agent["agent.py<br/>analyze_brief()<br/>validated structured output"]
        Agent --> Gate["Approval gate<br/>allowlist, one-time decision"]
    end

    Agent <--> Claude["Claude API<br/>tool use"]
    Gate -. planned .-> Tools["WordPress / Google Drive<br/>via MCP or n8n"]
    Eval["Eval suite<br/>eval_briefs.json"] -. tests .-> Agent
    Service --> Logs["app.log.jsonl<br/>structured logs"]
```

**Request flow**

1. A user runs `/brief` in Slack. The handler acknowledges within Slack's 3-second limit.
2. `analyze_brief()` sends the brief to Claude with a single tool, `submit_analysis`, and validates the result with Pydantic (one retry on failure).
3. The plan is posted to Slack as a Block Kit message. Only briefs with status `ready` get Approve / Reject buttons.
4. A button click records the decision once (idempotent), checks who is allowed to decide, and updates the message.

## Tools and technologies

| Area | Tool |
|---|---|
| Language | Python 3.11 |
| LLM | Claude via the Anthropic Python SDK (Messages API with tool use) |
| Output validation | Pydantic |
| Chat interface | Slack app using Bolt for Python, Socket Mode, slash command and interactivity |
| Config and secrets | python-dotenv (`.env`, never committed) |
| Logging | Python `logging`, JSON-lines file with rotation |
| Evals | Custom runner over a JSON dataset, repeat runs per case |
| Planned integrations | WordPress REST API, Google Drive, MCP servers, n8n |

## Features

- **Structured output.** The model must answer through a tool whose schema comes from a Pydantic model. Invalid output is retried once, then raises a clear error.
- **Prompt-injection handling.** Brief text is wrapped in tags and declared untrusted in the system prompt. Instructions found inside a brief are flagged as `injection_attempt`, not followed.
- **Flag taxonomy.** Six flags (`missing_scope`, `missing_deadline`, `missing_budget`, `conflicting_dates`, `scope_budget_mismatch`, `injection_attempt`), each defined in the prompt.
- **Human approval.** Buttons appear only for `ready` briefs. Decisions are recorded once, restricted to the submitter or an allowlist (`APPROVER_IDS`), and protected against double clicks.
- **Output escaping.** Model text is escaped before posting, so a brief containing something like `<!channel>` cannot trigger mass mentions.
- **Operational logging.** Every job has an ID. Events record latency, token counts, retries, validation failures and decisions. Brief text is not logged, only its length and a short hash.

## Project structure

```
agent.py             analyze_brief(), schema, system prompt, eval runner
slack_app.py         Slack command, Block Kit messages, approve/reject handling
log_setup.py         JSON-lines and console logging helper
eval_briefs.json     eval dataset (5 cases) with expected outcomes
experiment_log.md    human-written log of eval runs, changes and root causes
.env                 secrets (not committed)
```

## Setup

**Prerequisites:** Python 3.11, an Anthropic API key (Claude Platform, billed separately from a chat subscription), and a Slack workspace where you can create apps.

```bash
git clone https://github.com/hadagarcia/AI-Portfolio.git
cd  BriefToBoard
pip install -r requirements.txt
```

Create a `.env` file in the project folder (and make sure `.env` is in `.gitignore`):

```
ANTHROPIC_API_KEY=your-key
SLACK_BOT_TOKEN=xoxb-...
SLACK_APP_TOKEN=xapp-...
APPROVER_IDS=            # optional: comma-separated Slack user IDs
```

**Slack app configuration** (summary; check Slack's current docs for exact menu names):

- Enable **Socket Mode** and create an app-level token with the `connections:write` scope (`xapp-` token).
- Create the slash command `/brief`.
- Enable **Interactivity**.
- Add the bot scopes `commands` and `chat:write`, then install the app to your workspace (`xoxb-` token).
- Invite the bot to your channel with `/invite @YourBotName`.

## Running

```bash
# Run the Slack app
python slack_app.py

# Run the evals (5 cases, 3 runs each; this makes real API calls and costs credit)
python agent.py eval_briefs.json

# Analyze a single brief from the terminal
python agent.py
```

## Evaluation

The dataset in `eval_briefs.json` covers five behaviors: a clean brief, a vague brief, a contradictory brief, a prompt-injection attempt, and a message that isn't a brief. The scorer checks that the status matches, that every required flag is present, and that no unexpected flags appear. Each case runs several times, because LLM output varies between runs.

**Latest result:** 15/15 (5 cases, 3 runs each).

How to read that number honestly:

- The sample is small, and the prompt was tuned against these same five cases. A perfect score here means "no failures observed," not "reliable."
- The scorer does not yet check deliverables, task lists, open-question counts or write actions.
- Held-out briefs have not been added yet.

[`experiment_log.md`](experiment_log.md) records each run, including the failures: a test expectation that was wrong, an overlapping flag that caused extra flags, and a prompt sentence that made the model drop a required flag.

## Current status

| Done | Planned |
|---|---|
| `/brief` command with acknowledge-then-work pattern | Persistent job storage (SQLite) |
| Structured, validated analysis with retry | Real write action on approve: WordPress draft page |
| Approval buttons with allowlist and idempotency | Google Drive brief input |
| Prompt-injection flagging and output escaping | MCP server for WordPress (and n8n comparison) |
| Eval dataset with repeat runs | Held-out eval cases and a stricter scorer |
| Structured logging with latency and token counts | Prompts moved to versioned files, run history in `runs.jsonl` |
| | Cost tracking, deployment, and testing with real users |

## Known limitations

- Job state is kept in memory, so restarting the app invalidates old buttons.
- Analysis runs inside the Slack handler's thread. That is fine for a few users; a queue and worker would be the next step for more.
- Slash commands limit how much text fits in one command, so long briefs need a modal or a document link.
- The prompt and flags were developed on a tiny dataset. Expect failures on briefs unlike the examples.
- No real users have used this yet.

## Where this pattern could be applied

The core idea is: **unstructured request in, validated structured analysis out, human approval, then a system action.** Briefs are just one example. Possible fits:

- **Agencies and consultancies:** turning client briefs or RFPs into scoped task lists and flagging missing information before work starts.
- **Sales operations:** qualifying inbound leads or proposal requests, and routing incomplete ones back for questions.
- **Customer support and IT help desks:** triaging tickets into category, urgency and missing details, with an agent proposing the ticket and a person approving it.
- **Procurement and internal requests:** checking purchase or access requests for missing fields and conflicts before they reach an approver.
- **Legal, HR and compliance intake:** structuring free-text requests and flagging risky or incomplete ones for review.
- **Project management:** converting meeting notes or emails into draft tickets, with approval before they enter the tracker.

Any of these would need its own flag definitions, evals built from real examples, access controls and a privacy review, since the text involved is often sensitive.

## Security notes

- Secrets live in `.env` and are never committed. Rotate any token that has been exposed.
- Brief text is untrusted input. It is delimited in the prompt, and model output is escaped before posting to Slack.
- Logs record metadata, not brief content. `app.log.jsonl` contains Slack user IDs and is git-ignored.
- Approval, not the model, is what gates actions. Future write actions must sit behind that gate.

## License

This project is licensed under the GNU General Public License v3.0 (replace with the exact name from your LICENSE file).
See the [LICENSE](../LICENSE) file in the repository root for details.

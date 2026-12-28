# The chief agent

The chief is one agent you talk to. You write what you want in plain words ("find my article on two crews and write
the LinkedIn post and the X thread"). It plans the steps with a model, runs Farocast's own tools one at a time, asks
when it is unsure and ends with a short report. It never publishes. A text it made goes to Approvals only when you
send it there, and approving it there is your click too.

It is off until you turn it on:

```yaml
chief:
  enabled: true
```

The team tools (research, articles, posts, video scripts, checks) need the agent team as well (`agents.enabled`,
docs/agents.md), the library search needs `library.enabled`, the clip list `clips.enabled` and the queue tools
`work_queue.enabled`. A tool of a part that is off is not offered to the chief at all.

## Where to talk to it

- **Studio > Home.** The Chief box takes a request, shows the plan with the state of each step, the question it asks
  you with an answer box, what went wrong on the way and a Stop button. A step that made a text has a Send to
  Approvals button. A step that ran a team job links to that job in Agents.
- **The terminal**, or a coding agent working in your checkout:

| Command | What it does |
|---|---|
| `farocast chief ask "<request>" [--wait] [--new]` | Start a run. With `--wait` it follows the run to its end or its question. A request that refers to the last run follows on from it unless `--new`. `farocast ask` is the short form. |
| `farocast chief answer <run> "<text>" [--wait]` | Answer the question a run asks. |
| `farocast chief runs [--failed]` | The newest runs. |
| `farocast chief run <run> [--json]` | One run: its plan, every step, files, errors and the report. |
| `farocast chief review <run> [--json]` | What to look at in a run: failed steps and where the code that failed lives, refused plans, unknown error codes, QA stops, model fallbacks. |
| `farocast chief again <run> [--wait]` | The same request as a new run, after a fix. |
| `farocast chief stop <run>` | Stop a run. |
| `farocast chief tools` | What the chief can run, and what waits for you. |

`<run>` may be the first characters of a run id. The commands talk to the running Studio API (`farocast start`) with
the token in your data folder, which is never printed. Exit codes: 0 done, 1 failed or stopped, 2 a question, an
approval or a QA fix waits for you, 124 still running at `--timeout`. `review` exits 3 when there is something to fix
in Farocast itself.

## How a run goes

1. Each decision is one model call (job `chief_plan` in models.yaml, the strong slot first). The answer must be JSON:
   ask a question, plan up to `chief.plan_steps` steps, or say it is done. Code checks the answer and sends it back
   once with the reason when it does not fit.
2. Steps run one at a time in the background. A step may use a result of an earlier one, so "find the article, then
   write posts from it" needs no copying by you.
3. Every tool has a risk level. **read** and **local** tools run (`chief.allowed_risks`). **draft** and **public**
   tools never run in this version: the run stops with "ready for your approval" and says what is left for you.
4. When QA finds serious faults in a text, the run ends as "fix first". You can ask the chief to repair the text (the
   team's revise job) or fix it yourself in Agents.
5. A run stops after `chief.max_rounds` decisions or `chief.max_steps` steps, and asks at most
   `chief.max_questions` questions.

Each run keeps its files in `<data folder>/chief/runs/<run id>/` (or `chief.runs_dir`): `request.txt`, `plan.json`,
one `steps/NN.json` per step and `report.md`.

## When something fails

A failed step carries an error code. The doctor (core/chief/doctor.yaml) turns each code into a plain sentence and the
next step: wait and try again, use the browser route, ask you, or only report. An expired token, a missing scope, a
model server that is down or a browser that is not connected each get their own advice. The report and the Home box
show it under "What went wrong on the way".

## Ask, review, fix, again

The CLI is made so that you, or a coding agent, can improve Farocast from real runs:

1. `farocast ask "..." --wait` runs a request.
2. `farocast chief review <run>` lists what failed and where the code lives.
3. Fix that code, prompt, doctor entry or skill.
4. `farocast chief again <run> --wait` runs the same request again and shows whether the fix holds.

## Skills

A skill is a short markdown procedure with front matter (`name`, `words`, `tools`). When a request uses a
skill's words, the chief reads it before it plans (at most `chief.max_skills`). Farocast ships `social-posting`,
`clip-posts` (which clips may go out this week) and `numbers-review` (a review per platform, never across platforms)
and, for the video producer, `video-editing`, `audio-editing` and `branding`, all in core/chief/skills. Your own folder (`chief.skills_dir`) adds skills, and one of the same name replaces the shipped one.

## The work queue

The work queue (Studio > Home > Queue, `farocast queue`, off unless `work_queue.enabled`) lists the posting work that
is left: outlines and articles not written, articles written but not live, platform versions missing or not sent,
posts waiting for approval or late, failed posts, unanswered comments, numbers not read lately, team jobs and chief
runs that wait on you, sign-ins that end soon and open lines of your to-do files. Each item says who can do it (an
agent, an agent then you, or only you) and links to the place where it is done.

Items are found from what Farocast already keeps, so nothing has to be entered twice. Only claims, ends (done, skip,
snooze) and items you add by hand are stored. An agent claims an item before it works on it, so two agents never take
the same one. The chief can read the queue and claim and finish items inside a run; a claim it still holds when the
run ends is given back.

| Command | What it does |
|---|---|
| `farocast queue list [--owner agent] [--kind post.]` | Open items, most urgent first. |
| `farocast queue summary` | Counts by group and by who can do them. |
| `farocast queue show <item>` | One item with its details. |
| `farocast queue claim <item> --as <name>` | Take an item for a while (`work_queue.claim_minutes`). |
| `farocast queue release <item> --as <name>` | Give it back. |
| `farocast queue done\|skip <item>`, `farocast queue snooze <item> <until>` | End it, or hide it until a date. |
| `farocast queue add "<title>"` | Add an item by hand. |

# The agent team

Studio > Agents gives a job to a small team of agents: research, an outline, a long article, the posts for each
platform, video scripts, or only a check of a text you have. Each agent does one kind of work with its own short
prompt, a QA agent checks every result, and everything ends as a draft for you. No agent can publish: sending a text
to Approvals is your click, and approving it there is another. The team is off until you turn it on:

```yaml
agents:
  enabled: true
```

It uses the model slots you already chose (docs/models.md). The writers run on the **strong** slot and QA on the
**everyday** one, so a second model reads the work when the two slots differ. The jobs are `agent_research`,
`agent_outline`, `agent_article`, `agent_post`, `agent_producer` and `agent_qa` in `models.yaml`; point any of them at
another model there. One job runs at a time.

## Jobs

| Job | Starts from | Steps |
|---|---|---|
| Article from an idea | a few words on the topic | research, outline, article, QA |
| Article and posts from an idea | a few words on the topic | the same, then one post per platform you choose, each checked; it pauses when the article has serious faults |
| Posts from an article | a file in your content folder or pasted text | one text per platform (LinkedIn post, LinkedIn newsletter, X thread, caption), each checked |
| Research and outline only | a few words on the topic | sources, findings and a plan for the piece, no draft |
| Video scripts from a text | a file or pasted text | a long script with chapters, several short ones, and their check |
| Check a text | a file or pasted text | QA only |

A step whose answer does not fit what it must return is sent back once with the reason (`agents.attempts`), then the
job stops and says why. You can stop a job and go on with it later. Job files are kept in
`<data folder>/agents/jobs/<job>/` (or `agents.drafts_dir`); every raw answer of a search service is kept there before
it is read.

**Research** asks the material library first (docs/library.md), then the free scholarly and reference services of
Brainstorm (OpenAlex, arXiv, Wikipedia, Hacker News). Each finding must point to a numbered source, and only a paper,
a preprint or a library item a person has checked may carry a finding; Wikipedia and Hacker News show context, never
proof. With `library.enough_sources` set, the web is left out when the library holds that many checked sources.

**Writers** see their own prompt, the rules of their platform from your rules folder (docs/writing-rules.md), the
facts about you that fit the text (below) and the measured style of your published posts, and nothing else.

## What QA does

QA first runs checks in code: your writing rules and limits (content_lint), links (the article link must stand in the
post, and no other one), numbers (a number the source does not hold is flagged), citations (an article's `[n]` marks
must exist and a list of references must follow), placeholders such as `[CHECK: ...]`, and words on your private
list. It then makes repairs that cannot change what is said (spaces, empty lines, invisible characters, number ranges,
quotation marks around the whole text; emojis only with `agents.strip_emojis: true`) and checks again. Last, a model
reads the text against its source and your profile; a problem it reports counts only when its quote really stands in
the text. Anything that needs new words goes back to the agent that wrote the text (`agents.qa_fix_rounds`); QA never
passes its own wording, and a text no model could check is never called clean.

The verdict is clean, look (you decide) or stop (serious, do not use it as it is). A text with serious faults can still
go to Approvals, but only with a reason you give. When you edit a draft in the job, your version is checked again and
is what goes out.

The maintenance check (on the same page) reads your newest unpublished drafts by the rules only: no model, no file
changed.

## Who the agents are

Each agent is defined by a card in `core/team/cards/` (its role, prompt, tools, model job and the agent that vouches
for it). On first use every agent gets its own Ed25519 key and a `did:key` identity; the private keys are files in
`<data folder>/agents/keys/` (folder 700, files 600), never in the database, the logs or Git. A root identity stands for
this installation and vouches for the orchestrator, which vouches for every specialist. Each vouch is a signed
credential that lists the tools the agent may use, and a child never gets a tool its parent does not hold. Every tool
call goes through one gate in code that checks that credential; no model sees a key or decides what it may do. There is
no tool for publishing.

Everything the agents do goes into a log in which each entry holds the hash of the one before and is signed by the
agent itself. It holds hashes of texts, not the texts. A signed note of the last entry is kept beside the keys, so a
log cut short is noticed. The Log tab says whether the chain holds (`GET /api/agents/log/check`). This shows tampering;
it cannot stop someone who owns the computer and all its keys.

## The writer graph

The agents read facts about you: themes, work, audience, people and how you address them, voice rules, lessons and
private topics. Each fact has a source, a date and a status (proposed, confirmed, rejected, replaced), and agents only
read confirmed ones. `POST /api/writer/build` reads your rule files, your lint profile, the files under
`writer.sources` and your published posts, and proposes facts; your decisions stay when it runs again. Facts are added
and decided through `/api/writer/facts`. A graph can be limited to some agents and one project (`/api/writer/graphs`).
While the graph is empty, the agents read your rule files instead.

`writer.private_words` lists words that point to a private topic. QA asks you to look when one stands in a text, and
lessons that hold one are not kept.

## Video scripts

The video producer turns a text into a long script with chapters and several shorts. The model answers small
questions (which chapters, which spoken lines, what to show); code sets every time from the number of words
(`producer.words_per_minute`), keeps the title and closing slides of a short under their share, and checks that each
title says the main thing rather than who is talking, that each scene has a mood for its music
(`producer.moods`), that a borrowed clip has its source on screen and that no number appears that the text does not
hold. Scripts can be written in English or in the languages you add under `producer.languages`; every line not in
English then carries its English line.

The files are written to the job's `video/` folder: the scripts, the narration in the form the video module reads
(docs/video.md), `plan.json`, and `handoff.json` for your renderer. Nothing is rendered or spoken here.

A cloned voice or a face is used only when that person said yes. Record who said it, when and where the message or
paper is kept on the Consent tab; withdrawing a consent blocks the producer at once. Without a consent the scripts
are still written, but no `handoff.json`.

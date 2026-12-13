# Writing rules and checks

Every post passes two checks before it can go out. Both read your own rules; Farocast ships no style of its own.

## 1. Automatic checks (no model)

These run in code, in a fraction of a second, on every save in Compose and again before publishing. An error blocks
approval and publishing; a warning only asks you to look.

The defaults that ship with Farocast (`shared/content_lint/default.yaml`) only catch mechanical problems:

| Check | Severity | What it catches |
|---|---|---|
| Empty post | error | A post with no text |
| Placeholders | error | Text left from a template, such as `[insert link]`, `{{name}}`, `TODO` or `lorem ipsum` |
| Broken links | error | `[text]()`, or `https://` with nothing after it |
| Length | error | More characters than the platform takes (X 280, Bluesky 300, Mastodon and Threads 500, Instagram 2,200, LinkedIn 3,000); X counts every link as 23 characters, and threads written as `1/`, `2/` are checked tweet by tweet |
| Missing link | error | Only for platforms you list under `require_link`, and never for a post marked general |

Everything about style is off by default: banned words, em dashes, emoji, currency symbols, "Label:" frames, colon
counts and repeated paragraph openers. Turn on what you want in your workspace's `.farocast/lint.yaml`, edited in
**Studio > Rules > Automatic checks**. Your file is merged over the defaults: `banned_phrases` adds to the list,
every other key replaces the default value.

### An optional style pack

`examples/rules/plain-style.yaml` is one ready-made set of style checks (a list of stock phrases, no em dashes or
emoji, warnings on "Label:" frames, colon counts and repeated openers). It is not used unless you copy it in. Paste
the lines you want into `.farocast/lint.yaml` and change them to match how you write.

## 2. Model review

After the automatic checks pass, your everyday model reads the post once and reports typos, stray or doubled
characters, broken or cut-off text, and statements that contradict the source text when Compose sends one along.
It does not judge style on its own. It also reports breaks of your own rules, which it reads from two places:

- every rule file in `.farocast/rules/` whose header lists `review` under `used_by` (and that applies to the post's
  platform or to `all`), and
- the style switches you turned on in `.farocast/lint.yaml` (em dashes, emoji, currency symbols, banned phrases).

`examples/rules/plain-style.md` is a sample rule file for the model steps. Copy it into `.farocast/rules/` to try it.

When the review finds a problem, the post is held. You can fix it, or approve it anyway from **Calendar > Approvals**
(see below).

## Approving anyway

A model can be wrong. When the model review holds a post, Approvals shows **Approve anyway**. It asks you to confirm
and to give a short reason, then records who approved it, when, why and what the review had found in the activity
log. The publish run then skips the model review for that post and says so in its steps.

Errors from your own automatic checks still block. To send a post past them as well, tick "Also override my
automatic checks" in the same dialog; that choice is recorded too. Overrides apply to that post only, and editing
the post's text clears them.

Through the API: `POST /api/schedule/{id}/approve` with
`{"by": "your name", "override_review": true, "override_lint": false, "reason": "..."}`. A reason is required for
any override, and the audit log records it as `approved_anyway`.

## Platform rules and the image check

`examples/rules/platforms/` is a starter pack of rule files, one per platform (Substack, Medium, LinkedIn posts,
LinkedIn articles, X, Bluesky, Mastodon, Instagram, Facebook) plus `images.md`: what reads well on each, link
handling, accessibility, image sizes per platform, and advice on generated images, licences, faces and alt text.
Each file names the official pages its numbers come from. Copy it in from **Settings > Rules > Add the platform
rules**, or run `farocast rules install-pack platforms`. Either way, a file you already have is never replaced. Then
edit the files to match how you write.

The image check runs with the automatic checks. It warns when a platform that needs or usually carries an image has
none, and when an image has the wrong format, is too large or too small, has a ratio the platform crops, or has no
alt text. The specs are in `config/defaults.yaml` under `platforms.<name>.images`; see
[docs/platforms.md](platforms.md#images-per-platform). When Write drafts posts for a platform, it also says what image
the post needs and suggests one, with a draft alt text.

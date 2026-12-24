# AI-text and plagiarism checks (experimental)

Before a post is approved, Farocast can check the text in two ways. Both are off by default, both only warn, and
neither ever stops a post.

## The AI-text check

It runs on this computer. It looks for the words and patterns listed in your writing rules, for sentences that are all
the same length, for paragraphs that open the same way, and for dashes, and gives a score from 0 to 100 with the
reasons. It is a rough guide, never proof that a text was or was not written by a model. Human writing can score high
and model writing can score low.

Turn it on under Settings > Writing > checks > ai_text > enabled.

### Outside detectors

GPTZero and Sapling can be added as plug-ins. They receive the **whole text**, so Farocast names the service and asks
before each run.

1. Make an API key on the provider's site (gptzero.me or sapling.ai).
2. Settings > Keys: add it as `GPTZERO_API_KEY` or `SAPLING_API_KEY`.
3. Settings > Writing > checks > ai_text > providers: turn the provider's `enabled` on.
4. Check the request shape against the provider's current docs before you rely on it; the settings follow the docs of
   December 2026.

## The plagiarism check

It compares the draft with your own archive (every `.md` and `.txt` file in the workspace) by runs of eight words, and
lists the files that share a part of the draft. It runs on this computer.

Turn it on under Settings > Writing > checks > plagiarism > enabled.

### Web check

A few short phrases from the draft, in quotes, can be searched on the web. Only those phrases leave the computer, and
only when you press the button and confirm.

- **Brave Search API**: make a key at api.search.brave.com, add it under Settings > Keys as `BRAVE_SEARCH_API_KEY`, and
  set `checks.plagiarism.web.provider` to `brave`.
- **SearXNG**: run your own instance, put its address in `checks.plagiarism.web.providers.searxng.url`, and set the
  provider to `searxng`. No key is needed.

## Where the results show

On the review step in Approvals, under the post's text, with an "experimental" mark.

## Common errors

- **"the check needs at least 80 words"**: shorter texts are not scored (`checks.ai_text.min_words`).
- **The detector answers but the score is empty**: the provider changed its answer. Fix `score_path` for it.
- **Web check 401 or 422**: the search key is wrong or the free plan's monthly limit is reached.

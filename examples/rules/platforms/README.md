# Platform starter pack

Rule files that tell Farocast's model steps how a good post looks on each platform, and what images it needs. They
are written for any writer and carry no particular style. Nothing here is used until you copy it into your workspace.

| File | Read by | For |
|---|---|---|
| `platform-substack.md` | derive, review | Substack posts |
| `platform-medium.md` | derive, review | Medium stories |
| `platform-linkedin.md` | derive, review | LinkedIn feed posts |
| `platform-linkedin-newsletter.md` | derive, review | LinkedIn articles and newsletter editions (`linkedin_newsletter`) |
| `platform-x.md` | derive, review | X posts and threads |
| `platform-bluesky.md` | derive, review | Bluesky posts |
| `platform-mastodon.md` | derive, review | Mastodon posts |
| `platform-instagram.md` | derive, review | Instagram captions and carousels |
| `platform-facebook.md` | derive, review | Facebook posts, if you post there by hand |
| `platform-patreon.md` | derive, review | Patreon posts for members (you post them by hand) |
| `images.md` | derive, review, all platforms | When an image is needed, which kind, sizes per platform, generated images, licences, faces, alt text, files |
| `images.yaml` | the image check | The same image numbers in a form code can read |

## Install

In Studio, open **Settings > Rules** and press **Add the platform rules**, or run:

```bash
farocast rules install-pack platforms
```

Both copy the `.md` files into your workspace's rules folder (`.farocast/rules/` unless you changed
`content.rules_dir`) and never replace a file you already have. To copy by hand instead:

```bash
cp -n examples/rules/platforms/platform-*.md examples/rules/platforms/images.md /path/to/workspace/.farocast/rules/
```

`cp -n` never overwrites a file that is already there. You can also paste a file's text into **Studio > Rules**.

Each file starts with the header Farocast reads:

```yaml
---
title: X (Twitter)
applies_to: [x]          # the platforms it is for, or [all]
used_by: [derive, review]
---
```

`derive` puts the matching files into the instructions when Farocast writes one platform's version of a piece;
`review` puts them into the check before a post is approved. Remove `review` from a file if you want it as guidance
only.

## Edit them

These are starting points. Change the advice to match how you write, delete what you disagree with, and add your own
platforms by copying a file and changing `applies_to`. Keep the numbers unless a platform changes them; each file
ends with the official pages they come from, and `images.md` marks the figures the platforms do not state.

Platforms change their limits. When a number looks wrong, check the source listed in the file and correct it in your
copy. Corrections to this pack are welcome as pull requests, with the source.

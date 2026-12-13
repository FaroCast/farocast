---
title: Mastodon
applies_to: [mastodon]
used_by: [derive, review]
---
Mastodon is spread over many servers, and each server can change the limits below. Your server publishes its own limits at /api/v2/instance; the numbers here are the defaults.

What reads well
- 500 characters per post by default. Every link counts as 23 characters, so there is no reason to use a link shortener (Mastodon discourages them).
- A plain description of what the post links to, in your own words.
- Hashtags make a post discoverable to anyone searching or following them. Use one to three relevant ones. Writing multi-word hashtags in CamelCase (#OpenSource) helps screen readers say them as words.
- Use a content warning for spoilers or topics people may want to opt into.
- Mention someone with their full address (@name@server). Only the username counts toward the limit.

Links
- The server builds a preview card from the linked page's OpenGraph tags.

Images
- Optional. Up to 4 images per post by default.
- PNG, JPG, HEIF, WEBP or AVIF, up to 16 MB by default. Images are scaled down to about 8.3 megapixels (enough for 3840 x 2160).
- Animated GIFs are converted to silent looping video; one per post.
- Add a media description (alt text) to every image. It is shown when the image fails to load and read by screen readers. The limit is set per server (1,500 characters in the documentation's example).
- Preview thumbnails that are not shown at 16:9 are cropped. Set a focal point when editing the image so the crop keeps the subject.

Avoid
- Link shorteners and tracking links.
- Long strings of hashtags.

Sources
- Mastodon docs, "Posting toots" (docs.joinmastodon.org/user/posting/).
- Mastodon docs, Instance entity (docs.joinmastodon.org/entities/Instance/): per-server limits, including description_limit.
- Mastodon docs, PreviewCard entity (docs.joinmastodon.org/entities/PreviewCard/).

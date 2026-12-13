---
title: Bluesky
applies_to: [bluesky]
used_by: [derive, review]
---
Bluesky has a conversational, text-first feed and a readership that responds to plain, specific posts.

What reads well
- 300 characters per post, counted as graphemes (what a reader sees as one character), with a hard ceiling of 3,000 bytes.
- One concrete point, said plainly. Questions that invite a real answer work well.
- Threads for longer arguments, with the first post able to stand alone.
- Hashtags are optional. A post can also carry up to 8 extra tags that are not shown in the text.

Links
- A link in the text becomes clickable only when the client marks it as a link facet; Farocast and the official app do this for you.
- A link preview card is not fetched by the network. The posting client reads the page's og:title, og:description and og:image and stores the card in the post. The card thumbnail can be up to 1,000,000 bytes.
- A post carries one embed, which is either images, a video, a link card or a quoted post (a quote can be combined with media).

Images
- Optional. Up to 4 images per post, each up to 2,000,000 bytes (the limit was 1 MB before).
- Any common image type is accepted. Send the image's width and height with it so clients lay it out without cropping it badly.
- Every image carries an alt text field. Fill it in; the lexicon sets no length limit, but a few sentences is enough.

Avoid
- Posting a link with no words of your own around it.
- Long alt text that repeats the post. Describe the image.

Sources
- Bluesky lexicon app.bsky.feed.post (github.com/bluesky-social/atproto, packages/api/lexicons/app/bsky/feed/post.json).
- Bluesky lexicons app.bsky.embed.images and app.bsky.embed.external (same folder).
- Bluesky docs, "Posts in-depth" (docs.bsky.app/docs/about-bluesky-content/posts).

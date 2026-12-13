---
title: Images for posts and articles
applies_to: [all]
used_by: [derive, review]
---
How to choose, make and prepare images for each platform. The numbers are the platforms' own; where a platform is silent, the table says so instead of guessing. The same numbers, in a form the image check can read, are in `images.yaml`.

When an image is needed

| Platform | Post | Article or cover | Count per post | Recommended size | Ratio kept | Max file size | Formats | Alt text |
|---|---|---|---|---|---|---|---|---|
| Substack | n/a | Recommended (first image is the preview) | no stated limit | preview 1200 x 630 | inline up to 1:1 | not stated | AVIF, GIF, JPG, PNG, WEBP | yes, no stated limit |
| Medium | n/a | Recommended, not required | no stated limit | at least 1192 px wide | any | 25 MB | JPG, GIF, PNG | yes, no stated limit |
| LinkedIn post | Optional | n/a | 1 to 20 (or one link card, or one document) | 1080 px wide, min 552 x 276 | 3:1 to 4:5 | 5 MB | JPG, PNG, GIF | yes, no stated limit |
| LinkedIn article | n/a | Recommended | no stated limit | cover 1920 x 1080 | cover cropped to 16:9 | not stated | JPEG, PNG, WEBP (no GIF covers) | yes, no stated limit |
| X | Optional | n/a | 1 to 4 | not stated | not stated | 5 MB (GIF 15 MB) | JPG, PNG, GIF, WEBP | yes, 1,000 characters |
| Bluesky | Optional | n/a | 1 to 4 | not stated | any (send width and height) | 2,000,000 bytes | any image type | yes, no stated limit |
| Mastodon | Optional | n/a | 1 to 4 (server default) | up to 3840 x 2160 kept | any | 16 MB (server default) | PNG, JPG, HEIF, WEBP, AVIF | yes, 1,500 characters common |
| Instagram | Required | n/a | 1 to 10 (API 20) | 1080 px wide; 1080 x 1350 portrait | 1.91:1 to 4:5 | 8 MB (API) | JPEG (API) | yes, 1,000 characters |
| Facebook | Optional | n/a | not stated | not stated | not stated | under 15 MB recommended | not stated | yes, no stated limit |

Link preview cards (the image comes from the linked page's og:image tag, not from the post)

| Where the link is shared | Card image |
|---|---|
| LinkedIn | 1.91:1, at least 1200 x 627, at most 5 MB |
| Facebook | 1.91:1, 1200 x 630 recommended, at least 600 x 315 for the large card, at most 8 MB |
| X | about 2:1 (older documentation; could not be checked) |
| Bluesky | built by the posting client from og:image, thumbnail up to 1,000,000 bytes |
| Mastodon | built by the server from OpenGraph tags |
| Substack preview of your own post | 1200 x 630 or larger (older guides say 1456 x 1048 at 14:10) |

One share image at 1200 x 630 px (1.91:1), under 1 MB, with the subject in the middle, works for every row above.

Choosing the kind of image
- A diagram when the point is a structure, a flow or a comparison. Draw it yourself so you can label it accurately.
- A chart when the point is a number or a trend. One message per chart, labelled axes, the source under it.
- A screenshot when the reader needs to see the real thing (an interface, a document, a result). Crop to the part that matters and blur anything private.
- A photo when the post is about a place, an event or a person who agreed to be shown.
- A generated illustration for a mood or an abstract idea, when no real image fits. Never use one to stand in for evidence.

Generated images
- Write the prompt from the post's one idea, naming the subject, the setting, the composition, the style and the aspect ratio of the target platform.
- Ask for no text in the image unless text is the point. Generators misspell words; add any title as real text or in an editor afterwards.
- Keep one style across a series (same palette, same kind of illustration, same framing) so readers recognise the series in the feed.
- Check every result for wrong details (hands, logos, labels, flags, uniforms) before using it.
- Never generate a likeness of a real person without that person's permission, and never one that could be mistaken for a real photo of an event.
- Say that an image is generated where readers could mistake it for a photograph.

Licensing and credit
- Use your own images, images you have permission for, or openly licensed ones. Openverse and Wikimedia Commons (both in Farocast's image search) show the licence of each result.
- Follow the licence exactly. Creative Commons licences require credit (author, title, licence, link) and some forbid commercial use (NC) or changes (ND).
- Put the credit in the caption or under the image. Keep a note of the source URL and licence with the file.
- "Licence unknown" means do not publish until you have checked.

People and faces
- Show identifiable people only with their consent, and children only with their parents' consent.
- Do not post photos of private documents, screens or badges that reveal other people's details.

Alt text
- Write alt text for every image, in the language of the post. Say what the image shows and why it is there, in one to three sentences.
- For a chart, give the main finding and the key numbers. For a screenshot of text, include the text that matters.
- Do not start with "Image of". Do not repeat the caption word for word.

Files
- Name files after the post and their order, such as `<post-slug>-01.png`, `<post-slug>-02.png`.
- Export photos as JPEG (quality around 80 to 85) and diagrams, charts and screenshots as PNG or WEBP.
- Resize to the largest size the platform shows (1080 to 2000 px on the long edge for most feeds) before uploading, and keep under the platform's file limit with room to spare.
- Strip location and camera metadata from photos before posting.

Sources
- See the Sources list at the end of each platform file in this folder. Figures marked "not stated" were not found in the platform's own documentation.

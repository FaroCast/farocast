---
title: Instagram
applies_to: [instagram]
used_by: [derive, review]
---
Instagram is image-first. A feed post cannot go out without a photo or video, and the image is what stops the scroll; the caption supports it.

What reads well
- Caption up to 2,200 characters, 30 hashtags and 20 mentions. Only the first line or two show before "more", so put the point there.
- A short caption that adds what the image cannot say, such as the context, one detail or a question.
- Links in captions are not clickable. Point to the link in your profile ("link in bio") instead of pasting a URL.
- A few specific hashtags at the end, or none. The cap is 30; well short of it reads better.

Images
- Required for every feed post.
- Upload at least 1080 px wide. Ratios from 1.91:1 (landscape) to 4:5 (portrait) are kept; other ratios are cropped to fit. Portrait 4:5 at 1080 x 1350 fills the most screen.
- Carousels: up to 10 photos and videos in the app (the publishing API allows 20). Every slide is cropped to the ratio of the first, so make all slides the same size.
- Through the publishing API: JPEG only, up to 8 MB, width 320 to 1440 px (scaled outside that), sRGB colour.
- Write alt text for every image, up to 1,000 characters (Advanced or Accessibility settings before posting, or by editing the post later). Without it Instagram writes an automatic description from object recognition; your own is more useful.
- For a carousel, the first slide does the work of a cover, so give it one clear message that reads at thumbnail size. Keep text inside the middle of the frame, since profile thumbnails crop the edges.

Avoid
- Small text packed into a slide. Readers see it on a phone.
- Mixing portrait and landscape slides in one carousel.

Sources
- Meta for Developers, IG User Media reference (developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media): image specs, caption, hashtag and mention limits, alt text.
- Meta for Developers, Instagram content publishing (developers.facebook.com/docs/instagram-platform/content-publishing/): carousel count and cropping.
- Instagram Help Center, image resolution (help.instagram.com/1631821640426723), alt text (503708446705527) and posting (502180853174568), via search summary; the pages refuse automated fetches.

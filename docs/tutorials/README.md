# How to connect each service

One short page per connection. Each says what to make on the provider's site, which permissions (scopes) to tick,
which key name to fill in, how to test it, and the errors people meet most. Key values never go in these pages, in
settings files or in git; they go in Farocast's key file (`$FAROCAST_HOME/secrets.env`) through Settings.

Studio opens the same pages from each platform's panel in Settings (the "How to connect" link).

| Page | For |
|---|---|
| [bluesky.md](bluesky.md) | Posting to Bluesky with an app password |
| [mastodon.md](mastodon.md) | Posting to Mastodon or a compatible server |
| [linkedin.md](linkedin.md) | Text and link posts on LinkedIn with your own developer app |
| [youtube.md](youtube.md) | Uploading videos to a YouTube channel |
| [vimeo.md](vimeo.md) | Uploading videos to Vimeo |
| [facebook-page.md](facebook-page.md) | Posting videos and text to a Facebook Page |
| [instagram.md](instagram.md) | Posting Reels to an Instagram professional account |
| [tiktok.md](tiktok.md) | Posting videos to TikTok |
| [patreon.md](patreon.md) | Reading a Patreon campaign (posts stay by hand) |
| [s3-and-spaces.md](s3-and-spaces.md) | Keeping the workspace in an S3, DigitalOcean Spaces or MinIO bucket |
| [checks.md](checks.md) | The AI-text and plagiarism checks, and their optional outside services |

The full reference for every platform, with limits and sources, is [../platforms.md](../platforms.md).

## Where keys go

- **Settings > Platforms**, inside the platform's panel, for the keys a platform's API needs.
- **Settings > Keys** for any other key, for example the storage keys or a detector's key. Type the key name exactly as
  the page gives it.

A secret shows only its last characters after it is saved.

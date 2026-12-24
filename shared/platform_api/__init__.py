"""Official-API platforms (no browser): Bluesky, Mastodon, LinkedIn (Share on LinkedIn, opt-in), the video hosts
YouTube, Vimeo, Facebook Page, Instagram Reels and TikTok, and Patreon (read only: its API cannot make posts). Each module has `check(pc)`; text platforms have
`post(text, pc)`, video platforms `upload(path, meta, pc)` (Facebook has both), and
`metrics(urls, pc)` and `comments(urls, pc)` for reading numbers and replies back (see `reads`).

`pc` is the platform's block from settings (platforms.<name>); tokens come from the environment, which Farocast fills
from $FAROCAST_HOME/secrets.env (Settings > Keys). Nothing here prints a token.
"""
from . import bluesky, facebook, instagram, linkedin, mastodon, patreon, tiktok, vimeo, youtube

ADAPTERS = {"bluesky": bluesky, "mastodon": mastodon, "linkedin": linkedin, "youtube": youtube, "vimeo": vimeo,
            "facebook": facebook, "instagram": instagram, "tiktok": tiktok, "patreon": patreon}


def get(platform: str):
    return ADAPTERS.get(platform)


def reads(platform: str, what: str):
    """The adapter function that reads `what` ("metrics" or "comments") for a platform, or None (browser platforms)."""
    return getattr(ADAPTERS.get(platform), what, None)

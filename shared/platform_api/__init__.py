"""Official-API platforms (no browser): Bluesky and Mastodon. Each module has `check(pc)` and `post(text, pc)`, and
`metrics(urls, pc)` and `comments(urls, pc)` for reading numbers and replies back (see `reads`).

`pc` is the platform's block from settings (platforms.<name>); tokens come from the environment, which Farocast fills
from $FAROCAST_HOME/secrets.env (Settings > Keys). Nothing here prints a token.
"""
from . import bluesky, mastodon

ADAPTERS = {"bluesky": bluesky, "mastodon": mastodon}


def get(platform: str):
    return ADAPTERS.get(platform)


def reads(platform: str, what: str):
    """The adapter function that reads `what` ("metrics" or "comments") for a platform, or None (browser platforms)."""
    return getattr(ADAPTERS.get(platform), what, None)

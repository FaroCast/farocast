"""Official-API publishers (no browser): Bluesky and Mastodon. Each module has `check(pc)` and `post(text, pc)`.

`pc` is the platform's block from settings (platforms.<name>); tokens come from the environment, which Farocast fills
from $FAROCAST_HOME/secrets.env (Settings > Keys). Nothing here prints a token.
"""
from . import bluesky, mastodon

ADAPTERS = {"bluesky": bluesky, "mastodon": mastodon}


def get(platform: str):
    return ADAPTERS.get(platform)

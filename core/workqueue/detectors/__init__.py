"""Every detector, grouped by where it reads. Importing this module registers them (workqueue.core.DETECTORS)."""
from workqueue.detectors import accounts, agents, audience, lists, media, posting, producer, writing  # noqa: F401

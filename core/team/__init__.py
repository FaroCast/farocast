"""The agent team: cards with identities, an orchestrator, specialists and a separate QA agent.

  registry.py      who the agents are, their keys, credentials and lineage, and the one gate for tools
  log.py           the signed, hash-chained record of what they did
  contracts.py     the checked structures passed between steps
  specialists.py   one function per specialist, each with its own narrow prompt and context
  qa.py            checks in code first, then a model review; repairs what is safe
  orchestrator.py  recipes, retries, and the stop before anything is published
  writer.py        the writer graph
  producer.py      the video producer

Guide: docs/agents.md
"""

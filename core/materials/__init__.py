"""The library: everything that was once found, and the way to find it again.

  store.py     one item as the rest of the app sees it, the settings, places and whether they are there now, uses
  search.py    full-text search that forgives spelling, also of words written in Latin letters without a fixed spelling
  importer.py  reads JSONL and CSV files, checks everything first, never deletes
  scan.py      looks through the folders named in the settings
  agents.py    what agents may see, and the credit line QA asks for

From a terminal: farocast library (python -m materials in core/). Guide: docs/library.md
"""

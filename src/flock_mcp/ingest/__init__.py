"""Ingest: bring existing markdown into a base with contract frontmatter and ids.

  markdown_tree.ingest(src, base, area_of=..., owner=..., kind_of=..., sources_of=...)

Generic core. Adapters (flock.py, later: obsidian vault, docs folder, wiki export) only
decide how a source path maps to an area, which files to keep, and what `sources:` to write.
"""

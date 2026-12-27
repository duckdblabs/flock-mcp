"""Compatibility shim: the v1 name. See collections.py (docs/contracts/tools.md)."""
from .collections import *                         # noqa: F401,F403
from .collections import Collection as Base, classify, ensure_index, pull as refresh  # noqa: F401

def load_bases(base_args=None, config_path=None):
    from .collections import load_collections, DEFAULT_CONFIG
    cols, _ = load_collections(base_args, config_path or DEFAULT_CONFIG)
    return cols

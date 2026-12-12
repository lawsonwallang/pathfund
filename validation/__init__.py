"""Validation slice: turn extracted records into clean ones (drop, normalize, dedupe).

Pure Python: no LLM calls. normalize.py holds the alias tables, rules.py the drop
rules, deadline resolution and dedupe. validate_clean.py is the command line.
"""

"""The interactive studio: a local web app over the whole pipeline (see docs/STUDIO_ANALISIS.md).

It orchestrates src.cli / src.agent / src.pipeline and never reimplements them; the session lives in
scenes/<slug>/studio/ (decisions.jsonl, questions.jsonl, proposals/, states/, jobs.jsonl).
"""

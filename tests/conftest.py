"""Run ``pytest --hypothesis-profile=many`` for a much longer search."""

from hypothesis import settings

settings.register_profile("default", deadline=None)
settings.register_profile("many", deadline=None, max_examples=5000)
settings.load_profile("default")

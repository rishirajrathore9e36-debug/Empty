"""Macro intelligence (Stage 6): rates, dollar, policy, data releases and the economic calendar.

The pure modules (types, catalog, bias, restrictions) use the standard library only and import no other
goldterm package. The providers fetch or read data and use the standard library only. Anything a provider
cannot supply is "unavailable" with a reason: nothing is estimated, defaulted or written by a model.
tests/test_layering.py enforces the imports; terminal/docs/macro.md has the rules.
"""

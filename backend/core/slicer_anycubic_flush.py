"""Native Anycubic manual-purge admission while directional control is unverified.

Some vendor CLI builds recompute the matrix from supplied filament colours.
Never silently save G-code as though an edited matrix or scalar was honoured.
An official-version A/B is useful evidence but does not replace the eventual
per-job audit of requested transitions and actual native purge extrusion.
"""


def validate_anycubic_flush_overrides(engine, flush_settings):
    if engine == "anycubicslicernext" and flush_settings is not None:
        raise ValueError(
            "Anycubic native CLI has not verified manual directional flushing "
            "or flush multipliers. Clear custom flushing settings and use "
            "the original native process until exact G-code effect auditing passes."
        )

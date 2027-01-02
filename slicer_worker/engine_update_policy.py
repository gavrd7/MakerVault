"""Common update activation policy for every MakerVault slicing engine.

Binary installation, basic native acceptance, and advanced feature
qualification are separate decisions. A new version must not replace an
already-working engine without an explicit version switch. Applies equally
to official AppImages, official Prusa Flatpak and official Anycubic DEBs.
"""


def automatically_activate_installed_engine(active_engines, engine, *, prerelease=False):
    """Auto-activate first installation; preserve the selected version on update.

    Existing independently selected engines never block first installation
    of a different engine. Caller obtains the active manifest from the
    trusted engine store, not from a browser request.
    """
    if not isinstance(active_engines, dict):
        raise ValueError("Invalid active engine inventory.")
    if not isinstance(engine, str) or not engine:
        raise ValueError("Invalid engine identity.")
    return not prerelease and engine not in active_engines

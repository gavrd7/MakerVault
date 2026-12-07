"""Fixed virtual-display runtime for the genuine Anycubic Linux GUI/CLI.

The official native acceptance runs under xvfb-run. This common command
builder ensures the managed installer and worker exercise the same display
backend. No user-supplied arguments, DISPLAY, Xauthority or host paths pass
through the wrapper.
"""
from pathlib import Path

X_TEST_RUNNER = "/usr/bin/xvfb-run"


def anycubic_display_command(argv, *, workdir):
    """Run a fixed trusted native command in its isolated temporary workspace."""
    path = Path(workdir)
    if (not path.is_absolute() or not path.is_dir() or path.is_symlink()
            or not isinstance(argv, (list, tuple))
            or not argv or any(not isinstance(arg, str) or not arg or "\x00" in arg
                               for arg in argv)):
        raise ValueError("Invalid Anycubic native runtime invocation.")
    return [X_TEST_RUNNER, "-a", "-s", "-screen 0 1024x768x24", *argv]


def anycubic_display_environment(base):
    """Use the XCB backend and a private X server, never a host DISPLAY."""
    if not isinstance(base, dict):
        raise ValueError("Invalid Anycubic runtime environment.")
    result = dict(base)
    result.pop("DISPLAY", None)
    result.pop("XAUTHORITY", None)
    result["QT_QPA_PLATFORM"] = "xcb"
    result["GDK_BACKEND"] = "x11"
    # Match the official installer's verified WebKit configuration. The
    # vendor CLI may load WebKit even when invoked with --slice or --help.
    # Disable DMA-BUF rendering in both staging and the isolated worker.
    result["WEBKIT_DISABLE_DMABUF_RENDERER"] = "1"
    return result

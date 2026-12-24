"""Shared mpv launch options."""

from mpv_window import DEFAULT_WINDOW_OPTS, mpv_window_launch_opts

MPV_WINDOW_OPTS = DEFAULT_WINDOW_OPTS

MPV_BASE_OPTS = [
    "--force-window=yes",
    "--keep-open=no",
    "--osc=yes",
    "--input-cursor=yes",
    "--hr-seek=yes",
    "--sub-auto=no",
    "--osd-font=Hiragino Sans GB",
    *MPV_WINDOW_OPTS,
]


def build_mpv_base_opts() -> list[str]:
    """Base mpv flags with persisted window geometry when available."""
    return [
        "--force-window=yes",
        "--keep-open=no",
        "--osc=yes",
        "--input-cursor=yes",
        "--hr-seek=yes",
        "--sub-auto=no",
        "--osd-font=Hiragino Sans GB",
        *mpv_window_launch_opts(),
    ]

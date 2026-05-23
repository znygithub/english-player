"""Shared mpv launch options."""

MPV_WINDOW_OPTS = [
    "--autofit=90%x90%",
    "--geometry=50%:50%",
]

MPV_BASE_OPTS = [
    "--force-window=yes",
    "--keep-open=no",
    "--osc=yes",
    "--input-cursor=yes",
    "--hr-seek=yes",
    *MPV_WINDOW_OPTS,
]

# English Player Cloud Data

This directory stores a GitHub-backed snapshot of local English Player learning data.

Included:
- `english-player-data/db.sqlite` - SQLite learning database snapshot.
- `english-player-data/sessions/` - playback/session event logs used to rebuild history.
- `english-player-data/feeds/` - daily review feed state.
- `english-player-data/phrase-loops/` - local phrase loop practice data.
- `english-player-data/waveforms/` - generated waveform metadata.
- `english-player-data/important_sentences.json` - exported marked sentence data.
- `english-player-data/playback-settings.json` and `subtitle-block.json` - small local settings.

Excluded:
- `pair-staging/`, videos, logs, temporary lock files, and window state.

Restore example:

```sh
mkdir -p ~/.english-player
rsync -a cloud-sync/english-player-data/ ~/.english-player/
```

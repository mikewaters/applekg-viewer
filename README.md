# applekg-viewer

A reader/web app for the Apple knowledge graph on MacOS. Including, apparently, [the apps you open on your Mac and when](https://belkasoft.com/biome-forensics-artifacts).

- IntelligencePlatform knowledge graph (`graph.db` and its derived databases)
- Biome SEGB event streams
- The older CoreDuet, Suggestions, Screen Time, Photos, Contacts, and Calendar stores. 

A shell script copies the stores read-only (it needs Full Disk Access); the library parses the copies and loads them into DuckDB. 

<img width="1904" height="1261" alt="image" src="https://github.com/user-attachments/assets/f81fd1fb-f7c9-4157-a35f-0c60dc578d4f" />


## Dependencies

- duckdb
- uv
- Just
- Python3.13


## Sync
These need to be run in a terminal; having Full Disk Access.

As a normal user:
```bash
# base data
tools/sync-apple-stores.sh

# include Contacts and Calendar
tools/sync-apple-stores.sh --all
```

Requires root:
```bash
sudo tools/sync-apple-stores.sh --system --groups coreduet_system,biome_system
```

## Ingest
Run wherever; ingests into duckdb:

```bash
just ingest
```

## iPhone data
Biome syncs some streams from your iPhone to your Mac. To see which ones you have (counts and dates only):

```bash
uv run python tools/check_iphone_data.py
```

## View
This will open default browser to localhost:8765.

```bash
just view
```

## Some crazy shit

Biome --> Streams --> App.InFocus
<img width="1268" height="822" alt="image" src="https://github.com/user-attachments/assets/74720c16-ed59-4dc1-88f2-59cc20c539ca" />


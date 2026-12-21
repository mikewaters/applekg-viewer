# Reading the iPhone's knowledge stores from a local backup

Status: **the backup reader is design only.** The one part that exists is
`tools/check_iphone_data.py`, which confirmed that iPhone Biome data already
reaches the Mac (§3). Written 2026-12-21 against the working tree of that day.
No backup or personal data was opened to write it.

The core path was tried once in a throwaway script on **invented data**: a small
encrypted backup was decrypted with the chosen library, laid out as in §6 and
ingested beside a second snapshot by today's unmodified ingest code. Rows with
equal keys stayed apart and a second ingest gave identical counts. That shows
the plumbing works. It says nothing about what a real iOS 26 or 27 backup holds.

How sure each claim is:

- **[code]** read in this repo or in the source of the named tool.
- **[source]** stated by the linked source, not tested here.
- **[probe]** an assumption that the first step (§9, phase 0) must confirm on
  Mike's own backup before code depends on it.

## 1. Summary

1. **A backup does not hold the main knowledge stores.** The knowledge graph
   (`graph.db`), Biome and knowledgeC need a full-filesystem extraction, which
   is not a practical route on a current iPhone (§2.3).
2. **A backup does hold a useful second tier**: `interactionC.db` (who you
   communicate with), PersonalizationPortrait (topics, named entities,
   locations), Contacts, Calendar and the Photos database. The first two are
   only there when the backup is **encrypted**.
3. **Some iPhone Biome data is already on the Mac**, confirmed on 2026-12-21.
   Biome syncs some streams between devices, and applekg already loads those
   rows with `origin = 'remote'`. Mike wants Biome first and the knowledge
   graph second, so this route comes before any backup work (§3).
4. The reader is small: decrypt selected files into a second live copy,
   `data/snapshots/iphone/`, and run the existing ingest on it. Every row
   already carries `snapshot`, so that column separates the devices. One new
   reader is needed (iOS Contacts).

## 2. What a backup holds

### 2.1 In the backup

| Store | Domain and path in the backup | Encrypted only | Evidence |
|---|---|---|---|
| interactionC | `HomeDomain` `Library/CoreDuet/People/interactionC.db` | yes | iOS 16.4 backup rules [1]; read from backups by MVT [2] |
| PersonalizationPortrait | `HomeDomain` `Library/PersonalizationPortrait/` | yes | iOS 16.4 backup rules [1] |
| Siri "remembers" folder | `HomeDomain` `Library/com.apple.siri.remembers/` | yes | iOS 16.4 backup rules [1]; contents unknown |
| Contacts | `HomeDomain` `Library/AddressBook/AddressBook.sqlitedb` | no | [1], [2] |
| Calendar | `HomeDomain` `Library/Calendar/Calendar.sqlitedb` | no | [1], [2] |
| Photos database | `CameraRollDomain` `Media/PhotoData/Photos.sqlite` | no | [1]; presence with iCloud Photos on is [probe] |

Also in a backup, but source data rather than knowledge stores: messages
(`Library/SMS/sms.db`), call history, Safari history, Health. They are out of
the first version (§10).

**The main uncertainty.** The path rules come from `Domains.plist`, which was
last readable in iOS 16.4; Apple removed the file in iOS 17 [1]. No source
found here lists the rules for iOS 26 or 27. Phase 0 exists to settle this.

Apple's support page confirms that call history, website history, Health,
Wi-Fi settings and saved passwords are only in encrypted backups [3].

### 2.2 Not in the backup

| Store | On the iPhone | What a backup reader does |
|---|---|---|
| Knowledge graph, ontology, Artifacts | `Library/IntelligencePlatform/` | nothing; keep using the Mac's graph |
| Biome streams, Sets, `sync.db` | `Library/Biome/`, `/private/var/db/biome/` | nothing; see §3 |
| knowledgeC | `Library/CoreDuet/Knowledge/knowledgeC.db` | nothing |
| Screen Time | not researched path by path | nothing |

ElcomSoft's December 2026 release notes say Biome and the CoreDuet `Knowledge`
folder come only from a full file system image [4]. `IntelligencePlatform`
does not appear in the iOS 16.4 rules at all [1], so its absence is an
inference from that list, and phase 0 checks for it.

knowledgeC is a small loss. Across iLEAPP's test images several of its main
reports are empty from iOS 16 on [5], since those events moved to Biome.

### 2.3 Full-filesystem extraction

This is what the graph and Biome would need. ElcomSoft lists full extraction
for iOS 12.0 to 18.7.1 and for some devices on 26.0 and 26.0.1. For 26.0 to
27.3 in general it offers only a partial extraction, without Biome or
knowledgeC [4]. **Recommendation: do not pursue it.** The design leaves room
for it: iLEAPP reads `graph.db` with the same triple layout and `md:` references
from iOS 17 to 26 images [5], so an unpacked image could be copied into the
same folder layout and ingested by today's readers.

## 3. iPhone data already on the Mac

- `segb.locate` splits `remote/<device>/` out of each path, and
  `biome_record` stores it as `origin` and `device`. [code]
- Biome's `sync.db` is mirrored as `biome_sync_sync`. Its `DevicePeer` table
  has `device_identifier` and `platform`; this Mac's has 15 rows. [code]
- iLEAPP decodes `platform` as 1 iPad, 2 iPhone, 3 and 4 Mac, 6 Watch [5].
- On 11 of the 15 iPhone images in iLEAPP's App.InFocus notes, some records
  came from other devices [5]. So that stream does sync between devices.
- `remote/` folders are named by the ID of the device that wrote the data, and
  `DevicePeer` maps IDs to devices; only some data syncs [9]. [source]

**Confirmed on Mike's Mac, 2026-12-21:** iPhone Biome records are in the master
store. Mike ran `tools/check_iphone_data.py` (RUNBOOK §2a), which matches
`biome_record.device` to `DevicePeer.device_identifier`. The streams, counts
and dates it listed have not been recorded here.

To query the records, see "Records synced from an iPhone" in SCHEMA.md §8.

What this does not give:

- **All of the iPhone's Biome data.** A stream that does not sync is not here,
  and a local backup does not hold it either (§2.2).
- **The iPhone's knowledge graph.** No source found says `graph.db` syncs, and
  `kg_fact` records no device, so `kg_*` is treated as the Mac's own graph.
  Two Siri tables built beside it do record a source device:
  `ip_artifacts_siri_remembers_view.interactions` and
  `ip_artifacts_siri_defaultresolverinteractions_view.events`.

If iPhone app usage stops arriving, check that Screen Time's "Share Across
Devices" is on for both devices [10].

Next, not built: a `biome_device` view (device, platform label) and a device
column in `app_focus` and the viewer. That needs no backup.

## 4. Flow

```
iPhone ──Finder, encrypted──> MobileSync/Backup/<UDID>/          Mike runs it
   applekg iphone sync        (Full Disk Access + passphrase)    Mike runs it
      Manifest.plist ─> keybag ─> Manifest.db ─> selected files
         └─> data/snapshots/iphone/<group>/<relpath> + manifest.tsv + snapshot.txt
   just ingest                current (Mac) + iphone ─> data/applekg.duckdb
   just view                  device picker
```

Making the phone backup stays outside applekg. Finder is the default route:
connect the phone, tick **Encrypt local backup**, and back up. The backup
lands in `~/Library/Application Support/MobileSync/Backup/`. macOS blocks a
terminal without Full Disk Access from reading it [6].

`pymobiledevice3 backup2 backup` is an alternative that can keep only files
matching a regex. This saves disk, not transfer time: the phone still sends
everything [7]. It is GPL-3, so call it as a separate program rather than
importing it.

## 5. Decryption

### 5.1 Format

A backup is a folder of files named by hash, `<first 2 hex>/<fileID>`, where
`fileID = sha1(domain + "-" + relativePath)`. Computing this for interactionC,
Contacts, Calendar and call history gives the IDs hard-coded in MVT [2].

1. `Manifest.plist` (not encrypted) holds `IsEncrypted`, `BackupKeyBag` and
   `ManifestKey`.
2. The passphrase becomes a key through two PBKDF2 passes: SHA-256 with salt
   `DPSL` and `DPIC` rounds (about 10 million), then SHA-1 with salt `SALT`
   and `ITER` rounds (about 10,000).
3. That key unwraps the class keys in the keybag (AES key wrap, RFC 3394).
4. `ManifestKey` is a 4-byte protection class plus a wrapped key. The unwrapped
   key decrypts `Manifest.db` (AES-CBC, zero IV).
5. Each `Files` row in `Manifest.db` has a plist with that file's own wrapped
   key, protection class, size and modified time. The same steps decrypt it.

Steps 1 to 5 are as implemented in `iphone_backup_decrypt` 0.12.0. [code]

### 5.2 Library

**Use `iphone_backup_decrypt`** (0.12.0, November 2026, MIT, one dependency:
`pycryptodome`) [8]. It covers all five steps, limits KDF rounds, and refuses
paths that escape the output folder. Behaviour to design around: [code]

- It writes the decrypted `Manifest.db` to the system temp folder. Point
  `tempfile.tempdir` at a mode-700 folder inside the staging folder.
- Paths are matched with SQL `LIKE`, where `_` is a wildcard. Re-check the
  exact domain and path in `filter_callback`.
- It raises `BackupNotEncryptedError` for an unencrypted backup.
- Files often differ in size from the manifest entry. iLEAPP found the
  decrypted length to be the right one [5], so record a mismatch and check the
  database instead (§6.3).
- Do not use `incremental=True`. It decides by file date, while our rule is
  that a run replaces whole groups.

Not chosen: `pyiosbackup` (pulled in by the GPL tool), `iOSbackup` (last
release 2022), or our own crypto code.

### 5.3 Passphrase

- Read it from the macOS Keychain (item `applekg-iphone-backup`), else ask
  with `getpass`. Never accept it as an argument or environment variable.
- Never log it or store the derived key.
- A forgotten passphrase cannot be recovered [3].

## 6. Extraction

### 6.1 New module and commands

`applekg/ios_backup.py` holds the group table, decryption and staging.

| Command | Does | Output |
|---|---|---|
| `applekg iphone list` | finds backups | date, iOS version, encrypted or not, last 4 characters of the UDID |
| `applekg iphone probe` | decrypts only the manifest and checks the paths in §2 | per path: present, file count, bytes |
| `applekg iphone sync [--groups a,b] [--dry-run] [--name iphone]` | updates the live copy | files and bytes per group |
| `applekg iphone archive` | copies the live copy to `data/backups/<UTC>-iphone/` | path |

`archive` is separate and never automatic, as with `--backup` on the Mac side.
It has a different name because "backup" already means the phone's backup.

This is Python rather than an extension of `sync-apple-stores.sh`, since the
work is decryption, not `ditto`. It keeps that script's rules.

### 6.2 Groups

| Group | Files | Read by |
|---|---|---|
| `coreduet` | `interactionC.db*` | `interactions.py`, unchanged |
| `portrait` | all of `PersonalizationPortrait/` | mirror (`PPSQLDatabase.db`) and `segb.py` (`streams/`), unchanged |
| `siri_remembers` | all of `com.apple.siri.remembers/` | mirror, for any SQLite found |
| `contacts` | `AddressBook.sqlitedb*` | **new** `contacts_ios.py` |
| `calendar` | `Calendar.sqlitedb*` | `calendars.py`, unchanged |
| `photos` | `Photos.sqlite*` | `photos.py`, unchanged |

"Unchanged" rests on two facts: ingest finds these stores by file name in any
group [code], and the readers select only columns that exist [code]. The iOS
schemas must still be compared with the Mac inventory [probe].

The database, `-wal` and `-shm` are separate rows in the manifest and must be
extracted together.

### 6.3 Rules for a run

1. **One live copy.** Each group is decrypted into
   `data/snapshots/iphone/.incoming-<UTC>/` and swapped in whole. Re-running,
   with any flags, overwrites and never adds a copy.
2. **The phone backup is read-only.** Record the size and date of
   `Manifest.db` before and after. If they changed, Finder was writing: stop
   before the swap.
3. **Only finished backups.** Require `SnapshotState = finished` in
   `Status.plist`.
4. **One phone per name.** `snapshot.txt` keeps a hash of the UDID. A backup
   from another phone is refused; give that phone its own `--name`.
5. **No going back by accident.** Refuse a backup older than the one last
   synced unless `--force` is given.
6. **Missing group.** Keep the previous copy, warn, and show its date.
7. **Encryption required.** Without it, interactionC and Portrait are absent,
   so stop and say how to turn it on.
8. **Check the result.** Run `PRAGMA quick_check` on each working copy.

`manifest.tsv` keeps its columns, with `source` set to `<domain>:<path>`.
`snapshot.txt` keeps its keys and adds `device`, `platform`, `source_kind`,
`backup_date` and `device_hash`. Serial number, phone number, IMEI and the
full UDID are in the backup's `Info.plist` and are not copied.

## 7. Schema and ingest changes

### 7.1 Why a separate snapshot

The iPhone's groups must not go inside `data/snapshots/current/`:

- `photo_*`, `calendar_event` and `calendar_occurrence` are keyed by
  `(snapshot, pk)`. Both devices number from 1, so rows would collide and
  `calendar_entry` would join one device's events to the other's occurrences.
- `search_doc` references use the same keys.
- Each ingest step clears by `snapshot`, so the devices could not be refreshed
  separately.

A snapshot is named after its folder, so the folder must be `iphone`, not
`iphone/current`. Two folders called `current` would overwrite each other's
rows.

### 7.2 Device tagging

Extend the `snapshot` table. Fact tables need no new column.

```sql
ALTER TABLE snapshot ADD COLUMN device VARCHAR;       -- mac | iphone | ipad-kitchen ...
ALTER TABLE snapshot ADD COLUMN platform VARCHAR;     -- macOS | iOS | iPadOS
ALTER TABLE snapshot ADD COLUMN source_kind VARCHAR;  -- live_copy | ios_backup | filesystem_image
ALTER TABLE snapshot ADD COLUMN acquired_at TIMESTAMPTZ;  -- when the data left the device
```

These go in `schema.sql` as columns, not as `ALTER` statements. `_migrate`
then drops the typed tables, so one full `just ingest` is needed.

Two different facts stay separate: `snapshot.device` is **where the file was
copied from**; `biome_record.origin` and `device` say **which device wrote the
record**.

### 7.3 Code changes

| Place | Change |
|---|---|
| `snapshot.live_snapshots` | return `current` plus each device folder with `source_kind=ios_backup`. **Must ship with the first extraction**: `just ingest` prunes every snapshot not in this list. |
| `snapshot.latest_snapshot` | none; stays the Mac |
| `store.ingest_catalog` | fill the new columns |
| `store.ingest_contacts` | also read `AddressBook.sqlitedb` through `contacts_ios` |
| `store.TYPED_SQLITE` | add `AddressBook.sqlitedb` so it is not mirrored too. Until the new reader exists, the mirror already loads it as raw tables |
| `store.ingest` | build the full-text index once per command, not once per snapshot |
| `store.prune_snapshots` | also prune mirrored schemas (existing gap, below) |
| `mirror.GROUP_PREFIX` | add `siri_remembers` |
| `api.contact` | take a `snapshot`; today it picks the highest snapshot name, which would be `iphone` |
| viewer | device picker, see §7.5 |

**Existing gap, independent of the iPhone.** `prune_snapshots` only looks at
the `main` schema. Mirrored tables such as `portrait_ppsqldatabase.*` keep the
rows of snapshots that were pruned; the trial run reproduced this. If older
timestamped snapshots were ever ingested, those tables still count them, against
the no-duplicates rule.

**Mirroring two devices into one table.** Mac and iPhone `PPSQLDatabase.db`
share a schema name, so their rows sit side by side, split by `snapshot`. This
is wanted, but column types come from whichever loaded first. A type mismatch
is reported in `mirror_table.skipped` and that table is left out, so the ingest
output should show it.

### 7.4 iOS Contacts to `contact`

The iOS file is a different schema from the Mac's `.abcddb` (from iLEAPP [5],
MIT; credit it if its queries are adapted):

| `contact` | iOS source |
|---|---|
| `pk` | `ABPerson.ROWID` |
| `uid` | `ABPerson.guid` if present [probe], else `ios:<ROWID>` |
| names, organization, department, job_title | same-named `ABPerson` columns |
| `created_at`, `modified_at` | `CreationDate`, `ModificationDate` (Cocoa seconds) |
| `phones`, `emails`, `urls` | `ABMultiValue` with `property` 3, 4, 22 |
| labels | `ABMultiValueLabel.value`, cleaned by the existing `contacts.label` |
| addresses | `property` 5, with parts in `ABMultiValueEntry` |
| `is_me` | `ROWID = ABStore.MeIdentifier` in the contact's own store |
| `kind` | `ABPerson.Kind`; iLEAPP does not establish what its values mean [probe] |

### 7.5 The same thing on both devices

With iCloud, one contact, event or photo is in both snapshots. These are two
true observations rather than duplicate copies, so both rows are kept. Totals
must not add them up, though:

- The viewer's picker becomes a device picker and opens on **This Mac**.
- **All devices** shows a device column. Contacts, calendar and photos are
  counted per device and never summed. Today `activity_by_day` and `overview`
  would sum them.
- Merged views come later, once a stable shared identifier is confirmed for
  each type. Candidates are the calendar item UUID, the contact guid, and a
  phone number or email in normal form [probe].

## 8. Privacy

- Decrypted files are less protected than the encrypted backup. They stay
  under `data/` (mode 700, git-ignored), FileVault should be on, and `data/`
  is worth excluding from Time Machine.
- Claude never runs `iphone sync` and never sees the passphrase. `iphone probe`
  prints only the fixed paths in §2 with counts. It must not list other
  manifest rows, because file names there can be personal.
- Extend `tools/guard-data-access.sh`: block `MobileSync` paths and Keychain
  reads of `applekg-iphone-backup`; allow only `applekg iphone probe`. Add a
  `Read` deny rule for the MobileSync folder. The probe itself needs Full Disk
  Access and the passphrase, so in practice Mike runs it.
- The existing `peek` commands work as they are with `--snapshot iphone`, with
  the same masking and caps.

## 9. Phases

| Phase | Build | Done when |
|---|---|---|
| 0. Probe | `iphone list`, `iphone probe` | Mike has run it on an encrypted backup and §2 is corrected from the result |
| 1. Label synced Biome | the check in §3 (**done**), then the `biome_device` view | app focus can be split by device |
| 2. Extract | `iphone sync`, `live_snapshots`, new `snapshot` columns, prune fix, guard rules | two runs in a row leave the same files and row counts; the Mac's rows are untouched |
| 3. Contacts and viewer | `contacts_ios.py`, device picker | no total adds the two devices together |
| 4. Archive | `iphone archive` | an archive is ingested only when named |

Phase 1 does not depend on the others. If phase 0 finds interactionC and
Portrait missing on the phone's iOS version, stop: what remains is mostly
iCloud data the Mac already has.

**Tests** use invented data only. A fixture writes a small encrypted backup
(keybag with `DPIC = ITER = 1`, a `Manifest.db`, a few synthetic databases).
Cases: wrong passphrase, unencrypted backup, unfinished backup, second phone,
older backup, interrupted run, re-run leaves identical counts, Mac and iPhone
rows with equal `pk` stay apart, and plain ingest keeps both snapshots.

## 10. Decisions for Mike

1. **Is the second tier worth building?** Recommended: finish phase 1
   first, since it serves the Biome priority. A backup adds neither Biome nor
   the graph, so run phase 0 only if the §2.1 stores are wanted too.
2. **Messages, calls, Safari and Health.** Recommended: leave out for now. If
   wanted later, load call and message metadata without message text.

When this is built, SPEC.md §1 must drop "iOS backups" from its non-goals.

## Sources

1. iOS 16.4 `Domains.plist`, documented by leminlimez:
   https://gist.github.com/leminlimez/c602c067349140fe979410ef69d39c28
2. MVT, `modules/mixed/{interactionc,contacts,calendar,calls}.py` and
   https://docs.mvt.re/en/latest/ios/records/
3. Apple, About encrypted backups: https://support.apple.com/en-us/108353
4. ElcomSoft, December 2026:
   https://blog.elcomsoft.com/2026/12/ios-forensic-toolkit-update-new-exploit-broader-coverage-and-ios-27-3-support/
5. iLEAPP, source as of 2026-12-21 (`intelligencePlatformGraph`, `biomeSync`,
   `biomeInfocus`, `knowledgeC`, `addressBook`, `search_files.py`):
   https://github.com/abrignoni/iLEAPP
6. Reincubate, on macOS blocking the backup folder (not an Apple source):
   https://reincubate.com/support/how-to/how-to-access-itunes-backups-macos-mojave/
7. pymobiledevice3, `cli/backup.py` and `docs/guides/troubleshooting.md`:
   https://github.com/doronz88/pymobiledevice3
8. iphone_backup_decrypt: https://github.com/jsharkey13/iphone_backup_decrypt
9. Belkasoft, Biome artifacts: https://belkasoft.com/biome-forensics-artifacts
10. ActivityWatch, aw-import-screentime:
    https://github.com/ActivityWatch/aw-import-screentime

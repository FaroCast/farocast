# The material library

Studio > Library keeps what you or an agent once found: film clips, scenes, songs, photos, recordings, finished clips,
web sources, quotes, documents and ideas, with the place of each file and the terms on which it may be used. Search
forgives spelling. The library is off until you turn it on:

```yaml
library:
  enabled: true
  roots:                       # folders that hold files of the library; the content folder is always "content"
    drive: {path: "/path/to/your/library"}
```

Nothing in the library deletes an item or touches a file on a disk. A scan only runs when you press Scan my folders (or run
`farocast library scan`).

## Search

The search runs inside SQLite (its FTS5 full-text index), so it needs no other server. It looks at titles, people,
the show or source, topics, what is said and shown, and notes. Better matches come first: every word as typed or as
the beginning of a word, then every word with a different spelling, then letters inside words, then at least half of
the words.

Different spellings are found by how a word sounds, which helps with languages written in Latin letters without a
fixed spelling (Hindi or Urdu in Latin letters, for example `shaadi`, `shadi` and `shadee`). The words compared are
the index's own, so there is no word list to keep up. The index holds copies only and is rebuilt when it does not fit
the items (`farocast library rebuild`).

Private items are shown only on Studio's own pages. Agents, scripts and exports never see them.

## Adding many items at once

The importer reads JSONL (one JSON object per line, UTF-8; empty lines and lines starting with `#` are skipped) or CSV
with the same names as column heads (lists stand in one cell, separated by `|`). Name the files under
`library.import_files` (inside the content folder) and press Read my list, or run `farocast library import FILE`.

Only three fields are needed: `id`, `kind` and `title`. Leave out what you do not know. Never guess a permission: leave
it out and it is shown as "not checked".

| Field | What it holds |
|---|---|
| `id` | a name of your own that never changes: letters, digits, `-`, `_` and `.`; the same id in a later file updates the same item |
| `kind` | `film_clip`, `drama`, `song`, `photo`, `recording`, `finished_clip`, `web_source`, `quote`, `document` or `idea` |
| `title` | what it is, as you would look for it |
| `people` | list of names: actors, speakers, singers, authors, who is in the picture |
| `show` | the show, film, series, album or site it comes from |
| `channel` | the channel, label, studio or publisher |
| `url` | where it was found |
| `date` | when it was published or recorded: `2026-12-19`, `2026-12` or `2026` |
| `credit` | the line that must stand on the screen or in the description, word for word |
| `permission` | `own` (yours), `free` (no credit needed), `credit` (free when the credit is shown), `granted` (somebody said yes), `excerpt` (borrowed without permission: a short piece with its source on the screen; a claim is possible), `held` (waits for a decision), `no` (must not be used), `unknown` (not checked) |
| `permission_note` | the limits: what exactly was allowed, by whom, when, and what is not |
| `licence`, `licence_proof` | the name of the licence; a link or file that proves it |
| `starts`, `ends` | the piece inside a longer file, in seconds or as `1:02:03.5` |
| `said` | what is said or sung, in its own language |
| `english` | the same in English, when it is said in another language |
| `shows` | what is seen, or a short description |
| `language` | `English`, `Spanish and English` and so on |
| `topics` | words somebody would search for: themes, moods, uses |
| `places` | list of files, see below |
| `used_in` | where it was used, as text or as `{"where": "...", "link": "...", "date": "2026-12-19"}` |
| `notes` | anything else, for example why it was chosen |
| `private` | `true` keeps it from every agent and every export |
| `checked` | `true` when a person has read the source and it may support a claim in an article |
| `added_on`, `added_by` | when it was found and by whom; empty means today and the name given to the importer |

### Places

A place is one file. An item can have several: the original on a drive, a copy on the laptop, a version for phones.

```json
{"root": "drive", "path": "Clips/harbour-at-dawn-wide.mp4", "role": "wide", "size": 4821733, "sha256": "..."}
```

- `root` is a name from `library.roots`, and `path` starts there. A full path is also accepted and is turned into root
  and path when it lies in one of the roots.
- `role` says which version it is: `main`, `wide`, `upright`, `source`, `sound`, `cover`, `text` or `copy`.
- `size` (bytes) and `sha256` may be left out. The importer fills in the size when the file is there.
- A plain text instead of an object is read as the path.

### Finished clips

With the clip log on (docs/clips.md), every clip in it is in the library too: linked, not copied. To add something to
one, write a row with `"kind": "finished_clip"` and `"clip": "<clip_id from the log>"`. Title, speaker, show, music and
permission stay those of the clip log; give only what the log lacks, such as `topics`, `notes`, `places` or `uses`.

`uses` works for every kind: `"uses": ["harbour-at-dawn", "song-morning-tide"]` says that this item contains the
others, and each of them then shows where it was used.

### What the importer does

1. It reads the whole file and checks it first. One faulty line stops the import and nothing is stored; every fault is
   named with its line number. `--check` only says what would happen.
2. New ids are added. Known ids are brought up to date with the fields the file gives. An empty or missing field never
   erases anything.
3. A field you changed on the Library page stays yours, and the report says how many such fields were kept.
4. Places and uses are only added. Nothing is ever deleted, in the database or on a disk.
5. A root that is not there (a drive not plugged in) marks its places as "not reachable"; a file gone from a root that
   is there is marked "missing". Neither removes anything.
6. Rows whose file or folder names hold a word from `library.never` are refused, and scans never look inside such
   folders.
7. Fields it does not know are kept beside the item and named in the report.

Importing the same file twice changes nothing.

## Scans

`library.folders` names what a scan looks through: a root, a path below it and, optionally, the kind, permission and
topics given to new items (`{root: drive, path: "Music", kind: song}`). `known_only: true` only looks for the files of
items already in the library, and `skip: [name]` leaves out folders of that name. Files changed in the last
`library.settle_minutes` may still be copying and wait for the next scan.

## From a terminal

```bash
farocast library search "harbour dawn" --kind film_clip --available
farocast library show harbour-at-dawn
farocast library add --kind idea --title "..." --topics "a|b" --notes "..."
farocast library import items.jsonl --check
farocast library scan [--root drive --folder "Music" --kind song] [--check]
farocast library look | rebuild | export [FILE]
```

Private items are left out of every terminal command as well.

## An example

```json
{"id": "harbour-at-dawn", "kind": "film_clip", "title": "Boats leave the harbour at dawn", "people": ["A. Example"], "show": "The Coast (1998)", "credit": "Source: The Coast (1998)", "permission": "excerpt", "permission_note": "Short, with the source on the screen the whole time.", "shows": "Fishing boats leaving in the first light", "language": "English", "topics": ["work", "morning", "sea"], "places": [{"root": "drive", "path": "Clips/harbour-at-dawn-wide.mp4", "role": "wide"}]}
{"id": "idea-night-shift", "kind": "idea", "title": "A short on what a night shift sounds like", "notes": "No recording found yet.", "topics": ["work", "night"]}
```

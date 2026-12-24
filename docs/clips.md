# The clip log

Studio > Clips keeps a record of short videos: which clips exist, whether each may be posted, where and when each went
up, and what it reached after the same number of days. Nothing on this page uploads or posts. It is off until you turn
it on:

```yaml
clips:
  enabled: true
  import_csv: "clip-log/clips.csv"    # inside your content folder
  films_json: "clip-log/films.json"   # optional, beside it
```

## The list of clips

`import_csv` is a CSV file with one row per clip. Only `clip_id` is required. Other columns that are read: `kind`
(short, long), `shape`, `seconds`, `title`, `second_line`, `mood`, `hook_type`, `speaker`, `language`,
`english_subtitles` (yes or no), `show`, `recorded`, `place_in_recording`, `full_show`, `article_substack`,
`article_medium`, `other_links`, `music`, `music_starts_at`, `music_credit`, `first_words`, `question`, `version`,
`film`, `sha256`, `cover`, `post_text`, `to_check`, `permission` and `held_because`.

`films_json` maps each `clip_id` to the facts of its finished film (`seconds`, `mb`, `sha256`, `version`). When both
files are given, they must agree: a clip without a film, two different checksums or lengths more than 0.2 seconds apart
stop the import before anything is stored.

Reading the list again adds new clips and new versions and brings the texts up to date. A new film (another checksum)
is a new version; the old one stays in the history.

## May it be posted?

Each clip has a permission: `open` (nobody has decided), `yes`, `no` or `held`. Only `yes` lets a posting be recorded.
The list's `permission` column is read as yes or no followed by an optional condition ("yes, with a link to the full
episode"); anything else is held for a person to decide. A decision made in Studio is kept: importing the list again
never changes it.

## Postings and numbers

For each posted clip, record the platform, the account, the link and the real time it went up (a time without a zone
is in `studio.timezone`). A link is recorded once per platform; YouTube, X and LinkedIn links are compared by their
post id, so tracking parameters do not create a second posting. A posting taken down frees the clip again.

Numbers are read at the ages in `clips.ages` (by default 1, 3, 7, 28 and 90 days), so clips are compared at the same
age. A reading counts for the largest age it has reached (a reading on day 9 is the one of day 7, never a late day
1), each is kept once and never overwritten, and a week with Farocast closed is caught up with one reading. Enter
them in the form (an empty field means the platform does not show it, not zero) or import a CSV whose rows are matched
by the link of the post. Set `clips.remind_hours` to have Studio say, while it runs, when numbers are due; 0 (the
default) never reminds.

Write CSV puts `postings.csv` and `readings.csv` into `clips.export_dir` (inside the content folder) or
`<data folder>/clips`, so the record can be kept in Git. A cell that starts like a spreadsheet formula is written with
a leading `'`, and the file it replaces is copied to the backups folder first.

## Films

Films stay where they are. Studio serves a clip's film, cover and post text only from inside the content folder or a
folder listed in `clips.film_roots`.

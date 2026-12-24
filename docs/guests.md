# Guests and shared graphs

## Guests

Studio > Guests lists the people who appear in your shows and clips. Plain code reads three places when you press
**Read the sources**, and nothing runs by itself:

- **Transcripts** in your content folder, named by `guests.transcripts` (globs such as `"**/*transcript*.md"`,
  `"**/*.vtt"`, `"**/*.srt"`; empty reads none). A line a known guest speaks, `Name: words`, `[00:12:03] Name: words`
  or a WebVTT `<v Name>`, becomes a proposed quote with the file and the time.
- **Posts**: a published post that names a known guest in full is a proposed appearance, and a Markdown link whose text
  is the guest's name, `[Name](https://...)`, is a proposed link, the page the post itself gave.
- **The clip log**, where this Farocast keeps one: every clip with a speaker is a confirmed appearance (the log's own
  record), its opening words a proposed quote and its question or title a proposed topic. Your own names in
  `guests.owner_names` are left out, so you are never made a guest.

A link is never made up: it comes from a source or from you. Every fact keeps its source and a status (proposed,
confirmed, rejected), and reading the sources again never undoes a decision. A guest you add by hand is confirmed. A
profile shows how the guest's clips and the posts naming them did, from the readings already in Farocast.

A guest is shared with nobody until you add readers on its page (`*` for anyone you send an export to).

## Shared graphs

The Shared graphs panel on the same page exports what a reader may see as JSON-LD (schema.org, FOAF, SKOS, PROV-O):

- the guests whose readers name that reader, with only their confirmed facts;
- the writer graph, where this Farocast has the agent team's writer graph, by its own readers list, private facts never;
- the post graph (`kg_nodes`, `kg_edges`), its confirmed public rows only, where the writer graph goes; without a
  writer graph, in your own export only, and for anyone only with `graphs.share_post_graph: true`.

Save the file and send it yourself; nothing is sent. Another desk's export is imported under a name of your choice and
kept in its own rows: it is never merged into your graphs, and nothing that writes, reviews or advises reads it. The
search across graphs tags every answer with the graph it came from (`own:...` or `imported:...`). An imported file is
data only: nothing in it is run, followed or fetched. Limits: `graphs.max_import_mb` and `graphs.max_import_nodes`.

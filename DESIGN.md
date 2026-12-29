---
name: Farocast Studio
colors:
  ink: "#13243A"
  ink-soft: "#2A3B52"
  ink-muted: "#5B6B7F"
  paper: "#F3F5F7"
  surface: "#FFFFFF"
  line: "#D8DEE5"
  sea: "#0E7470"
  sea-dark: "#0A5956"
  sea-tint: "#E3F1F0"
  signal-live: "#2F7D4F"
  signal-wait: "#C98A0B"
  signal-wait-ink: "#8A5D00"
  signal-wait-tint: "#FFF8E8"
  signal-wait-line: "#F3C969"
  signal-wait-mark: "#FBE7B5"
  signal-fail: "#B5342B"
  signal-fail-dark: "#962A22"
  signal-draft: "#64748B"
  signal-research: "#7C5CC4"
  signal-research-ink: "#5B3FA0"
  signal-research-tint: "#EFE9FB"
  sheet: "#FCFCFB"
  filetype-data: "#9A5B00"
  filetype-code: "#2D5B8A"
typography:
  ui: "Public Sans"
  code: "IBM Plex Mono"
  reading: "Source Serif 4"
  page-title: {size: 28px, weight: 600, tracking: tight}
  section-title: {size: 18px, weight: 600}
  body: {size: 15px, weight: 400}
  nav: {size: 14px, weight: 400, active-weight: 600}
  caption: {size: 12px, weight: 500}
rounded: {sm: 6px, md: 8px, lg: 12px, full: 9999px}
spacing: {unit: 4px, nav-row: 7px, page-x: 32px, page-y: 28px}
---

# Farocast Studio design system

The tokens above are the Studio's own (`ui/tailwind.config.ts` and the fonts in `ui/src/app/studio/layout.tsx`). The rules
below borrow from the public design systems of dashboard products such as Linear, Vercel, Raycast and PostHog: a quiet
surface ladder, one accent, short labels and a navigation that follows the work. The identity stays Farocast's own, sea
green on ink and paper. Read this file before adding a page or changing how the Studio looks.

## Overview

A desk for one writer and a team of agents. Quiet, dense where it must be, never decorative. The work is the hero:
drafts, videos, the calendar, the numbers.

## Information architecture (the sidebar)

The sidebar follows the order of the work, and every entry is a place, not a feature or a platform. The menu is defined
in `ui/src/studio/Shell.tsx`.

| Group | Entries | Tabs inside the entry |
|---|---|---|
| (top) | Home, Agents | Home: Home, Queue (when the work queue is on) |
| Create | Ideas, Write, Video, Images | Video: Videos, Clips |
| Publish | Calendar | Calendar, Approvals |
| Audience | Comments, Insights, Guests | |
| Workspace | Projects, Library, Profile | Projects: Projects, Files |
| (pinned at the bottom) | Logs, Settings | Settings: General, Forms (when form tasks are on) |

Agents, Library, Videos and Clips are optional parts: each shows only when its settings section is enabled
(`agents.enabled`, `library.enabled`, `video.enabled`, `clips.enabled`). The Chief box on Home shows only when
`chief.enabled`, and the Queue tab only when `work_queue.enabled`. An entry whose tabs are all off is hidden, and an
entry opens on its first tab that is on.

Rules:

1. **Platforms are never sidebar entries.** LinkedIn, X, Bluesky, Mastodon, YouTube and the other hosts are
   destinations: they appear as filters, badges and icons inside Calendar, Video and Insights, and their sign-ins live
   in Settings > Platforms.
2. **One word per entry**, two at most. Name the place (Ideas, Calendar), not the action or the tool.
3. **At most four groups** of at most four entries, plus the top pair and the pinned pair. A new page first tries to be
   a tab inside an existing entry; only a new kind of work earns a new entry.
4. **Pages that belong together are tabs**, shown as a strip under the top bar (Video holds Videos and Clips). The strip
   appears only when the entry holds more than one page that is on.
5. **Badges only for things that need the person** (new comments, held approvals), never for counts of content.

## Colors

- Surface ladder: paper (page), white (cards, sidebar, top bar), sea-tint (active row). Lines are 1px `line`.
- One accent: sea. It marks the active place, the primary button, badges and focus rings, nothing else. No platform
  brand colours in the interface chrome.
- Signal colours only for state (live, waiting, failed, draft, research), always with a word beside them. Text in a
  state colour uses its `-ink` shade (signal-wait is 2.9 to 1 on white, so it is for dots, fills and borders only).
- Every colour in a page is a token of tailwind.config.ts; no hex values in class names, no Tailwind palette colours
  (amber-100 and the like), no platform colours outside platform logos.
- The editor's page is `sheet`; the Files tree colours data and code files with `filetype-data` and `filetype-code`.

## Typography

Public Sans for the interface, Source Serif 4 where long text is read, IBM Plex Mono for logs and code. Page title 28px
semibold, body 15px. Names are short nouns in Title Case, one or two words where possible: sidebar entries, tabs,
headings, card titles, menu items, table headers and form labels ("Pending Projects", "Statistics", "Best Performing").
Buttons are short verbs ("Save", "Check", "Publish"). Never a phrase or a question as a name ("What the numbers show",
"Who they are"); an explanation, when needed, is one line of muted text under the heading. Sentences (leads, hints,
empty states) stay in sentence case. No all-caps labels except tiny captions.

## Layout

Sidebar 240px, sticky. Content max 1360px with 32px sides. Tab strip 40px under the top bar. Editors (Files) may fill
the window.

## Elevation and depth

Flat. Cards are white on paper with a 1px line; shadows only on menus and dialogs.

## Shapes

Rows and buttons 8px corners; cards 12px; pills only for status badges and the one primary action in the top bar.

## Components

- Nav row: 18px outline icon, label, optional badge. Active: sea-tint fill, sea-dark semibold text, sea icon.
- Tab strip: text tabs, active tab underlined in sea, inactive ink-muted.
- Page header: title, one-line lead in ink-muted, actions on the right. The page title matches its sidebar entry or tab.

## Do's and don'ts

Do:

- Put every new capability where the work already happens.
- Keep labels to one or two words in Title Case and leads to one sentence.
- Show state in words with a signal colour.

Don't:

- Don't add a sidebar entry for a platform, an integration or a one-off tool.
- Don't use emoji, exclamation marks or marketing words in the interface.
- Don't introduce a second accent colour.

## Responsive behavior

Below 768px the sidebar becomes a drawer from the menu button; the tab strip scrolls sideways; cards stack.

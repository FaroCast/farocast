import pathlib

from content_lint import lint_text, load_config
from content_lint.lint import LintConfig


def rules(findings):
    return sorted({f.rule for f in findings})


REPO = pathlib.Path(__file__).resolve().parents[2]


def test_default_is_neutral_about_style():
    """The shipped default judges no style: em dashes, emoji, stock phrases and colons all pass."""
    cfg = load_config()
    text = "We delve into this \u2014 deeply \U0001F680.\n\nThe result: it worked: twice: really.\n"
    assert lint_text(text, "medium", cfg) == []


def test_default_catches_mechanical_problems():
    cfg = load_config()
    assert rules(lint_text("", "linkedin", cfg)) == ["empty"]
    assert rules(lint_text("Read it here: [insert link]", "linkedin", cfg)) == ["placeholder"]
    assert rules(lint_text("Hi {{name}}, TODO add the date", "linkedin", cfg)) == ["placeholder"]
    assert rules(lint_text("Read [the article]() today", "linkedin", cfg)) == ["broken-link"]
    assert rules(lint_text("Read https:// today", "linkedin", cfg)) == ["broken-link"]
    assert lint_text("My todo list is short. https://example.org/a", "linkedin", cfg) == []
    assert rules(lint_text("a" * 301, "bluesky", cfg)) == ["length"]
    assert lint_text("a" * 499, "mastodon", cfg) == []


def test_plain_style_pack_turns_style_checks_on(tmp_path: pathlib.Path):
    (tmp_path / ".farocast").mkdir()
    (tmp_path / ".farocast" / "lint.yaml").write_text((REPO / "examples" / "rules" / "plain-style.yaml").read_text())
    cfg = load_config(tmp_path)
    f = lint_text("We delve into this \u2014 deeply.", "medium", cfg)
    assert rules(f) == ["banned-phrase", "em-dash"]


def test_label_colon_frame_flagged_but_list_lead_in_and_list_items_allowed():
    cfg = LintConfig(label_colon_frames=True, max_colons_per_paragraph=5)
    assert rules(lint_text("The result: the audit failed.", "medium", cfg)) == ["label-colon"]
    ok = "Out of 20 tries we got:\n\n- the first draft: 12 good\n- the second draft: 17 good\n"
    assert lint_text(ok, "medium", cfg) == []


def test_x_counts_links_as_23_characters_and_requires_link():
    cfg = LintConfig(char_limits={"x": 280}, require_link={"x": True})
    long_url = "https://example.substack.com/p/" + "a" * 200
    assert lint_text("Short line. " + long_url, "x", cfg) == []
    assert rules(lint_text("No link here.", "x", cfg)) == ["missing-link"]
    assert rules(lint_text("x" * 300, "x", LintConfig(char_limits={"x": 280}))) == ["length"]


def test_store_profile_merges_over_default(tmp_path: pathlib.Path):
    (tmp_path / ".farocast").mkdir()
    (tmp_path / ".farocast" / "lint.yaml").write_text("banned_phrases: [synergy]\nforbid_emoji: true\n")
    cfg = load_config(tmp_path)
    assert cfg.banned_phrases == ["synergy"] and cfg.forbid_emoji and not cfg.forbid_em_dash
    assert rules(lint_text("Pure synergy \U0001F680", "linkedin", cfg)) == ["banned-phrase", "emoji"]


def test_frontmatter_and_comments_are_not_linted():
    cfg = LintConfig(banned_phrases=["delve"], forbid_em_dash=True)
    text = "---\ntitle: We delve — here\n---\n<!-- delve -->\nPlain sentence.\n"
    assert lint_text(text, "medium", cfg) == []


def test_references_section_titles_are_not_style_checked():
    """Quoted source titles in a References section are not the writer's prose."""
    cfg = LintConfig(banned_phrases=["groundbreaking"], forbid_currency_symbols=True)
    text = "My own prose.\n\n## References\n\n1. PBS, \"Bank to pay $75 million in 'groundbreaking settlement'\"\n"
    assert lint_text(text, "medium", cfg) == []


def test_thread_checked_tweet_by_tweet():
    """A 3-tweet thread is measured tweet by tweet, not as one 280-character post."""
    cfg = LintConfig(char_limits={"x": 280}, require_link={"x": True})
    thread = "---\ntype: thread\n---\n\n1/\n" + "a" * 200 + "\n\n2/\n" + "b" * 200 + "\n\n3/\nEnd https://x.example/p\n"
    assert lint_text(thread, "x", cfg) == []
    bad = thread.replace("a" * 200, "a" * 300)
    assert [f.message for f in lint_text(bad, "x", cfg)] == ["tweet 1 is 300 characters; limit is 280 (20 over)"]


def test_paragraphs_stay_separate_for_colon_count():
    """Two paragraphs with one colon each are not counted as one paragraph with two."""
    cfg = LintConfig(label_colon_frames=False, max_colons_per_paragraph=1)
    text = "First paragraph names a ratio 3:1 once.\n\nSecond paragraph mentions 10:30 once.\n"
    assert lint_text(text, "medium", cfg) == []


def test_link_line_and_list_item_colons_are_allowed():
    """A link line such as "The full article: <URL>" and colons in list items are not label frames."""
    cfg = LintConfig(label_colon_frames=True, max_colons_per_paragraph=1)
    assert lint_text("The full article: https://example.medium.com/x", "linkedin", cfg) == []
    assert lint_text("- C04: all three reports.\n- C03: R1 and R2.\n- C02: one.\n", "substack", cfg) == []


def test_warn_phrases_and_warn_regex_give_warnings_and_inline_tweet_marks_split():
    cfg = LintConfig(warn_phrases=["harness"], banned_regex={"jargon": "warn:best[- ]in[- ]class"},
                     char_limits={"x": 280})
    f = lint_text("An agent harness. The vendor calls it best-in-class.", "medium", cfg)
    assert sorted((x.rule, x.severity) for x in f) == [("jargon", "warn"), ("watch-word", "warn")]
    thread = "1/ " + "a" * 200 + "\n\n2/ " + "b" * 200 + "\n"
    assert lint_text(thread, "x", cfg) == []


def test_bold_tweet_headers_split_threads():
    cfg = LintConfig(char_limits={"x": 280})
    thread = "**Tweet 1**\n" + "a" * 250 + "\n\n**Tweet 2**\n" + "b" * 250 + "\n"
    assert lint_text(thread, "x", cfg) == []


def test_general_post_needs_no_link():
    """A standalone teaser (no article yet) is not blocked for missing a link."""
    cfg = LintConfig(require_link={"x": True, "linkedin": True})
    assert lint_text("Stay tuned.", "x", cfg, general=True) == []
    assert [f.rule for f in lint_text("Stay tuned.", "x", cfg)] == ["missing-link"]


def test_x_counts_bare_domains_as_links_and_wide_characters_as_two():
    from content_lint.lint import count_chars
    assert count_chars("Read it: example.substack.com/p/" + "a" * 100, "x") == len("Read it: ") + 23
    assert count_chars("see package.json", "x") == len("see package.json")  # file names stay text
    assert count_chars("日本", "x") == 4
    assert count_chars("日本", "linkedin") == 2


def test_fold_flags_an_opening_that_runs_past_more():
    cfg = load_config()
    long_open = "This opening sentence keeps going and going " * 5 + "until it finally ends.\n\nMore text."
    assert "fold" in rules(lint_text(long_open, "linkedin", cfg))
    short_open = "A short first line.\n\n" + "Then the body goes on for a while. " * 10
    assert "fold" not in rules(lint_text(short_open, "linkedin", cfg))
    assert "fold" not in rules(lint_text("Short post with no cut.", "linkedin", cfg))


def test_styled_letters_hashtags_and_instagram_links():
    cfg = load_config()
    cfg.max_hashtags = {"linkedin": 2}
    assert "styled-letters" in rules(lint_text("\U0001D5D5\U0001D5FC\U0001D5F9\U0001D5F1 text.", "linkedin", cfg))
    assert "hashtags" in rules(lint_text("Text. #ai #dataops #ml", "linkedin", cfg))
    assert "hashtags" not in rules(lint_text("Text. #ai #dataops", "linkedin", cfg))
    assert "dead-link" in rules(lint_text("Caption https://example.substack.com", "instagram", cfg))


def test_thread_numbering_counts_when_typed_into_tweets():
    tweet = "x" * 278
    text = f"1/\n{tweet}\n\n2/\n{tweet}"
    assert lint_text(text, "x", LintConfig(char_limits={"x": 280})) == []
    on = LintConfig(char_limits={"x": 280}, x_thread_numbering=True)
    assert rules(lint_text(text, "x", on)) == ["length"]


def test_bluesky_counts_graphemes_and_mastodon_links_as_23():
    from content_lint.lint import count_chars
    assert count_chars("é", "bluesky") == 1  # e plus a combining accent is one character
    assert count_chars("see https://example.org/" + "a" * 100, "mastodon") == len("see ") + 23

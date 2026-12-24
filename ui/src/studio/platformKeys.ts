// The keys each platform's official API needs, as [env name, label, secret?], in the order a person sets them up.
// Settings > Platforms lists them inside each platform's panel; the values live in Farocast's key file (Settings > Keys),
// never in the settings files. A secret shows only its last characters.
export const PLATFORM_KEYS: Record<string, [string, string, boolean][]> = {
  bluesky: [["BLUESKY_APP_PASSWORD", "App password (Settings > Privacy and security > App passwords)", true]],
  mastodon: [["MASTODON_TOKEN", "Access token with write:statuses and write:media", true]],
  linkedin: [["LINKEDIN_CLIENT_ID", "Developer app client ID", false], ["LINKEDIN_CLIENT_SECRET", "Developer app client secret", true],
    ["LINKEDIN_ACCESS_TOKEN", "Access token (written by Connect LinkedIn)", true]],
  youtube: [["YOUTUBE_CLIENT_ID", "OAuth client ID (Google Cloud, Desktop app)", false], ["YOUTUBE_CLIENT_SECRET", "OAuth client secret", true],
    ["YOUTUBE_REFRESH_TOKEN", "Refresh token (written by Connect YouTube)", true]],
  vimeo: [["VIMEO_ACCESS_TOKEN", "Personal access token with the upload scope", true]],
  facebook: [["META_APP_ID", "Meta app ID", false], ["META_APP_SECRET", "Meta app secret", true],
    ["FACEBOOK_PAGE_ACCESS_TOKEN", "Page access token (long-lived)", true]],
  instagram: [["INSTAGRAM_ACCESS_TOKEN", "Token with instagram_content_publish (the Page token works)", true]],
  tiktok: [["TIKTOK_CLIENT_KEY", "Client key", false], ["TIKTOK_CLIENT_SECRET", "Client secret", true],
    ["TIKTOK_ACCESS_TOKEN", "Access token", true], ["TIKTOK_REFRESH_TOKEN", "Refresh token", true]],
  // Read only: Patreon's API cannot make posts, so this token only reads the campaign, its posts and the member count.
  patreon: [["PATREON_CREATOR_ACCESS_TOKEN", "Creator's Access Token (read only)", true]],
};
// Platforms whose connection Studio can report without posting: the status call and how to read it.
export const STATUS_CALL: Record<string, string> = { youtube: "/api/connect/youtube/status", linkedin: "/api/connect/linkedin/status" };

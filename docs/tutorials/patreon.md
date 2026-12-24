# Connect Patreon (read only)

Patreon's API reads a campaign, its members and its posts, but it cannot make a post. So in Farocast a Patreon post is
always made by you in Patreon's own editor (method `manual`), and the connection only reads: your campaign's name, its
member count and your latest posts.

## On Patreon's site

1. Sign in as the creator and open patreon.com/portal/registration/register-clients.
2. Register a client. A name, a description and a redirect address are asked for; for your own use any address you
   control is fine.
3. The client's page shows a **Creator's Access Token**. It acts for your own creator account and needs no sign-in flow.

## In Farocast

4. Settings > Platforms > Patreon: paste the token as `PATREON_CREATOR_ACCESS_TOKEN` and save it.
5. **Read the campaign** in the same panel names the campaign, shows the member count and lists your latest posts and
   how many are for members only. Insights shows the same card once the token is set.
6. **Add the rule file for Patreon posts** copies the platform rule pack into your rule files without replacing any
   file you have, including `platform-patreon.md`; change it under Settings > Writing rules.

## A paid post and its Patreon copy

Set `paid_pairs.pairs` to `{substack: patreon}` in your settings, and a Substack post whose front matter says it is
paid (`paid: true`, or `audience: paid`) shows an issue in Projects until its Patreon copy is planned. Either record
the copy's link as `patreon_url` in the Substack file, or add a Patreon post in the same project
(`<project>/patreon/posts/`). Which values count as paid is set in `paid_pairs.paid_values`. Nothing is paired by
default.

## Common errors

- **401**: the token was refreshed or revoked on Patreon's side. Copy the current one from the client page.
- **"this Patreon account has no campaign yet"**: the token belongs to an account that has not started a creator page.
- **429**: Patreon allows a limited number of requests a minute per token. Wait a minute.

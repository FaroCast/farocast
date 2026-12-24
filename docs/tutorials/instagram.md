# Connect Instagram (official API for Reels, opt-in)

Farocast posts Reels to an Instagram professional account through the same Meta app as the Facebook Page. Set up the
Facebook Page first ([facebook-page.md](facebook-page.md)).

## On Instagram and Meta

1. Make the Instagram account a **professional** account (Business or Creator) in the Instagram app, under Settings >
   Account type and tools.
2. Link it to the Facebook Page, in the Page's settings under Linked accounts.
3. The token from the Facebook tutorial must include `instagram_basic` and `instagram_content_publish`.

## In Farocast

4. In the Graph API Explorer call `GET /{page-id}?fields=instagram_business_account` with the Page token. The id it
   returns is your Instagram user id; enter it in the wizard (Instagram, user id).
5. Settings > Platforms > Instagram: save the Page token as `INSTAGRAM_ACCESS_TOKEN`, and set
   `platforms.instagram.username` to your handle so the lasting-token step only ever links this account.
6. Press **Check the connection** in the wizard. It shows the @handle.

## Common errors

- **No instagram_business_account in the answer**: the account is personal, or not linked to this Page. Repeat steps
  1 and 2.
- **A carousel will not post**: the API takes images only from public addresses, so carousels stay by hand. Reels go up
  from the file on your computer through the resumable upload.
- **"Instagram did not finish processing the video in time"**: Farocast asks every few seconds, up to
  `platforms.instagram.api.max_polls` times. A long video can need more; raise it or try again later.

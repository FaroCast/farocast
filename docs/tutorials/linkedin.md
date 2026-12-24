# Connect LinkedIn (official API, opt-in)

LinkedIn is posted by hand unless you connect a developer app of your own. Then Farocast posts text and link posts to
your own feed through LinkedIn's Share on LinkedIn product. Images, newsletters and company pages are not sent this way.

## On LinkedIn's site

1. Sign in at developer.linkedin.com and create an app. It asks for a company page to tie the app to; any page you
   admin works, and the app only posts to your own feed.
2. On the **Products** tab add **Share on LinkedIn** (scope `w_member_social`) and **Sign In with LinkedIn using OpenID
   Connect** (scopes `openid` and `profile`, used once to learn your member id).
3. On the **Auth** tab add this redirect URL exactly: `http://127.0.0.1:8765/api/connect/linkedin/callback` (with your
   own port if you changed `studio.api_port`; the wizard shows the address to copy).

## In Farocast

4. In the setup wizard (`/studio/welcome`, step Platforms), turn LinkedIn on, choose **Official API**, and paste the
   app's client id and secret (`LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET`).
5. Press **Connect LinkedIn** and approve on LinkedIn's page. The access token is saved as `LINKEDIN_ACCESS_TOKEN`.
6. Press **Check the connection**. It shows your name. Settings > Platforms > LinkedIn > **Show connection** tells you
   later whether it still holds.

## Common errors

- **The post stops after about two months**: member tokens last about 60 days. Press Connect LinkedIn again.
- **403 "not enough permissions"**: Share on LinkedIn was not added, or the token was made before it was. Add the
  product, then connect again.
- **redirect_uri does not match**: the redirect URL on the Auth tab differs from the one the wizard shows (port,
  `127.0.0.1` against `localhost`, a trailing slash).
- **No numbers or comments from LinkedIn**: LinkedIn keeps the scope for reading them for approved partners, so those
  come only through the experimental browser mode.

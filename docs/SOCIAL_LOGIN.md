# Customer sign-in: Google, Facebook, LinkedIn and email confirmation

Customers can sign in with email and password, Google, Facebook or LinkedIn. Each social button appears only when
its two settings are filled in. Staff and the Super Admin always sign in at `/dashboard/login/` with email and
password; social sign-in never gives admin access.

## Accounts you need

| Provider | Where | What you get |
|---|---|---|
| Google | [console.cloud.google.com](https://console.cloud.google.com) → Google Auth Platform | Client ID + Client secret |
| Facebook | [developers.facebook.com](https://developers.facebook.com) → My Apps | App ID + App secret |
| LinkedIn | [linkedin.com/developers](https://www.linkedin.com/developers/apps) (needs a LinkedIn company page) | Client ID + Primary Client Secret |
| Email (for confirmation links) | Your mail provider's SMTP details (Hostinger mail, Zoho, Brevo…) | Host, user, password |

## Callback URLs (from `apps/accounts/urls.py`)

Register every address you use. `python manage.py check_social_login` prints this list for your settings.

| Provider | Local | Render preview | Own domain (when DNS points to it) |
|---|---|---|---|
| Google | `http://127.0.0.1:8000/account/google/callback/` and `http://localhost:8000/account/google/callback/` | `https://fashion-store-preview-7myr.onrender.com/account/google/callback/` | `https://avenzonet.com/account/google/callback/` and `https://www.avenzonet.com/account/google/callback/` |
| Facebook | Facebook allows `http://localhost` only in development mode | `https://fashion-store-preview-7myr.onrender.com/account/social/facebook/callback/` | `https://avenzonet.com/account/social/facebook/callback/` |
| LinkedIn | `http://127.0.0.1:8000/account/social/linkedin/callback/` | `https://fashion-store-preview-7myr.onrender.com/account/social/linkedin/callback/` | `https://avenzonet.com/account/social/linkedin/callback/` |

The address must match the one in the browser exactly (http vs https, www or not, the final `/`).

## Setting up each provider

**Google**
1. Create or pick a project. Under **Branding**, fill in the app name and support email.
2. Under **Audience**, keep **Testing** and add your Gmail as a test user. Before publishing, add a home page,
   privacy policy and `avenzonet.com` under Authorized domains.
3. Under **Data access**, add only the scopes `openid`, `email` and `profile`.
4. Under **Clients** → Create client → **Web application**. Leave "Authorized JavaScript origins" empty. Add the
   redirect URIs above.
5. Copy the Client ID (ends in `.apps.googleusercontent.com`) and the Client secret (starts with `GOCSPX-`).

**Facebook**
1. Create app → use case **"Authenticate and request data from users with Facebook Login"**.
2. Facebook Login → Settings → **Valid OAuth Redirect URIs**: the Facebook URLs above.
3. App settings → Basic: copy the numeric **App ID** and the **App secret**. Add the Privacy Policy URL and
   **User data deletion** URL `https://YOUR-SITE/account/data-deletion/`.
4. The permissions used are `email` and `public_profile` (standard access, no review needed). Switch the app to
   **Live** when ready; in development mode only you and your test users can sign in.

**LinkedIn**
1. Create app (linked to your company page). Under **Products**, add **"Sign In with LinkedIn using OpenID Connect"**.
2. Auth tab → **Authorized redirect URLs**: the LinkedIn URLs above.
3. Copy the **Client ID** and **Primary Client Secret**.

## Settings (environment variables)

```
GOOGLE_CLIENT_ID=            GOOGLE_CLIENT_SECRET=
FACEBOOK_APP_ID=             FACEBOOK_APP_SECRET=
LINKEDIN_CLIENT_ID=          LINKEDIN_CLIENT_SECRET=
EMAIL_VERIFICATION=auto      # auto = on when EMAIL_HOST is set; or required / off
EMAIL_HOST=  EMAIL_PORT=587  EMAIL_HOST_USER=  EMAIL_HOST_PASSWORD=  DEFAULT_FROM_EMAIL=
```

Paste values without quotes or spaces. Never put them in Git or in chat.

- **On your computer:** add the lines to the `.env` file in the project folder, then restart the site.
- **On Render:** open the `fashion-store-preview` service → **Environment** → **Add Environment Variable** for each
  name → **Save, rebuild, and deploy**.
- **On a Hostinger VPS (later):** add them to `/etc/shop/shop.env` and restart the service (see `deploy/DEPLOY.md`).

## How the rules keep accounts safe

- Accounts are matched on each provider's permanent user ID, never just the email, so no duplicates are created.
- A social sign-in joins an existing account with the same email **only** when the provider confirms the email
  (Google, LinkedIn; Facebook does not, so never automatically) **and** the shop account's email is confirmed or
  it has no password. Otherwise the customer signs in with their password once and presses "Connect" under
  **My account → My details**. This stops someone from registering another person's email to capture their login.
- Staff accounts can never be reached through customer social sign-in.
- With email confirmation on, new customers click the emailed link before their first sign-in. Registering an
  email that is already taken shows the same "check your email" page (the owner gets a notice), so the form
  cannot reveal who has an account. Accounts that existed before keep signing in normally.
- The OAuth `state` is random, kept in the session, used once and checked within 10 minutes. Buttons are forms
  with CSRF tokens. Sign-in, registration, confirmation and social sign-in are rate limited.

## Testing each provider

1. Run `python manage.py check_social_login --online` (on Render: in the service's Shell if available, or locally
   with the same values). Every provider should say **ready**; Google is also checked with Google itself.
2. Open `/account/login/` in a private window and press each button. You should come back signed in, on
   **My account**. Cancel once on the provider's page: you should see "sign-in was cancelled".
3. With an account you made by email and password, open **My details** and use **Connect Google / Facebook /
   LinkedIn**, then sign out and sign in with that button.
4. In the admin panel, **Sign-in history** lists every success and refusal with the reason.

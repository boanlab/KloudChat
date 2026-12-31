---
title: Set up Google sign-in
---

# Set up Google sign-in

Register KloudChat as an app with Google, then enter the **client ID** and **client secret** you receive in KloudChat. The app receives only the name and email needed to sign in. It has no access to mail or Drive.

## Before you start

| Item | Details |
| --- | --- |
| Google account | An account that can create projects in the [Google Cloud console](https://console.cloud.google.com). Use an institutional account rather than a personal one, so the app stays manageable when staff change. |
| Service address | The `https://` address people open. Example: `https://chat.example.ac.kr` |
| Domains allowed to sign up | The part of the users' email after `@`. Example: `example.ac.kr` |
| Outbound access | The KloudChat API server must be able to reach `oauth2.googleapis.com` on port 443. If a firewall blocks it, sign-in can't finish. |

The service address must follow Google's rules. It has to start with `https://`, and IP addresses and internal-only domains such as `.local` or `.internal` can't be registered. Only `http://localhost`, for testing, is exempt. Google never connects to this address itself, so a service that opens only inside your network works too.

## 1. Copy the redirect URI from KloudChat

1. Under **System settings** → **Email**, enter the **Service address** and save. SMTP isn't required.
2. Under **System settings** → **Sign-up**, enter the **Allowed email domains** and save. Separate several domains with commas, and list subdomains separately.
3. On the same screen, turn on **Sign up and sign in with Google**. The redirect URI appears. Copy it. You save this part in the last step.

The redirect URI looks like this:

```text
https://chat.example.ac.kr/api/auth/google/callback
```

## 2. Create a Google Cloud project

1. Sign in to the [Google Cloud console](https://console.cloud.google.com).
2. Open the project picker at the top and select **New project**.
3. Enter a project name. Example: `kloudchat-login`
4. If your institution uses Google Workspace, check that **Organization** is set to it. A project outside an organization can't use **Internal** in the next step.
5. Select **Create**, then switch to the new project.

If you don't have permission to create a project, ask your Google Workspace administrator.

## 3. Set the app information and audience

1. Open **Google Auth platform** from the console menu. If it isn't there, use the search box at the top.
2. Select **Get started** and fill in each part.
   - **App information**: the app name (for example, `KloudChat`) and a user support email
   - **Audience**: choose from the table below
   - **Contact information**: the email of the person who should receive notices from Google
3. Agree to the policy and select **Create**.

| Audience | Choose it when | What else to do |
| --- | --- | --- |
| **Internal** | Everyone uses a Google Workspace account of the same institution | Nothing. Google also turns away accounts from outside. |
| **External** | The allowed domains belong to different institutions, or `gmail.com` is allowed too | On the **Audience** page, select **Publish app** so the status becomes **In production** |

Even with **External**, only accounts from the domains entered in KloudChat can sign up. Don't choose **Personal**, which works for one person only.

### Showing the logo and app name

**Internal** apps need no verification. For an **External** app to show its name and logo on the consent screen, enter the following on the **Branding** page and complete **Verify branding**.

- **Authorized domains**: the domain of the service address. Ownership is confirmed in [Google Search Console](https://search.google.com/search-console).
- The homepage and privacy policy addresses. The homepage must be a public page that describes the service; an address with only a sign-in screen isn't accepted. Both must be on the same domain.

Publish the privacy policy under **Terms & notices**, then enter `https://<service address>/legal/privacy`.

## 4. Check the data scopes

KloudChat requests only `openid`, `email` and `profile`. Don't add other scopes on the **Data Access** page. Scopes such as mail or Drive may require a separate review by Google.

## 5. Get the client ID and secret

1. Under **Google Auth platform** → **Clients**, select **Create client**.
2. For **Application type**, choose **Web application**.
3. Enter a name. It's only for telling clients apart in the console; users don't see it.
4. Under **Authorized redirect URIs**, select **Add URI** and paste the address from step 1 exactly as it is. Leave **Authorized JavaScript origins** empty.
5. Select **Create**.
6. Copy the **Client ID** and **Client secret** shown.

:::warning
The full secret is shown **only this once**. Copy or download it before you close the window. Don't send it by email or chat. If you missed it, create a new one.
:::

The client ID ends in `.apps.googleusercontent.com`.

## 6. Enter them in KloudChat

1. Under **System settings** → **Sign-up**, turn on **Sign up and sign in with Google**.
2. Paste the client ID and client secret, then save. The secret is stored encrypted and never shown again.
3. Sign out. **Continue with Google** appears on the sign-in screen.

## 7. Check that it works

Keep your administrator window open and test in a private window.

1. Select **Continue with Google** with an account from an allowed domain. With **Approval required**, the waiting screen appears; with **Immediate access**, the home screen does.
2. Try an account from a domain you didn't allow and check that it's refused.
3. An account that already uses a password is linked after the password is entered once.

Changes made at Google can take from 5 minutes to a few hours to take effect.

## When an error appears

Errors shown on Google's screen:

| Error | Cause | What to do |
| --- | --- | --- |
| `redirect_uri_mismatch` | The registered address is different | Check that it matches the redirect URI shown in KloudChat character for character, including `http` or `https`, `www`, the port and a trailing `/`. |
| `org_internal` | An account from outside used an **Internal** app | Use an institutional account, or change the audience to **External**. |
| `admin_policy_enforced` | Your Google Workspace blocks the app | See "If your institution blocks the app" below. |
| `invalid_client`, `deleted_client` | The client ID is wrong, or the client was deleted | Copy the client ID again and check that the client still exists in the console. |

Messages shown on the KloudChat sign-in screen:

| Message | What to check |
| --- | --- |
| This Google account's email domain can't sign up. | Whether the domain is listed under **Allowed email domains**. Subdomains must be listed separately. |
| This Google account isn't managed by an organization. | Someone registered this Google account themselves with an institutional address. Use the account issued through Google Workspace. |
| Google sign-in timed out. | It took longer than 10 minutes, or the browser blocked cookies. It also appears when the service address differs from the address people actually open. |
| Couldn't sign in with Google. | Whether the client secret is correct and the API server can reach `oauth2.googleapis.com`. |
| Google sign-in isn't available right now. | Google sign-in is off, or a required setting is missing. |
| The account with this email is linked to a different Google account. | The institution issued a new Google account with the same email. Select **Unlink** under **Manage users** → **Edit account**, and the new one can be linked. |
| Sign-ups are closed. | The sign-up mode is **Closed**. Only existing users can sign in. |

### If your institution blocks the app

A Google Workspace administrator has to allow it in the [Admin console](https://admin.google.com).

1. Open **Security** → **Access and data control** → **API controls**.
2. Under **Manage app access**, select **Configure new app** and search by client ID.
3. Choose the organizational units and the access level, then finish.

## Replacing the client secret

If the secret was exposed or the person in charge changed, you can replace it without interrupting sign-in.

1. Open the client under **Clients** and select **Add secret**. The new and old secrets both work. A client can have up to two.
2. Enter the new secret in KloudChat, save, and check that Google sign-in works.
3. In the console, **Disable** the old secret. Delete it once everything works.

If the secret has already leaked, disable the old one first, even though sign-in stops for a moment.

## Good to know

- **Changing the service address**: Add the new redirect URI at Google first, then change the service address in KloudChat. Remove the old URI after you've checked it.
- **Long periods without use**: Google deletes a client that hasn't been used for six months. It sends an email beforehand, and the client can be restored within 30 days of deletion.
- **Turning Google sign-in off**: People who signed up only with Google have no password. Before turning it off, set up email so they can use the password reset link, or set a password for them under **Manage users**.
- **People who leave**: Allowed domains are checked only at sign-up. To stop someone's access, suspend the account under **Manage users**.
- **Administrator accounts**: Keep at least one administrator account that signs in with a password, so you can get in if Google is down.

For Google's own instructions, see [Google Auth platform help](https://support.google.com/cloud/answer/15544987) and [Manage OAuth clients](https://support.google.com/cloud/answer/15549257).

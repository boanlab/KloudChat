---
title: Users and credits
---

# Users and credits

This is the **Manage users** screen in the Manage menu. The top shows the total number of users, the number pending approval, this month's usage and allocation, and the next refill date. Below are status tabs (All, Pending, Active, Suspended) and a search by name or email. Select a column heading to sort by that column. **Export CSV** downloads all pages with the current tab, search and sort order, along with this month's credits. The export is recorded in the audit log.

## Approving sign-ups

If the sign-up mode is **Approval required**, new accounts are registered as pending and the account menu shows "N awaiting approval". Select **Approve** on a row to approve the account right away with the basic plan's credits. The model gateway user and key are created at that point. Use **Reject** for accounts you won't approve. Accounts that haven't completed email verification have an **Email not verified** badge. Approving such an account also marks its email as verified. To handle several accounts at once, select them with the checkboxes at the start of the rows, then select **Approve selected** or **Reject selected** above the list. Only the selected accounts that are pending approval are processed.

## Creating accounts

Select **Create account** and enter a name, email and monthly credits to make an account that's ready to use without approval. The sign-up mode and allowed domains don't apply.

- **Let the user choose it**: Emails a link to set the password. It's valid for 7 days and is available only when a mail server is set up.
- **Create a temporary password**: Shows a temporary password once. Give it to the user yourself.

Anyone who signs in with a temporary password, or after an administrator resets their password, must choose a new one before using the service. The same goes for the first administrator account set in `.env` during installation.

## Managing individual users

| Button | What you can do |
|---|---|
| Credits | Change the monthly limit. The gateway budget is adjusted too |
| Limit models | Choose the models this account can use. Leave it empty to allow all models. The limit also applies to API keys |
| Edit account | Edit the name and email, or generate a random password with **Reset password**. Saving signs the user out on all devices. If the person was issued a new Google account, **Unlink** the old one here |
| Manage keys | Reissue or replace the gateway key. Reissuing revokes the existing key immediately. You can also view and delete the API keys the user created |
| Make admin / Remove admin | Grants or removes administrator rights after you confirm. This is recorded in the audit log. You can't remove your own rights or those of the last administrator |
| Suspend / Reinstate | Can be undone, and is recorded |
| Delete | Deletes conversations, projects, artifacts, memory, credit records, and the gateway key. You choose whether to delete the uploaded files and the generated image and audio files from disk |

## Reviewing shared items

There are two review lists at the bottom of the screen. Approve the item, or reject it with a reason. The owner sees the reason exactly as you enter it.

- **Process review**: A custom process or bundle that exports files, has another model review the work or calls another agent must be approved before others can use it.
- **Skill review**: A skill with uploaded scripts must be approved before others can copy and use it. The scripts run only in the code execution sandbox.

## Credit policy

Credits for approved accounts reset to the allocated amount on the 1st of each month and don't carry over. If you run only free models, no credits are used. The limit matters only when you turn on external models or the image features.

## Cleaning up accounts

Delete accounts created for testing or load tests when you're done with them. Otherwise, they're included in the usage totals.

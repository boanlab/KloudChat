---
title: Administrator guide
---

# Administrator guide

When you sign in with an administrator account, a **Manage** section appears in the account menu. If no administrator account was set during installation, the first account to sign up becomes the administrator.

| Screen | What you can do |
|---|---|
| Manage users | Approve and reject sign-ups, suspend accounts, edit account details, set monthly credits and allowed models, manage keys, and review shared processes and skills |
| Usage reports | Usage by period, model and user, CSV export, storage |
| Manage shared chatbots | Approve the "Anyone with the link" and "Anyone" scopes and channels (other sites, API, MCP), close or pause chatbots, and view conversations to look into abuse |
| Audit log | Who did what and when. Switch between the **All**, **Admin · System** and **Users** tabs, filter by action, account and period, and export to CSV |
| Manage feedback & issues | Read bug reports, feature requests and questions from users, set the assignee and status, and reply |
| System settings | The **Proxy · Features · Models · Policy · Routing · Branding · Email · Sign-up** tabs. The Policy tab covers personal data protection, internal material, internal models for personal data, blocked topics, idle sign-out and the retention period |
| Performance | A dashboard of status verdicts, key figures, and calls and latency by model on one screen. Select an item to see trends and details for the host and models |

## Initial setup

1. **System → Proxy**: Enter the KloudLLM gateway address and the KloudLLM app key, then test the connection. Values you put in `.env` during installation are already filled in. No models are available until this is set.
2. **System → Features**: Turn on the features you'll use and test the connection to the tools gateway address. The tools are web search, page fetching, code execution, deep research, knowledge search and text recognition (OCR).
3. **System → Sign-up**: Set the sign-up mode and the allowed email domains. If you have a mail server, turn on email verification.
4. **System → Email**: Set up SMTP if you need password reset and verification emails.
5. **System → Branding**: Set the service name, logo and contact email.
6. **System → Policy**: Choose the internal models for personal data and decide how personal data is protected.
7. **System → Routing**: Review the table of models Super Agent uses for each task type.
8. **Manage users**: Process the accounts that are pending approval.

For details, see [Users and credits](users.md), [Policy and routing](policy.md), [Approving shared chatbots](bots.md) and [System settings](system.md).

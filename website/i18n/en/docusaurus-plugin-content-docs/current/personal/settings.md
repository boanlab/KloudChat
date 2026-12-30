---
title: Settings
---

# Settings

**Settings**, in the account menu, has eight tabs: Profile, Preferences, Personalization, Memory, Notifications, Security, App and API keys. On a phone, the sections appear as a list. Select one to open it. Sign out is below the list.

## Profile

![Profile tab](/img/guide/settings-profile.png)

You can change your name here (the password is on the **Security** tab). You can also see your role and join date, the credits you have left and your allowance for this month, and the next refill date. Credits reset to the allowance on the 1st of each month and don't carry over. You can't change your email address.

## Preferences

![Preferences tab](/img/guide/settings-preferences.png)

| Item | Description |
|---|---|
| Default model for each screen | The model for new conversations on each screen, such as Chat, Report and Slides. It's saved to your account, so it applies on all your devices. If you don't select one, the administrator's default is used. |
| Requests with personal data → Default action | Choose to be asked every time, switch to an internal model, mask the data, or send the original text (if the administrator allows it). [Privacy](../privacy) |
| Requests with personal data → Internal image model | The model used instead of an external image model when a conversation or document includes internal material. Shown only when there are two or more internal image models. If you don't choose one, `local/z-image-turbo` is used, or the first model in the list if that one isn't available. |
| Stream responses | When this is off, the answer appears all at once when it's complete. |
| Save memories automatically | After each answer, saves information that will stay useful. |
| Dictate with the Space bar | Hold `Space` in an empty composer while you speak. When you release it, the recognized text is entered in the composer. It isn't sent automatically. This is shown only when a speech recognition model is available, and is off by default. |
| Show tokens and credits | Shows or hides usage below answers. |

Use the buttons at the top right of the screen (on a phone, at the top of the left menu), not this tab, to change the theme (system, light or dark) and the language.

## Text size

KloudChat doesn't have a text size setting. To make text larger, zoom in with your browser: press `Ctrl` + `+` on Windows (`Ctrl` + `-` to zoom out, `Ctrl` + `0` to reset) or `Cmd` + `+` on a Mac. The layout adjusts even at 200%. On a phone, pinch to zoom.

## Personalization

![Personalization tab](/img/guide/settings-personalization.png)

- **What should be known about you**: Enter your affiliation, your work, how familiar you are with a topic and so on. This applies **to conversations only** and isn't used in reports or slides.
- **How to respond**: Enter the length, tone and format you want. This applies to both conversations and documents. Examples: "no introduction", "always include an example", "give English terms alongside".

Changes apply from the next conversation. Instructions from an agent or project take priority. Press `Alt+Shift+P` to open this tab directly. When personalization is used, the processing steps of the answer show **Personalization applied**.

## Memory

View and edit what's remembered across conversations. For details, see [Memory](memory.md).

## Document appearance {#document-look}

There's no tab in Settings for the appearance of documents. Describe the colors, fonts and table style of reports and slides in the **Design brief** of a [project](projects.md#design-brief) or agent, or attach your organization's form file. To change how a single document looks, use **Appearance** in the report or slides panel.

## Notifications

You can get a notification when a long task finishes (reports, slides, documents, deep research, Studio, or an agent's process). You're asked once, the first time you start a long task, and you can turn notifications on at any time with **Turn on for this device**. You get them even when the tab is closed. You can turn each type of notification on or off, and see and remove the devices that receive them. Notifications show only the conversation title. For conversations that use internal material, the title isn't shown. On iPhone and iPad, notifications work only in the app added to the Home Screen (iOS 16.4 or later).

## Security

![Security tab](/img/guide/settings-access.png)

- **Signed-in devices**: Shows the browser, IP address and last use of each device, and marks the one you're using. You can sign out devices one at a time or select **Sign out of all other devices**. Calls made with an API key aren't listed.
- **Change password**: Enter your current password and a new one of at least 10 characters. Changing it signs you out on your other devices.
- **Access log**: Shows the last 100 sign-ins, failed sign-ins, password changes and key creations, with the IP address, region and browser. The region is shown only if the administrator has set up location data. Private networks are shown as "Private network".
- Two-factor authentication isn't available. Use a long password and sign out any devices you don't recognize.

## App

Select **Install as app** to use KloudChat as a separate app without browser tabs. In Safari, use "Add to Home Screen" in the Share menu (on a Mac, "Add to Dock" in the File menu).

## API keys

![API keys tab](/img/guide/settings-keys.png)

Create keys to use in external tools or scripts. You can create up to 10 keys per account. A key is shown only once, when you create it, so copy it right away. The list shows when each key was created and last used. **Revoke** blocks a key immediately. If your account is limited to certain models, the same limit applies to its keys. [API and coding tool integration](../api)

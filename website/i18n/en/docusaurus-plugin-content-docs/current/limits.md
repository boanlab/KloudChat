---
title: Limits and troubleshooting
---

# Limits and troubleshooting

This page lists usage limits and explains what to do about each error message.

## Limits

| Item | Limit |
|---|---|
| A single file | 200 MB (an administrator can change this) |
| Images | PNG, JPG, GIF, WebP, up to 4 MB, on an internal model that supports image recognition |
| Audio and video files | 500 MB and 240 minutes (an administrator can change this). 25 MB if there's no media server |
| Number of slides | Up to 50 slides (5 to 12 if you don't specify a number) |
| Number of report sections | 3 to 12 sections |
| Skills | 3 per request |
| Memory | Up to 40 entries passed per request |
| Conversation starters (agent) | 6 |
| API keys | 10 per account |
| Slide image upload | 5 MB |
| File content in one conversation | About 35% of what the model can process at once (up to about 150,000 characters). Beyond that, only the relevant parts are used |
| Answer length | No limit. Stops automatically if the text starts repeating |

## Processing time limits

- A single request runs for up to 15 minutes. After that, it ends with an error.
- If the model sends nothing for 3 minutes, the request ends with an error. If this happens, select **Use another model**.
- Reports are written section by section and slides one by one. A set of 20 slides takes several minutes.

## Error messages {#what-to-do-for-each-error-message}

Search this page for the message exactly as you see it on screen.

| Message | Cause | What to do |
|---|---|---|
| You've used all your credits for this month | The monthly limit is used up | Wait for the refill on the 1st of next month. Free models aren't affected |
| You don't have enough credits left this month | Your remaining credits are less than the estimated cost of this request | Reduce options such as length or resolution, or use a free model |
| Couldn't connect to the model server | The model gateway is down | Try again in a moment. If it continues, contact your administrator |
| Couldn't get an answer because of a model server error | The gateway refused the request (including when the files or conversation exceed what the model can process) | Upload the files again in a new conversation, or narrow your question |
| The model stopped responding, so the request was canceled. Try again with another model | No response for 3 minutes | Select **Use another model** |
| The model server's request limit was reached | The gateway limits the request rate | Try again in a moment |
| The model server rejected the credentials | There's a problem with the gateway key | Contact your administrator |
| This model isn't on the model server | The model list has changed | Choose another model. An administrator can refresh the model list |
| Your account doesn't have access to this model | An administrator has restricted the model | Choose another model |
| This model isn't available here right now | The model doesn't support this screen (such as reports) | Choose another model |
| No model is available right now | The gateway isn't connected | Contact your administrator |
| Your request wasn't sent because the privacy check is unavailable | The personal data check isn't working (sending is blocked for safety) | Try again in a moment. If it continues, contact your administrator |
| Your request was blocked by an administrator policy | The request matches a blocked topic | Check the content of your request |
| The answer was cut off. Only this much was saved | The connection dropped (closed tab or network problem) | Select **Retry** to generate the answer again from the start |
| This includes internal material or personal data and needs an internal model, but none is available | No internal model is available to create an image, chart or diagram in a conversation with internal material, or to edit a document | Contact your administrator |
| Documents with internal material or personal data can't be fact-checked on the web | Blocked because the text would be sent to external search engines | Check it against your sources yourself |
| Couldn't find the attachment. Attach it again | The file was deleted | Attach it again |
| The selected skills can't be used for this request | The skill's requirements (tool or model) aren't met | Remove the skill or change the model |
| This agent follows the original's instructions, but the original was deleted or is no longer shared | The original of an agent with hidden contents isn't available | Contact its owner or use another agent |
| You can't send messages because this conversation's agent is turned off | The agent is turned off | Turn it back on under Agents, or start a new conversation |
| The microphone isn't available. Check your browser's microphone permission | There's no microphone or no permission | Allow microphone access in your browser |
| No text was found in the file | The format isn't supported, or it's a scan and text recognition (OCR) isn't connected | Upload a file that contains text, or ask the administrator to connect text recognition |
| The text couldn't be recognized. Upload the file again in a moment | The text recognition service didn't respond | Upload it again in a moment |
| This file is too large. Each file can be up to 200 MB. | The file is over the size limit | Split the file or reduce its size |
| This file type isn't supported | The file is in a format that can't be read | Convert it to another format and upload it again |
| Couldn't read the file. Check that it isn't empty or damaged | The file is empty or damaged | Upload a working file |
| Couldn't upload because of a server error | Server error | Try again in a moment |
| Couldn't upload because the connection was lost | The internet connection was lost | Check your connection, then upload again |
| Your session has expired | Your sign-in couldn't be renewed | Sign in again to return to where you were. Text you were typing stays in the composer |
| You can retry only the latest question | You tried to retry an answer that already has a later question | Retry from the question at the bottom of the conversation |
| This agent is no longer offered, so you can't start a new conversation with it | The agent has been retired. You can still read earlier conversations | Choose another agent |
| Couldn't process the request. If this keeps happening, contact your administrator | An error with no specific cause identified | Try again. If it continues, contact your administrator |
| A new version is available | KloudChat was updated while you were using it | Finish what you're doing, then select **Reload**. Your conversations are saved |
| Sign-in is temporarily locked after too many failed attempts | Five failed attempts in a row within 15 minutes | Try again after the time shown, or ask an administrator to reset your password |
| Sign-ups are closed | The administrator has restricted sign-ups | Ask your administrator for an account |

## Features that aren't available {#features-that-are-not-provided}

- Editing a sent message in the same conversation. **Edit message** starts a new conversation with the edited message. [Conversation basics](chat/basics#editing-a-sent-message)
- Editing a conversation together with other people. Sharing is read-only.
- Two-factor authentication.
- Keyboard shortcuts on mobile. Select **+** in the composer to open the tools menu at the bottom of the screen.

## Model limitations

A model can state things it doesn't know as if they were facts. For information that changes or can't be memorized, such as details about your organization, dates and figures, turn on web search or attach source material. If an answer shows no sources, no search was run. Use **Fact check** to check a report against its sources. Calculations are verified with **Arithmetic check** or **Code execution**.

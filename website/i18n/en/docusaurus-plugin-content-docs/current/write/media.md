---
title: Images and audio
---

# Images and audio

Create images and audio inside Chat. Select **+** → **Create image** or **Create audio** in the composer, then enter what you want and send it. The two items appear only if the administrator has turned them on. If you type something like "Draw a cat", a **Create as image** button appears in the composer. Nothing is created until you select it and send.

The result appears in the same conversation. After one request the composer returns to normal chat, so you can keep asking questions. To create another, select the item again. The chat model cannot see the images or audio it shows. To ask about an image, attach it with **+** → **Choose from Files**.

Most of these features use external generation services, so they use credits. To see the estimated credits, select the **Image** or **Audio** chip in the composer. Attached files are not used when creating. To change an existing image, use **Edit image**, described below.

## Images

Select the **Image** chip in the composer to see the options, the image models and the estimated credits in one place. Select **×** to return to the chat.

| Option | Choices |
|---|---|
| Aspect ratio | 16:9 · 9:16 · 4:3 · 1:1 (only the ones the model supports) |
| Style | **Image**: Auto · Photo · Illustration · Infographic · Watercolor<br/>**Diagrams and charts**: Structure diagram · Flow diagram · Concept diagram · Chart<br/>Use prompt as is |
| Text | Auto · Korean · English · None |

One image is created at a time. The **Image** styles are created by the image model. The **Diagrams and charts** styles prioritize accurate text and structure. How structure, flow and concept diagrams are created depends on the image model you select. **Use prompt as is** sends your text to the image model unchanged.

Choose the image model from the **Image** chip too. The chat model does not change. The list shows the image models registered in KloudLLM (such as Seedream 5.0 Flash, Recraft V4.1, Grok Imagine Image 2.0, GPT-5.4 Image 2 and Gemini 3 Pro Image); internal image models are labeled **Internal only**. In project conversations, conversations with attachments and conversations with **Internal only** turned on, images are created only by internal models. In other conversations, if you select an external image model, your prompt is sent to it even when the chat model is internal. The earlier conversation is not sent. [Privacy](../privacy)

On the result card, you can enlarge the image, download it, or use **Regenerate**, **Edit prompt** and **View sent prompt** (the final text that was actually sent). Charts are created as code by the text model, and you can use **View source code** and **Regenerate with this code**. If you select a model that doesn't support aspect ratios, you're told that the image will be square.

### Editing an image

Select **Edit image** on an image you've generated, an image attached to a conversation or an image in Files to attach it to the composer. Describe the change and send it. A new version is created and the original is kept. On the result, use **Before and after** to compare it with the original, and **Versions** to open earlier versions.

Models that support editing are marked **Can edit images** in the model list. Examples are Gemini 3 Pro Image, GPT-5.4 Image 2, Seedream 5.0 Flash and Grok Imagine Image 2.0. If you select a model that can only generate images (Recraft V4.1, or internal models such as Z-Image and Qwen-Image), the button is unavailable and the reason is shown. You can then use **Switch to a model that can edit images**. Editing uses the same credits as generating an image. You can't select and edit only part of an image.

When you edit with an external model, the original image is sent to that model. These images are never sent to external models and can be edited only by an internal model:

- Images in internal-only conversations
- Images created with an internal model
- Images you uploaded, when the administrator has turned on **Process internal material with internal models only**

These images are edited by the internal editing model (Qwen-Image-Edit 2511), whichever image model you selected. If it isn't available, they can't be edited. It's for editing only, so it isn't in the list of image models.

How **structure, flow and concept diagrams** are created depends on the image model you select. With an internal image model, or if no image model is set, the text model writes the description as a flowchart, which is drawn with the same shapes as diagrams in reports and slides and saved as an image. If there are too many steps or the content can't be shown as a flowchart, you see "This diagram can't be drawn. Try again with fewer steps." and no image is created. With an external image model, the text model first works out the labels and layout from your request, and the image model creates the diagram in the style of a figure in a paper. The text in the image is then compared with the label list. If something is wrong, the diagram is created once more and the more accurate one is kept. Credits are charged for the number of images actually created.

You can't use forms with images or audio. The **Format** chip above the composer appears only for reports and slides. Colors and styles in the [design brief](../personal/projects.md#design-brief) of a project or agent also apply to image requests.

## Audio

Under **Type**, select narration (with a choice of six **voices**) or music, and generate 15, 30, 60 or 120 seconds of audio. You can play or download the result, and narration also shows the script. Audio is charged per generation.

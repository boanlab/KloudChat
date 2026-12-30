---
title: Attaching files
---

# Attaching files

Attach files from **+** → **Attach files or photos** in the composer, and the model answers based on their content. You can attach several files at once, drag and drop them, or paste them in. **Create image** and **Create audio** don't use attached files.

![A conversation answered from an attached document](/img/guide/chat-with-file.png)

## Supported formats

| Category | Formats | Conditions |
|---|---|---|
| Documents | PDF, Word (.docx), Hangul (.hwp, .hwpx), PowerPoint (.pptx), Excel (.xlsx) | If an administrator has connected text recognition (OCR), the text of scanned PDFs is recognized page by page. |
| Text and code | .txt, .md, .csv, .tsv, .json, and most code files | Read as text. |
| Images | PNG, JPG, GIF, WebP, TIFF, BMP | Text in photos of documents is recognized with OCR. The image itself is sent only if it's a PNG, JPG, GIF or WebP file of **4 MB or smaller**, and only to internal models that support image recognition (marked 👁 in the list), including **May switch to external** models. |
| Audio and video | mp3, wav, mp4 and similar | Converted to text by your organization's speech recognition model (the internal Whisper), up to **25 MB**. If a media server is also connected, files are uploaded in parts and can be up to **500 MB and 240 minutes** (an administrator can change this), and scenes in videos are analyzed too. |

A single file can be up to 200 MB (an administrator can change this). If a file is larger, you see the size limit before it uploads. Older Office formats (.doc, .ppt, .xls) aren't supported. A file that couldn't be read appears as "file name · couldn't be read" in the processing steps of the answer.

## How long an attachment is referenced

An attached file stays available to later requests in the same conversation. It appears in the processing steps as **Earlier attachments**.

- If a file is too large to process at once, only the **parts relevant to your question** are sent. For example, if you ask "Tell me what Article 7 says", the text around that article is sent.
- If the answer isn't in the part that was sent, the model searches inside the file with the **Search knowledge** tool.
- The processing steps show whether each attachment was used in full, used in part or left out.

The Report and Slides screens don't carry over attachments from earlier requests, so attach the material for the document directly to that request. Files attached in another conversation aren't used automatically either. To attach a file you've already uploaded, go to **+** → **Choose from Files**. To use the same files across many conversations, add them to a [project](../personal/projects). If the administrator has turned on **Process internal material with internal models only**, requests with attachments use internal models only. [Privacy](../privacy)

## Files

**Files** in the left menu lists all the files in your account, on four tabs.

- **Uploaded files**: files you attached to conversations or uploaded to projects
- **Working documents**: all reports and slides (web reports, web slides, HWP, Word and PowerPoint)
- **Generated**: images and audio generated in conversations, and downloadable files such as code run results (CSV and so on). PDF, HWPX, DOCX or PPTX files exported from a report and image files of charts and diagrams aren't listed here. The documents are under **Working documents**, and charts and diagrams are under **Artifacts**.
- **Artifacts**: HTML pages, code files, charts and diagrams created in conversations. [Artifacts](../write/artifacts)

Each item shows its size, when it was uploaded, and the conversation or project it belongs to. Select a column heading (Name, Size, Uploaded) to sort by it, and select it again to reverse the order. On a phone, use the sort field and the arrow button above the list, and open `…` on an item to preview, download or delete it. To delete several items, select **Select** first. The sort order is kept when you refresh. You can search for files by name, download them, and delete one file or a selection. Deleting a project file also removes it from the project.

To use the same material in a new chat, report or slides, attach the file from **+** → **Choose from Files** in the composer. The file isn't uploaded again, so there's no wait.

### Working documents

Use the **Working documents** tab to find documents you were working on. Each document is one item, even if it has several versions, and the most recently edited document comes first.

- Each item shows the format (HWP document, Word document, PowerPoint document, Web report, Web slides), the number of versions (v3 and so on), when it was last edited, and the project and conversation it belongs to.
- Use the format chips to show one format, and search for documents by title. Select a column heading (**Title**, **Format**, **Versions**, **Last edited**) to sort by it, and select it again to reverse the order. On a phone, use the sort field and the arrow button.
- Select the title or **Open in the editor** to open the document next to its conversation, in the same editor you use from the chat. An HWP, Word or PowerPoint document without a conversation opens next to a new chat and becomes part of it. Web reports and web slides are converted to an HWP or PowerPoint file when you open them, and the same file opens after that.
- **Go to conversation** takes you to the conversation where the document was created.
- The **More** menu of a web report or web slides has **Start new from this** and **Attach to a new conversation**.
- **Download** saves the current version in its own format. HWP, Word and PowerPoint documents are saved as they are, web reports as Markdown (.md) and web slides as PowerPoint (.pptx). For other formats, use Download (export) on the document's screen.
- Use **Rename** to change the title. You can delete one document or a selection. Deleting a document also deletes its version history, but the conversation where it was created is kept.

A working document is the document itself, not a copy, so changes you make in the editor appear right away. If you open an HWP, Word or PowerPoint file from Files with **Edit**, a copy is created under Working documents, and the file you uploaded stays under **Uploaded files**.

When you delete a conversation, you can select **Also delete the conversations' files**. Otherwise, its files stay in Files. Project files aren't deleted when you delete a conversation.

## Tips for better accuracy {#improving-recognition-accuracy}

- Be specific about what you're looking for. "List only the remote work application steps from this file" works better than "Summarize this file".
- Attach files with many tables as Excel or CSV rather than PDF. They're read more accurately.
- You can open an attached HWP (.hwp, .hwpx), Word (.docx) or PowerPoint (.pptx) file in the editor in its original format. Select **Open as HWP**, **Open in Word editor** or **Open in PowerPoint editor** on the file chip. In Files, **Edit** opens a copy. To save a web report or web slides as an HWP, Word or PowerPoint file, use **Download** (export) on that screen.

## Scanned PDFs and photos of documents {#scanned-pdfs-and-document-photos}

If an administrator has connected text recognition (OCR), text in photos of documents and on PDF pages that have no text data is recognized on your organization's servers after you upload them.

- The file chip and the project and agent source lists show progress, such as **Recognizing text, page 3 of 10**. If you ask before it finishes, the answer uses only the pages recognized so far and says that it can't tell what's on the rest.
- The OCR engine reads first. Pages with uncertain results and pages with tables are read again by an internal model that can read images. Page images are never sent outside.
- If the two results have different text or numbers, the file shows **n pages to review**. Compare important values such as amounts and dates with the original.
- A photo with almost no text is treated as an image only.
- The administrator sets a limit on the number of pages recognized per document. Beyond that, the file shows **first n pages**.

## Attaching images

Images are sent only to internal models that support image recognition and never leave your organization, because the personal data check covers text only. **May switch to external** models can also read images, but a request with an image never switches to an external model, even during busy times. If you select any other model, the file is attached but the model can't see its content. Images from earlier requests aren't sent again, so attach the image again to ask more about it.

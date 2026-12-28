---
title: Writing reports
---

# Writing reports

On the home screen, select **Report** and enter the topic of your report. If you have source material, attach it from **+** → **Attach files or photos** in the composer. When you attach material, the report uses the figures in it instead of estimating them. The document is written in the language of your request. If you paste only an English memo, it's written in English. If you ask in Korean ("아래 메모로 회의록을 만들어줘"), it's written in Korean even if the material is in English. The reply after writing is in the same language as the document. If the agent has an output language set, that language is used. If a search server is connected, the web is searched before writing and sources are cited. Requests that mention Korean research trends or KCI also search for KCI, DBpia and RISS papers and show their authors, year, journal and DOI.

## Choosing the format and form

On the home screen and in any empty report conversation (new, started from a project or agent, or reopened from history), chips appear above the composer.

- **Format** chip: Select **HWP** (the default) or **Word**. The report is written as a file in that format and opens in the [HWP](hwp) or [Word](docx) editor next to the conversation. You can also name the format in your request, such as "in Word". **Start with a blank document** opens an empty file first. If you open `/new/report?format=hwp`, the format is already selected.
- **Form file**: Attach your organization's Word form (`.docx`, `.dotx`) to have the report written as a Word file on that form ([Word documents](docx#writing-on-a-form)). If the project or agent has **Default form files**, a **Project form** chip appears next to the format chip. Select ✕ to leave it out of this conversation only.
- The structure is selected automatically based on your request. The document format that matches the purpose you mention, such as "meeting minutes", "agenda" or "results report", is used, along with its questions before writing and checks afterwards.

## Step 1: Confirm the structure {#step-1-confirming-the-structure}

Before writing, KloudChat proposes a **structure**. If information is missing, a **Before we start** card with questions appears first. Answer them or select **Continue with what I have** to go on to the structure.

![Structure confirmation card](/img/guide/proposal-card.png)

- You can edit section titles, change their order, and add or delete sections. To restore the original structure, select **Revert to original proposal**.
- Under **Format** on the structure card, you can switch between HWP and Word. The change is applied when you select **Create as shown**.
- Select **Create as shown**, or **Generate with my edits** if you made changes, to start writing.
- If you type in the composer below the card, a new structure is proposed based on what you enter. You can approve the structure only with the buttons.
- If the topic needs diagrams or images, an **Add images?** card appears next, with the number of images and the estimated credits. Diagrams (flowcharts and structure diagrams) are drawn as shapes from a flow written by the text model, so they don't use image credits. Images are created by the image model.

## Step 2: Write {#step-2-writing}

Sections are written in order. If a section fails, it's marked as failed and the rest are still written. The finished report is saved as a file in the format you selected and opens in the editor next to the conversation.

Reports are written as official documents, with evidence and without exaggerated wording. Figures appear in the related sentences and tables, and aren't collected in a separate list at the end. Set the design for a whole project in its [design brief](../personal/projects.md#design-brief).

## Step 3: Revise {#step-3-revising}

You can revise a report in two ways.

- **Revise by request**: Enter a request in the composer, such as "Cut section 2 in half" or "Add one more section". [Revising by request](revise)
- **Edit directly**: Edit the report in the [HWP](hwp) or [Word](docx) editor next to the conversation.

## What you can specify in your request {#items-you-can-specify-in-your-request}

| Example input | What it does |
|---|---|
| "In four sections" | Sets the number of sections. The range is 3 to 12. |
| "Review report", "weekly report", "meeting minutes", "incident report" | Applies a structure that suits the document type. Only documents that call for a judgment include summary and recommendation sections. |
| "Results report", "bullet-style briefing", "comparison report", "meeting agenda" | Uses that document format's header fields and outline, asks for missing information before writing, and checks the format afterwards. |

## Web reports

Web reports under Files › **Working documents** open in the right panel. Edit them with the panel's **Edit** ribbon and the **Edit section** menu ([Artifact editor](editor)).

![A web report](/img/guide/report.png)

Change the appearance and accent color under **Edit** → **Layout → Appearance** and **Accent**. Under **Download** at the top of the panel, you can choose PDF, Word document (DOCX), Hangul document (HWPX), the Markdown source or print. If any items have unverified evidence, you're told before exporting. PDFs keep the selected appearance exactly, and DOCX files prioritize an easy-to-edit structure.

---
title: Projects
---

# Projects

A project is a workspace that brings files, instructions and conversations together. Use one to refer to the same files in several conversations, or to avoid entering the same rules every time.

![Projects screen](/img/guide/projects.png)

## Creating a project {#creating}

In the sidebar, go to **Projects** → New project, then enter a name, a description and **Project instructions**. After creating it, you can set the icon, **Default form files** and **Design brief** on the project's detail screen. The structure of reports and slides is selected automatically based on your request.

## Tabs

| Tab | Function |
|---|---|
| Work | Start new work in this project, and add existing conversations to the project or remove them. |
| Knowledge | Has **Sources** and **Notes**. Under Sources, you can add files, and add addresses as **Web sources**. A web source keeps the content as it was when you added it. You can see the number of tokens in each file and how much of the context it uses, view the recognized content, download the original and delete files. Files that aren't included in meaning-based search yet are marked **Not indexed**. Select **Index now** to index them again. For a few seconds after you delete a file, you can restore it with **Undo** at the bottom of the screen. Under Notes, keep answers and your own text, and turn them into sources. |
| Studio | Creates a study guide, FAQ, briefing, timeline, glossary, mind map, quiz or flashcards from the sources you select. See [Knowledge shelf](./knowledge-shelf.md). |
| Memory | What the AI refers to in every conversation of this project. Conclusions an agent saves while working are also kept here. |
| Skills | Skills you select with **Choose skills** appear first in this project's composer. |

## How knowledge is used {#how-knowledge-is-delivered}

Project knowledge is used automatically in every conversation in the project. If it fits within what the model can process, all of it is sent. If not, only the parts related to your question are sent. If even those are too long, only the list of files is sent. The processing steps of the answer show how much was used. In reports, it's cited with source numbers.

## Instructions

Enter rules that apply to every conversation, such as "answer in polite language" or "give English terms alongside". They take priority over personalization.

## Default form files

Under **Default form files**, next to the project details, upload a PowerPoint, Word, Hangul (HWPX) or Excel form, or choose one from Files. The form applies to PowerPoint files and to Word and HWP reports created in the project, and new sheets start from a copy of the Excel form. Excel forms can be `.xlsx` or `.xltx`. Files with macros (`.xlsm`) and old `.xls` files can't be used as forms, so save them in Excel as **Excel Workbook (*.xlsx)** and upload that. Old Hangul files (`.hwp`) can't be used either, so save them in Hangul with **Save As › Hangul standard document (*.hwpx)** and upload that. Forms are kept separately from project knowledge and aren't used as source material.

When you open a new report, slides or sheet conversation in this project, a **Project form** chip appears next to the format chip. Select ✕ to leave it out of that conversation only. A form attached to the conversation takes priority.

## Design brief

In the **Design brief**, describe how the project's reports and slides should look: colors, fonts, table style and how much goes on a page. For example: "Navy as the only accent color. Serif body, sans-serif headings. Shade only the header row of tables, no vertical lines." What's recognized from it appears below the field as **Detected settings** chips. If there's a form file, the brief applies only to what the form doesn't define.

## Deleting a project

Deleting a project deletes its instructions, knowledge files, notes and Studio items. Its conversations are removed from the project but kept, and so are artifacts, including Studio documents saved as artifacts. Memories scoped to the project stay in the list as **Deleted project · not used** and aren't used in answers. To keep using one, open it and change its scope.

## Project knowledge and conversation attachments {#comparison-with-conversation-attachments}

| Item | Conversation attachment | Project knowledge |
|---|---|---|
| Scope | That conversation | Every conversation in the project |
| Retention | Until the conversation is deleted | Until the file is deleted |
| Share link | Visible only where an answer quotes it | Not visible |

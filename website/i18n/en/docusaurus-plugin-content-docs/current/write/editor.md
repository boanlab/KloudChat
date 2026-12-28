---
title: Artifact editor
---

# Artifact editor

You can edit web reports and web slides directly in the right panel. The top of both panels has the title, version number (v), a **Not saved** indicator, **Save**, **Download**, a share icon, a ⋯ menu, and width and close buttons. On a narrow screen, sharing moves to the ⋯ menu. On a phone, the panel is read-only, so ask for changes in the conversation ([Revising by request](revise)).

HWP, Word and PowerPoint artifacts open in their own editors , not this one. For details, see [HWP documents](hwp), [Word documents](docx) and [PowerPoint documents](pptx).

## Report panel

Use the **Web view** and **Page view** (actual A4 pages) buttons at the top to switch views. **Review** opens and closes the evidence panel, and **Edit** opens the editing ribbon.

### Editing while reading

- The **Edit section** menu next to a section title lets you add a section before or after, duplicate the section, move it up or down, delete it, **Rewrite this section only**, or **Review** it (a fact check of the section's claims against the evidence). You can't delete the last remaining section. In **Rewrite this section only**, enter what to change, or leave it empty to rewrite the section from scratch.
- When you select a sentence in the body, **Edit this part** appears. It quotes the part you selected so you can describe the change you want.
- The ⋯ menu: **Outline** (progress per section), **Edit source**, **Version history**.

### Editing ribbon

**Edit** opens the **Home · Insert · Layout · Review · View** tabs. Type directly on the page and save with `Ctrl+S` (or **Save**).

| Tab | Features |
|---|---|
| Home | Undo and redo; bold, italic, strikethrough, code, link; bullet, numbered and task lists; indent and outdent; quotation; styles (body, section heading, subheading, small heading); find and replace; **Markdown source** (edit the whole document as Markdown) |
| Insert | Table (add and delete rows and columns), image file, diagram (mermaid), code block, citation number, insert blank, divider, page break, **Generated images** |
| Layout | **Appearance** (editorial, magazine, minimal), **Accent**, **Page setup** (header, footer, page numbers, margins) |
| Review | **Document checks**, **Evidence** (the source panel), **Stage**, **Versions**, review notes (a note on the selected sentence) |
| View | **Outline**, **Markdown source** |

- **Generated images**: Choose the section for the image, then create a new image or select an existing one. The image becomes part of the file, so it's included when you print and share. If the image feature is turned off, you can't create new ones.
- Set the design for a whole project in its [design brief](../personal/projects.md#design-brief).

### Download

Under **Download**, you can choose PDF, Word document (DOCX), Hangul document (HWPX) or the Markdown source. **Print** is in the same menu. If any items have unverified evidence, the menu shows **Evidence to check before exporting**.

## Slides panel

The slide list is on the left, the selected slide in the middle with its speaker notes below, and a toolbar on top.

### Toolbar

Undo and redo, zoom, **Layout**, **Image**, **Table**, **Chart**, font, font size, bold, italic, underline, text color, clear formatting, **Appearance** and **Present**.

- **Layout**: Choose a layout for the slide from the basic layouts and the patterns for specific purposes (grids and cards, lists, flow and steps, comparison and analysis, figures and charts, one sentence). Content that doesn't fit the new layout isn't deleted. It's kept, and you can bring it back with **Move to a new slide**.
- **Image**: Use **Upload image** (PNG, JPG, GIF or WebP, up to 5 MB), or **Add image** and **Replace image** with an image model. You can show the whole image or fill the area, set the size (small, medium, large), place it on the left or right, and remove it. To replace an automatically generated diagram with an image made by an image model, use **Replace diagram with image**.
- **Appearance**: Choose from editorial, minimal, poster, split, dark, slate, warm, pastel, forest, paper and mono. You can change the accent color, set a different accent for the selected slide only, or **Reset this slide's formatting**. **Format multiple slides** changes the accent color and font size (80 to 120%) of several slides at once.
- Click text on a slide to edit it. Use the text box below the slide to edit all its content at once. The first line is the title, each following line is an item, and a line split by `|` is a table row. For table, figure and card slides, edit the rows and columns in the data area. For chart slides, you can change the type (bar or line), unit and series.
- Drag slides in the list to reorder them. Use the slide menu to add a slide before or after, duplicate, move or delete it. Save with `Ctrl+S`.

### Review and the ⋯ menu

**Review** (in the ⋯ menu or the toolbar) opens the review pane. It shows how many slides **to check** and how many **may be cut off**, along with automatic checks, review requests, stages, versions and **Review notes** for each slide. The ⋯ menu also has **Present**, **Regenerate this slide**, **Fact-check this slide** and **Version history**.

### Download

Under **Download**, you can choose PowerPoint (PPTX), PDF (for presenting) or text (with notes). The menu shows the number of slides that may be cut off, slides that need an evidence check, and unresolved review notes. **Present** starts [presentation mode](slides#web-slides).

## Review

| Feature | Description |
|---|---|
| Automatic checks | Checks the document without calling a model. If there are items that must be fixed (P0: empty content, unwritten blocks, placeholders, unrendered Markdown, Chinese characters mixed into Korean sentences, figures without evidence, arithmetic errors, plans or instructions left in place of the text), it shows **{n} to fix**. If there are only items worth checking (P1: filler phrases, sentences that start with an emoji, repeated lines, too many lines on a slide, items longer than two lines), it shows **{n} to check**. Each item has a **Fix** button. If there's more than one, you can use **Fix all**. |
| Request review | Calls the model once to read the document and give a score out of 10 with up to six comments. The score is for reference and doesn't restrict exporting. Arithmetic isn't reviewed. |
| Fact check | Checks claims against the evidence. Use **Review** in the section menu for reports and **Fact-check this slide** for slides. Results without a source URL are marked **Needs review**. Opinions and definitions aren't checked. |
| Evidence panel (report) | Shows the source list, citation checks, citation styles (APA, MLA, Chicago, IEEE) and the research log (search terms, used, excluded). You can also add sources yourself and delete unused ones. |
| Review notes | In a report, select a sentence to leave a note. In slides, add notes to each slide. You can **Mark as resolved** or reopen a note. The number of unresolved notes is shown. |

## Versions and conflicts {#version-management-and-conflict-handling}

The previous version is kept each time you save, rewrite or restore. Under **Version history** in the ⋯ menu (for reports, **Review → Versions** on the ribbon), you can see the content and changes of earlier versions and restore them.

If the document was already saved somewhere else, your edits aren't saved and you see a notice. Select **Download my edits** to keep them as a file, or **Load latest version**.

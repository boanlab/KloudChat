---
title: Revising by request
---

# Revising by request

Enter what you want to change in the composer of the conversation with the finished report or slides. KloudChat analyzes your request and decides which part to change and how. For sentence-level edits or reordering slides, it's faster to use the editor: [HWP](hwp), [Word](docx) or [PowerPoint](pptx), or the [Artifact editor](editor) for web documents.

| Example request | What happens |
|---|---|
| "Cut section 2 in half", "add a schedule table to the conclusion" | Rewrites only that part. The rest is kept. |
| "Drop the table in section 2 and put a 3-line summary at the top" | Rewrites only the sections each request refers to. The summary is added at the top of the first section as a 「핵심」 (key points) box with exactly the number of lines you asked for, without repeating the title or author. |
| "Remove table 2 and figure 1" | Removes only the numbered tables and figures you name, without rewriting the rest. Sentences that mention them are cleaned up, and later table and figure numbers, including references in the text, are updated. If the same request also rewrites that section, no new table or figure is added in their place. If a number isn't in the document, you're told it wasn't found. In English documents, tables and figures are numbered "Table 2" and "Figure 1", and references in the text are in English too ("See Table 2 for …"). |
| "Make the whole thing more concise", "change the tone to polite form" | Rewrites every part. |
| "Extend it to 20 slides", "add 3 slides", "merge 2 and 3", "change the order" | Creates a new structure using the current document as the source, and writes it right away without questions or approval. Parts that stay keep their existing titles and content. |
| Questions about the document or conversation, such as "how many slides did I ask for?" or "where does the figure on slide 4 come from?" | Answers using only the document and the conversation so far. The document isn't changed. |
| "Write it again", "start over", "with a different topic" | Keeps the existing document and writes a new one. |

When the revision is finished, you see what was done for each request (for example, "Removed table 2 from section 2. Added a 3-line summary at the top. Revised section 1."), and the editor updates right away. Requests that couldn't be found or applied are listed separately. If you ask in English, the reply is in English. The previous text is saved as a version each time you revise.

## Specific requests {#how-particular-requests-are-handled}

- **Removing images and charts**: "Remove the image" also removes automatically drawn diagrams and tells you what was removed from which slide. If there's no image to remove, you're told that nothing changed. If there are only charts, you see which slides have them and are asked what to remove. "Remove the chart on slide 4" removes the chart and keeps its figures as bullets.
- **Changing only the form of a slide**: "Make slide 4 a numbered list" or "make slide 3 a table" keeps the slide's items, figures and title and changes only how they're presented. If the content can't be split into a table, the slide isn't changed and you're told so.
- **Merging and splitting items**: "Merge the items on slide 2 into one" or "split the items on slide 3 in two" changes only that slide without recreating the rest. If the slide has a chart, the chart is kept and only the items next to it change.
- **Shortening**: If you specify a number of sentences ("cut section 2 to two sentences"), the result is checked for the sentence count and for the section's figures and names, and rewritten once if needed. If it still doesn't match, the original section is kept and you're told how many sentences it has. You're also told about any figures, dates, boxes, tables or charts that were lost. Dates that weren't in the section are never added.
- **While a card is open**: Even if a question card or proposed structure is open, questions about the document and edits that name a slide number ("make slide 3 a numbered list") are handled as separate requests. They aren't treated as answers to the card, and the card stays open. Requests that change the structure ("go ahead without slide 4") are treated as feedback on the proposal.

Partial revisions also refer back to your original request and attachments. To use new material, attach it when you ask for the revision.

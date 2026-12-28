---
title: Sheets
---

# Sheets

Create and edit tables and calculations as an Excel file (`.xlsx`). A sheet editor opens next to the conversation, and the table you ask for appears right away. You can also edit the same file yourself in the editor.

If the administrator has turned it on, **Sheet** appears among the screen chips on the home screen.

## Getting started

- On the home screen, select **Sheet** and describe the table you want, such as "Make a monthly sales table with a total row and a month-over-month change column as formulas".
- To start without a prompt, select **Start with a blank sheet**. A conversation starts with a blank workbook open.
- To open an `.xlsx` file from a conversation or from Files in the editor, select **Open as sheet**.
- If you ask in Chat for something "as an Excel file", "as xlsx" or "as a spreadsheet", it's also written in this conversation's sheet. The screen doesn't change, and the sheet opens in the side panel.
- `.xls` files (Excel 97–2003 format) can't be opened, and macros in macro-enabled files aren't supported. Save the file as `.xlsx` in Excel, then upload it.

## Writing and editing by chat

- A complete workbook is written at once, with sheet names, headers, rows, formulas, number formats (`#,##0`, `0.0%`, dates), column widths and merged cells. The first row is a bold, frozen header.
- **Calculated values are entered as formulas.** Values that depend on other cells, such as totals, differences, ratios, or price × quantity, are written as formulas (`=SUM(B2:B9)`) instead of numbers. When you edit a cell, the results update too.
- The totals and ratios in the answer are calculated from the formulas and saved in the file. Automatic calculation supports arithmetic, comparisons, cell and range references (including other sheets) and SUM, AVERAGE, MIN, MAX, COUNT, COUNTA, IF, IFERROR, ROUND, ROUNDUP, ROUNDDOWN, ABS, INT, MOD, SQRT, POWER, AND, OR, NOT, SUMIF, COUNTIF, SUMPRODUCT, CONCAT, LEN, ISNUMBER, ISTEXT, ISBLANK and ISERROR. Formulas that use other functions are kept as they are and calculated when you open the file in Excel or the editor.
- **Numbers that aren't in the source are never made up.** Unknown values are left as bracketed blanks in the cell, such as `[매출액]` (sales), and the answer tells you what's missing.
- With requests such as "insert a row above row 5", "delete column C", "add another sheet" or "format column B with thousands separators", you can fill in cells and ranges, change formats and column widths, merge cells, insert and delete rows and columns, and add, rename and delete sheets. When you insert or delete rows or columns, the cells below and to the right and the references in formulas move too.
- If you ask "put this attached CSV or Excel file in a sheet", the cells are copied as they are. Numbers aren't rounded, units aren't changed and empty cells stay empty. Large tables are copied directly from the file, not retyped by the model. For tables mixed with titles, totals and notes, use the **Spreadsheet cleanup** skill first ([Working with skills](../chat/skill-recipes)).
- On request, an Excel chart (bar, line or stacked bar) is added next to the table. The editor doesn't show charts, but they're in the file and you can see them in Excel.
- Formulas that call other files or addresses or run something (`WEBSERVICE`, `HYPERLINK`, references to other workbooks and so on) can't be used.
- While the sheet is being edited, the editor is locked. When it's done, the new version opens automatically. If one request includes several changes, either all or none of them are applied.
- Cells you filled in yourself aren't deleted or overwritten unless you ask.

## Editing and saving it yourself {#editing-by-hand-and-saving}

- Select a cell to edit its value or formula. Use the toolbar at the top for formatting, inserting and deleting rows and columns, adding and renaming sheets, column widths and merging cells.
- When you edit in the editor, **Not saved** appears at the top. Select **Save** or press Ctrl+S to save a new version. Only the cells you changed are written to the file, so charts, images, pivot tables and conditional formatting that the editor doesn't show are kept.
- If you send a message with unsaved edits, you first choose **Save and send**, **Send without saving** or **Cancel**. Edits by chat always start from the saved file.
- If another version was saved in the meantime, your edits aren't saved and you see a notice. Select **Download my edits** to keep them as a file, or **Load latest version**.
- You can view and restore earlier versions under ⋯ → **Version history**, or ask in Chat, "undo what you just changed".

## Sharing

Use the share icon at the top to share only this sheet with a link. Sharing a conversation also shares its sheet. Recipients see a read-only table with a tab for each sheet, and can get the `.xlsx` file with **Download**. The table shows the calculated values of formulas, and the downloaded file keeps the formulas. The table shows the first 500 rows and 60 columns, so download larger sheets to see everything. The sharing scopes are the same as for other artifacts ([Sharing](share)).

## Starting from an Excel form

If you add an Excel form (`.xlsx`, `.xltx`) to the **Default form files** of a project or agent, new sheets start from a copy of it. Sheets, formatting, number formats, column widths, formulas, defined names and merged cells are kept, and only the cells are filled in. Example values in the form (numbers, dates, "※ 작성요령" guidance, "홍길동") are cleared so they aren't mistaken for facts, and values that aren't in the source are left as blanks such as `[매출액]` (sales). Row numbers, year headings and rates that a formula refers to are part of the form's structure and are kept. A new conversation on the Sheet screen shows a **Project form** chip (**Agent form** if the form belongs to the agent). Select ✕ to leave it out of that conversation only. The agent's form takes priority over the project's. An `.xlsx` file attached to a conversation is also marked **Form** or **Sources** on its chip, like Word and PowerPoint files. Files with empty input cells or guidance text, and `.xltx` files, are treated as forms, and tables with many numbers as source material. You can change this on the chip. The card of a sheet created from a form shows **Form applied**. **Start with a blank sheet** opens a blank workbook without the form, like the blank document button for reports and slides.

## Downloads and limits {#download-and-limits}

- Select **Download** → **Excel file** to save what's in the editor as an `.xlsx` file.
- A new workbook can have up to 50,000 cells, and one edit can change up to 20,000. Add larger tables in parts.
- Editing existing charts, and creating or editing pivot tables, conditional formatting and macros, isn't supported. If you ask for one of these, the answer tells you so.
- On a phone, you can only read and download the sheet. Edit and save it on a wider screen.

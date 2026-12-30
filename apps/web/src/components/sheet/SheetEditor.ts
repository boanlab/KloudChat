/** Univer grid showing the server's model and reporting edits (`sheetData.diffWorkbook`); community packages only, CSP-safe. */
import { UniverSheetsCorePreset } from '@univerjs/preset-sheets-core'
import SheetsEnUS from '@univerjs/preset-sheets-core/locales/en-US'
import SheetsKoKR from '@univerjs/preset-sheets-core/locales/ko-KR'
import '@univerjs/preset-sheets-core/lib/index.css'
import { createUniver, IContextService, LocaleType } from '@univerjs/presets'
import type { SheetModel, SheetOp } from '@/lib/api'
import {
  baselineFrom, baselineOf, diffWorkbook, readWorkbook, toWorkbookData,
  type BaseSheet, type Structure,
} from './sheetData'

type Api = ReturnType<typeof createUniver>['univerAPI']
type Workbook = NonNullable<ReturnType<Api['getActiveWorkbook']>>

export interface SheetEditorApi {
  show: (model: SheetModel) => Promise<void>
  /** Ops for what changed since the model was shown (or last committed). */
  changes: () => { ops: SheetOp[]; commit: () => void }
  setEditable: (editable: boolean) => void
  setDark: (dark: boolean) => void
  destroy: () => void
}

/** Grid mutations that are shape changes, and the grid's own name for the sheet they happen on. */
const SHAPE: Record<string, { kind: Structure['kind']; rows: boolean }> = {
  'sheet.mutation.insert-row': { kind: 'insertRows', rows: true },
  'sheet.mutation.remove-rows': { kind: 'deleteRows', rows: true },
  'sheet.mutation.insert-col': { kind: 'insertCols', rows: false },
  'sheet.mutation.remove-col': { kind: 'deleteCols', rows: false },
}
/** Protection is kept nowhere by the server's sheet model: offering 「다른 사람은 볼 수 없음」 would hide nothing. */
const NOT_OFFERED = Object.fromEntries([
  'sheet.contextMenu.permission',
  'sheet.command.add-range-protection-from-toolbar',
  'sheet.command.add-range-protection-from-context-menu',
  'sheet.command.set-range-protection-from-context-menu',
  'sheet.command.delete-range-protection-from-context-menu',
  'sheet.command.add-range-protection-from-sheet-bar',
  'sheet.command.delete-worksheet-protection-from-sheet-bar',
  'sheet.command.change-sheet-protection-from-sheet-bar',
  'sheet.command.view-sheet-permission-from-context-menu',
  'sheet.command.view-sheet-permission-from-sheet-bar',
].map((id) => [id, { hidden: true }]))
/** Mutations that are not an edit of the document (the view, the formula engine's results). */
const NOT_EDITS = /^(?:sheet\.mutation\.(?:set-worksheet-active|set-scroll|set-selections?|set-frozen|toggle-gridlines|set-gridlines-color|set-tab-color)|formula\.|sheet\.operation\.)/

export function mountSheetEditor(
  host: HTMLElement,
  options: {
    lang: 'ko' | 'en'
    editable: boolean
    dark: boolean
    /** An edit by the person (not the formula engine, not a load). */
    onEdit: () => void
    /** Fires once the grid has drawn (and again after each `show`). */
    onDrawn?: () => void
  },
): SheetEditorApi {
  const ko = options.lang !== 'en'
  const { univer, univerAPI } = createUniver({
    locale: ko ? LocaleType.KO_KR : LocaleType.EN_US,
    locales: { [ko ? LocaleType.KO_KR : LocaleType.EN_US]: ko ? SheetsKoKR : SheetsEnUS },
    presets: [UniverSheetsCorePreset({ container: host, disableAutoFocus: true, menu: NOT_OFFERED })],
  })
  // Typing over a selected cell needs the grid's own focus, which must not be taken from the chat
  // while a tool redraws the sheet: the grid has it from a click inside until one outside.
  const context = univer.__getInjector().get(IContextService)
  const focusFollows = (event: Event) => {
    const inside = event.target instanceof Element &&
      (host.contains(event.target) || !!event.target.closest('[id^="univer-popup-portal"]'))
    if (context.getContextValue('DISABLE_AUTO_FOCUS') === inside) {
      context.setContextValue('DISABLE_AUTO_FOCUS', !inside)
    }
  }
  document.addEventListener('pointerdown', focusFollows, true)
  const api = univerAPI as Api
  let baseline: BaseSheet[] = []
  let structure: Structure[] = []
  let loading = false
  let editable = options.editable

  const current = (): Workbook | null => api.getActiveWorkbook() ?? null

  const listen = (workbook: Workbook) =>
    workbook.onCommandExecuted((command) => {
      if (loading || !command.id.startsWith('sheet.')) return
      if (command.type !== 2 && command.type !== 0) return
      if (NOT_EDITS.test(command.id)) return
      // results of the formula engine, which may come long after a load
      if (command.params && 'sourceFormulaData' in command.params) return
      const shape = SHAPE[command.id]
      const params = command.params as
        | { subUnitId?: string; range?: { startRow: number; endRow: number; startColumn: number; endColumn: number } }
        | undefined
      if (shape && params?.range && params.subUnitId && command.type === 2) {
        const range = params.range
        structure.push({
          kind: shape.kind,
          sheet: params.subUnitId,
          at: shape.rows ? range.startRow : range.startColumn,
          count: shape.rows ? range.endRow - range.startRow + 1 : range.endColumn - range.startColumn + 1,
        })
      }
      // a command is followed by its mutations: counting the mutations alone, once each
      if (command.type === 2) options.onEdit()
    })

  let listener: { dispose: () => void } | null = null

  /** What the grid holds now. */
  const read = () => {
    const workbook = current()
    if (!workbook) return null
    const snapshot = workbook.save() as unknown as Record<string, unknown>
    const now = readWorkbook(snapshot, (id, rows, cols) => {
      const sheet = workbook.getSheetBySheetId(id)
      return sheet ? sheet.getRange(0, 0, rows, cols).getFormulas() : []
    })
    return now
  }

  const api2: SheetEditorApi = {
    async show(model) {
      loading = true
      try {
        const at = current()?.getActiveSheet().getSheetName()
        listener?.dispose()
        const old = current()
        if (old) api.disposeUnit(old.getId())
        const data = toWorkbookData(model, ko ? 'koKR' : 'enUS', model.title)
        const workbook = api.createWorkbook(data as never)
        baseline = baselineOf(model)
        structure = []
        const back = at ? workbook.getSheetByName(at) : null
        if (back) workbook.setActiveSheet(back)
        workbook.setEditable(editable)
        listener = listen(workbook)
        // the formula engine settles its first results before an edit counts
        await new Promise((resolve) => window.setTimeout(resolve, 400))
      } finally {
        loading = false
      }
      options.onDrawn?.()
    },
    changes() {
      const now = read()
      if (!now) return { ops: [], commit: () => undefined }
      const ops = diffWorkbook(baseline, structure, now)
      const sent = structure.length
      return {
        ops,
        commit: () => {
          baseline = baselineFrom(now)
          // shape changes made after the reading stay to be sent
          structure = structure.slice(sent)
        },
      }
    },
    setEditable(next) {
      editable = next
      current()?.setEditable(next)
      api.setUIVisible(api.Enum.BuiltInUIPart.TOOLBAR, next)
    },
    setDark(dark) {
      api.toggleDarkMode(dark)
    },
    destroy() {
      listener?.dispose()
      document.removeEventListener('pointerdown', focusFollows, true)
      univer.dispose()
    },
  }
  api.toggleDarkMode(options.dark)
  // the toolbar is the editing: a read-only view leaves only the grid and its sheet tabs
  api.setUIVisible(api.Enum.BuiltInUIPart.TOOLBAR, editable)
  return api2
}

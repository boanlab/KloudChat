import type { ReportOutput } from '@/types'

/** The file a new report is written as: anything but `docx` (a stored `web`, or none) reads as 한글. */
export function reportFile(output: ReportOutput | string | null | undefined): 'hwp' | 'docx' {
  return output === 'docx' ? 'docx' : 'hwp'
}

import type { ModelInfo, Session } from '@/types'

/** The model as a local-only conversation sees it: a `local/` model is strict-local there (no
 *  fallback to its OpenRouter twin), as the server's `models.local_only_view`. */
export function localOnlyView(model: ModelInfo): ModelInfo {
  if (model.dataBoundary !== 'hybrid') return model
  return { ...model, dataBoundary: 'self_hosted', strictLocal: true }
}

/** The model as this conversation runs it. */
export function sessionView(model: ModelInfo, session: Pick<Session, 'localOnly'> | null | undefined): ModelInfo
export function sessionView(model: ModelInfo | undefined, session: Pick<Session, 'localOnly'> | null | undefined): ModelInfo | undefined
export function sessionView(model: ModelInfo | undefined, session: Pick<Session, 'localOnly'> | null | undefined) {
  return model && session?.localOnly ? localOnlyView(model) : model
}

/** Whether a model can run inside the deployment (`local/`). */
export function selfHosted(model: ModelInfo | undefined): boolean {
  return model?.dataBoundary === 'self_hosted' || model?.dataBoundary === 'hybrid'
}

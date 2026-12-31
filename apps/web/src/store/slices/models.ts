import { modelsApi } from '@/lib/api'
import { accountPicks, initialModelByKind, reconcileDefaults, rememberOnAccount } from '@/store/models'
import type { State, StoreSet } from '@/store/state'

export const modelsSlice = (set: StoreSet) => ({
  models: [],
  modelsLoading: false,
  modelsSettled: false,
  litellmAvailable: true,
  strictImageDefault: '',
  loadModels: async () => {
    set({ modelsLoading: true })
    try {
      const {
        models: live,
        litellmAvailable,
        defaultChatModel,
        defaultModelByKind,
        strictImageDefault,
      } = await modelsApi.list()
      set((s) => ({
        models: live,
        litellmAvailable,
        strictImageDefault: strictImageDefault ?? '',
        modelsLoading: false,
        modelsSettled: true,
        modelByKind: reconcileDefaults(
          s.modelByKind,
          live,
          defaultChatModel,
          defaultModelByKind,
          s.user?.preferences.modelByKind,
        ),
      }))
    } catch {
      // Keep what is loaded. `litellmAvailable` describes the list, not this request.
      set((s) => ({
        modelsLoading: false,
        modelsSettled: true,
        litellmAvailable: s.models.length > 0 ? s.litellmAvailable : false,
      }))
    }
  },
  modelByKind: initialModelByKind,
  setModel: (kind, id) =>
    set((s) => {
      const next = { ...s.modelByKind, [kind]: id }
      // Only picks are remembered: a surface left on its default keeps following the admin's.
      const picks = { ...accountPicks(s.user?.preferences.modelByKind), [kind]: id }
      // The pick follows the account, so the next browser opens on it too.
      if (s.user) rememberOnAccount({ modelByKind: picks })
      return {
        modelByKind: next,
        ...(s.user
          ? { user: { ...s.user, preferences: { ...s.user.preferences, modelByKind: picks } } }
          : {}),
      }
    }),
}) satisfies Partial<State>

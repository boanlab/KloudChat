import { connectorsApi, errorMessage } from '@/lib/api'
import { touchWorkspace } from '@/store/loads'
import { toConnector } from '@/store/rows'
import { tr } from '@/store/state'
import type { State, StoreGet, StoreSet } from '@/store/state'

export const connectorsSlice = (set: StoreSet, get: StoreGet) => ({
  connectorStore: [],
  connectors: [],
  updateConnectorEnv: async (id, env) => {
    touchWorkspace()
    // A refused save throws to the form: syncing would only test the old values.
    const row = await connectorsApi.update(id, { env })
    set((s) => ({ connectors: s.connectors.map((c) => (c.id === id ? toConnector(row) : c)) }))
    await get().syncConnector(id)
  },
  toggleConnector: async (id) => {
    touchWorkspace()
    const enabled = !get().connectors.find((c) => c.id === id)?.enabled
    set((s) => ({ connectors: s.connectors.map((c) => (c.id === id ? { ...c, enabled } : c)) }))
    try {
      const row = await connectorsApi.update(id, { enabled })
      set((s) => ({ connectors: s.connectors.map((c) => (c.id === id ? toConnector(row) : c)) }))
    } catch (err) {
      set((s) => ({
        connectors: s.connectors.map((c) => (c.id === id ? { ...c, enabled: !enabled } : c)),
        notice: errorMessage(err, enabled ? tr('서비스를 켜지 못했습니다. 잠시 뒤 다시 시도하세요.') : tr('서비스를 끄지 못했습니다. 잠시 뒤 다시 시도하세요.')),
      }))
    }
  },
  toggleConnectorTool: async (id, tool) => {
    touchWorkspace()
    const current = get()
      .connectors.find((c) => c.id === id)
      ?.tools.find((t) => t.name === tool)
    try {
      const row = await connectorsApi.toggleTool(id, tool, !current?.enabled)
      set((s) => ({ connectors: s.connectors.map((c) => (c.id === id ? toConnector(row) : c)) }))
    } catch (err) {
      set({ notice: errorMessage(err, tr('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')) })
    }
  },
  installConnector: async (id, env) => {
    touchWorkspace()
    const row = await connectorsApi.install(id, env)
    set((s) => ({
      connectors: [toConnector(row), ...s.connectors.filter((c) => c.id !== row.id)],
      connectorStore: s.connectorStore.map((e) =>
        e.id === id ? { ...e, installed: true } : e,
      ),
    }))
  },
  patchConnector: async (id, patch) => {
    touchWorkspace()
    const row = await connectorsApi.update(id, patch)
    set((s) => ({ connectors: s.connectors.map((c) => (c.id === id ? toConnector(row) : c)) }))
  },
  uninstallConnector: async (id) => {
    touchWorkspace()
    const origin = get().connectors.find((c) => c.id === id)?.originId
    set((s) => ({
      connectors: s.connectors.filter((c) => c.id !== id),
      connectorStore: s.connectorStore.map((e) =>
        e.id === origin ? { ...e, installed: false } : e,
      ),
    }))
    try {
      await connectorsApi.uninstall(id)
    } catch (err) {
      // The row comes back; the screen says why (a shared server others use stays).
      await get().loadWorkspace()
      throw err
    }
  },
  syncConnector: async (id) => {
    touchWorkspace()
    const row = await connectorsApi.sync(id).catch(() => null)
    if (row) set((s) => ({ connectors: s.connectors.map((c) => (c.id === id ? toConnector(row) : c)) }))
  },
  addCustomConnector: async (c) => {
    touchWorkspace()
    const row = await connectorsApi.addCustom({
      name: c.name,
      transport: c.transport,
      endpoint: c.endpoint,
      auth: c.auth,
      env: c.env,
      description: '직접 등록한 MCP 서버',
    })
    set((s) => ({ connectors: [toConnector(row), ...s.connectors] }))
  },
}) satisfies Partial<State>

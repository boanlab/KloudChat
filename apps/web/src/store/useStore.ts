/** The one application store; each slice holds one area's state and actions. */
import { create } from 'zustand'
import { setSessionRenewer } from '@/lib/api'
import { withAccountPicks } from '@/lib/modelPicks'
import { renewSession, watchSignIn } from '@/store/signIn'
import { accountSlice } from '@/store/slices/account'
import { adminSlice } from '@/store/slices/admin'
import { agentsSlice } from '@/store/slices/agents'
import { artifactsSlice } from '@/store/slices/artifacts'
import { connectorsSlice } from '@/store/slices/connectors'
import { conversationsSlice } from '@/store/slices/conversations'
import { mediaSlice } from '@/store/slices/media'
import { memoriesSlice } from '@/store/slices/memories'
import { modelsSlice } from '@/store/slices/models'
import { projectsSlice } from '@/store/slices/projects'
import { screenSlice } from '@/store/slices/screen'
import { skillsSlice } from '@/store/slices/skills'
import { turnsSlice } from '@/store/slices/turns'
import { workspaceSlice } from '@/store/slices/workspace'
import type { State } from '@/store/state'

export const useStore = create<State>((set, get) => ({
  ...accountSlice(set, get),
  ...adminSlice(set, get),
  ...agentsSlice(set, get),
  ...artifactsSlice(set, get),
  ...connectorsSlice(set, get),
  ...conversationsSlice(set, get),
  ...mediaSlice(set, get),
  ...memoriesSlice(set, get),
  ...modelsSlice(set),
  ...projectsSlice(set, get),
  ...screenSlice(set, get),
  ...skillsSlice(set, get),
  ...turnsSlice(set, get),
  ...workspaceSlice(set, get),
}))

useStore.subscribe((s, prev) => {
  const picks = s.user?.preferences.modelByKind
  if (picks === prev.user?.preferences.modelByKind && s.models === prev.models) return
  const next = withAccountPicks(s.modelByKind, s.models, picks)
  if (next !== s.modelByKind) useStore.setState({ modelByKind: next })
})

setSessionRenewer(() => renewSession(useStore.setState, useStore.getState))
if (typeof window !== 'undefined') watchSignIn(useStore.setState, useStore.getState)

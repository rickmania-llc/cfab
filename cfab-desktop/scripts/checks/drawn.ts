import Module, { createRequire } from 'node:module'
import type React from 'react'
import { createElement, type FunctionComponent } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import type { SessionInfo } from '../../src/shared/ipc'

type Loader = (request: string, parent: unknown, isMain: boolean) => unknown

const load = createRequire(import.meta.url)
const EMPTY = (): unknown => new Proxy(function empty() {}, {
  get: (_, name) => (name === '__esModule' ? true : name === Symbol.toPrimitive ? () => '' : EMPTY()), apply: () => EMPTY(), construct: () => EMPTY() as object
})

const events = { on: () => () => {} }
const storage = { getItem: () => null, setItem: () => {}, removeItem: () => {} }
const element = { getContext: () => null, style: {}, setAttribute: () => {}, appendChild: () => {}, classList: { add: () => {}, remove: () => {}, toggle: () => {} }, dataset: {} }

/** Gives *act* a made-up window and a way to load files of the renderer, without style sheets and the editor. */
export function withRenderer<Answer>(act: (load: <Exports>(path: string) => Exports) => Answer): Answer {
  const loader = Module as unknown as { _load: Loader }
  const before = loader._load
  const react = load('react') as typeof React
  const { useSyncExternalStore } = react
  // Without a page a store would show what it began with, and one without such a state could not be drawn.
  Object.assign(react, { useSyncExternalStore: (subscribe: () => () => void, get: () => unknown) => useSyncExternalStore(subscribe, get, get) })
  Object.assign(globalThis, {
    React: react,
    window: {
      cfab: { events, home: '/h', sessions: { list: async () => [] } }, localStorage: storage,
      matchMedia: () => ({ matches: false, addEventListener: () => {} }), addEventListener: () => {}, removeEventListener: () => {}, setTimeout, clearTimeout
    },
    document: { createElement: () => element, documentElement: element, body: element, addEventListener: () => {}, visibilityState: 'visible' }
  })
  loader._load = (request, parent, isMain) => (/\.css$|^monaco-editor|\?worker$|^@monaco/.test(request) ? EMPTY() : before.call(Module, request, parent, isMain))
  try {
    return act(<Exports>(path: string) => load(path.startsWith('.') ? path : `../../src/renderer/${path}`) as Exports)
  } finally {
    loader._load = before
    Object.assign(react, { useSyncExternalStore })
    Reflect.deleteProperty(globalThis, 'React')
    Reflect.deleteProperty(globalThis, 'window')
    Reflect.deleteProperty(globalThis, 'document')
  }
}

/** The picture of one component as text. *inside* stands around it. */
export function drawn(path: string, name: string, props: Record<string, unknown>, options: { bots?: readonly SessionInfo[]; inside?: 'graph' } = {}): string {
  return withRenderer((loadFile) => {
    const component = loadFile<Record<string, FunctionComponent<Record<string, unknown>>>>(path)[name]
    const { useBotsStore } = loadFile<{ useBotsStore: { setState: (state: object) => void } }>('bots/botsStore')
    useBotsStore.setState({ sessions: options.bots ?? [], isLoading: false })
    const picture = createElement(component, props)
    const { ReactFlowProvider } = load('@xyflow/react') as typeof import('@xyflow/react')
    return renderToStaticMarkup(options.inside === 'graph' ? createElement(ReactFlowProvider, null, picture) : picture)
  })
}

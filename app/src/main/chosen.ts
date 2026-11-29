// The files the creator picked in the app's file dialog this session. Only these may join a video:
// the engine refuses any other new path, so a page could not slip a file of its own choosing in.
import type { Described, EditOp } from '../shared/types'

export function createChosen(): { add(path: string): void; list(): string[] } {
  const paths = new Set<string>()
  return { add: (path) => void paths.add(path), list: () => [...paths] }
}

/** The files a video already holds, as the engine read them from it: these may be sent again with a change. */
export function materialPaths(described: Described): string[] {
  const paths = described.material?.paths
  return paths ? [...paths.footage, ...paths.assets, ...paths.music, ...paths.looks] : []
}

/** The path, when it may be checked for talking: only a file the creator picked or a video holds. */
export function checkable(path: string, picked: string[]): string {
  if (!picked.includes(path)) throw new Error(`${path} was not picked in Frameflow`)
  return path
}

/** The file paths a change names. */
export function pathsIn(op: EditOp): string[] {
  if (op.op === 'picture') return [op.path]
  if (op.op === 'add' && op.scene.kind === 'file') return [op.scene.path]
  if (op.op === 'over') return (op.broll ?? []).map((b) => b.path)
  return []
}

// @vitest-environment node
import { expect, it } from 'vitest'
import type { Described } from '../shared/types'
import { checkable, createChosen, materialPaths, pathsIn } from './chosen'

it("a described video's own files may be sent again, and a video without material has none", () => {
  const material = {
    footage: ['talk.mp4'],
    assets: ['shot.png'],
    music: [],
    looks: ['warm.cube'],
    script: false,
    paths: {
      footage: ['C:/me/talk.mp4'],
      assets: ['C:/me/shot.png'],
      music: [],
      looks: ['C:/me/warm.cube']
    },
    gone: []
  }
  expect(materialPaths({ title: 'v', scenes: [], material } as Described)).toEqual([
    'C:/me/talk.mp4',
    'C:/me/shot.png',
    'C:/me/warm.cube'
  ])
  expect(materialPaths({ title: 'v', scenes: [] } as Described)).toEqual([])
})

it('only a file the creator picked, or a video already holds, is checked for talking', () => {
  expect(checkable('C:/me/talk.mp4', ['C:/me/talk.mp4'])).toBe('C:/me/talk.mp4')
  expect(() => checkable('C:/Windows/secret.mp4', ['C:/me/talk.mp4'])).toThrow('was not picked')
})

it('pathsIn names a picture, a file added and each B-roll, and nothing else', () => {
  expect(pathsIn({ op: 'picture', number: 2, path: 'C:/me/shot.png' })).toEqual(['C:/me/shot.png'])
  expect(pathsIn({ op: 'add', after: 1, scene: { kind: 'file', path: 'C:/me/walk.mp4' } })).toEqual(
    ['C:/me/walk.mp4']
  )
  expect(pathsIn({ op: 'add', after: 1, scene: { kind: 'title', text: 'Hook' } })).toEqual([])
  expect(
    pathsIn({
      op: 'over',
      number: 1,
      broll: [{ path: 'C:/me/a.mp4' }, { path: 'C:/me/b.png', when: 'there' }]
    })
  ).toEqual(['C:/me/a.mp4', 'C:/me/b.png'])
  expect(pathsIn({ op: 'over', number: 1, caption: 'Hi' })).toEqual([])
  expect(pathsIn({ op: 'delete', number: 1 })).toEqual([])
})

it('a chosen path is listed once however often it is picked', () => {
  const chosen = createChosen()
  chosen.add('C:/me/shot.png')
  chosen.add('C:/me/shot.png')
  chosen.add('C:/me/walk.mp4')
  expect(chosen.list()).toEqual(['C:/me/shot.png', 'C:/me/walk.mp4'])
})

// The prompt step's "02 Your material": the files a video is made from, under the name of their kind. Each
// is taken out with ×, and a video moves between Recording and Pictures or clips with ⇄. A file entering
// Recording is checked for talking by the local speech model, which spends no tokens.
import { ArrowLeftRight, Plus, X } from 'lucide-react'
import { useId, useState } from 'react'
import { Button } from '@/components/ui/button'
import type { Described, Speech } from '@shared/types'
import { say } from '../shell/say'
import { Label } from './PlanView'
import type { Start } from './thinking'

type Kind = 'footage' | 'assets' | 'music' | 'script' | 'looks'
const KINDS: [Kind, string][] = [
  ['footage', 'Recording'],
  ['assets', 'Pictures or clips'],
  ['music', 'Music'],
  ['script', 'Script'],
  ['looks', 'Look']
]
const VIDEO = /\.(mp4|mov|webm|mkv)$/i // what may move between Recording and Pictures or clips
const KEPT_SCRIPT = 'Script' // after a restart the script is kept as text, with no file name
const CONTROL = 'rounded-md text-quiet hover:bg-transparent hover:text-ink'

const named = (path: string): string => path.split(/[\\/]/).pop() ?? path

// What the speech model heard in each file entering Recording: each is checked once in this run of the
// app. Kept per engine, as the thinking jobs are, so a test's engine starts with none.
const heard = new WeakMap<object, Map<string, Promise<Speech>>>()

interface Props {
  /** Before the storyboard is written; after it, the material is shown as the video was made from it. */
  editable: boolean
  /** What the plan is asked from. */
  asked: Start
  setAsked: React.Dispatch<React.SetStateAction<Start>>
  /** What the video was prepared from, as the engine read it. */
  material?: Described['material']
}

export function MaterialList({ editable, asked, setAsked, material }: Props): React.JSX.Element {
  const id = useId()
  const [speech, setSpeech] = useState<Record<string, Speech | 'listening'>>({})
  const [fetching, setFetching] = useState(false)
  const gone = material?.gone ?? []
  // Before the video is read there is no material yet: what the plan was asked from is shown.
  const shown: Record<Kind, string[]> =
    editable || !material
      ? {
          footage: asked.footage,
          assets: asked.assets,
          music: asked.music,
          script: asked.script ? [asked.script] : asked.keepScript ? [KEPT_SCRIPT] : [],
          looks: asked.looks
        }
      : {
          footage: material?.footage ?? [],
          assets: material?.assets ?? [],
          music: material?.music ?? [],
          script: material?.script ? [KEPT_SCRIPT] : [],
          looks: material?.looks ?? []
        }

  // An answer is shown only while its file is in Recording: one taken out or moved meanwhile shows nothing.
  const listen = (paths: string[]): void => {
    const checks = heard.get(window.frameflow) ?? new Map<string, Promise<Speech>>()
    heard.set(window.frameflow, checks)
    const fresh = paths.filter((path) => !checks.has(path))
    for (const path of fresh)
      checks.set(
        path,
        window.frameflow.speech(path).catch((): Speech => ({ measured: false }))
      )
    // The first check fetches the model; checks run one at a time, so it is fetched once that one ends.
    if (fresh.length)
      window.frameflow.speechReady().then(
        (ready) => {
          if (ready) return
          setFetching(true)
          void checks.get(fresh[0])!.then(() => setFetching(false))
        },
        () => {}
      )
    for (const path of paths) {
      setSpeech((all) => (path in all ? all : { ...all, [path]: 'listening' }))
      void checks.get(path)!.then((answer) => setSpeech((all) => ({ ...all, [path]: answer })))
    }
  }
  const pick = async (kind: Kind): Promise<void> => {
    const paths = await window.frameflow.chooseFiles(kind).catch((e: Error) => {
      say(e.message)
      return []
    })
    if (!paths.length) return
    setAsked((a) =>
      kind === 'script'
        ? { ...a, script: paths[0], keepScript: undefined }
        : { ...a, [kind]: [...a[kind], ...paths.filter((p) => !a[kind].includes(p))] }
    )
    if (kind === 'footage') listen(paths)
  }
  const takeOut = (kind: Kind, path: string): void =>
    setAsked((a) =>
      kind === 'script'
        ? { ...a, script: undefined, keepScript: undefined }
        : { ...a, [kind]: a[kind].filter((p) => p !== path) }
    )
  // A moved file goes to the end of its new kind.
  const move = (path: string, to: 'footage' | 'assets'): void => {
    const from = to === 'footage' ? 'assets' : 'footage'
    setAsked((a) => ({
      ...a,
      [from]: a[from].filter((p) => p !== path),
      [to]: [...a[to].filter((p) => p !== path), path]
    }))
    if (to === 'footage') listen([path])
  }
  const kinds = KINDS.filter(([kind]) => shown[kind].length)

  return (
    <div className="mt-[22px]">
      <Label n={2} id={`${id}-material`}>
        Your material
      </Label>
      {editable && (
        <div className="flex flex-wrap gap-2">
          {KINDS.map(([kind, name]) => (
            <Button
              key={kind}
              variant="ghost"
              onClick={() => void pick(kind)}
              className="h-8 gap-2 rounded-md border border-dim px-3 text-[12px] font-normal text-ink"
            >
              <Plus aria-hidden className="size-3.5" />
              {name}
            </Button>
          ))}
        </div>
      )}
      {kinds.length ? (
        kinds.map(([kind, name]) => (
          <div key={kind} className="mt-4">
            <h3 id={`${id}-${kind}`} className="pb-1.5 text-[12px] font-normal text-quiet">
              {name}
            </h3>
            <ul aria-labelledby={`${id}-${kind}`} className="text-[12px]">
              {shown[kind].map((path) => {
                const file = named(path)
                const to = kind === 'footage' ? 'assets' : 'footage'
                const where = to === 'footage' ? 'Recording' : 'Pictures or clips'
                const movable =
                  (kind === 'footage' || kind === 'assets') &&
                  VIDEO.test(path) &&
                  !gone.includes(path)
                const answer = speech[path]
                const silent =
                  !!answer && answer !== 'listening' && answer.measured && !answer.talking
                return (
                  <li key={path} className="border-t py-[5px]">
                    <div className="flex min-h-6 items-center gap-1">
                      <span
                        title={path === KEPT_SCRIPT ? undefined : path}
                        className="min-w-0 flex-1 truncate pr-1.5"
                      >
                        {file}
                      </span>
                      {editable && movable && (
                        <Button
                          variant="ghost"
                          size="icon-xs"
                          title={`Move to ${where}`}
                          aria-label={`Move ${file} to ${where}`}
                          onClick={() => move(path, to)}
                          className={CONTROL}
                        >
                          <ArrowLeftRight aria-hidden className="size-3.5" />
                        </Button>
                      )}
                      {editable && (
                        <Button
                          variant="ghost"
                          size="icon-xs"
                          aria-label={`Take out ${file}`}
                          onClick={() => takeOut(kind, path)}
                          className={CONTROL}
                        >
                          <X aria-hidden className="size-3.5" />
                        </Button>
                      )}
                    </div>
                    {kind === 'footage' && editable && (
                      <p aria-live="polite" className="flex items-baseline gap-2 empty:hidden">
                        {answer === 'listening' && <span className="text-quiet">Listening…</span>}
                        {silent && (
                          <>
                            <span className="font-medium text-signal-ink">No talking</span>
                            <Button
                              variant="ghost"
                              onClick={() => move(path, 'assets')}
                              className="h-6 rounded-none border-b border-dim px-0 text-[12px] font-normal text-ink hover:bg-transparent"
                            >
                              Move to Pictures or clips
                            </Button>
                          </>
                        )}
                      </p>
                    )}
                  </li>
                )
              })}
            </ul>
          </div>
        ))
      ) : (
        <p className="mt-3 text-[12px] leading-[1.4] text-quiet">
          Nothing added. Frameflow makes it from titles, graphics and a voiceover.
        </p>
      )}
      {fetching && <p className="mt-3 text-[12px] text-quiet">Getting the speech model, 2.3 MB</p>}
    </div>
  )
}

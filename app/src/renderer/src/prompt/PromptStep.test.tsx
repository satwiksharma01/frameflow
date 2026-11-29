import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { BuildEvent, Described, SettingsView, Speech, ThinkRequest } from '@shared/types'
import { Toasts } from '../shell/Toasts'
import {
  claudeCode,
  FOLDER,
  IDEA,
  openAiKey,
  pitch,
  planned,
  QUESTIONS,
  unplanned
} from './fixture'
import { PromptStep } from './PromptStep'
import { think } from './thinking'

const CHANGED =
  'The storyboard changed outside the app, so it was reloaded. Your last change was not made.'

/** The thinking jobs this file drives: `say` sends what the engine prints for the latest one, `end` ends
 *  it, with a `done` or, for one a newer job replaced, without. */
function fakeThink(): {
  think: ReturnType<typeof vi.fn>
  say: (...events: BuildEvent[]) => void
  end: (done?: Extract<BuildEvent, { type: 'done' }>) => Promise<void>
} {
  let onEvent: (e: BuildEvent) => void = () => {}
  let finish: () => void = () => {}
  const think = vi.fn(
    (_folder: string, _request: ThinkRequest, listener: (e: BuildEvent) => void) => {
      onEvent = listener
      return new Promise<void>((resolve) => (finish = resolve))
    }
  )
  return {
    think,
    say: (...events) => act(() => events.forEach((e) => onEvent(e))),
    end: async (done) => {
      await act(async () => {
        if (done) onEvent(done)
        finish()
      })
    }
  }
}

function api(
  described: Described | (() => Described) = unplanned,
  more: object = {},
  settings: SettingsView = claudeCode
): ReturnType<typeof fakeThink> & Record<string, ReturnType<typeof vi.fn>> {
  const fake = fakeThink()
  const frameflow = {
    think: fake.think,
    describe: vi.fn(async () => (typeof described === 'function' ? described() : described)),
    settings: vi.fn(async () => settings),
    newVideo: vi.fn(async () => FOLDER),
    chooseFiles: vi.fn(async () => []),
    editPlan: vi.fn(async () => planned()),
    speech: vi.fn(async (): Promise<Speech> => ({ measured: true, seconds: 12, talking: true })),
    speechReady: vi.fn(async () => true),
    ...more
  }
  window.frameflow = frameflow as never
  return { ...frameflow, ...fake } as never
}

/** A speech check that answers when the test says. */
function slowSpeech(): { speech: ReturnType<typeof vi.fn>; hear(s: Speech): Promise<void> } {
  let answer: (s: Speech) => void = () => {}
  return {
    speech: vi.fn(() => new Promise<Speech>((resolve) => (answer = resolve))),
    hear: (s) => act(async () => answer(s))
  }
}

const KINDS = ['Recording', 'Pictures or clips', 'Music', 'Script', 'Look']
/** The material list: the file names under each kind's name, for each kind that has any. */
const material = (): Record<string, string[]> =>
  Object.fromEntries(
    KINDS.flatMap((kind) => {
      const list = screen.queryByRole('list', { name: kind })
      // A row's first line is its name and its controls, which have no text of their own.
      const names =
        list &&
        within(list)
          .getAllByRole('listitem')
          .map((f) => f.firstChild?.textContent ?? '')
      return names ? [[kind, names]] : []
    })
  )

const button = (name: string): HTMLElement => screen.getByRole('button', { name })
const idea = (): HTMLElement => screen.getByRole('textbox', { name: 'What you want' })
const steps = (): string[] =>
  within(screen.getByRole('list', { name: 'Plan steps' }))
    .getAllByRole('listitem')
    .map((s) => s.textContent ?? '')

it('New video gives an empty prompt, and Write the plan is off until there is an idea', async () => {
  api()
  render(<PromptStep folder={null} />)
  expect(idea()).toHaveValue('')
  expect(idea()).toHaveAttribute(
    'placeholder',
    'Say what you want: the video, who it is for, how long, and anything it must say.'
  )
  expect(
    screen.getByText('Nothing added. Frameflow makes it from titles, graphics and a voiceover.')
  ).toBeInTheDocument()
  expect(
    screen.getByText(
      'Frameflow writes the plan from your idea and your material. Nothing is made until you approve it.'
    )
  ).toBeInTheDocument()
  expect(await screen.findByText('Written by Claude Code, found on this PC')).toBeInTheDocument()
  expect(button('Write the plan')).toBeDisabled()
  expect(screen.queryByRole('button', { name: 'Approve and write the storyboard' })).toBeNull()
  expect(screen.queryByRole('textbox', { name: 'Change the plan in words' })).toBeNull()
  await userEvent.type(idea(), '   ')
  expect(button('Write the plan')).toBeDisabled()
  await userEvent.type(idea(), 'A reel')
  expect(button('Write the plan')).toBeEnabled()
})

it('Write the plan makes the video, then writes its plan from the idea and the picked files, showing its steps', async () => {
  const picked: Record<string, string[]> = {
    footage: ['E:\\recordings\\talk.mp4'],
    assets: ['E:\\pictures\\desk.png', 'E:\\pictures\\walk.mp4'],
    music: ['E:\\music\\bed.mp3'],
    script: ['E:\\words\\script.txt'],
    looks: ['E:\\looks\\warm.cube']
  }
  const fake = api(unplanned, { chooseFiles: vi.fn(async (kind: string) => picked[kind]) })
  const onCreated = vi.fn()
  const { rerender } = render(<PromptStep folder={null} onCreated={onCreated} />)
  for (const name of ['Recording', 'Pictures or clips', 'Music', 'Script', 'Look'])
    await userEvent.click(button(name))
  expect(fake.chooseFiles.mock.calls.map(([kind]) => kind)).toEqual([
    'footage',
    'assets',
    'music',
    'script',
    'looks'
  ])
  expect(material()).toEqual({
    Recording: ['talk.mp4'],
    'Pictures or clips': ['desk.png', 'walk.mp4'],
    Music: ['bed.mp3'],
    Script: ['script.txt'],
    Look: ['warm.cube']
  })
  expect(screen.queryByText(/^Nothing added/)).toBeNull()

  await userEvent.click(idea())
  await userEvent.paste(IDEA)
  await userEvent.click(button('Write the plan'))
  expect(fake.newVideo).toHaveBeenCalledWith(IDEA)
  // The shape is not asked first: the plan proposes it.
  expect(fake.think).toHaveBeenCalledWith(
    FOLDER,
    {
      kind: 'start',
      prompt: IDEA,
      footage: picked.footage,
      assets: picked.assets,
      music: picked.music,
      looks: picked.looks,
      script: 'E:\\words\\script.txt'
    },
    expect.any(Function)
  )
  expect(onCreated).toHaveBeenCalledWith(FOLDER)

  rerender(<PromptStep key={FOLDER} folder={FOLDER} onCreated={onCreated} />) // the app opens it
  fake.say(
    { type: 'step', text: 'Preparing the material' },
    { type: 'step', text: 'Writing the plan with Claude Code' }
  )
  expect(steps()).toEqual(['01Preparing the material', '02Writing the plan with Claude Code…'])
  expect(screen.getByText('You can leave; you will be told when it is done.')).toBeInTheDocument()
  expect(screen.getByText('Writing the plan…')).toBeInTheDocument()
  expect(button('Approve and write the storyboard')).toBeDisabled()
  expect(idea()).toHaveValue(IDEA) // what it was asked from stays on the left
  expect(material().Recording).toEqual(['talk.mp4'])
})

it('leaving while it thinks keeps it running; coming back shows its steps, then the plan', async () => {
  let described = unplanned
  const fake = api(() => described)
  const onThought = vi.fn()
  const first = render(<PromptStep folder={FOLDER} onThought={onThought} />)
  await userEvent.click(idea())
  await userEvent.paste(IDEA)
  await userEvent.click(button('Write the plan'))
  expect(fake.newVideo).not.toHaveBeenCalled() // the video's folder is made already
  fake.say({ type: 'step', text: 'Preparing the material' })
  first.unmount() // the creator opens another video

  fake.say({ type: 'step', text: 'Writing the plan with Claude Code' }) // the job carries on

  render(<PromptStep folder={FOLDER} onThought={onThought} />)
  expect(steps()).toEqual(['01Preparing the material', '02Writing the plan with Claude Code…'])
  expect(fake.think).toHaveBeenCalledTimes(1)
  expect(idea()).toHaveValue(IDEA)

  described = planned()
  await fake.end({ type: 'done', ok: true })
  expect(onThought).toHaveBeenCalledTimes(1) // said once, though the screen it began on is gone
  expect(onThought).toHaveBeenCalledWith(FOLDER, 'start', { type: 'done', ok: true }, false)
  expect(
    await screen.findByText('YouTube creators and builders who edit their own videos')
  ).toBeVisible()
  expect(screen.queryByRole('list', { name: 'Plan steps' })).toBeNull()
  expect(screen.getByText('Prepared · Plan written · 2 facts checked')).toBeInTheDocument()
})

it('a change in words runs plan-change; a failure after 3 rounds shows the engine’s line and keeps the draft', async () => {
  const fake = api(planned())
  const onThought = vi.fn()
  render(<PromptStep folder={FOLDER} onThought={onThought} />)
  const words = await screen.findByRole('textbox', { name: 'Change the plan in words' })
  expect(words).toHaveAttribute('placeholder', 'Change the plan in words…')
  await userEvent.type(words, 'make it 30 seconds, for founders{Enter}')
  const asked = { kind: 'plan-change', words: 'make it 30 seconds, for founders' }
  expect(fake.think).toHaveBeenCalledWith(FOLDER, asked, expect.any(Function))
  expect(words).toBeDisabled()

  const line =
    "Claude Code's answer still had problems after 3 fix rounds: target_seconds: must be over 0"
  await fake.end({ type: 'done', ok: false, message: line })
  const failed = screen.getByRole('alert')
  expect(failed).toHaveTextContent('The plan could not be written.')
  expect(failed).toHaveTextContent(line)
  expect(within(failed).getByText('The plan could not be written.')).toHaveClass('text-signal-ink')
  expect(screen.queryByRole('button', { name: 'Open Settings' })).toBeNull()
  // The draft is as it was.
  expect(screen.getByText('YouTube creators and builders who edit their own videos')).toBeVisible()
  expect(fake.editPlan).not.toHaveBeenCalled()
  expect(fake.describe).toHaveBeenCalledTimes(1)
  expect(onThought).toHaveBeenCalledWith(
    FOLDER,
    'plan-change',
    { type: 'done', ok: false, message: line },
    false
  )

  await userEvent.click(button('Try again'))
  expect(fake.think).toHaveBeenCalledTimes(2)
  expect(fake.think).toHaveBeenLastCalledWith(FOLDER, asked, expect.any(Function))
  expect(screen.queryByRole('alert')).toBeNull()
})

it('a problem with the thinker that Settings can fix shows as a note with Open Settings', async () => {
  const fake = api()
  const onSettings = vi.fn()
  render(<PromptStep folder={FOLDER} onSettings={onSettings} />)
  await userEvent.click(idea())
  await userEvent.paste(IDEA)
  await userEvent.click(button('Write the plan'))
  fake.say({ type: 'step', text: 'Preparing the material' })
  const line = 'No agent was found on this PC. Choose one, or add an API key, in Settings.'
  await fake.end({ type: 'done', ok: false, message: line })
  const note = screen.getByRole('alert')
  expect(note).toHaveTextContent(line)
  expect(note).not.toHaveTextContent('The plan could not be written.')
  expect(note.querySelector('.text-signal-ink')).toBeNull()
  expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull()
  await userEvent.click(button('Open Settings'))
  expect(onSettings).toHaveBeenCalledTimes(1)
  expect(screen.getByText('The plan was not written')).toBeInTheDocument()
  expect(button('Write the plan again from this')).toBeEnabled()
})

it('a job replaced by a newer one shows nothing for it', async () => {
  const fake = api(planned())
  const onThought = vi.fn()
  render(<PromptStep folder={FOLDER} onThought={onThought} />)
  await userEvent.click(
    await screen.findByRole('button', { name: 'Approve and write the storyboard' })
  )
  fake.say({ type: 'step', text: 'Checking the facts' })
  await fake.end() // replaced: its call ends with no word of its own
  expect(screen.queryByRole('alert')).toBeNull()
  expect(screen.queryByRole('list', { name: 'Plan steps' })).toBeNull()
  expect(onThought).not.toHaveBeenCalled()
  expect(button('Approve and write the storyboard')).toBeEnabled()
})

it('a job the creator stopped shows no failure, and its plan can be approved again', async () => {
  const fake = api(planned())
  const onThought = vi.fn()
  render(
    <>
      <PromptStep folder={FOLDER} onThought={onThought} />
      <Toasts />
    </>
  )
  await userEvent.click(
    await screen.findByRole('button', { name: 'Approve and write the storyboard' })
  )
  fake.say({ type: 'step', text: 'Checking the facts' })
  const done = { type: 'done' as const, ok: false, stopped: true as const }
  await fake.end(done)
  expect(screen.queryByRole('alert')).toBeNull()
  expect(screen.queryByText(/could not be written/)).toBeNull()
  expect(screen.queryByRole('list', { name: 'Plan steps' })).toBeNull()
  expect(button('Approve and write the storyboard')).toBeEnabled()
  expect(onThought).toHaveBeenCalledWith(FOLDER, 'approve', done, false) // the app reads it again
})

it('a storyboard changed outside the app is said in the app’s words, not as a failure', async () => {
  const fake = api(planned())
  const onThought = vi.fn()
  render(
    <>
      <PromptStep folder={FOLDER} onThought={onThought} />
      <Toasts />
    </>
  )
  await userEvent.click(
    await screen.findByRole('button', { name: 'Approve and write the storyboard' })
  )
  const done = { type: 'done' as const, ok: false, message: CHANGED, changed: true as const }
  await fake.end(done)
  expect(await screen.findByText(CHANGED)).toBeInTheDocument()
  expect(screen.queryByText('The plan could not be written.')).toBeNull()
  // The app is told too: its storyboard on another step is read again.
  expect(onThought).toHaveBeenCalledWith(FOLDER, 'approve', done, false)
  await waitFor(() => expect(fake.describe).toHaveBeenCalledTimes(2)) // read again
})

it('an approved plan with no storyboard yet, as a chat leaves it, can be approved', async () => {
  const fake = api(planned({}, false))
  const onThought = vi.fn()
  render(<PromptStep folder={FOLDER} onThought={onThought} />)
  const approve = await screen.findByRole('button', { name: 'Approve and write the storyboard' })
  expect(approve).toBeEnabled()
  expect(screen.queryByText('Approved. Change the plan to write a new storyboard.')).toBeNull()
  await userEvent.click(approve)
  expect(fake.think).toHaveBeenCalledWith(FOLDER, { kind: 'approve' }, expect.any(Function))
  await fake.end({ type: 'done', ok: true, result: { storyboard: 'x' } })
  expect(onThought).toHaveBeenCalledWith(FOLDER, 'approve', expect.anything(), false) // nothing replaced
})

it('Approve is off while questions remain, and says how many are left', async () => {
  api(planned({ open_questions: QUESTIONS }))
  render(<PromptStep folder={FOLDER} />)
  const approve = await screen.findByRole('button', { name: 'Approve and write the storyboard' })
  expect(approve).toBeDisabled()
  expect(screen.getByText('2 questions left')).toBeInTheDocument()
})

it('Approve runs approve, then the app is told the storyboard is written', async () => {
  const fake = api(planned())
  const onThought = vi.fn()
  render(<PromptStep folder={FOLDER} onThought={onThought} />)
  await userEvent.click(
    await screen.findByRole('button', { name: 'Approve and write the storyboard' })
  )
  expect(fake.think).toHaveBeenCalledWith(FOLDER, { kind: 'approve' }, expect.any(Function))
  fake.say(
    { type: 'step', text: 'Checking the facts' },
    { type: 'step', text: 'Writing the storyboard' }
  )
  expect(steps()).toEqual(['01Checking the facts', '02Writing the storyboard…'])
  expect(button('Approve and write the storyboard')).toBeDisabled()
  const done = {
    type: 'done' as const,
    ok: true,
    result: { storyboard: `${FOLDER}\\storyboard.json` }
  }
  await fake.end(done)
  expect(onThought).toHaveBeenCalledWith(FOLDER, 'approve', done, false)
})

it('back a step, the approved plan is a draft: Approve comes on once it changes, and replaces the storyboard', async () => {
  const approved: Described = { ...planned({}, false), no_storyboard: undefined }
  const fake = api(approved, {
    editPlan: vi.fn(async () => ({
      ...approved,
      plan: { ...approved.plan!, tone: 'warm' },
      plan_is_draft: true
    }))
  })
  const onThought = vi.fn()
  render(<PromptStep folder={FOLDER} onThought={onThought} />)
  const approve = await screen.findByRole('button', { name: 'Approve and write the storyboard' })
  expect(approve).toBeDisabled() // nothing has changed since it was approved
  expect(screen.getByText('Approved. Change the plan to write a new storyboard.')).toBeVisible()
  await userEvent.click(button('Change Tone'))
  await userEvent.type(
    screen.getByRole('textbox', { name: 'Tone' }),
    '{Control>}a{/Control}warm{Enter}'
  )
  expect(fake.editPlan).toHaveBeenCalledWith(FOLDER, { tone: 'warm' })
  await waitFor(() => expect(approve).toBeEnabled())
  expect(screen.queryByText('Approved. Change the plan to write a new storyboard.')).toBeNull()
  await userEvent.click(approve)
  await fake.end({ type: 'done', ok: true, result: { storyboard: 'x' } })
  expect(onThought).toHaveBeenCalledWith(FOLDER, 'approve', expect.anything(), true)
})

// The engine reads a video's material by name, with each file's full path; a recording's is its original.
const MATERIAL = {
  footage: ['talk.mp4'],
  assets: ['desk.png'],
  music: [],
  looks: ['warm.cube'],
  script: true,
  paths: {
    footage: ['E:/recordings/talk.mp4'],
    assets: ['E:/pictures/desk.png'],
    music: [],
    looks: ['E:/looks/warm.cube']
  },
  gone: []
}
const NONE = { footage: [], assets: [], music: [], looks: [], script: false }
const KEPT = {
  Recording: ['talk.mp4'],
  'Pictures or clips': ['desk.png'],
  Script: ['Script'],
  Look: ['warm.cube']
}

it('after a restart, a video with a storyboard shows the idea and the material it was made from, as they are', async () => {
  api({ ...planned(), no_storyboard: undefined, prompt: IDEA, material: MATERIAL })
  render(<PromptStep folder={FOLDER} />)
  await waitFor(() => expect(idea()).toHaveValue(IDEA))
  // Preparing again would replace the material the storyboard was written from.
  expect(idea()).toHaveAttribute('readonly')
  expect(material()).toEqual(KEPT)
  expect(screen.queryByRole('button', { name: 'Recording' })).toBeNull()
  expect(screen.queryByRole('button', { name: /^Take out/ })).toBeNull()
  expect(screen.queryByRole('button', { name: /^Move/ })).toBeNull()
  expect(screen.queryByRole('button', { name: 'Write the plan again from this' })).toBeNull()
  expect(screen.getByRole('textbox', { name: 'Change the plan in words' })).toBeEnabled()
})

it('after a restart, a video without a storyboard is editable and sends its kept files', async () => {
  const fake = api({ ...planned(), prompt: IDEA, material: MATERIAL })
  render(<PromptStep folder={FOLDER} />)
  await waitFor(() => expect(idea()).toHaveValue(IDEA))
  expect(idea()).not.toHaveAttribute('readonly')
  expect(material()).toEqual(KEPT)
  expect(button('Move talk.mp4 to Pictures or clips')).toBeInTheDocument()
  await userEvent.click(button('Take out desk.png'))
  await userEvent.click(button('Write the plan again from this'))
  // The files given are all of it; the kept script, which the app holds as text, is kept.
  expect(fake.think).toHaveBeenCalledWith(
    FOLDER,
    {
      kind: 'start',
      prompt: IDEA,
      footage: ['E:/recordings/talk.mp4'],
      assets: [],
      music: [],
      looks: ['E:/looks/warm.cube'],
      keepScript: true,
      exact: true
    },
    expect.any(Function)
  )
  expect(fake.speech).not.toHaveBeenCalled() // a recording prepared before this run is not checked again
})

it('coming back to a video whose plan was asked from its material as prepared, that material is still there', async () => {
  const fake = api({ ...unplanned, prompt: IDEA, material: MATERIAL })
  const first = render(<PromptStep folder={FOLDER} />)
  await waitFor(() => expect(idea()).toHaveValue(IDEA))
  await userEvent.click(button('Write the plan')) // unchanged: sent with no files
  first.unmount()
  render(<PromptStep folder={FOLDER} />)
  await waitFor(() => expect(material()).toEqual(KEPT))
  await fake.end({ type: 'done', ok: false, message: 'The answer still had problems' })
  await userEvent.click(button('Write the plan again from this'))
  // Still as prepared: no files, so the engine keeps it, rather than none at all.
  expect(fake.think).toHaveBeenLastCalledWith(
    FOLDER,
    { kind: 'start', prompt: IDEA, footage: [], assets: [], music: [], looks: [] },
    expect.any(Function)
  )
})

it('every file taken out after a restart, the plan is written from none', async () => {
  const fake = api({ ...planned(), prompt: IDEA, material: MATERIAL })
  render(<PromptStep folder={FOLDER} />)
  await waitFor(() => expect(idea()).toHaveValue(IDEA))
  for (const name of ['talk.mp4', 'desk.png', 'Script', 'warm.cube'])
    await userEvent.click(button(`Take out ${name}`))
  expect(
    screen.getByText('Nothing added. Frameflow makes it from titles, graphics and a voiceover.')
  ).toBeInTheDocument()
  await userEvent.click(button('Write the plan again from this'))
  expect(fake.think).toHaveBeenCalledWith(
    FOLDER,
    { kind: 'start', prompt: IDEA, footage: [], assets: [], music: [], looks: [], exact: true },
    expect.any(Function)
  )
})

it('a recording whose original is gone can be taken out, not moved', async () => {
  api({ ...planned(), prompt: IDEA, material: { ...MATERIAL, gone: ['E:/recordings/talk.mp4'] } })
  render(<PromptStep folder={FOLDER} />)
  await waitFor(() => expect(idea()).toHaveValue(IDEA))
  expect(screen.queryByRole('button', { name: /^Move talk.mp4/ })).toBeNull()
  await userEvent.click(button('Take out talk.mp4'))
  expect(material().Recording).toBeUndefined()
})

it('after a restart, a video with no material shows its idea, and material can still be added', async () => {
  api({ ...planned(), prompt: IDEA, material: NONE })
  render(<PromptStep folder={FOLDER} />)
  await waitFor(() => expect(idea()).toHaveValue(IDEA))
  expect(idea()).not.toHaveAttribute('readonly')
  expect(button('Recording')).toBeInTheDocument()
  expect(button('Write the plan again from this')).toBeEnabled()
  expect(
    screen.getByText('Nothing added. Frameflow makes it from titles, graphics and a voiceover.')
  ).toBeInTheDocument()
})

it('the facts checked are the ones whose page was opened', async () => {
  api({ ...planned(), plan_unopened: [2] })
  render(<PromptStep folder={FOLDER} />)
  expect(await screen.findByText('Prepared · Plan written · 1 fact checked')).toBeInTheDocument()
})

it('the main action, when off, is drawn as the sketch draws it', async () => {
  api(planned({ open_questions: QUESTIONS }))
  render(<PromptStep folder={null} />)
  const off = ['disabled:bg-off', 'disabled:text-quiet', 'disabled:opacity-100']
  expect(button('Write the plan')).toHaveClass(...off)
  cleanup()
  render(<PromptStep folder={FOLDER} />)
  expect(
    await screen.findByRole('button', { name: 'Approve and write the storyboard' })
  ).toHaveClass(...off)
})

it('when a job ends, the focus goes to the plan; it waits there while the job runs', async () => {
  const fake = api(() => planned())
  render(<PromptStep folder={FOLDER} />)
  const words = await screen.findByRole('textbox', { name: 'Change the plan in words' })
  await userEvent.type(words, 'make it warmer{Enter}')
  const heading = screen.getByRole('heading', { name: /The plan/ })
  expect(heading).toHaveFocus() // not the page: the field it was asked from is off
  await fake.end({ type: 'done', ok: true })
  expect(heading).toHaveFocus()
})

it('while it thinks, Stop stops the job, and the focus goes back to the plan', async () => {
  const fake = api(planned(), { stop: vi.fn(async () => true) })
  render(<PromptStep folder={FOLDER} />)
  expect(screen.queryByRole('button', { name: /^Stop/ })).toBeNull()
  await userEvent.click(
    await screen.findByRole('button', { name: 'Approve and write the storyboard' })
  )
  await userEvent.click(button('Stop writing the storyboard'))
  expect(fake.stop).toHaveBeenCalledWith('think', FOLDER)
  await fake.end({ type: 'done', ok: false, stopped: true })
  expect(screen.queryByRole('button', { name: /^Stop/ })).toBeNull()
  expect(screen.getByRole('heading', { name: /The plan/ })).toHaveFocus()
})

it('Stop names the job it stops: the plan, or a change made on another step', async () => {
  const fake = api(planned(), { stop: vi.fn(async () => true) })
  render(<PromptStep folder={FOLDER} />)
  const words = await screen.findByRole('textbox', { name: 'Change the plan in words' })
  await userEvent.type(words, 'make it warmer{Enter}')
  expect(button('Stop writing the plan')).toBeInTheDocument()
  await fake.end({ type: 'done', ok: true })
  act(() => void think(FOLDER, { kind: 'change', words: 'shorter', version: 'v1' }))
  expect(button('Stop the change')).toBeInTheDocument()
})

it('when a job fails, the focus goes to Try again, or to Open Settings', async () => {
  const fake = api(planned())
  render(<PromptStep folder={FOLDER} />)
  await userEvent.click(
    await screen.findByRole('button', { name: 'Approve and write the storyboard' })
  )
  await fake.end({ type: 'done', ok: false, message: 'The storyboard still had problems' })
  expect(button('Try again')).toHaveFocus()
  await userEvent.click(button('Try again'))
  await fake.end({
    type: 'done',
    ok: false,
    message: 'Claude Code is not signed in. Sign in to it, or choose another way in Settings.'
  })
  expect(button('Open Settings')).toHaveFocus()
})

it('a failure goes once the plan is changed by hand', async () => {
  const fake = api(planned())
  render(<PromptStep folder={FOLDER} />)
  await userEvent.type(
    await screen.findByRole('textbox', { name: 'Change the plan in words' }),
    'make it warmer{Enter}'
  )
  await fake.end({ type: 'done', ok: false, message: 'The answer still had problems' })
  expect(screen.getByRole('alert')).toBeInTheDocument()
  await userEvent.click(button('Change Tone'))
  await userEvent.keyboard('warm{Enter}')
  await waitFor(() => expect(fake.editPlan).toHaveBeenCalledWith(FOLDER, { tone: 'warm' }))
  await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())
})

it('a failure goes once a later job ends well', async () => {
  const fake = api(planned())
  render(<PromptStep folder={FOLDER} />)
  await userEvent.click(
    await screen.findByRole('button', { name: 'Approve and write the storyboard' })
  )
  await fake.end({ type: 'done', ok: false, message: 'The storyboard still had problems' })
  await userEvent.type(
    screen.getByRole('textbox', { name: 'Change the plan in words' }),
    'make it warmer{Enter}'
  )
  await fake.end({ type: 'done', ok: true })
  expect(screen.queryByRole('alert')).toBeNull()
})

const SENTENCE = 'This key cannot look things up, so give the page and the words on it, or drop it.'

it('a needed fact from Claude Code asks for its page and words with no word about a key', async () => {
  api(planned({ open_questions: QUESTIONS }), {}, claudeCode)
  render(<PromptStep folder={FOLDER} />)
  const region = await screen.findByRole('region', { name: 'Open questions' })
  expect(within(region).getByRole('textbox', { name: 'The page’s address' })).toBeInTheDocument()
  expect(within(region).getByRole('button', { name: 'Drop' })).toBeInTheDocument()
  expect(region).not.toHaveTextContent(SENTENCE)
})

it('a needed fact from a key that cannot look things up says why it asks', async () => {
  api(planned({ open_questions: QUESTIONS }), {}, openAiKey)
  render(<PromptStep folder={FOLDER} />)
  const region = await screen.findByRole('region', { name: 'Open questions' })
  await waitFor(() => expect(region).toHaveTextContent(SENTENCE))
})

it('a video from before this run with no plan has its plan written from its idea and material as they are', async () => {
  const fake = api({ ...unplanned, prompt: IDEA, material: MATERIAL })
  render(<PromptStep folder={FOLDER} />)
  await waitFor(() => expect(idea()).toHaveValue(IDEA))
  const write = button('Write the plan')
  expect(write).toBeEnabled()
  await userEvent.click(write)
  // Unchanged, no files: the engine keeps the material as prepared, a recording whose original is gone too.
  expect(fake.think).toHaveBeenCalledWith(
    FOLDER,
    { kind: 'start', prompt: IDEA, footage: [], assets: [], music: [], looks: [] },
    expect.any(Function)
  )
  expect(material()).toEqual(KEPT)
})

it('the list shows each kind under its name, and a file is taken out', async () => {
  const picked: Record<string, string[]> = {
    footage: ['E:\\recordings\\talk.mp4'],
    assets: ['E:\\pictures\\desk.png']
  }
  const fake = api(unplanned, { chooseFiles: vi.fn(async (kind: string) => picked[kind] ?? []) })
  render(<PromptStep folder={null} />)
  await userEvent.click(button('Recording'))
  await userEvent.click(button('Pictures or clips'))
  expect(material()).toEqual({ Recording: ['talk.mp4'], 'Pictures or clips': ['desk.png'] })
  expect(screen.getByRole('heading', { name: 'Pictures or clips' })).toBeInTheDocument()
  expect(fake.speech).toHaveBeenCalledTimes(1) // the recording only
  expect(fake.speech).toHaveBeenCalledWith('E:\\recordings\\talk.mp4')
  await userEvent.click(button('Take out desk.png'))
  expect(material()).toEqual({ Recording: ['talk.mp4'] })
  expect(screen.queryByRole('heading', { name: 'Pictures or clips' })).toBeNull() // an empty kind has none
})

it('a video moves between Recording and Pictures or clips, and a picture never offers it', async () => {
  const picked: Record<string, string[]> = {
    footage: ['E:\\recordings\\talk.mp4'],
    assets: ['E:\\pictures\\desk.png', 'E:\\pictures\\walk.mp4']
  }
  const fake = api(unplanned, { chooseFiles: vi.fn(async (kind: string) => picked[kind] ?? []) })
  render(<PromptStep folder={null} />)
  await userEvent.click(button('Recording'))
  await userEvent.click(button('Pictures or clips'))
  expect(screen.queryByRole('button', { name: /^Move desk.png/ })).toBeNull()
  const move = button('Move walk.mp4 to Recording')
  expect(move).toHaveAttribute('title', 'Move to Recording') // its name on hover
  await userEvent.click(move)
  expect(material()).toEqual({
    Recording: ['talk.mp4', 'walk.mp4'],
    'Pictures or clips': ['desk.png']
  })
  expect(fake.speech).toHaveBeenLastCalledWith('E:\\pictures\\walk.mp4') // into Recording: checked
  await userEvent.click(button('Move talk.mp4 to Pictures or clips'))
  expect(material()).toEqual({
    Recording: ['walk.mp4'],
    'Pictures or clips': ['desk.png', 'talk.mp4']
  })
})

it('an added recording is checked: Listening, then No talking with the move', async () => {
  const slow = slowSpeech()
  api(unplanned, {
    chooseFiles: vi.fn(async () => ['E:\\clips\\VID-20260830-WA0021.mp4']),
    speech: slow.speech
  })
  render(<PromptStep folder={null} />)
  await userEvent.click(button('Recording'))
  const row = (): HTMLElement =>
    within(screen.getByRole('list', { name: 'Recording' })).getByRole('listitem')
  expect(row()).toHaveTextContent('Listening…')
  await slow.hear({ measured: true, seconds: 0.4, talking: false })
  expect(row()).not.toHaveTextContent('Listening…')
  expect(within(row()).getByText('No talking')).toHaveClass('text-signal-ink')
  await userEvent.click(button('Move to Pictures or clips'))
  expect(material()).toEqual({ 'Pictures or clips': ['VID-20260830-WA0021.mp4'] })
  expect(screen.queryByText('No talking')).toBeNull()
})

it('a recording with talking, or one the check cannot measure, says nothing', async () => {
  const slow = slowSpeech()
  api(unplanned, { chooseFiles: vi.fn(async () => ['E:\\clips\\talk.mp4']), speech: slow.speech })
  render(<PromptStep folder={null} />)
  await userEvent.click(button('Recording'))
  await slow.hear({ measured: false }) // the speech model could not be fetched
  const row = within(screen.getByRole('list', { name: 'Recording' })).getByRole('listitem')
  expect(row).toHaveTextContent(/^talk\.mp4$/)
})

it('a late answer for a file taken out is ignored, and the file is checked once', async () => {
  const slow = slowSpeech()
  const fake = api(unplanned, {
    chooseFiles: vi.fn(async () => ['E:\\clips\\VID-20260830-WA0025.mp4']),
    speech: slow.speech
  })
  render(<PromptStep folder={null} />)
  await userEvent.click(button('Recording'))
  await userEvent.click(button('Take out VID-20260830-WA0025.mp4'))
  await slow.hear({ measured: true, seconds: 0, talking: false })
  expect(screen.queryByText('No talking')).toBeNull()
  expect(material()).toEqual({})
  await userEvent.click(button('Recording')) // added again: what was heard stands
  expect(await screen.findByText('No talking')).toBeInTheDocument()
  expect(fake.speech).toHaveBeenCalledTimes(1)
})

it('the first check says the speech model is being fetched', async () => {
  const slow = slowSpeech()
  api(unplanned, {
    chooseFiles: vi.fn(async () => ['E:\\clips\\talk.mp4']),
    speech: slow.speech,
    speechReady: vi.fn(async () => false)
  })
  render(<PromptStep folder={null} />)
  await userEvent.click(button('Recording'))
  expect(await screen.findByText('Getting the speech model, 2.3 MB')).toBeInTheDocument()
  await slow.hear({ measured: true, seconds: 12, talking: true })
  expect(screen.queryByText('Getting the speech model, 2.3 MB')).toBeNull()
})

it('nothing can be edited before the video is read', () => {
  api()
  window.frameflow.describe = () => new Promise(() => {}) // not answered yet
  render(<PromptStep folder={FOLDER} />)
  expect(idea()).toHaveAttribute('readonly')
  expect(screen.queryByRole('button', { name: 'Recording' })).toBeNull()
})

it('a video that could not be read says so until it is read well', async () => {
  const fake = api()
  fake.describe
    .mockRejectedValueOnce(new Error('inputs.json is not valid JSON: line 4'))
    .mockResolvedValue(planned())
  render(<PromptStep folder={FOLDER} />)
  expect(await screen.findByRole('alert')).toHaveTextContent('inputs.json is not valid JSON')
  void think(FOLDER, { kind: 'plan-change', words: 'make it warmer' }) // a job from elsewhere
  await fake.end({ type: 'done', ok: true })
  expect(await screen.findByText(pitch.audience)).toBeVisible()
  expect(screen.queryByRole('alert')).toBeNull()
})

it('while a change in words runs, the footer says its step, not that the plan is being written', async () => {
  const fake = api(planned())
  render(<PromptStep folder={FOLDER} />)
  await screen.findByRole('button', { name: 'Approve and write the storyboard' })
  // Sent from the storyboard's footer.
  act(() => void think(FOLDER, { kind: 'change', words: 'Put scene 9 first', version: 'v1' }))
  fake.say({ type: 'step', text: 'Making the change' })
  expect(document.querySelector('footer [aria-live]')).toHaveTextContent(/^Making the change…$/)
  expect(screen.queryByText('Writing the plan…')).toBeNull()
})

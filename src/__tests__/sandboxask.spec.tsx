/**
 * The question before an agent of a sandboxed notebook starts a kernel
 * outside the sandbox (src/ui/sandboxask.tsx, design iteration 1.155): its
 * sentences, with the guard on and off, the command that makes a sandboxed
 * copy of the kernel, and its two buttons, "Don't start" first and with the
 * focus, which Enter and Escape choose.
 */
import './fakes/quiet';

import { Dialog } from '@jupyterlab/apputils';
import { act } from 'react';

import { askSandbox } from '../ui/sandboxask';
import { settle, step } from './fakes/bench-render';

const QUESTION = {
  kernel: 'xr',
  displayName: 'R 4.4.3 (xr)',
  language: 'R',
  guarded: true
};

/** The dialog of a question, once one of its buttons has the focus. */
async function open(question: typeof QUESTION) {
  let answer = Promise.resolve(false);
  // The dialog draws its body, and attaches once the dialogs before it closed.
  await act(async () => {
    answer = askSandbox(question);
    await settle(0);
  });
  // Dialog.flush in afterEach rejects a dialog that a failed test left open.
  answer.catch(() => undefined);
  for (
    let tries = 0;
    tries < 50 &&
    !document.activeElement?.classList.contains('jp-Dialog-button');
    tries++
  ) {
    await settle(10);
  }
  const dialog = document.body.querySelector<HTMLElement>('.jp-Dialog');
  const buttons = Array.from(
    dialog?.querySelectorAll<HTMLButtonElement>('.jp-Dialog-footer button') ??
      []
  );
  return {
    answer,
    open: dialog !== null,
    title: dialog?.querySelector('.jp-Dialog-header')?.textContent ?? null,
    sentences: Array.from(
      dialog?.querySelectorAll('.jp-Dialog-body p') ?? []
    ).map(paragraph => paragraph.textContent),
    command: dialog?.querySelector('.jp-Dialog-body code')?.textContent ?? null,
    buttons: buttons.map(button => button.textContent?.trim()),
    focused: document.activeElement?.textContent?.trim() ?? null,
    press: async (label: string) => {
      await step(() =>
        buttons.find(button => button.textContent?.trim() === label)?.click()
      );
      return answer;
    }
  };
}

/** A key on the element that has the focus, as the analyst presses it. */
async function key(name: string): Promise<void> {
  await step(() => {
    document.activeElement?.dispatchEvent(
      new KeyboardEvent('keydown', {
        key: name,
        bubbles: true,
        cancelable: true
      })
    );
  });
}

afterEach(() => {
  Dialog.flush();
});

describe('the question before a kernel starts outside the sandbox', () => {
  it('asks "Start a kernel outside the sandbox?"', async () => {
    const shown = await open(QUESTION);
    await shown.press("Don't start");
    expect(shown.title).toBe('Start a kernel outside the sandbox?');
  });

  it('says that the review guard reads the code when the guard is on', async () => {
    const shown = await open(QUESTION);
    await shown.press("Don't start");
    expect(shown.sentences).toEqual([
      'This notebook runs in the sandbox. The AI asks for the kernel R 4.4.3 (xr), and R has no sandboxed kernel here.',
      'Code in that kernel reaches every file, program and network address that you can.',
      "The review guard reads the AI's code for that kernel before it runs.",
      'To keep the work in the sandbox, make a sandboxed copy of the kernel: python -m whybook.sandbox xr'
    ]);
  });

  it('says that the code runs unread when the guard is off', async () => {
    const shown = await open({ ...QUESTION, guarded: false });
    await shown.press("Don't start");
    expect(shown.sentences[2]).toBe(
      "The review guard is off, so the AI's code for that kernel runs unread."
    );
  });

  it("gives the command with the kernel's name as code", async () => {
    const shown = await open({
      kernel: 'sas-licence-needed',
      displayName: 'SAS (licence needed)',
      language: 'SAS',
      guarded: true
    });
    await shown.press("Don't start");
    expect(shown.command).toBe('python -m whybook.sandbox sas-licence-needed');
  });

  it('has "Don\'t start" first, with the focus', async () => {
    const shown = await open(QUESTION);
    await shown.press("Don't start");
    expect([shown.buttons, shown.focused]).toEqual([
      ["Don't start", 'Start outside the sandbox'],
      "Don't start"
    ]);
  });

  it('starts nothing on Enter', async () => {
    const shown = await open(QUESTION);
    await key('Enter');
    expect([shown.open, await shown.answer]).toEqual([true, false]);
  });

  it('starts nothing on Escape', async () => {
    const shown = await open(QUESTION);
    await key('Escape');
    expect([shown.open, await shown.answer]).toEqual([true, false]);
  });

  it('starts the kernel on "Start outside the sandbox"', async () => {
    const shown = await open(QUESTION);
    expect(await shown.press('Start outside the sandbox')).toBe(true);
  });
});

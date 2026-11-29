/**
 * How much the review guard asks (design iterations 1.152 and 1.153): the
 * setting guardSensitivity, low, balanced or high, which every request sends
 * in the guard's object, and its control under the mode in the AI models
 * panel. A mode that the server fixes counts Low as Balanced, so the control
 * does not take Low there.
 */
import './fakes/quiet';

import * as React from 'react';

import type { IServerStatus } from '../model/api';
import type { EpiModel } from '../model/epimodel';
import { DEFAULT_GUARD, guardBody } from '../model/guard';
import { readSettings } from '../model/settings';
import { GuardSection } from '../ui/guard';
import { benchModel } from './fakes/bench-fake';
import type { IMounted } from './fakes/bench-render';
import { mount, settle, step } from './fakes/bench-render';

const NOTEBOOK = {
  session: 'view-1',
  sandboxed: false,
  folder: 'studies/pain',
  language: 'python',
  synthetic: false,
  unit: null,
  columns: []
};

const HIGH_WORDS =
  'Asks about every cell or prompt that it flags, and remembers an answer only for the same text.';

/** A mode that the server fixes for every user: c.Whybook.review_guard. */
const FIXED: IServerStatus = {
  ranker: 'rules',
  claude_available: false,
  review_guard: 'reject'
};

let mounted: IMounted | null = null;
let shown: EpiModel | null = null;

afterEach(async () => {
  await mounted?.unmount();
  mounted = null;
  shown?.dispose();
  shown = null;
});

/** A view with this sensitivity saved, under a mode that the server fixes or not. */
async function viewOf(saved: string, fixed: boolean): Promise<EpiModel> {
  const { model } = benchModel([{ id: 'c1' }]);
  shown = model;
  Object.assign(model.settings.guard, { sensitivity: saved });
  // The view's first request for the server's status fails, and leaves none.
  await settle();
  model.status = fixed ? FIXED : null;
  return model;
}

/** The guard's section of `viewOf`: `save` gets each setting that it writes. */
async function section(saved: string, fixed: boolean) {
  const model = await viewOf(saved, fixed);
  const save = jest.fn();
  model.settings.save = save;
  mounted = await mount(<GuardSection model={model} />);
  await settle();
  const host = mounted.host;
  const choices = () =>
    Array.from(
      host.querySelectorAll<HTMLButtonElement>(
        '[role="radiogroup"][aria-label="Sensitivity"] [role="radio"]'
      )
    );
  const choice = (label: string) =>
    choices().find(item => item.textContent === label);
  const checked = () =>
    choices().map(item => [
      item.textContent,
      item.getAttribute('aria-checked')
    ]);
  return { model, host, save, choice, checked };
}

describe('the setting guardSensitivity', () => {
  it('reads what the analyst saved', () => {
    expect(
      readSettings({ guardSensitivity: 'high' }, null).guard
    ).toMatchObject({ sensitivity: 'high' });
  });

  it('reads a value that it does not know as balanced', () => {
    expect(
      readSettings({ guardSensitivity: 'everything' }, null).guard
    ).toMatchObject({ sensitivity: 'balanced' });
  });
});

describe("the guard's object of a request", () => {
  it('carries the sensitivity', () => {
    const settings = { ...DEFAULT_GUARD, sensitivity: 'high' as const };
    expect(guardBody(settings, NOTEBOOK)).toMatchObject({
      sensitivity: 'high'
    });
  });

  it('carries Balanced for a saved Low under a mode that the server fixes', async () => {
    const model = await viewOf('low', true);
    expect((model as any)._guardBody()).toMatchObject({
      sensitivity: 'balanced'
    });
  });
});

describe('the control of the sensitivity in the AI models panel', () => {
  it('checks the saved sensitivity', async () => {
    const { checked } = await section('high', false);
    expect(checked()).toEqual([
      ['Low', 'false'],
      ['Balanced', 'false'],
      ['High', 'true']
    ]);
  });

  it('says under the choices what the chosen sensitivity does', async () => {
    const { host } = await section('high', false);
    expect(
      host.querySelector('.jp-Epi-guard-sensitivityline')?.textContent
    ).toBe(HIGH_WORDS);
  });

  it('saves the sensitivity that the analyst picks', async () => {
    const { choice, save } = await section('balanced', false);
    await step(() => choice('High')?.click());
    expect(save).toHaveBeenCalledWith('guardSensitivity', 'high');
  });
});

describe('the control of the sensitivity under a mode that the server fixes', () => {
  it('checks Balanced for a saved Low', async () => {
    const { checked } = await section('low', true);
    expect(checked()).toEqual([
      ['Low', 'false'],
      ['Balanced', 'true'],
      ['High', 'false']
    ]);
  });

  it('keeps Balanced when Low is clicked', async () => {
    const { choice, checked, save } = await section('balanced', true);
    await step(() => choice('Low')?.click());
    expect(checked()).toEqual([
      ['Low', 'false'],
      ['Balanced', 'true'],
      ['High', 'false']
    ]);
    expect(save).not.toHaveBeenCalled();
  });

  it('says why in the tooltip of Low', async () => {
    const { choice } = await section('balanced', true);
    expect(choice('Low')?.title).toBe(
      'Fixed on the server: c.Whybook.review_guard counts Low as Balanced.'
    );
  });
});

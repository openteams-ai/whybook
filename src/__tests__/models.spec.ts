import type { IServerStatus } from '../model/api';
import type { ModelChoices } from '../model/models';
import {
  aiReady,
  aiSummary,
  cannotRun,
  choiceLabel,
  choicesFor,
  DECISION_GROUP,
  DEFAULT_MODELS,
  isDecision,
  isDecisionModel,
  LOCAL_GROUPS,
  modelAvailable,
  NOT_MEASURED,
  readModels,
  withDataPolicy
} from '../model/models';
import { composed } from './fakes/settings-fake';

const STATUS: IServerStatus = {
  ranker: 'heuristic',
  claude_available: true,
  describe_tables: true,
  remote_model: null,
  local_models: [
    {
      id: 'gemma-4-e2b',
      label: 'Gemma 4 E2B',
      kind: 'local',
      tier: 'recommended',
      size_mb: 2841,
      note: 'descriptions right for 25 of 32 test tables, headlines for 25, none false',
      repo: 'ggml-org/gemma-4-E2B-it-GGUF',
      available: true,
      reason: null,
      downloadable: false
    },
    {
      id: 'minicpm5-2b',
      label: 'MiniCPM5 2B',
      kind: 'local',
      tier: 'smaller',
      size_mb: 1561,
      note: 'descriptions right for 25 of 32 test tables, headlines for 26, none false',
      repo: 'openbmb/MiniCPM5-2B-GGUF',
      available: false,
      reason:
        'not downloaded: hf download openbmb/MiniCPM5-2B-GGUF MiniCPM5-2B-Q4_K_M.gguf',
      downloadable: true,
      // As the server lists it: not user questions.
      tasks: ['labels', 'questions', 'ranking']
    }
  ],
  decision_models: {
    jev: {
      label: 'Jev 1.13 by TypeSafe',
      available: false,
      reason:
        'needs an OpenRouter key: sign in with OpenRouter in the AI models panel'
    },
    'solar-decide': {
      label: 'Solar Decide by Upstage',
      available: true,
      reason: null
    }
  }
};

/**
 * The models of the settings that JupyterLab gives the plugin for a saved
 * text: the composite, with every default of the schema, and the analyst's own.
 */
function saved(models: Record<string, unknown>): ModelChoices {
  const { composite, user } = composed(JSON.stringify({ models }));
  return readModels(composite.models, user.models);
}

describe('readModels', () => {
  it('fills in the defaults and keeps what the settings hold', () => {
    expect(readModels(undefined, undefined)).toEqual(DEFAULT_MODELS);
    expect(saved({})).toEqual(DEFAULT_MODELS);
    expect(saved({ labels: 'gemma-4-e2b', ranking: 'remote' })).toEqual({
      ...DEFAULT_MODELS,
      labels: 'gemma-4-e2b',
      ranking: 'remote'
    });
  });
});

describe('readModels, from the settings of an earlier version', () => {
  it('reads the model of table labels as the model of labels and captions', () => {
    const { composite } = composed(
      '{"models": {"tableLabels": "gemma-4-e2b"}}'
    );
    // JupyterLab fills labels in with its default, which the analyst never chose.
    expect((composite.models as any).labels).toBe(DEFAULT_MODELS.labels);
    expect(saved({ tableLabels: 'gemma-4-e2b' }).labels).toBe('gemma-4-e2b');
    expect(saved({ tableLabels: 'gemma-4-e2b', labels: 'off' }).labels).toBe(
      'off'
    );
  });

  it('gives a model that the view dropped the step down in its place', () => {
    expect(saved({ tableLabels: 'qwen3.5-0.8b' }).labels).toBe('minicpm5-2b');
    // MiniCPM5 2B left the list of user questions: the keywords take them.
    expect(
      saved({ labels: 'qwen3.5-0.8b', typed: 'qwen3.5-0.8b' })
    ).toMatchObject({ labels: 'minicpm5-2b', typed: 'rules' });
    expect(saved({ typed: 'minicpm5-2b' }).typed).toBe('rules');
  });

  it.each(['decision:mercury-decide', 'decision:tev1'])(
    'gives a choice of %s, which OpenRouter no longer serves, to the built-in rules',
    choice => {
      expect(saved({ typed: choice, ranking: choice })).toMatchObject({
        typed: 'rules',
        ranking: 'rules'
      });
    }
  );

  it('gives a choice of Qwen3 4B to Qwen3.5 4B, which took its place', () => {
    expect(saved({ labels: 'qwen3-4b', typed: 'qwen3-4b' })).toMatchObject({
      labels: 'qwen3.5-4b',
      typed: 'qwen3.5-4b'
    });
  });
});

describe('modelAvailable', () => {
  it('needs the remote model set up and allowed, or the local file', () => {
    expect(modelAvailable(STATUS, 'remote', 'cells')).toBe(true);
    const turnedOff = { ...STATUS, describe_tables: false };
    expect(modelAvailable(turnedOff, 'remote', 'labels')).toBe(false);
    // The server's switch covers table labels only.
    expect(modelAvailable(turnedOff, 'remote', 'cells')).toBe(true);
    expect(modelAvailable(STATUS, 'gemma-4-e2b')).toBe(true);
    expect(modelAvailable(STATUS, 'minicpm5-2b')).toBe(false);
    expect(modelAvailable(STATUS, 'off')).toBe(false);
    expect(modelAvailable(null, 'remote')).toBe(false);
  });

  it('does not run a local model for a task that the server does not list for it', () => {
    const local = STATUS.local_models!.map(model =>
      model.id === 'minicpm5-2b' ? { ...model, available: true } : model
    );
    const status = { ...STATUS, local_models: local };
    expect(modelAvailable(status, 'minicpm5-2b', 'labels')).toBe(true);
    expect(modelAvailable(status, 'minicpm5-2b', 'typed')).toBe(false);
  });

  it('always runs the rules, and a decision model when the server can reach it', () => {
    expect(modelAvailable(STATUS, 'rules', 'typed')).toBe(true);
    expect(modelAvailable(STATUS, 'decision:jev', 'typed')).toBe(false);
    expect(modelAvailable(STATUS, 'decision:solar-decide', 'typed')).toBe(true);
    expect(modelAvailable(STATUS, 'decision:solar-decide', 'ranking')).toBe(
      true
    );
    expect(modelAvailable(STATUS, 'decision:unknown', 'typed')).toBe(false);
    expect(modelAvailable(null, 'decision:solar-decide', 'typed')).toBe(false);
  });

  it('keeps a saved choice of Jev as the decision model it is', () => {
    const models = readModels({ typed: 'jev', ranking: 'jev' });
    expect(models.typed).toBe('decision:jev');
    expect(models.ranking).toBe('decision:jev');
  });

  it('turns a task off with its setting', () => {
    const models = { ...DEFAULT_MODELS, cells: 'off' };
    expect(aiReady(STATUS, models, 'cells')).toBe(false);
    expect(aiReady(STATUS, models, 'questions')).toBe(true);
  });
});

describe('choicesFor', () => {
  it('offers local models only for tasks that can use them', () => {
    expect(choicesFor(STATUS, 'cells').map(choice => choice.id)).toEqual([
      'remote',
      'off'
    ]);
    const labels = choicesFor({ ...STATUS, describe_tables: false }, 'labels');
    expect(labels.map(choice => [choice.id, choice.available])).toEqual([
      ['remote', false],
      ['gemma-4-e2b', true],
      ['minicpm5-2b', false],
      ['off', true]
    ]);
    expect(labels[0].reason).toBe(
      'turned off on the server: c.Whybook.describe_tables'
    );
    expect(labels[1].note).toBe(
      '2.8 GB; descriptions right for 25 of 32 test tables, headlines for 25, none false'
    );
    // A missing model the server can fetch, with where it comes from.
    expect(labels[2].download).toBe(1561);
    expect(labels[2].source).toBe('openbmb/MiniCPM5-2B-GGUF');
    // The local models go under the heading of their machine.
    expect(labels.map(choice => choice.group)).toEqual([
      undefined,
      LOCAL_GROUPS.recommended,
      LOCAL_GROUPS.smaller,
      undefined
    ]);
  });

  it('offers the models of the settings after the five, with their own note', () => {
    const custom = {
      ...STATUS,
      local_models: [
        ...STATUS.local_models!,
        {
          id: 'custom:llama-3.2-3b',
          label: 'Llama 3.2 3B',
          kind: 'local' as const,
          tier: 'custom' as const,
          size_mb: null,
          note: 'added in the settings; not measured',
          repo: 'ggml-org/Llama-3.2-3B-GGUF',
          available: false,
          reason: 'not downloaded',
          downloadable: true
        }
      ]
    };
    for (const task of ['labels', 'typed', 'ranking', 'questions'] as const) {
      const last = choicesFor(custom, task).find(
        choice => choice.id === 'custom:llama-3.2-3b'
      )!;
      expect(last.group).toBe(LOCAL_GROUPS.custom);
      // With no size known, Download shows none.
      expect([last.note, last.download]).toEqual([
        'added in the settings; not measured',
        0
      ]);
    }
  });

  it('offers for more questions every local model, with what was measured of each', () => {
    const questions = choicesFor(STATUS, 'questions');
    expect(questions.map(choice => choice.id)).toEqual([
      'remote',
      'gemma-4-e2b',
      'minicpm5-2b',
      'off'
    ]);
    expect(questions[1].note).toMatch(/about 45 s/);
    expect(questions[2].note).toBe(`1.6 GB; ${NOT_MEASURED}`);
  });

  it('offers the rules, the local models and the decision models for user questions', () => {
    const typed = choicesFor(STATUS, 'typed');
    // MiniCPM5 2B is not listed: the server leaves user questions off its tasks.
    expect(typed.map(choice => [choice.id, choice.available])).toEqual([
      ['rules', true],
      ['gemma-4-e2b', true],
      ['decision:jev', false],
      ['decision:solar-decide', true]
    ]);
    // Each local model with what it did on this task.
    expect(typed[1].note).toMatch(
      /the type of every user question: on 276 questions from public notebooks, 70% right/
    );
    expect(typed[2].reason).toBe(
      'needs an OpenRouter key: sign in with OpenRouter in the AI models panel'
    );
    // Each decision model with what it did, as Whybook asks it.
    expect(typed[3].label).toBe('Solar Decide by Upstage, remote');
    expect(typed[3].note).toMatch(
      /^the type of every user question, and a place for the answer that shows under the Ask button whenever it differs from the button's; .* the type was right for 84%, against 67% with the keywords alone; on 360 questions written for a place, a balanced accuracy of 71% for the place, against 43% with the first words alone$/
    );
    expect(typed[3].group).toBe(DECISION_GROUP);
    // Until the server answers, it lists no decision model.
    expect(
      choicesFor(null, 'typed').some(choice => isDecision(choice.id))
    ).toBe(false);
  });

  it('offers the rules, the remote model, the local models and the decision models for the order of questions', () => {
    const ranking = choicesFor(STATUS, 'ranking');
    expect(ranking.map(choice => [choice.id, choice.available])).toEqual([
      ['rules', true],
      ['remote', true],
      ['gemma-4-e2b', true],
      ['minicpm5-2b', false],
      ['decision:jev', false],
      ['decision:solar-decide', true]
    ]);
    expect(ranking[4].note).toMatch(
      /^one choice over the offered questions; .* for 49% of them, against 57% with the rules, built in$/
    );
    expect(ranking[2].note).toMatch(/45% of them, against 57% with the rules/);
    // The remote model's prompt predicts the next question, as measured through OpenRouter.
    expect(ranking[1].note).toMatch(
      /48% of them with Claude Opus 5.5, .* against 57% with the rules/
    );
    // The rules' note says what they do; the measurement is in the help.
    expect(ranking[0].note).toBe(
      'Rules, then a learned order of the types of question.'
    );
    expect(ranking[0].measured).toMatch(
      /^Measured on 4,790 cells .* 52.4% of them, against 33.9% with the rules alone and 26.5% in a random order\.$/
    );
    // The rules are no model; a decision model without a key cannot run.
    expect(aiSummary(STATUS, { ...DEFAULT_MODELS, ranking: 'rules' })).toBe(
      'AI: remote'
    );
    expect(
      aiSummary(STATUS, { ...DEFAULT_MODELS, ranking: 'decision:jev' })
    ).toBe('AI: remote · 1 cannot run');
  });

  it('names the remote model when the server sets one', () => {
    const [remote] = choicesFor({ ...STATUS, remote_model: 'opus' }, 'cells');
    expect(remote.label).toBe('Remote AI model: opus');
    expect(remote.note).toMatch(/leave the machine$/);
  });

  it('says that the outputs of the cells leave the machine for an answer and for a review', () => {
    expect(choicesFor(STATUS, 'cells')[0].note).toMatch(
      /the code and text of the cells around it, and for a review in the Check-up the code of all cells, and the text of their outputs leave the machine$/
    );
  });

  it('leaves the outputs out of what leaves the machine while the data stays on it', () => {
    expect(
      choicesFor({ ...STATUS, keep_data_local: true }, 'cells')[0].note
    ).toMatch(
      /for a review in the Check-up the code of all cells leave the machine$/
    );
  });
});

describe('local decision models', () => {
  // A decision model that the server reads with the prompt of its card.
  const deciding: IServerStatus = {
    ...STATUS,
    local_models: [
      ...STATUS.local_models!,
      {
        id: 'jevk5-4b',
        label: 'JevK5 v0.3 (4B)',
        kind: 'local',
        tier: 'decision',
        size_mb: 2709,
        note: 'a decision model, read with the prompt of its card; Apache-2.0, trained on decisions that GPT-6 Luna wrote',
        repo: 'alibiserikbay/JevK5-GGUF',
        available: true,
        reason: null,
        downloadable: false,
        tasks: ['typed', 'ranking'],
        decision: true
      }
    ]
  };

  it('offers a local decision model for user questions and the order of questions alone', () => {
    for (const task of ['labels', 'cells', 'questions'] as const) {
      expect(
        choicesFor(deciding, task).some(choice => choice.id === 'jevk5-4b')
      ).toBe(false);
    }
    const typed = choicesFor(deciding, 'typed');
    expect(typed.map(choice => choice.id)).toEqual([
      'rules',
      'gemma-4-e2b',
      'jevk5-4b',
      'decision:jev',
      'decision:solar-decide'
    ]);
    const jevk5 = typed[2];
    expect([jevk5.label, jevk5.group, jevk5.available]).toEqual([
      'JevK5 v0.3 (4B), local',
      LOCAL_GROUPS.decision,
      true
    ]);
    expect(jevk5.note).toBe(
      "2.7 GB; the type of every user question, and a place for the answer that shows under the Ask button whenever it differs from the button's, read with the prompt of its card; on 276 questions from public notebooks, the type was right for 76%, against 67% with the keywords alone; on 360 questions written for a place, a balanced accuracy of 57.5% for the place, against 42.5% with the first words alone; about 4 s for the type and 6 s for the place on 6 CPU threads"
    );
    const ranking = choicesFor(deciding, 'ranking');
    expect(ranking.find(choice => choice.id === 'jevk5-4b')?.note).toMatch(
      /^2\.7 GB; one reading of the offered questions as lettered options, with its maker's prompt; .* for 52% of them, against 57% with the rules, built in; about 10 s a list on 6 CPU threads$/
    );
  });

  it('counts a local decision model as a decision model, which runs on this machine', () => {
    expect(isDecisionModel(deciding, 'jevk5-4b')).toBe(true);
    expect(isDecisionModel(deciding, 'decision:jev')).toBe(true);
    expect(isDecisionModel(deciding, 'gemma-4-e2b')).toBe(false);
    expect(isDecisionModel(deciding, 'rules')).toBe(false);
    // Until the server answers, a local id is no decision model.
    expect(isDecisionModel(null, 'jevk5-4b')).toBe(false);
    expect(
      aiSummary(deciding, {
        cells: 'off',
        questions: 'off',
        labels: 'off',
        typed: 'jevk5-4b'
      })
    ).toBe('AI: local');
  });
});

describe('H2O-Lightning-4B, a local decision model for user questions', () => {
  // As the server lists it while its llama-cpp-python is 0.3.36 or older.
  const h2o = {
    id: 'h2o-lightning-4b',
    label: 'H2O-Lightning-4B v1.1',
    kind: 'local' as const,
    tier: 'decision' as const,
    size_mb: 2709,
    note: "a decision model of H2O.ai, read with the prompt of its maker's shim; Apache-2.0",
    repo: 'h2oai/h2o-lightning-4b-gguf',
    available: false,
    reason:
      'needs a newer llama-cpp-python than 0.3.36, whose llama.cpp loads this file; the server has 0.3.35',
    downloadable: false,
    tasks: ['typed'],
    decision: true
  };
  const tooOld: IServerStatus = {
    ...STATUS,
    local_models: [...STATUS.local_models!, h2o]
  };
  const onlyTyped = (typed: string): ModelChoices => ({
    cells: 'off',
    questions: 'off',
    labels: 'off',
    typed
  });
  const choiceOf = (status: IServerStatus) =>
    choicesFor(status, 'typed').find(
      choice => choice.id === 'h2o-lightning-4b'
    )!;

  it('is offered for user questions alone, with what it measured', () => {
    for (const task of ['labels', 'cells', 'questions', 'ranking'] as const) {
      expect(
        choicesFor(tooOld, task).some(
          choice => choice.id === 'h2o-lightning-4b'
        )
      ).toBe(false);
    }
    const choice = choiceOf(tooOld);
    expect([choice.label, choice.group]).toEqual([
      'H2O-Lightning-4B v1.1, local',
      LOCAL_GROUPS.decision
    ]);
    expect(choice.note).toBe(
      "2.7 GB; the type of every user question, and a place for the answer that shows under the Ask button whenever it differs from the button's, read with the prompt of its maker's shim; on 276 questions from public notebooks, the type was right for 85.9%, against 67.4% with the keywords alone; on 360 questions written for a place, a balanced accuracy of 73.3% for the place, against 42.5% with the first words alone and 25% with a new cell every time; about 4 s for the type and 4 s for the place on 6 CPU threads"
    );
    expect(isDecisionModel(tooOld, 'h2o-lightning-4b')).toBe(true);
  });

  it("cannot be chosen or run while the server's llama-cpp-python is too old, and says why", () => {
    const choice = choiceOf(tooOld);
    // With nothing to download, ModelOptions disables the choice in the select.
    expect([choice.available, choice.download]).toEqual([false, null]);
    expect(choiceLabel(choice, 'rules')).toBe(
      'H2O-Lightning-4B v1.1, local (cannot run)'
    );
    // A choice saved before shows the server's reason under the select.
    expect(cannotRun(choice)).toBe(
      'Cannot run: needs a newer llama-cpp-python than 0.3.36, whose llama.cpp loads this file; the server has 0.3.35.'
    );
    expect(modelAvailable(tooOld, 'h2o-lightning-4b', 'typed')).toBe(false);
    expect(aiSummary(tooOld, onlyTyped('h2o-lightning-4b'))).toBe(
      'AI: local · 1 cannot run'
    );
  });

  it('runs once the server reports it available, for user questions alone', () => {
    const ready: IServerStatus = {
      ...STATUS,
      local_models: [
        ...STATUS.local_models!,
        { ...h2o, available: true, reason: null }
      ]
    };
    expect(choiceOf(ready).available).toBe(true);
    expect(modelAvailable(ready, 'h2o-lightning-4b', 'typed')).toBe(true);
    expect(modelAvailable(ready, 'h2o-lightning-4b', 'ranking')).toBe(false);
    expect(aiSummary(ready, onlyTyped('h2o-lightning-4b'))).toBe('AI: local');
  });
});

describe('aiSummary', () => {
  it('says where the data goes, and how many chosen models cannot run', () => {
    expect(aiSummary(STATUS, DEFAULT_MODELS)).toBe('AI: remote');
    expect(
      aiSummary(STATUS, { ...DEFAULT_MODELS, labels: 'gemma-4-e2b' })
    ).toBe('AI: remote and local');
    expect(
      aiSummary(STATUS, {
        cells: 'off',
        questions: 'off',
        labels: 'off',
        typed: 'rules'
      })
    ).toBe('AI: off');
    // A decision model runs away from the machine; without a key it cannot run.
    expect(
      aiSummary(STATUS, {
        cells: 'off',
        questions: 'off',
        labels: 'off',
        typed: 'decision:jev'
      })
    ).toBe('AI: remote · 1 cannot run');
    expect(
      aiSummary(STATUS, { ...DEFAULT_MODELS, labels: 'minicpm5-2b' })
    ).toBe('AI: remote and local · 1 cannot run');
  });
});

describe('no model connected', () => {
  // The server's status before the analyst connects a model: nothing is
  // wrong, and the remote choice waits.
  const unconnected: IServerStatus = {
    ...STATUS,
    claude_available: false,
    claude: {
      available: false,
      cli: null,
      credential: null,
      reason: 'no model is connected',
      setup: 'Connect one in the AI models panel.',
      provider: 'none',
      model: null,
      label: 'No model connected',
      local: false
    }
  };

  it('marks the remote choice as waiting, with no fault to fix', () => {
    const [remote] = choicesFor(unconnected, 'cells');
    expect(remote.available).toBe(false);
    expect(remote.waiting).toBe(true);
    expect(choicesFor(STATUS, 'cells')[0].waiting).toBe(false);
  });

  it('says in the status bar that no model is connected, and counts only the choices that cannot run', () => {
    expect(aiSummary(unconnected, DEFAULT_MODELS)).toBe(
      'AI: no model connected'
    );
    expect(
      aiSummary(unconnected, { ...DEFAULT_MODELS, labels: 'gemma-4-e2b' })
    ).toBe('AI: local · no model connected');
    expect(
      aiSummary(unconnected, { ...DEFAULT_MODELS, labels: 'minicpm5-2b' })
    ).toBe('AI: local · no model connected · 1 cannot run');
  });
});

describe('withDataPolicy', () => {
  it('keeps the data here by the setting, or by the server whatever the setting says', () => {
    expect(withDataPolicy(STATUS, false)).toBe(STATUS);
    expect(withDataPolicy(STATUS, true)?.keep_data_local).toBe(true);
    const fixed = { ...STATUS, keep_data_local: true };
    expect(withDataPolicy(fixed, false)).toBe(fixed);
    expect(withDataPolicy(null, true)).toBeNull();
  });

  it('takes the remote model from labels alone, and says so in the status bar', () => {
    const local = withDataPolicy(STATUS, true);
    const remote = (task: 'labels' | 'cells' | 'questions' | 'ranking') =>
      choicesFor(local, task).find(choice => choice.id === 'remote');
    expect(remote('labels')?.available).toBe(false);
    expect(remote('labels')?.reason).toMatch(
      /^the data stays on this machine, and the remote model would read the table/
    );
    // Cells, more questions and their order read names and kinds only.
    expect(remote('cells')?.available).toBe(true);
    expect(remote('questions')?.available).toBe(true);
    expect(remote('ranking')?.available).toBe(true);
    expect(
      aiReady(local, { ...DEFAULT_MODELS, labels: 'gemma-4-e2b' }, 'labels')
    ).toBe(true);
    expect(aiSummary(local, { ...DEFAULT_MODELS, labels: 'gemma-4-e2b' })).toBe(
      'AI: remote and local, data stays here'
    );
  });
});

describe('the remote model without a CLI or a credential', () => {
  const missing: IServerStatus = {
    ...STATUS,
    claude_available: false,
    claude: {
      available: false,
      cli: '/opt/claude',
      credential: null,
      reason:
        'the Claude Code CLI on the server has no credential: no ANTHROPIC_API_KEY and no login',
      setup:
        'Set ANTHROPIC_API_KEY where the server starts and restart it, or run claude in a terminal to log in, then reload the page.'
    }
  };

  it("cannot run, with the server's reason and one line on how to set it up", () => {
    expect(aiReady(missing, DEFAULT_MODELS, 'cells')).toBe(false);
    const remote = choicesFor(missing, 'cells')[0];
    expect(remote.available).toBe(false);
    expect(cannotRun(remote)).toBe(
      'Cannot run: the Claude Code CLI on the server has no credential: no ANTHROPIC_API_KEY and no login. Set ANTHROPIC_API_KEY where the server starts and restart it, or run claude in a terminal to log in, then reload the page.'
    );
  });

  it('names a model that cannot run as such in the list, but not the chosen one, whose reason shows under the select', () => {
    const remote = choicesFor(missing, 'labels')[0];
    // The chosen option fills the select: "(cannot run)" was cut to "(car".
    expect(choiceLabel(remote, 'remote')).toBe('Remote AI model');
    expect(choiceLabel(remote, 'off')).toBe('Remote AI model (cannot run)');
  });
});

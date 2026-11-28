import type { JupyterFrontEnd } from '@jupyterlab/application';
import { ReactWidget } from '@jupyterlab/ui-components';
import type { ISignal } from '@lumino/signaling';
import type { Widget } from '@lumino/widgets';
import * as React from 'react';

import { agentRunIcon, exploredIcon, parallelIcon } from '../icons';
import type { EpiModel } from '../model/epimodel';
import { aiSummary, modelName, TASKS } from '../model/models';
import type { AgentRuns } from '../model/runs';
import type { CurrentModel } from '../widgets';
import { useCurrent } from '../widgets';
import { PARALLEL_HELP, ProgressBar, useModel } from './common';
import { coverage } from './exploration';

/** Render again each time a signal fires. */
function useSignal(signal: ISignal<unknown, unknown> | null): void {
  const [, setVersion] = React.useState(0);
  React.useEffect(() => {
    if (!signal) {
      return;
    }
    const update = () => setVersion(value => value + 1);
    signal.connect(update);
    return () => {
      signal.disconnect(update);
    };
  }, [signal]);
}

/** The frames whose columns the cells read: an array or a Series has none. */
function exploredRows(model: EpiModel) {
  return model.unsupported('analysis')
    ? []
    : coverage(model).filter(row => row.name !== null && !row.dims);
}

/** The text that the item of the parallel runs gives in words. */
function parallelTitle(model: EpiModel): string {
  const jobs = model.jobs;
  if (jobs.parallel === false) {
    return (
      jobs.serialReason ??
      'This kernel has no subshells: branches run one after another in the main shell'
    );
  }
  const queued = jobs.queued ? `, ${jobs.queued} queued` : '';
  return `${jobs.busy} of ${jobs.capacity} parallel runs busy${queued}. ${PARALLEL_HELP}`;
}

function MenuStatusItems(props: {
  current: CurrentModel;
  runs: AgentRuns | null;
  onExplore: () => void;
}): JSX.Element | null {
  const { runs, onExplore } = props;
  const model = useCurrent(props.current);
  useModel(model);
  useSignal(runs?.changed ?? null);
  if (!model) {
    return null;
  }
  const jobs = model.jobs;
  const longest = jobs.longest;
  const rows = exploredRows(model);
  const going = runs?.going().length ?? 0;
  const off = model.aiOff();
  const status = model.policyStatus;
  const models = model.settings.models;
  const tasks = TASKS.map(
    task => `${task.label}: ${modelName(status, models[task.id])}`
  ).join('\n');
  const explored = rows
    .slice(0, 3)
    .map(row => `${row.used} of ${row.total} columns of ${row.name}`)
    .join(', ');
  return (
    <>
      <span
        className="jp-Epi-menustatus-item jp-Epi-menustatus-parallel"
        title={parallelTitle(model)}
      >
        <parallelIcon.react tag="span" className="jp-Epi-menustatus-icon" />
        {jobs.parallel === false ? 'off' : `${jobs.busy}/${jobs.capacity}`}
        {jobs.queued ? ` +${jobs.queued}` : ''}
      </span>
      {longest && (
        <span className="jp-Epi-menustatus-item" title={longest.text}>
          <ProgressBar value={longest.progress} label={longest.text} />
        </span>
      )}
      {rows.length > 0 && (
        <button
          className="jp-Epi-menustatus-item jp-Epi-menustatus-explored"
          title={`Explored: ${explored}. Open the Exploration panel.`}
          onClick={onExplore}
        >
          <exploredIcon.react tag="span" className="jp-Epi-menustatus-icon" />
          {`${rows[0].used}/${rows[0].total}`}
        </button>
      )}
      <button
        className={`jp-Epi-menustatus-item jp-Epi-menustatus-ai${off ? '' : ' jp-mod-ready'}`}
        title={`${aiSummary(status, models)}${off ? `: ${off.reason}` : ''}\n${tasks}\nOpen the AI models panel.`}
        onClick={() => model.requestModelsPanel()}
      >
        AI
        <span className="jp-Epi-menustatus-dot" aria-hidden="true" />
      </button>
      {going > 0 && (
        <button
          className="jp-Epi-menustatus-item jp-Epi-menustatus-agents"
          title={`${going === 1 ? 'An agent works' : `${going} agents work`}. Its strip on the bench has Stop, and the Exploration panel lists the runs.`}
          onClick={onExplore}
        >
          <agentRunIcon.react tag="span" className="jp-Epi-menustatus-icon" />
          {going}
        </button>
      )}
    </>
  );
}

/**
 * Whybook's status in the menu bar of Jupyter Notebook 7, which has no
 * status bar: the parallel runs, the progress of the longest job, the
 * columns explored, the AI models and the agents' runs, each an icon and a
 * number, with the words in its tooltip. It shows while Whybook is in the
 * main area.
 */
export class MenuStatus extends ReactWidget {
  constructor(private _options: MenuStatus.IOptions) {
    super();
    this.addClass('jp-Epi-statusbar');
    this.addClass('jp-Epi-menustatus');
    _options.shell.currentChanged?.connect(this._onCurrentChanged, this);
    this._onCurrentChanged();
  }

  render(): JSX.Element {
    const { current, runs, onExplore } = this._options;
    return (
      <MenuStatusItems current={current} runs={runs} onExplore={onExplore} />
    );
  }

  dispose(): void {
    this._options.shell.currentChanged?.disconnect(
      this._onCurrentChanged,
      this
    );
    super.dispose();
  }

  private _onCurrentChanged(): void {
    const { shell, isWhybook } = this._options;
    this.setHidden(!isWhybook(shell.currentWidget));
  }
}

export namespace MenuStatus {
  export interface IOptions {
    shell: JupyterFrontEnd.IShell;
    current: CurrentModel;
    /** The agents' runs of every open notebook, or null without them. */
    runs: AgentRuns | null;
    /** Whether a widget of the main area is a Whybook view. */
    isWhybook: (widget: Widget | null) => boolean;
    /** Open the Exploration panel. */
    onExplore: () => void;
  }
}

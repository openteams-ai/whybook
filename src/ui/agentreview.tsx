import { PathExt } from '@jupyterlab/coreutils';
import { Button } from '@jupyterlab/ui-components';
import * as React from 'react';

import type { IAgentRun } from '../model/agent';
import {
  REVIEW_QUESTION,
  REVIEW_WORD,
  VERDICT_TEXT
} from '../model/agentreview';
import type { EpiModel } from '../model/epimodel';
import { writtenBy } from '../model/writtenby';
import type { IFindingNumber, IFindingRecord } from '../tokens';
import { LinkedText } from './agent';
import {
  AITag,
  CodeText,
  ProgressBar,
  aiOffReason,
  useModel,
  useSeconds
} from './common';

/** The run of a review that goes on, or that ended without findings since the view opened. */
function reviewRun(model: EpiModel): IAgentRun | null {
  return model.agentRuns.filter(run => run.review && !run.past).pop() ?? null;
}

/** What the agent does now: "9 cells so far: The effect of arm B per patient". */
function progressText(run: IAgentRun, seconds: number | null): string {
  const cells = run.steps.reduce((sum, step) => sum + step.cells.length, 0);
  const step = run.steps[run.steps.length - 1];
  const count = cells === 1 ? '1 cell so far' : `${cells} cells so far`;
  return `${count}, ${Math.round(seconds ?? 0)} s${step ? `: ${step.title}` : ''}`;
}

/**
 * "Which choices change the results?" in the Check-up (design iteration
 * 1.179): an agent runs other analyses in a notebook of its own. Its findings
 * show here, those that change a result first, each with the number under
 * both choices. The notebook keeps the findings of the last review, which
 * are all that shows without a model.
 */
export function ReviewByAgent(props: { model: EpiModel }): JSX.Element | null {
  const { model } = props;
  useModel(model);
  const run = reviewRun(model);
  const busy = run?.state === 'starting' || run?.state === 'working';
  const seconds = useSeconds(run?.started, busy);
  const last = model.lastReview();
  const noModel = aiOffReason(model) !== null;
  const off = model.reviewOff();
  const made = run?.notebooks?.[0]?.path;
  if (noModel && !run && !last?.review) {
    return null;
  }
  return (
    <div className="jp-Epi-next jp-Epi-checkup-question">
      <div className="jp-Epi-next-text">{REVIEW_QUESTION}</div>
      {!noModel && (
        <div className="jp-Epi-next-foot">
          <span className="jp-Epi-next-why">
            An agent makes the choices of this notebook another way, in a
            notebook of its own, and shows which results change
            <span className="jp-Epi-needs"> · needs AI · an agent</span>
          </span>
          <Button
            small
            className="jp-Epi-button jp-mod-styled jp-mod-accept"
            disabled={!!off || busy}
            title={off ? `Not available: ${off}` : undefined}
            onClick={() => void model.askReview()}
          >
            {last ? 'Ask again' : 'Ask'}
          </Button>
        </div>
      )}
      {!noModel && off && !busy && (
        <div className="jp-Epi-caption">Not available: {off}.</div>
      )}
      {run && busy && (
        <div className="jp-Epi-checkup-asking" role="status">
          <ProgressBar
            value={null}
            label="An agent reviews the notebook"
            wide
          />
          <span className="jp-Epi-caption">
            {progressText(run, seconds)}
            {made && (
              <>
                {' · '}
                <NotebookLink model={model} path={made} />
              </>
            )}
          </span>
          <Button
            small
            minimal
            className="jp-Epi-button jp-Epi-review-stop"
            onClick={() => model.stopAgent(run)}
          >
            Stop
          </Button>
        </div>
      )}
      {run?.state === 'failed' && run.error && (
        <div className="jp-Epi-error">{run.error}</div>
      )}
      {run?.state === 'stopped' && (
        <div className="jp-Epi-caption">
          The review stopped before it had findings
          {made && (
            <>
              {'. Its cells are in '}
              <NotebookLink model={model} path={made} />
            </>
          )}
          .
        </div>
      )}
      {last?.review && !busy && (
        <Findings
          model={model}
          findings={last.review.findings}
          notebook={last.review.notebook}
          answer={last.review.answer}
          tag={
            <AITag
              by={{
                ...writtenBy(last.choice ?? 'remote', last.model),
                at: last.at
              }}
              verb="Found"
            />
          }
        />
      )}
    </div>
  );
}

function NotebookLink(props: { model: EpiModel; path: string }): JSX.Element {
  return (
    <button
      className="jp-Epi-link"
      onClick={() => void props.model.runs.host?.show(props.path)}
    >
      {PathExt.basename(props.path)}
    </button>
  );
}

/** The findings: those that change a result or stay open, then the ones that hold, folded. */
function Findings(props: {
  model: EpiModel;
  findings: IFindingRecord[];
  notebook: string;
  answer: string | null;
  tag: JSX.Element;
}): JSX.Element {
  const { model, findings, notebook, answer, tag } = props;
  const rows = (items: IFindingRecord[]) => (
    <ul className="jp-Epi-review-findings">
      {items.map((finding, index) => (
        <Finding
          key={index}
          model={model}
          finding={finding}
          notebook={notebook}
        />
      ))}
    </ul>
  );
  const holds = findings.filter(finding => finding.verdict === 'holds');
  const others = findings.filter(finding => finding.verdict !== 'holds');
  return (
    <div className="jp-Epi-review">
      {answer && (
        <div className="jp-Epi-review-answer">
          <LinkedText
            model={model}
            run={{ notebooks: [{ path: notebook, label: REVIEW_WORD }] }}
            text={answer}
          />{' '}
          {tag}
        </div>
      )}
      {others.length > 0 && rows(others)}
      {holds.length > 0 && (
        <details open={!others.length}>
          <summary className="jp-Epi-caption">
            {holds.length === 1
              ? '1 check in which the result holds'
              : `${holds.length} checks in which the result holds`}
          </summary>
          {rows(holds)}
        </details>
      )}
      <div className="jp-Epi-caption">
        Every check is in <NotebookLink model={model} path={notebook} />
      </div>
    </div>
  );
}

/** One finding: its question and verdict, the number under each choice, and what it means. */
function Finding(props: {
  model: EpiModel;
  finding: IFindingRecord;
  notebook: string;
}): JSX.Element {
  const { model, finding, notebook } = props;
  const side = (heading: string, choice: string, value: IFindingNumber) => (
    <tr>
      <th scope="row">{heading}</th>
      <td>
        <span className="jp-Epi-review-number">
          {value.text ?? 'no number'}
        </span>{' '}
        <NumberCell model={model} value={value} notebook={notebook} />
        <div className="jp-Epi-review-choice">{choice}</div>
      </td>
    </tr>
  );
  return (
    <li className={`jp-Epi-review-finding jp-mod-${finding.verdict}`}>
      <div className="jp-Epi-review-question">
        <CodeText text={finding.question} />
      </div>
      <div className="jp-Epi-review-verdict">
        {VERDICT_TEXT[finding.verdict]}
        {finding.estimate && `: ${finding.estimate}`}
      </div>
      <table className="jp-Epi-review-sides">
        <tbody>
          {side('Now', finding.choice, finding.first)}
          {side('Instead', finding.other, finding.second)}
        </tbody>
      </table>
      {finding.why && (
        <div className="jp-Epi-caption">
          <CodeText text={finding.why} />
        </div>
      )}
    </li>
  );
}

/** The cell that prints a number of a finding, in this notebook or in the review's. */
function NumberCell(props: {
  model: EpiModel;
  value: IFindingNumber;
  notebook: string;
}): JSX.Element | null {
  const { model, value, notebook } = props;
  if (!value.cell) {
    return null;
  }
  const review = value.in === 'review';
  // The label as it is now: a cell that ran again has another number.
  const cell = value.cell_id && !review ? model.cell(value.cell_id) : null;
  const label = review
    ? `${REVIEW_WORD} ${value.cell}`
    : (cell?.label ?? value.cell);
  const gone = !review && !cell;
  return (
    <>
      <button
        className="jp-Epi-link"
        disabled={gone}
        title={
          gone
            ? 'The cell is gone'
            : review
              ? `Show the cell in ${PathExt.basename(notebook)}`
              : 'Show the cell'
        }
        onClick={() =>
          review
            ? void model.runs.host?.show(notebook, value.cell_id)
            : model.showCell(value.cell_id!)
        }
      >
        {label}
      </button>
      {value.found === false && (
        <span
          className="jp-Epi-review-unchecked"
          title="The output of the cell does not print this number"
        >
          {' '}
          not in the output
        </span>
      )}
    </>
  );
}

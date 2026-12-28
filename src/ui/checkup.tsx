/**
 * The Check-up section at the end of the Exploration panel (design iterations
 * 1.67, 1.68 (D) and 1.70), which the plugin of ../checkup.ts adds to the
 * view.
 */
import {
  Button,
  caretDownIcon,
  caretRightIcon
} from '@jupyterlab/ui-components';
import * as React from 'react';

import { checkupIcon } from '../icons';
import { REVIEW_QUESTION } from '../model/agentreview';
import type {
  Checkup,
  ICheckupFinding,
  ICheckupQuestion,
  ReviewDepth
} from '../model/checkup';
import { CHECKUP_GROUPS, checkupOf, checkupQuestions } from '../model/checkup';
import type { EpiModel } from '../model/epimodel';
import { plainText } from '../model/inlinecode';
import type { IOption } from '../tokens';
import { ReviewByAgent } from './agentreview';
import {
  AITag,
  CodeText,
  HelpButton,
  ProgressBar,
  aiOffReason,
  flash,
  scrollBehavior,
  stageText,
  useModel,
  useSeconds,
  withPanelLink
} from './common';
import { Segmented } from './segmented';

/** Draw again when the check-up changes. */
function useCheckup(checkup: Checkup): void {
  const [, setVersion] = React.useState(0);
  React.useEffect(() => {
    const update = () => setVersion(value => value + 1);
    checkup.changed.connect(update);
    return () => {
      checkup.changed.disconnect(update);
    };
  }, [checkup]);
}

/**
 * The Check-up section: one folded line at the end of the Exploration
 * panel, with the day of the last check-up in grey, and no note before the
 * first. Open, it shows what the rules find in four groups, and the
 * questions that a model or an agent answers, each with Ask. Nothing in it
 * moves, counts or takes a colour until the analyst opens it (1.70).
 *
 * Its head shows the icon of the Check-up beside the name, the icon that a
 * notebook's tab fades into (1.68). Opened from the tab, the section comes
 * into sight and is outlined for a moment, so that the eye finds it.
 */
export function CheckupSection(props: { model: EpiModel }): JSX.Element {
  const { model } = props;
  useModel(model);
  const checkup = checkupOf(model);
  useCheckup(checkup);
  const ref = React.useRef<HTMLDivElement>(null);
  const open = checkup.isOpen;
  React.useEffect(() => {
    const section = ref.current;
    if (open && checkup.takeReveal() && section) {
      section.scrollIntoView({
        block: 'start',
        behavior: scrollBehavior()
      });
      flash(section);
    }
  });
  const note = checkup.note();
  const Icon = open ? caretDownIcon : caretRightIcon;
  return (
    <div className="jp-Epi-block jp-Epi-checkup" ref={ref}>
      <button
        className="jp-Epi-block-head jp-Epi-checkup-head"
        aria-expanded={open}
        onClick={() => checkup.toggle()}
      >
        <span className="jp-Epi-checkup-title">
          <Icon.react tag="span" className="jp-Epi-checkup-caret" />
          <checkupIcon.react tag="span" className="jp-Epi-checkup-icon" />
          <span>Check-up</span>
        </span>
        {note.text && (
          <span
            className={`jp-Epi-section-count${note.hint ? ' jp-mod-hint' : ''}`}
            title={note.title}
          >
            {note.text}
          </span>
        )}
      </button>
      {open && <CheckupBody checkup={checkup} />}
    </div>
  );
}

/** The four groups of 1.67, with what the rules find now. */
function CheckupBody(props: { checkup: Checkup }): JSX.Element {
  const { checkup } = props;
  const model = checkup.model;
  const found = checkup.findings();
  // A kernel of another language: the view reads no names of its cells.
  const unread = model.unsupported('analysis');
  const questions = [...checkupQuestions.values()];
  return (
    <div className="jp-Epi-checkup-body">
      {CHECKUP_GROUPS.map(group => {
        const findings = found[group.id];
        // Run times, and the questions that reproduce the notebook in
        // another kernel, need no names read from the cells.
        const needsNames = group.id !== 'speed' && group.id !== 'reproduce';
        const note = unread && needsNames ? unread : found.notes[group.id];
        return (
          <section key={group.id} className="jp-Epi-checkup-group">
            <div className="jp-Epi-checkup-name">{group.label}</div>
            {!unread || !needsNames ? (
              <Findings model={model} findings={findings} />
            ) : null}
            {note && <div className="jp-Epi-caption">{note}</div>}
            {(group.id === 'review' || group.id === 'gaps') &&
              found.repeated[group.id] > 0 &&
              !unread && (
                <div className="jp-Epi-caption">
                  Worth asking next suggests {found.repeated[group.id]} more.
                </div>
              )}
            {questions
              .filter(question => question.group === group.id)
              .map(question => (
                <AddedQuestion
                  key={question.id}
                  model={model}
                  question={question}
                />
              ))}
            {group.id === 'review' && (
              <>
                <ReviewerQuestion checkup={checkup} />
                <ReviewByAgent model={model} />
                <NeedsModel model={model} />
              </>
            )}
          </section>
        );
      })}
    </div>
  );
}

/** What the rules found in a group: a click on a line shows its cell. */
function Findings(props: {
  model: EpiModel;
  findings: ICheckupFinding[];
}): JSX.Element | null {
  const { model, findings } = props;
  if (!findings.length) {
    return null;
  }
  return (
    <ul className="jp-Epi-checkup-found">
      {findings.map(finding => (
        <li key={finding.id}>
          {finding.cellId ? (
            <button
              className="jp-Epi-checkup-line"
              title="Show the cell"
              onClick={() => model.showCell(finding.cellId!)}
            >
              {finding.text}
            </button>
          ) : (
            <span className="jp-Epi-checkup-line">{finding.text}</span>
          )}
        </li>
      ))}
    </ul>
  );
}

/**
 * In place of the questions that need an AI model, while none is connected:
 * how to connect one. A page with no Whybook server has nothing to connect.
 */
function NeedsModel(props: { model: EpiModel }): JSX.Element | null {
  const { model } = props;
  const setup = model.aiOff()?.setup;
  return setup ? (
    <div className="jp-Epi-caption">
      An AI model can answer more questions here, such as “{REVIEW_QUESTION}”{' '}
      {withPanelLink(model, setup)}
    </div>
  ) : null;
}

/**
 * A question of the check-up that a model or an agent answers: what answers
 * it, what it costs, and Ask. With `onAsk` null, its last answer alone shows.
 */
function QuestionCard(props: {
  text: string;
  how: string;
  cost: string;
  needsAI: boolean;
  /** Why Ask is off, or null. */
  off: string | null;
  onAsk: (() => void) | null;
  /** The words of the button: Ask, or Ask again once it answered. */
  askLabel?: string;
  /** What the analyst chooses for the call: its control, and what the choice does, beside Ask. */
  choice?: { control: JSX.Element; does: string } | null;
  children?: React.ReactNode;
}): JSX.Element {
  const { off, choice } = props;
  const how = (
    <span className="jp-Epi-next-why">
      {props.how}
      <span className={props.needsAI ? 'jp-Epi-needs' : undefined}>
        {' '}
        · {props.cost}
      </span>
    </span>
  );
  return (
    <div className="jp-Epi-next jp-Epi-checkup-question">
      <div className="jp-Epi-next-text">
        <CodeText text={props.text} />
      </div>
      {props.onAsk && (
        <>
          {choice && how}
          {choice?.control}
          <div className="jp-Epi-next-foot">
            {choice ? (
              <span className="jp-Epi-next-why">{choice.does}</span>
            ) : (
              how
            )}
            <Button
              small
              className="jp-Epi-button jp-mod-styled jp-mod-accept"
              disabled={!!off}
              title={off ?? undefined}
              onClick={props.onAsk}
            >
              {props.askLabel ?? 'Ask'}
            </Button>
          </div>
        </>
      )}
      {props.children}
    </div>
  );
}

/**
 * A question that another part of the view answers, such as "Would I get
 * the same results in R?", which the agent of 1.69 answers in a notebook of
 * its own. One that needs AI does not show without a model.
 */
function AddedQuestion(props: {
  model: EpiModel;
  question: ICheckupQuestion;
}): JSX.Element | null {
  const { model, question } = props;
  // A question without words for this notebook does not show: "Would I get
  // the same results in R?" shows in the notebooks it is offered for.
  const text = question.text(model);
  if (!text || (question.needsAI && aiOffReason(model))) {
    return null;
  }
  return (
    <QuestionCard
      text={text}
      how={question.how}
      cost={question.cost}
      needsAI={question.needsAI}
      off={null}
      onAsk={() => question.ask(model)}
    />
  );
}

const REVIEWER_QUESTION = 'What would a reviewer ask?';

const REVIEW_DEPTH = 'Review depth';

interface IReviewStep {
  value: ReviewDepth;
  label: string;
  does: string;
  /** What it does when the model reads the outputs, if that differs. */
  doesWithOutputs?: string;
  time: string;
}

/** The steps of "Review depth" (design iteration 1.183): what each does, and how long it takes. */
const REVIEW_STEPS: IReviewStep[] = [
  {
    value: 'quick',
    label: 'Quick',
    does: 'Thinks briefly and asks up to 5 questions',
    time: 'about 10 s'
  },
  {
    value: 'thorough',
    label: 'Thorough',
    does: 'Thinks longer and asks up to 15 questions',
    time: 'about 20 s'
  },
  {
    value: 'max',
    label: 'Max',
    does: 'Thinks longest and asks up to 15 questions',
    doesWithOutputs:
      'Thinks longest, reads more output and asks up to 15 questions',
    time: 'about 10 minutes'
  }
];

function stepWords(step: IReviewStep, outputs: boolean): string {
  const does = (outputs && step.doesWithOutputs) || step.does;
  return `${does} · ${step.time}`;
}

/**
 * "Review depth": one of the three steps, for the next call. While a call
 * works, its step shows and does not change.
 */
function ReviewDepthChoice(props: {
  checkup: Checkup;
  depth: ReviewDepth;
  outputs: boolean;
}): JSX.Element {
  const { checkup, depth, outputs } = props;
  const [help, setHelp] = React.useState(false);
  const helpText = outputs
    ? 'How long the model thinks, how many questions it asks, and how much of the outputs it reads.'
    : 'How long the model thinks, and how many questions it asks.';
  return (
    <>
      <div className="jp-Epi-checkup-choice">
        <span className="jp-Epi-tasklabel">
          {REVIEW_DEPTH}
          <HelpButton
            label={REVIEW_DEPTH}
            text={helpText}
            open={help}
            onToggle={() => setHelp(!help)}
          />
        </span>
        <Segmented
          label={REVIEW_DEPTH}
          value={depth}
          options={REVIEW_STEPS.map(step => ({
            value: step.value,
            label: step.label,
            title: stepWords(step, outputs)
          }))}
          disabled={checkup.review.status === 'asking'}
          onChange={value => checkup.setReviewDepth(value)}
        />
      </div>
      {help && <div className="jp-Epi-help-text">{helpText}</div>}
    </>
  );
}

/** The last code cells that a local model reads: LOCAL_CELLS of whybook/server/questions/review.py. */
const LOCAL_REVIEW_CELLS = 12;

/**
 * What the model of the reviewer's question reads. The outputs stay on this
 * machine when the data does, unless the connected model runs here too.
 */
function reviewReads(checkup: Checkup, outputs: boolean): string {
  if (checkup.hasLocalReviewer) {
    return `A model on this machine reads the last ${LOCAL_REVIEW_CELLS} code cells: their titles, and the start of their code and of what they print`;
  }
  if (!outputs) {
    return 'A model reads the code and the titles of all code cells; the outputs stay on this machine';
  }
  const here = checkup.model.status?.claude?.local ? ' on this machine' : '';
  return `A model${here} reads the code and the titles of all code cells, and what they print; long outputs are cut`;
}

/**
 * "What would a reviewer ask?": one call to the model that writes cells and
 * answers, when the analyst presses Ask, at the review depth chosen beside
 * it. Its questions show under it, each asked with one click as other
 * questions of the view are. Without a model, only the questions that the
 * notebook keeps show.
 */
function ReviewerQuestion(props: { checkup: Checkup }): JSX.Element | null {
  const { checkup } = props;
  const model = checkup.model;
  const review = checkup.review;
  const asking = review.status === 'asking';
  const seconds = useSeconds(review.started ?? undefined, asking);
  const off = asking ? 'The model is asking' : checkup.reviewOff();
  const noModel = !asking && !!checkup.reviewModelOff() && !!aiOffReason(model);
  if (noModel && !review.questions.length) {
    return null;
  }
  const outputs = !model.keepDataLocal || !!model.status?.claude?.local;
  const step = REVIEW_STEPS.find(item => item.value === checkup.reviewDepth);
  return (
    <QuestionCard
      text={REVIEWER_QUESTION}
      how={reviewReads(checkup, outputs)}
      cost="needs AI · one call"
      needsAI
      off={off}
      onAsk={noModel ? null : () => void checkup.askReviewer()}
      askLabel={review.status === 'done' ? 'Ask again' : 'Ask'}
      choice={
        step && {
          control: (
            <ReviewDepthChoice
              checkup={checkup}
              depth={step.value}
              outputs={outputs}
            />
          ),
          does: stepWords(step, outputs)
        }
      }
    >
      {asking && (
        <div className="jp-Epi-checkup-asking" role="status">
          <ProgressBar value={null} label="A model asks as a reviewer" wide />
          <span className="jp-Epi-caption">
            {stageText(review.stage, seconds)}
          </span>
        </div>
      )}
      {!asking && !noModel && off && (
        <div className="jp-Epi-caption">{off}</div>
      )}
      {review.status === 'failed' && review.error && review.error !== off && (
        <div className="jp-Epi-error">{review.error}</div>
      )}
      {review.status === 'done' && review.questions.length === 0 && (
        <div className="jp-Epi-caption">
          The model asked nothing more <AITag by={review.by} verb="Asked" />
        </div>
      )}
      {review.questions.length > 0 && (
        <ReviewList checkup={checkup} questions={review.questions} />
      )}
    </QuestionCard>
  );
}

/** The reviewer's questions that show before a click. */
const FIRST_QUESTIONS = 5;

/** The questions that a model asked as a reviewer: the first ones, and the others on a click. */
function ReviewList(props: {
  checkup: Checkup;
  questions: IOption[];
}): JSX.Element {
  const { checkup, questions } = props;
  const others = questions.slice(FIRST_QUESTIONS);
  const open = checkup.isReviewUnfolded;
  const Icon = open ? caretDownIcon : caretRightIcon;
  const rows = (options: IOption[]) => (
    <ul className="jp-Epi-checkup-review">
      {options.map(option => (
        <ReviewRow key={option.id} model={checkup.model} option={option} />
      ))}
    </ul>
  );
  return (
    <>
      {rows(questions.slice(0, FIRST_QUESTIONS))}
      {others.length > 0 && (
        <button
          type="button"
          className="jp-Epi-checkup-more"
          title="The model puts the most important questions first"
          aria-expanded={open}
          onClick={() => checkup.toggleReview()}
        >
          <Icon.react tag="span" className="jp-Epi-checkup-caret" />
          {open ? 'Hide' : 'Show'} {others.length}
          {open ? '' : ' more'} question{others.length === 1 ? '' : 's'}
        </button>
      )}
      {others.length > 0 && open && rows(others)}
    </>
  );
}

/**
 * A question that the model asked as a reviewer: its words with the AI tag,
 * the cell it is about and why, and Ask, which asks it as the view's other
 * questions are asked. Without a model, it has no Ask.
 */
function ReviewRow(props: { model: EpiModel; option: IOption }): JSX.Element {
  const { model, option } = props;
  const off = aiOffReason(model);
  const cell = option.placement?.cell
    ? model.cell(option.placement.cell)
    : null;
  return (
    <li className="jp-Epi-checkup-asked">
      <span className="jp-Epi-checkup-asked-text">
        <span className="jp-Epi-ai">
          <CodeText text={option.text} />
        </span>{' '}
        <AITag by={option.by} verb="Asked" />
      </span>
      <span className="jp-Epi-next-foot">
        <span className="jp-Epi-next-why">
          {cell ? `About ${cell.label}. ` : ''}
          {option.effect}
        </span>
        {!off && (
          <Button
            small
            minimal
            className="jp-Epi-button"
            aria-label={`Ask: ${plainText(option.text)}`}
            onClick={() => void model.apply(option)}
          >
            Ask
          </Button>
        )}
      </span>
    </li>
  );
}

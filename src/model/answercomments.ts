/**
 * Answers whose text holds what they assume: a Markdown cell with the
 * question as its heading, the comment `<!-- answer ID by AGENT -->` and a
 * list of the assumptions. Whybook Groundwork writes them, and a person can
 * type one. The code cells below it answer the question.
 */
import type { ICellModel } from '@jupyterlab/cells';

import type { IEpiCellMeta } from '../tokens';
import { readQuestion } from './asked';

/** What Whybook reads in the text of an answer. */
export interface ICommentedAnswer {
  id: string;
  question: string;
  /** The program that wrote the answer, when the comment names one. */
  agent?: string;
  /** What it assumes, with the objections of others. */
  assumptions: string[];
  /** The lines of the checks that the analyst keeps an assumption against. */
  kept: string[];
  /** The ID of the split question that this answers one task of. */
  taskOf?: string;
  /** Set for an answer in words or a split question, which has no code of its own. */
  isInWords?: true;
}

/** What the text cells above a code cell say about it. */
export interface IAnswerAbove {
  /** The answer that the cell belongs to. */
  answer: ICommentedAnswer;
  /** The text with the question: for one task, that of the whole question. */
  asked: ICommentedAnswer;
  /** The lines that its cells printed with the word false. */
  evidence: string;
}

/** What tells whether a cell belongs to the answer above it. */
export interface IAnswerCell {
  type: string;
  source: string;
  meta: IEpiCellMeta;
  /** The answer that the text of the cell holds. */
  answer: ICommentedAnswer | null;
  /** The ID of the answer that the cell's own metadata names. */
  answerTo?: string;
  /** The lines that the cell printed with the word false. */
  evidence?: string;
}

/** The key of Groundwork's cell metadata, and the start of its question IDs. */
const GROUNDWORK_KEY = 'groundwork';

/** The ID of the answer that the metadata of a code cell names. */
export function answerTo(cell: ICellModel): string | undefined {
  const groundwork = cell.getMetadata(GROUNDWORK_KEY) as
    { answer_to?: string } | undefined;
  return groundwork?.answer_to;
}

/** The lines of an output that can say that the data disagree. */
export function falseLines(output: string): string {
  return output
    .split('\n')
    .filter(line => /false/i.test(line))
    .join('\n');
}

const ANSWER =
  /<!-- *answer +([\w-]+)(?: +by +(.+?))?(?:, asked (?:in the chat|outside JupyterLab))? *-->/;
/** The answer for one task of a question that an agent split. */
const TASK = /<!-- *task +(.+) +of +([\w-]+)(?: +by +(.+?))? *-->/;
const HEADING = /^#{1,6} +(.*)$/m;
const LIST_ITEM = /^[-*+] +(.*)$/;
/** What can follow the words of an assumption on its line. */
const AFTER_WORDS = / *<!--| \*Changed from: /;
const DISPUTE =
  /^> (Disputed by .+?: .*) <!-- *dispute open *-->$|^> .*<!-- *dispute resolved *-->$/gm;
const KEPT = /<!-- *kept: *(.*?) *-->/g;
const ASSUMES = /^\*\*Assumes:\*\*$/m;
const ITEMS = /^[-*+] .*(?:\n[ \t]+.*)*/gm;
const ITEM_WITH_COMMENT = /^[-*+] .*(?:\n[ \t]+.*)*?<!--/m;
/** What a text can have beside the words of an answer. */
const NOT_WORDS = [
  HEADING,
  DISPUTE,
  /^>$/gm,
  /^Builds on: .*<!-- *from .*$/m,
  /<!--[^]*?-->/g
];

/** The answer in the text of a Markdown cell, or null for any other text. */
export function readAnswer(source: string): ICommentedAnswer | null {
  const [, task, whole, taskAgent] = TASK.exec(source) ?? [];
  const [, id, agent] = task
    ? [task, `${whole}/${unhide(task)}`, taskAgent]
    : (ANSWER.exec(source) ?? []);
  const question = plain(HEADING.exec(source)?.[1] ?? '');
  if (!id || !question) {
    return null;
  }
  return {
    id,
    question,
    ...(agent ? { agent: unhide(agent) } : {}),
    assumptions: [
      ...listItems(source).map(item => plain(item.split(AFTER_WORDS)[0])),
      ...[...source.matchAll(DISPUTE)].flatMap(([, open]) =>
        open ? [plain(open)] : []
      )
    ],
    kept: [...source.matchAll(KEPT)].map(([, line]) => unhide(line)),
    ...(task ? { taskOf: whole } : {}),
    ...(canHaveCode(source, agent) ? {} : { isInWords: true as const })
  };
}

/** Whether code below a text can belong to it. Groundwork has the same rule. */
function canHaveCode(source: string, agent: string | undefined): boolean {
  if (/<!-- *tasks (?:in|below, table) /.test(source)) {
    return false;
  }
  if (ASSUMES.test(source) || ITEM_WITH_COMMENT.test(source)) {
    return true;
  }
  const words = NOT_WORDS.reduce(
    (text, part) => text.replace(part, ''),
    source
  );
  // An agent can answer in words with a list alone.
  const rest = agent ? words : words.replace(ITEMS, '');
  return rest.trim() === '';
}

/** A comment holds the characters that would end it in another form. */
function unhide(text: string): string {
  return text.replace(/--&gt;/g, '-->');
}

/** The first lines of the list items at the left edge, outside of comments. */
function listItems(source: string): string[] {
  const items: string[] = [];
  let inComment = false;
  for (const line of source.split('\n')) {
    const item = inComment ? null : LIST_ITEM.exec(line);
    if (item) {
      items.push(item[1]);
    }
    const opened = line.lastIndexOf('<!--');
    const closed = line.lastIndexOf('-->');
    inComment = opened > closed || (inComment && closed === -1);
  }
  return items;
}

const LETTER = '\\p{L}\\p{M}\\p{N}';
const WORDS = new RegExp(`[${LETTER}]+`, 'gu');
/** Between two words of a line. */
const GAP = `[^${LETTER}\\n]`;
/** Such as `False (`, and `np.False_` when Python shows the value itself. */
const FALSE = new RegExp(
  `^(?:np\\.)?false_?(?![${LETTER}_])(?:[\\s,;:]|[.\\p{Pd}]\\s)*`,
  'iu'
);
const IN_PARENTHESES = /^\(((?:[^()]|\([^()]*\))*)\)$/;
const LINE_END = /[ .,;]+$/;
/** Longer text does not go beside an assumption. */
const MAX_NUMBERS = 120;

/**
 * What the data say against an assumption. A cell that checks it prints its
 * words, a colon, False and the numbers. Groundwork has the same rule.
 */
function doubt(words: string, evidence: string, kept: string[]): string {
  const known = words.match(WORDS);
  if (!known) {
    return '';
  }
  // R numbers the values that it shows.
  const lines = new RegExp(
    `^(?:\\[\\d+\\])?${GAP}*${known.join(`${GAP}+`)}${GAP}*?:(.*)$`,
    'gimu'
  );
  for (const [, after] of evidence.matchAll(lines)) {
    // A text that the kernel shows as a value ends with a quote.
    const rest = after.trim().replace(/["']$/, '');
    const found = FALSE.exec(rest);
    if (found) {
      const numbers = numbersIn(rest.slice(found[0].length));
      const isKept = kept.includes(`${words}: ${rest}`);
      return ` (the data disagree${numbers && `: ${numbers}`}${isKept ? ', kept by the analyst' : ''})`;
    }
  }
  return '';
}

function numbersIn(text: string): string {
  const line = text.replace(/\s+/g, ' ').replace(LINE_END, '');
  const inside = IN_PARENTHESES.exec(line)?.[1] ?? line;
  const numbers = inside.replace(LINE_END, '');
  return numbers.length > MAX_NUMBERS ? '' : numbers;
}

/** The words that Markdown shows. Code between backticks stays as it is. */
function plain(text: string): string {
  return text
    .trim()
    .split(/(`[^`]+`)/)
    .map((part, index) =>
      index % 2 === 1
        ? part
        : // JupyterLab shows a dollar sign that has two backslashes.
          part.replace(/\\\\\$/g, '$').replace(/\\([!-/:-@[-`{-~])/g, '$1')
    )
    .join('');
}

/**
 * The answer that each cell belongs to, or null. The code cells whose
 * metadata names the answer belong to it. Without such a cell, the code
 * right below the text does, unless the text has the answer in words.
 */
export function answersAbove(cells: IAnswerCell[]): (IAnswerAbove | null)[] {
  const above: (IAnswerAbove | null)[] = cells.map(() => null);
  const starts = cells.flatMap((cell, index) => (cell.answer ? [index] : []));
  const byId = new Map(
    starts.map(start => [cells[start].answer!.id, cells[start].answer!])
  );
  starts.forEach((start, i) => {
    const answer = cells[start].answer!;
    const asked = byId.get(answer.taskOf ?? '') ?? answer;
    const below = cells.slice(start + 1, starts[i + 1]);
    const isNamed = below.some(cell => names(cell, answer.id));
    const end = below.findIndex(cell => cell.type !== 'code' || isOther(cell));
    const evidence = below
      .filter(cell => names(cell, answer.id))
      .map(cell => cell.evidence ?? '')
      .join('\n');
    below.forEach((cell, offset) => {
      const belongs = isNamed
        ? names(cell, answer.id)
        : !answer.isInWords &&
          (end === -1 || offset < end) &&
          cell.source.trim() !== '';
      if (belongs) {
        above[start + 1 + offset] = { answer, asked, evidence };
      }
    });
  });
  return above;
}

function questionId(id: string): string {
  return `${GROUNDWORK_KEY}:${id}`;
}

function names({ type, meta, answerTo }: IAnswerCell, id: string): boolean {
  const own = meta.question?.id ?? (answerTo && questionId(answerTo));
  return type === 'code' && own === questionId(id);
}

/** Whether a cell answers another question, is a branch, or is of an agent's run. */
function isOther({ meta, answerTo }: IAnswerCell): boolean {
  return !!(meta.question || meta.branch || meta.agent || answerTo);
}

/**
 * The metadata of a cell with what the text of its answer says, which wins
 * over the metadata. Code that a model wrote in Whybook since then keeps its
 * own writer and assumptions.
 */
export function withAnswer(
  meta: IEpiCellMeta,
  { answer, asked: whole, evidence }: IAnswerAbove
): IEpiCellMeta {
  const { agent, assumptions } = answer;
  // A model's title does not stand in for a question.
  const { title_note: _, ...kept } = meta;
  // The type in the metadata is that of the words beside it.
  const isSameText = meta.question?.text === whole.question;
  const asked: IEpiCellMeta = {
    ...kept,
    question: readQuestion({
      ...(isSameText ? meta.question : {}),
      id: questionId(whole.id),
      text: whole.question
    }),
    asked_by: meta.asked_by ?? 'user'
  };
  if (meta.generated_by?.choice !== undefined) {
    return asked;
  }
  const isSameAgent = meta.generated_by?.agent === agent;
  return {
    ...asked,
    ...(agent
      ? {
          written_by: 'agent',
          generated_by: isSameAgent ? meta.generated_by : { agent }
        }
      : {}),
    assumptions: assumptions.map(words => {
      const text = words + doubt(words, evidence, answer.kept);
      return (
        meta.assumptions?.find(known => known.text === text) ?? {
          text,
          kind: 'data'
        }
      );
    })
  };
}

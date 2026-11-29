/**
 * An agent's run about a cell of a bench model (./bench-fake.ts), with a
 * stream that the test feeds: each tool call goes to the view, which posts
 * back what came out. A cell runs at once with the kernel's next count and
 * shows a number. The test gives the model's `api` the routes it needs.
 */
import type { ICodeCellModel } from '@jupyterlab/cells';

import type { IAgentEvent, IAgentRun } from '../../model/agent';
import type { IStrip } from '../../model/epimodel';
import type { IPlacement } from '../../tokens';
import { settle } from './bench-render';

export interface IAgentRunFake {
  run: IAgentRun;
  /** The code of each cell that ran, in order. */
  ran: string[];
  /** Send a tool call, and wait for the view to post what came out. */
  tool(call: string, name: string, input: object): Promise<any>;
}

const QUESTION = 'Does pain fall over the weeks?';

/** Start an agent's run about the cell `anchor`. */
export async function startAgentRun(
  model: any,
  anchor: string
): Promise<IAgentRunFake> {
  const posted: Record<string, any>[] = [];
  let deliver: (event: IAgentEvent | Record<string, unknown>) => void = () =>
    undefined;
  const ran: string[] = [];
  let count = 10;
  model.aiReady = () => true;
  model.refresh = async () => undefined;
  model._run = async (cell: ICodeCellModel) => {
    ran.push(cell.sharedModel.getSource());
    count += 1;
    cell.outputs.clear();
    cell.executionCount = count;
    cell.outputs.add({
      output_type: 'execute_result',
      data: { 'text/plain': '1' },
      metadata: {},
      execution_count: count
    });
    return { ok: true, error: null };
  };
  model.api = {
    agent: (
      _body: unknown,
      onEvent: (event: unknown) => void,
      signal: AbortSignal
    ) =>
      new Promise<void>((_resolve, reject) => {
        deliver = onEvent;
        signal.addEventListener('abort', () =>
          reject(new DOMException('The request was aborted', 'AbortError'))
        );
      }),
    agentResult: async (body: Record<string, unknown>) => {
      posted.push(body);
    },
    agentStop: jest.fn(async () => undefined)
  };
  const placement: IPlacement = {
    kind: 'new',
    cell: anchor,
    label: 'new cell after the cell'
  };
  const strip: IStrip = {
    cellId: anchor,
    question: { id: 'q1', text: QUESTION, type: 'descriptive' },
    guess: null,
    text: QUESTION,
    action: 'New cell after the cell',
    placement,
    status: 'writing',
    stage: null,
    elapsed: null,
    started: Date.now(),
    thinking: null,
    before: null,
    after: null,
    insertedId: null,
    error: null,
    showDiff: false
  };
  model.strips.set(anchor, strip);
  void model._agent(
    {
      id: 'q1',
      text: QUESTION,
      type: 'descriptive',
      origin: 'user',
      probability: null,
      reasons: [],
      placement: null,
      code: null
    },
    placement,
    model.cell(anchor),
    strip,
    null,
    async () => undefined
  );
  await settle();
  deliver({ type: 'started', run: 'r1', keep_local: false });
  await settle();
  const tool = async (call: string, name: string, input: object) => {
    const before = posted.length;
    deliver({ type: 'tool', run: 'r1', call, name, input });
    for (let i = 0; i < 50 && posted.length === before; i++) {
      await settle(10);
    }
    return posted[before]?.result;
  };
  return { run: strip.agent as IAgentRun, ran, tool };
}

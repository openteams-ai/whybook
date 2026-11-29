/**
 * A notebook's file name with a line break (src/model/agent.ts, markedFile;
 * src/model/crosskernel.ts, newNotebookPath). The name goes into the first
 * line of each module that the agent writes, a comment: a line break there
 * would end the comment, and Python, IPython or R would run the rest of the
 * name as code.
 */
import { AI_FILE_MARK, markedFile } from '../model/agent';
import { newNotebookPath } from '../model/crosskernel';

// The line separator: IPython splits a cell there, as at a line feed.
const LINE_SEPARATOR = String.fromCharCode(0x2028);

const NAMES = [
  ['a line feed', 'trial\nimport os;os.system("id")#.ipynb'],
  ['a carriage return', 'trial\rimport os;os.system("id")#.ipynb'],
  ['a line separator', `trial${LINE_SEPARATOR}import os;os.system("id")#.ipynb`]
];

const CONTENT = 'def mean(values):\n    return sum(values) / len(values)\n';

describe('markedFile, for a notebook whose name holds a line break', () => {
  it.each(NAMES)('keeps the whole mark on the first line: %s', (_, name) => {
    const lines = markedFile(
      CONTENT,
      name,
      null,
      '2026-11-29T12:00:00.000Z'
    ).split('\n');
    expect(lines[0]).toBe(
      `${AI_FILE_MARK} (Whybook's agent) for trial import os;os.system("id")#.ipynb on 2026-11-29.`
    );
    expect(lines[1]).toBe('def mean(values):');
  });
});

describe('newNotebookPath, for a name that holds a line break', () => {
  it.each(NAMES)('refuses the name: %s', (_, name) => {
    expect(newNotebookPath('work/analysis.ipynb', name)).toEqual({
      error: 'the name must have no line break or control character'
    });
  });
});

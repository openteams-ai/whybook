import { Dialog, showDialog } from '@jupyterlab/apputils';
import * as React from 'react';

import type { EpiModel } from '../model/epimodel';

/** The button that starts the kernel; any other way out of the dialog starts nothing. */
const START = 'Start outside the sandbox';

/**
 * The question before an agent of a sandboxed notebook starts a kernel
 * outside the sandbox, for a language that has no sandboxed kernel (design
 * iteration 1.155), as a JupyterLab dialog: true when the analyst starts it.
 * "Don't start" has the focus, and takes Enter and Escape.
 */
export async function askSandbox(
  question: EpiModel.ISandboxQuestion
): Promise<boolean> {
  const result = await showDialog({
    title: 'Start a kernel outside the sandbox?',
    body: <SandboxQuestion question={question} />,
    buttons: [
      Dialog.cancelButton({ label: "Don't start" }),
      Dialog.warnButton({ label: START })
    ],
    defaultButton: 0
  });
  return result.button.label === START;
}

/**
 * What the dialog says: why it asks, what the kernel reaches, whether the
 * review guard reads the code, and the command that keeps the work in the
 * sandbox.
 */
function SandboxQuestion(props: {
  question: EpiModel.ISandboxQuestion;
}): JSX.Element {
  const { kernel, displayName, language, guarded } = props.question;
  return (
    <div className="jp-Epi-sandbox-question">
      <p>
        This notebook runs in the sandbox. The AI asks for the kernel{' '}
        {displayName}, and {language} has no sandboxed kernel here.
      </p>
      <p>
        Code in that kernel reaches every file, program and network address that
        you can.
      </p>
      <p>
        {guarded
          ? "The review guard reads the AI's code for that kernel before it runs."
          : "The review guard is off, so the AI's code for that kernel runs unread."}
      </p>
      <p>
        To keep the work in the sandbox, make a sandboxed copy of the kernel:{' '}
        <code>python -m whybook.sandbox {kernel}</code>
      </p>
    </div>
  );
}

# Frequently asked questions

## Do I need an AI model?

No. Questions from templates, and the chips that Whybook finds by its rules, work without a model. A model writes the answer to a question marked "needs AI" and to a question that you type, and it writes the questions of "More questions from AI". Until a model is connected, Whybook greys the questions marked "needs AI" and shows what to set up.

## When does Whybook call the model before I pick a question?

With a model connected and the default settings, Whybook calls it at these times:

- Each time you drag or click, the model writes more questions next to those of the templates.
- When a cell runs, the model reads the signature of each library function that the cell calls and that it has not read before. The defaults that can change the result then show as chips.
- When a notebook opens, and after a pause in typing, the model labels the tables shown as tiles and describes the data frames in Contents. It also gives a title to each code cell that has none.
- When you click the chip of a constant of a kind that the rules do not cover, such as `BASE_TEMP_C 15.5`, the model suggests values to try.

To stop these calls, set "More questions" and "Labels and captions" to Off, or to a local model, in the AI models panel. [Every use of AI](https://whybook.dev/ai#ai-uses) lists what each call sends. Turn on "Cost of AI answers" in the Settings Editor to see what these calls and the answers cost. The Exploration panel then shows the total, with a field to cap it.

## Where do I type my own question?

A box "Your own question" is above the questions offered for a column, a cell or a part of a plot. "Worth asking next", in the Exploration panel, has the same box for a question about the whole notebook. The follow-up questions under an answer end with a box of their own. A model writes the answer to a typed question.

## Where does an answer go, and how do I take it back?

Whybook picks the place: a new cell, an edit of the cell, a branch, or a preview in the sidebar. Whybook writes a preview into the notebook only when you press Keep as a cell. Each offered question shows its place, such as "new cell after [8]", before you pick it. To keep the cell as it is, hold Shift while you drop, or tick "Always branch" in Click mode: the answer then goes in a branch.

The strip under the answer has Undo, and the strip of an agent's run has "Remove its cells". By default a strip closes when you move on to another cell, and its Undo goes with it. To keep a strip open until you close it, set "Result strips" to "When you close it" in the Settings Editor.

## Can I still write code myself?

Yes. The Code view shows the code of every cell in an editor. "Open Whybook as Notebook" in the command palette opens the same notebook in JupyterLab's notebook editor, on the same kernel. An edit in one editor shows in the other. Whybook reads a cell again after it runs, so the chips and questions follow your edits.

## What does a colleague without Whybook see?

The colleague sees the same cells and outputs. A plot of the `whybook` helpers shows as a picture when the kernel that ran its cell had matplotlib installed. Without matplotlib, the plot shows as one line of text, such as `<whybook ribbon: pain_score by week>`. Cells that Whybook writes often call these helpers, so the colleague needs `pip install whybook` in the kernel's environment to run them. Whybook keeps its state in the notebook's metadata, and marks there each cell that it wrote from a template or a model.

## Which plots can I select a part of?

A selection asks about the rows behind it in these plots:

- The plots of `whybook.bars`, `whybook.hist`, `whybook.ribbon` and `whybook.scatter`.
- Plotly scatter charts.
- matplotlib figures whose axes hold numbers and whose x label names a column.

A question about any other picture sends the picture to the model. Support for more kinds of plot can be added. To ask for one, [open an issue](https://github.com/openteams-ai/whybook/issues/new) that names the plotting library and the kind of plot that you use.

## Why can the sandboxed kernel not install a package or read my data?

The kernel "Python 3 (sandboxed)" reads and writes the notebook's folder, and reads its own Python environment. It cannot read your other folders, and it has no network. So `%pip install` fails in it, and so does a read of a file from a web address. The kernel runs in the environment of the Jupyter server: install a package there from a terminal, then restart the kernel.

To read data in another folder, make a sandboxed kernel that can read that folder:

```bash
python -m kernel_sandbox python3 --read-only ~/data
```

This adds the kernel "Python 3 (ipykernel, sandboxed)".

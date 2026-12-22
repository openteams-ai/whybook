# User guide

Whybook is a view of a Jupyter notebook in JupyterLab. The analyst drags a variable onto a cell or selects part of a plot, and Whybook offers the questions that the analysis could ask next. The analyst can also type a question. Questions from templates need no AI model. For a question that needs one, an agent adds and runs the cells of the answer. The notebook stays an ordinary `.ipynb` file.

Whybook is in alpha: its features, settings and notebook metadata can change between releases without deprecation.

- [Quick start](quickstart.md): install Whybook, open the demo and ask the first questions.
- [Frequently asked questions](faq.md): when Whybook calls a model, where an answer goes and how to take it back, and what the sandboxed kernel can reach.
- [Security and privacy](security.md): what leaves the machine, the providers of the models, and how Whybook keeps keys and passwords out of prompts.
- [Configuration for administrators](deployment.md): the server's settings for a laptop, a team server, data that must stay on the machine, and models that run only in your network.

## The parts of the screen

![Whybook in JupyterLab after Run all on the demo, with five numbered parts. 1: the left sidebar with Variables, Contents and Questions. 2: the Databases tab of the left sidebar. 3: the right sidebar with Exploration and Cell details. 4: AI in the notebook's toolbar, and "AI: no model connected" in the status bar. 5: the views Code, Bench and Map, and the modes Wonder, Do and Report, in the toolbar.](img/screen-parts.png)

The panels of Whybook, numbered as in the picture:

| # | Panel | Place | Content |
|--|--|--|--|
| 1 | Variables, Contents and Questions | Left sidebar | The variables of the kernel, the columns of the selected variable, and how to ask by dragging or by clicking |
| 2 | Databases | Left sidebar | The tables of SQLite files, and of the databases that the server's configuration names |
| 3 | Exploration and Cell details | Right sidebar | Exploration lists the questions asked so far and "Worth asking next"; Cell details shows the question of the selected cell, who wrote its code, its data, and its chips under Decisions |
| 4 | AI models | AI in the toolbar, or the status bar item that starts with "AI:" | The connected model, the model of each task, and what leaves the machine |

The toolbar (5) switches between three views of the notebook: Code, Bench and Map. The modes Wonder, Do and Report change which questions rank first. The tooltip of each choice describes it.

## Words that Whybook uses

| Word | Meaning |
|--|--|
| Template | Code that Whybook writes for a question, with no call to a model. Whybook runs it immediately after you pick the question. |
| needs AI | The mark of an offered question that only a model can answer. |
| Chip | A value on a cell that can change its result, such as `MIN_DAYS 14`, or `inner join` for a merge that keeps the default of pandas. A chip in the warning colour holds a default that nobody chose, and a chip with the AI tag holds a value that a model chose. A plain chip holds a value that you chose, in your own code or through a template that you picked. |
| Branch | A cell beside another cell, such as [5b] beside [5], that answers a question without a change to [5]. In a kernel with subshells, such as ipykernel 7, it runs at the same time as other cells. |
| Strip | The line under a cell that an answer changed. It shows what the answer did, such as "Added [6] after [5]", and has Undo. |

## Get help

Report a problem or ask a question in [the issues](https://github.com/openteams-ai/whybook/issues). Report a security problem privately, as [the security policy](https://github.com/openteams-ai/whybook/blob/main/.github/SECURITY.md) describes.

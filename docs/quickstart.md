# Quick start

To try Whybook with no install and no AI model, open [the demo on Binder](https://mybinder.org/v2/gh/openteams-ai/whybook/main?urlpath=lab/tree/examples/pain_diary/pain_diary_cohort.ipynb).

## Install

Whybook needs Python 3.11 or later, and JupyterLab 4.6.7 or a later 4.x release.

```bash
pip install "whybook[kernel,demo,models]"
```

When a kernel runs in another environment, install `whybook[kernel]` there too.

## Open the demo

```bash
python -m whybook.demo pain_diary
jupyter lab pain_diary/pain_diary_cohort.ipynb
```

The notebook opens in JupyterLab's notebook editor. Choose "Open Notebook in Whybook" in the command palette (Ctrl+Shift+C, or Cmd+Shift+C on macOS). The first time, the screen "Three ways to use models" asks how models may read the data: pick one, or press Decide later. Then press Run all in the toolbar.

To open a notebook of your own, right-click it in the file browser and choose Open With, then Whybook. To open every notebook in Whybook, set Default Viewers of the Document Manager to `{"notebook": "Whybook"}` in the Settings Editor.

## Ask the first questions

These steps need no AI model:

1. Click `olink` in Variables. Its columns show in Contents.
2. Drag `IL6` from Contents onto the cell of the mixed model. Whybook offers questions, each with the place of its answer. Pick one that is not marked "needs AI": Whybook writes the cell and runs it.
3. Drag `IL6` onto itself in Contents and pick "Summarise IL6: distribution and missingness". The summary shows in the right sidebar, and Keep as a cell adds it to the notebook.
4. Click the chip `MIN_DAYS 14` on the cell of the weekly plot. Whybook shows who chose the value and offers other values to try.
5. Drag across the weekly plot to select a range of weeks. Whybook counts the rows behind the range and offers questions about them.
6. Hold Shift while you drop a column onto a cell. The answer then goes in a branch beside the cell, and the cell does not change.

To ask by clicking instead of dragging, choose Click in the Questions section: click a column, then a cell.

## Connect a model

AI in the toolbar, or the status bar item that starts with "AI:", opens the AI models panel. Press Connect a model there, and pick one of these ways:

- OpenRouter, after a sign-in.
- Your ChatGPT plan, after a sign-in with ChatGPT.
- A Hugging Face access token.
- An API key of Anthropic, OpenAI, Google or Mistral AI.
- A model server on this machine, such as Ollama.
- Another server with an OpenAI-compatible API.

![The AI models panel, open under AI in the notebook's toolbar, after Connect a model. It shows "No model connected", then the ways to connect: a model server on this machine; a sign-in with OpenRouter, a Hugging Face token or a sign-in with ChatGPT; an API key of Anthropic, OpenAI, Google Gemini or Mistral AI; and another server with an OpenAI-compatible API.](img/ai-models-connect.png)

The same panel holds the settings that decide what leaves the machine, as [Security and privacy](security.md) describes. Every setting is also in JupyterLab's Settings Editor, under Whybook.

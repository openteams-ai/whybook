# Changelog

## Unreleased

### Fixed

- The pain diary demo shows the library defaults that change its results, such as `inner join`, with no AI model connected.

## 0.11.0

### New

- The Check-up has a new question, "Which choices change the results?". An agent makes the choices of your analysis another way, in a notebook of its own, and lists the results that change. It needs AI.
- Choose the "Review depth" of "What would a reviewer ask?": Quick asks up to 5 questions, Thorough (the default) thinks longer and asks up to 15, and Max thinks longest and might find more. Max can take about 10 minutes.
- A chip shows how many rows a step adds or loses, such as `inner join −2 +2`, in Python and R notebooks.
- An answer from [Whybook Groundwork](https://github.com/krassowski/groundwork) shows its question and what it assumes.
- The notebook keeps the library defaults that an AI model points out, so a colleague without a model sees them too.
- Gemini Decision 2 by Google is a new decision model. In our tests it gave 89% of the questions that people type the right type, in about 0.4 seconds each.
- With OpenRouter, you can choose DeepSeek V4.1 Flash 1214 or Claude Haiku 5.5 as a faster model for a task. GPT-6 Luna stays the default.
- MedGemma 2 E4B by Google, a model trained on medical text, is a new local model. It is a download of 5.6 GB, for computers with 24 GB of memory or more. Google's [terms of use](https://developers.google.com/health-ai-developer-foundations/terms) apply. In our tests on medical tables it did no better than Gemma 4 E4B.

### Changed

- When you ask a question, the AI model reads the code, text and outputs of the cells around it, up to 100,000 characters, and the titles of up to 100 more cells. It used to read the code of one cell and the last 20 titles of the notebook. With "Keep data on this machine", the outputs do not leave it.
- When you ask whether something is wrong, an agent looks at the cell you ask about and at the analysis around it. It answers with up to five points, those that change the results the most first, and says which ones it checked.
- The review guard asks more often before a question goes out, because it also reads these outputs. In these cells it flags codes, names and small counts only where the notebook speaks of people.
- The review guard no longer takes a colour, a web address, a long name in code or a checksum for an identifier or a key, or a list of columns for details of a person.
- The Check-up shows by default, at the end of the Exploration panel. It finds what stops a notebook when it runs from the top, slow cells and gaps, and calls an AI model only when you press Ask. Turn it off with "Questions about the notebook" in the Settings Editor.
- "What would a reviewer ask?" reads every code cell and asks up to 15 questions, the most important first.
- Opening the Check-up no longer changes the notebook. The notebook keeps the day of a check-up only once one of its questions has an answer.
- Tev1 by Together AI is gone, because OpenRouter no longer serves it. If you chose it, Whybook uses its built-in rules.

### Fixed

- Calls to AI models on the ChatGPT plan no longer fail with JupyterLab 4.7.
- A cell that displays Markdown shows its text. Whybook showed `<IPython.core.display.Markdown object>` in its place, and the AI model read that too.
- The download of Gemma 4 E2B no longer fails. Whybook compared the file with a wrong checksum, and then deleted it.
- The decision model Drex Max works again, as version 2. OpenRouter no longer serves version 1.
- A cross table of two groupings, such as two clusterings, no longer shows a false "accuracy" as its headline.
- With some models, an answer or an agent no longer stops long before it reaches its cost limit.
- In a long notebook, "More questions from AI" reads the titles of up to 100 cells around the one you ask about, and no longer only the last 20 titles.
- Where agents' runs show as cards, an answer that added no cell shows too.
- The questions of "What would a reviewer ask?" show again after you close and reopen the notebook.
- When the AI model gives no list of questions to "What would a reviewer ask?", the Check-up says so. It used to say "The AI model did not ask: success."
- Branches that end at the same time each show their own result. The result of one branch could show in another, or not at all, and an agent then read the wrong one.
- The Check-up no longer says that a cell "changed after it ran" when a branch ran at the same time.
- "What if" of a value given by position, such as the 11 in `rolling(11)`, no longer gives the value twice.
- A long printed line wraps in its card.
- A text uses the whole width of a narrow card.

## 0.10.0

### New

- When a column is named as a batch, such as `lane`, `plate` or `run`, "Worth asking next" asks whether it is confounded with the groups that the notebook compares.
- When sample IDs hold a date, such as `180513` in `TSH-PL180513004`, "Worth asking next" asks whether the date code is confounded with the groups.
- For a table of samples, "Worth asking next" asks whether the main variation follows the order of the samples, to find a batch that no column names.
- "Worth asking next" asks whether the rows of a test or a model repeat the same donor, patient or sample. The answer repeats the analysis on one row per unit.
- "Worth asking next" asks whether a model changes with the survey weights of its data, when the model was fitted without them.
- The questions "Is … nested within …, or are they crossed?" and "Are all combinations of … and … observed?" no longer need AI.
- A plot of the `whybook` helpers holds a picture of itself when matplotlib is in the kernel's environment. GitHub, nbviewer, VS Code and JupyterLab without Whybook then show the plot, where they showed a line of text. Whybook still draws the plot itself.
- The sandboxed kernel runs on Windows 11, in a process security environment of Windows, without WSL2. It needs the Windows update of September 2026 or a later one. On Windows the kernel can reach servers on the computer's loopback (127.0.0.1), such as a local model server.
- The sandboxed kernel can run under Landlock on Linux, in containers where bubblewrap cannot start, such as on mybinder.org. Administrators turn it on with `c.SandboxProvisioner.linux_sandbox = "landlock"`. Landlock confines the kernel less than bubblewrap: the [README of kernel-sandbox](https://github.com/jupyter-ai-contrib/kernel-sandbox#containers-where-bubblewrap-cannot-run) lists what it lets through.
- The docs have a quick start and a page of frequently asked questions.

### Changed

- The sandbox of the sandboxed kernels is now a standalone package, [kernel-sandbox](https://github.com/jupyter-ai-contrib/kernel-sandbox), which Whybook installs. `python -m kernel_sandbox <kernel name>` makes a sandboxed copy of a kernel, in place of `python -m whybook.sandbox`. The copies that earlier versions made keep working.
- Whybook needs kernel-sandbox 0.3.0 or later. That release keeps a sandboxed kernel from changing the cache of other folders' kernels, or the Jupyter server's environment where it lies inside the notebook's folder: [its changelog](https://github.com/jupyter-ai-contrib/kernel-sandbox/blob/main/CHANGELOG.md#030) lists every fix.
- "What would a reviewer ask?" also considers whether the data come from a survey with a sampling design.
- Whybook asks an agent to test a difference of an effect between groups in the notebook's own model, with its random effects. It also asks the agent to report a single such test with p between 0.01 and 0.05 as weak evidence.
- The chips of a figure's layout, such as `nrows` and `sharex`, show after the other chips of their cell.

### Fixed

- An edit from a model goes back to the model when the edit deletes or renames a variable of its cell. Such an edit made later cells fail.
- The model that writes an edit or a branch is no longer given the variables that only later cells make. Code that used them failed when the notebook ran from the top.
- A variable that only a loop sets, such as `i`, no longer gets questions like "What changes if i changes?". A note names the loop that left its value.
- The check-up no longer reports "draws random numbers with no seed" for a comment, or for a function of the notebook that seeds its draws.
- The check-up's line about a fitted model no longer names a later cell that reuses the model's name.
- A card no longer takes a comment line of dashes or equal signs, such as `# ------`, as its title.
- When the levels have an order, such as years, the answer of a cross table runs from the first level to the last. A fall then no longer reads as a rise.
- "Worth asking next" no longer lists a question several times, once for each data frame that holds its column.
- The answer to "How does … relate to …?" no longer fails on a data frame with no rows.

## 0.9.0

### New

- "Continue with ChatGPT" in the AI models panel connects OpenAI's models on your ChatGPT plan, with no API key. It is offered on a Jupyter server that you run yourself, and not on JupyterHub.
- The Databases panel lists databases on a server, such as PostgreSQL, MySQL or SQL Server. Drag one of their tables onto a cell for its questions, as with a table of a SQLite file.
- Administrators name these databases with `c.Whybook.databases`, each with the environment variable that holds its URL. The code that Whybook writes reads the URL from that variable, so the notebook holds no password.
- Administrators can list the model servers that count as running in your network, with `c.Whybook.inside_servers`. Every other model server then counts as outside, such as a proxy that sends prompts on to a hosted model.

### Changed

- Whybook needs JupyterLab 4.6.7 or later. That release fixes 12 high-severity security advisories.
- On Ubuntu 24.04, the error of the sandboxed kernel gives the commands that enable Ubuntu's own AppArmor profile for bubblewrap.
- OpenRouter now lists OpenAI's own endpoints with Safety Retention, so "Allow Safety Retention (OpenRouter)" turned off skips them too. GPT-6 Luna, the default model of the questions, still answers, through Azure.
- A table whose rows Whybook cannot count in 0.3 seconds gets the option to load only its first 10,000 rows.

### Fixed

- The AI models panel no longer says "Runs on this machine" for a model server that Whybook counts as outside.
- Dragging a Parquet file with a column of lists into a new notebook no longer fails.

## 0.8.0

### New

- The review guard has a sensitivity: Low, Balanced or High. Choose it under the guard's mode in the AI models panel. Low asks less, and High asks about every cell or prompt that the guard flags.
- The guard's question says what your answer covers, and how much of a long cell it shows.
- A new setting, "Untrusted outputs of a sandboxed kernel", draws the outputs of a sandboxed kernel without their scripts. A Plotly chart or a widget then shows as its picture or its text.
- Jupyter Notebook 7 shows Whybook's status in the menu bar, as JupyterLab does in its status bar.
- Administrators can name their organisation's own networks with `c.Whybook.inside_networks`. A model server there counts as running in your network, also with a global IPv6 address or the address of a VPN.
- The docs' page on security and privacy has pictures of the review guard, its questions and the settings.

### Changed

- "Run" in the guard's question covers the same address, path or command in later cells. For other code it covers that cell only, so the guard can ask more often.
- A cell from an agent that does not compile goes back to the agent with Python's error. It no longer shows in the notebook as a failed cell.
- In a sandboxed kernel, the folder's `.git` is read-only: a cell can read the repository, and cannot commit.
- The review guard asks about a magic that it does not know, such as `%run` or `%%html`, also in a sandboxed kernel.
- The demo needs pyarrow 14.0.1 or later.
- A clean install of Whybook is tested on Linux, macOS and Windows, with Python 3.11 and 3.15.
- Whybook is smoke tested in JupyterLite.

### Fixed

- On JupyterLab 4.7, a reload no longer opens the notebook a second time, in JupyterLab's notebook view.
- A very long cell from an agent no longer holds up the Jupyter server while the guard reads it.
- A cell with one very long expression no longer stops an agent with an error.
- A data file whose metadata names a selection in an unexpected form no longer empties the Contents section.
- A selected variable from the last run is readable: its text was grey on the blue of the selection.
- In Jupyter Notebook 7, an agent's run in another kernel, as for "Would I get the same results in R?", no longer stays at "Working". The run's notebook opens in a new browser tab when you ask to see it.
- In JupyterLite, the Variables panel shows the columns of data frames.
- Where no Whybook server answers, as in JupyterLite, the questions are off and Whybook shows why, instead of the HTML of an error page.

### Security

- Code in a sandboxed kernel can no longer make the Jupyter server write a file outside the sandbox when the kernel restarts.
- Code in a sandboxed kernel can no longer replace its own Python environment where the environment lies inside the notebook's folder.
- A sandboxed kernel no longer starts in a folder that is a link to a place outside the Jupyter server's folder.
- A sandboxed kernel that swaps its folder for a link can no longer get another kernel's sandbox to open a folder outside. This needs bubblewrap 0.10.0 or later, and the server's log says when yours is older.
- The review guard asks when an agent's code for a sandboxed kernel names a file that other programs run when they start in the folder, such as `sitecustomize.py` or `.Rprofile`. It reads the code as written, so this is a warning and no guarantee: a sandboxed kernel shares its folder with the programs that start there later.
- An agent of a sandboxed notebook no longer starts a kernel outside the sandbox without asking you.
- The review guard reads magics and shell lines as IPython runs them, such as `%time`, a cell of one line like `sx ls`, and `get_ipython().system(...)`.
- Code from a model that the server's Python cannot compile no longer reaches a kernel, where a newer Python could run it unread.
- An agent's step with arguments of the wrong type is refused. Its code ran without the guard reading it.
- An agent's file is no longer written through a link to a place outside the notebook's folder.
- "Remove its cells and files" no longer deletes a file that the agent did not write.
- When Whybook runs a cell, the outputs saved in the notebook's file no longer run their scripts.
- Text kept in a notebook's metadata can no longer become code in the cell of a question.
- A notebook's file name with a line break can no longer add code to a module that an agent writes.
- Markdown that a model writes no longer loads an address through a formula, a mermaid diagram or the words after a code fence. Formulas and diagrams still render.
- The review guard masks every identifier of a prompt, where it masked the first four.
- The review guard reads the values that Whybook lists for each column, and a table of people in long form.
- Every route of Whybook's server asks the Jupyter server's Authorizer, so a user who may only read cannot change the connected model.
- A model server marked as local, at an address outside your network, no longer gets prompts that the guard did not read.
- Whybook's own programs in the kernel no longer import a `narwhals.py` or a `pandas.py` from the notebook's folder.
- A name under `.localhost` counts as this machine only when it resolves to it.

## 0.7.0

### New

- Whybook masks keys, tokens and passwords in every prompt before it goes to a model outside your machine, such as an API key in a cell or a password that an output prints. The model sees `[secret: <name>]` in their place.
- A new setting, "Allow Safety Retention (OpenRouter)", sits under "Zero data retention (OpenRouter)". Turn it off to skip providers that keep requests to detect abuse, such as Google for its Gemini models.
- Jais-3 3.7B is a new local model for laptops with 16 GB. It can label tables and give the questions you type their type.
- Administrators can require zero data retention without Safety Retention for every user with `c.Whybook.openrouter_zdr_only = True`.
- The user documentation in `docs/`, with pages on security and privacy and on configuring a server for a team.

### Changed

- Whybook needs JupyterLab 4.6.6 or later.
- The local Decider models use newer versions, decider-2b v12 and decider-4b v3. If you use one, download it again in the settings.

### Fixed

- A custom local model whose chat template is like Jais-3's no longer fails on labels or on the questions you type.

## 0.6.0

### New

- Drex Max by Nace.AI is a new decision model. It suggests where an answer goes better than the other decision models.
- Qwen3.5 4B replaces Qwen3 4B among the local models for laptops with 16 GB. It gives the questions you type the right type more often. If you chose Qwen3 4B, Whybook switches to Qwen3.5 4B: download it in the settings.

### Changed

- Whybook needs Python 3.11 or later.
- Local models need llama-cpp-python 0.3.37 or later. Ministral 3 no longer needs an extra copy of its file, so you can delete `~/.cache/whybook/models`.
- Spoken questions need moonshine-voice 0.1.6 or later. Download your Moonshine model again in the settings.
- On OpenRouter, More questions now use GPT-6 Luna by default, because OpenRouter no longer serves Mercury 2.5.
- Decider by Perplexity now uses version 1.3, and D1 by Liquid AI uses D1.2.
- Mercury Decide is gone, because OpenRouter no longer serves it. If you chose it, Whybook uses its built-in rules.
- Jev through TypeSafe's own API now asks for Jev 1.13, which did better than Jev 1.14 in our tests.
- Kev 4B now works only with "Zero data retention (OpenRouter)" turned off.

### Fixed

- "AI is retrying" shows again with Pydantic AI 2.60 or later.
- On Python 3.14, a call of `warnings.filterwarnings` no longer shows as a chip.

### Security

- With the Claude Code login, Claude Code no longer reads a file that a cell or a question names with `@`, and no longer sends it with the prompt.

## 0.5.1

### Fixed

- The Variables panel shows the columns of data frames after a plain `pip install whybook`.
- The preview of an answer and the strip of a branch show a question's code in the code font, instead of backticks.
- When a question is asked while Whybook is still drawing the notebook, Whybook now scrolls to the answer.
- The decision model Decider by Perplexity works again, as version 1.2.
- `python -m whybook.demo` names the packages that the demo needs, when one of them is missing.

## 0.5.0

### New

- Questions show code in the code font and data in bold: "What if `reml` were `False` in the `fit` of **model_data**?".
- What-if questions name the call that they change: "What if the merge with **patients** were an outer join?".
- Chips show a GitHub URL as its repository, file path and branch, instead of the whole URL.
- Variables explored also counts Series and numpy arrays.
- Users can run `python -m whybook.demo` to write the demo notebook and its data into a folder.

### Changed

- Whybook upgrades notebooks older than nbformat 4.5 to 4.5, so they keep their variables and branches after a reload.
- Whybook writes the version of its metadata into the notebooks it changes, so later releases can migrate them.
- Interrupt Kernel stops Run all, as in JupyterLab's notebook.
- Empty code cells no longer run.
- Several empty code cells in a row show as one line, such as "6 empty code cells".
- Tables show in full up to 10 rows, instead of 5.

### Fixed

- The Variables panel and the chips work in notebooks that use a Python builtin's name for a variable, such as `type`.
- The Variables panel shows the terms of statsmodels models fitted on arrays.
- A notebook saved after Run all no longer opens marked as changed.
- More small fixes from running 49 public notebooks in Whybook.

### Security

- Markdown that a model writes into a reproduction no longer loads images from other sites.
- The review guard now checks R code that an agent writes.
- The review guard now checks what Whybook sends to decision models.
- When the server keeps the data on this machine, marking a remote model server as local no longer sends it the data.
- Marking a notebook's data as synthetic, or "Allow for this session", no longer bypasses a guard set with `c.Whybook.review_guard`.
- Sign out and Forget key now delete a key typed for a model server, such as vLLM.
- The review guard flags model code that reads Whybook's saved keys.
- Kernels no longer inherit `TYPESAFE_API_KEY` from the server.

## 0.4.0

### New

- Jupyter Notebook 7 support.
- A first-run screen asks which of three ways to use AI models.
- Admins can use `c.Whybook.way_to_use_models` to set the way for every user, and `"all-local"` to refuse every model outside the network.
- Small decision models can sort your questions and choose where each answer goes.
- A question about alternatives, such as two models, starts a parallel branch for each.
- Under the Ask button, users can preview the answer first, or put it where a model suggests.
- When the offered questions likely miss what the analyst wants, a model adds one.

### Changed

- An agent's run can take up to 200 cells, instead of 8.
- As many branches run at once as the machine has processors, instead of 8.
- The demo notebook moved to `examples/pain_diary/pain_diary_cohort.ipynb`.
- Releases use PyPI trusted publishing, with attestations.

### Fixed

- Small fixes from two rounds of testing by hand.

## 0.3.0

### New

- The review guard checks every prompt before it goes to a model on another machine, and code that an AI wrote before it runs. Use `c.Whybook.review_guard` to set it for every user.
- In an R notebook, a model writes its answers and branches in R.
- Dropping a column onto a model's cell offers "Does the effect of treatment_arm on pain_score differ by site?".
- Users can choose the items of Whybook's toolbar in the setting "Whybook toolbar".
- The demo opens on Binder, with no install.

### Changed

- An agent fixes a failed cell in place, instead of adding a new one.
- "Find more defaults with AI" shows a chip only for a default that can change a result.
- Whybook's toolbar shows the progress of Run all, as JupyterLab's notebook does.
- The sandboxed kernel is tested on macOS as well as Linux.

### Fixed

- Fixes from recording the demo videos.

## 0.2.0

### Changed

- The package no longer installs the kernel "SAS (licence needed)".

## 0.1.0

### New

- First release on PyPI, for JupyterLab 4.4 or later.

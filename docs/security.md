# Security and privacy

Nothing leaves the machine until a model outside it is connected in the AI models panel. Questions from templates need no model. [Every use of AI in Whybook](https://whybook.dev/#ai-uses) lists what each task sends.

## What leaves the machine

The screen "Three ways to use models" asks how the models may read the data when the first notebook opens:

| Way | What leaves the machine |
| --- | --- |
| Frontier models for everything | The code, text and outputs of the cells, tables, pictures and variables, as each task needs them. |
| Data stays on this machine | Descriptions, code, questions and the text of markdown cells. Never the rows of a table, a printed output or a picture. |
| All local | Nothing, when the model that writes the code runs on this machine. With a model server in your network, its prompts go to that server. |

A question that you type, and one marked needs AI, sends the cells around it: their code, their text, and the tables and text that their outputs show, up to 100,000 characters in all. An agent can open more cells of the notebook while it works. The picture of a plot goes only when you ask about a part of it.

The setting "Keep data on this machine" in the AI models panel gives the second way: only models on this machine read outputs and variables. A model outside the machine then gets the code and the text of the cells, the names, kinds and sizes of the variables, and what the local models wrote about the data. The labels of tables then need a local model, and a question about a picture cannot be asked.

(model-servers-in-your-network)=
## Model servers in your network

A model server counts as running in your network by its address: a loopback, private or link-local one, or one in a network that an administrator names with `c.Whybook.inside_networks`. When an administrator sets `c.Whybook.way_to_use_models = "all-local"`, Whybook refuses every other server. A model server that runs here by its provider, such as Ollama or vLLM, or that you mark as running here, gets the prompts as they are written while it counts as inside: Whybook does not mask the secrets in them, and the review guard does not read them.

The address does not show what the server does with a prompt. A proxy such as LiteLLM sends it on to a hosted model, and Ollama does so for its cloud models. An administrator can list the model servers that count as inside, with `c.Whybook.inside_servers`. Every other model server then counts as outside, also one on this machine or at a private address: its prompts are masked and read by the review guard, it reads none of the data that "Keep data on this machine" keeps here, and "all-local" refuses it. [Configuration for administrators](deployment.md) gives the settings.

## Keys, tokens and passwords in prompts

Whybook masks secrets in every prompt before it goes to a model outside the machine, whatever the mode of the review guard. A secret becomes `[secret: <name>]`, so that code that the model writes reads it from where it is kept, such as `os.environ["DB_PASSWORD"]`. The notebook does not change: only what leaves the machine is masked. When a prompt held secrets, the progress line of the request says how many were masked.

Three rules are used to find a secret:

1. A value that the server knows: the value of an environment variable whose name ends as a secret's name does, such as `OPENAI_API_KEY`, `PGPASSWORD` or `JUPYTERHUB_API_TOKEN`, a key of the AI models panel, the Jupyter server's token, and a secret of the `.env` file in the server's root folder. A kernel starts with the server's environment, so these are also the kernel's values.
2. A documented format of a key, such as an OpenRouter, Anthropic or OpenAI key, an AWS access key, a GitHub token, a Hugging Face token, a Slack webhook or a private key block.
3. A name: a string assigned or passed to a secret's name, a line `NAME=value` of such a name, a password in a URL or in a connection string, a key in a query parameter of a URL, and the credentials of an `Authorization` header.

For example, the code of a cell goes to the model like this:

```python
# In the notebook
engine = create_engine("postgresql://analyst:Summer2026!@db.internal/sales")
client = OpenAI(api_key="sk-proj-...")

# In the prompt
engine = create_engine("postgresql://analyst:[secret: password in a URL]@db.internal/sales")
client = OpenAI(api_key="[secret: api_key]")
```

A secret that rule 2 or 3 finds is also masked wherever else it appears in the same request, or later in the same agent's run, such as an output that prints it.

These secrets reach a model unmasked:

- A secret that only the kernel holds and that has no name or format that the rules know, such as a password that a cell reads with `getpass()` and then prints.
- A secret shorter than 8 characters, or of letters only and shorter than 16, except where its name stands. Masked everywhere, a word such as `password` would also change the code's own words.
- The text in a picture.
- Any prompt to a model server that counts as running on this machine or in your network, as [Model servers in your network](#model-servers-in-your-network) describes.

The Variables panel lists a string that looks like a key, a token or a password with its length only, and never sends its text to a model.

## Keys of the model providers

The keys and sign-ins of the AI models panel are in one file, `keys.json`, in Whybook's folder of Jupyter's data folder (`jupyter --data-dir`). Only the user can read the file. The keys never go into JupyterLab's settings, which the browser holds, nor into the server's environment, which every kernel inherits, and the browser never receives a key.

(your-chatgpt-plan)=
## Your ChatGPT plan

"Continue with ChatGPT" in the AI models panel connects OpenAI's models on your ChatGPT plan, under OpenAI's terms for open-source apps. It is offered only on a Jupyter server that you run yourself: a JupyterHub's server, Binder's included, does not offer it and does not use a sign-in that it finds in the data folder. The setting `c.Whybook.way_to_use_models = "all-local"` refuses it too.

What goes to OpenAI:

- The prompts of the tasks that the remote model does, as for any model outside the machine: the code, text and outputs of the cells, and what else each task needs. Secrets in them are masked, the review guard reads them, and "Keep data on this machine" keeps outputs and variables here.
- Each request with `store: false`, so that the Responses API keeps no copy of the answer to look up later.
- Your account's ID, email address and plan, which OpenAI sends back to Whybook at the sign-in. The panel shows the email address to tell the accounts apart.

OpenAI's pages do not say whether the prompts of these calls train its models or how long OpenAI keeps them. ChatGPT is one of OpenAI's [services for individuals](https://help.openai.com/en/articles/5722486-how-your-data-is-used-to-improve-model-performance), whose content may train its models unless the account turns off "Improve the model for everyone" in its [data controls](https://help.openai.com/en/articles/7730893-data-controls-faq). [Using the plan](https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites) does not give Whybook access to your ChatGPT conversations or memories.

The plan serves only you. With jupyter-collaboration, Whybook pauses the plan in a notebook while other people have it open, and the AI models panel names them. Anyone with the server's token or password can use your plan, so sign out before you share the server.

Whybook asks these tasks without a request from you:

- The labels of tables and data frames.
- The titles of cells.
- The defaults of library functions.

On the plan, the remote model does these tasks only after you tick "Also in the background" under the connected model. A local model set for such a task still does it.

The calls count toward the plan's usage limits and have no price per token. The panel shows "Using ChatGPT plan" in place of a cost, and "Manage usage" opens the limits of your plan on chatgpt.com. An agent's run on the plan has no cost cap: `agent_max_cells` and `agent_max_turns` still stop it.

The tokens are in `keys.json`. `chatgpt.json`, in the same folder, holds the registration of each account, and only the user can read it too:

- The client ID that OpenAI issued to Whybook.
- The account's ID and email address.
- The last ID token.

"Sign out" ends the session at OpenAI and deletes the tokens and the ID token. When OpenAI does not confirm the end of the session, the panel says so, and the tokens are deleted all the same. The registration stays, so that the next sign-in with the account does not register Whybook again.

## Zero data retention on OpenRouter

OpenRouter sends each request to one of the companies that serve the model. With "Zero data retention (OpenRouter)" on, the default, Whybook asks OpenRouter to send it only to those that keep neither the prompt nor the answer, and the list of models leaves out a model that no such company serves.

Some of these companies keep the prompt and the answer to detect abuse, which OpenRouter calls Safety Retention: Google does so for its Gemini models on Vertex, and OpenAI for the models that it serves itself. "Allow Safety Retention (OpenRouter)" is on by default, as Safety Retention is for a self-serve OpenRouter account. With it off, Whybook skips those companies, and a model that only they serve cannot answer. GPT-6 Luna, the default model of the questions, still answers, through Azure. The labels and titles, whose default model is Gemini 3.5 Flash-Lite, then come from the connected model.

In JupyterLab's Settings Editor, both settings are under Whybook:

![JupyterLab's Settings Editor, searched for "Retention", shows two settings of Whybook: "Zero data retention (OpenRouter)" and "Allow Safety Retention (OpenRouter)", both on.](img/security-settings-retention.png)

Your OpenRouter account has privacy settings of its own, which apply to every request of your key, from Whybook or from anywhere else:

- In Settings, Privacy, the choice "ZDR only" for Google models and for all other models leaves out Safety Retention for every request.
- OpenRouter stores prompts and answers only when you turn its logging of them on.
- A guardrail with the Sensitive Info preset "Secrets" set to Redact replaces keys of common formats in prompts, before the provider receives them. OpenRouter itself still receives the key.

OpenRouter's lists give what OpenRouter knows of each company's policy. Whybook cannot check whether a company keeps to it.

## The review guard

The review guard reads every prompt before it goes to a model outside the machine, for identifiers, personal details, small counts and keys. It also reads the code that a model wrote before it runs, for network access, reading secrets, deleting files and other risky steps. The guard reads text: a picture that goes with a request, such as a plot in which you picked a point, is not read. In the cells of the notebook, it flags a code such as P042, a name in a text or a small count only where the notebook speaks of people, as with a column `patient_id` or the word "patients". Its mode decides what happens to what it flags:

- Ask shows what the guard flagged, and waits for your answer.
- Reject holds back what the guard flagged, and the work goes on.
- None checks nothing.

Before a prompt leaves the machine, Ask shows the text with the flagged parts marked:

![During an agent's run, the review guard asks "Send this to a model on another machine?" before the result of cell 7 goes to the connected model. In that result, the patient ID P289 and the columns age and stage are marked, and the buttons are "Don't send", "Send as it is" and "Send without the marked parts".](img/security-guard-prompt.png)

Before a cell that the AI wrote runs, Ask shows its code with the flagged parts marked:

![During an agent's run, the review guard asks "Run this cell?" before a cell that the AI wrote runs in a kernel outside the sandbox. The call that reads a CSV file from a web address is marked, with "Should not run: reaches the network", and the buttons are "Don't run" and "Run anyway".](img/security-guard-cell.png)

The sensitivity, under the mode, decides how much the guard asks:

- "Low" lets the smaller findings go, such as a shell command or an identifier alone, and still asks about the network, keys, start-up files and code that it cannot read.
- "Balanced" asks about everything it flags. An answer counts for the rest of the session: for the same address, path, command or flagged part, and otherwise for that cell alone.
- "High" asks about every cell or prompt that it flags, and keeps an answer only for the same text.

A guard model on this machine can also read the prompts and the code, in addition to the rules. You choose the mode and the sensitivity in the AI models panel. An administrator can lock the mode for every user with `c.Whybook.review_guard`, and "Low" then counts as "Balanced".

![The AI models panel, with the review guard on Ask and its sensitivity on Balanced. Under "Data privacy" and "Execution safety", the boxes that check every prompt and the code that the AI wrote are ticked.](img/security-guard-panel.png)

## The sandboxed kernel

The kernel "Python 3 (sandboxed)" sees the notebook's folder and no network, under bubblewrap on Linux, Seatbelt on macOS and a process security environment on Windows 11, and holds no secrets in its environment. On Windows the kernel can reach servers on the computer's own loopback address (127.0.0.1), such as a local model server. In a container where bubblewrap cannot start, such as on mybinder.org, administrators can run it under Landlock with `c.SandboxProvisioner.linux_sandbox = "landlock"`. Landlock confines the kernel less: the [README of kernel-sandbox](https://github.com/jupyter-ai-contrib/kernel-sandbox#containers-where-bubblewrap-cannot-run) lists what it lets through. `python -m kernel_sandbox <kernel name>` makes a sandboxed copy of another kernel, such as R. The review guard asks about less in the sandbox, since code there cannot reach the network or the files outside the folder.

The folder's `.git` is read-only in the sandbox: a cell can read the repository, and cannot commit or change its settings. A notebook's folder that is a link to a place outside the Jupyter server's folder gets no sandboxed kernel.

A sandboxed kernel shares its folder with the kernels and the programs that start there later, outside the sandbox: what it writes into the folder stays there. The review guard asks when an agent's code names a file that such programs run when they start in the folder, such as `sitecustomize.py`, `.Rprofile` or a module with the name of an installed package. This is a warning and no guarantee: the guard reads the agent's code as it is written, does not see a file name that the code builds, and does not read your own cells.

An agent of a notebook in the sandbox keeps its work there. When it needs another language, as for "Would I get the same results in R?", it takes the sandboxed kernel of that language. Where the language has none, Whybook asks you before a kernel starts outside the sandbox; `python -m kernel_sandbox <kernel name>` makes the sandboxed copy that avoids the question.

![In a notebook on the kernel "Python 3 (sandboxed)", Whybook asks "Start a kernel outside the sandbox?", because the AI asks for the kernel R 4.4.3 (xr) and R has no sandboxed kernel. The question gives the command python -m kernel_sandbox xr, and the buttons are "Don't start" and "Start outside the sandbox".](img/security-sandbox-kernel.png)

The sandbox bounds the kernel's process. An output of a cell is drawn in the page, and its scripts run there with your Jupyter session, as in any notebook; [jupyterlab/jupyterlab#20569](https://github.com/jupyterlab/jupyterlab/issues/20569) proposes to isolate them. The setting "Untrusted outputs of a sandboxed kernel" draws the outputs of a sandboxed kernel without their scripts, so that a Plotly chart or a widget shows as its picture or its text.

In JupyterLab's Settings Editor, the setting is under Whybook:

![JupyterLab's Settings Editor, searched for "Untrusted outputs", shows the setting of Whybook "Untrusted outputs of a sandboxed kernel", off.](img/security-settings-sandbox-outputs.png)

## Report a security problem

Report a security problem privately, never in a public issue, as [the security policy](https://github.com/openteams-ai/whybook/blob/main/.github/SECURITY.md) describes.

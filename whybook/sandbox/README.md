# Sandboxed Jupyter kernels

[![Sandbox](https://github.com/openteams-ai/whybook/actions/workflows/sandbox.yml/badge.svg)](https://github.com/openteams-ai/whybook/actions/workflows/sandbox.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](https://github.com/openteams-ai/whybook/blob/main/whybook/sandbox/LICENSE)

Run any Jupyter kernel inside the operating system's own sandbox. Code in a notebook can read and write the notebook's folder, but it cannot read the rest of your home folder, reach the network, or see the Jupyter server's tokens.

![A plain kernel and a sandboxed kernel run the same four cells side by side in JupyterLab. Both list the notebook's folder. Only the plain kernel lists the folders next to it, prints the SSH key from the home folder, and reaches example.com.](https://raw.githubusercontent.com/openteams-ai/whybook/main/screenshots/sandbox-kernels.gif)

A kernel provisioner starts the kernel's own command under bubblewrap on Linux, Seatbelt (through `sandbox-exec`) on macOS, or a process security environment on Windows 11, so there is no container, virtual machine or image to set up. The kernel sees:

- the notebook's folder and a cache folder, read-write;
- its environment and the system, read-only;
- an empty home folder and an empty `/tmp`.

On Linux and macOS the kernel has no network access, so it listens on Unix sockets in a private folder, and the Jupyter server connects to it there. On Windows the kernel cannot reach other computers either, but it can reach servers on your own computer: it listens on ports of 127.0.0.1, and Windows opens that loopback address in both directions. See [Windows](#windows).

## Requirements

- Linux with bubblewrap, or macOS. In a container where bubblewrap cannot run, Linux 6.7 or later: see [Containers where bubblewrap cannot run](#containers-where-bubblewrap-cannot-run).
- Windows 11 24H2 or 25H2, with the update of September 2026 or a later one (build 26100.9550 or 26200.9550). On Windows 10, or without that update, run JupyterLab in WSL2.
- Jupyter Server 2.13 or later.

Older Ubuntu versions (24.04) require an administrator to enable Ubuntu's AppArmor profile for bubblewrap, once. Ubuntu 25.04 and later enable it by default.

<details>
<summary>How to enable the profile on Ubuntu 24.04</summary>

Ubuntu 24.04 ships the profile disabled, in the `apparmor-profiles` package:

```bash
sudo apt install apparmor-profiles
sudo cp /usr/share/apparmor/extra-profiles/bwrap-userns-restrict /etc/apparmor.d/
sudo apparmor_parser -r /etc/apparmor.d/bwrap-userns-restrict
```

The profile denies capabilities to the programs that bubblewrap starts, so it keeps the protection of Ubuntu's [restriction on user namespaces](https://documentation.ubuntu.com/release-notes/24.04/). An unconfined profile for bubblewrap, or the sysctl `kernel.apparmor_restrict_unprivileged_userns=0`, lets any program [bypass that restriction](https://bugs.launchpad.net/ubuntu/+source/apparmor/+bug/2046844).

</details>

## Usage

Install the package in the environment of the Jupyter server:

```bash
pip install kernel-sandbox
```

To sandbox an installed kernel, make a sandboxed copy of its kernelspec:

```bash
python -m kernel_sandbox python3
python -m kernel_sandbox xr
```

This adds "Python 3 (ipykernel, sandboxed)" next to "Python 3 (ipykernel)", and "R 4.4.3 (xr, sandboxed)" next to "R 4.4.3 (xr)".

A copy names the provisioner in its `kernel.json`, and so can a kernelspec that you write:

```json
"metadata": {
  "kernel_provisioner": {
    "provisioner_name": "kernel-sandbox"
  }
}
```

To let a sandboxed kernel read a folder outside the notebook's folder, such as a shared data folder, pass the folder with `--read-only` when you make the copy:

```bash
python -m kernel_sandbox python3 --read-only ~/data
```

Repeat the option for each additional folder. The list of read-only folders is kept in `metadata.kernel_provisioner.config.read_only` stanza of the `kernel.json`; you can edit it there later.

The sandbox skips the home folder itself, `/tmp` and any folder that holds Jupyter's runtime folder, even when they are listed, and logs a warning.

## Containers where bubblewrap cannot run

bubblewrap mounts folders, and many containers refuse mounts, as the containers of mybinder.org do. There the kernel can run under [Landlock](https://docs.kernel.org/userspace-api/landlock.html), a security module of the Linux kernel that needs no mounts and no privileges. It needs Linux 6.7 or later. Set it in the configuration of the Jupyter server:

```python
c.SandboxProvisioner.linux_sandbox = "landlock"
```

Landlock confines the kernel less than bubblewrap:

| What the kernel can reach | Under bubblewrap | Under Landlock |
|--|--|--|
| The user's files outside the notebook's folder | none | none to read or list, but it can tell whether a file exists, and its size |
| Other processes | none | their command lines, not their environment |
| TCP | none | none |
| UDP, which DNS uses | none | any address |
| Unix sockets of other programs, such as the D-Bus session bus | none | those it can name by their path |
| Abstract Unix sockets, and signals to other processes | none | any, before Linux 6.12 |
| `/tmp` and the home folder | its own, empty | none: temporary files go to its private folder |
| `/dev/shm`, which `multiprocessing` pools need | its own | none, because every program of the user shares it |

A Landlock rule can only add rights, so a `.git` or a Python environment inside the notebook's folder cannot stay read-only there. The kernel does not start in such a folder under Landlock, and the error says why.

## Windows

On Windows 11 the kernel runs in a process security environment, the sandbox of Windows that Microsoft's [MXC](https://github.com/microsoft/mxc) uses, and that OpenAI's Codex and Anthropic's sandbox-runtime can use. Windows has it from its updates of August 2026, so it is much younger than bubblewrap and Seatbelt.

It confines the kernel as bubblewrap does, except for the network and the temporary folder:

| What the kernel can reach | Under bubblewrap | On Windows |
|--|--|--|
| The user's files outside the notebook's folder | none | none |
| Other processes | none | none |
| The internet | none | none |
| Servers on the host's loopback (127.0.0.1), such as a local model server | none | all of them |
| A temporary folder | its own, empty | its own, which Windows deletes when the kernel stops |

The kernel listens on ports of 127.0.0.1 because the Windows wheels of pyzmq lack ZeroMQ's IPC transport, the Unix sockets that the kernel uses on Linux and macOS. The wheels have left it out since pyzmq 26.2, after crashes of libzmq 4.3.5 on Windows ([zeromq/libzmq#4730](https://github.com/zeromq/libzmq/issues/4730)), and pyzmq waits for a libzmq release that fixes them before it turns it back on ([zeromq/pyzmq#2026](https://github.com/zeromq/pyzmq/issues/2026)). Windows lets the Jupyter server connect to the kernel's ports only when it opens loopback in both directions. Whether a Unix socket in the private folder works across the Windows sandbox is not tested.

Interrupts reach Python kernels that run a module, as ipykernel does. Another kernel stops at an interrupt only if it handles interrupt messages.

When a sandboxed kernel starts another program, such as with `!pip` or `subprocess`, Windows keeps part of that kernel's sandbox in memory after the kernel stops, until Windows restarts ([microsoft/mxc#1840](https://github.com/microsoft/mxc/issues/1840)). These leftovers accumulate: in that issue, Windows refused new sandboxes once about 3,300 were kept, and from then on no sandboxed kernel starts until Windows restarts.

## Limitations

The sandboxed kernel cannot yet:
- install packages (e.g. `%pip install`), because the environment is read-only,
- download data or call web APIs,
- use a GPU.

Each of these widens the attack surface that the sandbox has to protect, so they are planned as options, off by default: see [Future plans](#future-plans).

On macOS, the sandbox depends on `sandbox-exec`, which Apple has deprecated. macOS 26 still ships it, and the Seatbelt sandbox under it also confines every App Store app and Chromium's renderers.

<details>
<summary>Why the App Sandbox does not replace it</summary>

The [man page of `sandbox-exec`](https://keith.github.io/xcode-man-pages/sandbox-exec.1.html) recommends the App Sandbox instead. The App Sandbox confines an app that is signed with its entitlements, and fixes what the app can reach when the app is built. A kernel is any program of the user's environment, such as Python or R, and the folder that it needs changes with each notebook.

The deprecation covers the command and the functions of `<sandbox.h>`, while Seatbelt itself stays in use. [apple/containerization#737](https://github.com/apple/containerization/issues/737) asks Apple for a timeline and a replacement, and Feedback `FB24765111` tracks the request.

</details>

## Security

The sandbox systems used here, bubblewrap and Seatbelt, are battle-tested. They also confine:

- every Flatpak app, on Linux;
- Chromium's renderers, on macOS;
- the commands of AI coding agents: OpenAI's Codex, and Anthropic's [sandbox-runtime](https://github.com/anthropics/sandbox-runtime), which Claude Code uses.

Codex's Seatbelt profiles, and so the macOS profile here, follow Chromium's.

### Secure does not mean impenetrable

A vulnerability in the Linux or macOS kernel could let code escape this kind of sandbox. Alternatives are not bullet-proof either:

- A vulnerability in the Linux kernel could let code escape a container on Linux.
- A vulnerability in a hypervisor or its virtual devices could let code escape a virtual machine.

For high-risk work, combine the layers: run JupyterLab with the sandboxed kernel inside a virtual machine, so that an escape needs a vulnerability in both.

### Files from the sandbox are untrusted outside it

Files that the sandboxed kernel writes in the notebook's folder are untrusted outside the sandbox. This includes scripts and notebooks that you later run with a plain kernel, and the virtual environment of another kernel, such as a `.venv` that a plain kernel uses: its code runs as soon as that kernel starts.

### Other users of the machine

The sandbox protects your files from the code that the kernel runs, but it does not protect the kernel from other users of the same machine. Keep Jupyter's runtime folder private, as it is by default. On Windows, Python before 3.11.10 and 3.12.4 gives a new folder the permissions of the folder above it, so if you don't update to patched Python versions, a runtime folder that other users can write lets them put code in a kernel's private folder, where the kernel runs it.

## Future plans

- An option to allow package installs, from a package index only.
- An option to allow network access, to all hosts or to a list of hosts.
- GPU access.
- Interrupts on Windows for kernels that are not Python.
- An indicator in JupyterLab that shows whether a kernel runs in a sandbox.
- A move to a separate repository: [jupyter-ai-contrib/team-compass#4](https://github.com/jupyter-ai-contrib/team-compass/issues/4).

## Comparison

Other tools that confine a local kernel:

| Project | Sandbox | Kernels | Files the kernel can reach | Network access |
|--|--|--|--|--|
| This one | bubblewrap or Landlock on Linux, Seatbelt on macOS, a process security environment on Windows 11 | any kernelspec | the notebook's folder; its environment and the folders you list, read-only | none; on Windows, the host's loopback |
| [ipybox](https://github.com/gradion-ai/ipybox) | sandbox-runtime: bubblewrap on Linux, Seatbelt on macOS | IPython | reads all files but `.env`; writes the working folder | domains on an allowlist |
| [agora-workbench](https://github.com/microsoft/agora-workbench), isolated mode | a Linux network namespace | Workbench's own | all of the user's files | none |
| [Gateway Provisioners](https://github.com/jupyter-server/gateway_provisioners) | a Docker container | any kernel in an image | the container's files | the container's network |
| [JupyterLite](https://github.com/jupyterlite/jupyterlite) kernels | the browser | Pyodide and xeus kernels | the browser's storage | the browser's, under CORS |

> Based on each project's documentation.

<details>
<summary>Earlier projects that confined Jupyter kernels</summary>

This sandbox does not use their code.

| Year | Project | Sandbox | Used for |
|--|--|--|--|
| 2011 | [SageMathCell](https://github.com/sagemath/sagecell) | a separate user account | running public Sage code |
| 2017 | [Enterprise Gateway](https://github.com/jupyter-server/enterprise_gateway) | Docker, Kubernetes, YARN | remote kernels on clusters |
| 2018 | [isolate-namespace](https://github.com/AaltoSciComp/isolate-namespace) | Linux namespaces | autograding with nbgrader |
| 2019 | [jupyter-docker-kernel](https://github.com/AaltoSciComp/jupyter-docker-kernel) | Docker | autograding |
| 2020 | [dockernel](https://github.com/MrMino/dockernel) | Docker | kernels from Docker images |
| 2024 | [E2B Code Interpreter](https://github.com/e2b-dev/code-interpreter) | a Firecracker microVM, in E2B's cloud | AI apps |
| 2025 | [Jupyter under firejail](https://bnikolic.co.uk/blog/python/firejail/2025/03/05/python-isolated.html) | firejail, around the whole server | an isolated Python project |
| 2025 | [jupyter_mcp_stdio_guard](https://github.com/agentydragon/ducktape/tree/639663e7114134eac0119f2d115fa802fe021cb4/llm/mcp/jupyter_mcp_stdio_guard) | Seatbelt | a Jupyter MCP server |
| 2025 | [ipybox](https://github.com/gradion-ai/ipybox) | sandbox-runtime | AI agents |
| 2026 | [CellForge](https://github.com/Subbok/CellForge) | bubblewrap | a notebook app |
| 2026 | [grasp-agents](https://github.com/grasp-technologies/grasp-agents) | Seatbelt, sandbox-runtime | AI agents |
| 2026 | [Claudette](https://github.com/kleeorin/Claudette) | bubblewrap | Claude sessions and their kernels |
| 2026 | [mote](https://github.com/bushihelmy-crypto/mote) | bubblewrap | AI agents |
| 2026 | [Tenki Sandbox provisioner](https://github.com/fichie23/jupyter_client/pull/1) | a microVM | a provisioner example |
| 2026 | [dsh-plugins](https://github.com/hy-sde/dsh-plugins) | bubblewrap, Landlock, Seatbelt | AI agents |

</details>

## Acknowledgments

- OpenAI wrote the [Seatbelt profiles of Codex](https://github.com/openai/codex/tree/67a709665ac7b50311b93e32612c9a8281684787/codex-rs/sandboxing/src) that the macOS profile starts from, and the two rules at its end. The profiles are in `kernel_sandbox/codex/` unchanged, with their Apache-2.0 licence and notice.
- The developers of [bubblewrap](https://github.com/containers/bubblewrap), the sandbox of Flatpak, wrote the tool that confines the kernel on Linux.
- Mickaël Salaün and the developers of [Landlock](https://landlock.io/) wrote the module of the Linux kernel that confines the kernel where bubblewrap cannot run.
- Microsoft's [MXC](https://github.com/microsoft/mxc) holds the schema of the policy of a process security environment, `ProcessSecurityEnvironment.fbs`. `psec_exec.py` writes the fields of that schema in its order, and `kernel_sandbox/mxc/LICENSE` carries MXC's MIT licence.
- Kevin Bates designed the [kernel provisioners](https://jupyter-client.readthedocs.io/en/latest/provisioning.html) of `jupyter-client`, through which the sandbox starts any kernel.
